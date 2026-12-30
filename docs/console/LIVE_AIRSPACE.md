# Live airspace map (`/live`)

`/live` is the live map of the diagnostic dashboard. It began as an equivalent of
the adsb.lol web map (which runs tar1090), as shown in the reference recording of
2026-11-03 ([ADR-0003](../adr/0003-live-public-feed-map.md)). It now combines
several free ADS-B networks and can record what they report
([ADR-0005](../adr/0005-multi-feed-collector-and-recorder.md)). Since
[ADR-0004](../adr/0004-shared-map-views.md) the page draws on the application's one
shared, full-window map: its panels lie over the map and do not resize it.

**Use:** personal and non-commercial. That is what adsb.fi, the main feed, allows.

**What it cannot show:** every feed is a network of volunteers' receivers.
Aircraft that do not transmit ADS-B, and low aircraft behind the Cordillera
Central, can be missing from all of them. An aircraft that is not on the map may
still be there.

## Function map

Every function in the recording and where it lives here.

| Recording (adsb.lol) | `/live` equivalent | Code |
|---|---|---|
| Map pans/zooms from Puerto Rico to New York with live aircraft | MapLibre map, viewport remembered per browser, aircraft refreshed every 5 s (configurable) for the visible area | `pages/LiveAirspace.jsx`, `live/liveMapEngine.js` |
| Aircraft icons shaped by type, coloured by altitude, rotated by track | SDF silhouettes (airliner, heavy, small jet, prop, helicopter, glider, balloon, UAV, ground vehicle) tinted on the tar1090 altitude scale; red outline for squawk 7500/7600/7700 | `live/aircraftIcons.js`, `live/aircraftModel.js` |
| Map dimmed | Map dim on by default at 45 %; `B` or Settings toggles and adjusts it | `liveMapEngine.setDim` |
| **U** — only military aircraft | Sets the military filter to "only"; outside the monitored area the backend is asked for military aircraft worldwide | `live/filters.js`, `live_router.live_aircraft` |
| **H** — home / reset map | Returns to the home view (Puerto Rico; Settings can set it) and clears selection, follow and isolate | `LiveAirspace.resetMap` |
| **T** — all tracks | Trails for every aircraft in view | `LiveAirspace.renderMap` |
| Replay button (▶) | Timeline; see below | `components/live/Timeline.jsx`, `live/useReplay.js` |
| Layers button + layer menu (`»` closes it) | Same entries, groups and order as the adsb.lol menu | `components/live/LayerMenu.jsx`, `live/sourceCatalog.js` |
| `<` — sidebar | Aircraft list for the view (sortable: callsign, type, squawk, altitude, speed, distance, heading) and selected-aircraft details: registration, type, operator, altitudes, speed, vertical rate, position, position type, reporting feeds, route, trace size | `components/live/AircraftSidebar.jsx` |
| Fullscreen | Fullscreen API on the document (the map is the application backdrop, ADR-0004); CSS fallback where the API is missing (iPhone) | `LiveAirspace.toggleFullscreen` |
| Settings cog | Units (nautical / imperial / metric), map dim, position age in labels, height scale in 3D, range-ring distances, refresh interval, local time zone, set home, reset | `components/live/SettingsPanel.jsx` |
| **L** — labels | Callsign labels | `aircraftModel.labelText` |
| **O** — label extensions | Adds altitude, speed and type to labels | `aircraftModel.labelText` |
| **K** — track labels | Altitude and UTC time along the selected aircraft's track | `LiveAirspace.renderMap` |
| **M** — multi-select | Clicks add to the selection (Ctrl/⌘-click works too) | `LiveAirspace.select` |
| **P** — persistence mode | Aircraft that leave the feed stay on the map, faded | `aircraftModel.mergeSnapshot` |
| **I** — isolate | Only selected aircraft are shown | `filters.applyFilters` |
| **R** — follow a random plane | Picks a random airborne aircraft in view, selects and follows it | `LiveAirspace.followRandom` |
| **F** — follow | Keeps the selected aircraft centred | `LiveAirspace.renderMap` |
| Selecting an aircraft | Loads its full-day trace and route; the trail is drawn coloured by altitude | `live_router.live_trace`, `live_router.live_routes` |
| `+` / `−`, scale bar in NM, attribution | Zoom buttons, MapLibre scale bar following the unit setting, full attribution (Esri, OSM, the aircraft feeds, …) | `liveMapEngine` |
| Keyboard letters in button titles | `U H T L O K M P I R F`, `Y` timeline, `D` 3D, `N` north up, `B` dim, `Esc` clear | `LiveAirspace` keydown handler |

