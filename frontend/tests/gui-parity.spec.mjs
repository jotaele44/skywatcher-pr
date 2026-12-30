import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

function findRepositoryRoot(start) {
  let current = start;
  while (current !== path.dirname(current)) {
    if (fs.existsSync(path.join(current, ".federation", "gui-capabilities.json"))) {
      return current;
    }
    current = path.dirname(current);
  }
  throw new Error("Could not locate .federation/gui-capabilities.json");
}

const here = path.dirname(fileURLToPath(import.meta.url));
const repositoryRoot = findRepositoryRoot(here);
const manifest = JSON.parse(
  fs.readFileSync(
    path.join(repositoryRoot, ".federation", "gui-capabilities.json"),
    "utf8",
  ),
);

const routes = [
  ...new Set(
    manifest.capabilities
      .filter(
        (capability) =>
          capability.status === "active" && capability.classification !== "internal",
      )
      .flatMap((capability) => capability.frontend?.e2e_routes ?? []),
  ),
].sort();

test("manifest exposes at least one active GUI route", () => {
  expect(routes.length).toBeGreaterThan(0);
});

for (const route of routes) {
  test(`GUI route ${route} is rendered and discoverable`, async ({ page }) => {
    const runtimeFailures = [];
    page.on("pageerror", (error) => {
      runtimeFailures.push(`page error: ${error.message}`);
      console.error(`page error: ${error.message}`);
    });
    page.on("response", (response) => {
      if (response.status() >= 500) {
        runtimeFailures.push(`${response.status()} ${response.url()}`);
      }
    });

    if (route !== "/") {
      await page.goto("/", { waitUntil: "domcontentloaded" });
      const link = page.locator(`a[href="${route}"]`).first();
      await expect(
        link,
        `No clickable GUI navigation reaches ${route}`,
      ).toBeVisible();
      await link.click();
      await expect(page).toHaveURL(new RegExp(`${route.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/?$`));
    } else {
      await page.goto(route, { waitUntil: "domcontentloaded" });
    }

    await expect(page.locator("#root")).toBeVisible();
    await page.waitForTimeout(750);
    await expect(page.locator("body")).not.toContainText(
      /(?:something broke while rendering|page\s+not\s+found|route\s+not\s+found|404\s*—?\s*not\s+found)/i,
    );
    expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
  });
}

test("interactive map exposes spatial and track workflows", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 500) runtimeFailures.push(`${response.status()} ${response.url()}`);
  });

  // The map tools live on the evidence map views; the dashboard has no map.
  await page.goto("/observations", { waitUntil: "domcontentloaded" });

  const toolsToggle = page.getByRole("button", { name: "Tools", exact: true }).first();
  await expect(toolsToggle).toBeVisible();
  await toolsToggle.click();
  await page.getByRole("button", { name: "Buffer" }).first().click();
  await expect(page.getByRole("combobox", { name: "Spatial tool target" }).first()).toBeVisible();

  const trackToggle = page.getByRole("button", { name: "Track", exact: true }).first();
  await trackToggle.click();
  await expect(page.getByRole("combobox", { name: "Track aircraft" }).first()).toBeVisible();

  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("municipio density failure retries into scoped evidence", async ({ page }) => {
  // This regression exercises the local density API, not upstream basemap uptime.
  await page.route(/^https:\/\/[abc]\.tile\.openstreetmap\.org\//, (route) => route.fulfill({
    status: 200, contentType: "image/png",
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAYAAABccqhmAAABFUlEQVR4nO3BMQEAAADCoPVP7WsIoAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAeAMBPAABPO1TCQAAAABJRU5ErkJggg==", "base64"),
  }));
  const consoleErrors = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  let attempts = 0;
  await page.route("**/geo/municipios/observation_density.geojson", async (route) => {
    attempts += 1;
    if (attempts === 1) {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        headers: { "access-control-allow-origin": "*" },
        body: JSON.stringify({ detail: "test outage" }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: { "access-control-allow-origin": "*" },
      body: JSON.stringify({
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            properties: {
              name: "San Juan",
              geoid: "72127",
              observation_count: 2,
              observation_density_norm: 1,
            },
            geometry: {
              type: "Polygon",
              coordinates: [[[-66.2, 18.3], [-66.0, 18.3], [-66.0, 18.5], [-66.2, 18.5], [-66.2, 18.3]]],
            },
          },
        ],
        matched_count: 2,
        unmatched_observations: 1,
        unresolved_by_name: { Outside: 1 },
        total_observations: 3,
        ambiguous_municipio_candidates: {},
        scope: {
          state: "CANDIDATE_NOT_IDENTITY",
          source_field: "municipality",
          target_field: "name",
          matching: "EXACT_RAW_STRING",
          normalization: "NONE",
          identity_effect: "NONE",
          binding_effect: "AGGREGATION_ONLY",
          geometry_effect: "NONE",
        },
      }),
    });
  });

  await page.goto("/observations", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Layers", exact: true }).first().click();
  await page.getByRole("button", { name: "Municipios", exact: true }).first().click();
  await expect(page.getByText("Municipio density unavailable; no zero-observation inference was made. HTTP 503").first()).toBeVisible();
  expect(consoleErrors).toEqual([
    "Failed to load resource: the server responded with a status of 503 (Service Unavailable)",
  ]);
  consoleErrors.length = 0;
  await page.getByRole("button", { name: "Retry municipio density" }).first().click();
  await expect(page.getByText("2 matched · 1 unresolved · 3 total · identity effect NONE · CANDIDATE_NOT_IDENTITY").first()).toBeVisible();
  expect(attempts).toBe(2);
  expect(consoleErrors).toEqual([]);
});

test("Space-Track distinguishes unavailable counts from materialized zero and retries safely", async ({ page }) => {
  let mode = "unavailable";
  await page.route("**/api/space-track/status", async (route) => {
    if (mode === "failure") {
      await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "fixture outage" }) });
      return;
    }
    const available = mode === "empty";
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      static_contract: { state: "PASS" }, runtime: { state: "BLOCKED", gates: [] }, sources: [],
      execution: { local_store_present: available, browser_upstream_calls: false, operator_writes: "HARD_DISABLED", credentials_embedded: false },
      materializations: {
        space_objects: { available, object_count: available ? 0 : null, contradiction_count: available ? 0 : null },
        reentry_events: { available, event_count: available ? 0 : null, contradiction_count: available ? 0 : null },
      },
    }) });
  });
  await page.goto("/space-track");
  const objects = page.getByText("Space objects", { exact: true }).locator("..");
  const reentry = page.getByText("Reentry events", { exact: true }).locator("..");
  await expect(objects.getByText("UNKNOWN", { exact: true })).toBeVisible();
  await expect(reentry.getByText("UNKNOWN", { exact: true })).toBeVisible();
  mode = "empty";
  await page.getByRole("button", { name: "Reload local status" }).click();
  await expect(objects.getByText("0", { exact: true })).toBeVisible();
  await expect(reentry.getByText("0", { exact: true })).toBeVisible();
  mode = "failure";
  await page.getByRole("button", { name: "Reload local status" }).click();
  await expect(page.getByText("Local status unavailable", { exact: true })).toBeVisible();
  await expect(objects.getByText("UNKNOWN", { exact: true })).toBeVisible();
  mode = "empty";
  await page.getByRole("button", { name: "Reload local status" }).click();
  await expect(objects.getByText("0", { exact: true })).toBeVisible();
});

