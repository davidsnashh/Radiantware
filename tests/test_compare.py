"""Ranking players by a weighted score, with the working shown."""

import asyncio
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from random import Random

import pytest
from mcp.server.mcpserver.exceptions import ToolError

import analysis
import server
from cache import SQLiteCache
from models import GameAct, GameData, PlayerProfile, Season, StatsBundle
from scraper import BadRequestError, PlayerNotFoundError, PrivateProfileError, UpstreamError

DAY = 86400
BRIM = (
    "Brim Stone#TST",
    {"acs": 250.0, "kd": 1.2, "kast": 74.0, "adr": 160.0, "win_rate": 55.0, "matches": 42},
)
JETT = (
    "Jett Lag#0001",
    {"acs": 200.0, "kd": 1.5, "kast": 70.0, "adr": 140.0, "win_rate": 50.0, "matches": 37},
)
SAGE = (
    "Sage Advice#HEAL",
    {"acs": 150.0, "kd": 0.9, "kast": 80.0, "adr": 110.0, "win_rate": 60.0, "matches": 4},
)
CURRENT, EARLIER = "act-5", "act-4"


def ranked(result):
    return [row["riot_id"] for row in result["ranking"]]


def test_the_default_weights_are_used_and_shown_when_none_are_given():
    result = analysis.compare_players([BRIM, JETT])

    assert result["weights"] == {"acs": 0.3, "kd": 0.25, "kast": 0.2, "adr": 0.15, "win_rate": 0.1}
    assert result["default_weights"] is True
    assert result["weights_given"] == analysis.DEFAULT_WEIGHTS
    assert "100 points" in result["method"]


def test_given_weights_are_scaled_to_add_up_to_one():
    result = analysis.compare_players([BRIM, JETT], {"acs": 3, "kd": 1})

    assert result["weights"] == {"acs": 0.75, "kd": 0.25}
    assert result["default_weights"] is False
    assert result["weights_given"] == {"acs": 3, "kd": 1}


@pytest.mark.parametrize(
    ("spelling", "stat"),
    [
        ("ACS", "acs"),
        ("K/D", "kd"),
        ("KDA", "kda"),
        ("Win rate", "win_rate"),
        ("winrate", "win_rate"),
        ("HS%", "hs_pct"),
        ("KAST%", "kast"),
        ("Round win rate", "round_win_rate"),
        (" adr ", "adr"),
        ("Win%", "win_rate"),
        ("WR", "win_rate"),
        ("Headshot %", "hs_pct"),
        ("Round Win%", "round_win_rate"),
        ("K/D ratio", "kd"),
        ("K/D/A ratio", "kda"),
        ("Econ", "econ_rating"),
        ("Entry success", "entry_success_rate"),
        ("tracker score", "tracker_score"),
    ],
)
def test_a_stat_can_be_weighed_under_the_name_players_use(spelling, stat):
    assert analysis.stat_name(spelling) == stat
    assert analysis.parse_weights({spelling: 2}) == {stat: 1.0}


def test_a_stat_given_two_weights_is_refused():
    with pytest.raises(ValueError, match="kd is given two weights, as kd and K/D"):
        analysis.compare_players([BRIM, JETT], {"kd": 1, "K/D": 2})


def test_the_best_value_is_worth_100_points_and_the_rest_a_share_of_it():
    result = analysis.compare_players([BRIM, JETT, SAGE], {"acs": 1})
    points = {row["riot_id"]: row["breakdown"]["acs"]["points"] for row in result["ranking"]}

    assert result["best_values"] == {"acs": 250.0}
    assert points == {BRIM[0]: 100.0, JETT[0]: 80.0, SAGE[0]: 60.0}


def test_a_score_is_the_sum_of_weight_times_points():
    brim = analysis.compare_players([BRIM, JETT], {"acs": 0.5, "kd": 0.5})["ranking"][0]

    assert brim["riot_id"] == BRIM[0]
    assert brim["breakdown"] == {
        "acs": {"value": 250.0, "points": 100.0, "weight": 0.5, "contribution": 50.0},
        "kd": {"value": 1.2, "points": 80.0, "weight": 0.5, "contribution": 40.0},
    }
    assert brim["score"] == 90.0


def some_comparisons(count=300):
    """Comparisons of made-up players on awkward weights, the same ones on every run."""
    random = Random(26)
    for _ in range(count):
        stats = random.sample(analysis.COMPARABLE, random.randint(1, len(analysis.COMPARABLE)))
        weights = {stat: random.choice([1, 2, 1 / 3, 0.07, 5.5]) for stat in stats}
        players = [
            (f"Player {number}#TST", {stat: round(random.uniform(0.1, 300), 2) for stat in stats})
            for number in range(random.randint(2, 6))
        ]
        yield analysis.compare_players(players, weights)