## Workstation functions

These go beyond the recording ([ADR-0006](../adr/0006-live-workstation-view.md)).
The map is the backdrop; everything else lies over it and can be hidden.

### Moving, turning and tilting

Drag with the right button, or with Ctrl held, or with two fingers on a touch
screen, to turn and tilt the map. The compass shows north; clicking it (or `N`)
turns the map back, flat and north-up. Leaving `/live` gives the other map views
their own camera angle back.

### 3D

The **3D** button (or `D`) tilts the map and adds terrain. Aircraft are drawn at
their reported altitude, with a line down to the ground and trails at the height
flown. Heights are drawn 3 times taller by default (Settings: 1 to 10), and the
status strip says so. In 2D no terrain is downloaded and no 3D work is done.

MapLibre cannot lift its own icons off the ground, so `live/aircraft3d.js` draws
them in a custom layer. Altitude is the reported pressure altitude. It is not
corrected for the day's air pressure, so the drawn height above the terrain is
approximate and must not be read as clearance.

### Panels

The panels button opens a list with a switch for each overlay: status strip,
cursor readout, letter buttons, aircraft card, aircraft list, filters, timeline,
layers, sources, settings. Each keeps its state in the browser. **Hide
everything** is the application's "Map only" (Alt+M). On a phone the larger panels
open one at a time. The map credits always stay in view, because the feeds require
them. The strip also stays while playing the past, when a feed or the map
background fails, and while filters hide aircraft.

| Overlay | Shows |
|---|---|
| Status strip | aircraft in view, military and on the ground, hidden by filters, age of each feed's last answer, whether the recorder runs |
| Cursor readout | latitude and longitude, MGRS, distance and bearing from home, ground height from the elevation tiles |
| Aircraft card | one plain sentence, every value, then **Where this comes from**: feeds, position type, position age |
| Background switch | satellite, dark or chart in one click. Satellite is a composite of older images, not live imagery. The chart is the FAA San Juan terminal chart, from zoom 10; the FAA's sectional tiles do not reach Puerto Rico |

A position that gets old fades on the map from 15 seconds on. Settings can add the
age to the labels.

### Filters

Altitude, speed, military, on the ground, aircraft type, reporting feed, position
type, text (callsign, registration, type, operator) and an area drawn on the map.
One function (`live/filters.js`) decides for the map, the list, the counts and
playback. An aircraft that does not report a value is hidden by a filter on that
value. Selected aircraft always stay visible.

### Timeline and playback

The timeline button (or `Y`) shows one day in the chosen time zone, in quarter
hours: blue is what this computer recorded, striped is time when it was not
recording, and a thin grey line means it recorded and saw no aircraft. Drag or use
the arrow keys to choose a time; play, pause, step, and set the speed from 1× to
300×.

Playback uses **your own recording** first. Where there is none it uses adsb.lol's
history, and the timeline names the source. Live and past aircraft are never on
the map together, and the strip reads REPLAY with the time until you return to
live. When playback catches up with the present it returns to live by itself.

- **Your recording** has position ages, headings, types and feeds. A position is
  shown for up to 90 seconds in the air and 16 minutes on the ground, because
  steady flight and parked aircraft are stored less often. If a request would
  return more than 60,000 rows, the backend thins them, and the page says so.
- **adsb.lol history** comes in half-hour chunks. The half hour in progress is not
  published yet, so asking for it gives the newest complete one, and the page says
  so. The backend downloads a chunk once, decodes it (`adsb/heatmap.py`) and
  returns the slices for the view. Completed chunks are cached under
  `data/cache/adsblol/` (git-ignored). It has no heading, type or registration, so
  headings come from successive positions, and types from what the live feed or a
  trace already reported.

