// Runtime receipt spec. Each test makes one observation in a real browser
// against this repository's backend (started by runtime-receipt.playwright.config.mjs,
// serving the data committed in this repository) and records it with check();
// the shared reporter turns the records into .federation/runtime-receipt.json.
// What each dimension must cover is the rule in thehub-pr
// federation-audit/README.md, "Runtime receipts":
//
//   data      every route of an active capability that declares backend
//             endpoints: the page renders, a backend request returns 2xx, none
//             returns 400 or more, and the page raises no error;
//   identity  each observation's observation_id agrees across
//             GET /api/entities/AirspaceObservations, the drawer its table row
//             opens on /observations, and GET /api/entities/AirspaceObservations/{id};
//   geometry  on each evidence view of the shared map, the features in a map
//             source equal the backend payload that feeds it (count, and the
//             coordinates of every feature, matched by id) and at least one of
//             them is rendered;
//   device    every route on desktop and on mobile web renders without errors or
//             horizontal overflow, with backend data where the route has any.
//
// Routes come from .federation/gui-capabilities.json, so a new route is covered,
// or fails, without editing this file. No route has parameters.
//
// The run uses no outside network. Every browser request to a host other than
// the frontend and the backend is aborted (map tiles, terrain tiles, video
// embeds); the config points the backend's outside feeds (adsb.lol behind /live,
// Open Waters behind /ocean) at a closed local port. So both pages show the state
// the backend reports offline, and the data check asserts that they say so.
//
// The map is read through the development-only handle frontend/src/map/testHandle.js
// (globalThis.__skywatcherMaps.shared). /live, /ocean and /console also show the
// map, but draw no backend geometry in this run: the first two draw only aircraft
// and vessels from feeds the backend cannot reach here, and /console draws a fixed frontend
// extent and capability-gated layers. They have no geometry check.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { check } from "./support/runtime-receipt.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const manifest = JSON.parse(
  fs.readFileSync(path.join(here, "..", "..", ".federation", "gui-capabilities.json"), "utf8"),
);
const active = manifest.capabilities.filter((capability) => (capability.status ?? "active") === "active");
const unique = (items) => [...new Set(items)].sort();
const ROUTES = unique(active.flatMap((capability) => capability.frontend?.routes ?? []));
const BACKED = new Set(
  active
    .filter((capability) => capability.backend?.endpoints?.length)
    .flatMap((capability) => capability.frontend?.routes ?? []),
);

// What each evidence view draws from the backend, by map source. A row feed is
// an entity list whose latitude/longitude become points; a feature feed is a
// GeoJSON endpoint drawn as returned. Each listed feed must be non-empty.
const FEEDS = {
  airports: { endpoint: "/api/entities/PRAirports", rows: true, key: "id", layer: "airports-dot" },
  observations: { endpoint: "/api/entities/AirspaceObservations", rows: true, key: "id", layer: "observations-dot" },
  zones: { endpoint: "/api/geo/infrastructure.geojson", rows: false, key: "feature_id", layer: "zones-fill" },
  corridors: { endpoint: "/api/geo/corridors.geojson", rows: false, key: "corridor_id", layer: "corridors-fill" },
};
// The routes source on /routes (RouteSegments), the assets source
// (InfrastructureAssets) and the observations on /spatial-truth
// (RLSMSpatialObservations) are fed by entities the committed data leaves
// empty, so there is nothing to compare there.
const GEOMETRY = {
  "/airports": ["airports", "observations", "zones", "corridors"],
  "/observations": ["observations", "airports", "zones", "corridors"],
  "/routes": ["airports", "zones", "corridors"],
  "/spatial-truth": ["airports", "zones", "corridors"],
};

