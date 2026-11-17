
import os
import time
from datetime import datetime
from pathlib import Path

from picamera2 import Picamera2


class TreeCamera:

    def __init__(self, capture_dir):

        self.capture_dir = Path(capture_dir)
        self.capture_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.camera = Picamera2()

        config = self.camera.create_still_configuration()

        self.camera.configure(config)
        self.camera.start()

        # Allow camera sensor to stabilize
        time.sleep(2)

        print("[CAMERA] Initialized successfully")

    def capture(self):

        filename = (
            "tree_"
            + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            + ".jpg"
        )

        image_path = self.capture_dir / filename

        self.camera.capture_file(str(image_path))

        if not image_path.exists():
            raise RuntimeError("Camera capture failed")

        print(f"[CAMERA] Saved: {image_path}")

        return str(image_path)

    def close(self):

        self.camera.stop()
        self.camera.close()
