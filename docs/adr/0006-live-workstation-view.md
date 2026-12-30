# ADR-0006: `/live` as a workstation: free camera, 3D, playback from the recording

- **Status:** Accepted
- **Amends:** [ADR-0003](0003-live-public-feed-map.md) (a flat, north-up map and a replay bar like adsb.lol's) and builds on [ADR-0005](0005-multi-feed-collector-and-recorder.md)
- **Production UI owner:** `thehub-pr` (unchanged)

## Context

`/live` was locked flat and north-up, could not play the operator's own recording,
had one filter (military), and its panels could not all be hidden. MapLibre places
symbols on the ground only, so an aircraft icon cannot be lifted to its altitude.

## Decision

1. The camera turns and tilts freely on `/live`. The engine gives the shared map's
   angle and limits back when the view closes.
2. 3D is a switch and 2D stays the default. Aircraft, lines to the ground and
   trails are drawn by one custom layer without a new dependency. The height scale
   is always stated on screen.
3. Every overlay has a switch and keeps its state, except where hiding it would
   mislead: the credits, playback, a failed feed, and active filters stay stated.
4. One filter function serves the map, list, counts and playback. The number of
   hidden aircraft is always shown.
5. Playback uses the operator's recording first and adsb.lol's history where there
   is none, and names the source. Live and past aircraft are never mixed. Time when
   nobody recorded is shown apart from time when nothing was seen.
6. The view is in the page address. It holds no aircraft data.
7. If a map background cannot be loaded, the map falls back to a plain one, says
   so, and keeps the aircraft.

## Consequences

- 3D downloads elevation tiles (AWS Terrain Tiles) and needs a graphics card to
  move smoothly.
- Drawn heights use pressure altitude, so they are not terrain clearance.
- A link to a past time shows what the opening computer recorded, which can differ
  from what the sender saw.

Details: [docs/console/LIVE_AIRSPACE.md](../console/LIVE_AIRSPACE.md).
