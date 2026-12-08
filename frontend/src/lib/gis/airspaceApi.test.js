import { describe, expect, it, vi } from 'vitest'
import { createAirspaceClient, timeRangeFrom, toUtcIso } from './airspaceApi'

const POLYGON = { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] } }
const json = (body, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body), blob: () => Promise.resolve(new Blob(['x'])) })

describe('time range helpers', () => {
  it('turns a datetime-local value into UTC ISO and ignores blanks', () => {
    expect(toUtcIso('2026-01-01T00:02')).toBe('2026-01-01T00:02:00Z')
    expect(toUtcIso('')).toBeNull()
    expect(toUtcIso('nope')).toBeNull()
    expect(timeRangeFrom('', '')).toBeUndefined()
    expect(timeRangeFrom('2026-01-01T00:00', '')).toEqual({ start: '2026-01-01T00:00:00Z', end: null })
  })
})

describe('createAirspaceClient', () => {
  it('posts the polygon vocabulary the API expects, with the time range only when set', async () => {
    const fetchImpl = vi.fn(() => json({ ok: true }))
    const client = createAirspaceClient('/api', fetchImpl)
    await client.tracksInArea(POLYGON)
    await client.whatIfZone(POLYGON, { start: '2026-01-01T00:00:00Z', end: null })
    await client.queryArea(POLYGON, ['airports'])
    const [aoi, scenario, query] = fetchImpl.mock.calls.map(([url, init]) => [url, JSON.parse(init.body)])
    expect(aoi).toEqual(['/api/gis/tracks/aoi', { geometry: { type: 'polygon', geojson: POLYGON.geometry } }])
    expect(scenario[0]).toBe('/api/gis/scenario')
    expect(scenario[1].time_range).toEqual({ start: '2026-01-01T00:00:00Z', end: null })
    expect(query[1]).toMatchObject({ contract_version: 'gis-query/1.0', layers: ['airports'] })
    expect(query[1].time_range).toBeUndefined()
  })

  it('surfaces the server detail on failure', async () => {
    const client = createAirspaceClient('/api', () => json({ detail: 'bad geometry' }, 422))
    await expect(client.tracksInArea(POLYGON)).rejects.toThrow('HTTP 422: bad geometry')
  })
})
