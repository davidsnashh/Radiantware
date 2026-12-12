"""Sight lines at each kill of a match, from tracker.gg's positions and view directions."""

import math

import pytest
import sample_maps
import sample_replays as sample

from models import Kill, MatchDetails, MatchPlayer, Round, Spot
from scraper import maps, parsers, sightlines

ROOMS = sample_maps.drawn()
at = sample_maps.at
TEAMS = {"Ace": "Red", "Dee": "Red", "Bee": "Blue", "Cee": "Blue"}


def looking(source, target):
    return math.atan2(target[1] - source[1], target[0] - source[0])


def spot(name, where, toward=None):
    return Spot(
        riot_id=name, x=where[0], y=where[1], view=looking(where, toward) if toward else None
    )


def kill(killer_at, victim_at, *others, victim_toward=None, killer="Ace", victim="Bee", **extra):
    return Kill(
        time=10.0,
        killer=killer,
        victim=victim,
        victim_pos=list(victim_at),
        spots=[
            spot(killer, killer_at, victim_at),
            spot(victim, victim_at, victim_toward),
            *others,
        ],
        **extra,
    )


def test_a_kill_in_the_open_has_no_wall_and_says_whether_the_victim_faced_the_killer():
    row = sightlines.kill_sight(
        kill(at(2, 2), at(2, 12), victim_toward=at(2, 2)), ROOMS, TEAMS, walls=True
    )

    assert row == {
        "killer": "Ace",
        "victim": "Bee",
        "distance_m": 10.0,
        "killer_place": None,
        "victim_place": None,
        "wall_between": False,
        "victim_off_center": 0.0,
        "victim_faced_killer": True,
        "teammates_watching_killer": [],
        "teammates_with_line_on_killer": [],
    }


def test_a_kill_through_a_wall_is_marked():
    row = sightlines.kill_sight(kill(at(2, 5), at(13, 5)), ROOMS, TEAMS, walls=True)

    assert row["wall_between"] is True
    assert "victim_faced_killer" not in row


def test_the_victims_teammates_with_a_line_on_the_killer_are_named():
    watching = spot("Cee", at(6, 2), at(2, 2))
    looking_away = spot("Dee", at(2, 9), at(2, 15))
    behind_wall = spot("Cee2", at(13, 5), at(2, 2))
    teams = {**TEAMS, "Cee2": "Blue", "Dee": "Blue"}

    row = sightlines.kill_sight(
        kill(at(2, 2), at(4, 4), watching, looking_away, behind_wall), ROOMS, teams, walls=True
    )

    assert row["teammates_watching_killer"] == ["Cee"]
    assert row["teammates_with_line_on_killer"] == ["Dee"]


def test_without_walls_only_distance_places_and_facing_are_given():
    row = sightlines.kill_sight(
        kill(at(2, 5), at(13, 5), victim_toward=at(2, 5)), ROOMS, TEAMS, walls=False
    )

    assert "wall_between" not in row
    assert "teammates_watching_killer" not in row
    assert row["victim_faced_killer"] is True


def test_the_victims_own_spot_stands_in_for_where_they_fell():
    found = kill(at(2, 2), at(2, 12), victim_toward=at(2, 2))
    found.victim_pos = None

    assert sightlines.kill_sight(found, ROOMS, TEAMS, walls=True)["distance_m"] == 10.0


@pytest.mark.parametrize(
    "broken",
    [
        Kill(time=1.0, killer="Ace", victim="Bee"),
        Kill(time=1.0, killer="Ace", victim="Ace", spots=[Spot(riot_id="Ace", x=0, y=0)]),
        Kill(time=1.0, killer="Ace", victim=None, spots=[Spot(riot_id="Ace", x=0, y=0)]),
        Kill(time=1.0, killer="Ace", victim="Bee", spots=[Spot(riot_id="Ace", x=0, y=0)]),
        Kill(time=1.0, killer=None, victim="Bee", victim_pos=[0, 0]),
    ],
)
def test_a_kill_without_both_positions_or_with_no_other_player_is_left_out(broken):
    assert sightlines.kill_sight(broken, ROOMS, TEAMS, walls=True) is None