def on_paper(*factors):
    """A product worked out exactly and rounded to two decimals with a half going up."""
    product = Decimal(1)
    for factor in factors:
        product *= Decimal(str(factor))
    return float(product.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def test_the_numbers_shown_give_every_contribution_and_score():
    for result in some_comparisons():
        for row in result["ranking"]:
            parts = row["breakdown"].values()
            for part in parts:
                assert on_paper(part["weight"], part["points"]) == part["contribution"]
            assert round(sum(part["contribution"] for part in parts), 2) == row["score"]


def test_a_half_is_rounded_up_the_way_it_is_done_by_hand():
    # 80.13 points at half weight is 40.065, which a float multiplication puts just below.
    players = [("One#TST", {"acs": 100.0, "kd": 1.0}), ("Two#TST", {"acs": 80.13, "kd": 1.0})]
    two = analysis.compare_players(players, {"acs": 1, "kd": 1})["ranking"][1]

    assert two["breakdown"]["acs"] == {
        "value": 80.13,
        "points": 80.13,
        "weight": 0.5,
        "contribution": 40.07,
    }
    assert two["score"] == 90.07


def test_the_weights_shown_always_add_up_to_one():
    for result in some_comparisons():
        assert round(sum(result["weights"].values()), 4) == 1


def test_rounded_thirds_still_add_up_to_one():
    result = analysis.compare_players([BRIM, JETT], {"acs": 1, "kd": 1, "kast": 1})

    assert result["weights"] == {"acs": 0.3334, "kd": 0.3333, "kast": 0.3333}


def test_nobody_is_ranked_above_a_player_with_a_higher_score():
    for result in some_comparisons():
        scores = [row["score"] for row in result["ranking"]]
        assert scores == sorted(scores, reverse=True)


def test_players_are_ranked_best_first_with_their_matches():
    result = analysis.compare_players([SAGE, JETT, BRIM])

    assert ranked(result) == [BRIM[0], JETT[0], SAGE[0]]
    assert [row["rank"] for row in result["ranking"]] == [1, 2, 3]
    assert [row["matches"] for row in result["ranking"]] == [42, 37, 4]


def test_the_weights_decide_who_comes_first():
    by_score = analysis.compare_players([BRIM, JETT], {"acs": 1})
    by_duels = analysis.compare_players([BRIM, JETT], {"kd": 1})

    assert ranked(by_score) == [BRIM[0], JETT[0]]
    assert ranked(by_duels) == [JETT[0], BRIM[0]]


def test_the_lead_over_the_next_player_is_split_by_stat():
    first, last = analysis.compare_players([BRIM, JETT], {"acs": 0.5, "kd": 0.5})["ranking"]

    # Brim: 50 + 40. Jett: 40 + 50.
    assert first["ahead_of_next"] == {"by": 0.0, "from": {"acs": 10.0, "kd": -10.0}}
    assert "ahead_of_next" not in last


def test_the_split_of_a_lead_adds_up_to_the_lead():
    for result in some_comparisons():
        for row in result["ranking"][:-1]:
            lead = row["ahead_of_next"]
            assert round(sum(lead["from"].values()), 2) == lead["by"]


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_players_with_the_same_score_keep_the_order_they_came_in(order):
    twins = [(f"Twin {number}#TST", dict(BRIM[1])) for number in order]

    assert ranked(analysis.compare_players(twins)) == [name for name, _ in twins]


def test_a_stat_one_player_lacks_is_left_out_for_everyone():
    unranked = ("Omen Clature#SHDW", {"acs": 210.0, "kd": 1.0, "matches": 9})
    result = analysis.compare_players([BRIM, unranked], {"acs": 1, "kd": 1, "kast": 2})

    assert result["left_out"] == {"kast": "no value for Omen Clature#SHDW"}
    assert result["weights"] == {"acs": 0.5, "kd": 0.5}
    assert all(set(row["breakdown"]) == {"acs", "kd"} for row in result["ranking"])


def test_nothing_is_left_out_when_everyone_has_every_stat():
    assert "left_out" not in analysis.compare_players([BRIM, JETT])


def test_no_stat_in_common_cannot_be_compared():
    with pytest.raises(ValueError, match="nothing to compare"):
        analysis.compare_players([BRIM, ("Empty#TST", {"matches": 3})])


def test_without_a_stat_in_common_the_error_says_who_lacks_what():
    players = [("One#TST", {"acs": 200.0}), ("Two#TST", {"kd": 1.1})]

    with pytest.raises(ValueError, match=r"acs: no value for Two#TST; kd: no value for One#TST"):
        analysis.compare_players(players, {"acs": 1, "kd": 1})


def test_a_stat_where_nobody_scored_gives_no_points():
    idle = [("One#TST", {"acs": 0, "kd": 1.0}), ("Two#TST", {"acs": 0, "kd": 0.5})]
    result = analysis.compare_players(idle, {"acs": 1, "kd": 1})

    assert [row["breakdown"]["acs"]["points"] for row in result["ranking"]] == [0.0, 0.0]
    assert ranked(result) == ["One#TST", "Two#TST"]


def test_a_stat_with_no_weight_is_ignored():
    result = analysis.compare_players([BRIM, JETT], {"acs": 1, "kd": 0})

    assert result["weights"] == {"acs": 1.0}
    assert result["weights_given"] == {"acs": 1, "kd": 0}


@pytest.mark.parametrize(
    ("weights", "complaint"),
    [
        ({"rizz": 1}, "Cannot weigh rizz"),
        ({"acs": -1}, "must not be negative"),
        ({"acs": "a lot"}, "has to be a number"),
        ({"acs": True}, "has to be a number"),
        ({"acs": float("inf")}, "finite"),
        ({"acs": float("nan")}, "finite"),
        ({"acs": 1e308, "kd": 1e308}, "too large"),
        ({"acs": 0.00001, "kd": 1}, "too small"),
        ({"acs": 0, "kd": 0}, "above zero"),
        ({}, "above zero"),
    ],
)
def test_weights_that_make_no_sense_are_refused(weights, complaint):
    with pytest.raises(ValueError, match=complaint):
        analysis.compare_players([BRIM, JETT], weights)


def test_an_unknown_stat_is_answered_with_the_ones_that_can_be_used():
    with pytest.raises(ValueError, match="acs, adr, kd, kda, kast, hs_pct, win_rate"):
        analysis.compare_players([BRIM, JETT], {"clutch_factor": 1})


def test_one_player_is_not_a_comparison():
    with pytest.raises(ValueError, match="at least two"):
        analysis.compare_players([BRIM])


def test_points_are_rounded_half_up_the_way_it_is_done_by_hand():
    players = [("One#TST", {"acs": 100.0}), ("Two#TST", {"acs": 80.125})]

    two = analysis.compare_players(players, {"acs": 1})["ranking"][1]

    assert two["breakdown"]["acs"]["points"] == 80.13


@pytest.mark.parametrize("odd", [-1.0, float("inf"), float("nan"), 10**400, None, "250", True])
def test_a_stat_value_that_is_not_an_amount_is_left_out(odd):
    strange = ("Odd One#TST", {**JETT[1], "acs": odd})

    result = analysis.compare_players([BRIM, strange])

    assert result["left_out"] == {"acs": "no value for Odd One#TST"}


def test_a_weight_that_vanishes_next_to_a_left_out_one_is_refused_clearly():
    lacking = ("Omen Clature#SHDW", {"acs": 210.0, "kd": 1.0, "matches": 9})

    with pytest.raises(ValueError, match="too small"):
        analysis.compare_players([BRIM, lacking], {"acs": 1e-200, "econ_rating": 1e200})


@pytest.mark.parametrize(
    ("weights", "complaint"),
    [({"acs": 10**400}, "finite"), ({"acs": 10**308, "kd": 10**308}, "too large")],
)
def test_whole_number_weights_too_large_for_a_float_are_refused(weights, complaint):
    with pytest.raises(ValueError, match=complaint):
        analysis.compare_players([BRIM, JETT], weights)


def test_a_sum_of_weights_too_large_for_a_float_is_refused_clearly():
    with pytest.raises(ValueError, match="too large"):
        analysis.compare_players([BRIM, JETT], {"acs": 10**308, "kd": 10**308, "adr": 1.0})


def test_the_summary_says_who_came_first_by_how_much_and_why():
    # At 1 to 1 Brim has 50 + 40 and Jett 40 + 50. At 3 to 1 Brim has 75 + 20, Jett 60 + 25.
    level = analysis.compare_players([BRIM, JETT], {"acs": 1, "kd": 1})
    ahead = analysis.compare_players([BRIM, JETT], {"acs": 3, "kd": 1})

    assert analysis.summarize(level) == (
        "Brim Stone#TST and Jett Lag#0001 are level on 90.0 of 100 points."
    )
    assert analysis.summarize(ahead) == (
        "Brim Stone#TST comes first with 95.0 of 100 points, 10.0 ahead of Jett Lag#0001 "
        "(85.0). Biggest gains: acs +15.0 points. Jett Lag#0001 does better on kd (by 5.0 "
        "points)."
    )


def test_players_with_the_same_score_share_a_rank_and_the_summary_says_so():
    twins = [(f"Twin {number}#TST", dict(BRIM[1])) for number in range(3)]
    result = analysis.compare_players([*twins, JETT], {"acs": 1})

    assert [row["rank"] for row in result["ranking"]] == [1, 1, 1, 4]
    assert analysis.summarize(result) == (
        "Twin 0#TST, Twin 1#TST and Twin 2#TST are level on 100.0 of 100 points. "
        "Then Jett Lag#0001 (80.0)."
    )


def test_the_summary_says_which_of_the_rest_are_close():
    behind = [
        ("Bravo Two#TST", {**BRIM[1], "acs": 225.0}),
        ("Charlie Three#TST", {**BRIM[1], "acs": 223.75}),
        ("Delta Four#TST", {**BRIM[1], "acs": 225.0}),
    ]
    result = analysis.compare_players([BRIM, *behind], {"acs": 1})

    # 100, then 90 twice and 89.5.
    assert analysis.summarize(result).endswith(
        " Then Delta Four#TST (90.0, level with Bravo Two#TST); Charlie Three#TST (89.5, "
        "too close to call with Delta Four#TST)."
    )


def test_a_small_lead_is_too_close_to_call():
    close = ("Close Call#TST", {**BRIM[1], "acs": 247.5})

    summary = analysis.summarize(analysis.compare_players([BRIM, close], {"acs": 1}))

    assert summary == (
        "Brim Stone#TST and Close Call#TST are 1.0 points apart (100.0 and 99.0 of 100), "
        "too close to call."
    )


def test_the_summary_names_the_players_after_the_first_two():
    summary = analysis.summarize(analysis.compare_players([BRIM, JETT, SAGE], {"acs": 1}))

    assert summary.endswith(" Then Sage Advice#HEAL (60.0).")


@pytest.mark.parametrize(
    ("matches", "small", "uneven"),
    [
        ((42, 37), False, False),
        ((42, 8), True, True),
        ((42, 19), True, False),
        ((42, 20), False, False),
        ((60, 20), False, True),
        ((59, 20), False, False),
        ((150, 60), False, False),
        ((150, 49), False, True),
        ((150, 50), False, False),
    ],
)
def test_few_and_very_different_numbers_of_matches_are_pointed_out(matches, small, uneven):
    players = [
        (f"Player {number}#TST", {**BRIM[1], "matches": count})
        for number, count in enumerate(matches)
    ]

    notes = " ".join(analysis.sample_notes(analysis.compare_players(players)["ranking"]))

    assert ("Few matches behind these numbers" in notes) is small
    assert ("very different" in notes) is uneven


def iso(days):
    return (dt.datetime.now(dt.UTC) + dt.timedelta(days=days)).isoformat()


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    """A cache for each test, with the game's lists in it and E26: A5 being played now."""
    monkeypatch.setattr(server, "cache", SQLiteCache(tmp_path / "cache.sqlite3"))
    lists = GameData(
        maps=[{"name": "Split", "uuid": "map-split"}, {"name": "Ascent", "uuid": "map-ascent"}],
        acts=[
            GameAct(id=CURRENT, name="E26: A5", starts=iso(-10), ends=iso(300)),
            GameAct(id=EARLIER, name="E26: A4", starts=iso(-60), ends=iso(-10)),
        ],
    )
    key = {"v": server.CACHE_VERSION}
    asyncio.run(server.cache.set("game_data", lists.dump(), 7 * DAY, "", key))


def remember(name, stats, *, act=CURRENT, label="E26: A5", ttl=600, shown_as=None, more=None):
    """Put a player's profile and act stats in the cache, as a scrape would have.

    more holds other sections, by (section, act ID); "all" is all acts together.
    """
    profile = PlayerProfile(
        riot_id=shown_as or name, default_season=act, seasons=[Season(id=act, short_name=label)]
    )
    key = {"v": server.CACHE_VERSION}

    async def store():
        await server.cache.set("profile", profile.dump(), ttl, name, key)
        sections = {("season_stats", act): stats, **(more or {})}
        for (section, season), value in sections.items():
            scope = {"playlist": "competitive", "season": season, **key}
            await server.cache.set(section, value, ttl, name, scope)

    asyncio.run(store())


def compare(*names, **options):
    result = asyncio.run(server.compare_players(riot_ids=list(names), **options))
    return result.structured_content


def test_the_tool_ranks_cached_players_and_says_where_the_numbers_came_from():
    remember(*BRIM)
    remember(*JETT)

    answer = compare(BRIM[0], JETT[0])

    data = answer["data"]
    assert ranked(data) == [BRIM[0], JETT[0]]
    assert (data["playlist"], data["act"], data["min_games"]) == ("competitive", "E26: A5", 5)
    assert data["default_weights"] is True
    assert data["summary"].startswith(f"{BRIM[0]} comes first")
    assert (answer["meta"]["source"], answer["meta"]["stale_reason"]) == ("cache", "within_ttl")


def test_every_ranked_player_says_how_fresh_their_numbers_are():
    remember(*BRIM)
    remember(*JETT)

    for row in compare(BRIM[0], JETT[0])["data"]["ranking"]:
        assert set(row["freshness"]) == {"source", "cached_at", "age_seconds", "is_stale"}
        assert (row["freshness"]["source"], row["freshness"]["is_stale"]) == ("cache", False)


def test_the_tool_takes_weights_and_shows_them_as_given_and_as_applied():
    remember(*BRIM)
    remember(*JETT)

    data = compare(BRIM[0], JETT[0], weights={"K/D": 2})["data"]

    assert ranked(data) == [JETT[0], BRIM[0]]
    assert (data["weights"], data["weights_given"]) == ({"kd": 1.0}, {"kd": 2})
    assert data["default_weights"] is False


def test_the_tool_points_out_players_with_few_matches():
    remember(*BRIM)
    remember("Eight Games#TST", {**JETT[1], "matches": 8})

    notes = " ".join(compare(BRIM[0], "Eight Games#TST")["data"]["notes"])

    assert "Eight Games#TST (8)" in notes
    assert f"{BRIM[0]} (" not in notes.split("very different")[0]


def test_players_with_fewer_matches_than_min_games_are_not_ranked():
    remember(*BRIM)
    remember(*JETT)
    remember("Three Games#TST", {**SAGE[1], "matches": 3})

    data = compare(BRIM[0], JETT[0], "Three Games#TST")["data"]

    assert ranked(data) == [BRIM[0], JETT[0]]
    assert data["not_ranked"] == [
        {
            "riot_id": "Three Games#TST",
            "reason": "too_few_games",
            "matches": 3,
            "detail": "Only 3 competitive matches in E26: A5, fewer than min_games (5).",
        }
    ]
    assert "Three Games#TST" in ranked(compare(BRIM[0], "Three Games#TST", min_games=3)["data"])


def test_min_games_matches_are_enough():
    remember(*BRIM)
    remember("Five Games#TST", {**JETT[1], "matches": 5})
    remember("Four Games#TST", {**SAGE[1], "matches": 4})

    data = compare(BRIM[0], "Five Games#TST", "Four Games#TST")["data"]

    assert ranked(data) == [BRIM[0], "Five Games#TST"]
    assert [row["riot_id"] for row in data["not_ranked"]] == ["Four Games#TST"]


def test_the_tool_sets_aside_a_player_without_games():
    remember(*BRIM)
    remember(*JETT)
    remember("New Here#TST", {})

    data = compare(BRIM[0], JETT[0], "New Here#TST")["data"]

    assert data["not_ranked"] == [
        {
            "riot_id": "New Here#TST",
            "reason": "no_games",
            "detail": "No competitive matches in E26: A5.",
        }
    ]
    assert len(data["ranking"]) == 2


def test_a_player_with_stats_but_no_matches_is_not_ranked():
    remember(*BRIM)
    remember(*JETT)
    remember("No Games#TST", {"acs": 300.0, "kd": 2.0, "kast": 80.0, "adr": 200.0, "matches": 0})

    data = compare(BRIM[0], JETT[0], "No Games#TST")["data"]

    assert [row["riot_id"] for row in data["not_ranked"]] == ["No Games#TST"]


class Tracker:
    """Tracker.gg for the players that are not in the cache."""

    def __init__(self, failure=None):
        self.failure = failure
        self.asked = []

    async def fetch_profile(self, rid):
        self.asked.append(("profile", str(rid)))
        raise self.failure

    async def fetch_stats(self, rid, playlist, season_id):
        self.asked.append(("stats", season_id))
        if self.failure:
            raise self.failure
        # What tracker.gg's NoData answer turns into.
        return StatsBundle()

    async def fetch_game_data(self):
        self.asked.append(("game_data", None))
        raise self.failure or AssertionError("the lists are cached")


@pytest.mark.parametrize("current", [None, "current", " Current "])
def test_everyone_is_compared_on_the_act_being_played(current, monkeypatch):
    tracker = Tracker()
    monkeypatch.setattr(server, "tracker", tracker)
    remember(*BRIM)
    remember(*JETT)
    # Tracker.gg still shows the act before for this one, who has not played since.
    remember("Old Timer#TST", dict(SAGE[1], matches=40), act=EARLIER, label="E26: A4")

    data = compare(BRIM[0], JETT[0], "Old Timer#TST", act=current)["data"]

    assert data["act"] == "E26: A5"
    assert tracker.asked == [("stats", CURRENT)]
    assert data["not_ranked"] == [
        {
            "riot_id": "Old Timer#TST",
            "reason": "no_games",
            "detail": "No competitive matches in E26: A5.",
        }
    ]


def test_an_act_can_be_named():
    remember(*BRIM, more={("season_stats", EARLIER): dict(BRIM[1], acs=180.0)})
    remember(*JETT, more={("season_stats", EARLIER): dict(JETT[1], acs=240.0)})

    data = compare(BRIM[0], JETT[0], act="E26: A4", weights={"acs": 1})["data"]

    assert data["act"] == "E26: A4"
    assert ranked(data) == [JETT[0], BRIM[0]]
    assert data["best_values"] == {"acs": 240.0}


def test_all_acts_can_be_compared_together():
    remember(*BRIM, more={("season_stats", "all"): dict(BRIM[1], acs=100.0, matches=900)})
    remember(*JETT, more={("season_stats", "all"): dict(JETT[1], acs=300.0, matches=800)})

    data = compare(BRIM[0], JETT[0], act="all", weights={"acs": 1})["data"]

    assert data["act"] == "All Acts"
    assert ranked(data) == [JETT[0], BRIM[0]]


def test_all_acts_together_need_no_reference_lists(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "cache", SQLiteCache(tmp_path / "without-lists.sqlite3"))
    remember(*BRIM, more={("season_stats", "all"): dict(BRIM[1])})
    remember(*JETT, more={("season_stats", "all"): dict(JETT[1])})

    assert compare(BRIM[0], JETT[0], act="all")["data"]["act"] == "All Acts"


def test_an_unknown_act_is_refused_before_anything_is_fetched():
    with pytest.raises(ToolError, match="Unknown act 'E1: A1'. Use 'current', 'all' or one of"):
        compare(BRIM[0], JETT[0], act="E1: A1")


def test_an_act_that_has_ended_is_named_as_the_last_one_played(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "cache", SQLiteCache(tmp_path / "old-lists.sqlite3"))
    ended = GameAct(id=EARLIER, name="E26: A4", starts=iso(-60), ends=iso(-10))
    key = {"v": server.CACHE_VERSION}
    asyncio.run(server.cache.set("game_data", GameData(acts=[ended]).dump(), 7 * DAY, "", key))
    remember(*BRIM, act=EARLIER, label="E26: A4")
    remember(*JETT, act=EARLIER, label="E26: A4")

    data = compare(BRIM[0], JETT[0])["data"]

    assert data["act"] == "E26: A4"
    assert data["notes"][0] == (
        f"E26: A4 ended on {iso(-10)[:10]}, and tracker.gg lists no newer act yet, so this is "
        "the last act that was played."
    )
    assert "notes" not in compare(BRIM[0], JETT[0], act="E26: A4")["data"]


def test_a_comparison_can_be_on_one_map():
    def maps(acs):
        return [
            {"map": "Ascent", "matches": 30, "acs": 300.0, "kd": 2.0},
            {"map": "Split", "matches": 12, "acs": acs, "kd": 1.0},
        ]

    remember(*BRIM, more={("maps", CURRENT): maps(200.0)})
    remember(*JETT, more={("maps", CURRENT): maps(250.0)})

    data = compare(BRIM[0], JETT[0], map_name="split", weights={"acs": 1})["data"]

    assert data["map"] == "Split"
    assert ranked(data) == [JETT[0], BRIM[0]]
    assert data["best_values"] == {"acs": 250.0}
    assert [row["matches"] for row in data["ranking"]] == [12, 12]


def test_a_map_row_spelled_another_way_still_counts():
    remember(*BRIM, more={("maps", CURRENT): [{"map": "SPLIT", "matches": 12, "acs": 200.0}]})
    remember(*JETT, more={("maps", CURRENT): [{"map": "split", "matches": 12, "acs": 250.0}]})

    data = compare(BRIM[0], JETT[0], map_name="Split", weights={"acs": 1})["data"]

    assert ranked(data) == [JETT[0], BRIM[0]]


def test_a_player_without_games_on_the_map_is_not_ranked():
    on_split = [{"map": "Split", "matches": 12, "acs": 200.0}]
    remember(*BRIM, more={("maps", CURRENT): on_split})
    remember(*JETT, more={("maps", CURRENT): on_split})
    remember(*SAGE, more={("maps", CURRENT): [{"map": "Ascent", "matches": 9, "acs": 220.0}]})

    data = compare(BRIM[0], JETT[0], SAGE[0], map_name="Split", weights={"acs": 1})["data"]

    assert data["not_ranked"] == [
        {
            "riot_id": SAGE[0],
            "reason": "no_games",
            "detail": "No competitive matches in E26: A5 on Split.",
        }
    ]


def test_an_unknown_map_is_refused():
    with pytest.raises(ToolError, match="Unknown map 'Atlantis'"):
        compare(BRIM[0], JETT[0], map_name="Atlantis")


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (
            PrivateProfileError(
                "The tracker.gg profile of Hidden One#TST is private. Its owner has to sign in "
                "at tracker.gg and make it public before stats can be read."
            ),
            "private_profile",
        ),
        (PlayerNotFoundError("Tracker.gg could not find Hidden One#TST."), "not_found"),
        (UpstreamError("Tracker.gg did not answer within 30 seconds."), "unavailable"),
        (BadRequestError("Tracker.gg rejected the request for Hidden One#TST: bad"), "rejected"),
    ],
)
def test_a_player_who_cannot_be_looked_up_is_not_ranked_and_the_rest_are(
    failure, reason, monkeypatch
):
    monkeypatch.setattr(server, "tracker", Tracker(failure))
    remember(*BRIM)
    remember(*JETT)

    data = compare(BRIM[0], "Hidden One#TST", JETT[0])["data"]

    assert ranked(data) == [BRIM[0], JETT[0]]
    assert data["not_ranked"] == [
        {"riot_id": "Hidden One#TST", "reason": reason, "detail": str(failure)}
    ]
    assert any(note.startswith("Not ranked: Hidden One#TST (") for note in data["notes"])