test("Sky Target Finder searches, charts and copies coordinates like the telescope app", async ({ page }) => {
  const headers = {
    "access-control-allow-origin": "http://127.0.0.1:5173",
    "access-control-allow-credentials": "true",
  };
  const observer = { lat_deg: 18.4655, lon_deg: -66.1057, elev_m: 10 };
  const at = "2026-10-20T00:30:00Z";
  const satellites = { state: "NOT_MATERIALIZED", object_count: null, propagated: 0, skipped_count: 0, skipped: [] };
  const base = {
    aliases: [],
    constellation: "Cyg",
    magnitude: 7,
    size_arcmin: null,
    above_horizon: true,
    visibility: { state: "UP", rise_utc: "2026-10-19T17:00:00Z", set_utc: "2026-10-20T09:12:00Z", transit_utc: null, transit_alt_deg: null },
    filter_hint: null,
    satellite: null,
  };
  const veil = {
    ...base,
    id: "caldwell:C33",
    kind: "caldwell",
    designation: "C 33",
    long_designation: "Caldwell 33",
    name: "East Veil Nebula",
    display: "C 33 (East Veil Nebula)",
    object_type: "supernova_remnant",
    ra_j2000_deg: 314.0795,
    dec_j2000_deg: 31.7428,
    alt_deg: 75.12,
    az_deg: 250.31,
    filter_hint: { label: "Duo-Band", basis: "heuristic" },
    match: { field: "name", text: "East Veil Nebula" },
  };
  const marfak = {
    ...base,
    id: "star:hip:5542",
    kind: "star",
    designation: "Theta Cassiopeiae",
    long_designation: "Theta Cassiopeiae",
    name: "Marfak",
    display: "Theta Cassiopeiae (Marfak)",
    object_type: "star",
    ra_j2000_deg: 17.7757,
    dec_j2000_deg: 55.1499,
    alt_deg: 38.31,
    az_deg: 20.5,
    match: { field: "alias", text: "Marfak-East" },
  };
  const m31 = {
    ...base,
    id: "messier:M31",
    kind: "messier",
    designation: "M 31",
    long_designation: "Messier 31",
    name: "Andromeda Galaxy",
    display: "M 31 (Andromeda Galaxy)",
    object_type: "galaxy",
    ra_j2000_deg: 10.6751,
    dec_j2000_deg: 41.2667,
    alt_deg: 32.4,
    az_deg: 60.1,
    recommend: { best_alt_deg: 79.6, best_utc: "2026-10-20T04:10:00Z", score: 0.91 },
  };
  const json = (body) => ({ status: 200, contentType: "application/json", headers, body: JSON.stringify(body) });

  await page.addInitScript(() => {
    window.__copied = [];
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async (text) => { window.__copied.push(text); } },
    });
  });
  await page.route(/\/api\/space-track\/sky\/recommend(\?|$)/, (route) =>
    route.fulfill(json({
      schema_version: "skywatcher.sky-recommend/v1",
      observer,
      at_utc: at,
      dark_window: { start_utc: "2026-10-19T22:46:41Z", end_utc: "2026-10-20T09:32:04Z", sun_alt_deg: -12 },
      targets: [m31],
    })));
  await page.route(/\/api\/space-track\/sky\/targets(\?|$)/, (route) => {
    const q = new URL(route.request().url()).searchParams.get("q") || "";
    route.fulfill(json({
      schema_version: "skywatcher.sky-targets/v1",
      observer,
      at_utc: at,
      query: q,
      kind: "all",
      count: q === "East" ? 2 : 0,
      targets: q === "East" ? [veil, marfak] : [],
      satellites,
      catalog: { schema_version: "skywatcher.sky-catalog/v1", data_license: "CC-BY-SA-4.0" },
    }));
  });
  await page.route(/\/api\/space-track\/sky\/chart(\?|$)/, (route) =>
    route.fulfill(json({
      schema_version: "skywatcher.sky-chart/v1",
      observer,
      at_utc: at,
      fov_deg: 6,
      radius_deg: 12,
      limiting_magnitude: 7.5,
      target: veil,
      stars: [{ alt: 76.2, az: 252.4, mag: 2.48, id: "star:hip:102488", label: "Epsilon Cygni" }],
      lines: [],
      constellation_labels: [],
      dso_markers: [],
      solar_system: [],
      satellites: [],
    })));

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Sky Target Finder", exact: true }).click();
  await expect(page).toHaveURL(/\/space-track\/sky\/?$/);
  await expect(page.locator('a[href="/space-track/sky"]')).toHaveAttribute("aria-current", "page");
  await expect(page.locator('a[href="/space-track"]')).not.toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("button", { name: "M 31 (Andromeda Galaxy)", exact: true })).toBeVisible();

  await page.getByRole("searchbox", { name: "Search sky targets" }).fill("East");
  await expect(page.getByRole("button", { name: "C 33 (East Veil Nebula)", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Theta Cassiopeiae (Marfak)", exact: true })).toBeVisible();
  await expect(page.getByText("matches Marfak-East", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "C 33 (East Veil Nebula)", exact: true }).click();
  const chart = page.getByRole("img", { name: "Sky chart centred on Caldwell 33" });
  await expect(chart).toBeVisible();
  await expect(chart.getByText("Caldwell 33", { exact: true })).toBeVisible();
  await expect(chart.getByText("FOV 6.0°", { exact: true })).toBeVisible();
  await expect(chart.getByText("Epsilon Cygni", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Copy target coordinates", exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.__copied.length)).toBe(1);
  const copied = await page.evaluate(() => window.__copied[0]);
  expect(copied).toContain("C 33 (East Veil Nebula)");
  expect(copied).toContain("RA (J2000): 20h 56m 19.1s  Dec (J2000): +31° 44′ 34″");
  expect(copied).toContain("UTC: 2026-10-20T00:30:00Z");
});

test("FR24 capture edits report persistence failures and omit unsupported actions", async ({ page }) => {
  let writeAttempts = 0;
  await page.route("**/entities/FR24Captures**", async (route) => {
    if (route.request().method() === "PATCH") {
      writeAttempts += 1;
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        headers: {
          "access-control-allow-origin": "http://127.0.0.1:5173",
          "access-control-allow-credentials": "true",
        },
        body: JSON.stringify({ message: "diagnostic store unavailable" }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: {
        "access-control-allow-origin": "http://127.0.0.1:5173",
        "access-control-allow-credentials": "true",
      },
      body: JSON.stringify([{
        id: "capture-row-1",
        capture_id: "CAP-1",
        file_name: "capture.json",
        capture_type: "screenshot",
        ingest_status: "queued",
        manual_review_required: false,
        synthetic_flag: true,
        sha256_hash: "abc123",
        captured_at: "2026-01-01T00:00:00Z",
        linked_observation_count: 0,
        provenance_note: "E2E capture",
      }]),
    });
  });

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "FR24 Intake", exact: true }).click();
  await page.getByText("capture.json", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "capture.json", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Queue Capture" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Link Observation" })).toHaveCount(0);

  await page.getByRole("button", { name: "Reject Capture", exact: true }).click();
  await expect(page.getByText("Diagnostic update failed", { exact: true })).toBeVisible();
  await expect(page.getByRole("table").getByText("Queued", { exact: true })).toBeVisible();
  await expect(page.locator(".fixed.inset-0.z-50").getByText("Queued", { exact: true })).toBeVisible();
  await expect(page.getByText("Diagnostic state updated", { exact: true })).toHaveCount(0);
  expect(writeAttempts).toBe(1);
});

const LIVE_URL = /\/live\/?(\?.*)?$/;

