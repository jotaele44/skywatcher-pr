#!/usr/bin/env python3
"""Project a Skywatcher airspace observation package into PRII canonical streams.

Maps the airspace_observation model onto the Hub's canonical contract:
  * each observation        -> one `entities` row (entity_type=airspace_observation)
                            -> one canonical `observations` row (obs_<32hex>)
  * each distinct source    -> one `sources` row  + a `sensor_source` entity
  * each distinct municipality -> one `entities` row (entity_type=municipality)
  * observation -> source       -> `relationships` row (detected_by)
  * observation -> municipality -> `relationships` row (located_in)
  * each declared airspace anomaly (optional alerts.json)
                            -> one canonical `alerts` row (alrt_<32hex>)
  * each source in registry/source_registry.yaml
                            -> one `source_monitors` row (mon_<32hex>, thehub-pr
                               ADR 0013): when the source last succeeded, from a
                               run receipt or the package's `retrieved_at`, else
                               NOT_RECORDED

The `observations` and `alerts` streams give the Hub's correlate_observations /
correlate_alerts stages first-class Skywatcher rows to consume (joined to sibling
producers by location.municipality), rather than only the flattened entity view.

Reads `observations.csv` + `sources.json` (+ optional airfields/hangar_zones/
endpoint_events/alerts json) from an airspace package dir and writes
`exports/federation/{sources,entities,relationships,observations,alerts,source_monitors}.jsonl`
+ a Hub-conformant `manifest.json`. Deterministic `src_/ent_/rel_/obs_/alrt_/mon_`
ids (sha256). Stdlib + prii_export_utils, plus the repo's own stdlib YAML-subset
loader (src/skywatcher/core/normalize_locations.py) for the source registry.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from prii_export_utils import SourceRunState, resolve_last_success, source_monitor_row
from prii_export_utils import fid as _fid
from prii_export_utils import norm as _norm
from prii_export_utils import sha256 as _sha256

REPO_ROOT = Path(__file__).resolve().parent.parent
# Appended, not prepended: scripts/ stays first so prii_export_utils still resolves
# to scripts/prii_export_utils.py when this file runs as a script.
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.append(str(REPO_ROOT / "src"))

from skywatcher.core.normalize_locations import load_simple_yaml  # noqa: E402

PRODUCER = "skywatcher-pr"
CONTRACT_VERSION = "1.0.0"
PRODUCER_SCRIPT = "scripts/federation_export.py"
TIER_CONFIDENCE = {"T1": 0.9, "T2": 0.7, "T3": 0.5, "T4": 0.3}

STREAM_SCHEMA = {
    "sources": "federation_source.schema.json",
    "entities": "federation_entity.schema.json",
    "relationships": "federation_relationship.schema.json",
    "observations": "federation_observation.schema.json",
    "alerts": "federation_alert.schema.json",
    "source_monitors": "federation_source_monitor.schema.json",
}

# Canonical write order — matches the Hub's stream enum. Sources/entities/
# relationships were the original three; observations and alerts extend the
# producer's federation reach so the Hub's correlate_observations /
# correlate_alerts stages have Skywatcher rows to consume; source_monitors
# (optional since export manifest 1.1.0) reports the monitored sources.
STREAM_ORDER = ("sources", "entities", "relationships", "observations", "alerts", "source_monitors")

# Canonical alert lifecycle / gap vocab (mirrors federation_alert.schema.json).
ALERT_STATUS = {"draft", "validated", "active", "closed", "rejected"}
ALERT_GAP_STATUS = {"none", "minor", "major", "blocking"}

# Guardrail posture stamped onto every emitted alert. Skywatcher airspace
# anomalies are analytical review candidates, never operational cues — this is
# defense-in-depth so a downstream consumer can never read an emitted alert as
# a tasking/tracking signal.
ALERT_GUARDRAILS = {
    "operator_action": "review_context_only",
    "tactical_public_tracking": False,
    "live_tracking": False,
    "operational_cueing": False,
    "confirmation_status": "not_confirmed",
}


def _bool(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes")


def _slug(v: Any) -> str:
    """Lowercase a free-string category (e.g. signal_type) into a stable slug."""
    return "_".join(str(v).strip().lower().split()) if v else ""


def _num(v: Any) -> float | None:
    try:
        if v in (None, ""):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


# Additive FEDERATION_EPISTEMIC_STATE_CONTRACT_V1 declarations (thehub-pr,
# candidate; vendored at schemas/federation_epistemic_state.v1.schema.json).
# Only states the observation's own source/geometry/temporal fields support are
# declared; anything else is omitted so the Hub fails closed.
EVIDENCE_STATE_CONTRACT = "federation-evidence-state-v1"
_CLASS_BY_SOURCE_TYPE = {
    "adsb": "MEASURED", "radar": "MEASURED",
    # Provider-rendered ADS-B contact captured from a screenshot: the contact is a
    # measurement; its position is georeferenced from the image (see geometry).
    "screenshot": "MEASURED",
    "official": "CURATED", "field_note": "CURATED", "secondary": "CURATED",
}
_TEMPORAL_BY_STATUS = {"exact": "EXACT_TIMESTAMP", "approximate": "APPROXIMATE"}


def _evidence_state(**fields: Any) -> dict[str, Any]:
    declared = {k: v for k, v in fields.items() if v is not None}
    return {"contract": EVIDENCE_STATE_CONTRACT, "data_stage": "CANONICAL", **declared}


def _obs_evidence_state(obs: dict[str, Any], has_point: bool) -> dict[str, Any]:
    source_type = obs.get("source_type")
    klass = _CLASS_BY_SOURCE_TYPE.get(source_type)
    precision = method = None
    status = obs.get("geometry_status")
    if has_point and status == "located" and source_type in ("adsb", "radar"):
        precision, method = "OBSERVED_POINT", "EXACT"
    elif has_point and (status == "approximate" or (status == "located" and source_type == "screenshot")):
        # Screenshot icon georeferencing / approximate placement: an interpreted point.
        precision, method = "INTERPRETED_POINT", "INFERRED"
    return _evidence_state(
        epistemic_class=klass,
        observation_state="OBSERVED_PRESENT" if klass else None,
        temporal_precision=_TEMPORAL_BY_STATUS.get(obs.get("temporal_status")),
        geometry_precision=precision,
        coordinate_method=method,
    )


def _obs_attributes(obs: dict[str, Any]) -> dict[str, Any]:
    """Producer-specific observation payload for the canonical observation row.

    Carries the airspace-specific fields the Hub has no column for (signal type,
    evidence posture, kinematics, free-text summary) without dropping them. Only
    populated keys are emitted so the payload stays compact and deterministic.
    """
    attrs: dict[str, Any] = {}
    for key in (
        "signal_type", "evidence_tier", "geometry_status", "temporal_status",
        "location_name", "description_summary", "callsign", "operator",
        "position_precision", "aircraft_point_status", "aircraft_point_method",
        "aircraft_icon_visibility", "capture_bbox_geojson",
        "capture_geometry_method",
    ):
        val = obs.get(key)
        if val not in (None, ""):
            attrs[key] = val
    for key in (
        "altitude_ft", "bearing", "duration_seconds",
        "aircraft_point_uncertainty_m", "capture_geometry_confidence",
        "capture_geometry_uncertainty_m", "control_point_count",
        "control_point_residual_px",
    ):
        num = _num(obs.get(key))
        if num is not None:
            attrs[key] = num
    return attrs


def _alert_attributes(al: dict[str, Any]) -> dict[str, Any]:
    """Producer-specific alert payload + the review-only guardrail posture."""
    attrs: dict[str, Any] = dict(ALERT_GUARDRAILS)
    for key in ("evidence_tier", "anomaly_kind", "description_summary",
                "location_name", "review_status", "observation_id"):
        val = al.get(key)
        if val not in (None, ""):
            attrs[key] = val
    return attrs


def _lineage(phase: str, inputs: list[str]) -> dict[str, Any]:
    return {
        "producer_script": PRODUCER_SCRIPT,
        "producer_phase": phase,
        "source_inputs": inputs,
        "extraction_method": "deterministic_observation_projection",
    }


# Feeds of the live map and recorder (registry/source_registry.yaml). Their terms
# allow personal or research use, so nothing from them may leave in a package.
LIVE_FEEDS = ("adsbfi", "adsb.fi", "opensky", "adsblol", "adsb.lol", "flyitalyadsb", "adsb_state_vectors")
_ORIGIN_FIELDS = ("provider", "source_id", "source_name", "source_path", "source_ref", "license", "sources")


class LiveFeedExportError(ValueError):
    """The package holds rows from a live feed that may not be redistributed."""


def refuse_live_feed_rows(*tables: list[dict[str, Any]]) -> None:
    for row in (row for table in tables for row in table):
        for field in _ORIGIN_FIELDS:
            value = str(row.get(field) or "").lower()
            feed = next((name for name in LIVE_FEEDS if name in value), None)
            if feed:
                row_id = row.get("observation_id") or row.get("source_id") or "?"
                raise LiveFeedExportError(f"{row_id}: {field} names the live feed {feed!r}, which is not exported")


def build_streams(
    observations: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    now: str,
    airfields: list[dict[str, Any]] | None = None,
    hangar_zones: list[dict[str, Any]] | None = None,
    endpoint_events: list[dict[str, Any]] | None = None,
    alerts: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    refuse_live_feed_rows(observations, sources, endpoint_events or [], alerts or [])
    inputs = ["observations.csv", "sources.json"]
    src_rows: dict[str, dict[str, Any]] = {}
    src_entity_id: dict[str, str] = {}
    entities: dict[str, dict[str, Any]] = {}
    relationships: dict[str, dict[str, Any]] = {}
    observation_rows: dict[str, dict[str, Any]] = {}
    alert_rows: dict[str, dict[str, Any]] = {}

    # sources -> sources rows + sensor_source entities
    for s in sources:
        raw_sid = s.get("source_id")
        synthetic = s.get("provenance_status", "").startswith("synthetic")
        sid = _fid("src", raw_sid)
        src_rows[raw_sid] = {
            "source_id": sid,
            "source_type": s.get("source_type") or "unknown",
            "source_name": s.get("source_path") or raw_sid,
            "source_ref": s.get("sha256") or raw_sid,
            "confidence": 1.0,
            "lineage": _lineage("SOURCE_REGISTRY", inputs),
            "evidence_state": _evidence_state(epistemic_class="CURATED"),
            "synthetic": synthetic,
            "created_at": s.get("retrieved_at") or now,
            "extracted_at": now,
        }
        ent_id = _fid("ent", "source", raw_sid)
        src_entity_id[raw_sid] = ent_id
        entities[ent_id] = {
            "entity_id": ent_id,
            "source_id": sid,
            "name": s.get("source_path") or raw_sid,
            "normalized_name": _norm(s.get("source_path") or raw_sid),
            "entity_type": "sensor_source",
            "jurisdiction": "PR",
            "confidence": 1.0,
            "lineage": _lineage("SOURCE_ENTITY", inputs),
            "evidence_state": _evidence_state(epistemic_class="CURATED"),
            "synthetic": synthetic,
            "created_at": s.get("retrieved_at") or now,
            "extracted_at": now,
        }

    for obs in observations:
        raw_sid = obs.get("source_id")
        sid = src_rows.get(raw_sid, {}).get("source_id") or _fid("src", raw_sid)
        synthetic = _bool(obs.get("synthetic"))
        confidence = float(obs.get("confidence") or TIER_CONFIDENCE.get(obs.get("evidence_tier"), 0.5))
        when = obs.get("event_datetime") or now
        obs_id = obs.get("observation_id")

        ent_id = _fid("ent", "observation", obs_id)
        entities[ent_id] = {
            "entity_id": ent_id,
            "source_id": sid,
            "name": obs.get("location_name") or obs_id,
            "normalized_name": _norm(obs.get("location_name") or obs_id),
            "entity_type": "airspace_observation",
            "jurisdiction": "PR",
            "confidence": confidence,
            "lineage": _lineage("OBSERVATION_ENTITY", inputs),
            "synthetic": synthetic,
            "created_at": when,
            "extracted_at": now,
        }

        # Z2: carry the observation's WGS84 point onto the canonical entity so
        # the federation query-hub's correlate_spatial can join it cross-producer.
        # Coords arrive as CSV strings (like confidence on line above), so coerce.
        try:
            lat = float(obs.get("lat"))
            lon = float(obs.get("lon"))
        except (TypeError, ValueError):
            lat = lon = None
        obs_loc: dict[str, Any] | None = None
        if lat is not None and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            loc: dict[str, Any] = {"lat": round(lat, 6), "lon": round(lon, 6)}
            if obs.get("municipality"):
                loc["municipality"] = obs["municipality"]
            entities[ent_id]["location"] = loc
            obs_loc = dict(loc)
            try:
                alt = obs.get("altitude_ft")
                if alt not in (None, ""):
                    obs_loc["altitude_ft"] = float(alt)
            except (TypeError, ValueError):
                pass

        # FE1: canonical `observations` row. The Hub's correlate_observations
        # stage joins these to sibling entities by location.municipality, so the
        # airspace event travels the federation as a first-class observation (not
        # only flattened into an entity). obs_<32hex> id per the Hub contract.
        canon_obs_id = _fid("obs", obs_id)
        observation_rows[canon_obs_id] = {
            "observation_id": canon_obs_id,
            "source_id": sid,
            "entity_id": ent_id,
            "observation_type": _slug(obs.get("signal_type")) or "airspace_observation",
            "observed_at": when,
            "confidence": confidence,
            "attributes": _obs_attributes(obs),
            "lineage": _lineage("OBSERVATION_STREAM", inputs),
            "synthetic": synthetic,
            "created_at": when,
            "extracted_at": now,
        }
        if obs_loc is not None:
            observation_rows[canon_obs_id]["location"] = obs_loc
        obs_state = _obs_evidence_state(obs, has_point=obs_loc is not None)
        entities[ent_id]["evidence_state"] = obs_state
        observation_rows[canon_obs_id]["evidence_state"] = dict(obs_state)

        # detected_by (observation -> source entity)
        tgt = src_entity_id.get(raw_sid) or _fid("ent", "source", raw_sid)
        rid = _fid("rel", ent_id, "detected_by", tgt)
        relationships[rid] = _rel(rid, sid, ent_id, tgt, "detected_by", confidence, synthetic, when, now)

        # located_in (observation -> municipality)
        muni = obs.get("municipality")
        if muni:
            muni_id = _fid("ent", "municipality", _norm(muni))
            entities.setdefault(muni_id, {
                "entity_id": muni_id, "source_id": sid, "name": muni,
                "normalized_name": _norm(muni), "entity_type": "municipality",
                "jurisdiction": "PR", "confidence": 0.95,
                "lineage": _lineage("MUNICIPALITY_ENTITY", inputs),
                "evidence_state": _evidence_state(epistemic_class="CURATED"),
                "synthetic": synthetic, "created_at": when, "extracted_at": now,
            })
            rid = _fid("rel", ent_id, "located_in", muni_id)
            relationships[rid] = _rel(rid, sid, ent_id, muni_id, "located_in", confidence, synthetic, when, now)

    # Airfield / helipad registry entities
    if airfields:
        af_src_id = _fid("src", "skywatcher-pr", "airfield_registry")
        src_rows.setdefault("__airfield_registry__", {
            "source_id": af_src_id,
            "source_type": "internal_registry",
            "source_name": "skywatcher-pr/configs/airport_registry",
            "source_ref": "skywatcher-pr",
            "confidence": 0.95,
            "lineage": _lineage("AIRFIELD_REGISTRY", ["airfields.json"]),
            "evidence_state": _evidence_state(epistemic_class="CURATED"),
            "synthetic": False,
            "created_at": now,
            "extracted_at": now,
        })
        for af in airfields:
            fid = af.get("facility_id", "")
            ent_id = _fid("ent", "airfield", fid)
            entities[ent_id] = {
                "entity_id": ent_id,
                "source_id": af_src_id,
                "name": af.get("name") or fid,
                "normalized_name": _norm(af.get("name") or fid),
                "entity_type": "airfield_registry",
                "jurisdiction": "PR",
                "confidence": float(af.get("confidence", 0.9)),
                "lineage": _lineage("AIRFIELD_ENTITY", ["airfields.json"]),
                # A registry point stands in for the whole landing area.
                "evidence_state": _evidence_state(epistemic_class="CURATED"),
                "synthetic": False,
                "facility_id": fid,
                "facility_type": af.get("facility_type", "unknown_landing_area"),
                "created_at": now,
                "extracted_at": now,
            }
            try:
                lat_f, lon_f = float(af["lat"]), float(af["lon"])
                loc: dict[str, Any] = {"lat": round(lat_f, 6), "lon": round(lon_f, 6)}
                if af.get("municipio"):
                    loc["municipio"] = af["municipio"]
                entities[ent_id]["location"] = loc
                entities[ent_id]["evidence_state"]["geometry_precision"] = "REPRESENTATIVE_POINT"
            except (KeyError, TypeError, ValueError):
                pass

    # Hangar / ramp zone entities
    if hangar_zones:
        hz_src_id = _fid("src", "skywatcher-pr", "hangar_registry")
        src_rows.setdefault("__hangar_registry__", {
            "source_id": hz_src_id,
            "source_type": "internal_registry",
            "source_name": "skywatcher-pr/configs/hangar_registry",
            "source_ref": "skywatcher-pr",
            "confidence": 0.85,
            "lineage": _lineage("HANGAR_REGISTRY", ["hangar_zones.json"]),
            "evidence_state": _evidence_state(epistemic_class="CURATED"),
            "synthetic": False,
            "created_at": now,
            "extracted_at": now,
        })
        for hz in hangar_zones:
            zid = hz.get("zone_id", "")
            ent_id = _fid("ent", "hangar_zone", zid)
            entities[ent_id] = {
                "entity_id": ent_id,
                "source_id": hz_src_id,
                "name": hz.get("name_or_label") or zid,
                "normalized_name": _norm(hz.get("name_or_label") or zid),
                "entity_type": "hangar_zone",
                "jurisdiction": "PR",
                "confidence": float(hz.get("confidence", 0.7)),
                "lineage": _lineage("HANGAR_ZONE_ENTITY", ["hangar_zones.json"]),
                "evidence_state": _evidence_state(epistemic_class="CURATED"),
                "synthetic": False,
                "zone_id": zid,
                "facility_id": hz.get("facility_id", ""),
                "zone_type": hz.get("zone_type", "unknown_zone"),
                "tenant_status": hz.get("tenant_status", "unlabeled"),
                "created_at": now,
                "extracted_at": now,
            }
            try:
                lat_f, lon_f = float(hz["lat"]), float(hz["lon"])
                entities[ent_id]["location"] = {"lat": round(lat_f, 6), "lon": round(lon_f, 6)}
                entities[ent_id]["evidence_state"]["geometry_precision"] = "REPRESENTATIVE_POINT"
            except (KeyError, TypeError, ValueError):
                pass

    # Flight endpoint event entities
    if endpoint_events:
        for ee in endpoint_events:
            evt_id = ee.get("endpoint_event_id", "")
            raw_sid = ee.get("source_id", "")
            sid = src_rows.get(raw_sid, {}).get("source_id") or _fid("src", raw_sid)
            confidence = float(ee.get("confidence", 0.5))
            when = ee.get("event_datetime") or now
            ent_id = _fid("ent", "endpoint_event", evt_id)
            entities[ent_id] = {
                "entity_id": ent_id,
                "source_id": sid,
                "name": f"endpoint:{ee.get('endpoint_type', 'unknown')}:{ee.get('matched_facility_id', '')}",
                "normalized_name": _norm(f"endpoint {ee.get('endpoint_type', 'unknown')}"),
                "entity_type": "flight_endpoint_event",
                "jurisdiction": "PR",
                "confidence": confidence,
                "lineage": _lineage("ENDPOINT_EVENT_ENTITY", ["endpoint_events.json"]),
                # Endpoint events are computed facility/zone matches.
                "evidence_state": _evidence_state(epistemic_class="COMPUTED"),
                "synthetic": _bool(ee.get("synthetic", False)),
                "endpoint_event_id": evt_id,
                "observation_id": ee.get("observation_id", ""),
                "endpoint_type": ee.get("endpoint_type", "unknown"),
                "matched_facility_id": ee.get("matched_facility_id", ""),
                "matched_zone_id": ee.get("matched_zone_id"),
                "match_method": ee.get("match_method", "unknown"),
                "distance_m": float(ee.get("distance_m", 0)),
                "review_status": ee.get("review_status", "draft"),
                "created_at": when,
                "extracted_at": now,
            }

    # FE2: canonical `alerts` stream. Airspace anomaly alerts arrive as an
    # optional package input (alerts.json) — the same optional-input pattern as
    # airfields / hangar_zones / endpoint_events — so the exporter never
    # fabricates an anomaly; it only projects producer-declared ones onto the
    # Hub contract. The Hub's correlate_alerts stage links these to entities by
    # location.municipality (alert_affects_entity edges).
    for al in alerts or []:
        raw_alid = al.get("alert_id")
        if not raw_alid:
            continue
        raw_sid = al.get("source_id")
        sid = src_rows.get(raw_sid, {}).get("source_id") or _fid("src", raw_sid)
        synthetic = _bool(al.get("synthetic"))
        confidence = float(al.get("confidence") or TIER_CONFIDENCE.get(al.get("evidence_tier"), 0.5))
        when = al.get("event_datetime") or now
        alid = _fid("alrt", raw_alid)

        status = al.get("status") if al.get("status") in ALERT_STATUS else "draft"
        try:
            severity = max(0, min(5, int(al.get("severity", 1))))
        except (TypeError, ValueError):
            severity = 1

        row: dict[str, Any] = {
            "alert_id": alid,
            "source_id": sid,
            "module": al.get("module") or "AIRSPACE_OPS",
            "alert_type": al.get("alert_type") or "airspace_anomaly",
            "severity": severity,
            "status": status,
            "observed_at": when,
            "confidence": confidence,
            "attributes": _alert_attributes(al),
            "lineage": _lineage("ALERT_STREAM", ["alerts.json"]),
            # Producer-declared anomaly alerts are analytic outputs, not measurements.
            "evidence_state": _evidence_state(epistemic_class="COMPUTED"),
            "synthetic": synthetic,
            "created_at": when,
            "extracted_at": now,
        }
        # Optional anchor to the airspace_observation entity this alert is about.
        obs_ref = al.get("observation_id")
        if obs_ref:
            row["entity_id"] = _fid("ent", "observation", obs_ref)
        if al.get("gap_status") in ALERT_GAP_STATUS:
            row["gap_status"] = al["gap_status"]
        if al.get("start_at"):
            row["start_at"] = al["start_at"]
        if al.get("end_at"):
            row["end_at"] = al["end_at"]

        try:
            lat = float(al.get("lat"))
            lon = float(al.get("lon"))
        except (TypeError, ValueError):
            lat = lon = None
        if lat is not None and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            aloc: dict[str, Any] = {"lat": round(lat, 6), "lon": round(lon, 6)}
            if al.get("municipality"):
                aloc["municipality"] = al["municipality"]
            row["location"] = aloc

        alert_rows[alid] = row

    return {
        "sources": list(src_rows.values()),
        "entities": list(entities.values()),
        "relationships": list(relationships.values()),
        "observations": list(observation_rows.values()),
        "alerts": list(alert_rows.values()),
    }


def _rel(rid, sid, src_ent, tgt_ent, rtype, confidence, synthetic, created, now):
    return {
        "relationship_id": rid, "source_id": sid,
        "source_entity_id": src_ent, "target_entity_id": tgt_ent,
        "relationship_type": rtype, "evidence_source_id": sid,
        "confidence": confidence, "lineage": _lineage("RELATIONSHIP", ["observations.csv"]),
        "evidence_state": _evidence_state(epistemic_class="CURATED"),
        "synthetic": synthetic, "created_at": created, "extracted_at": now,
    }


# ── source_monitors (thehub-pr ADR 0013) ─────────────────────────────────────
# One row per source in registry/source_registry.yaml. Before this stream existed,
# thehub-pr's Source Monitor read that registry from this checkout itself
# (thehub-pr src/hub/source_monitor.py, _parse_skywatcher). Name, family, tier,
# cadence, window and declared status below reproduce that reader's normalisation,
# so no source's labels change when the Hub switches to reading this stream.
#
# When a source last succeeded comes from a run receipt in the committed
# data/source_run_state.json (written by prii_export_utils.record_run; RUN_RECEIPT)
# or from the newest `retrieved_at` among the exported package's non-synthetic
# sources.json entries whose source_type is mapped below (OUTPUT_DERIVED); the more
# recent wins (prii_export_utils.resolve_last_success). Every other source is
# NOT_RECORDED with a null time: nothing here infers a time from file or git dates.
SOURCE_REGISTRY = "registry/source_registry.yaml"
SOURCE_RUN_STATE = "data/source_run_state.json"
# Registry `mode` -> cadence: the skywatcher-pr entries of the hub reader's
# _NAMED_CADENCE. A mode in neither table is "unknown" there and here (today:
# periodic_context). That table also maps other producers' words (daily, weekly,
# ad_hoc, ...), which this map leaves out, so tests/test_federation_source_monitors.py
# fails on any registry mode not pinned here: map a new one as the hub reader does.
REGISTRY_MODE_CADENCE = {
    "delayed_or_rate_limited": "realtime",
    "batch_file": "event",
    "historical_baseline": "static",
}
# Nominal window per cadence (the hub reader's CADENCE_WINDOW_SECONDS); event,
# static, manual and unknown have none, since nothing says when the next update is due.
CADENCE_WINDOW_SECONDS = {
    "realtime": 3600, "hourly": 3600, "daily": 86400, "weekly": 7 * 86400,
    "monthly": 31 * 86400, "quarterly": 92 * 86400, "yearly": 366 * 86400,
}
# Package sources.json `source_type` -> registry id. Pinned here: every
# `screenshot` source is written by scripts/build_producer_package.py from the FR24
# screenshot pipeline, the registry's fr24_exports. tests/test_federation_source_monitors.py
# fails on a committed package source whose type is not mapped.
RETRIEVAL_SOURCE_TYPES = {"screenshot": "fr24_exports"}
_EVIDENCE_TIER = re.compile(r"^T[1-4]$")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    return str(value).strip() or None


def _evidence_tier(raw: Any) -> str | None:
    """T1..T4 as the hub reader's normalize_tier reads it; anything else is None."""
    if raw is None:
        return None
    value = str(raw).strip().upper()
    return value if _EVIDENCE_TIER.match(value) else None


