import { act, fireEvent, render, renderHook, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  PinInfoPanel,
  bindPinHover,
  buildPinRecord,
  choosePanelSide,
  describeValue,
  featuresAt,
  featuresToItems,
  humanizeKey,
  isSafeUrl,
  pinPanelSide,
  pinPanelWidth,
  renderedPinPoints,
  usePinPanel,
} from './index'

const RECORD = {
  case_id: 'PRUAP-0001',
  title: 'Lights over Cabo Rojo',
  description: 'Three amber lights hovered over the lighthouse for several minutes before moving north at speed.',
  photo_url: 'https://example.org/photo.jpg',
  source: 'Witness report',
  source_url: 'https://example.org/report',
  evidence_tier: 2,
  verified: false,
  date_local: '1997-03-14',
  location: '{"lat":18.0,"lon":-67.1}',
  tags: '["lights","coastal"]',
  notes: '',
}

describe('pin record model', () => {
  it('rejects anything but absolute http(s) links', () => {
    expect(isSafeUrl('https://example.org/a')).toBe(true)
    expect(isSafeUrl('http://example.org')).toBe(true)
    expect(isSafeUrl('javascript:alert(1)')).toBe(false)
    expect(isSafeUrl('//example.org')).toBe(false)
    expect(isSafeUrl('data:text/html,hi')).toBe(false)
  })

  it('types every value', () => {
    expect(describeValue(null).type).toBe('empty')
    expect(describeValue('').type).toBe('empty')
    expect(describeValue(3).type).toBe('number')
    expect(describeValue(false)).toMatchObject({ type: 'boolean', text: 'false' })
    expect(describeValue('2024-05-01').type).toBe('date')
    expect(describeValue('https://x.org/a.png').type).toBe('image')
    expect(describeValue('https://x.org/a').type).toBe('url')
    expect(describeValue('{"a":1}').type).toBe('object')
    expect(describeValue('[1,2]').type).toBe('list')
    expect(describeValue('[]').type).toBe('empty')
    expect(describeValue('plain words').type).toBe('text')
  })

  it('humanizes keys', () => {
    expect(humanizeKey('case_id')).toBe('Case id')
    expect(humanizeKey('sourceUrl')).toBe('Source url')
  })

  it('keeps 100% of the properties and sorts views onto them', () => {
    const record = buildPinRecord(RECORD)
    expect(record.title).toBe('Lights over Cabo Rojo')
    expect(record.fields.map((field) => field.key)).toEqual(Object.keys(RECORD))
    expect(record.sources.map((field) => field.key)).toEqual(['photo_url', 'source', 'source_url'])
    expect(record.previews.map((field) => field.key)).toEqual(['description', 'photo_url'])
    expect(record.types).toEqual(expect.arrayContaining(['text', 'image', 'url', 'number', 'boolean', 'date', 'object', 'list', 'empty']))
  })

  it('honours explicit title, source and hidden keys', () => {
    const record = buildPinRecord({ cluster: false, ref: 'abc', name: 'A' }, { titleKey: 'ref', sourceKeys: ['ref'], hiddenKeys: ['cluster'] })
    expect(record.title).toBe('abc')
    expect(record.fields.map((field) => field.key)).toEqual(['ref', 'name'])
    expect(record.sources.map((field) => field.key)).toEqual(['ref'])
  })
})