// What the page must show for the state a route-specific backend response reports.
const ROUTE_STATES = {
  "/live": {
    endpoint: "/api/console/live/aircraft",
    expected: (body) =>
      body.status === "available" ? /\d+ aircraft/ : /Live feed unavailable/,
    describe: (body) => `live feed ${body.status}`,
  },
  "/ocean": {
    endpoint: "/api/ocean/vessels",
    expected: (body) =>
      body.status === "available" ? /Heard ≤ 30 min/ : /Vessel positions are not updating/,
    describe: (body) => `vessel feed ${body.status}`,
  },
};

function origins() {
  const { config, project } = test.info();
  return {
    backend: new URL(config.metadata.backendUrl).origin,
    frontend: new URL(project.use.baseURL).origin,
  };
}

// A request the backend answers: one to its origin, or an /api request the Vite
// dev server proxies to it.
function isBackend(target) {
  const { backend, frontend } = origins();
  return target.origin === backend || (target.origin === frontend && target.pathname.startsWith("/api/"));
}

test.beforeEach(async ({ page }) => {
  const { backend, frontend } = origins();
  const local = (url) =>
    url.protocol === "data:" || url.protocol === "blob:" || url.origin === backend || url.origin === frontend;
  await page.route((url) => !local(url), (route) => route.abort("blockedbyclient"));
});

function waitForBackend(page, pathname) {
  return page.waitForResponse((response) => {
    const target = new URL(response.url());
    return isBackend(target) && target.pathname === pathname && response.request().method() === "GET";
  });
}

async function visit(page, route) {
  const responses = [];
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    const target = new URL(response.url());
    if (isBackend(target)) responses.push(`${response.request().method()} ${target.pathname} ${response.status()}`);
  });
  page.on("requestfailed", (request) => {
    const target = new URL(request.url());
    const reason = request.failure()?.errorText ?? "failed";
    // A request the app cancels (an effect cleaning up) is not a backend failure.
    if (isBackend(target) && !reason.includes("ERR_ABORTED")) {
      responses.push(`${request.method()} ${target.pathname} ${reason}`);
    }
  });
  const state = ROUTE_STATES[route];
  const stateResponse = state ? waitForBackend(page, state.endpoint) : null;
  const answer = await page.goto(route, { waitUntil: "networkidle" });
  expect(answer?.ok(), `${route} answered ${answer?.status()}`).toBe(true);
  await expect(page.locator("#root")).toBeVisible();
  await expect(page.locator("#root")).not.toBeEmpty();
  for (const heading of ["404", "Page Not Found", "Something went wrong"]) {
    await expect(page.getByRole("heading", { name: heading, exact: true }), `${route} shows "${heading}"`).toHaveCount(0);
  }
  let note = null;
  if (state) {
    const body = await (await stateResponse).json();
    await expect(page.getByText(state.expected(body)).first(), `${route} does not show its ${state.describe(body)}`).toBeVisible();
    note = state.describe(body);
  }
  return { responses, errors, note };
}

function assertHealthy({ responses, errors, note }, needsBackend) {
  expect(errors, `page errors: ${errors.join(" | ")}`).toEqual([]);
  const failed = responses.filter((entry) => !/ [23]\d\d$/.test(entry));
  expect(failed, `failed backend responses: ${failed.join(", ")}`).toEqual([]);
  if (needsBackend) {
    expect(responses.some((entry) => / 2\d\d$/.test(entry)), "no backend request returned 2xx").toBe(true);
  }
  if (!responses.length) return "no backend request";
  // Every page loads the entity lists; name them once, and the rest one by one.
  const entities = responses.filter((entry) => entry.startsWith("GET /api/entities/"));
  const rest = unique(responses.filter((entry) => !entry.startsWith("GET /api/entities/")));
  const parts = [`${responses.length} backend responses, all 2xx/3xx`];
  if (entities.length) parts.push(`${entities.length} entity list GETs`);
  parts.push(...rest);
  if (note) parts.push(note);
  return parts.join("; ");
}

const desktopOnly = () =>
  test.skip(test.info().project.metadata.runtimeDevice !== "desktop", "observed on desktop");