### Links

The page address holds the camera, layers, filters, 2D or 3D and the playback
time. **Copy link to this view** in the panels list copies it. A link to a time
opens in playback; it plays the recording of the computer that opens it.

## Data sources

### Aircraft data (through the backend)

One collector in the backend (`adsb/collector.py`) polls the feeds for the
monitored area, 250 NM around 18.25, -66.65, and every browser tab reads its
result. More tabs cost no more requests. It polls while a page is open or the
recorder is on, and stops a minute after neither is true.

| Feed | Role | Asked every | Allowance | Terms |
|---|---|---|---|---|
| [adsb.fi](https://adsb.fi) | main feed | 5 s | 1 request/s | personal, non-commercial; credit with a link |
| [OpenSky Network](https://opensky-network.org) | second network | 10 min; 60 s with an account | 400 credits a day; 4,000 with a free account | research and non-commercial |
| [adsb.lol](https://adsb.lol) | backup, traces, replay | 5 min | 500 requests a day | ODbL 1.0 |
| [FlyItalyADSB](https://flyitalyadsb.com) | optional, off without a key | 30 s | set by the key | see its site |

Allowances are counted on disk (`adsb/providers/budget.py`), so a restart does not
reset them, and corrected from the servers' rate-limit headers. If adsb.fi fails,
adsb.lol takes over: every 30 s at first, then at the pace that makes the rest of
its day's requests last. It keeps 100 for lookups, or 10 once an outage has used
the rest. Positions older than two minutes are not shown as live, so late in a long
outage the map can be empty between two answers; the page then says that no feed
answered.

The feeds are combined per aircraft (`adsb/fusion.py`). The newest position wins
and the others only fill in missing fields. Each aircraft lists the feeds that
report it. Positions that two feeds put impossibly far apart are flagged, never
averaged. Addresses that are not ICAO addresses keep their `~` mark, so they are
not mixed up with a real airframe.

| Data | Upstream | Backend endpoint |
|---|---|---|
| Aircraft in the view | the collector inside the monitored area; adsb.fi directly outside it | `GET /api/console/live/aircraft?bbox=` |
| Military only (U), outside the monitored area | the feeds' military lists | `GET /api/console/live/aircraft?bbox=&military=true` |
| Selected aircraft outside the view | the collector, then the feeds | `…/aircraft?hex=` |
| Traces | `https://adsb.lol/data/traces/{xx}/trace_full_{hex}.json` (today), `https://adsb.lol/globe_history/YYYY/MM/DD/traces/…` (past days) | `GET /api/console/live/trace/{hex}?date=` |
| What was recorded on a day | `adsb_state_vectors`, `adsb_collection_log` | `GET /api/console/live/recording/activity?start=&hours=` |
| Playback | your recording (`adsb/recording.py`), otherwise `https://adsb.lol/globe_history/YYYY/MM/DD/heatmap/NN.bin.ttf` | `GET /api/console/live/replay?ts=&bbox=&window_s=` |
| Routes | adsbdb, then `POST https://api.adsb.lol/api/0/routeset` | `POST /api/console/live/routes` |
| Registration and type, when no feed has them | adsbdb, then hexdb.io | with the aircraft |
| Feed health, allowances and the recorder | — | `GET /api/console/live/sources` |
| Feed configuration | — | `GET /api/console/live/status` |

Routes and airframes are cached on disk. A route is looked up by callsign, so it
is the usual route of that flight number, not proof of this flight's route.

Upstream failures come back with HTTP 200 and `status: "upstream_unavailable"`
plus a fixed, user-safe reason, which the page shows; the underlying error (URLs,
network details) is only written to the backend log. Malformed requests are
HTTP 422. The browser cannot call the feeds itself: api.adsb.lol sends no CORS
headers, and replay chunks are ~15 MB.

Not used: the adsb.lol map's own `re-api` endpoint (behind a bot check),
airplanes.live, ADS-B Exchange and the FR24 API (paid or feeders only), and
AvioADSB (no aircraft within 100 NM of Puerto Rico when tested on 2026-12-29).

### Sources panel and recorder

The database button at the top opens **Data sources**: for each feed, whether it
answers, when it last did, how many aircraft it sees, how many no other feed sees,
and what is left of its allowance.

**Start recording** stores positions in `adsb_state_vectors`
(`data/skywatcher.db`), where the recorded-tracks layers of the other map views
read them. A Guest session cannot start or stop it.

- Steady flight is stored every 30 s; low, turning or climbing flight every 10 s;
  parked aircraft every 15 min.
- Rows are kept 30 days (`ADSB_RETENTION_DAYS`). A position takes about 300 bytes.
  At the busy-afternoon rate measured on 2026-12-29 (110 aircraft, 4 positions a
  second) that is about 100 MB a day, so at most about 3 GB for 30 days of
  recording around the clock.
- `adsb_collection_log` records when each feed was answering, so a gap in the
  data can be told from an empty sky.
- One recorder at a time can write to a database. If the recorder cannot
  start, also when it should have started by itself, the panel says why.
- Rows carry their feeds' licence. `scripts/federation_export.py` refuses to
  export them.
- In the desktop app the recorder starts by itself in an Operator session. The
  Launch Pad option **Record live aircraft while the app is open** turns that off.
  Run any other way, the backend records only when told to.

On a computer that stays on, `python scripts/adsb_poll.py --loop` records without
the app. `python scripts/adsb_coverage.py` compares what each feed sees.

### Basemaps and overlays (fetched by the browser)

All of these send CORS headers and are loaded directly by MapLibre; the table
matches the adsb.lol layer menu.

| Group | Layer | Kind | Upstream |
|---|---|---|---|
| Worldwide | OpenStreetMap | base | `tile.openstreetmap.org` |
| | ESRI.com Satellite (default) | base | `services.arcgisonline.com` World_Imagery |
| | OpenStreetMap DE | base | `{a-d}.tile.openstreetmap.de` |
| | OpenFreeMap Bright / Liberty / Positron / Dark / Fiord | base (vector) | `tiles.openfreemap.org/styles/…` |
| | ESRI.com Sat. | base | `server.arcgisonline.com` World_Imagery |
| | ESRI.com Gray | base | `services.arcgisonline.com` World_Light_Gray_Base |
| | ESRI.com Streets | base | `services.arcgisonline.com` World_Street_Map |
| | GIBS Clouds (yesterday, UTC) | base | NASA GIBS MODIS Terra true colour |
| | ESRI.com Geography Labels | overlay | `services.arcgisonline.com` Reference/World_Boundaries_and_Places |
| | openAIP TMS | overlay | `api.tiles.openaip.net` via `GET /api/console/live/tiles/openaip/{z}/{x}/{y}.png` (needs `OPENAIP_API_KEY`) |
| | RainViewer Radar | overlay | `api.rainviewer.com/public/weather-maps.json`, refreshed every 2 min |
| US | VFR Sectional / VFR Terminal / IFR Enroute Low / IFR Enroute High | base | FAA charts on `tiles.arcgis.com` |
| | TFRs | overlay | `wiedehopf/tar1090-aux` `tfrs.geojson`, refreshed every 5 min |
| | Special Use Airspace | overlay | FAA ADDS open data (`opendata.arcgis.com`) |
| | NEXRAD | overlay | Iowa Environmental Mesonet `nexrad-n0q-900913`, refreshed every 2 min |
| | NOAA Infrared Sat | overlay | `nowcoast.noaa.gov` WMS `global_longwave_imagery_mosaic`, every 15 min |
| | NOAA Radar | overlay | `nowcoast.noaa.gov` WMS `base_reflectivity_mosaic`, every 5 min |
| | US A2A Refueling, US ARTCC Boundaries | overlay | tar1090 GeoJSON |
| Europe | DWD RADOLAN | overlay | `maps.dwd.de` WMS `dwd:RADOLAN-RY`, 5-minute buckets |
| | PL / NL / DE AWACS Orbits, DE Low Flying Areas, UK Radar Corridors, UK A2A Refueling, UK AWACS Orbits | overlay | tar1090 GeoJSON |
| Custom | Custom tiles | base | any `https://…/{z}/{x}/{y}` template entered in the menu |

The tar1090 GeoJSON layers are read at runtime from GitHub at the commit pinned
in `TAR1090_COMMIT` (`frontend/src/live/sourceCatalog.js`); nothing is copied
into this repository. TFRs use the live `tar1090-aux` feed because they change
constantly.

Two adsb.lol layers come from adsb.lol's private tile proxy, which is not meant
for other sites. They use the same upstreams directly instead: Esri's public
reference-label tiles for "ESRI.com Geography Labels", and openAIP's official
tile API (free key) for "openAIP TMS".

The top of the menu holds the aircraft and map-feature layers: **Aircraft pos.
webGL** (off draws simple dots, for weak devices), **Aircraft positions**,
**Aircraft trails**, **Your position** (browser geolocation, only while enabled)
and **Range rings** (100/150/200 by default, around your position or home).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OPENAIP_API_KEY` | unset | Enables the openAIP overlay (backend only; never sent to the browser) |
| `OPENSKY_CLIENT_ID`, `OPENSKY_CLIENT_SECRET` | unset | Free OpenSky account: ten times the credits, polled every 60 s |
| `FLYITALYADSB_API_KEY` | unset | Turns on FlyItalyADSB |
| `ADSB_COLLECTOR_AUTOSTART` | unset | `1` starts the recorder with the backend, `0` never does; unset, only a desktop Operator session starts it. A Guest session never records |
| `ADSB_RETENTION_DAYS` | `30` | How long recorded positions are kept |
| `ADSB_CACHE_DIR` | `data/cache/adsb` | allowance counters and looked-up routes and airframes |
| `ADSBLOL_API_BASE` | `https://api.adsb.lol` | adsb.lol API |
| `ADSBLOL_SITE_BASE` | `https://adsb.lol` | traces and replay chunks |
| `ADSBLOL_CACHE_TTL_S` | `2` | identical requests within this window are answered from memory |
| `ADSBLOL_CACHE_DIR` | `data/cache/adsblol` | completed replay chunks |
| `ADSBLOL_MAX_RADIUS_NM` | `250` | upstream query radius cap |

Browser preferences (base layer, overlays, labels, units, dim, rings, home, time
zone, panels, filters, 2D or 3D) are stored in `localStorage` under `skywatcher.live.settings.v1`; the
viewport under `skywatcher.live.viewport.v1`.

## Tests

- Backend: `tests/test_adsb_heatmap.py`, `tests/test_adsb_lol_provider.py`,
  `tests/test_adsb_provider.py`, `tests/test_adsb_budget.py`,
  `tests/test_adsb_fusion.py`, `tests/test_adsb_collector.py`,
  `tests/test_adsb_lookups.py`, `tests/test_adsb_sink.py`,
  `tests/test_adsb_coverage.py`, `tests/test_adsb_recording.py`,
  `tests/test_console_live_api.py` (fake HTTP; no
  network).
- Frontend unit: `frontend/src/live/*.test.js`,
  `frontend/src/components/live/SourcesPanel.test.jsx`,
  `frontend/src/components/live/LiveControls.test.jsx` — including a check that
  the layer menu lists exactly the recording's entries in order.
- E2E: the `live airspace …` and `a link opens the live map …` tests in
  `frontend/tests/gui-parity.spec.mjs` (stubbed feeds) plus the manifest-driven route test.

## Known limits

- openAIP needs a free API key; without it the overlay is disabled in the menu.
- Many callsigns, above all private and military ones, have no published route;
  the sidebar then shows it as unknown.
- adsb.lol history covers complete half hours only.
- Turning, tilting and 3D ask for aircraft around the map centre, not out to the
  horizon.
- 3D needs a graphics card to move smoothly. With 300 aircraft on a machine
  without one it drew about 4 frames a second, against 13 in 2D.
- Some IFR High chart tiles do not exist upstream (open ocean) and return 404.
