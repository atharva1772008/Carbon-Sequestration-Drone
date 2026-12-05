
import os
import time
import math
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
TREE_ID = os.getenv("TREE_ID", "TREE-001")

MAVLINK_PORT = os.getenv("MAVLINK_PORT", "/dev/ttyAMA0")
MAVLINK_BAUD = int(os.getenv("MAVLINK_BAUD", "57600"))

TOF_PORT = os.getenv("TOF_PORT", "/dev/ttyUSB0")
TOF_BAUD = int(os.getenv("TOF_BAUD", "921600"))

CH6_THRESHOLD = int(os.getenv("CH6_THRESHOLD", "1500"))

CAPTURE_DIR = os.getenv(
    "CAPTURE_DIR",
    "/home/raspberrypi/drone_scripts/captures"
)

API_TIMEOUT = int(os.getenv("API_TIMEOUT", "30"))

# ==================================================
# GPS LOCATION SETTINGS
# ==================================================

GPS_TIMEOUT = int(os.getenv("GPS_TIMEOUT", "10"))
GPS_STREAM_RATE_HZ = int(os.getenv("GPS_STREAM_RATE_HZ", "5"))

# When true, a capture without a valid GPS fix is not uploaded.
REQUIRE_GPS = (
    os.getenv("REQUIRE_GPS", "false").lower() == "true"
)

# Keep false until physical ToF accuracy is verified.
ENABLE_UPLOAD = (
    os.getenv("ENABLE_UPLOAD", "false").lower() == "true"
)

# Accept either the backend base URL or complete endpoint.
if API_URL.endswith("/api/tree/data"):
    ENDPOINT = API_URL
else:
    ENDPOINT = f"{API_URL}/api/tree/data"


# ==================================================
# CONFIG VALIDATION
# ==================================================

def validate_config():

    if not API_URL or "localhost" in API_URL:
        raise RuntimeError(
            "Set API_URL to your Windows LAN IP in .env"
        )

    if ENABLE_UPLOAD and not DEVICE_SECRET:
        raise RuntimeError(
            "DEVICE_SECRET missing from .env"
        )


# ==================================================
# PIXHAWK CONNECTION
# ==================================================

def connect_pixhawk():

    print("[PIXHAWK] Connecting...")

    master = mavutil.mavlink_connection(
        MAVLINK_PORT,
        baud=MAVLINK_BAUD
    )

    heartbeat = master.wait_heartbeat(timeout=30)

    if heartbeat is None:
        master.close()
        raise RuntimeError("No Pixhawk heartbeat received")

    print("[PIXHAWK] Heartbeat received")

    return master


# ==================================================
# CH6 TRIGGER DETECTION
# ==================================================

def wait_for_ch6(master):

    armed = False

    # Ask the flight controller to start streaming RC channel data.
    # Without this some serial/telemetry links never send RC_CHANNELS.
    try:

        master.mav.request_data_stream_send(
            master.target_system,
            master.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_RC_CHANNELS,
            10,
            1
        )

    except Exception as error:

        print("[TRIGGER] Could not request RC stream:", error)

    print("\n[TRIGGER] Waiting for CH6 OFF...")
    print("[TRIGGER] OFF = arm | ON = capture")

    last_status = time.monotonic()

    while True:

        message = master.recv_match(
            type=["RC_CHANNELS", "RC_CHANNELS_RAW"],
            blocking=True,
            timeout=1
        )

        now = time.monotonic()

        # No RC message at all: say so instead of hanging silently.
        if message is None:

            if now - last_status >= 2:

                print(
                    "\r[TRIGGER] No RC_CHANNELS received from Pixhawk...   ",
                    end="",
                    flush=True
                )

                last_status = now

            continue

        pwm = getattr(message, "chan6_raw", None)

        # 0 and 65535 are "channel unavailable" placeholders.
        if pwm is None or pwm in (0, 65535):

            if now - last_status >= 2:

                print(
                    f"\r[TRIGGER] CH6 unavailable (raw={pwm})...   ",
                    end="",
                    flush=True
                )

                last_status = now

            continue

        print(
            f"\r[PIXHAWK] CH6 PWM: {pwm}   ",
            end="",
            flush=True
        )

        if pwm < CH6_THRESHOLD:

            if not armed:
                armed = True
                print("\n[TRIGGER] Armed. Waiting for ON...")

        elif pwm >= CH6_THRESHOLD and armed:

            print("\n[TRIGGER] CH6 ON detected!")

            return


# ==================================================
# GPS LOCATION
# ==================================================

