import { expect, test } from "@playwright/test";

// End-to-end check of the GIS viewer on the shared evidence map (Observations view): the controls reach the
// real /api/gis/* endpoints, searching an airport code finds the airport, and a
// what-if zone is shown as a HYPOTHESIS. Map drawing uses clicks on the canvas, so
// the polygon is drawn in central Puerto Rico where no airport or zone is expected.

test("GIS toolbar searches airports and runs a what-if zone labelled HYPOTHESIS", async ({ page }) => {
  const failures = [];
  page.on("pageerror", (error) => failures.push(`page error: ${error.message}`));
  page.on("response", (response) => {
    if (response.status() >= 500) failures.push(`${response.status()} ${response.url()}`);
  });

  await page.goto("/observations", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "GIS", exact: true }).first().click();

  const search = page.getByRole("searchbox", { name: "Search the map" });
  await expect(search).toBeVisible();
  const found = page.waitForResponse((response) => response.url().includes("/api/gis/search") && response.ok());
  await search.fill("SJU");
  await found;
  await expect(page.getByRole("list", { name: "Search results" })).toContainText(/San Juan|SJU/i);

  for (const label of ["Identify", "Polygon query", "Time in area", "What-if zone"]) {
    await expect(page.getByRole("button", { name: label, exact: true })).toBeVisible();
  }

  await page.getByRole("button", { name: "What-if zone", exact: true }).click();
  const canvas = page.locator("canvas.maplibregl-canvas").first();
  await expect(canvas).toBeVisible();
  // The map fills the window under the panels; draw in the area they leave free.
  // A panel that covered this area would take the clicks and the query would not run.
  await page.getByRole("button", { name: "Close Observations" }).click();
  const box = await page.locator(".map-frame-focus").boundingBox();
  expect(box.width).toBeGreaterThan(160);
  expect(box.height).toBeGreaterThan(160);
  for (const [dx, dy] of [[-40, -40], [40, -40], [40, 40], [-40, 40]]) {
    await page.mouse.click(box.x + box.width / 2 + dx, box.y + box.height / 2 + dy);
  }
  await page.getByRole("button", { name: "Run what-if zone" }).click();

  await expect(page.getByText("HYPOTHESIS", { exact: true })).toBeVisible();
  await expect(page.getByText(/not persisted/)).toBeVisible();

  expect(failures).toEqual([]);
});

test("identify and area queries answer from the API with the data limits stated", async ({ request }) => {
  const identify = await request.get("/api/gis/identify", { params: { lon: -66.0012, lat: 18.4394, tol_m: 200 } });
  expect(identify.ok()).toBeTruthy();
  const body = await identify.json();
  expect(body.location.municipio.name).toBe("Carolina");
  expect(body.location.inside_zones.map((zone) => zone.id)).toContain("SJU");
  expect(body.location.zones_note).toMatch(/not official airspace/i);

  const scenario = await request.post("/api/gis/scenario", {
    data: { geometry: { type: "bbox", west: -66.1, south: 18.4, east: -65.9, north: 18.5 } },
  });
  expect(scenario.ok()).toBeTruthy();
  const result = await scenario.json();
  expect(result.evidence_state).toBe("HYPOTHESIS");
  expect(result.persisted).toBe(false);
});
