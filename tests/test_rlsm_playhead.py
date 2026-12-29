import pytest
from PIL import Image

from fr24.rlsm_playhead import (
    NO_PANEL_READING,
    PANEL_AT_VIEWPORT,
    PANEL_NOT_AT_VIEWPORT,
    bind_panel,
    parse_panel_text,
    read_screen_state,
)
from tests.scene_sweep_fixtures import PANEL_TEXT, PANEL_TOP, frame, ground


@pytest.fixture(scope="module")
def panned():
    return read_screen_state(frame())


@pytest.fixture(scope="module")
def with_icon():
    return read_screen_state(frame(icon=True))


def test_map_bottom_is_measured_not_assumed(panned):
    assert panned.profile == "FR24_PANEL"
    assert abs(panned.viewport[3] - PANEL_TOP) <= 2
    assert not panned.in_map(500, PANEL_TOP + 20)
    assert not panned.in_map(600, 200)  # under the logo


def test_panel_readings_do_not_attach_when_the_map_was_panned_away(panned):
    assert panned.has_track and panned.icon is None
    bound = bind_panel(panned, PANEL_TEXT)
    assert bound["status"] == PANEL_NOT_AT_VIEWPORT
    assert bound["applies_to_visible_ground"] is False
    assert bound["reading"]["barometric_altitude_ft"] == "1,550"


def test_panel_readings_attach_when_the_icon_is_on_the_visible_track(with_icon):
    x0, y0, x1, y1 = with_icon.icon
    assert x0 <= 343 <= x1 and y0 <= 562 <= y1
    assert with_icon.icon_method == "ICON_ON_TRACK"
    assert bind_panel(with_icon, PANEL_TEXT)["status"] == PANEL_AT_VIEWPORT


def test_a_map_pin_is_not_an_aircraft_and_no_track_means_none():
    state = read_screen_state(frame(track=False))
    assert state.icon is None and not state.has_track


def test_missing_panel_text_is_reported(with_icon):
    for text in (None, "", "no readable values"):
        assert bind_panel(with_icon, text)["status"] == NO_PANEL_READING


def test_panel_text_parses_without_the_divider():
    reading = parse_panel_text(PANEL_TEXT.replace(" | ", " "))
    assert reading["playback_date"] == "Wed, Jan 7, 2026"
    assert reading["playback_time"] == "10:03 AM"
    assert reading["registration"] == "N12345"


def test_a_plain_tile_is_all_map():
    state = read_screen_state(ground((600, 500)))
    assert state.profile == "PLAIN_IMAGE"
    assert state.viewport == (0, 0, 600, 500) and not state.occlusions


@pytest.mark.parametrize("size", [(1, 1), (3, 40), (40, 3)])
def test_tiny_images_do_not_crash(size):
    assert read_screen_state(Image.new("RGB", size)).icon is None
