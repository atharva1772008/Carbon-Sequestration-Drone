import serial
import time
import csv
import os
from datetime import datetime
from pymavlink import mavutil

# ==========================================
# CONFIGURATION
# ==========================================

TOF_PORT = "/dev/ttyUSB0"
TOF_BAUD = 921600

PIXHAWK_PORT = "/dev/ttyAMA0"
PIXHAWK_BAUD = 115200

CH6_ON_THRESHOLD = 1800

CAPTURE_DURATION = 5
CSV_FILE = "tree_measurements.csv"

TOF_MIN_RANGE = 0.05
TOF_MAX_RANGE = 50.0

# ==========================================
# TOF SENSOR DECODER
# ==========================================

def read_exact(port, length):
    data = bytearray()

    while len(data) < length:
        chunk = port.read(length - len(data))

        if not chunk:
            return None

        data.extend(chunk)

    return bytes(data)


def read_tof_frame(port):
    """
    Read and decode one 16-byte
    NLink_TOFSense_Frame0 packet.
    """

    while True:

        header = port.read(1)

        if not header:
            return None

        if header != b'\x57':
            continue

        remaining = read_exact(port, 15)

        if remaining is None:
            return None

        frame = header + remaining

        # Function mark must be 0x00
        if frame[1] != 0x00:
            continue

        # Checksum validation
        checksum = sum(frame[:15]) & 0xFF

        if checksum != frame[15]:
            continue

        # Decode distance (uint24, little-endian)
        distance_mm = int.from_bytes(
            frame[8:11], byteorder="little"
        )

        distance_m = distance_mm / 1000.0

        # Distance status
        distance_status = frame[11]

        # Signal strength (uint16)
        signal_strength = int.from_bytes(
            frame[12:14], byteorder="little"
        )

        # Valid measurement check
        if distance_status != 1:
            return None

        if not TOF_MIN_RANGE <= distance_m <= TOF_MAX_RANGE:
            return None

        return {
            "distance": distance_m,
            "signal_strength": signal_strength
        }


# ==========================================
# CSV HANDLING
# ==========================================

def get_next_tree_id():

    if not os.path.exists(CSV_FILE):
        return 1

    with open(CSV_FILE, "r", newline="") as file:
        rows = list(csv.DictReader(file))

    if not rows:
        return 1

    return max(
        int(row["tree_id"]) for row in rows
    ) + 1


def save_to_csv(data):

    file_exists = os.path.exists(CSV_FILE)

    with open(CSV_FILE, "a", newline="") as file:

        writer = csv.DictWriter(
            file,
            fieldnames=[
                "tree_id",
                "timestamp",
                "relative_altitude_m",
                "tof_distance_m",
                "tree_height_m",
                "dbh_cm",
                "latitude",
                "longitude",
                "signal_strength"
            ]
        )

        if not file_exists:
            writer.writeheader()

        writer.writerow(data)


# ==========================================
# MANUAL DBH INPUT
# ==========================================

def get_dbh():

    while True:

        try:
            dbh = float(
                input("Enter tree DBH (cm): ")
            )

            if dbh <= 0:
                print("DBH must be greater than zero.")
                continue

            return dbh

        except ValueError:
            print("Enter a valid numeric DBH.")


# ==========================================
# MAIN PROGRAM
# ==========================================

