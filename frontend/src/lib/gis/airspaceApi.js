// Client for the skywatcher-specific GIS endpoints (server/backend/gis_wiring.py):
// time-filtered polygon query/export, time-in-AOI for ADS-B tracks, the what-if zone
// scenario and per-feature history. The producer-agnostic calls (catalog, identify,
// search) live in gisApi.js, which is mirrored from spiderweb-pr.

async function readJson(response) {
  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') detail = `${detail}: ${body.detail}`
    } catch { /* non-JSON error body */ }
    throw new Error(detail)
  }
  return response.json()
}

/** `<input type="datetime-local">` value -> UTC ISO string, or null when empty/invalid. */
export function toUtcIso(localValue) {
  if (!localValue) return null
  const date = new Date(`${localValue}${localValue.length === 16 ? ':00' : ''}Z`)
  return Number.isNaN(date.getTime()) ? null : date.toISOString().replace('.000Z', 'Z')
}

/** `{start, end}` in UTC, or undefined when neither bound is set. */
export function timeRangeFrom(start, end) {
  const range = { start: toUtcIso(start), end: toUtcIso(end) }
  return range.start || range.end ? range : undefined
}

export function polygonGeometry(polygon) {
  return { type: 'polygon', geojson: polygon.geometry }
}

export function createAirspaceClient(apiBase, fetchImpl = (url, init) => fetch(url, init)) {
  const post = (path, body) => fetchImpl(`${apiBase}/gis${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const area = (polygon, timeRange) => ({
    geometry: polygonGeometry(polygon),
    ...(timeRange ? { time_range: timeRange } : {}),
  })
  return {
    async queryArea(polygon, layers, timeRange) {
      return readJson(await post('/query', { contract_version: 'gis-query/1.0', ...area(polygon, timeRange), layers }))
    },
    async exportArea(polygon, layers, format, timeRange) {
      const response = await post('/export', { contract_version: 'gis-query/1.0', ...area(polygon, timeRange), layers, format })
      if (!response.ok) await readJson(response)
      return response.blob()
    },
    async tracksInArea(polygon, timeRange) {
      return readJson(await post('/tracks/aoi', area(polygon, timeRange)))
    },
    async whatIfZone(polygon, timeRange, pointLayers) {
      return readJson(await post('/scenario', { ...area(polygon, timeRange), ...(pointLayers ? { point_layers: pointLayers } : {}) }))
    },
    async history(layerId, featureId) {
      const path = `${apiBase}/gis/features/${encodeURIComponent(layerId)}/${encodeURIComponent(featureId)}/history`
      return readJson(await fetchImpl(path))
    },
  }
}
