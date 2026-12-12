"""Sight lines on a map's floor: walls block them, and the field of view is 103 degrees."""

import math

import pytest
import sample_maps

from scraper import maps, sight
from scraper.sight import Sight

ROOMS = sample_maps.drawn()
at = sample_maps.at


def test_a_line_passes_through_every_pixel_it_touches_in_order():
    assert list(sight.cells((0.5, 0.5), (4.5, 0.5))) == [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)]
    assert list(sight.cells((2.5, 3.5), (2.5, 0.5))) == [(2, 3), (2, 2), (2, 1), (2, 0)]
    assert list(sight.cells((0.2, 0.5), (2.8, 1.5))) == [(0, 0), (1, 0), (1, 1), (2, 1)]
    assert list(sight.cells((1.5, 1.5), (1.7, 1.2))) == [(1, 1)]


def test_a_line_through_a_corner_takes_in_both_pixels_beside_it():
    assert list(sight.cells((0.5, 0.5), (2.5, 2.5))) == [
        (0, 0),
        (1, 0),
        (0, 1),
        (1, 1),
        (2, 1),
        (1, 2),
        (2, 2),
    ]


def test_a_wall_blocks_a_line_and_a_gap_lets_it_through():
    assert sight.clear_line(ROOMS, at(2, 5), at(13, 5)) is False
    assert sight.clear_line(ROOMS, at(2, 7), at(13, 7)) is True
    assert sight.clear_line(ROOMS, at(2, 1), at(13, 13)) is False
    assert sight.clear_line(ROOMS, at(2, 2), at(6, 10)) is True


def test_a_wall_one_pixel_thick_is_not_slipped_through_on_a_diagonal():
    rows = ["." * 16 for _ in range(16)]
    for i in range(16):
        rows[i] = rows[i][:i] + "#" + rows[i][i + 1 :]
    diagonal = sample_maps.drawn(rows)

    assert sight.clear_line(diagonal, at(12, 3), at(3, 12)) is False


def test_the_ends_of_a_line_may_touch_a_wall():
    assert sight.clear_line(ROOMS, at(7, 5), at(2, 5)) is True
    assert sight.clear_line(ROOMS, at(7, 2), at(9, 2)) is True


def test_a_line_from_off_the_floor_cannot_be_judged():
    rows = ["." * 8 + "#" * 8 for _ in range(16)]
    half = sample_maps.drawn(rows)

    assert sight.clear_line(half, at(15, 3), at(2, 3)) is None
    assert sight.clear_line(half, at(2, 3), (-50_000, -50_000)) is None


def test_off_center_is_the_angle_between_a_view_and_a_target():
    me = (0, 0)
    assert sight.off_center(me, 0, (100, 0)) == 0
    assert sight.off_center(me, math.pi / 2, (100, 0)) == pytest.approx(90)
    assert sight.off_center(me, math.pi, (100, 0)) == pytest.approx(180)
    assert sight.off_center(me, -math.pi / 4, (100, 100)) == pytest.approx(90)
    assert sight.off_center(me, 2 * math.pi + 0.1, (100, 0)) == pytest.approx(math.degrees(0.1))


def test_a_view_from_tracker_gg_points_along_its_angle_in_game_x_and_y():
    # A real kill: the killer looked 2.4597 radians round, and the victim lay in that direction.
    assert sight.off_center((1433, -604), 2.4597383, (-757, 1157)) < 1


@pytest.mark.parametrize(
    ("off", "in_view"), [(0.0, True), (51.5, True), (51.6, False), (180.0, False), (None, None)]
)
def test_in_view_is_within_103_degrees_across(off, in_view):
    assert Sight(clear=True, distance_m=1, off_center=off).in_view is in_view


@pytest.mark.parametrize(
    ("clear", "off", "seen"),
    [
        (True, 10.0, True),
        (False, 10.0, False),
        (True, 90.0, False),
        (None, 90.0, False),
        (False, None, False),
        (None, 10.0, None),
        (True, None, None),
    ],
)
def test_seen_needs_a_clear_line_and_the_target_in_view(clear, off, seen):
    assert Sight(clear=clear, distance_m=1, off_center=off).seen is seen


def test_a_sight_has_the_distance_in_meters_and_how_far_off_center():
    found = sight.sight(ROOMS, at(2, 2), at(2, 12), view=0)

    assert found == Sight(clear=True, distance_m=10.0, off_center=0.0)
    assert found.seen is True
    assert sight.sight(ROOMS, at(2, 2), at(2, 12)).off_center is None