def read_gps_location(master):

    print("\n[GPS] Requesting position stream...")

    try:

        master.mav.request_data_stream_send(
            master.target_system,
            master.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_POSITION,
            GPS_STREAM_RATE_HZ,
            1
        )

    except Exception as error:

        print("[GPS] Could not request position stream:", error)

    deadline = time.monotonic() + GPS_TIMEOUT

    while time.monotonic() < deadline:

        message = master.recv_match(
            type=["GPS_RAW_INT", "GLOBAL_POSITION_INT"],
            blocking=True,
            timeout=1
        )

        if message is None:
            continue

        # GPS_RAW_INT carries fix quality; require a 3D fix or better
        if message.get_type() == "GPS_RAW_INT":
            if getattr(message, "fix_type", 0) < 3:
                continue

        lat_e7 = getattr(message, "lat", 0)
        lon_e7 = getattr(message, "lon", 0)

        # Skip empty / unset coordinates
        if lat_e7 == 0 and lon_e7 == 0:
            continue

        location = {
            "latitude": lat_e7 / 1e7,
            "longitude": lon_e7 / 1e7,
            "altitude": getattr(message, "alt", 0) / 1000.0
        }

        print(
            f"[GPS] Location: {location['latitude']:.6f}, "
            f"{location['longitude']:.6f} "
            f"({location['altitude']:.2f} m MSL)"
        )

        return location

    print("[GPS] No valid GPS fix received within timeout.")

    return None


# ==================================================
# TOF + CAMERA + UPLOAD
# ==================================================

def capture_and_send(master, tof, camera):

    print("\n[TOF] Reading sensor...")

    try:

        measurement = tof.read_measurement(timeout=3)

        distance_cm = float(measurement["distance_cm"])

        if (
            measurement["status"] != SEN0648.VALID_STATUS
            or not math.isfinite(distance_cm)
            or not 5 <= distance_cm <= 5000
        ):
            raise ValueError("Invalid ToF measurement")

        print(f"[TOF] Distance: {distance_cm:.2f} cm")
        print(
            f"[TOF] Signal strength: "
            f"{measurement['signal_strength']}"
        )
        print(f"[TOF] Precision: {measurement['precision']}")

    except Exception as error:

        print("[TOF] Measurement failed:", error)
        print("[SYSTEM] Capture aborted. No record sent.")

        return

    # --------------------------------------------------
    # CAMERA CAPTURE
    # --------------------------------------------------

    print("\n[CAMERA] Capturing image...")

    try:

        image_path = camera.capture()

        print("[CAMERA] Image saved:", image_path)

    except Exception as error:

        print("[CAMERA] Capture failed:", error)
        print("[SYSTEM] No record sent.")

        return

    # --------------------------------------------------
    # GPS LOCATION
    # --------------------------------------------------

    location = read_gps_location(master)

    if location is None and REQUIRE_GPS:

        print(
            "[SYSTEM] No GPS location and REQUIRE_GPS is enabled. "
            "No record sent."
        )

        return

    # --------------------------------------------------
    # DRY RUN MODE
    # --------------------------------------------------

    if not ENABLE_UPLOAD:

        print("\n[DRY RUN] Sensor and camera capture completed.")

        if location is not None:
            print("[DRY RUN] GPS location:", location)
        else:
            print("[DRY RUN] No GPS location available.")

        print("[DRY RUN] Upload disabled.")
        print("[DRY RUN] No dashboard record created.")

        return

    # --------------------------------------------------
    # BACKEND UPLOAD
    # --------------------------------------------------

    data = {
        "treeId": TREE_ID,
        "tofMeasurement": str(distance_cm)
    }

    if location is not None:

        data["latitude"] = str(location["latitude"])
        data["longitude"] = str(location["longitude"])
        data["altitude"] = str(location["altitude"])

    else:

        print("[GPS] Uploading without location (optional).")

    headers = {
        "X-Secret-Key": DEVICE_SECRET
    }

    print("\n[API] Uploading record...")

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
                        "image/jpeg"
                    )
                },
                timeout=API_TIMEOUT
            )

        response.raise_for_status()

        print("[API] Upload successful!")
        print("[API] Response:", response.text)

    except requests.exceptions.RequestException as error:

        print("[API] Upload failed:", error)
        print(
            "[API] Check backend records before "
            "attempting another upload."
        )


# ==================================================
# MAIN
# ==================================================

def main():

    validate_config()

    print("=" * 50)
    print("TREE MONITOR - CH6 TRIGGER MODE")
    print("Backend:", ENDPOINT)
    print("Tree ID:", TREE_ID)
    print("CH6 threshold:", CH6_THRESHOLD)
    print("Upload enabled:", ENABLE_UPLOAD)
    print("GPS timeout:", GPS_TIMEOUT, "s")
    print("Require GPS:", REQUIRE_GPS)
    print("=" * 50)

    master = None
    tof = None
    camera = None

    try:

        # Initialize Pixhawk
        master = connect_pixhawk()

        # Initialize ToF
        print("[TOF] Initializing...")

        tof = SEN0648(
            port=TOF_PORT,
            baudrate=TOF_BAUD
        )

        # Initialize camera
        print("[CAMERA] Initializing...")

        camera = TreeCamera(CAPTURE_DIR)

        print("\n[SYSTEM] All components initialized.")

        # Main trigger loop
        while True:

            wait_for_ch6(master)

            capture_and_send(master, tof, camera)

            print(
                "\n[SYSTEM] Waiting for CH6 OFF "
                "before next capture."
            )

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
