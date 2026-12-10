import serial
import time


class SEN0648:
    """
    Decoder for the SEN0648 / NLink_TOFSense_Frame0 ToF sensor.

    Frame format (16 bytes):
      [0]    0x57      frame header
      [1]    0x00      function mark
      [2]    reserved
      [3]    module id
      [4:8]  system time (ms, uint32, little-endian)
      [8:11] distance (mm, uint24, little-endian)
      [11]   distance status (1 = valid)
      [12:14] signal strength (uint16, little-endian)
      [14]   precision
      [15]   checksum (sum of bytes 0..14, low 8 bits)
    """

    FRAME_SIZE = 16
    VALID_STATUS = 1
    MIN_RANGE_M = 0.05
    MAX_RANGE_M = 50.0

    def __init__(self, port="/dev/ttyUSB0", baudrate=921600, timeout=0.005):
        self.ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout,
        )

        # Discard stale buffered bytes before starting a measurement
        self.ser.reset_input_buffer()
        print(f"[TOF] Connected: {port} @ {baudrate}")

    def _read_exact(self, length):
        """Read exactly `length` bytes or return None if the port times out."""
        data = bytearray()

        while len(data) < length:
            chunk = self.ser.read(length - len(data))
            if not chunk:
                return None
            data.extend(chunk)

        return bytes(data)

    def read_frame(self):
        """
        Read and decode the next valid TOF frame.

        Returns a dict with measurement fields, or None when no complete/valid
        frame is available yet (serial timeout / invalid frame).
        This method is non-fatal: callers can loop over it to collect samples.
        """
        header = self.ser.read(1)
        if not header:
            return None

        if header != b"\x57":
            return None

        remaining = self._read_exact(self.FRAME_SIZE - 1)
        if remaining is None:
            return None

        frame = header + remaining

        # Function mark must be 0x00 for Frame0
        if frame[1] != 0x00:
            return None

        # Checksum validation (sum of first 15 bytes, low 8 bits)
        checksum = sum(frame[:15]) & 0xFF
        if checksum != frame[15]:
            return None

        module_id = frame[3]
        system_time_ms = int.from_bytes(frame[4:8], byteorder="little")
        distance_mm = int.from_bytes(frame[8:11], byteorder="little")
        distance_status = frame[11]
        signal_strength = int.from_bytes(frame[12:14], byteorder="little")
        precision = frame[14]

        distance_m = distance_mm / 1000.0

        # Valid measurement checks (same rules as verified send2data.py)
        if distance_status != self.VALID_STATUS:
            return None

        if not self.MIN_RANGE_M <= distance_m <= self.MAX_RANGE_M:
            return None

        return {
            "module_id": module_id,
            "system_time_ms": system_time_ms,
            "distance_mm": distance_mm,
            "distance_m": distance_m,
            "distance_cm": round(distance_m * 100, 2),
            "signal_strength": signal_strength,
            "precision": precision,
            "status": distance_status,
        }

    def read_measurement(self, timeout=3):
        """
        Read until a valid measurement is received or timeout expires.

        Kept for compatibility with older scripts. Prefer `read_frame()` inside
        a sampling loop for production captures.
        """
        start = time.monotonic()
        frames_received = 0

        while time.monotonic() - start < timeout:
            sample = self.read_frame()
            if sample is None:
                continue

            frames_received += 1
            return sample

        raise TimeoutError(
            f"No valid SEN0648 measurement received within {timeout}s "
            f"(frames accepted: {frames_received})"
        )

    def close(self):
        if self.ser.is_open:
            self.ser.close()
            print("[TOF] Connection closed")
