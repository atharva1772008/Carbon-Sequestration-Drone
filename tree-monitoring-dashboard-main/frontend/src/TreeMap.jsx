import { MapContainer, TileLayer, CircleMarker, Popup } from 'react-leaflet'

// Keyless OpenStreetMap tiles (no API key required).
const TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'

const TILE_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

function hasLocation(row) {
  return (
    row.latitude !== null &&
    row.latitude !== undefined &&
    row.longitude !== null &&
    row.longitude !== undefined &&
    Number.isFinite(Number(row.latitude)) &&
    Number.isFinite(Number(row.longitude))
  )
}

export default function TreeMap({ data }) {
  const points = (data || []).filter(hasLocation)

  if (points.length === 0) {
    return (
      <div className="map-empty">
        <span className="map-empty-icon">🛰️</span>
        <div className="map-empty-text">No location data yet</div>
        <div className="map-empty-sub">
          Tree locations will appear here once the drone sends GPS readings.
        </div>
      </div>
    )
  }

  const positions = points.map((row) => [
    Number(row.latitude),
    Number(row.longitude),
  ])

  const mapProps =
    positions.length === 1
      ? { center: positions[0], zoom: 17 }
      : { bounds: positions, boundsOptions: { padding: [40, 40] } }

  return (
    <MapContainer className="tree-map" scrollWheelZoom {...mapProps}>
      <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} maxZoom={19} />

      {points.map((row) => (
        <CircleMarker
          key={row._id}
          center={[Number(row.latitude), Number(row.longitude)]}
          radius={9}
          pathOptions={{
            color: '#22c55e',
            fillColor: '#22c55e',
            fillOpacity: 0.65,
            weight: 2,
          }}
        >
          <Popup>
            <div className="map-popup">
              <strong>🌳 {row.treeId}</strong>
              <div>TOF: {(Number(row.tofMeasurement) / 100).toFixed(2)} m</div>
              {row.co2 !== null && row.co2 !== undefined && (
                <div>
                  CO₂ stored: {(row.co2 / 1000).toFixed(3)} t
                </div>
              )}
              <div>Lat: {Number(row.latitude).toFixed(6)}</div>
              <div>Lon: {Number(row.longitude).toFixed(6)}</div>
              {row.altitude !== null && row.altitude !== undefined && (
                <div>Alt: {Number(row.altitude).toFixed(2)} m MSL</div>
              )}
              {row.imageUrl && (
                <img src={row.imageUrl} alt={`Tree ${row.treeId}`} />
              )}
            </div>
          </Popup>
        </CircleMarker>
      ))}
    </MapContainer>
  )
}
