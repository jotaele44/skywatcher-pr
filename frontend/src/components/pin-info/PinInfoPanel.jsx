import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { PANEL_SECTIONS, PIN_INFO_LABELS, buildPinRecord } from './pinInfoModel'
import './pinInfo.css'

const NO_INSETS = { top: 0, right: 0, bottom: 0, left: 0 }

function FieldValue({ field }) {
  // describeValue only types absolute http(s) strings as url/image, so nothing
  // else ever reaches an href.
  if (field.type === 'url' || field.type === 'image') {
    return (
      <a className="pin-info__link" href={field.value} target="_blank" rel="noopener noreferrer">
        {field.text}
      </a>
    )
  }
  if (field.type === 'list' || field.type === 'object') return <pre className="pin-info__pre">{field.text}</pre>
  if (field.type === 'empty') return <span className="pin-info__muted">—</span>
  return <span className="pin-info__text">{field.text}</span>
}

function Preview({ field, labels }) {
  if (field.type === 'image') {
    return (
      <figure className="pin-info__figure">
        <img src={field.value} alt={labels.imagePreview.replace('{label}', field.label)} loading="lazy" referrerPolicy="no-referrer" />
        <figcaption>
          {field.label} · <FieldValue field={field} />
        </figcaption>
      </figure>
    )
  }
  return (
    <div className="pin-info__preview">
      <div className="pin-info__preview-label">{field.label}</div>
      {field.type === 'text' ? <p className="pin-info__prose">{field.text}</p> : <FieldValue field={field} />}
    </div>
  )
}

/**
 * Everything known about one pin: content previews, sources and every
 * property with its data type, plus the controls to move through them. Used by
 * the floating panel and by detail drawers that show the same record.
 */
