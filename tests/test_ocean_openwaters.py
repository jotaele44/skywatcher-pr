"""Open Waters provider with a fake HTTP opener. No network; every vessel is made up."""

import gzip
import io
import json
import urllib.error
from email.message import Message
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from skywatcher.core.pitirre_observation import adapt_vessel_position
from skywatcher.ocean import config
from skywatcher.ocean.models import InvalidPosition, normalize_mmsi, normalize_time
from skywatcher.ocean.providers.base import OceanProviderError, RateLimited, VesselNotFound
from skywatcher.ocean.providers.openwaters import DEFAULT_ATTRIBUTION, OpenWatersProvider

ROOT = Path(__file__).resolve().parents[1]
PR = config.DEFAULT_BBOX


def feature(mmsi=338000001, lon=-66.1, lat=18.5, **properties):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "mmsi": mmsi, "kind": "vessel", "name": "SYNTHETIC ONE@@@ ", "position_at": "2026-12-29T20:00:00Z",
            "sog": 10.5, "cog": 141.4, "heading": 141, "type": 70, "imo": 9000001, "flag": "US",
            "source": "udp:0123456789ab", **properties,
        },
    }


def collection(*features, **extra):
    return {"type": "FeatureCollection", "features": list(features),
            "attribution": {"udp": DEFAULT_ATTRIBUTION, "aishub": "Second credit"}, **extra}


def http_error(code, **headers):
    message = Message()
    for key, value in headers.items():
        message[key.replace("_", "-")] = value
    return urllib.error.HTTPError("https://ais.example.test/secret", code, "x", message, io.BytesIO())


class Upstream:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.now = 1_800_000_000.0

    def __call__(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, tuple):
            return answer
        return {}, json.dumps(answer).encode()

    def provider(self, **kwargs):
        return OpenWatersProvider(opener=self, clock=lambda: self.now, token=kwargs.pop("token", ""), **kwargs)


def test_area_query_is_sent_latitude_first_and_identifies_the_app():
    upstream = Upstream(collection(feature()))
    upstream.provider().fetch_vessels(PR)

    (request,) = upstream.requests
    assert request.full_url == "https://ais.openwaters.io/v1/vessels?bbox=17.3,-68.5,19.2,-64.4&kind=vessel"
    agent = request.get_header("User-agent")
    assert agent.startswith("skywatcher-pr/") and "https://github.com/jotaele44/skywatcher-pr" in agent
    assert "@" not in agent
    assert request.get_header("Authorization") is None


def test_token_is_sent_but_never_follows_a_redirect():
    upstream = Upstream(collection())
    upstream.provider(token="placeholder").fetch_vessels(PR)

    assert upstream.requests[0].unredirected_hdrs["Authorization"] == "Bearer placeholder"
    assert "Authorization" not in upstream.requests[0].headers
    with pytest.raises(OceanProviderError):
        OpenWatersProvider(api_base="http://ais.example.test")


