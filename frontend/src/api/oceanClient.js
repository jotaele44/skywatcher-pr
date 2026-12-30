// Client for the OceanWatcher endpoints (/api/ocean/*) behind the /ocean map.
// Upstream outages come back in-band as { status: "upstream_unavailable",
// reason } so the page can show them.
import { federation } from '@/api/federationClient';

export const oceanClient = {
  /** Vessels in Puerto Rico waters. @param {{signal?: AbortSignal}} [options] */
  vessels(options = {}) {
    return federation.request('/ocean/vessels', options);
  },

  /**
   * @param {string} mmsi
   * @param {{hours?: number, signal?: AbortSignal}} [options]
   */
  track(mmsi, { hours = 24, signal } = {}) {
    const params = new URLSearchParams({ hours: String(hours) });
    return federation.request(`/ocean/vessels/${encodeURIComponent(mmsi)}/track?${params}`, { signal });
  },

  // ── history: NOAA days stored on this computer ─────────────────────────────
  /** Imported days, the import queue and storage used. @param {{signal?: AbortSignal}} [options] */
  historyStatus(options = {}) {
    return federation.request('/ocean/history/status', options);
  },

  /**
   * Days NOAA has published in a year, with their download sizes.
   * @param {number} year
   * @param {{signal?: AbortSignal}} [options]
   */
  historyAvailable(year, options = {}) {
    return federation.request(`/ocean/history/available?year=${year}`, options);
  },

  /**
   * Each vessel's last position between midnight and minute `until` of a day.
   * @param {string} day
   * @param {{until: number, signal?: AbortSignal}} options
   */
  historyVessels(day, { until, signal }) {
    return federation.request(`/ocean/history/days/${encodeURIComponent(day)}/vessels?until=${until}`, { signal });
  },

  /**
   * @param {string} mmsi
   * @param {{start: string, end: string, signal?: AbortSignal}} options
   */
  historyTrack(mmsi, { start, end, signal }) {
    const params = new URLSearchParams({ start, end });
    return federation.request(`/ocean/history/vessels/${encodeURIComponent(mmsi)}/track?${params}`, { signal });
  },

  /** @param {string} day @param {{signal?: AbortSignal}} [options] */
  historyCorridors(day, options = {}) {
    return federation.request(`/ocean/history/corridors?day=${encodeURIComponent(day)}`, options);
  },

  importDays(start, end) {
    return federation.request('/ocean/history/imports', { method: 'POST', body: { start, end } });
  },

  cancelImports() {
    return federation.request('/ocean/history/imports/cancel', { method: 'POST' });
  },

  removeDay(day) {
    return federation.request(`/ocean/history/days/${encodeURIComponent(day)}`, { method: 'DELETE' });
  },
};
