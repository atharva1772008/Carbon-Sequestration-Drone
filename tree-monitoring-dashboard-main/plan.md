# Plan: Add Tree Location (GPS from Pixhawk) to Tree Monitor

> Status: **All decisions confirmed. Awaiting final approval before code changes.**
> Display decision: **Embedded interactive map (Leaflet)**.

## 1. Objective

Capture the **GPS location of each tree** from the Pixhawk flight controller (via MAVLink on the Raspberry Pi), send it through the existing backend API, store it in MongoDB, and display it on the dashboard — including an **embedded interactive map** with a pin per tree.

The "one more detail" requested is the **tree location**, sent as GPS readings from the drone's Pixhawk.

Current record saved to DB:
```
treeId, tofMeasurement, imageName, createdAt, updatedAt
```
Target record:
```
treeId, tofMeasurement, imageName,
latitude, longitude, altitude,          <-- NEW (GPS location, MSL metres)
createdAt, updatedAt
```

---

## 2. Current Architecture (relevant flow)

1. `raspberry-pi/send_data.py`
   - Connects to Pixhawk over MAVLink, waits for **CH6** RC trigger.
   - Reads **TOF** sensor (`tof_sensor.py`), captures photo (`camera.py`).
   - POSTs `multipart/form-data` to `POST /api/tree/data` with `treeId`, `tofMeasurement`, `image`.
   - Note: `pixhawk.py` exists as a helper class but `send_data.py` currently uses its **own inline** MAVLink functions (`connect_pixhawk`, `wait_for_ch6`).
2. Backend
   - `routes/tree.js` → `apiKeyAuth` (`X-Secret-Key`) → `multer` upload → `treeController.js`.
   - `models/TreeData.js` (Mongoose schema).
3. Frontend
   - `App.jsx` polls `GET /api/tree/data` every 10s.
   - Renders a **7-column** table (`colSpan = 7` in loading/error/empty states).
   - Computes CO₂ from user-entered DBH (unrelated to location).

---

## 3. Backend Changes

### 3.1 Model — `backend/src/models/TreeData.js`
Add optional fields (all `default: null` so existing records and existing Pi clients keep working):

| Field | Type | Rule |
|---|---|---|
| `latitude` | Number | min `-90`, max `90` |
| `longitude` | Number | min `-180`, max `180` |
| `altitude` | Number | meters above MSL (no range restriction) |

> Only lat/lon/alt are stored. GPS fix quality is used **on the Pi** to decide whether a reading is valid, but is **not persisted**.

### 3.2 Controller — `backend/src/controllers/treeController.js`
In `addTreeData`:
- Read `latitude`, `longitude`, `altitude` from `req.body`.
- Parse with `parseFloat`; treat empty/missing as `null`.
- Validation:
  - If **either** `latitude` or `longitude` is provided, **both** must be present → else `400`.
  - `latitude` within `[-90, 90]`, `longitude` within `[-180, 180]` → else `400`.
  - Invalid non-numeric values → `400`.
- Persist the values (set `null` when absent).
- Keep the existing required checks for `treeId` and `tofMeasurement` unchanged.

In `getAllTreeData`:
- Include `latitude`, `longitude`, `altitude` in each mapped record.

### 3.3 API contract (updated)

`POST /api/tree/data` — `multipart/form-data`, header `X-Secret-Key`:

| Field | Type | Required | Description |
|---|---|---|---|
| `treeId` | string | ✅ | Tree identifier |
| `tofMeasurement` | number | ✅ | TOF distance in cm |
| `image` | file | ❌ | Photo |
| `latitude` | number | ❌ | Decimal degrees, `-90..90` |
| `longitude` | number | ❌ | Decimal degrees, `-180..180` |
| `altitude` | number | ❌ | Meters above mean sea level |

- If `latitude`/`longitude` are omitted → record saved with `null` location (backward compatible).
- If one is provided without the other, or out of range → `400 Bad Request`.

`GET /api/tree/data` — each record now also returns `latitude`, `longitude`, `altitude` (`null` when absent).

### 3.4 Docs
- Update `backend/README.md` (POST body table, model description, response).
- Update root `README.md` (`APIs`, POST fields, example responses, env vars).
- No `.env` changes required for the backend.

---

## 4. Raspberry Pi Changes

### 4.1 `raspberry-pi/pixhawk.py` — add GPS reader
Add a method `get_gps_position(timeout=10)` to the `Pixhawk` class:
- Request the position stream from the flight controller:
  ```python
  master.mav.request_data_stream_send(
      master.target_system, master.target_component,
      mavutil.mavlink.MAV_DATA_STREAM_POSITION, 5, 1)
  ```
- Listen for `GPS_RAW_INT` (preferred) with a fallback to `GLOBAL_POSITION_INT`.
- Accept only `fix_type >= 3` (3D fix); `< 3` is ignored (used for validation only, not stored).
- Convert units:
  - `lat`, `lon` are `deg × 1e7` → divide by `1e7`.
  - `alt` is millimetres → divide by `1000` (metres MSL).
- Return:
  ```python
  { "latitude": ..., "longitude": ..., "altitude": ... }
  ```
- Return `None` on timeout or insufficient fix.