def test_a_player_without_any_of_the_weighted_stats_is_not_ranked():
    remember(*BRIM)
    remember(*JETT)
    remember("Bare Sheet#TST", {"matches": 12})

    data = compare(BRIM[0], JETT[0], "Bare Sheet#TST")["data"]

    assert ranked(data) == [BRIM[0], JETT[0]]
    assert data["not_ranked"] == [
        {
            "riot_id": "Bare Sheet#TST",
            "reason": "missing_stats",
            "detail": "Tracker.gg has none of acs, kd, kast, adr, win_rate for them in E26: A5.",
        }
    ]


@pytest.mark.parametrize(
    ("options", "hint"),
    [
        ({}, ' Another act, or act="all", may find more.'),
        ({"act": "all"}, ""),
        ({"map_name": "Split"}, ' Another act, act="all", or leaving out map_name may find more.'),
        ({"act": "all", "map_name": "Split"}, " Leaving out map_name may find more."),
    ],
)
def test_the_error_only_suggests_what_was_not_tried(options, hint):
    for name, stats in (BRIM, ("Three Games#TST", {**SAGE[1], "matches": 3})):
        rows = [{"map": "Split", **stats}]
        remember(
            name,
            stats,
            more={("season_stats", "all"): stats, ("maps", CURRENT): rows, ("maps", "all"): rows},
        )

    with pytest.raises(ToolError) as refused:
        compare(BRIM[0], "Three Games#TST", **options)

    assert str(refused.value).endswith("lets in players with fewer matches." + hint)


