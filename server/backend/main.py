"""Read-only FastAPI backend for the Skywatcher-PR dashboard.

Implements the PRII federation entity contract (/api/entities/{name} +
/api/apps/public-settings + /api/auth/me) over the artifacts committed in
this repository — airport registry, the synthetic airspace export package,
SATIM calibration summaries, and the federation evidence ledger. The repo
files are never mutated: entity updates/creates from the review UI are kept
in a session-scoped in-memory overlay that disappears on restart.

Start with:
    python -m uvicorn server.backend.main:app --port 8000
(from the skywatcher-pr repo root, with fastapi/uvicorn installed)
"""

from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import ipaddress
import json
import logging
import os
import secrets
import sqlite3
import sys
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from server.backend.console import router as console_router
from server.backend.console.live_router import (
    bind_recorder_db,
    require_recorder_access,
    shutdown_collector,
    start_recorder_if_configured,
)
from server.backend.console.live_router import router as live_router
from server.backend.console.repositories import RepositoryRegistry, row_has_complete_provenance
from server.backend.console.repositories.normalize import attach_provenance
from server.backend.console.source_taxonomy import build_provenance, normalize_observation

ROOT = Path(__file__).resolve().parents[2]
# Make the src-layout package importable when uvicorn starts from the repo root.
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

# Load after the src bootstrap: the screenshot router imports skywatcher.fr24.
from server.backend.cameras_router import require_reviewer
from server.backend.cameras_router import router as cameras_router
from server.backend.gis_wiring import GisSources, adsb_samples
from server.backend.gis_wiring import configure as configure_gis
from server.backend.gis_wiring import core_router as gis_core_router
from server.backend.gis_wiring import domain_router as gis_domain_router
from server.backend.grid_v2_api import router as grid_v2_router
from server.backend.ocean_history_router import bind_ocean_history_db, require_ocean_history_access
from server.backend.ocean_history_router import router as ocean_history_router
from server.backend.ocean_router import router as ocean_router
from server.backend.satim_paths_router import require_trace_access
from server.backend.satim_paths_router import router as satim_paths_router
from server.backend.satim_scene_sweep_router import require_sweep_access
from server.backend.satim_scene_sweep_router import router as satim_scene_sweep_router
from server.backend.screenshot_router import router as screenshot_router  # noqa: E402
from server.backend.spacetrack_router import router as spacetrack_router
from server.backend.track_import_router import bind_track_import_db, require_track_import_access
from server.backend.track_import_router import router as track_import_router
from skywatcher.fr24 import database as skywatcher_db
from skywatcher.fr24.acquisition_receipts import (
    AcquisitionReceiptError,
    next_discovery_target,
)
from skywatcher.fr24.acquisition_receipts import (
    load_manifest as load_acquisition_manifest,
)
from skywatcher.fr24.acquisition_receipts import (
    status_summary as acquisition_status_summary,
)
from skywatcher.fr24.flight_corpus import (
    CorpusPersistenceError,
    persist_corpus_snapshot,
    read_corpus_snapshot,
)
from skywatcher.fr24.flight_coverage import build_coverage_ledger

AIRPORTS_PATH = ROOT / "data" / "reference" / "pr_airports.jsonl"
EXPORTS_DIR = ROOT / "exports"
SYNTHETIC_PACKAGE = EXPORTS_DIR / "examples" / "synthetic_airspace_package"
EVIDENCE_PATH = ROOT / "reports" / "federation" / "evidence_skywatcher-pr.jsonl"
CRAFT_PROFILE_DIR = ROOT / "profiles" / "craft"
RLSM_DB = ROOT / "data" / "rlsm" / "rlsm_screenshot_analysis.sqlite"
RLSM_MARKER_VERSION = "rlsm-aircraft-marker-v1"
RLSM_GEOREF_VERSION = "rlsm-spatial-georef-v1"
RLSM_MAX_POSITION_ERROR_M = 500
ADSB_DB = Path(os.environ["SKYWATCHER_DB"]) if os.environ.get("SKYWATCHER_DB") else ROOT / "data" / "skywatcher.db"
CORPUS_IMPORT_MAX_BYTES = int(os.environ.get("SKYWATCHER_CORPUS_IMPORT_MAX_BYTES", str(64 * 1024 * 1024)))
# Committed as .json rather than .geojson: this repo's .gitignore blanket-excludes
# *.geojson (data-policy convention for generated/runtime export artifacts), but
# this is checked-in reference boundary data, the same file already committed by
# aguayluz-pr and ovnis-pr under the identical name→GEOID shape.
MUNICIPIOS_PATH = ROOT / "data" / "geo" / "pr_municipios_boundaries.json"
FLIGHT_CORPUS_V4_DIR = ROOT / "data" / "flight_tracks" / "corpus_v4"
P1_ACQUISITION_MANIFEST = ROOT / "data" / "flight_acquisition" / "p1_2026-09-25.json"



