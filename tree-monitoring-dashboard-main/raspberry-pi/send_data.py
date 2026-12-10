import os
import time
import math
from pathlib import Path

import requests
from dotenv import load_dotenv
from pymavlink import mavutil

from tof_sensor import SEN0648
from camera import TreeCamera

load_dotenv()

# ==================================================
# CONFIGURATION
# ==================================================

API_URL = os.getenv("API_URL", "").rstrip("/")
DEVICE_SECRET = os.getenv("DEVICE_SECRET")

MAVLINK_PORT = os.getenv("MAVLINK_PORT", "/dev/ttyAMA0")
MAVLINK_BAUD = int(os.getenv("MAVLINK_BAUD", "57600"))

TOF_PORT = os.getenv("TOF_PORT", "/dev/ttyUSB0")
TOF_BAUD = int(os.getenv("TOF_BAUD", "921600"))

# CH6 trigger. send2data.py uses 1800; keep configurable.
CH6_THRESHOLD = int(os.getenv("CH6_THRESHOLD", "1800"))

CAPTURE_DIR = os.getenv(
    "CAPTURE_DIR",
    "/home/raspberrypi/drone_scripts/captures",
)

API_TIMEOUT = int(os.getenv("API_TIMEOUT", "30"))

# How long to collect TOF samples after trigger (seconds).
# Matches the verified send2data.py behavior.
CAPTURE_DURATION = float(os.getenv("CAPTURE_DURATION", "5"))

# Tree ID is auto-incremented (T001, T002, ...). A local counter file keeps
# the next number persistent across restarts. No manual DBH/ID prompt in prod.
TREE_ID_PREFIX = os.getenv("TREE_ID_PREFIX", "T")
TREE_COUNTER_FILE = os.getenv(
    "TREE_COUNTER_FILE",
    str(Path(CAPTURE_DIR) / "tree_counter.txt"),
)

# GPS settings
GPS_TIMEOUT = int(os.getenv("GPS_TIMEOUT", "10"))
REQUIRE_GPS = os.getenv("REQUIRE_GPS", "false").lower() == "true"

# Keep false for a dry run (sensor + camera + GPS, no upload).
ENABLE_UPLOAD = os.getenv("ENABLE_UPLOAD", "false").lower() == "true"

# Accept either the backend base URL or the full endpoint.
if API_URL.endswith("/api/tree/data"):
    ENDPOINT = API_URL
else:
    ENDPOINT = f"{API_URL}/api/tree/data"


# ==================================================
# HELPERS
# ==================================================

def validate_config():
    if ENABLE_UPLOAD and (not API_URL or "localhost" in API_URL):
        raise RuntimeError(
            "Set API_URL to your backend address (not localhost) in .env"
        )

    if ENABLE_UPLOAD and not DEVICE_SECRET:
        raise RuntimeError("DEVICE_SECRET missing from .env")

    if CAPTURE_DURATION <= 0:
        raise RuntimeError("CAPTURE_DURATION must be > 0")


def read_tree_counter():
    path = Path(TREE_COUNTER_FILE)
    if not path.exists():
        return 1

    try:
        raw = path.read_text(encoding="utf-8").strip()
        return max(1, int(raw))
    except Exception:
        # If the file is corrupt/unreadable, don't overwrite silently.
        raise RuntimeError(
            f"Could not read TREE_COUNTER_FILE ({path}). "
            "Fix or delete the file to reset the counter."
        )


