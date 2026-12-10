# Raspberry Pi �?" Tree Sensor Script

This script runs on the **Raspberry Pi**. It:
1. Connects to the Pixhawk flight controller and **waits for a CH6 trigger** (FlySky switch).
2. When CH6 is toggled ON, collects **5 seconds of valid ToF readings** and selects the **minimum-distance** reading (most stable tree distance).
3. Reads the tree's **GPS location** from the Pixhawk (lat/lon/altitude MSL) for that capture.
4. Captures a photo from the Pi camera.
5. **POSTs** the reading to the backend (or runs in dry-run mode with no upload).

`send_data.py` is the **production uploader**. `send2data.py` is the **local/test reference** script (CSV output, includes a terminal DBH prompt) used to verify sensor readings.

## Files

| File | What it does |
|---|---|
| `send_data.py` | **Production** script: CH6 trigger + 5s ToF capture + camera + GPS + backend upload |
| `send2data.py` | **Test/reference** script: CH6 trigger + 5s ToF capture + GPS + terminal DBH + CSV output |
| `tof_sensor.py` | SEN0648 / NLink_TOFSense_Frame0 ToF decoder |
| `camera.py` | Raspberry Pi camera capture helper |
| `pixhawk.py` | Pixhawk/MAVLink helper utilities |
| `requirements.txt` | Python dependencies |
| `.env.example` | Example configuration (copy to `.env`) |

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env     # Mac/Linux
copy .env.example .env   # Windows
```

Edit `.env` with your real values.

## Running (production)

```bash
python send_data.py
```

The script will:
- connect to Pixhawk, ToF sensor, and camera
- wait for CH6 OFF then ON
- on CH6 ON: capture 5 seconds of valid ToF samples, pick the minimum distance, capture a photo, read GPS, then upload

## Running (test/reference)

```bash
python send2data.py
```

This script saves measurements to `tree_measurements.csv` and **asks for DBH in the terminal** (for local verification only).

## DBH (important)

- **Production (`send_data.py`) does NOT ask for DBH and does NOT send DBH.**
- **DBH is entered from the frontend dashboard** after the record is uploaded (used for CO2 calculation).

## Tree ID (production)

`send_data.py` auto-generates tree IDs as `T001`, `T002`, ... using a local counter file (`TREE_COUNTER_FILE`).  
The counter is advanced only after a successful capture/upload (or successful dry-run capture). This avoids manual typing on-device.

## ToF measurement behavior (production)

To match the verified `send2data.py` logic:
- valid 16-byte ToF frames are decoded (`0x57 0x00`, checksum, status=valid, range 0.05�?"50.0 m)
- samples are collected for `CAPTURE_DURATION` seconds after CH6 trigger
- the **minimum distance** sample is selected
- that distance is sent to the backend as `tofMeasurement` in **centimetres** (frontend converts to metres for display)

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `API_URL` | �?" | Backend base URL (e.g. `http://192.168.1.100:3001`) |
| `DEVICE_SECRET` | �?" | Must match backend `DEVICE_SECRET` |
| `MAVLINK_PORT` | `/dev/ttyAMA0` | Pixhawk serial port |
| `MAVLINK_BAUD` | `57600` | Pixhawk baud rate (`send2data.py` test script uses `115200`) |
| `TOF_PORT` | `/dev/ttyUSB0` | ToF sensor serial port |
| `TOF_BAUD` | `921600` | ToF baud rate |
| `CH6_THRESHOLD` | `1800` | CH6 PWM threshold (>= triggers capture) |
| `CAPTURE_DIR` | `/home/raspberrypi/drone_scripts/captures` | Local image/counter storage folder |
| `API_TIMEOUT` | `30` | Backend request timeout (seconds) |
| `CAPTURE_DURATION` | `5` | ToF sampling window in seconds |
| `TREE_ID_PREFIX` | `T` | Prefix for auto tree IDs |
| `TREE_COUNTER_FILE` | `<CAPTURE_DIR>/tree_counter.txt` | Persistent counter for next tree number |
| `GPS_TIMEOUT` | `10` | (Legacy/optional) GPS wait setting |
| `REQUIRE_GPS` | `false` | If `true`, skip upload when no GPS fix is available |
| `ENABLE_UPLOAD` | `false` | Dry run when `false`; uploads when `true` |

## Notes

- Run with `ENABLE_UPLOAD=false` first to confirm the terminal shows the correct TOF distance and tree ID before creating DB records.
- The backend stores `tofMeasurement` in **cm** (same contract as before). The frontend displays it in metres.