@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Start the ADS-B recorder where that is configured, and stop polling on exit."""
    await run_in_threadpool(start_recorder_if_configured)
    try:
        yield
    finally:
        await run_in_threadpool(shutdown_collector)


app = FastAPI(
    title="Skywatcher-PR Dashboard API",
    description="Read-only federation entity API over committed Skywatcher artifacts.",
    version="0.2.0",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(console_router)
app.include_router(live_router)
app.include_router(ocean_router)
app.include_router(ocean_history_router)
app.include_router(spacetrack_router)
app.include_router(screenshot_router)
app.include_router(cameras_router)
app.include_router(grid_v2_router)
# GIS viewer API: catalog/identify/search/query/export plus tracks-in-area, what-if
# zone, history and per-layer GeoJSON (docs/GIS_VIEWER_API.md). Its loaders are
# injected at the end of this module, once the endpoint functions exist.
app.include_router(gis_core_router, prefix="/api")
app.include_router(gis_domain_router, prefix="/api")
app.include_router(satim_paths_router)
app.include_router(satim_scene_sweep_router)
app.include_router(track_import_router)

def _flight_corpus_v4_contract() -> dict[str, Any]:
    path = ROOT / "config" / "flight_corpus_v4.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


@app.get("/api/flight-corpus/v4/status")
def flight_corpus_v4_status() -> dict[str, Any]:
    contract = _flight_corpus_v4_contract()
    artifact_path = FLIGHT_CORPUS_V4_DIR / "artifact_manifest.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8")) if artifact_path.is_file() else None
    return {
        "schema_version": contract.get("schema_version"),
        "status": contract.get("status", "UNKNOWN"),
        "denominators": contract.get("denominators", {}),
        "blocked": contract.get("blocked", []),
        "promoted_candidates": contract.get("promoted_candidates", []),
        "artifact_bound": artifact is not None,
        "artifact": artifact.get("artifact") if artifact else None,
    }


@app.get("/api/flight-corpus/v4/artifact-members")
def flight_corpus_v4_artifact_members() -> list[dict[str, Any]]:
    path = FLIGHT_CORPUS_V4_DIR / "artifact_manifest.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("members", [])


@app.get("/api/flight-corpus/v4/deep-interface")
def flight_corpus_v4_deep_interface() -> dict[str, Any]:
    artifact_path = FLIGHT_CORPUS_V4_DIR / "artifact_manifest.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8")) if artifact_path.is_file() else {}
    members = artifact.get("members", [])
    by_path = {row["path"]: row for row in members}
    contract = _flight_corpus_v4_contract()
    return {
        "artifact": artifact.get("artifact"),
        "members": members,
        "contradiction_state": {
            "identity_source_contradictions_v2": 47,
            "adjudication": "SUPERSEDED_BY_V4_BOUNDED_ADJUDICATION",
        },
        "exclusion_state": {
            "single_point_nontrajectory_records": contract.get("denominators", {}).get("single_point_exclusions", 0),
            "audit_member": by_path.get("signature_exclusion_audit.csv"),
        },
        "temporal_recurrence": {
            "route_family_member": by_path.get("route_family_monthly_recurrence.csv"),
            "airport_edge_member": by_path.get("airport_edge_monthly_recurrence.csv"),
            "availability": "EXTERNAL_ARTIFACT_BOUND",
        },
        "blocked": contract.get("blocked", []),
        "interpretation": {
            "route_recurrence_is_mission": False,
            "candidate_is_coordination": False,
        },
    }


def _verified_v4_member(name: str) -> tuple[Path | None, dict[str, Any] | None, str]:
    manifest_path = FLIGHT_CORPUS_V4_DIR / "artifact_manifest.json"
    if not manifest_path.is_file():
        return None, None, "BLOCKED"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    member = next((row for row in manifest.get("members", []) if row.get("path") == name), None)
    if member is None:
        return None, None, "BLOCKED"
    path = FLIGHT_CORPUS_V4_DIR / name
    if not path.is_file():
        return None, member, "EXTERNAL_ARTIFACT_BOUND"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != member["sha256"]:
        raise HTTPException(status_code=409, detail=f"V4 member hash mismatch: {name}")
    return path, member, "SOURCE_BYTES_AVAILABLE"


def _v4_recurrence_rows(name: str, month: str | None, family: str | None) -> dict[str, Any]:
    path, member, availability = _verified_v4_member(name)
    if path is None:
        return {"availability": availability, "member": member, "rows": [], "row_count": 0}
    rows = read_csv(path)
    if month is not None:
        rows = [row for row in rows if str(row.get("month") or row.get("year_month") or row.get("utc_month")) == month]
    if family is not None:
        rows = [row for row in rows if str(row.get("consensus_family_id") or row.get("family_id")) == family]
    return {"availability": availability, "member": member, "rows": rows, "row_count": len(rows)}


@app.get("/api/flight-corpus/v4/route-family-recurrence")
def flight_corpus_v4_route_family_recurrence(
    month: str | None = Query(default=None),
    family: str | None = Query(default=None),
) -> dict[str, Any]:
    result = _v4_recurrence_rows("route_family_monthly_recurrence.csv", month, family)
    result["interpretation"] = {"recurrence_is_mission": False, "derived_is_raw": False}
    return result


@app.get("/api/flight-corpus/v4/airport-edge-recurrence")
def flight_corpus_v4_airport_edge_recurrence(
    month: str | None = Query(default=None),
    departure: str | None = Query(default=None),
    arrival: str | None = Query(default=None),
) -> dict[str, Any]:
    result = _v4_recurrence_rows("airport_edge_monthly_recurrence.csv", month, None)
    rows = result["rows"]
    if departure is not None:
        rows = [row for row in rows if str(row.get("departure") or "") == departure]
    if arrival is not None:
        rows = [row for row in rows if str(row.get("arrival") or "") == arrival]
    result["rows"] = rows
    result["row_count"] = len(rows)
    result["interpretation"] = {
        "recurrence_is_mission": False,
        "derived_is_raw": False,
        "blank_airport_is_no_airport": False,
    }
    return result


@app.get("/api/flight-corpus/v4/family-provenance")
def flight_corpus_v4_family_provenance() -> dict[str, Any]:
    artifact_path = FLIGHT_CORPUS_V4_DIR / "artifact_manifest.json"
    artifact = json.loads(artifact_path.read_text(encoding="utf-8")) if artifact_path.is_file() else {}
    by_path = {row["path"]: row for row in artifact.get("members", [])}
    return {
        "methodology": "V3_DBSCAN_DISCOVERY_TO_V4_COMPLETE_LINK_ADJUDICATION",
        "discovery_is_identity": False,
        "subfamily_is_mission": False,
        "superseded_families": [
            {"v3_family": 1, "v3_tracks": 122, "v4_subfamilies": 5, "largest_v4_subfamily": 61},
            {"v3_family": 2, "v3_tracks": 29, "v4_subfamilies": 2, "largest_v4_subfamily": 25},
            {"v3_family": 3, "v3_tracks": 26, "v4_subfamilies": 3, "largest_v4_subfamily": 21},
            {"v3_family": 4, "v3_tracks": 17, "v4_subfamilies": 3, "largest_v4_subfamily": 10},
        ],
        "split_member": by_path.get("complete_link_family_split.csv"),
        "summary_member": by_path.get("complete_link_family_split_summary.csv"),
        "state": "SUPERSEDED_BOUNDARIES",
    }


@app.get("/api/flight-corpus/v4/family-split-summary")
def flight_corpus_v4_family_split_summary() -> dict[str, Any]:
    path, member, availability = _verified_v4_member("complete_link_family_split_summary.csv")
    if path is None:
        return {"availability": availability, "member": member, "rows": [], "row_count": 0}
    rows = read_csv(path)
    return {
        "availability": availability,
        "member": member,
        "rows": rows,
        "row_count": len(rows),
        "interpretation": {"family_is_identity": False, "subfamily_is_mission": False, "minus_one_is_canonical_family": False},
    }


# Session-scoped mutations from the review UI; never written to disk.
_overlay: dict[str, dict[str, dict[str, Any]]] = {}
_created: dict[str, list[dict[str, Any]]] = {}

log = logging.getLogger("skywatcher.backend")

# The root-level gis_intelligence.py shim bootstraps src/ onto sys.path itself
# (see docs/ADR_SKYWATCHER_MODULE_BOUNDARIES.md); importing it here rather than
# reaching into skywatcher.corrim.gis_intelligence directly keeps this file on
# the one supported cross-boundary entry point. Guarded: src/skywatcher is an
# implicit namespace package (no __init__.py), which the frozen PyInstaller
# desktop build's static import analysis does not follow through this
# runtime sys.path.insert — so this import can legitimately fail there. Rather
# than crash the whole app on startup, degrade the way _rlsm_rows already does
# for a checkout without its optional data: the infrastructure/corridor/
# heatmap geo endpoints report empty until this module is available.
try:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from gis_intelligence import (
        CorridorAnalyzer,
        HeatmapGenerator,
        PuertoRicoInfrastructure,
    )
except ImportError as exc:
    log.warning("gis_intelligence unavailable (%s); infrastructure/corridor/heatmap geo endpoints will report empty.", exc)
    CorridorAnalyzer = HeatmapGenerator = PuertoRicoInfrastructure = None

# ── Write authorization ────────────────────────────────────────────────────────
# Diagnostic mode ships without authentication: /api/auth/me always 401s and
# public-settings reports requires_auth=false, so nothing else stands between a
# caller and the mutating routes. The overlay above is in-memory and never
# reaches disk, so the blast radius is one process — but every reader of this
# server still sees another client's unauthenticated edits until restart.
#
#   PRII_WRITE_TOKEN set    -> mutating routes require Authorization: Bearer <token>
#   PRII_WRITE_TOKEN unset  -> mutating routes are served to clients on a local
#                              network (loopback, RFC1918, IPv6 ULA, link-local)
#                              and refused for public addresses
#
# The private-range allowance is deliberate: containerized or LAN deployments see
# a bridge address (typically 172.17.0.1) rather than 127.0.0.1, and a strict
# loopback-only rule would 403 every write from the shipped UI in those setups.
# Refusing public addresses still closes the case this is meant to close.
#
# Caveat when the token IS set: the browser UI has no write-credential input
# (federationClient sources only the federation access token, and AuthContext
# drops that when /api/auth/me 401s), so token mode currently suits API/CLI
# callers rather than the shipped UI. Tracked in docs/MATURITY_AUDIT.md.
#
# Reads are unaffected in every case.
_WRITE_TOKEN = os.environ.get("PRII_WRITE_TOKEN", "")
_LOCAL_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)


def _is_local_network(host: str) -> bool:
    """True only for loopback, private, and link-local client addresses."""
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(network.version == ip.version and ip in network for network in _LOCAL_NETWORKS)


def require_write_access(request: Request) -> None:
    """Authorize a mutating request, by bearer token or by local-network origin."""
    if _WRITE_TOKEN:
        scheme, _, presented = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(presented, _WRITE_TOKEN):
            raise HTTPException(status_code=401, detail="Missing or invalid write token")
        return

    if not _is_local_network(request.client.host if request.client else ""):
        raise HTTPException(
            status_code=403,
            detail=(
                "Writes from public addresses are refused while PRII_WRITE_TOKEN "
                "is unset. Set it to enable authenticated writes from anywhere."
            ),
        )


_WRITE_GUARD = [Depends(require_write_access)]
# Sky Cameras reviewer routes use this same guard (the router fails closed without it).
app.dependency_overrides[require_reviewer] = require_write_access
# The dirt-path tracer is CPU-bound, so it is held to the same guard.
app.dependency_overrides[require_trace_access] = require_write_access
# A scene sweep can call a paid model.
app.dependency_overrides[require_sweep_access] = require_write_access
# Imported track files: uploads and candidate refreshes are writes; all routes read
# ADSB_DB when called, so a test that swaps ADSB_DB is honoured.
app.dependency_overrides[require_track_import_access] = require_write_access
bind_track_import_db(lambda: ADSB_DB)
# Starting or stopping the ADS-B recorder changes what this computer stores.
app.dependency_overrides[require_recorder_access] = require_write_access
bind_recorder_db(lambda: ADSB_DB)
# Importing vessel history downloads and stores a lot; removing a day deletes it.
app.dependency_overrides[require_ocean_history_access] = require_write_access
bind_ocean_history_db(
    lambda: Path(os.environ["SKYWATCHER_OCEAN_DB"])
    if os.environ.get("SKYWATCHER_OCEAN_DB")
    else ADSB_DB.with_name("ocean.db")
)

if not _WRITE_TOKEN:
    log.warning(
        "PRII_WRITE_TOKEN is unset — mutating /api routes accept any client on "
        "a local network and are refused for public addresses. Set the token "
        "before exposing this server beyond a trusted network."
    )


@app.get("/api/flight-corpus/archive/snapshots")
def flight_corpus_archive_snapshots() -> list[dict[str, Any]]:
    """List persisted corpus snapshots without creating a database as a read side effect."""
    if not ADSB_DB.is_file():
        return []
    try:
        conn = skywatcher_db.connect(ADSB_DB, readonly=True)
        try:
            rows = conn.execute(
                """
                SELECT snapshot_id, source_kind, source_ref, source_filename,
                       source_sha256, format_name, format_version, exported_at,
                       ingested_at, record_count, status
                FROM flight_corpus_snapshots
                ORDER BY snapshot_id DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
    except sqlite3.OperationalError:
        return []


