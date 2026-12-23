// MapLibre side of the pin information panel: which pins are under the
// pointer, where every rendered pin sits on screen, and the hover wiring.
import { choosePanelSide, pinPanelWidth } from './pinInfoModel'

// The properties MapLibre returns for a feature, keys sorted so the copies one
// feature leaves in neighbouring tiles read the same.
function propertiesKey(properties) {
  if (!properties || typeof properties !== 'object') return ''
  try {
    return JSON.stringify(properties, Object.keys(properties).sort())
  } catch {
    return ''
  }
}

// One key per source feature. Without a feature id, features that share a
// point (many cases can sit on one place) are told apart by their properties,
// so they stay separate pins while a feature's own tile copies still collapse.
function featureKey(feature) {
  const coordinates = feature?.geometry?.type === 'Point' ? feature.geometry.coordinates : null
  const id = feature?.id
  const clusterId = feature?.properties?.cluster_id
  return [
    feature?.layer?.id ?? '',
    id ?? '',
    coordinates ? coordinates.join(',') : '',
    clusterId ?? '',
    id == null && clusterId == null ? propertiesKey(feature?.properties) : '',
  ].join('|')
}

function presentLayers(map, layers) {
  return layers.filter((id) => {
    try {
      return Boolean(map.getLayer?.(id))
    } catch {
      return false
    }
  })
}

function unique(features) {
  const seen = new Set()
  const out = []
  for (const feature of features ?? []) {
    const key = featureKey(feature)
    if (seen.has(key)) continue
    seen.add(key)
    out.push(feature)
  }
  return out
}

/** Every pin of `layers` under a screen point; overlapping pins all count. */
export function featuresAt(map, point, layers) {
  const ids = presentLayers(map, layers)
  if (!ids.length) return []
  try {
    return unique(map.queryRenderedFeatures(point, { layers: ids }))
  } catch {
    return []
  }
}

/** Screen position of every rendered pin; a cluster weighs its point count. */
export function renderedPinPoints(map, layers) {
  const ids = presentLayers(map, layers)
  if (!ids.length) return []
  let features
  try {
    features = unique(map.queryRenderedFeatures({ layers: ids }))
  } catch {
    return []
  }
  const points = []
  for (const feature of features) {
    if (feature?.geometry?.type !== 'Point') continue
    let projected
    try {
      projected = map.project(feature.geometry.coordinates)
    } catch {
      continue
    }
    const count = Number(feature.properties?.point_count)
    points.push({ x: projected.x, y: projected.y, weight: Number.isFinite(count) && count > 0 ? count : 1 })
  }
  return points
}

/** Size of the map's own box, which the insets are measured against. */
export function mapSize(map) {
  const element = map.getContainer?.()
  return { width: element?.clientWidth || 0, height: element?.clientHeight || 0 }
}

/**
 * Hover wiring for pin layers. `onHover({ features, point })` fires as soon as
 * the pointer reaches a pin (and again when it moves onto a different one);
 * `onLeave()` when it leaves; `onMove(event)` for every pointer move over the
 * map, so the panel can tell the pointer is travelling towards it. Returns the
 * function that removes every handler.
 */
export function bindPinHover(map, { layers, onHover, onLeave, onMove, isLocked = () => false }) {
  let lastKey = null
  const hover = (event) => {
    if (isLocked()) return
    const features = featuresAt(map, event.point, layers)
    if (!features.length) return
    const key = features.map(featureKey).join(';')
    if (key === lastKey) return
    lastKey = key
    onHover?.({ features, point: event.point })
  }
  const leave = () => {
    lastKey = null
    onLeave?.()
  }
  const move = (event) => onMove?.(event)
  for (const layer of layers) {
    map.on('mousemove', layer, hover)
    map.on('mouseleave', layer, leave)
  }
  map.on('mousemove', move)
  return () => {
    for (const layer of layers) {
      map.off?.('mousemove', layer, hover)
      map.off?.('mouseleave', layer, leave)
    }
    map.off?.('mousemove', move)
  }
}

/** Panel items for the pins under the pointer. Clusters are not locations. */
export function featuresToItems(features, { layerLabels = {} } = {}) {
  return (features ?? [])
    .filter((feature) => !feature?.properties?.cluster)
    .map((feature, i) => ({
      id: `${featureKey(feature)}#${i}`,
      layer: layerLabels[feature?.layer?.id] ?? null,
      properties: feature?.properties ?? {},
    }))
}

/**
 * The side of the map with fewer rendered pins for a panel about `layers`,
 * clear of the pin under `pointerX` where the panel (`mode` "preview" or
 * "full", `gap` from the frame's edge, as PinInfoPanel is given) allows.
 *
 * @param {any} map
 * @param {string[]} layers
 * @param {{ insets?: { top?: number, right?: number, bottom?: number, left?: number }, pointerX?: number | null, mode?: 'preview' | 'full', gap?: number }} [options]
 */
export function pinPanelSide(map, layers, { insets = {}, pointerX = null, mode = 'preview', gap = 12 } = {}) {
  const size = mapSize(map)
  const panelWidth = pinPanelWidth({ width: size.width, insets, gap, mode })
  return choosePanelSide({ points: renderedPinPoints(map, layers), ...size, insets, pointerX, panelWidth, gap })
}