describe('choosePanelSide', () => {
  const frame = { width: 1000, height: 800 }

  it('puts the panel on the side with fewer pins', () => {
    expect(choosePanelSide({ ...frame, points: [{ x: 100 }, { x: 200 }, { x: 800 }] })).toBe('right')
    expect(choosePanelSide({ ...frame, points: [{ x: 100 }, { x: 900 }, { x: 800 }] })).toBe('left')
  })

  it('weighs clusters by their point count', () => {
    expect(choosePanelSide({ ...frame, points: [{ x: 100, weight: 50 }, { x: 800 }, { x: 850 }] })).toBe('right')
  })

  it('measures within the uncovered frame only', () => {
    // Uncovered frame is x 400..1000 (mid 700): two pins left of mid, one right.
    const points = [{ x: 100 }, { x: 150 }, { x: 450 }, { x: 500 }, { x: 900 }]
    expect(choosePanelSide({ ...frame, insets: { left: 400 }, points })).toBe('right')
    // Pins under a top bar do not count.
    expect(choosePanelSide({ ...frame, insets: { top: 100 }, points: [{ x: 100, y: 50 }, { x: 900, y: 400 }] })).toBe('left')
  })

  it('breaks ties away from the pointer', () => {
    expect(choosePanelSide({ ...frame, points: [], pointerX: 900 })).toBe('left')
    expect(choosePanelSide({ ...frame, points: [], pointerX: 100 })).toBe('right')
  })

  it('moves aside rather than cover the pin under the pointer', () => {
    // The left half is quieter, but the hovered pin (x 100) is in it.
    const points = [{ x: 100 }, { x: 800 }, { x: 900 }]
    expect(choosePanelSide({ ...frame, points, pointerX: 100 })).toBe('left')
    expect(choosePanelSide({ ...frame, points, pointerX: 100, panelWidth: 340 })).toBe('right')
    // A pin past the panel's far edge (12 + 340 + clearance) is not covered.
    expect(choosePanelSide({ ...frame, points, pointerX: 420, panelWidth: 340 })).toBe('left')
    // The right-hand panel would cover a pin at its edge just as well.
    expect(choosePanelSide({ ...frame, points: [{ x: 100 }, { x: 150 }, { x: 700 }], pointerX: 700, panelWidth: 340 })).toBe('left')
  })

  it('keeps the quieter side when neither side leaves the pointer clear', () => {
    const narrow = { width: 400, height: 800 }
    expect(choosePanelSide({ ...narrow, points: [{ x: 50 }, { x: 300 }, { x: 350 }], pointerX: 200, panelWidth: 220 })).toBe('left')
  })
})

describe('pinPanelWidth', () => {
  it('mirrors the stylesheet: nominal width, capped by the frame', () => {
    expect(pinPanelWidth({ width: 1000 })).toBe(340)
    expect(pinPanelWidth({ width: 1000, mode: 'full' })).toBe(420)
    // Frame 600 - 100 - 2 x 12 = 476: a preview keeps to half of it.
    expect(pinPanelWidth({ width: 600, insets: { right: 100 } })).toBe(238)
    expect(pinPanelWidth({ width: 600, insets: { right: 100 }, mode: 'full' })).toBe(420)
    // Never narrower than the minimum, never wider than the frame.
    expect(pinPanelWidth({ width: 300 })).toBe(220)
    expect(pinPanelWidth({ width: 200 })).toBe(176)
    expect(pinPanelWidth({ width: 300, mode: 'full' })).toBe(276)
  })
})

function fakeMap(features) {
  const handlers = []
  return {
    handlers,
    getLayer: (id) => (['pins', 'clusters'].includes(id) ? { id } : undefined),
    queryRenderedFeatures: vi.fn(() => features),
    project: ([lng, lat]) => ({ x: lng * 10, y: lat * 10 }),
    getContainer: () => ({ clientWidth: 1000, clientHeight: 800 }),
    on: (type, layer, handler) => handlers.push({ type, layer: handler ? layer : null, handler: handler ?? layer }),
    off: vi.fn(),
  }
}