def test_too_few_players_to_rank_is_an_error_that_says_why_for_each(monkeypatch):
    monkeypatch.setattr(server, "tracker", Tracker(PrivateProfileError("It is private.")))
    remember(*BRIM)
    remember("Three Games#TST", {**SAGE[1], "matches": 3})

    with pytest.raises(ToolError) as refused:
        compare(BRIM[0], "Hidden One#TST", "Three Games#TST")

    message = str(refused.value)
    assert message.startswith("Fewer than two of these players can be ranked")
    assert "Hidden One#TST: It is private." in message
    assert "Three Games#TST: Only 3 competitive matches in E26: A5" in message
    assert "A min_games below 5" in message
    assert 'act="all"' in message


@pytest.mark.parametrize(
    ("options", "complaint"),
    [
        ({"weights": {"rizz": 1}}, "Cannot weigh rizz"),
        ({"weights": {"acs": 1, "kd": 0.00001}}, "too small"),
        ({"weights": {"tracker_score": 1}, "map_name": "Split"}, "per act, not per map"),
    ],
)
def test_a_weight_that_cannot_be_used_costs_no_requests(options, complaint, monkeypatch):
    tracker = Tracker(PrivateProfileError("It is private."))
    monkeypatch.setattr(server, "tracker", tracker)

    with pytest.raises(ToolError, match=complaint):
        compare("Not Cached#TST", "Nor This#TST", **options)

    assert tracker.asked == []