@app.get("/api/flight-corpus/archive/snapshots/{snapshot_id}")
def flight_corpus_archive_snapshot(snapshot_id: int) -> dict[str, Any]:
    """Read one frozen corpus snapshot and rehydrate its normalized records."""
    if not ADSB_DB.is_file():
        raise HTTPException(status_code=404, detail="corpus database not found")
    try:
        stored = read_corpus_snapshot(ADSB_DB, snapshot_id)
    except CorpusPersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    records = []
    for row in stored["records"]:
        normalized = row.get("normalized_record")
        if not isinstance(normalized, dict):
            normalized = {}
        records.append(
            {
                **normalized,
                "raw": row.get("raw_record"),
                "persistence": {
                    "corpus_record_id": row.get("corpus_record_id"),
                    "identity_status": row.get("identity_status"),
                    "manifestation_count": len(row.get("manifestations") or []),
                },
            }
        )
    if len(records) != stored["snapshot"]["record_count"]:
        raise HTTPException(status_code=409, detail="persisted snapshot row-count mismatch")
    return {
        "snapshot": stored["snapshot"],
        "sources": stored.get("sources", []),
        "records": records,
    }


@app.get("/api/flight-corpus/archive/snapshots/{snapshot_id}/coverage")
def flight_corpus_archive_coverage(
    snapshot_id: int,
    as_of: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return deterministic coverage/acquisition state for one persisted snapshot."""
    if not ADSB_DB.is_file():
        raise HTTPException(status_code=404, detail="corpus database not found")
    try:
        stored = read_corpus_snapshot(ADSB_DB, snapshot_id)
    except CorpusPersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    normalized: list[dict[str, Any]] = []
    for row in stored["records"]:
        record = row.get("normalized_record")
        if isinstance(record, dict):
            normalized.append(record)

    as_of_date: date | None = None
    if as_of:
        try:
            as_of_date = date.fromisoformat(as_of)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="as_of must be YYYY-MM-DD") from exc

    ledger = build_coverage_ledger(normalized, as_of=as_of_date)
    ledger["snapshot"] = {
        "snapshot_id": snapshot_id,
        "source_sha256": stored["snapshot"].get("source_sha256"),
        "record_count": stored["snapshot"].get("record_count"),
        "status": stored["snapshot"].get("status"),
    }
    if ledger["summary"]["input_records"] != stored["snapshot"]["record_count"]:
        raise HTTPException(status_code=409, detail="coverage input row-count mismatch")
    return ledger


@app.get("/api/flight-acquisition/p1/status")
def flight_acquisition_p1_status() -> dict[str, Any]:
    """Expose the frozen P1 acquisition receipt and its next blocked target."""
    if not P1_ACQUISITION_MANIFEST.is_file():
        raise HTTPException(status_code=404, detail="P1 acquisition manifest not found")
    try:
        manifest = load_acquisition_manifest(P1_ACQUISITION_MANIFEST)
    except (OSError, json.JSONDecodeError, AcquisitionReceiptError) as exc:
        raise HTTPException(status_code=500, detail=f"invalid P1 acquisition manifest: {exc}") from exc

    return {
        "summary": acquisition_status_summary(manifest),
        "execution_receipt": manifest.get("execution_receipt"),
        "next_discovery_target": next_discovery_target(manifest),
        "targets": manifest.get("targets", []),
        "source_corpus_sha256": manifest.get("source_corpus_sha256"),
        "coverage_ledger_merge_sha": manifest.get("coverage_ledger_merge_sha"),
        "generated_as_of": manifest.get("generated_as_of"),
    }


@app.post("/api/flight-corpus/archive/snapshots", dependencies=_WRITE_GUARD)
def flight_corpus_archive_persist(payload: dict[str, Any]) -> dict[str, Any]:
    """Persist one reviewed corpus snapshot from exact source bytes plus parsed records."""
    encoded = payload.get("source_bytes_base64")
    if not isinstance(encoded, str) or not encoded:
        raise HTTPException(status_code=400, detail="source_bytes_base64 is required")
    # Reject obviously oversized base64 before allocating the decoded bytes.
    if len(encoded) > ((CORPUS_IMPORT_MAX_BYTES + 2) // 3) * 4 + 4:
        raise HTTPException(status_code=413, detail="corpus source exceeds import byte limit")
    try:
        source_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid source_bytes_base64") from exc
    if len(source_bytes) > CORPUS_IMPORT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="corpus source exceeds import byte limit")

    records = payload.get("records")
    if not isinstance(records, list):
        raise HTTPException(status_code=400, detail="records must be a list")

    try:
        result = persist_corpus_snapshot(
            ADSB_DB,
            source_bytes=source_bytes,
            source_kind=str(payload.get("source_kind") or "master_flight_log_html"),
            source_ref=payload.get("source_ref"),
            source_filename=payload.get("source_filename"),
            format_name=str(payload.get("format_name") or "master-flight-log-backup"),
            format_version=payload.get("format_version"),
            exported_at=payload.get("exported_at"),
            records=records,
        )
    except CorpusPersistenceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "snapshot_id": result.snapshot_id,
        "source_sha256": result.source_sha256,
        "record_count": result.record_count,
        "manifestation_count": result.manifestation_count,
        "duplicate_snapshot": result.duplicate_snapshot,
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Invalid JSON in {path.relative_to(ROOT)} line {line_no}: {exc.msg}",
            ) from exc
        if isinstance(value, dict):
            rows.append(value)
    return rows


def coerce(value: str) -> Any:
    """Give CSV strings their natural JSON types (bool/int/float)."""
    lowered = value.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


def read_csv(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [
            {key: coerce(value) if isinstance(value, str) else value for key, value in row.items()}
            for row in csv.DictReader(handle)
        ]


def with_id(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    for row in rows:
        row.setdefault("id", row.get(key) or uuid.uuid4().hex)
    return rows


def load_airports() -> list[dict[str, Any]]:
    rows = with_id(read_jsonl(AIRPORTS_PATH), "airport_id")
    output: list[dict[str, Any]] = []
    for row in rows:
        row.setdefault("airport_name", row.get("name"))
        row.setdefault("icao_code", row.get("icao"))
        row.setdefault("faa_code", row.get("iata"))
        row.setdefault("airport_type", row.get("landing_type"))
        row.setdefault("latitude", row.get("lat"))
        row.setdefault("longitude", row.get("lon"))
        row.setdefault("synthetic_flag", False)
        source_id = str(row.get("airport_id") or row.get("id"))
        output.append(attach_provenance(
            row,
            path=AIRPORTS_PATH,
            adapter="dashboard:PRAirports",
            source_record_id=source_id,
            source_family="official_record",
            source_provider="skywatcher-pr-airport-registry",
            source_method="official_feed",
            data_rights="derived",
            operational_mode="batch",
            artifact_kind="airport_registry",
            synthetic=False,
        ))
    return output


def _rlsm_rows(query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Query an operator-local RLSM database without creating or mutating it."""
    if not RLSM_DB.is_file():
        return []
    uri = f"{RLSM_DB.resolve().as_uri()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=5.0) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(query, params).fetchall()]
    except sqlite3.Error as exc:
        # A checkout without the spatial migration remains a valid diagnostic
        # deployment.  It advertises zero spatial rows until the pipeline runs.
        log.warning("RLSM spatial entity unavailable: %s", exc)
        return []


def load_rlsm_spatial_observations() -> list[dict[str, Any]]:
    rows = _rlsm_rows(
        """SELECT a.aircraft_obs_id, a.registration, a.callsign,
                  a.aircraft_type, a.altitude_ft, a.speed_kt, a.heading_deg,
                  a.operator_text, a.confidence, a.pixel_x, a.pixel_y,
                  a.icon_rotation_deg, a.marker_confidence, a.marker_method,
                  a.position_lat, a.position_lon, a.position_method,
                  a.position_confidence, a.position_error_m,
                  a.position_observed_at, a.observed_at,
                  s.screenshot_id, s.filename, s.filename_ts
           FROM aircraft_observations a
           JOIN screenshots s USING(screenshot_id)
           JOIN aircraft_marker_frames f
             ON f.screenshot_id = a.screenshot_id
            AND f.detector_version = a.marker_method
            AND f.status = 'selected'
           JOIN aircraft_marker_detections d
             ON d.marker_frame_id = f.marker_frame_id
            AND d.aircraft_obs_id = a.aircraft_obs_id
            AND d.selected = 1
           JOIN screenshot_georeferences g
             ON g.screenshot_id = a.screenshot_id
            AND g.georef_version = ?
            AND g.status = 'located'
            AND g.method = a.position_method
           WHERE a.position_lat IS NOT NULL AND a.position_lon IS NOT NULL
             AND a.marker_method = ?
             AND a.position_method IN (
                 'multi_anchor_affine', 'one_anchor_zoom_rung'
             )
             AND a.position_error_m IS NOT NULL AND a.position_error_m <= ?
             AND g.estimated_error_m IS NOT NULL
             AND g.estimated_error_m <= ?
           ORDER BY COALESCE(s.filename_ts, a.observed_at) DESC,
                    a.aircraft_obs_id DESC""",
        (
            RLSM_GEOREF_VERSION,
            RLSM_MARKER_VERSION,
            RLSM_MAX_POSITION_ERROR_M,
            RLSM_MAX_POSITION_ERROR_M,
        ),
    )
    observations: list[dict[str, Any]] = []
    for row in rows:
        observed_at = row.get("filename_ts") or row.get("observed_at")
        observations.append(
            {
                "id": f"rlsm-aircraft-{row['aircraft_obs_id']}",
                "observation_id": f"rlsm-aircraft-{row['aircraft_obs_id']}",
                "aircraft_obs_id": row["aircraft_obs_id"],
                "tail_number": row.get("registration"),
                "registration": row.get("registration"),
                "callsign": row.get("callsign"),
                "aircraft_type": row.get("aircraft_type"),
                "altitude_ft": row.get("altitude_ft"),
                "speed_kt": row.get("speed_kt"),
                # OCR/PCA heading is retained as metadata and is never replaced
                # with the independently measured icon rotation.
                "heading_deg": row.get("heading_deg"),
                "icon_rotation_deg": row.get("icon_rotation_deg"),
                "operator_name": row.get("operator_text"),
                "latitude": row.get("position_lat"),
                "longitude": row.get("position_lon"),
                "pixel_x": row.get("pixel_x"),
                "pixel_y": row.get("pixel_y"),
                "marker_method": row.get("marker_method"),
                "marker_confidence": row.get("marker_confidence"),
                "position_method": row.get("position_method"),
                "position_confidence": row.get("position_confidence"),
                "position_error_m": row.get("position_error_m"),
                "position_observed_at": row.get("position_observed_at"),
                "confidence_score": row.get("position_confidence"),
                "source_type": "fr24_screenshot",
                "source_screenshot_id": row.get("screenshot_id"),
                "source_filename": row.get("filename"),
                "linked_capture_id": f"rlsm-frame-{row['screenshot_id']}",
                "observed_at": observed_at,
                "created_date": observed_at,
                "review_status": "new",
                "synthetic": False,
                "synthetic_flag": False,
            }
        )
    return observations


def load_observations() -> list[dict[str, Any]]:
    observation_path = SYNTHETIC_PACKAGE / "observations.csv"
    rows = with_id(read_csv(observation_path), "observation_id")
    output: list[dict[str, Any]] = []
    for row in rows:
        row.setdefault("synthetic_flag", row.get("synthetic"))
        row.setdefault("confidence_score", row.get("confidence"))
        row.setdefault("created_date", row.get("event_datetime"))
        row.setdefault("observed_at", row.get("event_datetime"))
        row.setdefault("latitude", row.get("lat"))
        row.setdefault("longitude", row.get("lon"))
        row["synthetic"] = bool(row.get("synthetic") or row.get("synthetic_flag"))
        row["artifact_path"] = str(observation_path)
        row["artifact_sha256"] = None
        row["ingest_adapter"] = "dashboard:AirspaceObservations"
        row = normalize_observation(row)
        # normalize_observation() already computed row["qa_flags"] via build_provenance();
        # the only thing still needed here is the provenance dict itself, which
        # normalize_observation() does not attach to the row.
        row["provenance"], _ = build_provenance(row)
        output.append(row)
    return output + load_rlsm_spatial_observations()


def load_rlsm_aircraft_profiles() -> list[dict[str, Any]]:
    """Expose one lightweight profile for each spatially located registration."""
    profiles: dict[str, dict[str, Any]] = {}
    for row in load_rlsm_spatial_observations():
        registration = row.get("registration")
        if not registration:
            continue
        profile = profiles.setdefault(
            str(registration),
            {
                "id": f"rlsm-profile-{registration}",
                "aircraft_id": f"rlsm-profile-{registration}",
                "tail_number": registration,
                "registration": registration,
                "aircraft_type": row.get("aircraft_type"),
                "operator_name": row.get("operator_name"),
                "source_type": "fr24_screenshot",
                "synthetic_flag": False,
                "observation_count": 0,
                "latest_observed_at": row.get("observed_at"),
            },
        )
        profile["observation_count"] += 1
        if str(row.get("observed_at") or "") > str(profile.get("latest_observed_at") or ""):
            profile["latest_observed_at"] = row.get("observed_at")
    return sorted(profiles.values(), key=lambda row: str(row["tail_number"]))


def load_craft_profiles() -> list[dict[str, Any]]:
    """Load whole committed craft-profile rows without inferring mission fields."""
    rows: list[dict[str, Any]] = []
    if not CRAFT_PROFILE_DIR.exists():
        return rows
    for path in sorted(CRAFT_PROFILE_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(data, dict) or not data.get("registration"):
            continue
        mission = data.get("primary_mission") if data.get("mission_is_authoritative") else None
        data.setdefault("id", data["registration"])
        data.setdefault("aircraft_id", data["registration"])
        data.setdefault("tail_number", data["registration"])
        data.setdefault("operator_category", data.get("operator"))
        data.setdefault("mission_category", mission)
        data.setdefault("profile_confidence", data.get("confidence_level"))
        data.setdefault("synthetic_flag", False)
        data.setdefault("last_seen_at", data.get("last_seen"))
        data.setdefault("observation_count", data.get("total_observations"))
        data.setdefault("registry_source", data.get("data_source"))
        rows.append(data)
    return rows


def load_aircraft_profiles() -> list[dict[str, Any]]:
    """Select one whole profile per stable registration.

    A committed craft profile supersedes the lightweight RLSM row for the same
    registration; unmatched rows from either source remain visible.
    """
    profiles = {
        str(row["registration"]): row
        for row in load_rlsm_aircraft_profiles()
        if row.get("registration")
    }
    for row in load_craft_profiles():
        profiles[str(row["registration"])] = row
    return [profiles[key] for key in sorted(profiles)]


def load_rlsm_spatial_frames() -> list[dict[str, Any]]:
    rows = _rlsm_rows(
        """SELECT s.screenshot_id, s.filename, s.filename_ts,
                  f.detector_version, f.status AS marker_status,
                  f.candidate_count, f.selected_candidate_rank,
                  f.reason AS marker_reason, f.observed_at AS marker_observed_at,
                  g.georef_version, g.status AS georef_status,
                  g.method AS georef_method, g.anchor_count, g.viewport_profile,
                  g.scale_m_per_px, g.zoom_rung, g.zoom_support,
                  g.confidence AS georef_confidence,
                  g.estimated_error_m
           FROM screenshots s
           LEFT JOIN aircraft_marker_frames f
             ON f.screenshot_id = s.screenshot_id
            AND f.detector_version = ?
           LEFT JOIN screenshot_georeferences g
             ON g.screenshot_id = s.screenshot_id
            AND g.georef_version = ?
           WHERE EXISTS (
               SELECT 1 FROM aircraft_observations a
               WHERE a.screenshot_id=s.screenshot_id
           )
           ORDER BY COALESCE(s.filename_ts, f.observed_at, g.observed_at) DESC,
                    s.screenshot_id DESC""",
        (RLSM_MARKER_VERSION, RLSM_GEOREF_VERSION),
    )
    for row in rows:
        row["id"] = f"rlsm-frame-{row['screenshot_id']}"
        row["capture_id"] = row["id"]
        row["created_date"] = row.get("filename_ts") or row.get("marker_observed_at")
    return rows


def load_rlsm_zoom_rungs() -> list[dict[str, Any]]:
    rows = _rlsm_rows(
        """SELECT georef_version, viewport_profile, zoom_rung,
                  scale_m_per_px, dlon_dx, dlat_dy, support_count,
                  dispersion_log2, eligible_for_transfer, evidence_json,
                  observed_at
           FROM zoom_ladder_rungs
           WHERE georef_version = ?
           ORDER BY viewport_profile, zoom_rung""",
        (RLSM_GEOREF_VERSION,),
    )
    for row in rows:
        row["id"] = f"{row['georef_version']}:{row['viewport_profile']}:{row['zoom_rung']}"
        row["created_date"] = row.get("observed_at")
        row["eligible_for_transfer"] = bool(row.get("eligible_for_transfer"))
    return rows


def load_export_packages() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if EXPORTS_DIR.exists():
        for manifest in sorted(EXPORTS_DIR.rglob("manifest.json")):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                data.setdefault("path", str(manifest.parent.relative_to(ROOT)))
                rows.append(data)
        for summary in sorted(EXPORTS_DIR.rglob("summary.json")):
            try:
                data = json.loads(summary.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                data.setdefault("path", str(summary.parent.relative_to(ROOT)))
                data.setdefault("package_kind", "satim_calibration")
                rows.append(data)
    rows = with_id(rows, "package_id")
    output: list[dict[str, Any]] = []
    for row in rows:
        source_id = str(row.get("package_id") or row.get("id"))
        path_value = ROOT / str(row.get("path") or "exports")
        output.append(attach_provenance(
            row,
            path=path_value,
            adapter="dashboard:ExportPackages",
            source_record_id=source_id,
            source_family="secondary_reference",
            source_provider="skywatcher-export-pipeline",
            source_method="derived_fusion",
            data_rights="derived",
            operational_mode="batch",
            artifact_kind="export_package",
            synthetic=bool(row.get("synthetic")),
        ))
    return output


def load_readiness() -> list[dict[str, Any]]:
    rows = with_id(read_jsonl(EVIDENCE_PATH), "path")
    return [
        attach_provenance(
            row,
            path=EVIDENCE_PATH,
            adapter="dashboard:ReadinessReports",
            source_record_id=str(row.get("id") or row.get("path")),
            source_family="secondary_reference",
            source_provider="skywatcher-readiness-engine",
            source_method="secondary_report",
            data_rights="derived",
            operational_mode="batch",
            artifact_kind="readiness_report",
            synthetic=bool(row.get("synthetic")),
        )
        for row in rows
    ]


def load_repository_entity(repository_name: str) -> list[dict[str, Any]]:
    return RepositoryRegistry(ROOT).snapshot(repository_name).rows


def _lens_registries():
    """Load the committed analysis registries, or None when they are unavailable.

    Returns None rather than raising: this backend is a read-only diagnostic surface
    over committed artifacts, and a malformed lens file should degrade one panel rather
    than take the whole dashboard down. The ontology gate is what fails closed on a bad
    registry; this is the viewer.
    """
    try:
        from skywatcher.core.lenses import load_default_registries

        return load_default_registries()
    except Exception:  # noqa: BLE001 - any load failure degrades to an empty panel
        log.warning("analysis lens registry unavailable", exc_info=True)
        return None


def load_analysis_lenses() -> list[dict[str, Any]]:
    registries = _lens_registries()
    if registries is None:
        return []
    lenses, _ = registries
    rows = []
    for lens in lenses.all():
        row = lens.to_dict()
        # Flattened counts so the table can sort without unpacking nested lists.
        row["required_parameter_count"] = len(lens.required_parameters)
        row["optional_parameter_count"] = len(lens.optional_parameters)
        row["threshold_count"] = len(lens.threshold_ids)
        rows.append(row)
    return with_id(rows, "lens_id")


def load_analysis_objectives() -> list[dict[str, Any]]:
    registries = _lens_registries()
    if registries is None:
        return []
    _, objectives = registries
    rows = []
    for profile in objectives.all():
        row = profile.to_dict()
        row["required_lens_count"] = len(profile.required_lenses)
        row["optional_lens_count"] = len(profile.optional_lenses)
        rows.append(row)
    return with_id(rows, "profile_id")


def load_lens_coverage() -> list[dict[str, Any]]:
    """Committed coverage reports emitted by pipeline runs.

    Empty until a run writes one, matching how the other pipeline-fed entities behave.
    """
    rows: list[dict[str, Any]] = []
    for path in sorted(ROOT.glob("reports/**/coverage_report.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(data, dict):
            data.setdefault("path", str(path.parent.relative_to(ROOT)))
            rows.append(data)
    return with_id(rows, "run_id")


LOADERS = {
    "PRAirports": load_airports,
    "AirspaceObservations": load_observations,
    "ExportPackages": load_export_packages,
    "ReadinessReports": load_readiness,
    "AnalysisLenses": load_analysis_lenses,
    "AnalysisObjectives": load_analysis_objectives,
    "LensCoverage": load_lens_coverage,
    "AircraftProfiles": load_aircraft_profiles,
    "RLSMSpatialObservations": load_rlsm_spatial_observations,
    "RLSMSpatialFrames": load_rlsm_spatial_frames,
    "RLSMZoomRungs": load_rlsm_zoom_rungs,
    "FR24Captures": lambda: load_repository_entity("fr24_captures"),
    "RouteSegments": lambda: load_repository_entity("route_segments"),
    "ManualReviewItems": lambda: load_repository_entity("manual_review_items"),
    "InfrastructureAssets": list,
    "AirspaceAssetLinks": list,
    "FederationSyncEvents": list,
}

STATIC_EMPTY_REASONS = {
    "InfrastructureAssets": "No infrastructure-asset artifact is connected in Phase 2.",
    "AirspaceAssetLinks": "No airspace-asset link artifact is connected in Phase 2.",
    "FederationSyncEvents": "No federation-sync event artifact is connected in Phase 2.",
}


def _merged_rows(name: str, loader: Callable[[], list[dict[str, Any]]] | None) -> list[dict[str, Any]]:
    """Loader rows plus session-created rows, with overlay patches applied.

    Shared by ``entity_availability()`` and ``entity_rows()`` so the
    ``X-Skywatcher-*`` availability headers and the response body are always
    computed from the same rows.
    """
    rows = loader() if loader else []
    rows = rows + list(_created.get(name, []))
    patches = _overlay.get(name, {})
    if patches:
        rows = [{**row, **patches.get(str(row.get("id")), {})} for row in rows]
    return rows


def entity_availability(name: str, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    snapshot = RepositoryRegistry(ROOT).entity_snapshot(name)
    if snapshot is not None:
        return snapshot.as_status()
    loader = LOADERS.get(name)
    if loader is None:
        return {
            "repository": name,
            "status": "unavailable_no_adapter",
            "reason": "No entity loader or Phase 2 repository adapter is registered.",
            "record_count": 0,
            "synthetic_only": False,
            "provenance_complete": True,
            "warnings": [],
            "artifacts": [],
        }
    if rows is None:
        rows = _merged_rows(name, loader)
    return {
        "repository": name,
        "status": "available" if rows else "unavailable_no_artifact",
        "reason": (
            "Entity loader returned provenance-backed rows."
            if rows
            else STATIC_EMPTY_REASONS.get(name, "The configured entity artifact is absent or empty.")
        ),
        "record_count": len(rows),
        "synthetic_only": bool(rows) and all(bool(row.get("synthetic") or row.get("synthetic_flag")) for row in rows),
        "provenance_complete": all(row_has_complete_provenance(row) for row in rows),
        "warnings": [],
        "artifacts": [],
    }


def set_availability_headers(response: Response, availability: dict[str, Any]) -> None:
    response.headers["X-Skywatcher-Availability"] = str(availability.get("status") or "unknown")
    response.headers["X-Skywatcher-Record-Count"] = str(availability.get("record_count") or 0)
    response.headers["X-Skywatcher-Provenance-Complete"] = str(bool(availability.get("provenance_complete"))).lower()
    reason = str(availability.get("reason") or "").replace("\n", " ")
    response.headers["X-Skywatcher-Availability-Reason"] = reason[:512]


def entity_rows(name: str) -> list[dict[str, Any]]:
    return _merged_rows(name, LOADERS.get(name))


def sort_rows(rows: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    if not sort:
        return rows
    reverse = sort.startswith("-")
    key = sort.lstrip("-")
    return sorted(rows, key=lambda row: str(row.get(key) or ""), reverse=reverse)


@app.get("/health")
def health() -> dict[str, Any]:
    counts = {name: len(entity_rows(name)) for name in LOADERS}
    return {"status": "ok", "mode": "read_only_diagnostic", "counts": counts}


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    return health()


@app.get("/api/apps/public-settings")
def public_settings() -> dict[str, Any]:
    return {
        "id": "skywatcher-pr",
        "name": "Skywatcher-PR — Airspace Intelligence",
        # write_token_required lets the UI distinguish "this server wants a bearer
        # token on writes" from "this server accepts writes from my network". The
        # browser cannot read PRII_WRITE_TOKEN, so without this both look identical
        # until a write 401s. Only the boolean is exposed, never the token.
        "public_settings": {
            "requires_auth": False,
            "mode": "diagnostic",
            "write_token_required": bool(_WRITE_TOKEN),
        },
    }


@app.get("/api/analysis/registry")
def analysis_registry() -> dict[str, Any]:
    """Serve the lens, objective, and threshold registries to the GUI.

    Exists so the dashboard stops hardcoding analytical vocabulary. Every other
    vocabulary in the frontend is a literal in JSX that has to be updated by hand when
    the backend changes; this one is fetched, so adding a lens reaches the UI with no
    frontend edit. tests/test_analysis_registry_gui_parity.py pins that agreement.
    """
    registries = _lens_registries()
    if registries is None:
        return {"available": False, "lenses": [], "objectives": [], "thresholds": []}

    lenses, objectives = registries
    payload: dict[str, Any] = {
        "available": True,
        "lenses": [lens.to_dict() for lens in lenses.all()],
        "objectives": [profile.to_dict() for profile in objectives.all()],
        "stages": sorted({lens.stage for lens in lenses.all()}),
        "owners": sorted({lens.owner for lens in lenses.all()}),
    }

    try:
        from skywatcher.core.lenses import ThresholdRegistry

        thresholds = ThresholdRegistry()
        thresholds.load()
        payload["thresholds"] = thresholds.to_dict()["thresholds"]
    except Exception:  # noqa: BLE001 - thresholds are a panel, not the whole page
        log.warning("threshold registry unavailable", exc_info=True)
        payload["thresholds"] = []

    return payload


@app.get("/api/auth/me")
def auth_me() -> dict[str, Any]:
    raise HTTPException(status_code=401, detail="No auth in local diagnostic mode")


@app.post("/api/query")
def query(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Answer only from persisted craft profiles, with deterministic fallback."""
    require_write_access(request)
    payload = payload or {}
    prompt = str(payload.get("prompt") or payload.get("q") or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Missing 'prompt'")

    try:
        from skywatcher.query.engine import QueryEngine
    except ImportError as exc:  # pragma: no cover - import wiring
        raise HTTPException(status_code=500, detail=f"query engine unavailable: {exc}") from exc

    engine = QueryEngine(db_path=RLSM_DB, profile_dir=CRAFT_PROFILE_DIR)
    answer = engine.answer(prompt)
    result = answer.to_dict()
    if payload.get("natural_language"):
        from skywatcher.query.llm import ask

        result["text"] = ask(prompt, engine=engine)
    else:
        result["text"] = answer.to_text()
    return result


@app.get("/api/entities/{entity_name}")
def list_entities(
    entity_name: str,
    response: Response,
    sort: str = Query("-created_date"),
    limit: int = Query(500),
) -> list[dict[str, Any]]:
    rows = entity_rows(entity_name)
    availability = entity_availability(entity_name, rows)
    set_availability_headers(response, availability)
    return sort_rows(rows, sort)[: max(limit, 0)]


@app.post("/api/entities/{entity_name}/filter")
def filter_entities(
    entity_name: str, response: Response, payload: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    rows = entity_rows(entity_name)
    availability = entity_availability(entity_name, rows)
    set_availability_headers(response, availability)
    payload = payload or {}
    filters = payload.get("filters") or {}
    for key, expected in filters.items():
        rows = [row for row in rows if row.get(key) == expected]
    limit = int(payload.get("limit") or 500)
    return sort_rows(rows, str(payload.get("sort") or ""))[: max(limit, 0)]


@app.get("/api/entities/{entity_name}/availability")
def get_entity_availability(entity_name: str) -> dict[str, Any]:
    return entity_availability(entity_name)


@app.get("/api/entities/{entity_name}/{entity_id}")
def get_entity(entity_name: str, entity_id: str) -> dict[str, Any]:
    for row in entity_rows(entity_name):
        if str(row.get("id")) == entity_id:
            return row
    raise HTTPException(status_code=404, detail=f"{entity_name} not found: {entity_id}")


@app.post("/api/entities/{entity_name}", dependencies=_WRITE_GUARD)
def create_entity(entity_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    row = dict(payload)
    row.setdefault("id", uuid.uuid4().hex)
    row.setdefault("_session_only", True)
    if not row_has_complete_provenance(row):
        row = attach_provenance(
            row,
            path=ROOT / ".diagnostic_session_overlay",
            adapter="dashboard:session_overlay",
            source_record_id=str(row["id"]),
            source_family="manual_field",
            source_provider="skywatcher-diagnostic-session",
            source_method="manual_entry",
            data_rights="user_supplied",
            operational_mode="batch",
            artifact_kind="session_overlay",
            synthetic=bool(row.get("synthetic")),
        )
    _created.setdefault(entity_name, []).append(row)
    return row


@app.patch("/api/entities/{entity_name}/{entity_id}", dependencies=_WRITE_GUARD)
def update_entity(entity_name: str, entity_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    for row in entity_rows(entity_name):
        if str(row.get("id")) == entity_id:
            _overlay.setdefault(entity_name, {}).setdefault(entity_id, {}).update(payload)
            return {**row, **payload}
    raise HTTPException(status_code=404, detail=f"{entity_name} not found: {entity_id}")


# ============================================================================
# GIS / geo endpoints
#
# These serve real GeoJSON geometry to the MapLibre-based frontend, replacing
# the earlier hand-rolled SVG projection. Infrastructure zones and flight
# corridors are buffered into real Polygon geometry server-side (haversine
# destination-point sampling) rather than shipping lat/lon+radius for the
# client to approximate. All pure GET, computed in-memory — no repo files
# are written, matching this module's read-only diagnostic contract.
# ============================================================================

_EARTH_RADIUS_NM = 3440.065


def _destination_point(lat: float, lon: float, bearing_deg: float, distance_nm: float) -> tuple[float, float]:
    """Great-circle destination point given a start point, bearing, and distance."""
    from math import asin, atan2, cos, degrees, radians, sin

    d_r = distance_nm / _EARTH_RADIUS_NM
    br = radians(bearing_deg)
    lat1 = radians(lat)
    lon1 = radians(lon)
    lat2 = asin(sin(lat1) * cos(d_r) + cos(lat1) * sin(d_r) * cos(br))
    lon2 = lon1 + atan2(sin(br) * sin(d_r) * cos(lat1), cos(d_r) - sin(lat1) * sin(lat2))
    return degrees(lat2), degrees(lon2)


def _initial_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import atan2, cos, degrees, radians, sin

    lat1r, lat2r = radians(lat1), radians(lat2)
    dlon = radians(lon2 - lon1)
    x = sin(dlon) * cos(lat2r)
    y = cos(lat1r) * sin(lat2r) - sin(lat1r) * cos(lat2r) * cos(dlon)
    return (degrees(atan2(x, y)) + 360) % 360


def _circle_polygon(lat: float, lon: float, radius_nm: float, n: int = 32) -> dict[str, Any]:
    """Approximate a circular buffer (e.g. a restricted-airspace radius) as an
    n-gon GeoJSON Polygon, rather than shipping the raw radius to the client.
    """
    ring = []
    for i in range(n):
        bearing = (360.0 / n) * i
        plat, plon = _destination_point(lat, lon, bearing, radius_nm)
        ring.append([plon, plat])
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _corridor_polygon(
    start: tuple[float, float], end: tuple[float, float], width_nm: float
) -> dict[str, Any]:
    """Buffer a start->end corridor centerline into a rectangular GeoJSON
    Polygon of the given width, via perpendicular offsets at each endpoint.
    """
    lat1, lon1 = start
    lat2, lon2 = end
    bearing = _initial_bearing(lat1, lon1, lat2, lon2)
    half_w = width_nm / 2
    p1 = _destination_point(lat1, lon1, bearing - 90, half_w)
    p2 = _destination_point(lat2, lon2, bearing - 90, half_w)
    p3 = _destination_point(lat2, lon2, bearing + 90, half_w)
    p4 = _destination_point(lat1, lon1, bearing + 90, half_w)
    ring = [[p[1], p[0]] for p in (p1, p2, p3, p4, p1)]
    return {"type": "Polygon", "coordinates": [ring]}


def _points_to_geojson(rows: list[dict[str, Any]]) -> dict[str, Any]:
    features = []
    for row in rows:
        lat, lon = row.get("latitude"), row.get("longitude")
        if lat is None or lon is None:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
            "properties": row,
        })
    return {"type": "FeatureCollection", "features": features}


def _adsb_rows(query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Query the ADS-B live-feed sink read-only. A checkout without an active
    poller (the normal diagnostic state) simply advertises zero tracks.
    """
    if not ADSB_DB.is_file():
        return []
    uri = f"{ADSB_DB.resolve().as_uri()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=5.0) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(query, params).fetchall()]
    except sqlite3.Error as exc:
        log.warning("ADS-B track entity unavailable: %s", exc)
        return []


@app.get("/api/geo/observations.geojson")
def geo_observations() -> dict[str, Any]:
    return _points_to_geojson(load_observations())


@app.get("/api/geo/airports.geojson")
def geo_airports() -> dict[str, Any]:
    return _points_to_geojson(load_airports())


@app.get("/api/geo/infrastructure.geojson")
def geo_infrastructure() -> dict[str, Any]:
    if PuertoRicoInfrastructure is None:
        return {"type": "FeatureCollection", "features": []}
    infra = PuertoRicoInfrastructure()
    features = [
        {
            "type": "Feature",
            "geometry": _circle_polygon(f.latitude, f.longitude, f.radius_nm),
            "properties": {
                "feature_id": f.feature_id,
                "name": f.name,
                "type": f.type.value,
                "operator": f.operator,
                "sector": f.sector,
                "radius_nm": f.radius_nm,
                "operational_notes": f.operational_notes,
            },
        }
        for f in infra.features.values()
    ]
    return {"type": "FeatureCollection", "features": features}


@app.get("/api/geo/corridors.geojson")
def geo_corridors() -> dict[str, Any]:
    if CorridorAnalyzer is None or PuertoRicoInfrastructure is None:
        return {"type": "FeatureCollection", "features": []}
    analyzer = CorridorAnalyzer(PuertoRicoInfrastructure())
    features = [
        {
            "type": "Feature",
            "geometry": _corridor_polygon(c.start_point, c.end_point, c.width_nm),
            "properties": {
                "corridor_id": c.corridor_id,
                "name": c.name,
                "purpose": c.purpose,
                "typical_operator": c.typical_operator,
                "activity_level": c.activity_level,
                "width_nm": c.width_nm,
            },
        }
        for c in analyzer.corridors
    ]
    return {"type": "FeatureCollection", "features": features}


@app.get("/api/geo/observations/heatmap.geojson")
def geo_observations_heatmap() -> dict[str, Any]:
    if HeatmapGenerator is None:
        return {"type": "FeatureCollection", "features": []}
    generator = HeatmapGenerator()
    for row in load_observations():
        lat, lon = row.get("latitude"), row.get("longitude")
        if lat is not None and lon is not None:
            generator.add_point(float(lat), float(lon))
    return generator.get_geojson()


@app.get("/api/geo/tracks/{icao24}.geojson")
def geo_track(icao24: str) -> dict[str, Any]:
    """A single aircraft's last 24 recorded hours as a GeoJSON LineString. The same
    point-list-to-LineString shape as the Spiderweb bridge export's
    _line_string() (spiderweb_export.py), kept as a local one-liner rather
    than an import across the src/skywatcher package boundary: unlike
    gis_intelligence.py, this endpoint has no reason to ever hard-fail when
    that boundary is unavailable (e.g. the frozen desktop build).
    """
    samples = adsb_samples(icao24=icao24, last_day=True)
    points = samples.tracks.get(icao24, [])
    if len(points) < 2:
        return {"type": "FeatureCollection", "features": []}
    summary = samples.aircraft[icao24]
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[p.lon, p.lat] for p in points]},
            "properties": {
                "icao24": icao24,
                "callsign": summary["callsign"],
                "point_count": summary["point_count"],
                "first_time_position": summary["first_t"],
                "last_time_position": summary["last_t"],
            },
        }],
    }


@app.get("/api/geo/tracks")
def geo_track_index() -> list[dict[str, Any]]:
    """Aircraft with an ADS-B track in the last 24 recorded hours, for a
    track-picker UI. Empty on a checkout without a recording, same as geo_track.
    """
    rows = [r for r in adsb_samples().aircraft.values() if r["point_count"] >= 2]
    return [
        {"icao24": r["icao24"], "callsign": r["callsign"], "point_count": r["point_count"]}
        for r in sorted(rows, key=lambda r: (-r["point_count"], r["icao24"]))
    ]


def _load_municipios() -> dict[str, Any]:
    if not MUNICIPIOS_PATH.is_file():
        return {"type": "FeatureCollection", "features": []}
    return json.loads(MUNICIPIOS_PATH.read_text(encoding="utf-8"))


def _file_manifest(path: Path, *, mutable: bool) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "declared_mutable": mutable,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "byte_size": None,
        "mtime_ns": None,
        "sha256": None,
        "snapshot_stable_during_hash": None,
        "identity_class": "BYTE_OBSERVATION_ONLY",
        "logical_snapshot_bound": False,
    }
    if not manifest["exists"]:
        return manifest
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.stat()
    manifest.update(
        {
            "byte_size": after.st_size,
            "mtime_ns": after.st_mtime_ns,
            "sha256": digest.hexdigest(),
            "snapshot_stable_during_hash": (
                before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns
            ),
            "logical_snapshot_bound": (
                not mutable
                and before.st_size == after.st_size
                and before.st_mtime_ns == after.st_mtime_ns
            ),
        }
    )
    return manifest


@app.get("/api/geo/municipios.geojson")
def geo_municipios() -> dict[str, Any]:
    return _load_municipios()


@app.get("/api/geo/municipios/observation_density.geojson")
def geo_municipios_observation_density() -> dict[str, Any]:
    """Aggregate observations onto uniquely named municipio features.

    Exact raw-name matching is discovery-only: it grants no identity,
    canonical-name, GEOID, or geometry binding.
    """
    municipios = _load_municipios()
    features = municipios.get("features")
    if not isinstance(features, list):
        raise HTTPException(status_code=500, detail="municipios source features must be a list")
    name_candidates: dict[str, list[dict[str, Any]]] = {}
    for index, feature in enumerate(features):
        properties = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(properties, dict):
            raise HTTPException(status_code=500, detail=f"municipio feature {index} properties must be an object")
        name = properties.get("name")
        if isinstance(name, str):
            name_candidates.setdefault(name, []).append(
                {"feature_index": index, "geoid": properties.get("geoid", properties.get("GEOID"))}
            )
    unique_names = {name for name, candidates in name_candidates.items() if len(candidates) == 1}
    ambiguous_candidates = {
        name: candidates for name, candidates in name_candidates.items() if len(candidates) > 1
    }
    observations = list(load_observations())
    by_name: Counter[str] = Counter()
    unresolved_by_name: Counter[str] = Counter()
    for row in observations:
        name = row.get("municipality")
        if isinstance(name, str) and name in unique_names:
            by_name[name] += 1
        else:
            unresolved_by_name[name if isinstance(name, str) else "<NULL>"] += 1
    matched_count = sum(by_name.values())
    unmatched = len(observations) - matched_count
    max_count = max(by_name.values(), default=0)
    for feature in features:
        name = feature["properties"].get("name")
        count = by_name.get(name, 0) if name in unique_names else 0
        feature["properties"]["observation_count"] = count
        feature["properties"]["observation_density_norm"] = (
            count / max_count if max_count else 0
        )
    municipios["matched_count"] = matched_count
    municipios["unmatched_observations"] = unmatched
    municipios["unresolved_by_name"] = dict(sorted(unresolved_by_name.items()))
    municipios["total_observations"] = len(observations)
    municipios["ambiguous_municipio_candidates"] = ambiguous_candidates
    municipios["scope"] = {
        "state": "CANDIDATE_NOT_IDENTITY",
        "source_field": "municipality",
        "target_field": "name",
        "matching": "EXACT_RAW_STRING",
        "normalization": "NONE",
        "identity_effect": "NONE",
        "binding_effect": "AGGREGATION_ONLY",
        "geometry_effect": "NONE",
    }
    observation_path = SYNTHETIC_PACKAGE / "observations.csv"
    municipios["provenance"] = {
        "sources": {
            "municipios": _file_manifest(MUNICIPIOS_PATH, mutable=False),
            "synthetic_observations": _file_manifest(observation_path, mutable=False),
            "rlsm_observations": _file_manifest(RLSM_DB, mutable=True),
        },
        "municipio_feature_count": len(features),
        "observation_loader": "load_observations",
        "observation_count": len(observations),
        "snapshot_state": "MUTABLE_RUNTIME_SOURCE" if RLSM_DB.is_file() else "COMMITTED_SYNTHETIC_ONLY",
    }
    return municipios


# The GIS viewer reads through these, so it serves exactly what /api/geo/* serves.
configure_gis(
    GisSources(
        adsb_rows=_adsb_rows,
        rlsm_positions=load_rlsm_spatial_observations,
        observations_geojson=geo_observations,
        airports_geojson=geo_airports,
        zones_geojson=geo_infrastructure,
        corridors_geojson=geo_corridors,
        density_geojson=geo_municipios_observation_density,
        municipios_geojson=geo_municipios,
        adsb_db=ADSB_DB,
        rlsm_db=RLSM_DB,
        municipios_path=MUNICIPIOS_PATH,
        zones_available=PuertoRicoInfrastructure is not None,
    )
)