def write_tree_counter(next_number):
    path = Path(TREE_COUNTER_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(str(int(next_number)), encoding="utf-8")
    tmp.replace(path)


def format_tree_id(number):
    return f"{TREE_ID_PREFIX}{int(number):03d}"


def connect_pixhawk():
    print(f"[PIXHAWK] Connecting to {MAVLINK_PORT} @ {MAVLINK_BAUD}...")

    master = mavutil.mavlink_connection(
        MAVLINK_PORT,
        baud=MAVLINK_BAUD,
    )

    heartbeat = master.wait_heartbeat(timeout=30)
    if heartbeat is None:
        master.close()
        raise RuntimeError("No Pixhawk heartbeat received")

    print("[PIXHAWK] Heartbeat received")
    print(f"[PIXHAWK] System: {master.target_system}")

    # Ask for RC + position streams so trigger/GPS messages arrive.
    try:
        master.mav.request_data_stream_send(
            master.target_system,
            master.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_RC_CHANNELS,
            10,
            1,
        )
    except Exception as error:
        print("[PIXHAWK] Could not request RC stream:", error)

    try:
        master.mav.request_data_stream_send(
            master.target_system,
            master.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_POSITION,
            5,
            1,
        )
    except Exception as error:
        print("[PIXHAWK] Could not request position stream:", error)

    return master


def update_gps_state(message, state):
    """Update latest GPS/altitude state from a MAVLink position message."""
    msg_type = message.get_type()

    if msg_type == "GLOBAL_POSITION_INT":
        lat = getattr(message, "lat", None)
        lon = getattr(message, "lon", None)
        if lat is not None and lon is not None and not (lat == 0 and lon == 0):
            state["latitude"] = lat / 1e7
            state["longitude"] = lon / 1e7

        alt_mm = getattr(message, "alt", None)
        if alt_mm is not None:
            state["altitude_msl_m"] = alt_mm / 1000.0

        relative_alt_mm = getattr(message, "relative_alt", None)
        if relative_alt_mm is not None:
            state["relative_altitude_m"] = relative_alt_mm / 1000.0

    elif msg_type == "GPS_RAW_INT":
        fix_type = getattr(message, "fix_type", 0)
        lat = getattr(message, "lat", None)
        lon = getattr(message, "lon", None)
        if fix_type >= 3 and lat is not None and lon is not None and not (lat == 0 and lon == 0):
            state["latitude"] = lat / 1e7
            state["longitude"] = lon / 1e7
            alt_mm = getattr(message, "alt", None)
            if alt_mm is not None:
                # GPS_RAW_INT.alt is mm above MSL.
                state["altitude_msl_m"] = alt_mm / 1000.0


def has_gps_fix(state):
    return state.get("latitude") is not None and state.get("longitude") is not None


def capture_tof_window(master, tof, duration_s):
    """
    Collect valid TOF samples for `duration_s` seconds while keeping Pixhawk
    telemetry fresh. Returns (samples, latest_gps_state).

    This mirrors the verified send2data.py approach: continuous valid frames,
    then select the minimum-distance sample.
    """
    samples = []
    gps_state = {
        "latitude": None,
        "longitude": None,
        "altitude_msl_m": None,
        "relative_altitude_m": None,
    }

    deadline = time.monotonic() + duration_s
    last_status = 0.0

    while time.monotonic() < deadline:
        # Drain available MAVLink messages so GPS/RC state stays current.
        while True:
            message = master.recv_match(blocking=False)
            if message is None:
                break
            msg_type = message.get_type()
            if msg_type in ("GLOBAL_POSITION_INT", "GPS_RAW_INT"):
                update_gps_state(message, gps_state)

        # Read one TOF frame (non-fatal; returns None on timeout/invalid).
        measurement = tof.read_frame()
        if measurement is not None:
            samples.append(
                {
                    "distance_m": float(measurement["distance_m"]),
                    "distance_cm": float(measurement["distance_cm"]),
                    "signal_strength": int(measurement["signal_strength"]),
                    "precision": int(measurement["precision"]),
                    "latitude": gps_state.get("latitude"),
                    "longitude": gps_state.get("longitude"),
                    "altitude_msl_m": gps_state.get("altitude_msl_m"),
                    "relative_altitude_m": gps_state.get("relative_altitude_m"),
                    "captured_at": time.time(),
                }
            )

        now = time.monotonic()
        if now - last_status >= 1.0:
            remaining = max(0.0, deadline - now)
            print(
                f"[TOF] Capturing... {len(samples)} valid samples "
                f"({remaining:.1f}s left)"
            )
            last_status = now

    return samples, gps_state


def select_best_sample(samples):
    """Select the minimum-distance valid sample (verified send2data.py logic)."""
    if not samples:
        return None
    return min(samples, key=lambda sample: sample["distance_m"])


def build_location(best_sample, latest_gps_state):
    """Pick location for the record: prefer the sample-paired GPS, else latest."""
    lat = best_sample.get("latitude")
    lon = best_sample.get("longitude")
    alt = best_sample.get("altitude_msl_m")

    if lat is None or lon is None:
        lat = latest_gps_state.get("latitude")
        lon = latest_gps_state.get("longitude")

    if alt is None:
        alt = latest_gps_state.get("altitude_msl_m")

    if lat is None or lon is None:
        return None

    # Only report a real fix; (0,0) is not a valid tree location.
    if float(lat) == 0.0 and float(lon) == 0.0:
        return None

    location = {
        "latitude": float(lat),
        "longitude": float(lon),
    }

    if alt is not None and math.isfinite(float(alt)):
        location["altitude"] = float(alt)

    return location


def capture_and_send(master, tof, camera, tree_number):
    tree_id = format_tree_id(tree_number)

    print("\n--------------------------------")
    print(f"[TREE] Tree ID: {tree_id}")
    print(f"[TOF] Capturing for {CAPTURE_DURATION:.1f} seconds...")
    print("--------------------------------")

    samples, latest_gps_state = capture_tof_window(master, tof, CAPTURE_DURATION)

    if not samples:
        print("[TOF] ERROR: No valid ToF readings captured.")
        print("[SYSTEM] Capture aborted. No record sent.")
        return False

    best_sample = select_best_sample(samples)
    min_distance_m = best_sample["distance_m"]
    min_distance_cm = min_distance_m * 100.0

    print("\n========== RESULTS ==========")
    print(f"Tree ID: {tree_id}")
    print(f"Minimum ToF Distance: {min_distance_m:.3f} m ({min_distance_cm:.2f} cm)")
    print(f"Signal Strength: {best_sample['signal_strength']}")
    print(f"Precision: {best_sample['precision']}")
    print(f"Valid Samples: {len(samples)}")
    print("=============================")

    # Camera capture
    print("\n[CAMERA] Capturing image...")
    try:
        image_path = camera.capture()
        print("[CAMERA] Image saved:", image_path)
    except Exception as error:
        print("[CAMERA] Capture failed:", error)
        print("[SYSTEM] No record sent.")
        return False

    location = build_location(best_sample, latest_gps_state)

    if location is None:
        print("[GPS] No valid GPS fix available for this capture.")
        if REQUIRE_GPS:
            print("[SYSTEM] REQUIRE_GPS is enabled. No record sent.")
            return False
    else:
        print(
            "[GPS] Location: "
            f"{location['latitude']:.7f}, {location['longitude']:.7f}"
            + (
                f" ({location['altitude']:.2f} m MSL)"
                if "altitude" in location
                else ""
            )
        )

    if not ENABLE_UPLOAD:
        print("\n[DRY RUN] Capture complete. Upload disabled.")
        print(f"[DRY RUN] treeId={tree_id}")
        print(f"[DRY RUN] tofMeasurement={min_distance_cm:.2f} cm")
        if location is not None:
            print("[DRY RUN] location=", location)
        print("[DRY RUN] No dashboard record created.")
        return True

    data = {
        "treeId": tree_id,
        # Backend/frontend contract: tofMeasurement is in centimetres.
        "tofMeasurement": str(round(min_distance_cm, 2)),
    }

    if location is not None:
        data["latitude"] = str(location["latitude"])
        data["longitude"] = str(location["longitude"])
        if "altitude" in location:
            data["altitude"] = str(location["altitude"])
    else:
        print("[GPS] Uploading without location (optional).")

    headers = {"X-Secret-Key": DEVICE_SECRET}

    print("\n[API] Uploading record...")
    print(f"[API] Payload: treeId={data['treeId']}, tofMeasurement={data['tofMeasurement']} cm")

    try:
        with open(image_path, "rb") as image_file:
            response = requests.post(
                ENDPOINT,
                headers=headers,
                data=data,
                files={
                    "image": (
                        os.path.basename(image_path),
                        image_file,
                        "image/jpeg",
                    )
                },
                timeout=API_TIMEOUT,
            )

        response.raise_for_status()
        print("[API] Upload successful!")
        print("[API] Response:", response.text)
        return True

    except requests.exceptions.RequestException as error:
        print("[API] Upload failed:", error)
        print("[API] Check backend records before retrying this capture.")
        return False


# ==================================================
# MAIN
# ==================================================

def main():
    validate_config()

    tree_number = read_tree_counter()

    print("=" * 50)
    print("TREE MONITOR - CH6 TRIGGER MODE")
    print("Backend:", ENDPOINT)
    print("Next Tree ID:", format_tree_id(tree_number))
    print("CH6 threshold:", CH6_THRESHOLD)
    print("Capture duration:", f"{CAPTURE_DURATION:.1f}s")
    print("Upload enabled:", ENABLE_UPLOAD)
    print("Require GPS:", REQUIRE_GPS)
    print("Counter file:", TREE_COUNTER_FILE)
    print("=" * 50)

    master = None
    tof = None
    camera = None
    previous_ch6_state = False

    try:
        master = connect_pixhawk()

        print("[TOF] Initializing...")
        tof = SEN0648(port=TOF_PORT, baudrate=TOF_BAUD)

        print("[CAMERA] Initializing...")
        camera = TreeCamera(CAPTURE_DIR)

        print("\n[SYSTEM] All components initialized.")
        print("[SYSTEM] Ready. Toggle FlySky CH6 OFF then ON to capture a tree.")

        while True:
            message = master.recv_match(blocking=True, timeout=1)

            if message is None:
                continue

            msg_type = message.get_type()

            # Keep GPS state fresh even outside capture windows.
            if msg_type in ("GLOBAL_POSITION_INT", "GPS_RAW_INT"):
                # No persistent state needed here; capture window reads live.
                pass

            if msg_type not in ("RC_CHANNELS", "RC_CHANNELS_RAW"):
                continue

            ch6_value = getattr(message, "chan6_raw", None)

            # Ignore unavailable channel values.
            if ch6_value is None or ch6_value in (0, 65535):
                continue

            ch6_active = ch6_value >= CH6_THRESHOLD

            # Rising edge: OFF -> ON triggers one capture.
            if ch6_active and not previous_ch6_state:
                print(f"\n[TRIGGER] CH6 ACTIVATED (PWM: {ch6_value})")

                success = capture_and_send(master, tof, camera, tree_number)

                if success:
                    tree_number += 1
                    write_tree_counter(tree_number)
                    print(f"[SYSTEM] Next Tree ID: {format_tree_id(tree_number)}")
                else:
                    print(
                        f"[SYSTEM] Tree ID {format_tree_id(tree_number)} was NOT advanced."
                    )

                print("[SYSTEM] Toggle CH6 OFF then ON for the next capture.")

            previous_ch6_state = ch6_active

    except KeyboardInterrupt:
        print("\n[SYSTEM] Stopping Tree Monitor...")

    except Exception as error:
        print("\n[FATAL ERROR]", error)

    finally:
        if camera is not None:
            camera.close()

        if tof is not None:
            tof.close()

        if master is not None:
            master.close()

        print("[SYSTEM] Shutdown complete.")


if __name__ == "__main__":
    main()
