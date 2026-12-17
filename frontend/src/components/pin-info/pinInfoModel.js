// Pure helpers behind the pin information panel: which side of the map the
// panel goes on, and how a pin's properties are sorted into content previews,
// sources and typed fields. No React, no MapLibre: everything here is unit
// tested on plain values.

const URL_RE = /^https?:\/\/\S+$/i
const IMAGE_EXT_RE = /\.(png|jpe?g|gif|webp|avif|svg)(?:[?#].*)?$/i
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/
const SOURCE_KEY_RE = /(source|provenance|agency|origin|reference|citation|dataset|feed|publisher|provider|attribution|reported_by|collected_by|url|link|href|doi)/i
const PREVIEW_KEY_RE = /(description|summary|narrative|note|comment|detail|text|body|abstract|excerpt|caption|headline|image|photo|thumbnail|picture|media)/i
const IMAGE_KEY_RE = /(image|photo|thumbnail|picture|img)/i
const TITLE_KEYS = ['title', 'name', 'label', 'display_name', 'case_id', 'asset_id', 'id']
const LONG_TEXT = 80

/** Every string the panel shows; pass `labels` to translate any of them. */
export const PIN_INFO_LABELS = {
  preview: 'Preview',
  details: 'Details',
  close: 'Close location panel',
  overlapping: 'Overlapping locations',
  previous: 'Previous location',
  next: 'Next location',
  choose: 'Choose location',
  jump: 'Jump to section',
  jumpPlaceholder: 'Jump to section…',
  hideEmpty: 'Hide empty',
  raw: 'Raw JSON',
  previews: 'Content previews',
  sources: 'Sources',
  fields: 'Data types',
  noPreviews: 'No text, image or media fields on this record.',
  noSources: 'No source or provenance fields on this record.',
  noMatch: 'No fields match.',
  filterType: 'Filter by data type',
  allTypes: 'All types',
  field: 'Field',
  type: 'Type',
  value: 'Value',
  of: 'of',
  imagePreview: '{label} preview',
  clickHint: 'Click the pin for the full panel.',
  openFull: 'Open full panel',
  untitled: 'Untitled location',
  types: {
    text: 'text',
    number: 'number',
    boolean: 'boolean',
    date: 'date',
    url: 'link',
    image: 'image',
    list: 'list',
    object: 'object',
    empty: 'empty',
  },
}

/** The sections of the panel body, in order; labels are PIN_INFO_LABELS keys. */
export const PANEL_SECTIONS = ['previews', 'sources', 'fields']

/** True only for absolute http(s) URLs, the only kind ever rendered as a link
 *  or image (a `javascript:` value must never reach an href). */
export function isSafeUrl(value) {
  if (typeof value !== 'string' || !URL_RE.test(value.trim())) return false
  try {
    const { protocol } = new URL(value.trim())
    return protocol === 'http:' || protocol === 'https:'
  } catch {
    return false
  }
}

/** MapLibre flattens nested feature properties to JSON strings; undo that. */
export function parseMaybeJson(value) {
  if (typeof value !== 'string') return value
  const text = value.trim()
  if (!(text.startsWith('{') && text.endsWith('}')) && !(text.startsWith('[') && text.endsWith(']'))) return value
  try {
    return JSON.parse(text)
  } catch {
    return value
  }
}

/** `case_id` -> "Case id", `sourceUrl` -> "Source url". */
export function humanizeKey(key) {
  const words = String(key)
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[_\-.]+/g, ' ')
    .trim()
    .toLowerCase()
  return words ? words[0].toUpperCase() + words.slice(1) : String(key)
}

/** The data type of one property value and the text it is shown as. */
export function describeValue(raw) {
  const value = parseMaybeJson(raw)
  if (value === null || value === undefined || (typeof value === 'string' && value.trim() === '')) {
    return { type: 'empty', value, text: '—' }
  }
  if (typeof value === 'boolean') return { type: 'boolean', value, text: value ? 'true' : 'false' }
  if (typeof value === 'number') return { type: 'number', value, text: String(value) }
  if (Array.isArray(value)) {
    if (value.length === 0) return { type: 'empty', value, text: '—' }
    return { type: 'list', value, text: JSON.stringify(value, null, 2) }
  }
  if (typeof value === 'object') {
    if (Object.keys(value).length === 0) return { type: 'empty', value, text: '—' }
    return { type: 'object', value, text: JSON.stringify(value, null, 2) }
  }
  const text = String(value)
  if (isSafeUrl(text)) return { type: IMAGE_EXT_RE.test(text) ? 'image' : 'url', value: text.trim(), text: text.trim() }
  if (ISO_DATE_RE.test(text.trim())) return { type: 'date', value: text, text }
  return { type: 'text', value: text, text }
}

function firstText(properties, keys) {
  for (const key of keys) {
    const described = describeValue(properties?.[key])
    if (described.type !== 'empty' && described.type !== 'object' && described.type !== 'list') return described.text
  }
  return null
}

/**
 * Sort every property of a pin into the panel's three views. `fields` always
 * holds 100% of the properties, in their original order; `previews` and
 * `sources` are views onto the same entries.
 *
 * options: titleKey, subtitleKey, sourceKeys[], previewKeys[], hiddenKeys[]
 * (hidden keys are MapLibre bookkeeping such as `cluster`; they still appear
 * in the raw JSON).
 */
export function buildPinRecord(properties, options = {}) {
  const props = properties && typeof properties === 'object' ? properties : {}
  const { titleKey, subtitleKey, sourceKeys = [], previewKeys = [], hiddenKeys = [] } = options
  const fields = []
  for (const key of Object.keys(props)) {
    if (hiddenKeys.includes(key)) continue
    const described = describeValue(props[key])
    const isSource = described.type !== 'empty' && (
      sourceKeys.includes(key) || SOURCE_KEY_RE.test(key) || described.type === 'url'
    )
    const isPreview = described.type !== 'empty' && (
      previewKeys.includes(key)
      || described.type === 'image'
      || (described.type === 'url' && IMAGE_KEY_RE.test(key))
      || (described.type === 'text' && (described.text.length >= LONG_TEXT || PREVIEW_KEY_RE.test(key)))
    )
    fields.push({ key, label: humanizeKey(key), ...described, isSource, isPreview })
  }
  // null when nothing names the pin; the panel shows its `untitled` label.
  const title = firstText(props, titleKey ? [titleKey, ...TITLE_KEYS] : TITLE_KEYS)
  const subtitle = subtitleKey ? firstText(props, [subtitleKey]) : null
  return {
    title,
    subtitle,
    fields,
    previews: fields.filter((field) => field.isPreview),
    sources: fields.filter((field) => field.isSource),
    types: [...new Set(fields.map((field) => field.type))],
  }
}

/**
 * Panel widths in CSS pixels. pinInfo.css lays the panel out with the same
 * numbers (`--pin-info-w`, `--pin-info-min-w`); change both together.
 */
export const PIN_PANEL_WIDTHS = Object.freeze({ preview: 340, full: 420, min: 220 })

// How far past a pin's centre its marker reaches; a panel edge closer than this
// to the pointer still covers the pin.
const PIN_CLEARANCE = 8

/**
 * The width the panel takes in a map `width` pixels wide, exactly as
 * pinInfo.css lays it out: at most its nominal width, never wider than the
 * uncovered frame, and a preview no wider than half that frame (but at least
 * `PIN_PANEL_WIDTHS.min`), so the half away from the pointer stays clear.
 *
 * @param {{
 *   width: number,
 *   insets?: { top?: number, right?: number, bottom?: number, left?: number },
 *   gap?: number,
 *   mode?: 'preview' | 'full',
 * }} frame
 * @returns {number}
 */
export function pinPanelWidth({ width, insets = {}, gap = 12, mode = 'preview' }) {
  const room = Math.max(0, (width || 0) - (insets.left || 0) - (insets.right || 0) - gap * 2)
  if (mode === 'full') return Math.min(PIN_PANEL_WIDTHS.full, room)
  return Math.min(PIN_PANEL_WIDTHS.preview, Math.max(PIN_PANEL_WIDTHS.min, room / 2), room)
}

/**
 * The side of the uncovered map frame with fewer pins on it. `points` are
 * screen positions ({ x, y, weight }); a cluster weighs its point count. Ties
 * go opposite the pointer. Given the panel's width (`panelWidth`, as
 * pinPanelWidth reports it, and the `gap` it keeps from the frame's edge), a
 * side whose panel would cover the pointer, and so the pin under it, gives way
 * to the other side when that one leaves the pointer clear.
 *
 * @param {{
 *   points?: Array<{ x: number, y?: number, weight?: number }>,
 *   width: number,
 *   height?: number | null,
 *   insets?: { top?: number, right?: number, bottom?: number, left?: number },
 *   pointerX?: number | null,
 *   panelWidth?: number | null,
 *   gap?: number,
 * }} frame
 * @returns {'left' | 'right'}
 */
export function choosePanelSide({ points = [], width, height = null, insets = {}, pointerX = null, panelWidth = null, gap = 12 }) {
  const left = insets.left || 0
  const right = (width || 0) - (insets.right || 0)
  const top = insets.top || 0
  const bottom = height == null ? Infinity : height - (insets.bottom || 0)
  if (!(right > left)) return 'right'
  const mid = (left + right) / 2
  let leftWeight = 0
  let rightWeight = 0
  for (const point of points) {
    if (!point || !Number.isFinite(point.x) || point.x < left || point.x > right) continue
    if (Number.isFinite(point.y) && (point.y < top || point.y > bottom)) continue
    const weight = Number.isFinite(point.weight) && point.weight > 0 ? point.weight : 1
    if (point.x < mid) leftWeight += weight
    else rightWeight += weight
  }
  let side = /** @type {'left' | 'right'} */ ('right')
  if (leftWeight < rightWeight) side = 'left'
  else if (rightWeight < leftWeight) side = 'right'
  else if (Number.isFinite(pointerX)) side = pointerX < mid ? 'right' : 'left'
  if (!Number.isFinite(pointerX) || !(panelWidth > 0)) return side
  const covers = (candidate) => {
    const start = candidate === 'left' ? left + gap : right - gap - panelWidth
    return pointerX >= start - PIN_CLEARANCE && pointerX <= start + panelWidth + PIN_CLEARANCE
  }
  const other = side === 'left' ? 'right' : 'left'
  return covers(side) && !covers(other) ? other : side
}
