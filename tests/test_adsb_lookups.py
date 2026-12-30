"""Route and airframe lookups: caching, plausibility, errors. No network."""

import json
import urllib.error

import pytest

from adsb.providers import ProviderError
from adsb.providers.lookups import LookupService

SJU = {"iata_code": "SJU", "icao_code": "TJSJ", "municipality": "San Juan", "latitude": 18.44, "longitude": -66.0}
MIA = {"iata_code": "MIA", "icao_code": "KMIA", "municipality": "Miami", "latitude": 25.79, "longitude": -80.29}


def _service(tmp_path, answers):
    calls = []

    def opener(request, timeout):
        calls.append(request.full_url)
        for part, answer in answers.items():
            if part in request.full_url:
                if isinstance(answer, Exception):
                    raise answer
                return 200, {}, json.dumps(answer).encode()
        raise urllib.error.HTTPError(request.full_url, 404, "unknown", {}, None)

    now = [1_700_000_000.0]
    service = LookupService(cache_path=tmp_path / "l.sqlite", opener=opener, clock=lambda: now[0])
    for budget in service._budgets.values():
        budget.min_interval_s = 0
    return service, calls, now


def test_a_route_is_cached_and_judged_against_the_position(tmp_path):
    service, calls, now = _service(tmp_path, {"/callsign/AAL1512": {"response": {"flightroute": {"origin": SJU, "destination": MIA}}}})
    near = service.route("aal1512 ", 21.0, -72.0)
    assert (near["route"], near["cities"], near["plausible"]) == ("SJU - MIA", "San Juan - Miami", True)
    far = service.route("AAL1512", 45.0, -100.0)
    assert far["plausible"] is False and far["route"].startswith("??")
    assert service.route("AAL1512")["plausible"] is None
    assert len(calls) == 1
    now[0] += 8 * 86_400
    service.route("AAL1512")
    assert len(calls) == 2


def test_unknown_is_remembered_for_a_day_and_bad_input_is_not_sent(tmp_path):
    service, calls, now = _service(tmp_path, {})
    assert service.route("N123AA") is None and service.route("N123AA") is None
    assert service.airframe("a1b2c3") is None and service.airframe("a1b2c3") is None
    assert len(calls) == 2
    assert service.route("../../x") is None and service.airframe("~a1b2c3") is None and service.airframe("zz") is None
    assert len(calls) == 2


def test_an_airframe_uses_the_map_field_names(tmp_path):
    service, _, _ = _service(tmp_path, {"/aircraft/a1b2c3": {
        "Registration": "N1", "ICAOTypeCode": "B738", "Manufacturer": "Boeing", "Type": "737", "RegisteredOwners": ""}})
    assert service.airframe("A1B2C3") == {"r": "N1", "t": "B738", "desc": "Boeing 737"}


def test_failures_are_errors_and_are_not_cached(tmp_path):
    service, calls, _ = _service(tmp_path, {"/callsign/": OSError("down")})
    for _ in range(2):
        with pytest.raises(ProviderError):
            service.route("AAL1")
    assert len(calls) == 2


def test_a_broken_cache_only_costs_another_request(tmp_path):
    (tmp_path / "l.sqlite").write_text("not a database")
    service, calls, _ = _service(tmp_path, {"/callsign/AAL1": {"response": {"flightroute": {"origin": SJU, "destination": MIA}}}})
    assert service.route("AAL1")["route"] == "SJU - MIA"
    assert service.route("AAL1") and len(calls) == 2
