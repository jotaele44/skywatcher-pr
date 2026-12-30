"""Request budgets for the free ADS-B feeds.

Every feed limits how often it may be asked. A :class:`RequestBudget` enforces
that limit on this side, before a request leaves the machine:

* ``min_interval_s`` — shortest gap between two requests;
* ``daily_limit`` — requests (or OpenSky credits) per 24 hours. The count is
  kept on disk, so restarting the app does not hand out a fresh allowance;
* cooldowns — ``Retry-After`` when the feed sends one, otherwise a doubling
  pause after refusals (adsb.fi counts 4xx answers towards an IP restriction).

The server's own rate-limit headers win over the local count whenever a
response carries them: other programs behind the same address share the limit.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .errors import ProviderError

DAY_S = 86_400.0
FIRST_PENALTY_S = 60.0
MAX_PENALTY_S = 3_600.0


class BudgetExceeded(ProviderError):
    """The request was not sent: the feed's allowance or a cooldown forbids it."""

    def __init__(self, message: str, retry_at: float) -> None:
        super().__init__(message)
        self.retry_at = retry_at


def _int(value: Any) -> int | None:
    try:
        return int(float(str(value).split(",")[0].split(";")[0].strip()))
    except (TypeError, ValueError):
        return None


class RequestBudget:
    """Thread-safe allowance for one feed."""

    def __init__(
        self,
        name: str,
        *,
        min_interval_s: float = 0.0,
        daily_limit: int | None = None,
        state_dir: Path | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.name = name
        self.min_interval_s = min_interval_s
        self.daily_limit = daily_limit
        self._path = Path(state_dir) / f"budget-{name}.json" if state_dir and daily_limit else None
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.RLock()
        self._last = float("-inf")
        self._strikes = 0
        self._cooldown_until = 0.0
        self._used = 0
        self._reset_at = 0.0
        self._load()

    # ── persistence ──────────────────────────────────────────────────────────
    def _load(self) -> None:
        if self._path is None:
            return
        try:
            state = json.loads(self._path.read_text(encoding="utf-8"))
            self._used = max(0, int(state["used"]))
            self._reset_at = float(state["reset_at"])
            self._cooldown_until = float(state.get("cooldown_until", 0))
        except (OSError, ValueError, KeyError, TypeError):
            return  # first run, or an unreadable file: the headers will correct it

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".part")
            tmp.write_text(
                json.dumps({"used": self._used, "reset_at": self._reset_at, "cooldown_until": self._cooldown_until}),
                encoding="utf-8",
            )
            tmp.replace(self._path)
        except OSError:
            pass  # counting still works in memory

    # ── spending ─────────────────────────────────────────────────────────────
    def _roll(self, now: float) -> None:
        # A reset more than a day ahead can only come from a clock change.
        if now >= self._reset_at or self._reset_at - now > DAY_S * 1.01:
            self._used = 0
            self._reset_at = now + DAY_S

    def acquire(self, cost: int = 1, *, keep: int = 0, max_wait_s: float = 2.0) -> None:
        """Spend ``cost``, leaving at least ``keep`` for more important callers.

        Sleeps out a remaining minimum interval up to ``max_wait_s``; anything
        longer raises :class:`BudgetExceeded` without sending a request.
        """

        with self._lock:
            now = self._clock()
            if now < self._cooldown_until:
                raise BudgetExceeded(f"{self.name} asked for a pause", self._cooldown_until)
            if self.daily_limit is not None:
                self._load()
                self._roll(now)
                if self._used + cost + keep > self.daily_limit:
                    raise BudgetExceeded(f"{self.name} daily allowance is used up", self._reset_at)
            wait = self._last + self.min_interval_s - now
            if wait > 0:
                if wait > max_wait_s:
                    raise BudgetExceeded(f"{self.name} was asked moments ago", now + wait)
                self._sleep(wait)
                now = self._clock()
            self._last = now
            if self.daily_limit is not None:
                self._used += cost
                self._save()

    # ── feedback from the server ─────────────────────────────────────────────
    def note_headers(self, headers: Mapping[str, str]) -> None:
        """Adopt the server's count (``x-ratelimit-*``; OpenSky ``x-rate-limit-remaining``)."""

        if self.daily_limit is None:
            return
        remaining = _int(headers.get("x-ratelimit-remaining", headers.get("x-rate-limit-remaining")))
        if remaining is None:
            return
        with self._lock:
            now = self._clock()
            limit = _int(headers.get("x-ratelimit-limit"))
            if limit:
                self.daily_limit = limit
            self._used = max(0, self.daily_limit - remaining)
            reset = _int(headers.get("x-ratelimit-reset"))
            if reset is not None and reset > 0:
                # Seconds to go, or an absolute epoch.
                reset_at = float(reset) if reset > 1_000_000_000 else now + reset
                if now < reset_at <= now + DAY_S * 1.01:
                    self._reset_at = reset_at
            self._save()

    def penalize(self, retry_after_s: float | None = None) -> None:
        """Pause after a refusal: as long as the server said, else 1 min doubling to 1 h."""

        with self._lock:
            self._strikes += 1
            pause = min(MAX_PENALTY_S, FIRST_PENALTY_S * 2 ** (self._strikes - 1))
            if retry_after_s is not None and retry_after_s > 0:
                pause = min(float(retry_after_s), DAY_S)
            self._cooldown_until = max(self._cooldown_until, self._clock() + pause)
            self._save()

    def succeeded(self) -> None:
        with self._lock:
            self._strikes = 0

    # ── reporting ────────────────────────────────────────────────────────────
    def remaining(self) -> int | None:
        if self.daily_limit is None:
            return None
        with self._lock:
            if self._clock() >= self._reset_at:
                return self.daily_limit
            return max(0, self.daily_limit - self._used)

    def reset_at(self) -> float | None:
        if self.daily_limit is None or self._clock() >= self._reset_at:
            return None
        return self._reset_at

    def cooldown_until(self) -> float | None:
        return self._cooldown_until if self._clock() < self._cooldown_until else None

    def sustainable_interval(self, *, keep: int = 0, cost: int = 1) -> float:
        """Seconds between requests that make the allowance last until it resets."""

        if self.daily_limit is None:
            return self.min_interval_s
        now = self._clock()
        left = (self.remaining() or 0) - keep
        to_reset = max(1.0, self._reset_at - now) if now < self._reset_at else DAY_S
        if left < cost:
            return to_reset
        return max(self.min_interval_s, to_reset * cost / left)
