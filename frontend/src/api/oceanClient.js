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
};