export function PinInfoBody({ properties, options, labels }) {
  const L = { ...PIN_INFO_LABELS, ...labels }
  const typeName = (type) => L.types?.[type] ?? PIN_INFO_LABELS.types[type] ?? type
  const record = useMemo(() => buildPinRecord(properties, options), [properties, options])
  const uid = useId()
  const [hideEmpty, setHideEmpty] = useState(false)
  const [showRaw, setShowRaw] = useState(false)
  const [typeFilter, setTypeFilter] = useState('all')
  const sections = useRef(/** @type {Record<string, HTMLElement | null>} */ ({}))
  const activeFilter = record.types.includes(typeFilter) ? typeFilter : 'all'
  const fields = record.fields.filter((field) => (
    (!hideEmpty || field.type !== 'empty') && (activeFilter === 'all' || field.type === activeFilter)
  ))
  const jump = (id) => sections.current[id]?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
  const sectionOptions = showRaw ? [...PANEL_SECTIONS, 'raw'] : PANEL_SECTIONS

  return (
    <div className="pin-info__content">
      <div className="pin-info__controls">
        <select
          className="pin-info__select"
          aria-label={L.jump}
          value=""
          onChange={(event) => jump(event.target.value)}
        >
          <option value="" disabled>{L.jumpPlaceholder}</option>
          {sectionOptions.map((section) => (
            <option key={section} value={section}>{L[section]}</option>
          ))}
        </select>
        <label className="pin-info__toggle">
          <input type="checkbox" checked={hideEmpty} onChange={(event) => setHideEmpty(event.target.checked)} />
          {L.hideEmpty}
        </label>
        <label className="pin-info__toggle">
          <input type="checkbox" checked={showRaw} onChange={(event) => setShowRaw(event.target.checked)} />
          {L.raw}
        </label>
      </div>

      <section className="pin-info__section" ref={(node) => { sections.current.previews = node }} aria-labelledby={`${uid}-previews`}>
        <h4 id={`${uid}-previews`} className="pin-info__section-title">
          {L.previews} <span className="pin-info__count">{record.previews.length}</span>
        </h4>
        {record.previews.length ? (
          record.previews.map((field) => <Preview key={field.key} field={field} labels={L} />)
        ) : (
          <p className="pin-info__muted">{L.noPreviews}</p>
        )}
      </section>

      <section className="pin-info__section" ref={(node) => { sections.current.sources = node }} aria-labelledby={`${uid}-sources`}>
        <h4 id={`${uid}-sources`} className="pin-info__section-title">
          {L.sources} <span className="pin-info__count">{record.sources.length}</span>
        </h4>
        {record.sources.length ? (
          <dl className="pin-info__sources">
            {record.sources.map((field) => (
              <div key={field.key} className="pin-info__source">
                <dt>{field.label}</dt>
                <dd><FieldValue field={field} /></dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="pin-info__muted">{L.noSources}</p>
        )}
      </section>

      <section className="pin-info__section" ref={(node) => { sections.current.fields = node }} aria-labelledby={`${uid}-fields`}>
        <div className="pin-info__section-head">
          <h4 id={`${uid}-fields`} className="pin-info__section-title">
            {L.fields} <span className="pin-info__count">{fields.length === record.fields.length ? record.fields.length : `${fields.length} ${L.of} ${record.fields.length}`}</span>
          </h4>
          {record.types.length > 1 && (
            <select
              className="pin-info__select"
              aria-label={L.filterType}
              value={activeFilter}
              onChange={(event) => setTypeFilter(event.target.value)}
            >
              <option value="all">{L.allTypes}</option>
              {record.types.map((type) => (
                <option key={type} value={type}>{typeName(type)}</option>
              ))}
            </select>
          )}
        </div>
        {fields.length ? (
          <table className="pin-info__table">
            <thead>
              <tr><th scope="col">{L.field}</th><th scope="col">{L.type}</th><th scope="col">{L.value}</th></tr>
            </thead>
            <tbody>
              {fields.map((field) => (
                <tr key={field.key}>
                  <th scope="row">
                    {field.label}
                    <code className="pin-info__key">{field.key}</code>
                  </th>
                  <td><span className="pin-info__type" data-type={field.type}>{typeName(field.type)}</span></td>
                  <td><FieldValue field={field} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="pin-info__muted">{L.noMatch}</p>
        )}
      </section>

      {showRaw && (
        <section className="pin-info__section" ref={(node) => { sections.current.raw = node }} aria-labelledby={`${uid}-raw`}>
          <h4 id={`${uid}-raw`} className="pin-info__section-title">{L.raw}</h4>
          <pre className="pin-info__pre">{JSON.stringify(properties ?? {}, null, 2)}</pre>
        </section>
      )}
    </div>
  )
}

/**
 * The floating panel for a hovered (`mode="preview"`) or clicked
 * (`mode="full"`) pin. It is absolutely positioned inside the map's box, on
 * `side`, clear of `insets` (the chrome that covers the map), and scrolls.
 */
export function PinInfoPanel({
  mode,
  items = [],
  index = 0,
  side = 'right',
  insets = NO_INSETS,
  gap = 12,
  label,
  labels,
  recordOptions,
  onIndexChange,
  onClose,
  onExpand,
  onPointerEnter,
  onPointerLeave,
}) {
  const L = { ...PIN_INFO_LABELS, ...labels }
  const panelRef = useRef(null)
  const titleId = useId()
  const item = items[index] ?? items[0]
  const options = typeof recordOptions === 'function' ? recordOptions(item) : recordOptions
  const record = useMemo(() => buildPinRecord(item?.properties, options), [item, options])
  const full = mode === 'full'

  useEffect(() => {
    if (full) panelRef.current?.focus({ preventScroll: true })
  }, [full, item?.id])

  useEffect(() => {
    if (!mode) return undefined
    const onKey = (event) => {
      if (event.key === 'Escape') onClose?.()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [mode, onClose])

  if (!mode || !item) return null

  const count = items.length
  const step = (delta) => onIndexChange?.(index + delta)
  const onKeyDown = (event) => {
    if (count < 2) return
    const tag = event.target?.tagName
    if (tag === 'SELECT' || tag === 'INPUT' || tag === 'TEXTAREA') return
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      step(-1)
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      step(1)
    }
  }
  const edge = (side === 'left' ? insets.left : insets.right) || 0
  const style = {
    top: (insets.top || 0) + gap,
    [side]: edge + gap,
    maxHeight: `calc(100% - ${(insets.top || 0) + (insets.bottom || 0) + gap * 2}px)`,
    '--pin-info-room': `${(insets.left || 0) + (insets.right || 0) + gap * 2}px`,
    // The phone layout (a bottom sheet) keeps clear of the chrome with these.
    '--pin-info-inset-top': `${insets.top || 0}px`,
    '--pin-info-inset-right': `${insets.right || 0}px`,
    '--pin-info-inset-bottom': `${insets.bottom || 0}px`,
    '--pin-info-inset-left': `${insets.left || 0}px`,
  }
  const titleOf = (entry) => entry.title
    ?? buildPinRecord(entry.properties, typeof recordOptions === 'function' ? recordOptions(entry) : recordOptions).title
    ?? L.untitled

  return (
    <aside
      ref={panelRef}
      className="pin-info"
      data-mode={mode}
      data-side={side}
      role={full ? 'dialog' : 'complementary'}
      aria-modal={full ? 'false' : undefined}
      aria-labelledby={titleId}
      tabIndex={-1}
      style={style}
      onMouseEnter={onPointerEnter}
      onMouseLeave={onPointerLeave}
      onKeyDown={onKeyDown}
    >
      <header className="pin-info__header">
        <div className="pin-info__eyebrow">
          {[item.layer ?? label, full ? L.details : L.preview].filter(Boolean).join(' · ')}
        </div>
        <h3 id={titleId} className="pin-info__title">{item.title ?? record.title ?? L.untitled}</h3>
        {record.subtitle && <p className="pin-info__subtitle">{record.subtitle}</p>}
        <button type="button" className="pin-info__close" aria-label={L.close} onClick={() => onClose?.()}>
          ×
        </button>
        {count > 1 && (
          <div className="pin-info__nav" role="group" aria-label={L.overlapping}>
            <button type="button" className="pin-info__arrow" aria-label={L.previous} onClick={() => step(-1)}>‹</button>
            <select
              className="pin-info__select"
              aria-label={L.choose}
              value={index}
              onChange={(event) => onIndexChange?.(Number(event.target.value))}
            >
              {items.map((entry, i) => (
                <option key={entry.id} value={i}>{i + 1}. {titleOf(entry)}</option>
              ))}
            </select>
            <button type="button" className="pin-info__arrow" aria-label={L.next} onClick={() => step(1)}>›</button>
            <span className="pin-info__count">{index + 1} / {count}</span>
          </div>
        )}
      </header>
      <div className="pin-info__body">
        <PinInfoBody properties={item.properties} options={options} labels={labels} />
      </div>
      {!full && onExpand && (
        <footer className="pin-info__footer">
          <span>{L.clickHint}</span>
          <button type="button" className="pin-info__expand" onClick={onExpand}>{L.openFull}</button>
        </footer>
      )}
    </aside>
  )
}
