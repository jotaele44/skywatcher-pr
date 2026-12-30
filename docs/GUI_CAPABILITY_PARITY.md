# End-to-end GUI capability parity

This repository follows the federation rule that human-facing production and
analysis capability is not complete until it is usable through the shipped app
interface.

## Completion boundary

The required chain is:

`backend logic -> API/IPC -> client state -> GUI component -> discoverable workflow`

The GUI must cover configuration, validation, permission handling, loading,
empty, stale, offline, progress, success, failure, and recovery states that
apply to the capability. Analytical outputs must be inspectable through an
appropriate map, table, chart, report, or record view, with provenance,
freshness, and download/export access when the output is an artifact.

The normal user path may not require a terminal command, script, direct API
request, developer tools, or a hidden URL.

## Classifications

| Classification | Required contract |
|---|---|
| `user` | Working backend/analysis binding, discoverable GUI, and E2E GUI test |
| `operator` | Same as `user`, including operational state and safe controls |
| `analysis` | Executable or observable analysis plus rendered results and provenance |
| `client_only` | Discoverable GUI and E2E test; no backend claim |
| `internal` | No GUI required, but a concrete rationale is mandatory |

`active` capabilities satisfy the full contract. `staged` capabilities must be
unreachable behind a feature flag and include a tracking reference and expiry.
`legacy` entries document known one-sided behavior but do not erase its debt.

## Repository files

- `.federation/gui-capabilities.json` — reviewed capability mappings.
- `.federation/gui-parity-baseline.json` — immutable inventory of pre-existing
  candidates used by the no-new-debt ratchet.
- `scripts/check_gui_parity.py` — shared static detector and contract validator.
- `tests/test_gui_parity.py` — regression tests for the detector.
- The frontend `tests/gui-parity.spec.mjs` — manifest-driven browser reachability.
- `.github/workflows/gui-capability-parity.yml` — PR gate and nightly audit.
- `.federation/gui_backend_contract.json` — the contract the federation hub audits
  this repository against. Every GUI-only control it allowlists and every state
  claim it declares carries a rationale and `file:line` evidence, and the whole
  contract is bound to the `source_commit` it was reviewed at.
- `.github/workflows/gui-backend-parity-local.yml` — fails a pull request that
  changes the contract's discovery roots without re-binding `source_commit`.
- `frontend/runtime-receipt.playwright.config.mjs` and
  `frontend/tests/runtime-receipt.spec.mjs` — the runtime receipt run: every
  active route against this repository's own backend, on desktop and mobile web,
  with no outside network.
- `frontend/src/map/testHandle.js` — development-only handle on the shared map
  (`globalThis.__skywatcherMaps.shared` under the Vite dev server), which the
  spec's geometry checks read. A production build drops it.
- `.federation/runtime-receipt.json` — the committed receipt. The runtime
  dimensions (data, identity, geometry, device) of
  `.federation/gui_backend_contract.json` cite it, and thehub-pr's federation
  auditor clears one only when this receipt shows it passed at a commit it is
  still bound to.
- `frontend/tests/support/runtime-receipt.mjs`, `scripts/check_runtime_receipt.py`
  and `.github/workflows/gui-runtime-receipt.yml` — rendered from thehub-pr: the
  recorder and reporter the spec uses, and the job that re-runs the spec on every
  change and fails unless the fresh run matches the committed receipt check for
  check.

## Runtime receipt

What the spec observes, per dimension:

- **data** — each route of an active capability that declares backend endpoints
  renders, gets at least one 2xx from the backend and no response of 400 or
  more, and raises no page error.
- **identity** — every `observation_id` that `GET /api/entities/AirspaceObservations`
  returns is the one the drawer shows when its table row on `/observations` is
  opened, with the coordinates the backend returned for it, and
  `GET /api/entities/AirspaceObservations/{id}` returns the same observation.
- **geometry** — on `/airports`, `/observations`, `/routes` and `/spatial-truth`,
  the shared map's `airports`, `observations`, `zones` and `corridors` sources
  hold exactly the features of the backend payload that feeds them (count, and
  every coordinate matched by id), and at least one is rendered. `/live`,
  `/ocean` and `/console` draw no backend geometry in this run (see below), so they have no
  geometry check.
- **device** — every active route on desktop (1280×900) and mobile web (390×844)
  passes the data health check and has no horizontal page overflow.

The run uses no outside network, so CI and a local run observe the same thing.
The spec aborts every browser request to a host other than the frontend and the
backend (map tiles, video embeds). The config points the backend's outside
feeds, the ones behind `/live` and Open Waters behind `/ocean`, at a closed local
port, so the backend answers as it does offline (HTTP 200, status
`upstream_unavailable`) and the data check asserts that both pages say so.

The receipt is bound to the commit it was generated at. A later change under the
contract's discovery roots or the receipt's `bound_paths` makes it stale, and the
federation audit then reports `RUNTIME_RECEIPT_STALE` until it is regenerated.
To regenerate it, commit the change first. Install the backend requirements
(`python3 -m pip install -r server/backend/requirements.txt`; without them
`/space-track/sky` answers 503 and its checks fail) and the frontend packages
(`npm ci` in `frontend/`). Then, from `frontend/` on a clean tree, run
`npx playwright test -c runtime-receipt.playwright.config.mjs`. The reporter
writes `.federation/runtime-receipt.json` for `HEAD`, and refuses to write one if
the tree differs from `HEAD` in a watched or bound path. `RUNTIME_RECEIPT_OUT`
can name another output file, but only one inside the repository; the reporter
writes nothing elsewhere on disk. Commit the receipt on its own, with the
contract's `source_commit` re-bound to the same commit.

## Signals

The report distinguishes:

- `BACKEND_NOT_GUI_SURFACED`
- `GUI_NOT_BACKEND_WIRED`
- `GUI_WORKFLOW_UNREACHABLE`
- `DEAD_CONTROL`
- `TERMINAL_REQUIRED`
- `ANALYSIS_NOT_GUI_RENDERED`
- `PRODUCTION_PLACEHOLDER_OR_MOCK`
- `GUI_PATH_NOT_E2E_TESTED`
- `EXPIRED_PARITY_EXCEPTION`

The detector inventories HTTP endpoints, production and analysis modules/public
symbols, CLI surfaces, GUI routes/pages/controls, API-client functions,
dead buttons, mock/placeholder markers, and unreachable routes.

Endpoints are recorded as `METHOD /decorator-path`, the path written in the route
decorator, without the router prefix. A decorator with an empty path
(`@router.post("")`) serves the router prefix itself and is recorded as `/`, so
a capability binds it as `POST /`.

## Ratchet and audit behavior

Pull requests run ratchet mode. Current candidates are compared with the
committed baseline and manifest:

- newly unpaired or unclassified candidates fail;
- invalid or expired capability contracts fail;
- existing debt is reported but does not prevent unrelated repairs;
- deleting debt or converting it into a complete mapping is allowed.

The nightly run publishes the complete machine-readable report. A manually
dispatched strict audit fails on all remaining legacy debt.

Do not rewrite the baseline after adding an unpaired feature. Update the
capability manifest and implement the missing side of the chain instead.
