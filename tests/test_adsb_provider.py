"""OpenSky provider with a fake HTTP opener (no network), plus one opt-in live test."""

import json
import urllib.error
import urllib.parse

import pytest

from adsb import config
from adsb.providers import ProviderError, get_provider
from adsb.providers.budget import BudgetExceeded, RequestBudget
from adsb.providers.opensky import OpenSkyProvider, credit_cost

PR_BBOX = [-68.2, 17.8, -65.1, 18.7]  # west, south, east, north
NOW = 1_700_000_010
ROW = ["a1b2c3", "N767PD  ", "United States", NOW - 10, NOW - 5, -66.4, 18.2, 1500.0, False,
       120.5, 270.0, -2.54, None, 1520.0, "1200", False, 0]


def _http_error(code, headers=None):
    return urllib.error.HTTPError("https://os.test/x", code, "no", headers or {}, None)


class FakeOpenSky:
    def __init__(self, *answers):
        self.answers = list(answers) or [{"time": NOW, "states": [ROW]}]
        self.requests = []
        self.tokens = 0

    def __call__(self, request, timeout):
        if request.full_url == "https://auth.test/token":
            self.tokens += 1
            return 200, {}, json.dumps({"access_token": f"tok{self.tokens}", "expires_in": 1800}).encode()
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return 200, {"x-rate-limit-remaining": "390"}, json.dumps(answer).encode()


def _provider(opener, **credentials):
    credentials = credentials or {"client_id": "", "client_secret": ""}
    now = [float(NOW)]
    budget = RequestBudget("opensky", daily_limit=400, clock=lambda: now[0], sleep=lambda s: None)
    return OpenSkyProvider(**credentials, api_base="https://os.test/api", token_url="https://auth.test/token",
                           opener=opener, budget=budget, clock=lambda: now[0])


def test_the_bbox_corners_are_named_not_positional():
    opener = FakeOpenSky()
    _provider(opener).fetch_states(PR_BBOX)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(opener.requests[0].full_url).query)
    assert query == {"lamin": ["17.8"], "lamax": ["18.7"], "lomin": ["-68.2"], "lomax": ["-65.1"]}


def test_states_are_mapped_by_column():
    (state,) = _provider(FakeOpenSky()).fetch_states(PR_BBOX)
    assert (state.icao24, state.callsign, state.latitude, state.longitude) == ("a1b2c3", "N767PD", 18.2, -66.4)
    assert (state.baro_altitude, state.geo_altitude, state.squawk) == (1500.0, 1520.0, "1200")
    assert state.on_ground is False and state.provider == "opensky" and state.source_type == "adsb_icao"


def test_a_live_poll_is_converted_to_the_units_the_other_feeds_use():
    answer = _provider(FakeOpenSky()).fetch_area(PR_BBOX)
    (record,) = answer["aircraft"]
    assert answer["now_s"] == NOW and record["seen_pos"] == 10
    assert record["alt_baro"] == pytest.approx(4921, abs=1)
    assert record["gs"] == pytest.approx(234.2, abs=0.1)
    assert record["baro_rate"] == -500
    on_ground = [*ROW[:8], True, *ROW[9:]]
    grounded = _provider(FakeOpenSky({"time": NOW, "states": [on_ground]})).fetch_area(PR_BBOX)
    assert grounded["aircraft"][0]["alt_baro"] == "ground"


def test_an_empty_sky_and_a_broken_answer_are_told_apart():
    assert _provider(FakeOpenSky({"time": NOW, "states": None})).fetch_states(PR_BBOX) == []
    for broken in ({}, {"states": None}, {"message": "maintenance"}, []):
        with pytest.raises(ProviderError):
            _provider(FakeOpenSky(broken)).fetch_states(PR_BBOX)


def test_network_errors_are_retried_then_reported():
    opener = FakeOpenSky(OSError("network unreachable"))
    with pytest.raises(ProviderError):
        _provider(opener).fetch_states(PR_BBOX)
    assert len(opener.requests) == config.FETCH_RETRIES
    flaky = FakeOpenSky(OSError("network unreachable"), {"time": NOW, "states": [ROW]})
    assert len(_provider(flaky).fetch_states(PR_BBOX)) == 1


def test_a_live_poll_is_not_retried():
    opener = FakeOpenSky(OSError("network unreachable"))
    with pytest.raises(ProviderError):
        _provider(opener).fetch_area(PR_BBOX)
    assert len(opener.requests) == 1


def test_a_429_pauses_for_as_long_as_opensky_asks():
    provider = _provider(FakeOpenSky(_http_error(429, {"X-Rate-Limit-Retry-After-Seconds": "500"})))
    with pytest.raises(ProviderError):
        provider.fetch_states(PR_BBOX)
    assert provider.budget.cooldown_until() == NOW + 500
    with pytest.raises(BudgetExceeded):
        provider.fetch_states(PR_BBOX)


def test_anonymous_use_sends_no_token_and_an_account_reuses_one():
    anonymous = FakeOpenSky()
    _provider(anonymous).fetch_states(PR_BBOX)
    assert anonymous.tokens == 0 and not anonymous.requests[0].has_header("Authorization")
    opener = FakeOpenSky()
    provider = _provider(opener, client_id="id", client_secret="s3cret")
    provider.fetch_states(PR_BBOX)
    provider.fetch_states(PR_BBOX)
    assert opener.tokens == 1
    assert opener.requests[1].get_header("Authorization") == "Bearer tok1"


def test_refused_credentials_never_show_the_secret():
    def refuse(request, timeout):
        raise _http_error(401)

    with pytest.raises(ProviderError) as caught:
        _provider(refuse, client_id="id", client_secret="s3cret").fetch_states(PR_BBOX)
    assert "s3cret" not in str(caught.value) and caught.value.__cause__ is None


def test_credits_follow_the_area():
    assert credit_cost(PR_BBOX) == 1
    assert credit_cost([-71.1, 14.1, -62.2, 22.4]) == 2  # 250 NM around Puerto Rico
    assert credit_cost([-90, 10, -60, 30]) == 4
    provider = _provider(FakeOpenSky())
    provider.fetch_states(PR_BBOX)
    assert provider.budget.remaining() == 390  # the server's count wins


# ── registry ──────────────────────────────────────────────────────────────────
def test_registry_resolves_aliases_to_one_instance():
    assert get_provider("opensky") is get_provider("OpenSky-Network")
    assert get_provider("adsblol") is get_provider("adsb.lol")
    assert get_provider("adsb.fi").name == "adsbfi"


def test_registry_unknown_raises():
    with pytest.raises(ProviderError):
        get_provider("nope")


# ── live (excluded from default runs) ─────────────────────────────────────────
@pytest.mark.integration
def test_opensky_live_fetch_anonymous():
    prov = OpenSkyProvider(client_id="", client_secret="")
    assert isinstance(prov.fetch_states(PR_BBOX), list)