describe('map pin helpers', () => {
  const pin = (id, x, props = {}) => ({ id, layer: { id: 'pins' }, geometry: { type: 'Point', coordinates: [x, 10] }, properties: props })

  it('projects rendered pins and weighs clusters', () => {
    const map = fakeMap([pin(1, 10), pin(1, 10), { ...pin(2, 80, { cluster: true, point_count: 12 }), layer: { id: 'clusters' } }])
    expect(renderedPinPoints(map, ['pins', 'clusters', 'missing'])).toEqual([
      { x: 100, y: 100, weight: 1 },
      { x: 800, y: 100, weight: 12 },
    ])
  })

  it('keeps features without ids that share a point apart, and collapses tile copies', () => {
    // GeoJSON sources without feature ids: several cases can sit on one place.
    const a = pin(undefined, 10, { case_id: 'A', tier: 'T1' })
    const b = pin(undefined, 10, { case_id: 'B', tier: 'T1' })
    const aCopy = pin(undefined, 10, { tier: 'T1', case_id: 'A' }) // the same feature from another tile
    const map = fakeMap([a, b, aCopy])
    expect(featuresAt(map, { x: 1, y: 1 }, ['pins']).map((f) => f.properties.case_id)).toEqual(['A', 'B'])
    expect(renderedPinPoints(map, ['pins'])).toEqual([
      { x: 100, y: 100, weight: 1 },
      { x: 100, y: 100, weight: 1 },
    ])
  })

  it('turns pins into panel items and skips clusters', () => {
    const items = featuresToItems([pin(1, 10, { name: 'A' }), pin(2, 20, { cluster: true })], { layerLabels: { pins: 'Cases' } })
    expect(items).toHaveLength(1)
    expect(items[0]).toMatchObject({ layer: 'Cases', properties: { name: 'A' } })
  })

  it('reports a hover once per pin and every leave', () => {
    const map = fakeMap([pin(1, 10)])
    const onHover = vi.fn()
    const onLeave = vi.fn()
    const unbind = bindPinHover(map, { layers: ['pins'], onHover, onLeave })
    const move = map.handlers.find((h) => h.type === 'mousemove' && h.layer === 'pins').handler
    const leave = map.handlers.find((h) => h.type === 'mouseleave').handler
    move({ point: { x: 1, y: 1 } })
    move({ point: { x: 2, y: 1 } })
    expect(onHover).toHaveBeenCalledTimes(1)
    leave()
    move({ point: { x: 1, y: 1 } })
    expect(onLeave).toHaveBeenCalledTimes(1)
    expect(onHover).toHaveBeenCalledTimes(2)
    unbind()
    expect(map.off).toHaveBeenCalledTimes(3)
  })

  it('picks the side clear of the hovered pin from what is rendered', () => {
    // One pin left (x 100), two right: the left is quieter but holds the pointer.
    const map = fakeMap([pin(1, 10), pin(2, 80), pin(3, 90)])
    expect(pinPanelSide(map, ['pins'])).toBe('left')
    expect(pinPanelSide(map, ['pins'], { pointerX: 100 })).toBe('right')
    expect(pinPanelSide(map, ['pins'], { pointerX: 100, mode: 'full' })).toBe('right')
  })

  it('stays quiet while locked', () => {
    const map = fakeMap([pin(1, 10)])
    const onHover = vi.fn()
    bindPinHover(map, { layers: ['pins'], onHover, isLocked: () => true })
    map.handlers.find((h) => h.layer === 'pins').handler({ point: { x: 1, y: 1 } })
    expect(onHover).not.toHaveBeenCalled()
  })
})

describe('usePinPanel', () => {
  afterEach(() => vi.useRealTimers())
  const items = [{ id: 'a', properties: {} }, { id: 'b', properties: {} }]

  it('opens a preview at once and closes it after the grace period', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => usePinPanel({ graceMs: 300 }))
    act(() => result.current.preview({ items, side: 'left' }))
    expect(result.current).toMatchObject({ mode: 'preview', side: 'left', index: 0 })
    act(() => result.current.release())
    act(() => vi.advanceTimersByTime(299))
    expect(result.current.mode).toBe('preview')
    act(() => vi.advanceTimersByTime(1))
    expect(result.current.mode).toBe(null)
  })

  it('stays open while the pointer is on the panel or heading to it', () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => usePinPanel({ graceMs: 300 }))
    act(() => result.current.preview({ items, side: 'right' }))
    act(() => result.current.track(100))
    act(() => result.current.release())
    act(() => vi.advanceTimersByTime(200))
    act(() => result.current.track(160)) // moving right, towards the panel
    act(() => vi.advanceTimersByTime(200))
    expect(result.current.mode).toBe('preview')
    act(() => result.current.hold())
    act(() => vi.advanceTimersByTime(1000))
    expect(result.current.mode).toBe('preview')
    act(() => result.current.release())
    act(() => result.current.track(120)) // moving away
    act(() => vi.advanceTimersByTime(300))
    expect(result.current.mode).toBe(null)
  })

  it('pins the full panel on click and ignores hovers until it closes', () => {
    const { result } = renderHook(() => usePinPanel())
    act(() => result.current.open({ items, side: 'right', index: 1 }))
    expect(result.current).toMatchObject({ mode: 'full', index: 1 })
    act(() => result.current.preview({ items: [{ id: 'c', properties: {} }] }))
    act(() => result.current.release())
    expect(result.current.items).toBe(items)
    act(() => result.current.setIndex(2))
    expect(result.current.index).toBe(0)
    act(() => result.current.setIndex(-1))
    expect(result.current.index).toBe(1)
    act(() => result.current.close())
    expect(result.current.mode).toBe(null)
  })

  it('keeps the chosen item while the same pins stay hovered and expands on request', () => {
    const { result } = renderHook(() => usePinPanel())
    act(() => result.current.preview({ items }))
    act(() => result.current.setIndex(1))
    act(() => result.current.preview({ items: [...items] }))
    expect(result.current.index).toBe(1)
    act(() => result.current.expand())
    expect(result.current.mode).toBe('full')
  })
})

