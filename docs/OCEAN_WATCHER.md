# OceanWatcher

OceanWatcher is the application's maritime component: vessels in Puerto Rico
waters (`WATER.MARITIME`). It is the first watcher component; the structure it
sets up, and what later components reuse, is decided in
[ADR-0008](adr/ADR-0008-watcher-components.md).

## What the page shows

`/ocean` ("OceanWatcher" in the sidebar) is a view of the shared map. It shows the
last known position of every vessel its source has for a fixed area around Puerto
Rico: longitude -68.5 to -64.4, latitude 17.3 to 19.2.

- **Map:** an arrow is a vessel under way: heard in the last 30 minutes, at 1 knot
  or more, with a reported direction. A dot is any other vessel. Marks older than
  30 minutes are faded. Color is the reported vessel type. The map opens where the
  last view left it; the fit button shows the whole area. Most vessels the source
  hears are around the Virgin Islands, east of the opening view.
- **Feed panel:** counts, vessel types, when the positions were fetched, and the
  source's credit lines.
- **Vessel panel:** the selected vessel's reported details, and its track over the
  last 6 hours to 7 days on request. A break in the line means the vessel was not
  heard. The track shows its own fetch time and credit, because it can come from
  sources that the current positions do not.
- **List panel:** search and filters. They filter the map too.

Positions refresh every minute while the tab is visible. If the source fails, the
last positions stay on the map and a notice says when they were fetched.

## History

**Live / History** in the page's bar (on phones, at the top of the first panel) switches between the live source and past days
that you import from NOAA. The two never mix on the map, and live requests stop
while History is open.

- **Import days from NOAA:** choose a first and last day (at most 31). The panel
  shows the download size first. Days are imported one at a time in the background;
  you can cancel, try a failed day again, or remove a stored day. Importing a stored
  day again replaces it.
- **Selected day and time:** each vessel is at its last position that day up to the
  selected time (UTC). Every age counts back from that time.
- **Tracks** come from the stored days: the selected day alone, or the 7 or 31 days
  that end with it.
- **Different vessels per corridor:** how many vessels were in each corridor that
  day, next to the average and range of the other stored days. A day is marked as
  above or below every other day only when there are at least 7 others. It is a
  prompt to look closer, not a finding.

NOAA publishes these files a few months late, so History and the live positions do
not meet.

## Limits of the data

- **It is not a list of vessels moving now.** The source answers with vessels heard
  in the last 30 minutes plus stationary vessels last heard up to 7 days ago.
- **A vessel that is not shown may still be there.** AIS shows only vessels that
  transmit and were received. Absence is not evidence of absence.
- **Crew-entered fields are unverified.** Destination and status are often stale.
- AIS "not available" codes (course 360, heading 511, speed 102.3, status 15,
  type 0) are shown as absent, never as values.
- **Not for navigation.**

## Live source

