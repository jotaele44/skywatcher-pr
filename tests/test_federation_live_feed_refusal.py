"""Rows from the live feeds never leave in a federation package: their terms forbid it."""

import pytest

from adsb.providers import available_providers
from scripts import federation_export as fe

NOW = "2026-12-29T00:00:00Z"
SOURCE = {"source_id": "src-1", "source_type": "adsb", "source_path": "receiver.csv", "retrieved_at": NOW, "provenance_status": "operator_capture"}
OBS = {"observation_id": "o1", "source_id": "src-1", "source_type": "adsb", "event_datetime": NOW, "lat": "18.4", "lon": "-66.0"}


def test_a_package_without_live_feed_rows_is_exported():
    assert fe.build_streams([OBS], [SOURCE], NOW)["observations"]


@pytest.mark.parametrize("provider", [*available_providers(), "adsb.fi", "adsb.lol"])
def test_every_live_provider_is_refused(provider):
    with pytest.raises(fe.LiveFeedExportError):
        fe.build_streams([{**OBS, "provider": provider}], [SOURCE], NOW)
    with pytest.raises(fe.LiveFeedExportError):
        fe.build_streams([OBS], [{**SOURCE, "source_path": f"data/{provider}/x.json"}], NOW)


def test_the_recorder_table_is_refused_as_a_source():
    with pytest.raises(fe.LiveFeedExportError):
        fe.build_streams([OBS], [{**SOURCE, "source_path": "data/skywatcher.db#adsb_state_vectors"}], NOW)