def _utc_timestamp(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    # A naive time is read as UTC, as scripts/build_producer_package.py reads one.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _latest_retrievals(sources: list[dict[str, Any]]) -> dict[str, str]:
    """Newest `retrieved_at` per registry id among the package's non-synthetic sources.

    A source whose type is not in RETRIEVAL_SOURCE_TYPES, or whose `retrieved_at`
    does not parse, contributes nothing.
    """
    latest: dict[str, datetime] = {}
    for source in sources:
        if str(source.get("provenance_status") or "").startswith("synthetic"):
            continue
        source_ref = RETRIEVAL_SOURCE_TYPES.get(str(source.get("source_type")))
        at = _utc_timestamp(source.get("retrieved_at"))
        if source_ref is None or at is None:
            continue
        if source_ref not in latest or at > latest[source_ref]:
            latest[source_ref] = at
    return {
        ref: at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        for ref, at in latest.items()
    }


def build_source_monitors(
    sources: list[dict[str, Any]],
    now: str,
    *,
    registry_path: Path | None = None,
    state_path: Path | None = None,
) -> list[dict[str, Any]]:
    """The ``source_monitors`` stream: one row per registered source, sorted by id.

    ``sources`` is the exported package's sources.json. A registry entry without
    an id, or an id listed twice, raises ValueError.
    """
    registry = load_simple_yaml(registry_path or REPO_ROOT / SOURCE_REGISTRY)
    if not isinstance(registry, dict):
        raise ValueError(f"{SOURCE_REGISTRY}: expected a mapping of domain -> source list")
    state = SourceRunState.load(state_path or REPO_ROOT / SOURCE_RUN_STATE)
    derived = _latest_retrievals(sources)
    lineage = {
        "producer_script": PRODUCER_SCRIPT,
        "producer_phase": "SOURCE_MONITOR",
        "source_inputs": [SOURCE_REGISTRY, "sources.json", SOURCE_RUN_STATE],
        "extraction_method": "registry_projection",
    }
    rows: dict[str, dict[str, Any]] = {}
    for domain, entries in registry.items():
        if not isinstance(entries, list):
            continue  # not a domain's source list; the hub reader skips these too
        for entry in entries:
            source_ref = _text(entry.get("id")) if isinstance(entry, dict) else None
            if source_ref is None:
                raise ValueError(f"{SOURCE_REGISTRY}: {domain}: entry without 'id'")
            if source_ref in rows:
                raise ValueError(f"{SOURCE_REGISTRY}: duplicate source id {source_ref!r}")
            cadence = REGISTRY_MODE_CADENCE.get(str(entry.get("mode") or "").strip().lower(), "unknown")
            receipt = state.get(source_ref) or {}
            at, basis = resolve_last_success(receipt, derived.get(source_ref))
            rows[source_ref] = source_monitor_row(
                producer=PRODUCER, source_ref=source_ref,
                name=_text(entry.get("use")) or source_ref,
                producer_family=_text(domain), evidence_tier=_evidence_tier(entry.get("tier")),
                declared_status="unknown", cadence=cadence,
                cadence_window_seconds=CADENCE_WINDOW_SECONDS.get(cadence),
                last_success_at=at, last_success_basis=basis,
                last_attempt_at=receipt.get("last_attempt_at"),
                last_attempt_status=receipt.get("last_attempt_status"),
                registry_path=SOURCE_REGISTRY, lineage=lineage, created_at=now, extracted_at=now,
            )
    return [rows[k] for k in sorted(rows)]


def write_package(streams: dict[str, list[dict[str, Any]]], out_dir: Path, mode: str, now: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for stream in STREAM_ORDER:
        rows = streams.get(stream) or []
        if not rows:
            stale = out_dir / f"{stream}.jsonl"
            if stale.exists():
                stale.unlink()
            continue
        fpath = out_dir / f"{stream}.jsonl"
        fpath.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        files.append({"filename": f"{stream}.jsonl", "stream": stream, "record_count": len(rows),
                      "sha256": _sha256(fpath), "schema_id": STREAM_SCHEMA[stream]})
    digest = hashlib.sha256(
        ("|".join(f"{f['filename']}:{f['sha256']}" for f in files) + f"|{mode}").encode()
    ).hexdigest()[:32]
    manifest = {
        "package_id": f"pkg_{digest}", "producer": PRODUCER,
        "export_contract_version": CONTRACT_VERSION, "mode": mode,
        "created_at": now, "extracted_at": now,
        "federation": {"producer_repo": PRODUCER, "hub_parent": "thehub-pr"},
        "files": files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return out_dir / "manifest.json"


def _load_optional_json(pkg: Path, filename: str) -> list[dict[str, Any]]:
    p = pkg / filename
    return json.loads(p.read_text()) if p.exists() else []


def main() -> int:
    ap = argparse.ArgumentParser(description="Export Skywatcher observations as PRII canonical streams.")
    ap.add_argument("--package", default=str(REPO_ROOT / "exports/examples/synthetic_airspace_package"))
    ap.add_argument("--out", default=str(REPO_ROOT / "exports/federation"))
    ap.add_argument("--mode", default="test", choices=["test", "production"])
    args = ap.parse_args()

    pkg = Path(args.package)
    with (pkg / "observations.csv").open() as fh:
        observations = list(csv.DictReader(fh))
    sources = json.loads((pkg / "sources.json").read_text())
    airfields = _load_optional_json(pkg, "airfields.json")
    hangar_zones = _load_optional_json(pkg, "hangar_zones.json")
    endpoint_events = _load_optional_json(pkg, "endpoint_events.json")
    alerts = _load_optional_json(pkg, "alerts.json")
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    try:
        streams = build_streams(observations, sources, now, airfields, hangar_zones, endpoint_events, alerts)
    except LiveFeedExportError as exc:
        print(f"FAIL — {exc}")
        return 1
    streams["source_monitors"] = build_source_monitors(sources, now)

    if args.mode == "production":
        # Check 1: Reject synthetic rows
        synthetic = [r for s in streams.values() for r in s if r.get("synthetic")]
        if synthetic:
            print(f"FAIL — {len(synthetic)} synthetic rows are not allowed in production mode")
            return 1

        # Check 2: Source-tier rule — T3/T4 callsign/operator fields need T1/T2 corroboration
        tier_violations = [
            obs.get("observation_id", "?")
            for obs in observations
            if obs.get("evidence_tier") in ("T3", "T4")
            and (obs.get("callsign") or obs.get("operator"))
        ]
        if tier_violations:
            print(
                f"WARN — {len(tier_violations)} T3/T4 observations carry callsign/operator "
                f"fields without T1/T2 corroboration: {', '.join(tier_violations[:5])}"
            )

        # Check 3: Endpoint events must expose required match fields
        bad_endpoints = [
            ee.get("endpoint_event_id", "?")
            for ee in endpoint_events
            if not all(
                ee.get(f) for f in
                ("match_method", "distance_m", "matched_facility_id", "confidence", "review_status")
            )
        ]
        if bad_endpoints:
            print(f"FAIL — {len(bad_endpoints)} endpoint events missing required match fields")
            return 1

    manifest_path = write_package(streams, Path(args.out), args.mode, now)
    counts = {k: len(v) for k, v in streams.items()}
    print(f"wrote {manifest_path} — {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