def board(*kills, map_name="Haven"):
    return MatchDetails(
        match_id=sample.MATCH_ID,
        map=map_name,
        players=[MatchPlayer(riot_id=name, team=team) for name, team in TEAMS.items()],
        round_log=[Round(round=number, kills=[found]) for number, found in enumerate(kills, 1)],
    )


def test_a_match_on_a_map_without_a_drawing_has_no_sight_lines():
    with pytest.raises(sightlines.NoSightLines, match="no floor drawing"):
        sightlines.match_sight_lines(board(kill(at(2, 2), at(2, 12)), map_name="Gauntlet"))


def test_a_scoreboard_saved_without_positions_says_how_to_get_them():
    without = board(Kill(time=1.0, killer="Ace", victim="Bee"))

    with pytest.raises(sightlines.NoSightLines, match="force_refresh=true"):
        sightlines.match_sight_lines(without)


def test_a_whole_match_has_each_kill_and_each_players_totals():
    found = sightlines.match_sight_lines(sample.scoreboard())

    assert (found["map"], found["walls_judged"], found["positions_on_floor"]) == (
        "Haven",
        True,
        1.0,
    )
    assert [(row["round"], row["killer"], row["victim"]) for row in found["kills"]] == [
        (1, sample.ACE, sample.BEE),
        (1, sample.CEE, sample.ACE),
    ]
    first = found["kills"][0]
    assert first["teammates_watching_killer"] == [sample.CEE]
    assert (first["killer_place"], first["victim_place"]) == ("Mid Courtyard", "B Site")
    players = {row["riot_id"]: row for row in found["players"]}
    assert players[sample.BEE] == {
        "riot_id": sample.BEE,
        "team": "Blue",
        "deaths": 1,
        "deaths_facing_away": 1,
        "deaths_with_teammate_watching": 1,
        "deaths_at": {"B Site": 1},
    }
    assert players[sample.ACE]["average_kill_distance_m"] == 25.2


def test_the_kills_listed_can_be_narrowed_while_the_totals_cover_the_match():
    every = sample.scoreboard()

    one_player = sightlines.match_sight_lines(every, focus=sample.CEE)
    no_round = sightlines.match_sight_lines(every, rounds=[2])

    assert [row["killer"] for row in one_player["kills"]] == [sample.CEE]
    assert no_round["kills"] == []
    assert one_player["players"] == no_round["players"]


def test_positions_that_do_not_line_up_with_the_drawing_turn_the_walls_off():
    far = (-60_000, 60_000)
    off_map = board(kill(far, (far[0] + 500, far[1]), victim_toward=far))

    found = sightlines.match_sight_lines(off_map)

    assert found["walls_judged"] is False
    assert found["positions_on_floor"] == 0.0
    assert sightlines.NO_WALLS in found["how"]
    assert "wall_between" not in found["kills"][0]


def test_tracker_gg_kills_keep_every_players_spot_and_view():
    event = {
        "attributes": {
            "platformUserIdentifier": "Ace",
            "opponentPlatformUserIdentifier": "Bee",
        },
        "metadata": {
            "roundTime": 15_000,
            "opponentLocation": {"x": -757, "y": 1157},
            "playerLocations": [
                {
                    "platformUserIdentifier": "Ace",
                    "location": {"x": 1433, "y": -604},
                    "viewRadians": 2.4597383,
                },
                {"platformUserIdentifier": "Cee", "location": {"x": 10, "y": 20}},
                {"platformUserIdentifier": "Odd", "location": {"x": "far", "y": 1}},
                {"location": {"x": 1, "y": 1}},
                "not a spot",
            ],
        },
    }

    found = parsers._kill(event, sample.json.loads("{}") or {})

    assert found.victim_pos == [-757, 1157]
    assert found.spots == [
        Spot(riot_id="Ace", x=1433, y=-604, view=2.4597),
        Spot(riot_id="Cee", x=10, y=20, view=None),
    ]


