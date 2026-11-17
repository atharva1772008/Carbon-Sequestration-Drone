
import serial
import time


class SEN0648:

    FRAME_SIZE = 16
    VALID_STATUS = 1

    def __init__(
        self,
        port="/dev/ttyUSB0",
        baudrate=921600
    ):
        self.ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.1
        )

        # Discard stale buffered bytes before starting a measurement
        self.ser.reset_input_buffer()

        print(f"[TOF] Connected: {port}")

    def read_measurement(self, timeout=3):

        start = time.monotonic()

        frames_received = 0
        checksum_failures = 0
        invalid_status = 0
        invalid_distance = 0

        while time.monotonic() - start < timeout:

            first = self.ser.read(1)

            if first != b"\x57":
                continue

            second = self.ser.read(1)

            if second != b"\x00":
                continue

            remaining = self.ser.read(14)

            if len(remaining) != 14:
                continue

            frame = b"\x57\x00" + remaining
            frames_received += 1

            # Checksum validation
            checksum = sum(frame[:15]) & 0xFF

            if checksum != frame[15]:
                checksum_failures += 1
                continue

            # Decode frame
            module_id = frame[3]

            timestamp = int.from_bytes(
                frame[4:8], "little"
            )

            distance_mm = int.from_bytes(
                frame[8:11], "little"
            )

            distance_status = frame[11]

            signal_strength = int.from_bytes(
                frame[12:14], "little"
            )

            precision = frame[14]

            distance_m = distance_mm / 1000.0

            # Distance validation
            if not 0.05 <= distance_m <= 50:
                invalid_distance += 1
                continue

            # Status validation
            if distance_status != self.VALID_STATUS:
                invalid_status += 1
                continue

            return {
                "module_id": module_id,
                "system_time_ms": timestamp,
                "distance_cm": round(distance_m * 100, 2),
                "distance_m": round(distance_m, 3),
                "signal_strength": signal_strength,
                "precision": precision,
                "status": distance_status
            }

        raise TimeoutError(
            "No valid SEN0648 measurement received. "
            f"Frames: {frames_received}, "
            f"Checksum failures: {checksum_failures}, "
            f"Invalid status: {invalid_status}, "
            f"Invalid distance: {invalid_distance}"
        )

    def close(self):
        if self.ser.is_open:
            self.ser.close()
