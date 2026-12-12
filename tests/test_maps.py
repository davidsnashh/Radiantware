"""The Spike maps: their size in meters, callouts, and the floor as the minimap draws it."""

import pytest
import sample_maps

from scraper import maps

SPIKE_MAPS = {
    "Abyss",
    "Ascent",
    "Bind",
    "Breeze",
    "Corrode",
    "Fracture",
    "Haven",
    "Icebox",
    "Lotus",
    "Pearl",
    "Split",
    "Summit",
    "Sunset",
}


def test_every_spike_map_is_known_with_its_level():
    known = {game_map.name: game_map for game_map in maps.all_maps()}

    assert set(known) == SPIKE_MAPS
    assert known["Haven"].level == "/Game/Maps/Triad/Triad"
    assert known["Bind"].level == "/Game/Maps/Duality/Duality"
    assert known["Lotus"].sites == "A/B/C Sites"


@pytest.mark.parametrize("name", sorted(SPIKE_MAPS))
def test_a_maps_size_is_given_in_meters(name):
    described = maps.find(name).describe()

    assert described["map"] == name
    across, down = described["size_m"]["across"], described["size_m"]["down"]
    assert 90 < across < 200 and 90 < down < 200
    assert described["minimap_covers_m"]["across"] >= across
    assert 3_000 < described["floor_area_m2"] < 12_000
    assert described["callouts"] == sorted(described["callouts"])


def test_haven_is_measured_from_its_minimap():
    assert maps.find("Haven").describe() | {"callouts": None} == {
        "map": "Haven",
        "sites": "A/B/C Sites",
        "size_m": {"across": 124.6, "down": 111.8},
        "floor_area_m2": 6422,
        "minimap_covers_m": {"across": 133.3, "down": 133.3},
        "callouts": None,
    }


@pytest.mark.parametrize("name", ["Abyss", "Ascent", "Fracture", "Split"])
def test_on_these_maps_every_callout_stands_on_the_drawn_floor(name):
    game_map = maps.find(name)

    assert all(game_map.on_floor(callout.x, callout.y) for callout in game_map.callouts)


def test_game_x_runs_down_the_minimap_and_game_y_across():
    game_map = sample_maps.drawn()

    assert game_map.to_minimap(100, 300) == (300 / 1600, 100 / 1600)
    assert game_map.to_pixel(*sample_maps.at(5, 9)) == (5.5, 9.5)


def test_a_maps_floor_is_read_pixel_by_pixel():
    game_map = sample_maps.drawn()

    assert game_map.is_floor(0, 0)
    assert not game_map.is_floor(8, 4)
    assert game_map.is_floor(8, 7)
    assert not game_map.is_floor(3, 15)
    assert not game_map.is_floor(-1, 0)
    assert not game_map.is_floor(16, 0)
    assert game_map.on_floor(*sample_maps.at(8, 7))
    assert not game_map.on_floor(*sample_maps.at(8, 5))


def test_a_drawn_maps_extent_and_floor_area():
    rows = ["." * 4 + "#" * 12] + ["#" * 16] * 15
    rows[5] = "#" * 10 + ".." + "#" * 4

    described = sample_maps.drawn(rows).describe()

    assert described["size_m"] == {"across": 12.0, "down": 6.0}
    assert described["floor_area_m2"] == 6
    assert described["minimap_covers_m"] == {"across": 16.0, "down": 16.0}


def test_a_map_with_no_floor_says_nothing_is_there():
    described = sample_maps.drawn(["#" * 16] * 16).describe()

    assert (described["size_m"], described["floor_area_m2"]) == (
        {"across": 0.0, "down": 0.0},
        0,
    )


def test_a_place_is_named_after_the_nearest_callout_within_reach():
    game_map = sample_maps.drawn(callouts=(sample_maps.A_MAIN, sample_maps.B_SITE))

    assert game_map.place(*sample_maps.at(3, 3)) == "A Main"
    assert game_map.place(*sample_maps.at(12, 12)) == "B Site"
    assert sample_maps.drawn().place(100, 100) is None


def test_a_place_too_far_from_every_callout_has_no_name():
    game_map = sample_maps.drawn(callouts=(sample_maps.A_MAIN,))
    far = maps.CALLOUT_REACH_M * maps.CM_PER_METER + 500

    assert game_map.place(sample_maps.A_MAIN.x + far, sample_maps.A_MAIN.y) is None


def test_a_callout_is_named_with_its_region():
    assert maps.Callout("Main", "A", 0, 0, 0).full_name == "A Main"
    assert maps.Callout("Spawn", "Attacker Side", 0, 0, 0).full_name == "Attacker Side Spawn"
    assert maps.Callout("Courtyard", "", 0, 0, 0).full_name == "Courtyard"


@pytest.mark.parametrize(
    "asked", ["Haven", "haven", " HAVEN ", "/Game/Maps/Triad/Triad", "/game/maps/triad/triad"]
)
def test_a_map_is_found_by_its_name_or_its_level(asked):
    assert maps.find(asked).name == "Haven"


@pytest.mark.parametrize("asked", [None, "", "Narnia", "/Game/Maps/Nowhere/Nowhere"])
def test_a_map_not_known_here_is_not_found(asked):
    assert maps.find(asked) is None


@pytest.mark.parametrize(
    ("meters", "named"), [(20, "A Main"), (25, "A Main"), (25.1, None), (30, None)]
)
def test_a_place_is_named_within_twenty_five_meters_of_a_callout(meters, named):
    game_map = sample_maps.drawn(callouts=(maps.Callout("Main", "A", 0, 0, 0),))

    assert game_map.place(meters * maps.CM_PER_METER, 0) == named


def test_a_place_takes_the_nearest_callout_by_straight_line_distance():
    game_map = sample_maps.drawn(
        callouts=(maps.Callout("Main", "A", 0, 0, 0), maps.Callout("Site", "B", 100, 1500, 0))
    )

    # B Site is nearer along x, but 15 meters away; A Main is 1.5 meters away.
    assert game_map.place(150, 0) == "A Main"
