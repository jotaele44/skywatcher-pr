import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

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

const frontendRoot = path.dirname(fileURLToPath(import.meta.url));
const repositoryRoot = findRepositoryRoot(frontendRoot);
const frontendUrl = "http://127.0.0.1:5173";
const backendUrl = "http://127.0.0.1:8000";
// The live feeds are not under test and limit how often an address may ask, so
// the backend is pointed at a closed local port and answers as it does offline.
const offlineUpstream = "http://127.0.0.1:9";
const seedScript = path.join(repositoryRoot, "server", "ingestion", "seed_demo.py");
const backendCommand = fs.existsSync(seedScript)
  ? "python server/ingestion/seed_demo.py && python -m uvicorn server.backend.main:app --host 127.0.0.1 --port 8000"
  : "python -m uvicorn server.backend.main:app --host 127.0.0.1 --port 8000";

export default defineConfig({
  testDir: "./tests",
  testMatch: ["gui-parity.spec.mjs", "gis-viewer.spec.mjs"],
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI
    ? [["line"], ["html", { outputFolder: "playwright-report/gui-parity", open: "never" }]]
    : "line",
  use: {
    baseURL: frontendUrl,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium-gui-parity",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      command: backendCommand,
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
        ADSB_COLLECTOR_AUTOSTART: "0",
        ADSB_CACHE_DIR: path.join(os.tmpdir(), "skywatcher-parity-adsb"),
        ADSBLOL_CACHE_DIR: path.join(os.tmpdir(), "skywatcher-parity-adsblol"),
        // /ocean answers are stubbed where they are under test; opening the route
        // must not query a volunteer-run service on every CI run.
        OPENWATERS_API_BASE: "https://127.0.0.1:9",
        MARINECADASTRE_BASE: "https://127.0.0.1:9",
        PYTHONPATH: [
          path.join(repositoryRoot, "src"),
          repositoryRoot,
          process.env.PYTHONPATH,
        ]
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
