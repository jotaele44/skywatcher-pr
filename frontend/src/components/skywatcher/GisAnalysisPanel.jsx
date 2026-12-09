import { useEffect, useMemo, useState } from 'react'
import { drawPolygonCollection, formatArea, polygonFromVertices, ringAreaM2 } from '@/lib/gis/measure'
import { googleMapsPointUrl } from '@/lib/gis/externalLinks'
import { timeRangeFrom } from '@/lib/gis/airspaceApi'

const DRAW_SOURCE = 'gis-analysis-draw'
const EMPTY = { type: 'FeatureCollection', features: [] }
/** @type {Record<string, any>} */
const IDLE = { status: 'idle' }

export const GIS_MODES = ['identify', 'query', 'aoi', 'whatif']
const MODE_LABELS = { identify: 'Identify', query: 'Polygon query', aoi: 'Time in area', whatif: 'What-if zone' }
const DRAW_MODES = ['query', 'aoi', 'whatif']

function ensureDrawLayers(map) {
  if (map.getSource(DRAW_SOURCE)) return
  map.addSource(DRAW_SOURCE, { type: 'geojson', data: EMPTY })
  map.addLayer({ id: `${DRAW_SOURCE}-fill`, type: 'fill', source: DRAW_SOURCE, filter: ['==', '$type', 'Polygon'], paint: { 'fill-color': '#38bdf8', 'fill-opacity': 0.15 } })
  map.addLayer({ id: `${DRAW_SOURCE}-line`, type: 'line', source: DRAW_SOURCE, paint: { 'line-color': '#38bdf8', 'line-width': 2, 'line-dasharray': [2, 1] } })
  map.addLayer({ id: `${DRAW_SOURCE}-points`, type: 'circle', source: DRAW_SOURCE, filter: ['==', '$type', 'Point'], paint: { 'circle-radius': 4, 'circle-color': '#38bdf8' } })
}

function errorMessage(error) {
  return error instanceof Error ? error.message : String(error)
}

function download(blob, name) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.click()
  URL.revokeObjectURL(url)
}

/**
 * GIS analysis tools over the skywatcher GIS API: identify, polygon query with a time
 * range, time-in-area for ADS-B tracks, and the what-if zone scenario. `catalog` is the
 * gis-layer-catalog/1.0 document; `client` and `airspace` are the clients from
 * lib/gis/gisApi.js and lib/gis/airspaceApi.js.
 */