async function stubLiveFeeds(page) {
  // Upstream tile, glyph and GeoJSON hosts are not under test; the live feed
  // endpoints are stubbed so the workflow does not depend on adsb.lol uptime.
  await page.route(/^https:\/\//, (route) => route.fulfill({ status: 204 }));
  const json = (route, body) => route.fulfill({
    status: 200,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": route.request().headers().origin || "*",
      "access-control-allow-credentials": "true",
    },
    body: JSON.stringify(body),
  });
  const source = { provider: "adsb.lol", license: "ODbL-1.0", attribution: "adsb.lol contributors (ODbL 1.0)", persisted: false };
  const fused = { ...source, provider: "adsb.fi", attribution: "adsb.fi", feeds: [{ id: "adsbfi", label: "adsb.fi", url: "https://adsb.fi", license: "personal", attribution: "adsb.fi" }] };
  let recording = false;
  const sourcesReport = () => ({
    area: { lat: 18.25, lon: -66.65, radius_nm: 250 }, note: "It may still be there.",
    recorder: { recording, since_utc: recording ? "2026-11-03T16:30:00Z" : null, rows_written: 12, error: null, retention_days: 30, database_bytes: 40960 },
    sources: [{ id: "adsbfi", label: "adsb.fi", role: "primary", state: "up", reason: null, last_success_utc: "2026-11-03T16:32:00Z", interval_s: 5, aircraft: 118, only_here: 79, allowance: { limit: null, remaining: null, resets_at_utc: null }, license: "personal", url: "https://adsb.fi" }],
  });
  await page.route("**/api/console/live/sources", (route) => json(route, sourcesReport()));
  await page.route(/\/api\/console\/live\/recorder\/(start|stop)$/, (route) => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "http://127.0.0.1:5173", "access-control-allow-credentials": "true", "access-control-allow-headers": "content-type,authorization", "access-control-allow-methods": "POST" } });
    recording = route.request().url().endsWith("/start");
    return json(route, sourcesReport());
  });
  await page.route(/\/api\/console\/live\/aircraft\?/, (route) => json(route, {
    feed: "live.aircraft", status: "available", reason: null, fetched_at_utc: "2026-11-03T16:32:00Z",
    coverage: { mode: "monitored_area", complete: true }, count: 2, source: fused,
    aircraft: [
      { hex: "a37f12", flight: "AAL1512 ", t: "B738", r: "N123AA", alt_baro: 36000, gs: 430, track: 90, lat: 18.3, lon: -66.3, squawk: "3037" },
      { hex: "ae04ef", flight: "PAT079 ", t: "B190", dbFlags: 1, alt_baro: 9000, gs: 250, track: 180, lat: 18.1, lon: -66.6, squawk: "2307" },
    ],
  }));
  await page.route("**/api/console/live/trace/**", (route) => json(route, {
    feed: "adsblol.trace", status: "available", hex: "a37f12", source,
    points: [{ t: 1793723000, lat: 18.2, lon: -66.4, alt_baro: 30000 }, { t: 1793723060, lat: 18.3, lon: -66.3, alt_baro: 36000 }],
  }));
  await page.route("**/api/console/live/routes", (route) => json(route, {
    feed: "live.routes", status: "available", source, routes: [{ callsign: "AAL1512", route: "SJU - MIA", cities: "San Juan - Miami" }],
  }));
  // The last two hours are recorded; the recording holds one aircraft that the
  // live answer does not.
  const nowS = Math.floor(Date.now() / 1000);
  await page.route(/\/api\/console\/live\/recording\/activity\?/, (route) => {
    const start = Date.parse(new URL(route.request().url()).searchParams.get("start")) / 1000;
    return json(route, {
      feed: "recording.activity", status: "available", reason: null, bucket_s: 900,
      buckets: Array.from({ length: 96 }, (_, i) => {
        const t = start + i * 900;
        const kept = t > nowS - 7200 && t <= nowS;
        return { t, positions: kept ? 40 : 0, aircraft: kept ? 5 : 0, recorded_s: kept ? 900 : 0 };
      }),
    });
  });
  await page.route(/\/api\/console\/live\/replay\?/, (route) => {
    const t = Math.floor(Date.parse(new URL(route.request().url()).searchParams.get("ts")) / 1000);
    return json(route, {
      feed: "recording.replay", status: "available", clamped_to_latest: false, ts_utc: new Date(t * 1000).toISOString(),
      window: { start_utc: new Date(t * 1000).toISOString(), end_utc: new Date((t + 300) * 1000).toISOString() },
      valid_s: { air: 90, ground: 960 }, thinning: null, source: fused,
      fields: ["hex", "lat", "lon", "alt_baro", "gs", "source_type", "flight", "squawk", "t", "track", "sources"],
      frames: Array.from({ length: 30 }, (_, i) => ({
        t: t + i * 10, interval_s: 10,
        aircraft: [["a11111", 18.30 + i / 1000, -66.30, 12000, 300, "adsb_icao", "PAST01", "1200", t + i * 10, 0, ["adsbfi"]]],
      })),
    });
  });
}

test("live airspace map exposes its controls, layers, filters, panels and aircraft list", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(`page error: ${error.message}`));
  page.on("response", (response) => {
    if (response.status() >= 500) runtimeFailures.push(`${response.status()} ${response.url()}`);
  });
  await stubLiveFeeds(page);

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.locator('a[href="/live"]').first().click();
  await expect(page).toHaveURL(LIVE_URL);

  for (const name of [/Only show military/i, /\(H\)ome/, /All \(T\)racks/, /Timeline and pla\(Y\)back/, /^Filters$/, /^Show or hide panels$/, /Switch to 3\(D\)/, /\(N\)orth up/, /^Map layers$/, /^Data sources and recorder$/,
    /aircraft sidebar/, /^Fullscreen$/, /^Settings$/, /\(L\)abels/, /extensi\(O\)ns/, /trac\(K\) labels/,
    /\(M\)ulti-select/, /\(P\)ersistence/, /\(I\)solate/, /\(R\)andom/, /\(F\)ollow selected/, /^Zoom in$/, /^Zoom out$/]) {
    await expect(page.getByRole("button", { name }).first()).toBeVisible();
  }

  await page.getByRole("button", { name: /Expand aircraft sidebar/ }).click();
  const list = page.getByRole("complementary", { name: "Aircraft list" });
  await expect(list.getByText("Live aircraft in view: 2")).toBeVisible();
  await list.getByText("AAL1512").first().click();
  await expect(list.getByText("SJU - MIA (San Juan - Miami)")).toBeVisible();
  await expect(list.getByText("2 points")).toBeVisible();
  await expect(list.getByRole("link", { name: "adsb.fi" })).toHaveAttribute("href", "https://adsb.fi");

  await page.getByRole("button", { name: /Collapse aircraft sidebar/ }).click();
  await page.getByRole("button", { name: "Data sources and recorder" }).click();
  const sources = page.getByRole("dialog", { name: "Data sources" });
  await expect(sources.getByText("118 aircraft, 79 seen only here")).toBeVisible();
  await sources.getByRole("button", { name: "Start recording" }).click();
  await expect(sources.getByText("Recording", { exact: true })).toBeVisible();
  await sources.getByRole("button", { name: "Stop recording" }).click();
  await expect(sources.getByText("Not recording")).toBeVisible();
  await sources.getByRole("button", { name: "Close data sources" }).click();

  await page.getByRole("button", { name: /^Map layers$/ }).click();
  const layers = page.getByRole("dialog", { name: "Map layers" });
  await expect(layers.getByRole("radio", { name: /ESRI\.com Satellite/ })).toBeChecked();
  await layers.getByRole("radio", { name: /OpenStreetMap DE/ }).check();
  await layers.getByRole("checkbox", { name: /NOAA Infrared Sat/ }).check();
  await layers.getByRole("checkbox", { name: /NOAA Radar/ }).check();
  await expect(layers.getByText("UK AWACS Orbits")).toBeVisible();
  await page.getByRole("button", { name: "Close layer menu" }).click();

  // Filters change the list and the map together and say what they hide.
  await page.getByRole("button", { name: /Expand aircraft sidebar/ }).click();
  await page.getByRole("button", { name: "Filters", exact: true }).click();
  const filters = page.getByRole("dialog", { name: "Filters" });
  await list.getByRole("button", { name: "Clear selection" }).click();
  await filters.getByRole("combobox", { name: "Military" }).selectOption("only");
  await expect(list.getByText("Live aircraft in view: 1")).toBeVisible();
  await expect(list.getByText("AAL1512")).toHaveCount(0);
  await expect(page.getByText("1 hidden by filters")).toBeVisible();
  await filters.getByRole("button", { name: "Close filters" }).click();
  await expect(page.getByText("1 hidden by filters")).toBeVisible();
  await page.getByRole("button", { name: "Show all", exact: true }).click();
  await expect(list.getByText("Live aircraft in view: 2")).toBeVisible();

  // Every overlay can be hidden, stays hidden after a reload, and comes back.
  const strip = page.getByText(/1 military · 0 on the ground/);
  await expect(strip).toBeVisible();
  await page.getByRole("button", { name: "Show or hide panels" }).click();
  const menu = page.getByRole("dialog", { name: "Panels" });
  await menu.getByRole("checkbox", { name: "Status strip" }).uncheck();
  await menu.getByRole("checkbox", { name: "Aircraft list" }).uncheck();
  await expect(strip).toHaveCount(0);
  await expect(list).toHaveCount(0);
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("button", { name: "Show or hide panels" })).toBeVisible();
  await expect(strip).toHaveCount(0);
  await page.getByRole("button", { name: "Show or hide panels" }).click();
  await menu.getByRole("checkbox", { name: "Status strip" }).check();
  await expect(strip).toBeVisible();
  await menu.getByRole("button", { name: "Hide everything" }).click();
  await expect(page.getByTestId("live-panels")).toBeHidden();
  await expect(page.locator(".maplibregl-ctrl-attrib a", { hasText: "adsb.fi" })).toBeVisible();
  await page.keyboard.press("Alt+m");
  await expect(strip).toBeVisible();

  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