for (const route of ROUTES) {
  if (BACKED.has(route)) {
    test(`data ${route}`, async ({ page }) => {
      desktopOnly();
      await check("data", { id: `data:${route}`, kind: "route_backend_data", target: route }, async () => {
        return `${route}: ${assertHealthy(await visit(page, route), true)}`;
      });
    });
  }

  test(`device ${route}`, async ({ page }) => {
    const device = test.info().project.metadata.runtimeDevice;
    await check("device", { id: `device:${device}:${route}`, kind: "device_route", target: route }, async () => {
      const summary = assertHealthy(await visit(page, route), BACKED.has(route));
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, `horizontal overflow on ${route}`).toBeLessThanOrEqual(0);
      const { width, height } = page.viewportSize();
      return `${route} at ${width}x${height}: ${summary}`;
    });
  });
}

// The expected features of one feed, keyed by id: points from entity rows, or
// the GeoJSON features as the backend returned them.
function expectedFeatures(feed, payload) {
  const features = new Map();
  if (feed.rows) {
    expect(Array.isArray(payload), `${feed.endpoint} did not return a list`).toBe(true);
    for (const row of payload) {
      if (row.latitude == null || row.longitude == null) continue;
      features.set(String(row[feed.key]), [Number(row.longitude), Number(row.latitude)]);
    }
  } else {
    expect(payload?.type, `${feed.endpoint} is not a FeatureCollection`).toBe("FeatureCollection");
    for (const feature of payload.features) {
      features.set(String(feature.properties[feed.key]), feature.geometry.coordinates);
    }
  }
  return features;
}

function sameCoordinates(a, b) {
  if (typeof a === "number" || typeof b === "number") {
    return typeof a === "number" && typeof b === "number" && Math.abs(a - b) <= 1e-9;
  }
  return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((item, i) => sameCoordinates(item, b[i]));
}

// What the shared map holds in a source and draws in its layer.
function readSource(page, source, layer, key) {
  return page.evaluate(
    async ({ source, layer, key }) => {
      const map = globalThis.__skywatcherMaps?.shared;
      const gl = map?.getSource(source);
      if (!gl || !map.getLayer(layer)) return null;
      const data = await gl.getData();
      return {
        features: data.features.map((feature) => [String(feature.properties[key]), feature.geometry.coordinates]),
        rendered: map.queryRenderedFeatures({ layers: [layer] }).map((feature) => String(feature.properties[key])),
      };
    },
    { source, layer, key },
  );
}

for (const [route, sources] of Object.entries(GEOMETRY)) {
  test(`geometry ${route}`, async ({ page }) => {
    desktopOnly();
    await check("geometry", { id: `geometry:${route}`, kind: "geometry_round_trip", target: route }, async () => {
      const payloads = Object.fromEntries(sources.map((source) => [source, waitForBackend(page, FEEDS[source].endpoint)]));
      const observed = await visit(page, route);
      expect(observed.errors, `page errors: ${observed.errors.join(" | ")}`).toEqual([]);
      await expect
        .poll(() => page.evaluate(() => Boolean(globalThis.__skywatcherMaps?.shared?.isStyleLoaded())), {
          message: `no shared map on ${route}`,
        })
        .toBe(true);
      const parts = [];
      for (const source of sources) {
        const feed = FEEDS[source];
        const response = await payloads[source];
        expect(response.ok(), `${feed.endpoint} answered ${response.status()}`).toBe(true);
        const expected = expectedFeatures(feed, await response.json());
        expect(expected.size, `${feed.endpoint} returned no geometry to draw`).toBeGreaterThan(0);
        // The page sets a source's data after its own fetches resolve.
        await expect
          .poll(async () => (await readSource(page, source, feed.layer, feed.key))?.features.length ?? -1, {
            message: `${source} source on ${route} never held the ${expected.size} features of ${feed.endpoint}`,
          })
          .toBe(expected.size);
        await expect
          .poll(async () => (await readSource(page, source, feed.layer, feed.key)).rendered.length, {
            message: `nothing of ${source} is rendered in ${feed.layer} on ${route}`,
          })
          .toBeGreaterThan(0);
        const drawn = await readSource(page, source, feed.layer, feed.key);
        const ids = new Set(drawn.features.map(([id]) => id));
        expect(ids.size, `${source} source on ${route} repeats an id`).toBe(drawn.features.length);
        for (const [id, coordinates] of drawn.features) {
          expect(expected.has(id), `${source} on ${route} draws ${id}, which ${feed.endpoint} did not return`).toBe(true);
          expect(
            sameCoordinates(coordinates, expected.get(id)),
            `${source} ${id} on ${route} is drawn at other coordinates than ${feed.endpoint} gives`,
          ).toBe(true);
        }
        const stray = unique(drawn.rendered.filter((id) => !expected.has(id)));
        expect(stray, `${feed.layer} on ${route} renders features ${feed.endpoint} did not return`).toEqual([]);
        parts.push(
          `${source} ${drawn.features.length}/${expected.size} of ${feed.endpoint}, coordinates equal, ` +
            `${unique(drawn.rendered).length} rendered`,
        );
      }
      return `${route}: ${parts.join("; ")}`;
    });
  });
}