def main():

    print("\n================================")
    print(" CARBON SEQUESTRATION DRONE")
    print(" Tree Measurement System")
    print("================================\n")

    # Connect ToF
    tof = serial.Serial(
        TOF_PORT,
        TOF_BAUD,
        timeout=0.005
    )

    print("[OK] ToF sensor connected")

    # Connect Pixhawk
    mav = mavutil.mavlink_connection(
        PIXHAWK_PORT,
        baud=PIXHAWK_BAUD
    )

    print("[INFO] Waiting for Pixhawk heartbeat...")

    mav.wait_heartbeat(timeout=15)

    print("[OK] Pixhawk connected")

    # ======================================
    # ESTABLISH GROUND REFERENCE
    # ======================================

    print("\nPlace drone on level ground.")
    print("Waiting for ground altitude reference...")

    ground_altitude = None

    while ground_altitude is None:

        msg = mav.recv_match(
            type="GLOBAL_POSITION_INT",
            blocking=True,
            timeout=10
        )

        if msg is not None:
            ground_altitude = msg.relative_alt / 1000.0

    print("[OK] Ground reference established")

    # Current telemetry
    relative_altitude = 0.0
    latitude = None
    longitude = None

    # CH6 state
    previous_ch6_state = False

    # Tree ID
    tree_id = get_next_tree_id()

    capture_start = None
    samples = []

    print("\nSystem ready.")
    print("Activate FlySky CH6 to measure a tree.\n")

    # ======================================
    # CONTINUOUS MONITORING LOOP
    # ======================================

    try:

        while True:

            # Read Pixhawk messages
            msg = mav.recv_match(blocking=False)

            if msg is not None:

                msg_type = msg.get_type()

                if msg_type == "GLOBAL_POSITION_INT":

                    pixhawk_altitude = (
                        msg.relative_alt / 1000.0
                    )

                    relative_altitude = (
                        pixhawk_altitude - ground_altitude
                    )

                    latitude = msg.lat / 1e7
                    longitude = msg.lon / 1e7

                elif msg_type == "RC_CHANNELS":

                    ch6_value = msg.chan6_raw

                    ch6_active = (
                        ch6_value >= CH6_ON_THRESHOLD
                    )

                    # Detect switch activation
                    if ch6_active and not previous_ch6_state:

                        capture_start = time.monotonic()
                        samples = []

                        print("\n--------------------------------")
                        print(f"Tree ID: T{tree_id:03d}")
                        print("[TRIGGER] CH6 ACTIVATED")
                        print("[INFO] Capturing for 5 seconds...")
                        print("--------------------------------")

                    previous_ch6_state = ch6_active

            # Read one ToF measurement
            tof_data = read_tof_frame(tof)

            if capture_start is not None and tof_data is not None:

                samples.append({
                    "distance": tof_data["distance"],
                    "relative_altitude": relative_altitude,
                    "latitude": latitude,
                    "longitude": longitude,
                    "signal_strength": tof_data["signal_strength"]
                })

            # ==================================
            # COMPLETE 5-SECOND CAPTURE
            # ==================================

            if (
                capture_start is not None
                and time.monotonic() - capture_start
                >= CAPTURE_DURATION
            ):

                capture_start = None

                if not samples:

                    print("[ERROR] No valid ToF readings!")
                    continue

                # Select minimum valid ToF measurement
                best_sample = min(
                    samples,
                    key=lambda sample: sample["distance"]
                )

                min_tof = best_sample["distance"]

                # Use altitude captured alongside
                # the minimum ToF reading
                relative_alt = best_sample["relative_altitude"]

                # Calculate tree height
                tree_height = relative_alt - min_tof

                print("\n========== RESULTS ==========")

                print(f"Tree ID: T{tree_id:03d}")

                print(
                    f"Relative Altitude: "
                    f"{relative_alt:.3f} m"
                )

                print(
                    f"Minimum ToF Distance: "
                    f"{min_tof:.3f} m"
                )

                print(
                    f"Estimated Tree Height: "
                    f"{tree_height:.3f} m"
                )

                print(
                    f"Valid Readings: {len(samples)}"
                )

                # Manual DBH
                dbh = get_dbh()

                lat = best_sample["latitude"]
                lon = best_sample["longitude"]

                print(f"DBH: {dbh:.2f} cm")

                if lat is not None and lon is not None:

                    print(f"Latitude: {lat:.7f}")
                    print(f"Longitude: {lon:.7f}")

                else:
                    print("GPS: Coordinates unavailable")

                # Check calculation validity
                if tree_height < 0:
                    print(
                        "[WARNING] Negative tree height. "
                        "Check ground reference, sensor "
                        "orientation and measurements."
                    )

                # Prepare record
                record = {
                    "tree_id": f"T{tree_id:03d}",
                    "timestamp": datetime.now().isoformat(),
                    "relative_altitude_m": round(relative_alt, 3),
                    "tof_distance_m": round(min_tof, 3),
                    "tree_height_m": round(tree_height, 3),
                    "dbh_cm": dbh,
                    "latitude": lat,
                    "longitude": lon,
                    "signal_strength": best_sample["signal_strength"]
                }

                # Save record
                save_to_csv(record)

                print("\n[OK] Data saved to CSV")
                print("=============================\n")

                tree_id += 1

                print("Ready for next tree.")
                print("Toggle CH6 OFF and ON to trigger again.\n")

    except KeyboardInterrupt:

        print("\nShutting down measurement system...")

    finally:

        tof.close()
        mav.close()

        print("Connections closed.")


if __name__ == "__main__":
    main()
