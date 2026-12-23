import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

const CLOSED = { mode: null, items: [], index: 0, side: 'right' }

function sameItems(a, b) {
  if (a.length !== b.length) return false
  return a.every((item, i) => item.id === b[i].id)
}

/**
 * State of the pin information panel.
 *
 * - `preview(...)` on hover: opens at once (no delay), or swaps in the pins now
 *   under the pointer. Ignored while the full panel is open.
 * - `release()` when the pointer leaves the pin: the preview stays for
 *   `graceMs`, and that wait restarts while the pointer keeps moving towards
 *   the panel (`track(x)`), so the pointer can reach it and scroll it.
 * - `hold()` when the pointer is on the panel: it stays open.
 * - `open(...)` on click: the full panel, pinned until closed.
 *
 * Items are `{ id, title?, layer?, properties }`.
 */
export function usePinPanel({ graceMs = 450 } = {}) {
  const [state, setState] = useState(CLOSED)
  const stateRef = useRef(state)
  stateRef.current = state
  const timer = useRef(null)
  const lastX = useRef(null)

  const cancel = useCallback(() => {
    if (timer.current != null) clearTimeout(timer.current)
    timer.current = null
  }, [])

  const arm = useCallback(() => {
    cancel()
    timer.current = setTimeout(() => {
      timer.current = null
      setState((current) => (current.mode === 'preview' ? CLOSED : current))
    }, graceMs)
  }, [cancel, graceMs])

  const preview = useCallback(({ items, side = 'right' }) => {
    if (stateRef.current.mode === 'full' || !items?.length) return
    cancel()
    setState((current) => {
      if (current.mode === 'full') return current
      if (current.mode === 'preview' && sameItems(current.items, items)) return current
      return { mode: 'preview', items, index: 0, side }
    })
  }, [cancel])

  const release = useCallback(() => {
    if (stateRef.current.mode === 'preview') arm()
  }, [arm])

  const hold = cancel

  const track = useCallback((x) => {
    const previous = lastX.current
    lastX.current = x
    if (stateRef.current.mode !== 'preview' || timer.current == null || previous == null) return
    const towardsPanel = stateRef.current.side === 'left' ? x < previous : x > previous
    if (towardsPanel) arm()
  }, [arm])

  const open = useCallback(({ items, side = 'right', index = 0 }) => {
    if (!items?.length) return
    cancel()
    setState({ mode: 'full', items, index: Math.min(Math.max(index, 0), items.length - 1), side })
  }, [cancel])

  const expand = useCallback(() => {
    cancel()
    setState((current) => (current.mode ? { ...current, mode: 'full' } : current))
  }, [cancel])

  const close = useCallback(() => {
    cancel()
    setState(CLOSED)
  }, [cancel])

  const setIndex = useCallback((index) => {
    setState((current) => {
      const count = current.items.length
      if (!count) return current
      return { ...current, index: ((index % count) + count) % count }
    })
  }, [])

  useEffect(() => cancel, [cancel])

  return useMemo(
    () => ({ ...state, preview, release, hold, track, open, expand, close, setIndex }),
    [state, preview, release, hold, track, open, expand, close, setIndex],
  )
}