const sharedMap = (page) => page.evaluate(() => {
  const map = globalThis.__skywatcherMaps.shared;
  return {
    pitch: Math.round(map.getPitch()), bearing: Math.round(map.getBearing()), maxPitch: map.getMaxPitch(),
    terrain: Boolean(map.getTerrain()), layer3d: Boolean(map.getLayer("sw-aircraft-3d")),
    flat: map.getLayer("sw-aircraft") ? map.getLayoutProperty("sw-aircraft", "visibility") : null,
    own: (map.getStyle()?.layers || []).filter((layer) => layer.id.startsWith("sw-")).length,
  };
});

test("live airspace plays the recording apart from live aircraft, turns, tilts and leaves other views as they were", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));
  await stubLiveFeeds(page);
  await page.goto("/observations", { waitUntil: "domcontentloaded" });
  await expect(page.locator(".shared-map-host canvas.maplibregl-canvas")).toBeVisible();
  const before = await sharedMap(page);
  await page.locator('a[href="/live"]').first().click();
  await page.getByRole("button", { name: /Expand aircraft sidebar/ }).click();
  const list = page.getByRole("complementary", { name: "Aircraft list" });
  await expect(list.getByText("AAL1512")).toBeVisible();

  await page.getByRole("button", { name: /Timeline and pla/ }).click();
  const timeline = page.getByRole("region", { name: "Timeline" });
  await expect(timeline.locator('[data-state="recorded"]').first()).toBeVisible();
  await timeline.getByRole("button", { name: "Play the last hour" }).click();
  await expect(timeline.getByText("Your recording")).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /REPLAY · 1 aircraft/ })).toBeVisible();
  await expect(list.getByText("PAST01")).toBeVisible();
  await expect(list.getByText("AAL1512")).toHaveCount(0);
  await timeline.getByRole("button", { name: "Pause" }).click();
  await expect(page).toHaveURL(/time=20/);
  const clock = timeline.getByTestId("timeline-clock");
  const paused = await clock.innerText();
  await timeline.getByRole("button", { name: "One step forward" }).click();
  await expect(clock).not.toHaveText(paused);
  // Closing the timeline does not hide that this is the past.
  await timeline.getByRole("button", { name: "Close timeline" }).click();
  await expect(page.getByRole("status").filter({ hasText: /REPLAY/ })).toBeVisible();
  await page.getByRole("button", { name: "Back to live" }).click();
  await expect(list.getByText("AAL1512")).toBeVisible();
  await expect(list.getByText("PAST01")).toHaveCount(0);

  // A time that cannot be played says why and does not leave live aircraft up.
  await page.route(/\/api\/console\/live\/replay\?/, (route) => route.fulfill({
    status: 200, contentType: "application/json",
    headers: { "access-control-allow-origin": route.request().headers().origin || "*", "access-control-allow-credentials": "true" },
    body: JSON.stringify({ status: "upstream_unavailable", reason: "No history for this time.", frames: [] }),
  }));
  await page.getByRole("button", { name: /Timeline and pla/ }).click();
  await timeline.getByRole("button", { name: "Play the last hour" }).click();
  await timeline.getByRole("button", { name: "Close timeline" }).click();
  await expect(page.getByText("Playback: No history for this time.")).toBeVisible();
  await expect(list.getByText("AAL1512")).toHaveCount(0);
  await page.getByRole("button", { name: "Back to live" }).click();
  await expect(list.getByText("AAL1512")).toBeVisible();

  expect(await sharedMap(page)).toMatchObject({ terrain: false, layer3d: false, pitch: 0, flat: "visible" });
  await page.getByRole("button", { name: /Switch to 3/ }).click();
  await expect.poll(async () => (await sharedMap(page)).pitch).toBe(60);
  expect(await sharedMap(page)).toMatchObject({ terrain: true, layer3d: true, flat: "none" });
  await expect(page.getByText("Heights drawn 3× taller")).toBeVisible();
  await expect(page).toHaveURL(/3d=1/);
  await page.getByRole("button", { name: /Switch to 2/ }).click();
  await expect.poll(async () => sharedMap(page)).toMatchObject({ terrain: false, layer3d: false, pitch: 0, flat: "visible" });
  await page.evaluate(() => globalThis.__skywatcherMaps.shared.jumpTo({ bearing: 45, pitch: 40 }));
  await page.getByRole("button", { name: /map turned 45°, tilted 40°/ }).click();
  await expect.poll(async () => (await sharedMap(page)).bearing).toBe(0);
  await page.evaluate(() => globalThis.__skywatcherMaps.shared.jumpTo({ bearing: 45, pitch: 40 }));

  await page.locator('a[href="/observations"]').first().click();
  await expect(page).toHaveURL(/\/observations/);
  await expect.poll(async () => sharedMap(page)).toEqual({ ...before });
  expect(new URL(page.url()).search).toBe("");
  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("a link opens the live map as it was shared, and on a phone one panel opens at a time", async ({ page }) => {
  await stubLiveFeeds(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/live?at=18.35,-66.1,9&turn=20&map=ofm_dark&filter=%7B%22military%22%3A%22only%22%7D", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("button", { name: "Dark", exact: true })).toHaveAttribute("aria-pressed", "true");
  // The stubbed host has no such style: the page says so and still draws the aircraft.
  await expect(page.getByText(/Map background could not be loaded/)).toBeVisible();
  await expect.poll(async () => (await sharedMap(page)).flat).toBe("visible");
  await expect(page.getByRole("button", { name: "Filters: 1 on" })).toBeVisible();
  await expect.poll(async () => (await sharedMap(page)).bearing).toBe(20);

  await page.getByRole("button", { name: "Filters: 1 on" }).click();
  await expect(page.getByRole("dialog", { name: "Filters" })).toBeVisible();
  await page.getByRole("button", { name: "Map layers" }).click();
  await expect(page.getByRole("dialog", { name: "Map layers" })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Filters" })).toHaveCount(0);
  await page.getByRole("button", { name: /Timeline and pla/ }).click();
  await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Map layers" })).toHaveCount(0);

  // The feeds' credit is neither covered nor cut off.
  const credit = page.locator(".maplibregl-ctrl-attrib a", { hasText: "adsb.fi" });
  await expect(credit).toBeVisible();
  expect(await credit.evaluate((link) => {
    const box = link.getBoundingClientRect();
    const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    return link === top || link.contains(top);
  })).toBe(true);
});

test("OceanWatcher lists last known vessels, shows a track, and keeps old positions when the source fails", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(`page error: ${error.message}`));
  await page.route(/^https:\/\//, (route) => route.fulfill({ status: 204 }));
  const json = (route, body) => route.fulfill({
    status: 200,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": route.request().headers().origin || "*",
      "access-control-allow-credentials": "true",
    },
    body: JSON.stringify(body),
  });
  const source = { provider: "Open Waters", attribution: ["Open Waters AIS (https://openwaters.io/ais/)"], persisted: false };
  const now = new Date().toISOString();
  const vessel = (mmsi, name, extra) => ({
    record_id: `vessel_${mmsi}`, mmsi, vessel_name: name, observed_at: now, lat: 18.5, lon: -66.1, sog_kn: 12, cog_deg: 90,
    heading_deg: 90, nav_status: 0, ship_type: 70, imo: null, call_sign: null, flag: null, destination: null,
    length_m: null, beam_m: null, draught_m: null, ...extra,
  });
  let down = false;
  await page.route(/\/api\/ocean\/vessels$/, (route) => json(route, down
    ? { status: "upstream_unavailable", reason: "Open Waters could not be reached.", vessels: [], source }
    : {
      status: "available", reason: null, fetched_at_utc: now, count: 2, rejected: 0, truncated: false, source, bbox: [-68.5, 17.3, -64.4, 19.2],
      vessels: [
        vessel("338000001", "SYNTHETIC ONE", {}),
        vessel("338000002", "SYNTHETIC TWO", { sog_kn: 0, ship_type: 37, lon: -66.4, observed_at: "2026-01-01T00:00:00Z" }),
      ],
    }));
  await page.route(/\/api\/ocean\/vessels\/338000001\/track/, (route) => json(route, {
    status: "available", reason: null, hours: 24, count: 2, source, fetched_at_utc: now,
    points: [{ lat: 18.5, lon: -66.3, new_leg: true }, { lat: 18.5, lon: -66.1, new_leg: false }],
  }));

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.locator('a[href="/ocean"]').first().click();
  await expect(page.getByRole("heading", { name: "OceanWatcher", exact: true })).toBeVisible();
  const rendered = (layer) => page.evaluate((id) => {
    const map = globalThis.__skywatcherMaps?.shared;
    return map?.getLayer(id) ? map.queryRenderedFeatures({ layers: [id] }).map((f) => f.properties.mmsi) : null;
  }, layer);
  await expect.poll(() => rendered("ocean-vessel-arrows")).toEqual(["338000001"]);
  await expect.poll(() => rendered("ocean-vessel-dots")).toEqual(["338000002"]);

  await page.getByRole("button", { name: "Fit the whole watched area" }).click();
  await expect.poll(() => page.evaluate(() => {
    const bounds = globalThis.__skywatcherMaps.shared.getBounds();
    return bounds.contains([-68.5, 17.3]) && bounds.contains([-64.4, 19.2]);
  })).toBe(true);

  await page.getByRole("button", { name: "List", exact: true }).click();
  await page.getByRole("button", { name: "SYNTHETIC ONE" }).click();
  await page.getByRole("button", { name: "Show track" }).click();
  await expect(page.getByText(/2 positions in the 24 hours before/)).toBeVisible();

  down = true;
  await page.getByRole("button", { name: "Refresh vessel positions" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "not updating" })).toBeVisible();
  await expect(page.getByRole("button", { name: "SYNTHETIC ONE" })).toBeVisible();

  // Leaving the view takes its layers off the shared map.
  await page.locator('a[href="/observations"]').first().click();
  await expect.poll(() => page.evaluate(() => (globalThis.__skywatcherMaps.shared.getStyle()?.layers || []).filter((l) => l.id.startsWith("ocean-")).length)).toBe(0);
  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("OceanWatcher imports a past day and shows it at the selected time", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(`page error: ${error.message}`));
  await page.route(/^https:\/\//, (route) => route.fulfill({ status: 204 }));
  const json = (route, body, status = 200) => route.fulfill({
    status,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": route.request().headers().origin || "*",
      "access-control-allow-credentials": "true",
      "access-control-allow-headers": "*",
      "access-control-allow-methods": "GET, POST, DELETE",
    },
    body: JSON.stringify(body),
  });
  const year = new Date().getUTCFullYear() - 1;
  const day = `${year}-09-15`;
  const source = { attribution: ["NOAA MarineCadastre (https://hub.marinecadastre.gov/pages/vesseltraffic)"] };
  const receipt = { day, vessels: 2, area_rows: 40, kept_rows: 20, rejected_rows: 0, thin_minutes: 5, imported_at: `${year}-12-30T00:00:00Z` };
  let imported = false;
  let running = 0;
  const status = () => {
    // One answer while it runs, then done.
    if (running > 0 && (running -= 1) === 0) imported = true;
    return {
      days: imported ? [receipt] : [], storage_bytes: 3e6, first_year: 2025, max_import_days: 31, coverage_note: "Received vessels only.", source,
      imports: running > 0 ? [{ day, status: "RUNNING", bytes_done: 145, bytes_total: 290, message: null }] : [],
    };
  };
  await page.route(/\/api\/ocean\/vessels$/, (route) => json(route, { status: "empty", reason: null, vessels: [], count: 0, rejected: 0, fetched_at_utc: new Date().toISOString(), source }));
  await page.route(/\/api\/ocean\/history\/status$/, (route) => json(route, status()));
  await page.route(/\/api\/ocean\/history\/available/, (route) => json(route, { status: "available", days: route.request().url().includes(`year=${year}`) ? { [day]: 290e6 } : {} }));
  await page.route(/\/api\/ocean\/history\/imports$/, (route) => {
    if (route.request().method() !== "POST") return json(route, {});
    expect(route.request().postDataJSON()).toEqual({ start: day, end: day });
    running = 3;
    return json(route, status(), 202);
  });
  await page.route(/\/api\/ocean\/history\/corridors/, (route) => json(route, { day, baseline_days: 0, min_baseline_days: 7, corridors: [{ corridor_id: "sj_corridor", name: "San Juan regional corridor", vessels: 2, average: null, lowest: null, highest: null, outside_range: null }] }));
  await page.route(/\/api\/ocean\/history\/days\/[^/]+\/vessels/, (route) => {
    const until = Number(new URL(route.request().url()).searchParams.get("until"));
    const vessel = (mmsi, minute) => ({
      record_id: `vessel_${mmsi}`, mmsi, vessel_name: `PAST ${mmsi.slice(-1)}`, lat: 18.5, lon: mmsi.endsWith("1") ? -66.1 : -66.4, sog_kn: 9, cog_deg: 90,
      observed_at: `${day}T${String(Math.floor(minute / 60)).padStart(2, "0")}:00:00Z`, heading_deg: null, nav_status: 0, ship_type: 70,
      imo: null, call_sign: null, flag: null, destination: null, length_m: null, beam_m: null, draught_m: null,
    });
    // One is heard at 12:00, the other only at 01:00.
    return json(route, { day, until, count: 2, vessels: [vessel("338000001", until === 720 ? 720 : 60), vessel("338000002", 60)] });
  });

  await page.goto("/ocean", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "History", exact: true }).click();
  await expect(page.getByText(/1 day, 290 MB to download/)).toBeVisible();
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText("Importing 50 %")).toBeVisible();
  await expect(page.getByLabel("Imported day")).toHaveValue(day, { timeout: 15_000 });

  const rendered = (layer) => page.evaluate((id) => {
    const map = globalThis.__skywatcherMaps?.shared;
    return map?.getLayer(id) ? map.queryRenderedFeatures({ layers: [id] }).map((f) => f.properties.mmsi) : null;
  }, layer);
  await expect.poll(() => rendered("ocean-vessel-arrows")).toEqual(["338000001"]);
  await expect.poll(() => rendered("ocean-vessel-dots")).toEqual(["338000002"]);
  await expect(page.getByText("Import more days to compare this one with.")).toBeVisible();

  // Phones have the switch in the first panel, which is the one that opens.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/ocean", { waitUntil: "domcontentloaded" });
  await page.evaluate(() => window.localStorage.clear());
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "History", exact: true }).click();
  await expect(page.getByLabel("Imported day")).toHaveValue(day);
  await expect.poll(() => rendered("ocean-vessel-arrows")).toEqual(["338000001"]);

  // Back in Live, nothing from the past day stays on the map.
  await page.getByRole("button", { name: "Live", exact: true }).click();
  await expect.poll(() => rendered("ocean-vessel-arrows")).toEqual([]);
  await expect.poll(() => rendered("ocean-vessel-dots")).toEqual([]);
  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("Sky Cameras lists public cameras, switches to links only, and queues contributions for review", async ({ page }) => {
  const headers = {
    "access-control-allow-origin": "http://127.0.0.1:5173",
    "access-control-allow-credentials": "true",
  };
  const json = (body, status = 200) => ({ status, contentType: "application/json", headers, body: JSON.stringify(body) });
  // Keep third-party players offline in CI; the iframe element is what we assert on.
  await page.route(/^https:\/\/(www\.youtube-nocookie\.com|player\.vimeo\.com)\//, (route) => route.abort());

  let submitted = null;
  const pending = {
    id: "0123456789abcdef0123456789abcdef",
    kind: "camera_link",
    title: "Playa Jobos",
    url: "https://example.org/jobos",
    categories: ["beach"],
    municipality: "Isabela",
    license: "display-only",
    contributor: null,
    contact: null,
    description: null,
    status: "pending",
    media_url: null,
    file_name: null,
  };
  await page.route(/\/api\/sky-cameras\/submissions(\?|$)/, (route) => {
    if (route.request().method() === "POST") {
      submitted = route.request().postDataBuffer()?.toString("latin1") ?? "";
      return route.fulfill(json({ id: pending.id, status: "pending", message: "Thanks! Your submission is in the review queue and will appear once a reviewer approves it." }, 201));
    }
    return route.fulfill(json({ status: "pending", count: 1, submissions: [pending] }));
  });
  let decision = null;
  await page.route(/\/api\/sky-cameras\/submissions\/[0-9a-f]+\/decision$/, (route) => {
    decision = route.request().postDataJSON();
    return route.fulfill(json({ ...pending, status: decision.decision }));
  });

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Sky Cameras", exact: true }).click();
  await expect(page).toHaveURL(/\/sky-cameras\/?$/);
  await expect(page.locator('a[href="/sky-cameras"]')).toHaveAttribute("aria-current", "page");

  // Real catalog from the backend: an embeddable stream gets a player, a link-out camera does not.
  const sonesta = page.getByRole("article", { name: "Isla Verde Beach — Royal Sonesta San Juan", exact: true });
  await expect(sonesta.locator("iframe")).toHaveAttribute("src", /^https:\/\/www\.youtube-nocookie\.com\/embed\//);
  const condado = page.getByRole("article", { name: "Condado Lagoon", exact: true });
  await expect(condado.locator("iframe")).toHaveCount(0);
  await expect(condado.getByRole("link", { name: /Open live stream/ })).toHaveAttribute("href", /^https:\/\/www\.skylinewebcams\.com\//);
  await expect(page.getByRole("region", { name: "Coverage" })).toContainText("/78");

  await page.getByRole("button", { name: "Players on" }).click();
  await expect(page.locator("iframe")).toHaveCount(0);
  await page.getByRole("button", { name: "Links only" }).click();

  await page.getByRole("group", { name: "Category" }).getByRole("button", { name: "Lagoon" }).click();
  await expect(condado).toBeVisible();
  await expect(sonesta).toHaveCount(0);

  await page.getByRole("button", { name: "Contribute" }).click();
  const form = page.getByRole("form", { name: "Contribute" });
  await form.getByLabel("Title").fill("Playa Jobos");
  await form.getByLabel(/Camera page link/).fill("https://example.org/jobos");
  await form.getByLabel("Beach", { exact: true }).check();
  await form.getByLabel(/already shown to the public/).check();
  await form.getByLabel(/no identifiable people/).check();
  await form.getByRole("button", { name: "Send for review" }).click();
  await expect(form.getByRole("status")).toContainText("review queue");
  expect(submitted).toContain("camera_link");
  expect(submitted).toContain("https://example.org/jobos");

  await page.getByRole("button", { name: "Review queue" }).click();
  const queue = page.getByRole("region", { name: "Review queue" });
  await expect(queue.getByText("Playa Jobos", { exact: true })).toBeVisible();
  await queue.getByRole("button", { name: "Approve" }).click();
  await expect.poll(() => decision?.decision).toBe("approved");
});

test("dirt-path tracer traces an uploaded image through the real backend", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 500) runtimeFailures.push(`${response.status()} ${response.url()}`);
  });

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Dirt-Path Tracer", exact: true }).click();
  await expect(page).toHaveURL(/\/satim\/dirt-paths\/?$/);
  await expect(page.locator('a[href="/satim/dirt-paths"]')).toHaveAttribute("aria-current", "page");
  await expect(page.getByText(/No image yet/)).toBeVisible();

  await page
    .getByLabel("Image to trace")
    .setInputFiles(path.join(here, "fixtures", "synthetic-forest-track.png"));
  const trace = page.getByRole("button", { name: "Trace paths" });
  await expect(trace).toBeVisible();

  // Restrict to the lower half, then trace with the real (unmocked) backend.
  await page.getByRole("button", { name: "Select region" }).click();
  const overlay = page.getByRole("img", { name: "Traced dirt paths" });
  await overlay.scrollIntoViewIfNeeded();
  const box = await overlay.boundingBox();
  await page.mouse.move(box.x + 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width - 2, box.y + box.height - 2, { steps: 5 });
  await page.mouse.up();
  await expect(page.getByLabel("Region")).toContainText(/region \d+,\d+ → \d+,\d+/);

  const response = page.waitForResponse((r) => r.url().endsWith("/api/satim/dirt-paths"));
  await trace.click();
  expect((await response).status()).toBe(200);

  const results = page.getByRole("region", { name: "Trace results" });
  await expect(results).toContainText("path candidates");
  await expect(results).toContainText("Review required");
  await expect(overlay.locator("polyline").first()).toBeVisible();
  await results.getByRole("button", { name: "DP-001" }).click();
  await expect(page.getByRole("region", { name: "Path detail" })).toContainText("unpaved linear clearing");

  const download = page.waitForEvent("download");
  await results.getByRole("button", { name: "JSON" }).click();
  expect((await download).suggestedFilename()).toBe("synthetic-forest-track.dirt-paths.json");

  await page.getByRole("button", { name: "Clear region" }).click();
  await expect(page.getByText(/result below is for a different image or region/)).toBeVisible();
  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("scene sweep opens a saved result and shows checked, ranked sites through the real backend", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 500) runtimeFailures.push(`${response.status()} ${response.url()}`);
  });

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Scene Sweep", exact: true }).click();
  await expect(page).toHaveURL(/\/satim\/scene-sweep\/?$/);
  await expect(page.getByTestId("sweep-mode")).toBeVisible();

  // A synthetic frame and a saved answer for it: no model is called.
  await page.getByLabel("Images to sweep").setInputFiles(path.join(here, "fixtures", "synthetic-scene-sweep.jpg"));
  await page.getByLabel("Saved sweep result").setInputFiles(path.join(here, "fixtures", "synthetic-scene-sweep.result.json"));
  await expect(page.getByTestId("sweep-mode")).toContainText("Nothing is sent");
  const response = page.waitForResponse((r) => r.url().endsWith("/api/satim/scene-sweep"));
  await page.getByRole("button", { name: "Sweep 1 image" }).click();
  expect((await response).status()).toBe(200);

  const sites = page.getByRole("region", { name: "Sites to review" });
  await expect(sites).toContainText("Paired structures +1");
  await expect(sites).toContainText("not a probability");
  await expect(page.getByRole("button", { name: "All images swept" })).toBeDisabled();
  await sites.getByRole("listitem").first().getByRole("button").click();
  await expect(page.getByRole("region", { name: "Image detail" })).toBeInViewport();
  await expect(page.getByRole("region", { name: "Feature detail" })).toContainText("Municipal water tank");
  await expect(page.getByRole("group", { name: "Flight context" })).toContainText("not confirmed in the visible map area");

  const overlay = page.getByRole("img", { name: "Features found in the image" });
  await expect(overlay.locator("[data-feature-id]")).toHaveCount(3);
  await page.getByLabel("Show rejected (1)").check();
  await expect(overlay.locator("[data-feature-id]")).toHaveCount(4);

  const download = page.waitForEvent("download");
  await sites.getByRole("button", { name: "Export (homes redacted)" }).click();
  expect((await download).suggestedFilename()).toBe("scene-sweep.export.json");
  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("Flight Archive track files import a KML through the real backend and draw it on the shared map", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 500) runtimeFailures.push(`${response.status()} ${response.url()}`);
  });
  // A gx:Track over San Juan. The bytes are fixed, so a rerun gets the stored
  // import back (200, "Already stored") instead of adding another.
  const kml = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2">',
    "<Document><name>N9E2E/E2ETRK1</name><Placemark><name>e2e trail</name><gx:Track>",
    "<when>2026-03-01T12:00:00Z</when><gx:coord>-66.10 18.40 300</gx:coord>",
    "<when>2026-03-01T12:01:00Z</when><gx:coord>-66.05 18.44 450</gx:coord>",
    "<when>2026-03-01T12:02:00Z</when><gx:coord>-66.00 18.46 600</gx:coord>",
    "</gx:Track></Placemark></Document></kml>",
  ].join("");

  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Flight Archive", exact: true }).click();
  await expect(page).toHaveURL(/\/flight-archive\/?$/);
  await page.getByRole("tab", { name: "Track files" }).click();

  const upload = page.waitForResponse(
    (r) => new URL(r.url()).pathname.endsWith("/api/tracks/imported") && r.request().method() === "POST",
  );
  await page.getByLabel("Import track files (CSV, KML, KMZ or GPX)").setInputFiles({
    name: "e2e-gx-track.kml",
    mimeType: "application/vnd.google-earth.kml+xml",
    buffer: Buffer.from(kml),
  });
  const response = await upload;
  expect([200, 201]).toContain(response.status());
  const stored = await response.json();
  expect(stored).toMatchObject({ status: "READY", track_count: 1, point_count: 3, manifestation: "KML_GX_TRACK" });

  await expect(page.getByRole("list", { name: "Import receipts" })).toContainText(
    `as import #${stored.import_id}: 1 track(s), 3 point(s)`,
  );
  await expect(page.getByLabel("Import provenance")).toContainText(stored.source_sha256);
  const tracks = page.getByRole("table", { name: `Tracks in import #${stored.import_id}` });
  await expect(tracks).toContainText("E2ETRK1");
  await expect(tracks).toContainText("Timestamped track");

  // The original file downloads byte for byte.
  const sourceHref = await page.getByRole("link", { name: /Download original/ }).getAttribute("href");
  const original = await page.request.get(new URL(sourceHref, page.url()).href);
  expect(original.status()).toBe(200);
  expect(await original.text()).toBe(kml);

  // Open on map: the shared map holds exactly the stored geometry for that track.
  const openOnMap = tracks.getByRole("link", { name: /Open on map/ });
  const trackId = Number(new URL(await openOnMap.getAttribute("href"), page.url()).searchParams.get("imported_track"));
  expect(trackId).toBeGreaterThan(0);
  await openOnMap.click();
  await expect(page).toHaveURL(new RegExp(`/routes\\?imported_track=${trackId}$`));
  await expect
    .poll(
      () => page.evaluate(async (id) => {
        const map = globalThis.__skywatcherMaps?.shared;
        const source = map?.getSource("imported-tracks");
        if (!source || map.getLayoutProperty("imported-tracks-line", "visibility") !== "visible") return null;
        const data = await source.getData();
        const feature = (data?.features ?? []).find((f) => Number(f.properties?.track_id) === id);
        return feature ? feature.geometry.coordinates : null;
      }, trackId),
      { message: "the shared map never drew the imported track", timeout: 15_000 },
    )
    .toEqual([[-66.1, 18.4], [-66.05, 18.44], [-66.0, 18.46]]);
  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