### 4.2 `raspberry-pi/send_data.py` — include GPS in the payload
- Add a `read_gps(master)` helper (consistent with the file's existing inline MAVLink helpers), **or** reuse `pixhawk.Pixhawk`.
- After TOF + camera capture and before upload, fetch GPS:
  - On success: add `latitude`, `longitude`, `altitude` to the `data` dict.
  - On failure: log a clear warning.
    - `REQUIRE_GPS=false` (default): upload **without** location (API allows null).
    - `REQUIRE_GPS=true`: abort this capture and send nothing.
- New env vars (documented in `.env.example`):
  - `GPS_TIMEOUT` (default `10`, seconds)
  - `REQUIRE_GPS` (default `false`)
  - `GPS_STREAM_RATE_HZ` (optional, default `5`)
- Keep `ENABLE_UPLOAD` dry-run behavior intact (in dry-run, still print the GPS reading).

### 4.3 `raspberry-pi/.env.example` — create (currently missing)
Document all Pi vars, including the new GPS ones:
`API_URL`, `DEVICE_SECRET`, `TREE_ID`, `MAVLINK_PORT`, `MAVLINK_BAUD`, `TOF_PORT`,
`TOF_BAUD`, `CH6_THRESHOLD`, `CAPTURE_DIR`, `API_TIMEOUT`, `ENABLE_UPLOAD`,
`GPS_TIMEOUT`, `REQUIRE_GPS`, `GPS_STREAM_RATE_HZ`.

> The root README already tells users to `cp .env.example .env` in the Pi folder, but the file does not exist — this fixes that gap.

---

## 5. Frontend Changes — Embedded Map

### 5.1 Dependencies — `frontend/package.json`
- Add **`leaflet`** (`^1.9`) and **`react-leaflet`** (v5, React 19 compatible).
- Import Leaflet CSS once (`import 'leaflet/dist/leaflet.css'` in `main.jsx`).
- Marker icons: use **`CircleMarker`** (no image assets) **or** configure `L.Icon.Default` icon URLs — avoids the classic missing-marker-icon bug under Vite.

### 5.2 New component — `frontend/src/TreeMap.jsx`
- Render a `<MapContainer>` with a tile layer and one marker per record that has valid `latitude`/`longitude`.
- Tiles: keyless **OpenStreetMap** standard tiles (`https://tile.openstreetmap.org/{z}/{x}/{y}.png`) with proper attribution. CARTO raster tiles now require a free API key, so they are not used for the keyless demo.
- Fit the map view to all markers (`bounds`), or center on the newest reading if only one.
- Marker `<Popup>` shows: tree ID, TOF distance, coordinates, altitude (MSL), and the tree image thumbnail if present.
- Show a friendly "No location data yet" placeholder when no valid coordinates exist.

### 5.3 `frontend/src/App.jsx`
- Add a **"Tree Locations"** map card (reuse the glass `table-card` styling) above the sensor table.
- Add a **Location** column to the table showing `lat, lon` (6 dp) + altitude; `—` when null.
- Update loading/error/empty `colSpan` from **7 → 8**.
- (Optional) Add a **"Located Trees"** stat card = rows with a non-null location.

### 5.4 `frontend/src/index.css`
- Add `.map-card`, `.tree-map` (fixed height ~420px, rounded, responsive), `.map-empty`, and `.location-cell` / `.location-coords` / `.location-empty` styles.
- `frontend/src/App.css` is unused template CSS (not imported); **no changes** there.

---

## 6. Files To Be Modified

**Backend**
- `backend/src/models/TreeData.js`
- `backend/src/controllers/treeController.js`
- `backend/README.md`

**Raspberry Pi**
- `raspberry-pi/pixhawk.py`
- `raspberry-pi/send_data.py`
- `raspberry-pi/.env.example` *(new)*

**Frontend**
- `frontend/package.json` (+ lockfile via install)
- `frontend/src/TreeMap.jsx` *(new)*
- `frontend/src/App.jsx`
- `frontend/src/main.jsx` (Leaflet CSS import)
- `frontend/src/index.css`

**Docs**
- `README.md` (root)

*No DB migration needed — Mongoose optional fields default to `null`.*

---

## 7. Verification Plan

**Backend** (with MongoDB running)
- POST with GPS via curl → `201`, `GET` returns matching lat/lon/alt.
- POST without GPS → `201`, location fields `null` (backward compatible).
- POST with only `latitude` (no `longitude`) → `400`.
- POST with out-of-range lat/lon → `400`.

**Frontend**
- `npm install` succeeds; `npm run lint` (oxlint) and `npm run build` pass.
- Table shows Location column; embedded map renders pins for records with GPS; empty state otherwise.

**Raspberry Pi**
- `python -m py_compile send_data.py pixhawk.py tof_sensor.py camera.py` passes.
- On hardware: confirm CH6 trigger → TOF → camera → GPS fix ≥ 3 → upload; verify DB + dashboard.
- Test with `ENABLE_UPLOAD=false` dry run first to validate GPS parsing without creating records.

---

## 8. Confirmed Decisions

1. **Location = Pixhawk GPS at capture time** (drone position ≈ tree location). ✅
2. **Coordinate source**: `GPS_RAW_INT`, require `fix_type >= 3`; fallback `GLOBAL_POSITION_INT`. ✅
3. **Altitude**: store **MSL metres**. ✅
4. **Location optional**: missing GPS → upload proceeds, fields saved as `null`. ✅ (`REQUIRE_GPS` default `false`.)
5. **Stored fields**: only `latitude`, `longitude`, `altitude` (no fix/satellite metadata). ✅
6. **Map display**: **embedded interactive Leaflet map** with a pin per tree. ✅

---

## 9. Out of Scope

- No changes to authentication (`X-Secret-Key`) or image upload behavior.
- No geospatial indexing / clustering / heatmaps (basic pins only).
- Actual hardware execution cannot be done in this environment; Pi changes will be syntax-checked only.

---

## 10. Approval

**Awaiting final go-ahead.** Once approved, I will implement in this order:
1. Backend model + controller + docs
2. Raspberry Pi GPS reader + payload
3. Frontend: dependencies, embedded map component, table column, styles
4. Install deps + lint / build / syntax verification