def test_once_tracker_gg_fails_the_other_players_come_from_the_cache_only(monkeypatch):
    tracker = Tracker(UpstreamError("Tracker.gg did not answer within 30 seconds."))
    monkeypatch.setattr(server, "tracker", tracker)
    remember(*BRIM)
    remember(*JETT)

    data = compare("First Gone#TST", BRIM[0], "Second Gone#TST", JETT[0], "Third Gone#TST")["data"]

    assert tracker.asked == [("profile", "First Gone#TST")]
    assert ranked(data) == [BRIM[0], JETT[0]]
    assert [(row["riot_id"], row["reason"]) for row in data["not_ranked"]] == [
        ("First Gone#TST", "unavailable"),
        ("Second Gone#TST", "unavailable"),
        ("Third Gone#TST", "unavailable"),
    ]
    assert {row["detail"] for row in data["not_ranked"]} == {
        "Tracker.gg did not answer within 30 seconds."
    }


def test_lists_that_cannot_be_refreshed_stop_the_requests_for_the_players(tmp_path, monkeypatch):
    tracker = Tracker(UpstreamError("Tracker.gg did not answer within 30 seconds."))
    monkeypatch.setattr(server, "tracker", tracker)
    monkeypatch.setattr(server, "cache", SQLiteCache(tmp_path / "expired-lists.sqlite3"))
    current = GameAct(id=CURRENT, name="E26: A5", starts=iso(-10), ends=iso(300))
    key = {"v": server.CACHE_VERSION}
    asyncio.run(server.cache.set("game_data", GameData(acts=[current]).dump(), 0, "", key))
    remember(*BRIM)
    remember(*JETT)

    answer = compare(BRIM[0], "Not Cached#TST", JETT[0])

    assert tracker.asked == [("game_data", None)]
    assert answer["meta"]["is_stale"] is True
    assert [row["reason"] for row in answer["data"]["not_ranked"]] == ["unavailable"]


