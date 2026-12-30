"""Request budgets under a fake clock."""

import urllib.error

import pytest

from adsb.providers import ProviderError
from adsb.providers.adsbfi import AdsbFiProvider
from adsb.providers.adsblol import AdsbLolProvider
from adsb.providers.budget import BudgetExceeded, RequestBudget
from adsb.providers.flyitaly import FlyItalyProvider

PR_BBOX = [-68.2, 17.8, -65.1, 18.7]


class Clock:
    def __init__(self, now=1_700_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _budget(clock, **kwargs):
    return RequestBudget("t", clock=clock, sleep=clock.sleep, **kwargs)


def test_minimum_interval_waits_briefly_and_refuses_long_waits():
    clock = Clock()
    budget = _budget(clock, min_interval_s=1.0)
    budget.acquire()
    budget.acquire()
    assert clock.now == 1_700_000_001.0
    slow = _budget(clock, min_interval_s=60)
    slow.acquire()
    with pytest.raises(BudgetExceeded) as caught:
        slow.acquire()
    assert caught.value.retry_at == clock.now + 60


def test_daily_limit_survives_a_restart_and_resets_after_a_day(tmp_path):
    clock = Clock()
    budget = _budget(clock, daily_limit=3, state_dir=tmp_path)
    for _ in range(3):
        budget.acquire()
    restarted = _budget(clock, daily_limit=3, state_dir=tmp_path)
    assert restarted.remaining() == 0
    with pytest.raises(BudgetExceeded):
        restarted.acquire()
    clock.now += 86_401
    restarted.acquire()
    assert restarted.remaining() == 2


def test_the_reserve_is_kept_for_lookups():
    budget = _budget(Clock(), daily_limit=5)
    for _ in range(3):
        budget.acquire(keep=2)
    with pytest.raises(BudgetExceeded):
        budget.acquire(keep=2)
    budget.acquire()  # a person's lookup may use the reserve


@pytest.mark.parametrize("reset", ["3600", "1700003600"])
def test_server_headers_correct_the_local_count(reset):
    clock = Clock()
    budget = _budget(clock, daily_limit=500)
    budget.acquire()
    budget.note_headers({"x-ratelimit-limit": "500, 500;w=86400", "x-ratelimit-remaining": "12", "x-ratelimit-reset": reset})
    assert budget.remaining() == 12 and budget.reset_at() == 1_700_003_600
    assert budget.sustainable_interval(keep=2) == 360


def test_refusals_pause_twice_as_long_each_time_up_to_an_hour():
    clock = Clock()
    budget = _budget(clock)
    pauses = []
    for _ in range(8):
        budget.penalize()
        pauses.append(budget.cooldown_until() - clock.now)
        clock.now = budget.cooldown_until()
    assert pauses == [60, 120, 240, 480, 960, 1920, 3600, 3600]
    budget.succeeded()
    budget.penalize(retry_after_s=7)
    assert budget.cooldown_until() == clock.now + 7


def test_an_unreadable_state_file_does_not_stop_requests(tmp_path):
    (tmp_path / "budget-t.json").write_text("{broken")
    budget = _budget(Clock(), daily_limit=5, state_dir=tmp_path)
    budget.acquire()
    assert budget.remaining() == 4


def test_only_the_metered_host_spends_the_adsblol_allowance(tmp_path):
    clock = Clock()

    def opener(request, timeout):
        if request.full_url.startswith("https://site.test/"):
            return 200, {}, b'{"icao": "a37f12", "trace": []}'
        return 200, {}, b'{"ac": [], "now": 1700000000000}'

    provider = AdsbLolProvider(api_base="https://api.test", site_base="https://site.test",
                               cache_dir=tmp_path, opener=opener, clock=clock)
    provider.fetch_trace("a37f12")
    assert provider.budget.remaining() == 500
    provider.fetch_area(PR_BBOX)
    assert provider.budget.remaining() == 499


def test_adsbfi_url_and_refusal(tmp_path):
    clock = Clock()
    urls = []

    def opener(request, timeout):
        urls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    provider = AdsbFiProvider(api_base="https://fi.test/api", opener=opener, clock=clock)
    with pytest.raises(ProviderError):
        provider.fetch_area(PR_BBOX)
    assert urls[0].startswith("https://fi.test/api/v3/lat/18.25/lon/-66.65/dist/")
    # adsb.fi counts 4xx answers against the address: ask again only after a pause.
    with pytest.raises(BudgetExceeded):
        provider.fetch_area(PR_BBOX)
    assert len(urls) == 1


def test_an_answer_without_an_aircraft_list_is_an_error():
    provider = AdsbFiProvider(api_base="https://fi.test/api", opener=lambda r, t: (200, {}, b'{"msg": "ok"}'))
    with pytest.raises(ProviderError):
        provider.fetch_area(PR_BBOX)


def test_flyitaly_sends_its_key_as_a_header():
    seen = {}

    def opener(request, timeout):
        seen["key"] = request.get_header("X-api-key")
        return 200, {}, b'{"ac": []}'

    FlyItalyProvider(api_key="k1", api_base="https://it.test", opener=opener).fetch_area(PR_BBOX)
    assert seen["key"] == "k1"