def turned(source, target, degrees):
    """A view from source that is the given number of degrees away from target."""
    return looking(source, target) + math.radians(degrees)


@pytest.mark.parametrize(("degrees", "faced"), [(45, True), (51, True), (52, False), (60, False)])
def test_a_victim_faced_the_killer_within_half_of_103_degrees(degrees, faced):
    victim = Spot(riot_id="Bee", x=at(2, 12)[0], y=at(2, 12)[1])
    victim.view = turned(at(2, 12), at(2, 2), degrees)
    found = kill(at(2, 2), at(2, 12))
    found.spots[1] = victim

    row = sightlines.kill_sight(found, ROOMS, TEAMS, walls=True)

    assert row["victim_faced_killer"] is faced
    assert row["victim_off_center"] == pytest.approx(degrees, abs=0.1)


def test_a_teammate_off_the_drawn_floor_is_in_neither_list():
    far = spot("Cee", (-60_000, 60_000), at(2, 2))

    row = sightlines.kill_sight(kill(at(2, 2), at(4, 4), far), ROOMS, TEAMS, walls=True)

    assert (row["teammates_watching_killer"], row["teammates_with_line_on_killer"]) == ([], [])


def test_a_teammate_whose_view_is_not_known_is_in_neither_list():
    unknown = spot("Cee", at(6, 2))

    row = sightlines.kill_sight(kill(at(2, 2), at(4, 4), unknown), ROOMS, TEAMS, walls=True)

    assert (row["teammates_watching_killer"], row["teammates_with_line_on_killer"]) == ([], [])


def test_a_teammate_looking_at_the_victim_with_the_killer_behind_only_has_a_line():
    between = spot("Cee", at(2, 7), at(2, 12))

    row = sightlines.kill_sight(kill(at(2, 2), at(2, 12), between), ROOMS, TEAMS, walls=True)

    assert row["teammates_watching_killer"] == []
    assert row["teammates_with_line_on_killer"] == ["Cee"]


def test_floor_share_counts_a_position_in_a_wall_pixel_beside_the_floor():
    in_wall = Spot(riot_id="Ace", x=at(8, 4)[0], y=at(8, 4)[1])
    on_floor = Spot(riot_id="Bee", x=at(2, 2)[0], y=at(2, 2)[1])
    deep = sample_maps.drawn(["...." + "#" * 9 + "..."] * 16)
    in_the_middle = Spot(riot_id="Cee", x=at(8, 3)[0], y=at(8, 3)[1])

    assert sightlines.floor_share(ROOMS, [in_wall, on_floor]) == 1.0
    assert sightlines.floor_share(deep, [in_the_middle, on_floor]) == 0.5
    assert sightlines.floor_share(ROOMS, []) is None


def far_spot(name):
    return Spot(riot_id=name, x=-60_000, y=60_000)


def test_walls_are_judged_from_nine_in_ten_positions_on_the_floor(monkeypatch):
    monkeypatch.setattr(sightlines.maps, "find", lambda name: ROOMS)
    three_of_four = kill(at(2, 2), at(2, 12), spot("Cee", at(6, 2)), far_spot("Dee"))
    others = [spot(f"P{n}", at(1 + n % 7, 13)) for n in range(17)]
    nineteen_of_twenty = kill(at(2, 2), at(2, 12), *others, far_spot("Dee"))

    low = sightlines.match_sight_lines(board(three_of_four))
    high = sightlines.match_sight_lines(board(nineteen_of_twenty))

    assert (low["positions_on_floor"], low["walls_judged"]) == (0.75, False)
    assert (high["positions_on_floor"], high["walls_judged"]) == (0.95, True)
    assert "wall_between" not in low["kills"][0]
    assert high["kills"][0]["wall_between"] is False