export function useGisAnalysis({ mapRef, mapReady, client, airspace, catalog, interactionLockRef, onActivate }) {
  const [mode, setModeState] = useState('off')
  const [vertices, setVertices] = useState([])
  const [chosen, setChosen] = useState(null)
  const [timeStart, setTimeStart] = useState('')
  const [timeEnd, setTimeEnd] = useState('')
  const [identifyState, setIdentifyState] = useState(IDLE)
  const [result, setResult] = useState(IDLE)
  const [exportError, setExportError] = useState(null)

  const layers = useMemo(
    () => (catalog?.layers ?? []).filter((layer) => layer.status !== 'blocked' && layer.data_available !== false),
    [catalog],
  )
  const layerIds = chosen ?? layers.filter((layer) => layer.default_visible).map((layer) => layer.layer_id)
  const exportable = (layerId) => layers.find((layer) => layer.layer_id === layerId)?.exportable === true

  const setMode = (next) => {
    setModeState(next)
    setVertices([])
    setIdentifyState(IDLE)
    setResult(IDLE)
    setExportError(null)
    if (next !== 'off') onActivate?.()
  }
  const toggleLayer = (layerId) =>
    setChosen((current) => {
      const base = current ?? layerIds
      return base.includes(layerId) ? base.filter((id) => id !== layerId) : [...base, layerId]
    })

  if (interactionLockRef) interactionLockRef.current = interactionLockRef.current || mode !== 'off'

  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady) return undefined
    ensureDrawLayers(map)
    map.getSource(DRAW_SOURCE)?.setData(vertices.length ? drawPolygonCollection(vertices) : EMPTY)
    return undefined
  }, [mapRef, mapReady, vertices])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady || mode === 'off') return undefined
    const canvas = map.getCanvas()
    const previous = canvas.style.cursor
    canvas.style.cursor = 'crosshair'
    const onClick = (event) => {
      const { lng, lat } = event.lngLat
      if (mode === 'identify') {
        setIdentifyState({ status: 'loading' })
        client.identify(lng, lat, layerIds)
          .then((data) => setIdentifyState({ status: 'ready', data }))
          .catch((error) => setIdentifyState({ status: 'error', message: errorMessage(error) }))
        return
      }
      setVertices((current) => [...current, [lng, lat]])
      setResult(IDLE)
    }
    map.on('click', onClick)
    return () => {
      map.off('click', onClick)
      canvas.style.cursor = previous
    }
    // layerIds is derived from catalog + chosen; the handler must see the current selection.
  }, [mapRef, mapReady, mode, client, JSON.stringify(layerIds)])

  const polygon = polygonFromVertices(vertices)
  const timeRange = timeRangeFrom(timeStart, timeEnd)

  const run = () => {
    if (!polygon) return
    setResult({ status: 'loading' })
    setExportError(null)
    const request = mode === 'query'
      ? airspace.queryArea(polygon, layerIds, timeRange)
      : mode === 'aoi'
        ? airspace.tracksInArea(polygon, timeRange)
        : airspace.whatIfZone(polygon, timeRange)
    request
      .then((data) => setResult({ status: 'ready', mode, data }))
      .catch((error) => setResult({ status: 'error', message: errorMessage(error) }))
  }

  const exportQuery = (format) => {
    if (!polygon || result.status !== 'ready' || result.mode !== 'query') return
    const ids = layerIds.filter(exportable)
    airspace.exportArea(polygon, ids, format, timeRange)
      .then((blob) => download(blob, `skywatcher-gis-query.${format}`))
      .catch((error) => setExportError(errorMessage(error)))
  }

  return {
    mode, setMode, layers, layerIds, toggleLayer, exportable,
    vertices, areaM2: vertices.length >= 3 ? ringAreaM2(vertices) : 0,
    clearVertices: () => { setVertices([]); setResult(IDLE) },
    timeStart, setTimeStart, timeEnd, setTimeEnd,
    identifyState, result, exportError, run, exportQuery, canRun: Boolean(polygon),
  }
}

function formatValue(value) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function IdentifyReadout({ state }) {
  if (state.status === 'idle') return <p className="mt-1.5 text-slate-400">Click the map to identify features in the selected layers.</p>
  if (state.status === 'loading') return <p className="mt-1.5 text-slate-400">Identifying…</p>
  if (state.status === 'error') return <p role="alert" className="mt-1.5 text-red-300">Identify failed: {state.message}</p>
  const { point, hits, location = {} } = state.data
  const zones = location.inside_zones ?? []
  const corridors = location.inside_corridors ?? []
  return (
    <div className="mt-1.5 space-y-1 text-slate-400">
      <p>
        {point.lat.toFixed(5)}, {point.lon.toFixed(5)} ·{' '}
        <a className="underline" href={googleMapsPointUrl(point.lon, point.lat)} target="_blank" rel="noreferrer noopener">Google Maps</a>
      </p>
      <p>Municipio: {location.municipio ? `${formatValue(location.municipio.name)} (${formatValue(location.municipio.id)})` : '—'}</p>
      <p>Inside modelled zones: {zones.length ? zones.map((zone) => zone.name ?? zone.id).join(', ') : 'none'}</p>
      <p>Inside corridors: {corridors.length ? corridors.map((corridor) => corridor.name ?? corridor.id).join(', ') : 'none'}</p>
      {location.zones_note && <p className="text-[10px]">{location.zones_note}</p>}
      {hits.length === 0 && <p>No features within {state.data.tolerance_m} m.</p>}
      {hits.map((hit, index) => (
        <details key={`${hit.layer_id}-${hit.feature_id ?? index}`} open={index === 0}>
          <summary>{hit.layer_id} · {hit.feature_id ?? 'unidentified'} · {hit.distance_m} m</summary>
          <dl>
            {Object.entries(hit.properties).map(([key, value]) => (
              <div key={key}><dt className="inline text-slate-400">{key}: </dt><dd className="inline text-slate-200">{formatValue(value)}</dd></div>
            ))}
          </dl>
        </details>
      ))}
      <p className="text-[10px]">Spatial relation only · evidence {state.data.evidence_state}</p>
    </div>
  )
}

