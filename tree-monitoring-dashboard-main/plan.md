# Plan: Align code with `send2data.py` (TOF + Tree ID fix)

> Status: **Code-complete / checks passed** (hardware validation pending)
> Last updated: 2026-12-10

## Goal
- Fix two production issues: **TOF readings not stored correctly in DB** and **tree IDs not stored correctly**.
- Use `raspberry-pi/send2data.py` as the source-of-truth (user-verified: terminal outputs are perfect).
- Update the rest of the code (Pi production script, backend, frontend/docs as needed) to match `send2data.py`.

## Confirmed decisions / constraints
- `send2data.py` is the reference for correct TOF reading + tree ID behavior.
- `send2data.py` may include a **terminal DBH input** for local testing. **Production must NOT prompt for DBH**; DBH is entered from the frontend dashboard (existing behavior) and is not sent by the Pi.
- Capture flow must be triggered by **FlySky CH6 (Pixhawk RC)**: arm on CH6 OFF, capture+send once on CH6 ON, then wait for OFF before next capture. (Already present in `send2data.py` and `send_data.py`.)
- Keep GPS/location handling working (optional location; respect `REQUIRE_GPS`).
- Keep backend/frontend contract stable unless a change is required: `tofMeasurement` is stored as **cm (number)**; frontend displays metres as `tofMeasurement / 100`.

## Source-of-truth (`send2data.py`) - extracted behavior
- [x] Read `send2data.py` and documented verified behavior.
- TOF: decode 16-byte `NLink_TOFSense_Frame0` frames (`0x57 0x00`), checksum, `distance_status == 1`, range `0.05-50.0 m`. Read continuously for **5 seconds** after CH6 trigger, collect valid samples, pick the sample with **minimum TOF distance** (`min(samples, key=distance)`). Use the altitude/GPS captured alongside that selected sample.
- Tree ID: auto-increment `T001`, `T002`, ... (`T{n:03d}`) determined from existing CSV rows (next = max existing + 1).
- Trigger: Pixhawk MAVLink (`/dev/ttyAMA0`, 115200), wait heartbeat, establish ground reference from `GLOBAL_POSITION_INT.relative_alt`. Detect CH6 rising edge (`chan6_raw >= 1800`).
- GPS: lat/lon from `GLOBAL_POSITION_INT` (`lat/lon / 1e7`), relative altitude from `relative_alt/1000`.
- DBH: **manual terminal input** (`input("Enter tree DBH (cm): ")`) - test-only; saved to CSV. Must NOT exist in production upload script.
- Output: saves CSV row; (no backend upload in this script).

## Mapping (target)
- `treeId`: `T001` format string (auto, no manual prompt in production) -> backend `treeId` (string) -> frontend displays as-is.
- `tofMeasurement`: selected min TOF distance converted to **cm** (`min_tof_m * 100`) -> backend `tofMeasurement` (Number, cm) -> frontend shows `m` as `/100`.
- `latitude/longitude`: decimal degrees from GPS -> backend optional fields.
- `altitude`: GPS altitude in metres MSL (`alt/1000`) for backend (keeps existing contract); `send2data.py` uses relative alt for height calc (CSV-only) - do not break backend contract.
- `dbh_cm`: terminal-only in `send2data.py`; frontend-only in production.

## Work plan

### 1. Baseline & mapping
- [x] Read `send2data.py` and document verified behavior.
- [x] Define field/unit mapping.

### 2. Raspberry Pi - production `send_data.py` aligned to `send2data.py`
- [x] Use CH6 trigger (kept rising-edge OFF->ON, aligned default threshold to 1800, configurable).
- [x] Replace single-read TOF with 5-second capture window: collect valid TOF samples, select minimum-distance sample (same as `send2data.py`).
- [x] Auto-generate tree ID as `T###` (persistent counter file) instead of fixed `TREE_ID` env default.
- [x] On trigger: capture 5s TOF window (with live GPS updates) -> take camera photo -> build record using min-TOF sample + paired GPS -> upload to backend (no DBH prompt).
- [x] Keep `ENABLE_UPLOAD` dry-run and `REQUIRE_GPS` behavior.
- [x] Log accepted TOF (m/cm), treeId, GPS, and exact payload values.

### 3. Raspberry Pi - TOF decoder support
- [x] Update `tof_sensor.py` to support the verified frame-reading approach (`read_frame()` for continuous sampling + compatible `read_measurement()`).

### 4. Raspberry Pi - `send2data.py` (test script)
- [x] Confirmed CH6 trigger already present in provided version (saved as-is).
- [x] Kept as test/reference script (includes terminal DBH prompt by design); no DBH prompt added to production.

### 5. DBH handling
- [x] DBH terminal prompt stays in `send2data.py` only.
- [x] Confirmed `send_data.py` has no DBH prompt and sends no DBH.
- [x] Frontend DBH/CO2 flow unchanged.

### 6. Backend alignment
- [x] Verified backend accepts `T###` string treeId and numeric cm `tofMeasurement`; no backend code change needed.

### 7. Frontend alignment
- [x] Confirmed frontend contract unchanged (displays `tofMeasurement/100` m, shows treeId as-is); no frontend code change needed.

### 8. Docs / config
- [x] Updated `raspberry-pi/.env.example`, `raspberry-pi/README.md`, and root `README.md`.

### 9. Verification
- [x] Python scripts compile (`py_compile`) - passed.
- [x] Backend syntax checks passed (`node --check` on server/config/routes/controller/model/middleware). No automated test script defined.
- [x] Frontend `npm run lint` + `npm run build` passed.
- [x] Manual sanity: payload shape matches backend expectations (`treeId`, `tofMeasurement` cm, optional lat/lon/altitude, image).

## Progress log
- 2026-12-10: Plan created. Inspected current code.
- 2026-12-10: Received `send2data.py` content from user. Extracted verified TOF/treeId/CH6/DBH behavior and updated plan. Starting implementation.

- 2026-12-10: Implemented production alignment - rewrote `send_data.py` (5s min-distance TOF window, auto `T###` counter, CH6 rising-edge, no DBH), updated `tof_sensor.py` decoder, saved `send2data.py` reference, updated env/docs. `py_compile` passed.
- 2026-12-10: Ran remaining non-hardware checks - frontend lint/build passed; backend Node syntax checks passed. Hardware test still pending (user will run later).