def test_a_refresh_that_fails_stops_the_requests_for_the_others(monkeypatch):
    tracker = Tracker(UpstreamError("Tracker.gg did not answer within 30 seconds."))
    monkeypatch.setattr(server, "tracker", tracker)
    remember("Stale Mate#TST", dict(JETT[1]), ttl=0)
    remember(*BRIM)

    data = compare("Stale Mate#TST", "Not Cached#TST", BRIM[0])["data"]

    assert tracker.asked == [("profile", "Stale Mate#TST")]
    assert ranked(data) == [BRIM[0], "Stale Mate#TST"]
    assert [row["riot_id"] for row in data["not_ranked"]] == ["Not Cached#TST"]


@pytest.mark.parametrize(
    ("names", "options", "complaint"),
    [
        ((BRIM[0], "brim stone#tst"), {}, "two different Riot IDs"),
        ((BRIM[0], JETT[0]), {"weights": {"rizz": 1}}, "Cannot weigh rizz"),
        ((BRIM[0], "not a riot id"), {}, "is not a Riot ID"),
    ],
)
def test_the_tool_explains_what_it_cannot_do(names, options, complaint):
    remember(*BRIM)
    remember(*JETT)

    with pytest.raises(ToolError, match=complaint):
        compare(*names, **options)