function QueryReadout({ data, exportable, onExport, exportError }) {
  const anyExportable = data.layers.some((layer) => exportable(layer.layer_id))
  return (
    <div className="mt-1 space-y-0.5 text-slate-400">
      <p><strong className="text-slate-200">{data.total_matched}</strong> feature{data.total_matched === 1 ? '' : 's'} in the polygon</p>
      {data.layers.map((layer) => (
        <p key={layer.layer_id}>
          {layer.layer_id}: {layer.matched_count}{layer.truncated ? ` (first ${layer.returned_count} returned)` : ''}
          {layer.excluded_count > 0 ? ` · ${layer.excluded_count} without usable geometry` : ''}
          {layer.error ? ` · ${layer.error}` : ''}
          {exportable(layer.layer_id) ? '' : ' · not exportable'}
        </p>
      ))}
      {data.layers.some((layer) => layer.layer_id === 'observations') && (
        <p className="text-[10px]">Observations are the committed synthetic package (synthetic: true), not real sightings.</p>
      )}
      <p className="text-[10px]">Evidence {data.evidence_state}</p>
      {anyExportable && (
        <div className="flex gap-1">
          <button type="button" className="rounded border border-slate-800 px-1.5 py-0.5" onClick={() => onExport('geojson')}>Export GeoJSON</button>
          <button type="button" className="rounded border border-slate-800 px-1.5 py-0.5" onClick={() => onExport('csv')}>Export CSV</button>
        </div>
      )}
      {exportError && <p role="alert" className="text-red-300">Export failed: {exportError}</p>}
    </div>
  )
}

function AoiReadout({ data }) {
  return (
    <div className="mt-1 space-y-0.5 text-slate-400">
      <p>
        <strong className="text-slate-200">{data.aircraft_entered}</strong> of {data.aircraft_considered} aircraft entered the area
      </p>
      {!data.source_available && <p>No ADS-B track database is available on this deployment, so there are no tracks to test.</p>}
      {data.aircraft.map((aircraft) => (
        <details key={aircraft.icao24}>
          <summary>{aircraft.icao24} · {aircraft.seconds_inside} s inside · first entry {aircraft.first_entry_utc ?? 'between samples'}</summary>
          <ul>
            {aircraft.intervals.map((interval) => (
              <li key={`${interval.enter_utc}-${interval.exit_utc}`}>
                {interval.enter_utc} → {interval.exit_utc} ({interval.seconds} s{interval.open_at_end ? ', still inside at last sample' : ''})
              </li>
            ))}
            {aircraft.transits_between_samples > 0 && (
              <li>{aircraft.transits_between_samples} pass(es) between samples, duration unknown</li>
            )}
          </ul>
        </details>
      ))}
      {data.truncated && <p>Showing the first {data.aircraft.length} aircraft.</p>}
      <p className="text-[10px]">{data.method} Evidence {data.evidence_state}.</p>
    </div>
  )
}

function ScenarioReadout({ data }) {
  return (
    <div className="mt-1 space-y-0.5 text-slate-400">
      <p><strong className="text-amber-300">{data.evidence_state}</strong> · not persisted · {data.impacted.length} would be inside</p>
      {data.impacted.map((item) => (
        <p key={`${item.layer_id}-${item.feature_id}`}>{item.layer_id} · {item.feature_id} · {item.relation}</p>
      ))}
      {data.affected_areas.length > 0 && (
        <p>Overlaps: {data.affected_areas.map((area) => `${area.area_type} ${area.name ?? area.area_id}`).join(', ')}</p>
      )}
      {data.notes.map((note) => <p key={note} className="text-[10px]">{note}</p>)}
    </div>
  )
}

