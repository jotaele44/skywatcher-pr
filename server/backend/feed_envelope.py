"""Shared response helpers for routers that relay an external feed.

Every such router answers the same way: an upstream failure is reported in-band
(``status`` plus a fixed, user-safe ``reason``) with HTTP 200, because the
backend itself is healthy; a malformed request is HTTP 422. The exception detail
(upstream URLs, network errors) goes to the log only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from server.backend.console.query import QueryValidationError, parse_bbox


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def log_safe(value: object) -> str:
    """Single-line text for logs, so upstream or request text cannot forge log lines."""

    return str(value).replace("\r", " ").replace("\n", " ")


def required_bbox(value: str) -> list[float]:
    """Parse ``west,south,east,north`` or answer HTTP 422."""

    try:
        parsed = parse_bbox(value)
    except QueryValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if parsed is None:
        raise HTTPException(status_code=422, detail="bbox is required (west,south,east,north)")
    return list(parsed)


def unavailable(feed: str, reason: str, source: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "feed": feed,
        "status": "upstream_unavailable",
        "reason": reason,
        "fetched_at_utc": now_iso(),
        "source": source,
        **extra,
    }