test("identity observations", async ({ page }) => {
  desktopOnly();
  await check(
    "identity",
    { id: "identity:observation", kind: "identity_round_trip", target: "/observations" },
    async () => {
      const { backend } = origins();
      const list = waitForBackend(page, "/api/entities/AirspaceObservations");
      const observed = await visit(page, "/observations");
      expect(observed.errors, `page errors: ${observed.errors.join(" | ")}`).toEqual([]);
      const rows = await (await list).json();
      expect(rows.length, "GET /api/entities/AirspaceObservations returned no observation").toBeGreaterThan(0);
      const byId = new Map(rows.map((row) => [row.observation_id, row]));
      expect(byId.size, "observation_id repeats in GET /api/entities/AirspaceObservations").toBe(rows.length);

      const tableRows = page.locator("table tbody tr");
      await expect(tableRows, "the observations table does not list every observation").toHaveCount(rows.length);
      const shown = [];
      for (let index = 0; index < rows.length; index += 1) {
        // The second cell holds the callsign; the first is the selection checkbox.
        await tableRows.nth(index).locator("td").nth(1).click();
        const drawer = page.locator("div.fixed.inset-0.z-50").filter({ has: page.locator("h2") }).last();
        const subtitle = drawer.locator("h2 + p");
        await expect(subtitle, `row ${index} opened no observation drawer`).toBeVisible();
        const id = (await subtitle.textContent()).split(" · ")[0].trim();
        const row = byId.get(id);
        expect(row, `the drawer of row ${index} shows ${id}, which the backend did not return`).toBeTruthy();
        expect(shown, `two rows open the drawer of ${id}`).not.toContain(id);
        const coordinates = `${Number(row.latitude).toFixed(4)}, ${Number(row.longitude).toFixed(4)}`;
        await expect(drawer.getByText(coordinates, { exact: true }), `the drawer of ${id} shows other coordinates`).toBeVisible();
        shown.push(id);
        await page.keyboard.press("Escape");
        await expect(subtitle).toHaveCount(0);
      }
      expect(unique(shown)).toEqual(unique(byId.keys()));

      for (const id of shown) {
        const response = await page.request.get(`${backend}/api/entities/AirspaceObservations/${encodeURIComponent(id)}`);
        expect(response.ok(), `GET /api/entities/AirspaceObservations/${id} answered ${response.status()}`).toBe(true);
        expect((await response.json()).observation_id, `GET /api/entities/AirspaceObservations/${id} returned another observation`).toBe(id);
      }
      expect(new URL(page.url()).pathname, "the route carries no id").toBe("/observations");
      return (
        `observation_id ${shown.join(", ")}: GET /api/entities/AirspaceObservations, the drawer each ` +
        `table row on /observations opens (id and coordinates), and GET /api/entities/AirspaceObservations/{id} agree`
      );
    },
  );
});