function ResultReadout({ state, exportable, onExport, exportError }) {
  if (state.status === 'idle') return null
  if (state.status === 'loading') return <p className="mt-1 text-slate-400">Working…</p>
  if (state.status === 'error') return <p role="alert" className="mt-1 text-red-300">Request failed: {state.message}</p>
  if (state.mode === 'query') return <QueryReadout data={state.data} exportable={exportable} onExport={onExport} exportError={exportError} />
  if (state.mode === 'aoi') return <AoiReadout data={state.data} />
  return <ScenarioReadout data={state.data} />
}

const RUN_LABELS = { query: 'Query active layers', aoi: 'Compute time in area', whatif: 'Run what-if zone' }

export function GisAnalysisPanel(state) {
  const {
    mode, setMode, layers, layerIds, toggleLayer, exportable, vertices, areaM2, clearVertices,
    timeStart, setTimeStart, timeEnd, setTimeEnd, identifyState, result, exportError, run, exportQuery, canRun,
  } = state
  const drawing = DRAW_MODES.includes(mode)
  return (
    <div className="border-t border-border px-4 py-2 text-[11px]" aria-label="GIS analysis tools">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-semibold uppercase tracking-wide text-slate-300">GIS analysis</span>
        {GIS_MODES.map((candidate) => (
          <button
            key={candidate}
            type="button"
            aria-pressed={mode === candidate}
            onClick={() => setMode(mode === candidate ? 'off' : candidate)}
            className={`rounded border px-1.5 py-0.5 ${mode === candidate ? 'border-sky-500/40 bg-sky-500/10 text-sky-300' : 'border-slate-800 bg-slate-950/70 text-slate-500 hover:text-slate-300'}`}
          >
            {MODE_LABELS[candidate]}
          </button>
        ))}
      </div>
      {mode !== 'off' && layers.length > 0 && (mode === 'identify' || mode === 'query') && (
        <fieldset className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-slate-400">
          <legend className="sr-only">Layers</legend>
          {layers.map((layer) => (
            <label key={layer.layer_id} className="flex items-center gap-1">
              <input type="checkbox" checked={layerIds.includes(layer.layer_id)} onChange={() => toggleLayer(layer.layer_id)} />
              {layer.title}{layer.access_default === 'RESTRICTED' ? ' (restricted)' : ''}
            </label>
          ))}
        </fieldset>
      )}
      {drawing && (
        <div className="mt-1.5 space-y-1 text-slate-400">
          <p>
            Click the map to add polygon vertices.
            {vertices.length >= 3 && <> <strong className="text-slate-200">{formatArea(areaM2)}</strong></>}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1">From (UTC)
              <input type="datetime-local" value={timeStart} onChange={(event) => setTimeStart(event.target.value)} aria-label="Range start (UTC)" />
            </label>
            <label className="flex items-center gap-1">To (UTC)
              <input type="datetime-local" value={timeEnd} onChange={(event) => setTimeEnd(event.target.value)} aria-label="Range end (UTC)" />
            </label>
          </div>
          <div className="flex gap-1">
            <button type="button" className="rounded border border-slate-800 px-1.5 py-0.5" disabled={!canRun || result.status === 'loading'} onClick={run}>
              {RUN_LABELS[mode]}
            </button>
            <button type="button" className="rounded border border-slate-800 px-1.5 py-0.5" disabled={vertices.length === 0} onClick={clearVertices}>Clear</button>
          </div>
          {mode === 'whatif' && (
            <p className="text-[10px]">Hypothetical area: shows which recorded aircraft and observations fall inside it. Always HYPOTHESIS, never saved.</p>
          )}
        </div>
      )}
      {mode === 'identify' && <IdentifyReadout state={identifyState} />}
      {drawing && <ResultReadout state={result} exportable={exportable} onExport={exportQuery} exportError={exportError} />}
    </div>
  )
}
