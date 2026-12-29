"""API tests for /api/ocean/* with a fake provider. No network; every vessel is made up."""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server.backend import ocean_router  # noqa: E402
from server.backend.main import app  # noqa: E402
from skywatcher.ocean.models import vessel_record  # noqa: E402
from skywatcher.ocean.providers.base import OceanProviderError, RateLimited, VesselNotFound  # noqa: E402

VESSEL = vessel_record(
    {"mmsi": 338000001, "observed_at": "2026-12-29T20:00:00Z", "lat": 18.5, "lon": -66.1, "vessel_name": "SYNTHETIC ONE"},
    source="openwaters", source_tier="T2", mode="last_known",
)
POINT = {"observed_at": "2026-12-29T20:00:00Z", "lat": 18.5, "lon": -66.1, "sog_kn": 1, "cog_deg": 2, "new_leg": True}


class FakeProvider:
    name = "fake"

    def __init__(self, vessels=(VESSEL,), points=(POINT,), truncated=False, error=None):
        self.vessels, self.points, self.truncated, self.error = list(vessels), list(points), truncated, error
        self.calls = []

    def fetch_vessels(self, bbox):
        self.calls.append(list(bbox))
        if self.error:
            raise self.error
        return {"vessels": self.vessels, "attribution": ["Credit A", "Credit B"], "truncated": self.truncated, "rejected": 1}

    def fetch_track(self, mmsi, hours):
        self.calls.append((mmsi, hours))
        if self.error:
            raise self.error
        return {"mmsi": mmsi, "points": self.points, "attribution": ["Credit A"]}


@pytest.fixture
def client_with():
    def make(provider):
        app.dependency_overrides[ocean_router.get_ocean_provider] = lambda: provider
        return TestClient(app)

    yield make
    app.dependency_overrides.pop(ocean_router.get_ocean_provider, None)


def test_status_never_contacts_the_provider(client_with):
    provider = FakeProvider(error=AssertionError("contacted"))
    body = client_with(provider).get("/api/ocean/status").json()

    assert provider.calls == []
    assert body["domain_path"] == "WATER.MARITIME"
    assert body["policy"]["persisted"] is False
    assert body["policy"]["vessel_identity_exported"] is False
    assert "Not for navigation" in body["coverage_note"]


def test_vessels_default_to_puerto_rico_and_carry_every_credit(client_with):
    provider = FakeProvider()
    body = client_with(provider).get("/api/ocean/vessels").json()

    assert provider.calls == [[-68.5, 17.3, -64.4, 19.2]]
    assert (body["status"], body["reason"], body["count"], body["rejected"]) == ("available", None, 1, 1)
    assert body["vessels"] == [VESSEL]
    assert body["source"]["attribution"] == ["Credit A", "Credit B"]


def test_shortened_and_empty_lists_say_so(client_with):
    shortened = client_with(FakeProvider(truncated=True)).get("/api/ocean/vessels").json()
    assert shortened["truncated"] is True and "shortened" in shortened["reason"]
    empty = client_with(FakeProvider(vessels=())).get("/api/ocean/vessels").json()
    assert empty["status"] == "empty" and empty["reason"]


@pytest.mark.parametrize("bbox", ["", "1,2,3", "-68,19,-64,17", "-80,0,-60,20", "-66,18,-66,18", "x,1,2,3"])
def test_bad_or_oversized_areas_are_rejected_before_the_provider(client_with, bbox):
    provider = FakeProvider()
    assert client_with(provider).get("/api/ocean/vessels", params={"bbox": bbox}).status_code == 422
    assert provider.calls == []


@pytest.mark.parametrize("error, words", [
    (OceanProviderError("https://internal.example/secret\nforged"), "could not be reached"),
    (RateLimited("x"), "limit"),
])
def test_upstream_failure_is_in_band_and_leaks_nothing(client_with, caplog, error, words):
    response = client_with(FakeProvider(error=error)).get("/api/ocean/vessels")

    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["vessels"]) == ("upstream_unavailable", [])
    assert words in body["reason"]
    assert "internal.example" not in response.text
    assert all("\n" not in record.getMessage() for record in caplog.records)


def test_track_contract(client_with):
    provider = FakeProvider()
    client = client_with(provider)
    body = client.get("/api/ocean/vessels/2573104/track", params={"hours": 48}).json()

    assert provider.calls == [("002573104", 48)]
    assert (body["status"], body["mmsi"], body["points"]) == ("available", "002573104", [POINT])
    assert client.get("/api/ocean/vessels/notdigits/track").status_code == 422
    assert client.get("/api/ocean/vessels/338000001/track", params={"hours": 169}).status_code == 422
    assert client_with(FakeProvider(points=())).get("/api/ocean/vessels/338000001/track").json()["status"] == "empty"
    missing = client_with(FakeProvider(error=VesselNotFound("x"))).get("/api/ocean/vessels/338000001/track").json()
    assert missing["status"] == "upstream_unavailable" and "no record" in missing["reason"]
