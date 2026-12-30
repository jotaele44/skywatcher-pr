"""Playback reads of the recorder's database (adsb/recording.py)."""

from __future__ import annotations

from adsb import recording
from adsb.models import StateVector
from adsb.sink import RecorderSink

T0 = 1_793_700_000
PR = [-68.0, 17.5, -65.0, 19.0]


def _state(hex_id: str, t: int, **over) -> StateVector:
    base = dict(
        icao24=hex_id, callsign=None, origin_country="", time_position=t, last_contact=t, longitude=-66.4,
        latitude=18.2, baro_altitude=3000.0, on_ground=False, velocity=100.0, true_track=10.0, vertical_rate=None,
        geo_altitude=None, squawk=None, position_source=0,
    )
    return StateVector(**{**base, **over})


def _database(tmp_path, states, stretches=((T0, T0 + 600),)):
    path = tmp_path / "r.db"
    for first, last in stretches:
        sink = RecorderSink(path)
        sink.open()
        for t in range(first, last + 1, 60):
            sink.note_state("recorder", True, t)
        sink.close()
    sink = RecorderSink(path)
    sink.write(states, T0)
    sink.close()
    return path


def _hexes(frame):
    return sorted(row[0] for row in frame["aircraft"])


def test_first_frame_holds_everyone_still_there(tmp_path):
    path = _database(tmp_path, [
        _state("aaaaaa", T0 + 280),
        _state("bbbbbb", T0 + 100),  # last heard 200 s before: gone
        _state("cccccc", T0 - 500, on_ground=True),  # parked: stored every 15 minutes
        _state("dddddd", T0 - 500, on_ground=True), _state("dddddd", T0 + 50),  # took off and left
        _state("eeeeee", T0 + 300, longitude=-60.0),  # outside the view
        _state("ffffff", T0 + 315),
    ])
    answer = recording.frames(path, PR, T0 + 300, T0 + 330)
    assert _hexes(answer["frames"][0]) == ["aaaaaa", "cccccc"]
    assert [len(frame["aircraft"]) for frame in answer["frames"]] == [2, 0, 1, 0]
    assert answer["frames"][2]["t"] == T0 + 320


def test_a_large_window_is_thinned_without_losing_an_aircraft(tmp_path, monkeypatch):
    monkeypatch.setattr(recording, "MAX_ROWS", 20)
    states = [_state("aaaaaa", T0 + i) for i in range(1, 100)] + [_state("bbbbbb", T0 + 7)]
    answer = recording.frames(_database(tmp_path, states), PR, T0, T0 + 120)
    assert answer["positions"] == 100 and answer["one_in"] == 5
    assert {row[0] for frame in answer["frames"] for row in frame["aircraft"]} == {"aaaaaa", "bbbbbb"}


def test_stretches_join_a_quick_restart_but_keep_a_real_gap(tmp_path):
    path = _database(tmp_path, [], stretches=((T0, T0 + 300), (T0 + 420, T0 + 600), (T0 + 3000, T0 + 3300)))
    assert recording.stretches(path, T0, T0 + 4000) == [(T0, T0 + 600), (T0 + 3000, T0 + 3300)]
    assert recording.stretches(path, T0 + 700, T0 + 2000) == []


def test_no_database_means_nothing_recorded(tmp_path):
    missing = tmp_path / "none.db"
    assert recording.stretches(missing, T0, T0 + 10) == []
    assert recording.frames(missing, PR, T0, T0 + 10)["positions"] == 0
    assert not missing.exists()
