// Runtime receipt run: the spec observes each GUI route against this
// repository's own backend, serving the data committed in this repository, and
// the shared reporter (tests/support/runtime-receipt.mjs, rendered from
// thehub-pr) writes .federation/runtime-receipt.json. CI re-runs it in
// gui-runtime-receipt.yml and compares. Retries stay at 0: a receipt counts
// first attempts only.
//
// The run uses no outside network, so CI and a local run observe the same
// thing. The spec blocks every request the browser makes to another host (map
// tiles, video embeds). The backend's outside feeds are those behind the /live
// map and Open Waters, behind /ocean; they are pointed at a closed local port, so
// the backend answers the way it does offline (HTTP 200 with status "upstream_unavailable"), and
// the openAIP key is cleared so no tile request leaves the machine.
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

const frontendRoot = path.dirname(fileURLToPath(import.meta.url));
const repositoryRoot = path.dirname(frontendRoot);
// The backend's CORS policy admits the Vite dev server on port 5173 only.
const frontendUrl = "http://127.0.0.1:5173";
const backendUrl = "http://127.0.0.1:8000";
// Nothing listens on the discard port, so a request there is refused at once.
const offlineUpstream = "http://127.0.0.1:9";

export default defineConfig({
  testDir: "./tests",
  testMatch: "runtime-receipt.spec.mjs",
  fullyParallel: false,
  retries: 0,
  workers: 1,
  reporter: [
    ["line"],
    [
      "./tests/support/runtime-receipt.mjs",
      {
        outputFile: ".federation/runtime-receipt.json",
        boundPaths: [
          "frontend/runtime-receipt.playwright.config.mjs",
          "frontend/tests/runtime-receipt.spec.mjs",
          "frontend/tests/support/runtime-receipt.mjs",
          "frontend/package.json",
          "frontend/package-lock.json",
          "frontend/vite.config.js",
          "frontend/index.html",
          "server/backend/requirements.txt",
          // Data and modules outside the contract's discovery roots that the
          // observed payloads come from: the airport registry and the synthetic
          // observation package (map points, the identity check), the
          // infrastructure and corridor model (map polygons), and the
          // live-feed collector and providers behind /live.
          "data/reference/pr_airports.jsonl",
          "exports/examples/synthetic_airspace_package",
          "gis_intelligence.py",
          "adsb",
        ],
      },
    ],
  ],
  use: {
    baseURL: frontendUrl,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  metadata: { backendUrl },
  projects: [
    {
      name: "desktop-chromium",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } },
      metadata: { runtimeDevice: "desktop" },
    },
    {
      name: "mobile-chromium",
      use: { ...devices["Pixel 7"], viewport: { width: 390, height: 844 } },
      metadata: { runtimeDevice: "mobile_web" },
    },
  ],
  webServer: [
    {
      command: "python3 -m uvicorn server.backend.main:app --host 127.0.0.1 --port 8000",
      cwd: repositoryRoot,
      env: {
        ...process.env,
        ADSBLOL_API_BASE: offlineUpstream,
        ADSBLOL_SITE_BASE: offlineUpstream,
        ADSBFI_API_BASE: offlineUpstream,
        OPENSKY_API_BASE: offlineUpstream,
        OPENSKY_TOKEN_URL: offlineUpstream,
        ADSBDB_API_BASE: offlineUpstream,
        HEXDB_API_BASE: offlineUpstream,
        FLYITALYADSB_API_KEY: "",
        ADSB_COLLECTOR_AUTOSTART: "0",
        // The run's failed requests must not count against this computer's allowance.
        ADSB_CACHE_DIR: path.join(os.tmpdir(), "skywatcher-receipt-adsb"),
        ADSBLOL_CACHE_DIR: path.join(os.tmpdir(), "skywatcher-receipt-adsblol"),
        // Open Waters (/ocean) only accepts an https base; the port is just as closed.
        OPENWATERS_API_BASE: offlineUpstream.replace("http:", "https:"),
        MARINECADASTRE_BASE: offlineUpstream.replace("http:", "https:"),
        OPENWATERS_TOKEN: "",
        OPENAIP_API_KEY: "",
        PYTHONPATH: [path.join(repositoryRoot, "src"), repositoryRoot, process.env.PYTHONPATH]
          .filter(Boolean)
          .join(path.delimiter),
      },
      url: `${backendUrl}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173 --strictPort",
      cwd: frontendRoot,
      env: {
        ...process.env,
        VITE_API_BASE: backendUrl,
        VITE_FEDERATION_API_BASE_URL: `${backendUrl}/api`,
        VITE_HUB_API_BASE_URL: `${backendUrl}/api`,
        VITE_SKYWATCHER_API_BASE_URL: `${backendUrl}/api`,
      },
      url: frontendUrl,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