// ADR-0004: the map is the backdrop. These are the properties the standard
// names; a layout change that breaks one of them fails here.
const MAP_VIEWS = ["/observations", "/routes", "/airports", "/spatial-truth", "/console", "/live", "/ocean"];

async function mapBox(page) {
  return page.evaluate(() => {
    const canvas = document.querySelector(".shared-map-host canvas.maplibregl-canvas");
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    return [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)];
  });
}

test("one map fills the window on every map view and overlays never resize it", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));

  await page.goto("/observations", { waitUntil: "domcontentloaded" });
  const canvas = page.locator(".shared-map-host canvas.maplibregl-canvas");
  await expect(canvas).toBeVisible();
  const viewport = page.viewportSize();
  const windowBox = [0, 0, viewport.width, viewport.height];
  await canvas.evaluate((node) => { node.dataset.sameMap = "yes"; });

  // In-app navigation: the map must be the same element on every view.
  for (const route of MAP_VIEWS) {
    await page.locator(`a[href="${route}"]`).first().click();
    await expect(page).toHaveURL(new RegExp(`${route}/?$`));
    await expect(canvas).toHaveAttribute("data-same-map", "yes");
    expect(await mapBox(page), `map box on ${route}`).toEqual(windowBox);
  }

  // A data-first page hides the map without destroying it and scrolls normally.
  await page.locator('a[href="/readiness"]').first().click();
  await expect(page.locator(".shared-map-host")).toBeHidden();
  await page.locator('a[href="/observations"]').first().click();
  await expect(canvas).toHaveAttribute("data-same-map", "yes");

  // Panels, the hidden sidebar and map-only mode leave the map box alone.
  for (const label of ["Layers", "Tools", "Track", "GIS"]) {
    await page.getByRole("button", { name: label, exact: true }).first().click();
    expect(await mapBox(page), `map box with ${label} open`).toEqual(windowBox);
  }
  await page.getByRole("button", { name: "Close navigation" }).click();
  expect(await mapBox(page)).toEqual(windowBox);
  await page.getByRole("button", { name: "Open navigation" }).click();

  await page.getByRole("button", { name: "Map only" }).first().click();
  const restore = page.getByRole("button", { name: "Show controls" });
  await expect(restore).toBeFocused();
  await expect(page.locator(".shell-chrome")).toHaveAttribute("inert", "");
  expect(await mapBox(page)).toEqual(windowBox);
  await page.keyboard.press("Escape");
  await expect(restore).toBeHidden();
  await expect(page.getByRole("button", { name: "Map only" }).first()).toBeFocused();

  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("shared overlay panels close to their toggle, survive a reload, and show one at a time on a phone", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));
  const toggle = (id) => page.locator(`#overlay-toggle-tool-${id}`);
  const panel = (id) => page.locator(`#overlay-panel-tool-${id}`);

  await page.goto("/observations", { waitUntil: "domcontentloaded" });
  await page.evaluate(() => {
    for (const key of Object.keys(localStorage)) if (key.startsWith("skywatcher.overlay.")) localStorage.removeItem(key);
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.locator(".shared-map-host canvas.maplibregl-canvas")).toBeVisible();

  // A toggle names the panel it controls and says whether that panel is open.
  await expect(toggle("layers")).toHaveAttribute("aria-controls", "overlay-panel-tool-layers");
  await expect(toggle("layers")).toHaveAttribute("aria-pressed", "false");
  await expect(panel("layers")).toBeHidden();
  await expect(panel("layers")).toHaveAttribute("inert", "");

  // Closing a panel from inside it hands focus back to its toggle.
  await toggle("layers").click();
  await expect(toggle("layers")).toHaveAttribute("aria-pressed", "true");
  await expect(panel("layers")).toBeVisible();
  await expect(panel("layers")).not.toHaveAttribute("inert", "");
  await panel("layers").getByRole("button", { name: "Close Layers" }).click();
  await expect(panel("layers")).toBeHidden();
  await expect(panel("layers")).toHaveAttribute("inert", "");
  await expect(toggle("layers")).toBeFocused();

  // On a wide window several panels stay open together, and a reload keeps them.
  await toggle("layers").click();
  await toggle("tools").click();
  await expect(panel("layers")).toBeVisible();
  await expect(panel("tools")).toBeVisible();
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(panel("layers")).toBeVisible();
  await expect(panel("tools")).toBeVisible();
  await expect(toggle("tools")).toHaveAttribute("aria-pressed", "true");
  await expect(panel("track")).toBeHidden();

  // On a phone, opening one panel closes the others.
  await page.setViewportSize({ width: 390, height: 800 });
  await expect(page.locator(".map-frame")).toHaveAttribute("data-compact", "true");
  await toggle("track").click();
  await expect(panel("track")).toBeVisible();
  await expect(panel("layers")).toBeHidden();
  await expect(panel("tools")).toBeHidden();
  await expect(toggle("layers")).toHaveAttribute("aria-pressed", "false");

  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("a scroll box is named and focusable only while it scrolls, keeps focus when the window loses it, and lets go once focus leaves", async ({ page }) => {
  const runtimeFailures = [];
  page.on("pageerror", (error) => runtimeFailures.push(error.message));

  await page.setViewportSize({ width: 480, height: 800 });
  await page.goto("/readiness", { waitUntil: "domcontentloaded" });
  const strip = page.locator('[data-shell-part="strip"]');
  await expect(strip).toBeVisible();
  const overflows = () => strip.evaluate((node) => node.scrollWidth > node.clientWidth);

  // Too narrow for its cells: a named group with its own tab stop.
  expect(await overflows()).toBe(true);
  await expect(strip).toHaveAttribute("role", "group");
  await expect(strip).toHaveAttribute("aria-label", "System status");
  await expect(strip).toHaveAttribute("tabindex", "0");

  // Focused, then wide enough that nothing scrolls: focus is kept, the stop is focus-only.
  await strip.focus();
  await page.setViewportSize({ width: 4000, height: 800 });
  await expect.poll(overflows).toBe(false);
  await expect(strip).toBeFocused();
  await expect(strip).toHaveAttribute("tabindex", "-1");

  // The window loses focus (another tab or app): the strip gets blur but stays
  // the active element, so it keeps focus and its name. Playwright pages always
  // count as focused, so the blur is dispatched here as the browser would.
  await strip.evaluate((node) => node.dispatchEvent(new FocusEvent("blur")));
  await expect(strip).toBeFocused();
  await expect(strip).toHaveAttribute("tabindex", "-1");
  await expect(strip).toHaveAttribute("role", "group");
  await expect(strip).toHaveAttribute("aria-label", "System status");

  // Focus leaves: nothing scrolls there, so nothing is named or reachable.
  await page.keyboard.press("Tab");
  await expect(strip).not.toBeFocused();
  await expect(strip).not.toHaveAttribute("tabindex", /.*/);
  await expect(strip).not.toHaveAttribute("role", /.*/);
  await expect(strip).not.toHaveAttribute("aria-label", /.*/);

  // Narrow again: the stop and the name come back.
  await page.setViewportSize({ width: 480, height: 800 });
  await expect(strip).toHaveAttribute("tabindex", "0");
  await expect(strip).toHaveAttribute("role", "group");

  expect(runtimeFailures, runtimeFailures.join("\n")).toEqual([]);
});

test("the console view makes no outside request, on direct load and after a networked view", async ({ page }) => {
  const local = /^(http:\/\/127\.0\.0\.1[:/]|data:|blob:)/;
  let recording = false;
  const outside = [];
  page.on("request", (request) => {
    if (recording && !local.test(request.url())) outside.push(request.url());
  });
  // Outside hosts are answered here, so the test does not depend on the network.
  await page.route((url) => !local.test(url.href), (route) => route.fulfill({ status: 204, body: "" }));

  const exercise = async () => {
    await page.mouse.move(700, 400);
    await page.mouse.wheel(0, -600);
    await page.mouse.down();
    await page.mouse.move(520, 320, { steps: 4 });
    await page.mouse.up();
    await page.waitForTimeout(1200);
  };

  recording = true;
  await page.goto("/console", { waitUntil: "domcontentloaded" });
  await expect(page.locator(".shared-map-host canvas.maplibregl-canvas")).toBeVisible();
  await expect(page.getByText("Map runtime available", { exact: false }).first()).toBeVisible();
  await exercise();
  expect(outside, "direct load").toEqual([]);

  recording = false;
  await page.locator('a[href="/live"]').first().click();
  await expect(page).toHaveURL(LIVE_URL);
  await page.waitForTimeout(1200);
  await page.locator('a[href="/console"]').first().click();
  await expect(page).toHaveURL(/\/console\/?$/);
  await expect(page.getByText("Map runtime available", { exact: false }).first()).toBeVisible();
  await page.waitForTimeout(600); // requests for the previous style that were already in flight
  recording = true;
  await exercise();
  expect(outside, "after /live").toEqual([]);
});
