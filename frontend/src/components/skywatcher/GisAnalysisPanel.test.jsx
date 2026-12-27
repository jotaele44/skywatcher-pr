import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GisAnalysisPanel } from './GisAnalysisPanel'

const base = {
  mode: 'off', setMode: vi.fn(), layers: [], layerIds: [], toggleLayer: vi.fn(), exportable: () => false,
  vertices: [], areaM2: 0, clearVertices: vi.fn(), timeStart: '', setTimeStart: vi.fn(), timeEnd: '', setTimeEnd: vi.fn(),
  identifyState: { status: 'idle' }, result: { status: 'idle' }, exportError: null, run: vi.fn(), exportQuery: vi.fn(), canRun: false,
}

describe('GisAnalysisPanel', () => {
  it('offers the four analysis modes and activates the one clicked', () => {
    const setMode = vi.fn()
    render(<GisAnalysisPanel {...base} setMode={setMode} />)
    for (const label of ['Identify', 'Polygon query', 'Time in area', 'What-if zone']) {
      expect(screen.getByRole('button', { name: label })).toBeTruthy()
    }
    fireEvent.click(screen.getByRole('button', { name: 'What-if zone' }))
    expect(setMode).toHaveBeenCalledWith('whatif')
  })

  it('labels a what-if result HYPOTHESIS and not persisted', () => {
    const data = {
      evidence_state: 'HYPOTHESIS', persisted: false,
      impacted: [{ layer_id: 'observations', feature_id: 'syn-air-0001', relation: 'inside_zone' }],
      affected_areas: [{ area_type: 'zone', area_id: 'SJU', name: 'San Juan International' }],
      notes: ['Retrospective geometry test: not an airspace rule.'],
    }
    render(<GisAnalysisPanel {...base} mode="whatif" vertices={[[0, 0], [1, 0], [1, 1]]} canRun result={{ status: 'ready', mode: 'whatif', data }} />)
    expect(screen.getByText('HYPOTHESIS')).toBeTruthy()
    expect(screen.getByText(/not persisted/)).toBeTruthy()
    expect(screen.getByText(/syn-air-0001/)).toBeTruthy()
  })

  it('reports an empty track source instead of implying no aircraft flew', () => {
    const data = { aircraft_entered: 0, aircraft_considered: 0, aircraft: [], truncated: false, source_available: false, method: 'm', evidence_state: 'COMPUTED' }
    render(<GisAnalysisPanel {...base} mode="aoi" result={{ status: 'ready', mode: 'aoi', data }} />)
    expect(screen.getByText(/No ADS-B track database is available/)).toBeTruthy()
  })

  it('shows zone membership and the modelled-zones caveat after an identify click', () => {
    const data = {
      point: { lon: -66.0012, lat: 18.4394 }, tolerance_m: 25, hits: [], evidence_state: 'COMPUTED',
      location: { municipio: { id: '72031', name: 'Carolina' }, inside_zones: [{ id: 'SJU', name: 'San Juan International' }], inside_corridors: [], zones_note: 'Modelled buffers, not official airspace.' },
    }
    render(<GisAnalysisPanel {...base} mode="identify" identifyState={{ status: 'ready', data }} />)
    expect(screen.getByText(/Carolina/)).toBeTruthy()
    expect(screen.getByText(/Inside modelled zones: San Juan International/)).toBeTruthy()
    expect(screen.getByText(/not official airspace/)).toBeTruthy()
  })
})