describe('PinInfoPanel', () => {
  const items = [
    { id: 'a', layer: 'Cases', properties: RECORD },
    { id: 'b', layer: 'Cases', properties: { title: 'Second sighting', source: 'Newspaper' } },
  ]

  it('renders previews, sources and every field with its type', () => {
    render(<PinInfoPanel mode="preview" items={items} side="left" insets={{ top: 50, right: 0, bottom: 0, left: 300 }} onClose={() => {}} />)
    const panel = screen.getByRole('complementary', { name: 'Lights over Cabo Rojo' })
    expect(panel).toHaveAttribute('data-side', 'left')
    expect(panel.style.left).toBe('312px')
    expect(panel.style.top).toBe('62px')
    expect(panel.style.getPropertyValue('--pin-info-inset-top')).toBe('50px')
    expect(panel.style.getPropertyValue('--pin-info-inset-left')).toBe('300px')
    expect(panel.style.getPropertyValue('--pin-info-inset-bottom')).toBe('0px')
    // Once as a preview, once in the field table.
    expect(within(panel).getAllByText(/Three amber lights/)).toHaveLength(2)
    expect(within(panel).getByRole('img', { name: 'Photo url preview' })).toHaveAttribute('src', RECORD.photo_url)
    const table = within(panel).getByRole('table')
    expect(within(table).getAllByRole('row')).toHaveLength(Object.keys(RECORD).length + 1)
    expect(within(table).getByText('case_id')).toBeInTheDocument()
    expect(within(panel).getAllByRole('link', { name: 'https://example.org/report' })[0]).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('filters by type, hides empty fields and shows raw JSON on request', () => {
    render(<PinInfoPanel mode="preview" items={items} />)
    const table = screen.getByRole('table')
    fireEvent.click(screen.getByLabelText('Hide empty'))
    expect(within(table).getAllByRole('row')).toHaveLength(Object.keys(RECORD).length)
    fireEvent.change(screen.getByLabelText('Filter by data type'), { target: { value: 'url' } })
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(2)
    fireEvent.click(screen.getByLabelText('Raw JSON'))
    expect(screen.getByRole('heading', { name: 'Raw JSON' })).toBeInTheDocument()
  })

  it('steps through overlapping pins with arrows, keys and the dropdown', () => {
    const onIndexChange = vi.fn()
    const { rerender } = render(<PinInfoPanel mode="full" items={items} index={0} onIndexChange={onIndexChange} />)
    const panel = screen.getByRole('dialog')
    expect(panel).toHaveFocus()
    fireEvent.click(screen.getByLabelText('Next location'))
    expect(onIndexChange).toHaveBeenLastCalledWith(1)
    fireEvent.keyDown(panel, { key: 'ArrowLeft' })
    expect(onIndexChange).toHaveBeenLastCalledWith(-1)
    fireEvent.change(screen.getByLabelText('Choose location'), { target: { value: '1' } })
    expect(onIndexChange).toHaveBeenLastCalledWith(1)
    rerender(<PinInfoPanel mode="full" items={items} index={1} onIndexChange={onIndexChange} />)
    expect(screen.getByRole('dialog', { name: 'Second sighting' })).toBeInTheDocument()
    expect(screen.getByText('2 / 2')).toBeInTheDocument()
  })

  it('closes on Escape and on the close button, and offers the full panel from the preview', () => {
    const onClose = vi.fn()
    const onExpand = vi.fn()
    render(<PinInfoPanel mode="preview" items={items.slice(0, 1)} onClose={onClose} onExpand={onExpand} />)
    expect(screen.queryByLabelText('Next location')).toBeNull()
    fireEvent.keyDown(document, { key: 'Escape' })
    fireEvent.click(screen.getByLabelText('Close location panel'))
    expect(onClose).toHaveBeenCalledTimes(2)
    fireEvent.click(screen.getByRole('button', { name: 'Open full panel' }))
    expect(onExpand).toHaveBeenCalledTimes(1)
  })

  it('takes translated labels and names an untitled pin', () => {
    render(
      <PinInfoPanel
        mode="preview"
        items={[{ id: 'x', properties: { count: 2 } }]}
        labels={{ untitled: 'Sin título', previews: 'Vistas previas', preview: 'Vista previa' }}
      />,
    )
    expect(screen.getByRole('complementary', { name: 'Sin título' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Vistas previas/ })).toBeInTheDocument()
    expect(screen.getByText('Vista previa')).toBeInTheDocument()
  })

  it('renders nothing when closed', () => {
    const { container } = render(<PinInfoPanel mode={null} items={items} />)
    expect(container).toBeEmptyDOMElement()
  })
})