def test_the_kills_listed_for_a_player_include_the_ones_they_died_to():
    every = sample.scoreboard()

    died = sightlines.match_sight_lines(every, focus=sample.BEE)
    both = sightlines.match_sight_lines(every, focus=sample.ACE)

    assert [(row["killer"], row["victim"]) for row in died["kills"]] == [(sample.ACE, sample.BEE)]
    assert [(row["killer"], row["victim"]) for row in both["kills"]] == [
        (sample.ACE, sample.BEE),
        (sample.CEE, sample.ACE),
    ]


def test_a_killers_totals_count_facing_victims_walls_and_distance(monkeypatch):
    monkeypatch.setattr(sightlines.maps, "find", lambda name: ROOMS)
    teams = {**TEAMS, "Eve": "Blue"}
    facing_him = kill(at(2, 2), at(2, 12), victim_toward=at(2, 2))
    # These two victims look straight away from the killer.
    through_wall = kill(at(2, 5), at(13, 5), victim="Cee", victim_toward=at(15, 5))
    looking_away = kill(at(2, 2), at(4, 4), victim="Eve", victim_toward=at(6, 6))
    match = MatchDetails(
        match_id=sample.MATCH_ID,
        map="Drawn",
        players=[MatchPlayer(riot_id=name, team=team) for name, team in teams.items()],
        round_log=[Round(round=1, kills=[facing_him, through_wall, looking_away])],
    )

    players = {row["riot_id"]: row for row in sightlines.match_sight_lines(match)["players"]}

    assert players["Ace"] == {
        "riot_id": "Ace",
        "team": "Red",
        "kills": 3,
        "kills_on_facing": 1,
        "kills_on_facing_away": 2,
        "kills_through_walls": 1,
        "average_kill_distance_m": 7.9,
    }
    assert players["Bee"] == {
        "riot_id": "Bee",
        "team": "Blue",
        "deaths": 1,
        "deaths_facing_killer": 1,
    }
    assert all("deaths_with_teammate_watching" not in row for row in players.values())


def test_a_team_kill_is_marked_and_counts_only_as_a_death(monkeypatch):
    monkeypatch.setattr(sightlines.maps, "find", lambda name: ROOMS)
    team_kill = kill(at(2, 2), at(2, 12), killer="Dee", victim="Ace", victim_toward=at(2, 2))

    found = sightlines.match_sight_lines(board(team_kill))

    assert found["kills"][0]["team_kill"] is True
    assert found["players"] == [{"riot_id": "Ace", "team": "Red", "deaths": 1}]


def test_a_kill_between_sides_is_not_marked_as_a_team_kill():
    row = sightlines.kill_sight(kill(at(2, 2), at(2, 12)), ROOMS, TEAMS, walls=True)

    assert "team_kill" not in row


def test_where_a_player_killed_from_and_died_lists_up_to_three_places(monkeypatch):
    mid = maps.Callout("Courtyard", "Mid", *at(13, 2), 0)
    named = sample_maps.drawn(callouts=(sample_maps.A_MAIN, sample_maps.B_SITE, mid))
    monkeypatch.setattr(sightlines.maps, "find", lambda name: named)
    kills = [
        kill(at(2, 2), at(2, 3), victim_toward=at(2, 2)),
        kill(at(13, 13), at(13, 12), victim_toward=at(13, 13)),
        kill(at(13, 2), at(13, 3), victim_toward=at(13, 2)),
    ]

    players = {
        row["riot_id"]: row for row in sightlines.match_sight_lines(board(*kills))["players"]
    }

    places = {"A Main": 1, "B Site": 1, "Mid Courtyard": 1}
    assert players["Ace"]["kills_from"] == places
    assert players["Bee"]["deaths_at"] == places