[Open Waters](https://openwaters.io/ais/), a volunteer-run AIS aggregator. Its
[terms](https://openwaters.io/terms/) (effective 2026-12-18) shape the code:

| Term | How it is met |
|---|---|
| Free for non-commercial use only. Use by a business, nonprofit or government agency counts as commercial. | Stated on the page. Whoever deploys this application for such use needs a plan or permission from Open Waters. |
| Requests must name the application, its version and a contact. | `OPENWATERS_USER_AGENT` names the repository. |
| Show the data's credit. | The response's credit lines are passed through and shown in the feed panel. |
| Stay within limits: 20 area queries and 12 track requests a minute. | One fixed area for every tab, cached for 30 seconds; at most 15 and 10 a minute; a 429 is honored for as long as it asks. |
| Not for navigation. | Stated on the page and in the API. |

Each AIS source behind Open Waters sets its own terms for storage, so **live
positions are never stored**.

The source is replaceable: `src/skywatcher/ocean/providers/base.py` is the whole
contract.

## History source

[NOAA MarineCadastre](https://hub.marinecadastre.gov/pages/vesseltraffic): one file
per day, all US waters, received by shore stations. Files from 2025 on are
supported; older ones use other columns.

- A day is about 200 to 290 MB compressed. It is filtered while it downloads and is
  never written to disk.
- Kept: positions in the area above, one per vessel per 5 minutes (the first of
  each). 2026-09-15, for example, has 9,672,685 rows, 82,069 of them in the area
  from 249 vessels; 41,365 are kept, about 3 MB.
- A file whose columns have changed, that is damaged, or whose download was cut
  short is refused whole. The day stored before stays.
- A day is replaced in one transaction. Days left unfinished when the application
  closes are marked "Interrupted" and are not resumed by themselves.
- An import does not start with less than 500 MB of free disk space.

Everything goes to its own database, `data/ocean.db` next to the main one, together
with a receipt per day: address, ETag, size, and rows read, in the area, refused and
kept. Opening History reads NOAA's list of published days; only an import downloads
one.

## API

| Endpoint | Returns |
|---|---|
| `GET /api/ocean/status` | Configuration and policy. Never contacts the source. |
| `GET /api/ocean/vessels` | Last known positions. Optional `bbox=west,south,east,north`, at most 100 square degrees. |
| `GET /api/ocean/vessels/{mmsi}/track` | One vessel's positions. `hours`, 1 to 168, default 24. |

| `GET /api/ocean/history/status` | Stored days with their receipts, imports, storage used. |
| `GET /api/ocean/history/available` | Days NOAA has published in a `year` (2025 to the current one), with sizes. |
| `GET /api/ocean/history/days/{day}/vessels` | Each vessel's last position up to minute `until` (0 to 1440), at most `window` minutes earlier. |
| `GET /api/ocean/history/vessels/{mmsi}/track` | Stored positions from `start` to `end`, at most 31 days. |
| `GET /api/ocean/history/corridors` | Vessels per corridor on a `day`, against the other stored days. |
| `POST /api/ocean/history/imports` | Queue the days `start` to `end`. |
| `POST /api/ocean/history/imports/cancel` | Stop the running import and drop the waiting ones. |
| `DELETE /api/ocean/history/days/{day}` | Remove a stored day. |

The last three change what this computer stores. They need the application's write
access and are refused in a Guest session. Reads never create the database.

An upstream failure is HTTP 200 with `status: "upstream_unavailable"` and a
`reason`. A malformed request is HTTP 422. Records follow
`schemas/vessel_position.schema.json`.

Open Waters takes its area as `minLat,minLon,maxLat,maxLon`, latitude first. The
wrong order is not an error there: it returns an empty list with HTTP 200. The
provider converts, and a test pins the order.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OPENWATERS_API_BASE` | `https://ais.openwaters.io` | Source address; must be https |
| `OPENWATERS_USER_AGENT` | names this repository | Set your own contact when you run a fork |
| `OPENWATERS_TOKEN` | empty | Optional personal token; stays on the backend |
| `SKYWATCHER_OCEAN_CACHE_TTL_S` | `30` | Seconds an answer is reused; at least 15 |
| `SKYWATCHER_OCEAN_FETCH_TIMEOUT` | `15` | Seconds to wait for the source |
| `SKYWATCHER_OCEAN_DB` | `ocean.db` next to the main database | Where vessel history is stored |
| `MARINECADASTRE_BASE` | `https://noaaocm.blob.core.windows.net/ais` | NOAA archive address; must be https |

## What leaves the application

Nothing yet, stored history included. Vessel names, MMSIs, call signs, IMO numbers and tracks stay here. A
later phase exports counts per corridor and day to TheHub, and only those.

## Not built yet

- Air-sea overlap review and the aggregate export.

Buoys, surf and marine alerts belong to `aguayluz-pr` and are not duplicated here.

## Tests

`tests/test_ocean_openwaters.py`, `tests/test_ocean_api.py`,
`tests/test_ocean_history.py`, `tests/test_watcher_components.py`,
`frontend/src/ocean/`, `frontend/src/pages/OceanWatcher.test.jsx`,
`frontend/src/pages/OceanWatcher.history.test.jsx` and the OceanWatcher tests in
`frontend/tests/gui-parity.spec.mjs`. All of them use made-up vessels and no
network.