@pytest.mark.parametrize(
    ("a", "b", "clear"),
    [
        ("A Site", "B Site", False),
        ("Mid Top", "Mid Courtyard", True),
        ("Mid Market", "Mid Pizza", True),
        ("Attacker Side Spawn", "Defender Side Spawn", False),
    ],
)
def test_sight_lines_on_ascent(a, b, clear):
    ascent = maps.find("Ascent")
    places = {callout.full_name: (callout.x, callout.y) for callout in ascent.callouts}

    assert sight.clear_line(ascent, places[a], places[b]) is clear


def test_a_line_going_up_the_drawing_and_sideways_passes_through_every_pixel():
    assert list(sight.cells((0.2, 2.7), (2.6, 0.4))) == [(0, 2), (0, 1), (1, 1), (1, 0), (2, 0)]
    assert list(sight.cells((2.6, 2.7), (0.3, 0.4))) == [(2, 2), (1, 2), (1, 1), (0, 1), (0, 0)]


def test_a_line_ending_on_a_pixel_corner_does_not_run_on_past_its_end():
    walked = list(sight.cells((0, 4), (4, 0)))

    assert walked[0] == (0, 4)
    assert all(0 <= column <= 4 and 0 <= row <= 4 for column, row in walked)


@pytest.mark.parametrize(
    ("start", "end"),
    [((10, 22), (24, 8)), ((0, 1000), (1000, 0)), ((3, 0), (0, 3)), ((0.5, 0), (700.5, 700))],
)
def test_a_long_line_ending_on_a_pixel_corner_stays_within_its_ends(start, end):
    walked = list(sight.cells(start, end))
    columns = sorted((math.floor(start[0]), math.floor(end[0])))
    rows = sorted((math.floor(start[1]), math.floor(end[1])))

    assert walked[0] == (math.floor(start[0]), math.floor(start[1]))
    assert all(columns[0] <= c <= columns[1] and rows[0] <= r <= rows[1] for c, r in walked)


def test_a_wall_touching_only_the_corner_a_line_ends_on_blocks_it_neither_way():
    rows = ["." * 16 for _ in range(16)]
    rows[0] = "." * 14 + "#."
    drawn = sample_maps.drawn(rows)

    assert sight.clear_line(drawn, (1500, 100), (100, 1500)) is True
    assert sight.clear_line(drawn, (100, 1500), (1500, 100)) is True


def test_a_line_ending_on_a_pixel_corner_is_not_blocked_by_a_wall_beyond_it():
    rows = ["." * 16 for _ in range(16)]
    for row in range(4):
        rows[row] = "." * 13 + "###"

    assert sight.clear_line(sample_maps.drawn(rows), (1400, 200), (700, 900)) is True


def test_a_thin_wall_right_beside_a_player_still_blocks_the_line():
    assert sight.clear_line(ROOMS, at(7, 5), at(9, 5)) is False
    assert sight.clear_line(ROOMS, at(2, 5), at(9, 5)) is False
    assert sight.clear_line(ROOMS, at(9, 5), at(7, 5)) is False


def test_a_player_standing_in_a_wall_pixel_beside_the_floor_can_see_out():
    assert ROOMS.is_floor(8, 4) is False
    assert sight.clear_line(ROOMS, at(8, 4), at(2, 4)) is True
    assert sight.clear_line(ROOMS, at(2, 4), at(8, 4)) is True


@pytest.mark.parametrize(
    ("column", "clear"), [(5, False), (6, True), (7, True), (8, True), (9, True)]
)
def test_a_player_up_to_three_pixels_inside_a_wall_can_see_out_of_it(column, clear):
    # A wall five pixels thick, columns 5 to 9. From column 6 on, at most three pixels of it
    # are left between the player and the floor beyond.
    thick = sample_maps.drawn(["....." + "#####" + "......"] * 16)

    assert sight.clear_line(thick, at(column, 3), at(12, 3)) is clear
    assert sight.clear_line(thick, at(12, 3), at(column, 3)) is clear


def test_a_wall_across_the_drawing_blocks_a_line_running_down_it():
    rows = ["." * 16 for _ in range(16)]
    rows[8] = "#" * 16
    across = sample_maps.drawn(rows)
    rows[8] = "###." + "#" * 12
    with_gap = sample_maps.drawn(rows)

    assert sight.clear_line(across, at(3, 2), at(3, 13)) is False
    assert sight.clear_line(across, at(3, 13), at(3, 2)) is False
    assert sight.clear_line(with_gap, at(3, 2), at(3, 13)) is True