def test_vessels_match_the_schema_and_the_common_envelope():
    upstream = Upstream(collection(feature(), feature(mmsi=2573104, source="aishub", type=None, sog=None)))
    result = upstream.provider().fetch_vessels(PR)

    schema = json.loads((ROOT / "schemas/vessel_position.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for vessel in result["vessels"]:
        validator.validate(vessel)
        assert adapt_vessel_position(vessel).payload == vessel
    first, second = result["vessels"]
    assert (first["lat"], first["lon"], first["vessel_name"]) == (18.5, -66.1, "SYNTHETIC ONE")
    assert first["source_feed"] == "udp", "the volunteer station id must not be passed on"
    assert second["mmsi"] == "002573104"
    assert second["sog_kn"] is None and second["ship_type"] is None
    assert result["attribution"] == [DEFAULT_ATTRIBUTION, "Second credit"]


def test_ais_not_available_codes_become_null():
    row = feature(cog=360, heading=511, sog=102.3, nav_status=15, type=0, imo=0, name="@@@@", draught=0, length=0)
    (vessel,) = Upstream(collection(row)).provider().fetch_vessels(PR)["vessels"]

    for field in ("cog_deg", "heading_deg", "sog_kn", "nav_status", "ship_type", "imo", "vessel_name", "draught_m", "length_m"):
        assert vessel[field] is None, field


def test_zero_speed_course_and_status_are_kept():
    (vessel,) = Upstream(collection(feature(cog=0, heading=0, sog=0, nav_status=0))).provider().fetch_vessels(PR)["vessels"]
    assert (vessel["cog_deg"], vessel["heading_deg"], vessel["sog_kn"], vessel["nav_status"]) == (0, 0, 0, 0)


def test_unusable_rows_are_counted_and_duplicates_keep_the_newest():
    result = Upstream(collection(
        feature(lat=91.0, lon=181.0), feature(mmsi=0), feature(mmsi="12ab"), feature(position_at=None),
        {"type": "Feature", "geometry": None, "properties": {}}, "nonsense",
        feature(position_at="2026-12-29T19:00:00Z", sog=1), feature(position_at="2026-12-29T20:30:00Z", sog=2),
        feature(position_at="2026-12-29T20:10:00Z", sog=3), truncated=True,
    )).provider().fetch_vessels(PR)

    assert result["rejected"] == 6
    assert result["truncated"] is True
    assert [v["sog_kn"] for v in result["vessels"]] == [2]


def test_same_area_is_asked_once_per_cache_period_and_failures_are_cached_too():
    upstream = Upstream(collection(feature()), urllib.error.URLError("down"), collection())
    provider = upstream.provider()
    provider.fetch_vessels(PR)
    provider.fetch_vessels(PR)
    assert len(upstream.requests) == 1
    upstream.now += config.CACHE_TTL_S + 1
    for _ in range(2):
        with pytest.raises(OceanProviderError):
            provider.fetch_vessels(PR)
    assert len(upstream.requests) == 2
    upstream.now += 16
    assert provider.fetch_vessels(PR)["vessels"] == []
    assert config.CACHE_TTL_S >= 15


def test_own_budget_stops_before_the_upstream_limit_and_recovers():
    upstream = Upstream(collection())
    provider = upstream.provider()
    for i in range(config.AREA_QUERIES_PER_MIN):
        provider.fetch_vessels((-68.5, 17.3, -64.4 + i / 100, 19.2))
    with pytest.raises(RateLimited):
        provider.fetch_vessels((-68.0, 17.3, -64.4, 19.2))
    assert len(upstream.requests) == config.AREA_QUERIES_PER_MIN
    upstream.now += 61
    provider.fetch_vessels((-68.0, 17.3, -64.4, 19.2))


def test_429_backs_off_for_as_long_as_the_upstream_asks():
    upstream = Upstream(http_error(429, Retry_After="120"), collection())
    provider = upstream.provider()
    with pytest.raises(RateLimited):
        provider.fetch_vessels(PR)
    upstream.now += 100
    with pytest.raises(RateLimited):
        provider.fetch_vessels(PR)
    assert len(upstream.requests) == 1
    upstream.now += 21
    provider.fetch_vessels(PR)
    assert len(upstream.requests) == 2


@pytest.mark.parametrize("answer", [
    ({}, b"<html>"), ({"content-encoding": "gzip"}, b"not gzip"), ({}, b"[]"), ({}, b'{"features": 1}'),
    http_error(500), TimeoutError("slow"),
])
def test_unusable_answers_are_provider_errors(answer):
    with pytest.raises(OceanProviderError):
        Upstream(answer).provider().fetch_vessels(PR)


def test_gzip_answers_are_read():
    body = gzip.compress(json.dumps(collection(feature())).encode())
    assert len(Upstream(({"content-encoding": "gzip"}, body)).provider().fetch_vessels(PR)["vessels"]) == 1


def _track(**changes):
    properties = {"mmsi": 338000001, "times": [f"2026-12-29T0{h}:00:00Z" for h in range(4)],
                  "sog": [1, None, 3, 4], "cog": [0, 360, 90, 91], "breaks": [2], **changes.pop("properties", {})}
    return {"type": "Feature", "properties": properties, "attribution": {"udp": DEFAULT_ATTRIBUTION},
            "geometry": {"type": "LineString", "coordinates": [[-66.0, 18.0], [-66.1, 18.1], [181.0, 91.0], [-66.3, 18.3]]},
            **changes}


def test_track_keeps_gaps_and_aligns_values():
    upstream = Upstream(_track())
    track = upstream.provider().fetch_track("338000001", 48)

    assert upstream.requests[0].full_url.endswith("/v1/vessels/338000001/track?from=2027-01-13T08:00:00Z")
    assert [(p["lat"], p["sog_kn"], p["cog_deg"], p["new_leg"]) for p in track["points"]] == [
        (18.0, 1, 0, True), (18.1, None, None, False),
        # The leg started at the dropped position, so the next one starts it.
        (18.3, 4, 91, True),
    ]


def test_track_of_one_position_none_and_unknown_vessel():
    one = _track(geometry={"type": "Point", "coordinates": [-66.0, 18.0]}, properties={"times": ["2026-12-29T00:00:00Z"]})
    assert len(Upstream(one).provider().fetch_track("338000001", 24)["points"]) == 1
    none = _track(geometry=None, properties={"times": []})
    assert Upstream(none).provider().fetch_track("338000001", 24)["points"] == []
    with pytest.raises(VesselNotFound):
        Upstream(http_error(404)).provider().fetch_track("338000001", 24)
    with pytest.raises(OceanProviderError):
        Upstream(_track(properties={"times": []})).provider().fetch_track("338000001", 24)


def test_identity_and_time_normalization_fail_closed():
    assert normalize_mmsi(" 2573104 ") == "002573104"
    for bad in (None, True, "", "0", "1234567890", "33800000x", "٣٣٨", -5, 3.5):
        with pytest.raises(InvalidPosition):
            normalize_mmsi(bad)
    assert normalize_time("2026-12-29T16:00:00-04:00") == "2026-12-29T20:00:00Z"
    for bad in (None, "", "2026-12-29T20:00:00"):
        with pytest.raises(InvalidPosition):
            normalize_time(bad)
