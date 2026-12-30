import { useCallback, useEffect, useMemo, useState } from "react";
import { oceanClient } from "@/api/oceanClient";

export const IMPORT_POLL_MS = 2000;
const DAY_MS = 86_400_000;
const SLIDER_DELAY_MS = 150;

export const addDays = (day, count) => new Date(Date.parse(`${day}T00:00:00Z`) + count * DAY_MS).toISOString().slice(0, 10);

export const isImporting = (status) => Boolean(status?.imports.some((row) => row.status === "QUEUED" || row.status === "RUNNING"));

/**
 * What an import of start..end would download.
 * @param {Record<string, number>} published
 */
export function planImport(published, start, end, maxDays) {
  if (!start || !end) return { days: 0, bytes: 0, missing: 0, problem: "Choose a first and last day." };
  const span = Math.round((Date.parse(end) - Date.parse(start)) / DAY_MS) + 1;
  if (!(span >= 1)) return { days: 0, bytes: 0, missing: 0, problem: "The last day is before the first day." };
  if (span > maxDays) return { days: span, bytes: 0, missing: 0, problem: `At most ${maxDays} days can be imported at once.` };
  let bytes = 0;
  let missing = 0;
  for (let n = 0; n < span; n += 1) {
    const size = published[addDays(start, n)];
    if (size) bytes += size;
    else missing += 1;
  }
  const problem = missing ? `NOAA has not published ${missing === span ? "these days" : `${missing} of these ${span} days`}.` : null;
  return { days: span, bytes, missing, problem };
}

// The stored days, one selected time in them, and the import queue. Nothing is
// requested until History is opened.
export function useOceanHistory(active) {
  const [status, setStatus] = useState(/** @type {any} */ (null));
  const [published, setPublished] = useState(/** @type {{days: Record<string, number>, reason: string | null}} */ ({ days: {}, reason: null }));
  const [chosen, setChosen] = useState(/** @type {string | null} */ (null));
  const [minute, setMinute] = useState(720);
  const [view, setView] = useState(/** @type {any} */ (null));
  const [corridors, setCorridors] = useState(/** @type {any} */ (null));
  const [error, setError] = useState(/** @type {string | null} */ (null));
  const [actionError, setActionError] = useState(/** @type {string | null} */ (null));
  const [busy, setBusy] = useState(false);

  // The chosen day may have been removed; fall back to the newest one.
  const receipt = status?.days.find((row) => row.day === chosen) || status?.days[0] || null;
  const day = receipt?.day || null;
  const version = receipt?.imported_at || null;
  const importing = isImporting(status);

  useEffect(() => {
    if (!active) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    const refresh = async () => {
      try {
        const next = await oceanClient.historyStatus({ signal });
        if (!signal.aborted) { setStatus(next); setError(null); }
      } catch (problem) {
        if (!signal.aborted) setError(`Vessel history could not be read: ${problem.message}`);
      }
    };
    refresh();
    const timer = importing ? setInterval(refresh, IMPORT_POLL_MS) : null;
    return () => {
      controller.abort();
      if (timer) clearInterval(timer);
    };
  }, [active, importing]);

  useEffect(() => {
    if (!active) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    const year = new Date().getUTCFullYear();
    // Two years, because a range can cross New Year and NOAA lags by months.
    Promise.all([year - 1, year].map((value) => oceanClient.historyAvailable(value, { signal }))).then((answers) => {
      if (signal.aborted) return;
      const failed = answers.find((answer) => answer.status === "upstream_unavailable");
      setPublished({ days: Object.assign({}, ...answers.map((answer) => answer.days)), reason: failed ? failed.reason : null });
    }, (problem) => {
      if (!signal.aborted) setPublished({ days: {}, reason: `The list of NOAA days could not be loaded: ${problem.message}` });
    });
    return () => controller.abort();
  }, [active]);

  useEffect(() => {
    if (!active || !day) { setView(null); return undefined; }
    const controller = new AbortController();
    const { signal } = controller;
    const timer = setTimeout(async () => {
      try {
        const next = await oceanClient.historyVessels(day, { until: minute, signal });
        if (!signal.aborted) { setView(next); setError(null); }
      } catch (problem) {
        if (!signal.aborted) { setView(null); setError(`Positions for ${day} could not be loaded: ${problem.message}`); }
      }
    }, SLIDER_DELAY_MS);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [active, day, minute, version]);

  // Importing or removing any day changes what this one is compared with.
  const dayKey = status?.days.map((row) => row.day + row.imported_at).join() || "";
  useEffect(() => {
    if (!active || !day) { setCorridors(null); return undefined; }
    const controller = new AbortController();
    oceanClient.historyCorridors(day, { signal: controller.signal }).then(
      (next) => { if (!controller.signal.aborted) setCorridors(next); },
      () => { if (!controller.signal.aborted) setCorridors(null); },
    );
    return () => controller.abort();
  }, [active, day, dayKey]);

  const act = useCallback(async (request) => {
    setBusy(true);
    setActionError(null);
    try {
      setStatus(await request());
    } catch (problem) {
      setActionError(problem.message);
    } finally {
      setBusy(false);
    }
  }, []);

  // Positions belong to the day and minute they were loaded for, so ages are
  // counted from that and not from a slider that is still moving.
  const loadedDay = view?.day || day;
  const loadedMinute = view ? view.until : minute;
  const atMs = loadedDay ? Date.parse(`${loadedDay}T00:00:00Z`) + loadedMinute * 60_000 : 0;

  return useMemo(() => ({
    status, published, day, receipt, minute, view, corridors, error, actionError, busy, importing, atMs,
    selectDay: setChosen,
    selectMinute: setMinute,
    importDays: (start, end) => act(() => oceanClient.importDays(start, end)),
    cancelImports: () => act(() => oceanClient.cancelImports()),
    removeDay: (target) => act(() => oceanClient.removeDay(target)),
  }), [status, published, day, receipt, minute, view, corridors, error, actionError, busy, importing, atMs, act]);
}
