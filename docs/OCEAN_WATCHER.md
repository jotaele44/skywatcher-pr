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

## Limits of the data

- **It is not a list of vessels moving now.** The source answers with vessels heard
  in the last 30 minutes plus stationary vessels last heard up to 7 days ago.
- **A vessel that is not shown may still be there.** AIS shows only vessels that
  transmit and were received. Absence is not evidence of absence.
- **Crew-entered fields are unverified.** Destination and status are often stale.
- AIS "not available" codes (course 360, heading 511, speed 102.3, status 15,
  type 0) are shown as absent, never as values.
- **Not for navigation.**

## Source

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

## API

| Endpoint | Returns |
|---|---|
| `GET /api/ocean/status` | Configuration and policy. Never contacts the source. |
| `GET /api/ocean/vessels` | Last known positions. Optional `bbox=west,south,east,north`, at most 100 square degrees. |
| `GET /api/ocean/vessels/{mmsi}/track` | One vessel's positions. `hours`, 1 to 168, default 24. |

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

## What leaves the application

Nothing yet. Vessel names, MMSIs, call signs, IMO numbers and tracks stay here. A
later phase exports counts per corridor and day to TheHub, and only those.

## Not built yet

- History from the NOAA MarineCadastre daily archive.
- Air-sea overlap review and the aggregate export.

Buoys, surf and marine alerts belong to `aguayluz-pr` and are not duplicated here.

## Tests

`tests/test_ocean_openwaters.py`, `tests/test_ocean_api.py`,
`tests/test_watcher_components.py`, `frontend/src/ocean/`,
`frontend/src/pages/OceanWatcher.test.jsx` and the OceanWatcher test in
`frontend/tests/gui-parity.spec.mjs`. All of them use made-up vessels and no
network.
