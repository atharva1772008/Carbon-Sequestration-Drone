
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