def test_the_tool_needs_two_players_with_games():
    remember(*BRIM)
    remember("New Here#TST", {})

    with pytest.raises(ToolError, match="Fewer than two"):
        compare(BRIM[0], "New Here#TST")


class Unreachable:
    """Tracker.gg on a day when nothing gets through."""

    async def fetch_profile(self, rid):
        raise UpstreamError("Tracker.gg did not answer within 30 seconds.")

    async def fetch_stats(self, rid, playlist, season_id):
        raise UpstreamError("Tracker.gg did not answer within 30 seconds.")


def test_the_tool_names_the_player_whose_numbers_could_not_be_refreshed(monkeypatch):
    monkeypatch.setattr(server, "tracker", Unreachable())
    remember(*BRIM)
    remember("Stale Mate#TST", dict(JETT[1]), ttl=0)

    answer = compare(BRIM[0], "Stale Mate#TST")

    old = {row["riot_id"]: row["freshness"]["is_stale"] for row in answer["data"]["ranking"]}
    assert old == {BRIM[0]: False, "Stale Mate#TST": True}
    assert any(
        "could not be fetched for Stale Mate#TST" in note for note in answer["data"]["notes"]
    )
    assert answer["meta"]["is_stale"] is True


def test_a_refresh_that_fails_for_everyone_is_not_called_a_part(monkeypatch):
    monkeypatch.setattr(server, "tracker", Unreachable())
    remember(*BRIM)
    remember(*JETT)

    result = asyncio.run(server.compare_players(riot_ids=[BRIM[0], JETT[0]], force_refresh=True))

    assert result.content[0].text.startswith("⚠️ This data is from the cache")
    ranking = result.structured_content["data"]["ranking"]
    assert all(row["freshness"]["is_stale"] for row in ranking)


