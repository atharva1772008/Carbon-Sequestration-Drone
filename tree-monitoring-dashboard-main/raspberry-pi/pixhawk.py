
import time
from pymavlink import mavutil


class Pixhawk:
    def __init__(
        self,
        port="/dev/ttyAMA0",
        baud=57600,
        threshold=1500
    ):
        self.threshold = threshold

        print(f"[PIXHAWK] Connecting to {port}...")

        self.connection = mavutil.mavlink_connection(
            port,
            baud=baud,
            autoreconnect=True
        )

        self.connection.wait_heartbeat(timeout=30)

        print("[PIXHAWK] Heartbeat received")
        print(
            f"[PIXHAWK] System: "
            f"{self.connection.target_system}"
        )

        # Start disarmed. We require a confirmed OFF
        # state before accepting the first activation.
        self.armed = False

    def wait_for_trigger(self):
        while True:
            message = self.connection.recv_match(
                type=["RC_CHANNELS", "RC_CHANNELS_RAW"],
                blocking=True,
                timeout=2
            )

            if message is None:
                print("[PIXHAWK] Waiting for RC data...")
                continue

            channel_value = getattr(
                message,
                "chan6_raw",
                0
            )

            # Ignore unavailable / invalid channel readings
            if channel_value in (0, 65535):
                continue

            is_on = channel_value >= self.threshold

            print(
                f"[PIXHAWK] CH6: {channel_value}"
            )

            # OFF -> arm the next trigger
            if not is_on:
                if not self.armed:
                    print("[PIXHAWK] Trigger armed")

                self.armed = True

            # ON -> trigger exactly once
            elif is_on and self.armed:
                self.armed = False

                print("[PIXHAWK] CH6 ACTIVATED")

                return channel_value

    def get_gps_position(self, timeout=10):
        """Return the latest GPS position as a dict, or None.

        Requires a 3D fix or better (GPS_RAW_INT fix_type >= 3).
        Latitude/longitude are returned in decimal degrees and
        altitude in metres above mean sea level.
        """

        # Ask the flight controller to stream position data
        try:
            self.connection.mav.request_data_stream_send(
                self.connection.target_system,
                self.connection.target_component,
                mavutil.mavlink.MAV_DATA_STREAM_POSITION,
                5,
                1
            )
        except Exception as error:
            print(f"[PIXHAWK] Could not request position stream: {error}")

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            message = self.connection.recv_match(
                type=["GPS_RAW_INT", "GLOBAL_POSITION_INT"],
                blocking=True,
                timeout=1
            )

            if message is None:
                continue

            # GPS_RAW_INT carries fix quality; require a 3D fix or better
            if message.get_type() == "GPS_RAW_INT":
                fix_type = getattr(message, "fix_type", 0)

                if fix_type < 3:
                    continue

            lat_e7 = getattr(message, "lat", 0)
            lon_e7 = getattr(message, "lon", 0)

            # Skip empty / unset coordinates
            if lat_e7 == 0 and lon_e7 == 0:
                continue

            return {
                "latitude": lat_e7 / 1e7,
                "longitude": lon_e7 / 1e7,
                "altitude": getattr(message, "alt", 0) / 1000.0
            }

        return None