def test_a_player_left_unranked_on_old_data_is_named_as_well(monkeypatch):
    monkeypatch.setattr(server, "tracker", Unreachable())
    remember(*BRIM)
    remember(*JETT)
    remember("Gone Quiet#TST", {}, ttl=0)

    data = compare(BRIM[0], JETT[0], "Gone Quiet#TST")["data"]

    assert [row["riot_id"] for row in data["not_ranked"]] == ["Gone Quiet#TST"]
    assert any("could not be fetched for Gone Quiet#TST" in note for note in data["notes"])


def test_a_stat_left_out_for_everyone_is_explained():
    remember(*BRIM)
    remember("No Rate#TST", {key: value for key, value in JETT[1].items() if key != "win_rate"})

    data = compare(BRIM[0], "No Rate#TST")["data"]

    assert data["left_out"] == {"win_rate": "no value for No Rate#TST"}
    assert any("scaled up to add up to 1 again" in note for note in data["notes"])
    assert round(sum(data["weights"].values()), 4) == 1


def test_a_profile_that_names_a_player_listed_later_does_not_merge_two_rows():
    remember("Old Name#TST", dict(JETT[1]), shown_as=BRIM[0])
    remember(*BRIM)

    data = compare("Old Name#TST", BRIM[0])["data"]

    assert sorted(ranked(data)) == sorted(["Old Name#TST", BRIM[0]])


def test_an_act_is_looked_for_under_the_id_the_profile_gives_it():
    profile = PlayerProfile(riot_id=BRIM[0], seasons=[Season(id="their-own-id", name="V26: ACT 5")])
    act = GameAct(id=CURRENT, name="E26: A5")

    assert server.own_act_id(profile, act) == "their-own-id"
    assert server.own_act_id(PlayerProfile(riot_id=BRIM[0]), act) == CURRENT
    assert server.own_act_id(profile, None) is None
