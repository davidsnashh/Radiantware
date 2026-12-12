"""Every tool that reads tracker.gg says how fresh its answer is, whatever happens to the scrape."""

import asyncio
import datetime as dt
import json
import time

import pytest
import sample_payloads as sp
from mcp.server.mcpserver.exceptions import ToolError

import server
from cache import SQLiteCache
from models import (
    AgentInsight,
    Aggregate,
    DayStats,
    GameData,
    Leaderboard,
    LeaderboardRow,
    MapInsight,
    MatchEntry,
    MatchPage,
    PartyRecord,
    PremierTeam,
    RankShare,
    SearchResult,
    StatHistory,
    TeammateRecord,
)
from scraper import UpstreamError, parsers

DAY = 86400
# Tools that only read files on this computer.
LOCAL_TOOLS = {
    "list_local_replays",
    "analyze_replay",
    "get_replay_sight_lines",
    "get_utility_effectiveness",
    "get_map_info",
}
PLAYER = sp.BRIM


def game_data():
    now = dt.datetime.now(dt.UTC)
    act = {
        "id": sp.ACT_ID,
        "name": "V26: ACT 5",
        "starts": (now - dt.timedelta(days=10)).isoformat(),
        "ends": (now + dt.timedelta(days=300)).isoformat(),
    }
    return GameData.model_validate(
        {
            "agents": [{"name": "Brimstone", "uuid": "agent-brimstone"}],
            "maps": [{"name": "Split", "uuid": "map-split"}],
            "weapons": [{"name": "Vandal"}],
            "acts": [act],
            "playlists": {"competitive": "Competitive"},
        }
    )


class FakeTracker:
    """Answers like tracker.gg would, or fails once it is told to."""

    def __init__(self):
        self.failure = None
        # What fails, by the name passed to asked(). None means everything does.
        self.only = None
        self.calls = 0
        self.asked_for = []

    def asked(self, what):
        self.calls += 1
        self.asked_for.append(what)
        if self.failure and (self.only is None or what in self.only):
            raise self.failure

    async def fetch_profile(self, rid):
        self.asked("profile")
        return parsers.parse_profile(sp.sample_profile())

    async def fetch_stats(self, rid, playlist, season_id):
        self.asked("stats" if season_id else "career")
        return parsers.parse_stats_bundle(sp.stat_segments(season_id))

    async def fetch_match_page(self, rid, playlist, page=0, **filters):
        self.asked("match_page")
        entry = MatchEntry(match_id=sp.MATCH_ID, map="Split", agent="Brimstone")
        return MatchPage(matches=[entry], next_page=None)

    async def fetch_match(self, match_id):
        self.asked("match")
        return parsers.parse_match(sp.sample_match())

    async def fetch_aggregate(self, rid, playlist):
        self.asked("aggregate")
        return Aggregate(
            teammates=[TeammateRecord(riot_id=sp.JETT, matches=3)],
            parties=[PartyRecord(party_size=1, matches=3)],
            days=[DayStats(date="2026-11-20", matches=3)],
        )

    async def fetch_stat_history(self, rid, stat, playlist):
        self.asked("stat_history")
        return StatHistory(stat=stat, points=[{"date": "2026-11-20", "value": 1.1}])

    async def fetch_distribution(self, region, act_id):
        self.asked("distribution")
        return [RankShare(tier="Gold 1", share=50.0, players=10)]

    async def fetch_leaderboard(self, region, act_id, skip, take):
        self.asked("leaderboard")
        return Leaderboard(title="Leaderboard", rows=[LeaderboardRow(riot_id=sp.JETT, rank=1)])

    async def fetch_agent_insights(self):
        self.asked("agent_insights")
        return [AgentInsight(agent="Jett")]

    async def fetch_map_insights(self):
        self.asked("map_insights")
        return [MapInsight(map="Split")]

    async def fetch_premier(self, roster_id):
        self.asked("premier")
        return PremierTeam(roster_id=roster_id, name="Team")

    async def fetch_game_data(self):
        self.asked("game_data")
        return game_data()

    async def search(self, query):
        self.asked("search")
        return [SearchResult(riot_id=PLAYER)]


class Progress:
    async def report_progress(self, *args, **kwargs):
        pass


class Clock:
    def __init__(self):
        self.real, self.ahead = time.time, 0.0

    def __call__(self):
        return self.real() + self.ahead


# For each tool: how to call it, and how far ahead its cached data has expired
# while a stale copy may still be served (a week past the end of its lifetime).
TOOLS = {
    "get_player_overview": (lambda: server.get_player_overview(riot_id=PLAYER), 2),
    "get_player_agents": (lambda: server.get_player_agents(riot_id=PLAYER), 2),
    "get_player_maps": (lambda: server.get_player_maps(riot_id=PLAYER), 2),
    "get_player_weapons": (lambda: server.get_player_weapons(riot_id=PLAYER), 2),
    "get_recent_matches": (
        lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), limit=5),
        2,
    ),
    "get_match_details": (lambda: server.get_match_details(match_id_or_url=sp.MATCH_ID), 31),
    "get_match_rounds": (lambda: server.get_match_rounds(match_id_or_url=sp.MATCH_ID), 31),
    "get_sight_lines": (lambda: server.get_sight_lines(match_id_or_url=sp.MATCH_ID), 31),
    "get_round_stats": (lambda: server.get_round_stats(riot_id=PLAYER, ctx=Progress()), 2),
    "get_teammate_stats": (lambda: server.get_teammate_stats(riot_id=PLAYER, ctx=Progress()), 2),
    "compare_players": (lambda: server.compare_players(riot_ids=[PLAYER, sp.JETT]), 2),
    "get_top_teammates": (lambda: server.get_top_teammates(riot_id=PLAYER), 2),
    "get_daily_stats": (lambda: server.get_daily_stats(riot_id=PLAYER), 2),
    "get_stat_history": (lambda: server.get_stat_history(riot_id=PLAYER), 2),
    "get_rank_distribution": (lambda: server.get_rank_distribution(), 2),
    "get_leaderboard": (lambda: server.get_leaderboard(), 2),
    "get_meta_insights": (lambda: server.get_meta_insights(), 2),
    "get_premier_team": (lambda: server.get_premier_team(riot_id=PLAYER), 2),
    "get_game_data": (lambda: server.get_game_data(kind="agents"), 8),
    "search_player": (lambda: server.search_player(query="Brim"), 2),
}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A tracker that can be made to fail, a cache of its own and a clock that can be moved."""
    tracker, clock = FakeTracker(), Clock()
    monkeypatch.setattr(server, "tracker", tracker)
    monkeypatch.setattr(server, "cache", SQLiteCache(tmp_path / "cache.sqlite3"))
    monkeypatch.setattr(time, "time", clock)
    return tracker, clock


def ask(name):
    result = asyncio.run(TOOLS[name][0]())
    blocks = [block.text for block in result.content]
    answer = result.structured_content
    assert json.loads(blocks[-1]) == answer
    assert set(answer) == {"data", "meta"}
    assert "meta" not in answer["data"]
    return blocks, answer["meta"]


def test_every_tool_that_reads_tracker_is_covered_here():
    registered = {tool.name for tool in asyncio.run(server.mcp.list_tools())}

    assert registered - LOCAL_TOOLS == set(TOOLS)


@pytest.mark.parametrize("name", TOOLS)
def test_a_first_answer_is_live(name, world):
    blocks, meta = ask(name)

    assert len(blocks) == 1
    assert (meta["source"], meta["is_stale"], meta["stale_reason"]) == ("live", False, None)
    assert meta["age_seconds"] < 5
    assert meta["ttl_remaining_seconds"] > 0


@pytest.mark.parametrize("name", TOOLS)
def test_the_same_answer_again_comes_from_the_cache_without_asking_tracker(name, world):
    tracker, _ = world
    ask(name)
    asked_before = tracker.calls

    blocks, meta = ask(name)

    assert tracker.calls == asked_before
    assert len(blocks) == 1
    assert (meta["source"], meta["is_stale"], meta["stale_reason"]) == (
        "cache",
        False,
        "within_ttl",
    )


@pytest.mark.parametrize("name", TOOLS)
def test_an_answer_that_could_not_be_refreshed_is_stale_and_says_so_first(name, world):
    tracker, clock = world
    ask(name)
    clock.ahead = TOOLS[name][1] * DAY
    tracker.failure = UpstreamError("Tracker.gg did not answer within 30 seconds.")

    blocks, meta = ask(name)

    assert (meta["source"], meta["is_stale"], meta["stale_reason"]) == (
        "cache",
        True,
        "scrape_failed",
    )
    assert meta["ttl_remaining_seconds"] == 0
    assert meta["age_seconds"] >= TOOLS[name][1] * DAY
    assert len(blocks) == 2
    assert blocks[0] == meta["warnings"][0]
    assert blocks[0].startswith("⚠️ This data is from the cache and may be outdated")
    assert "Tracker.gg did not answer within 30 seconds." in blocks[0]


def test_an_act_filter_from_lists_that_could_not_be_refreshed_marks_the_answer_stale(world):
    tracker, clock = world
    asyncio.run(server.get_rank_distribution())
    # The lists of acts are a week old by then, the distribution is not asked for again
    # because it is made to look fresh.
    clock.ahead = 8 * DAY
    tracker.failure = UpstreamError("Tracker.gg did not answer within 30 seconds.")

    async def keep_the_distribution_fresh():
        rows = [{"tier": "Gold 1", "share": 50.0, "players": 10}]
        params = {"region": "na", "act": sp.ACT_ID, "v": server.CACHE_VERSION}
        await server.cache.set("distribution", rows, 3600, "", params)

    asyncio.run(keep_the_distribution_fresh())
    result = asyncio.run(server.get_rank_distribution())

    assert result.structured_content["meta"]["is_stale"] is True
    assert len(result.content) == 2


def fail_only(tracker, *names):
    tracker.failure = UpstreamError("Tracker.gg did not answer within 30 seconds.")
    tracker.only = set(names)


def call(make):
    result = asyncio.run(make())
    return [block.text for block in result.content], result.structured_content


HOUR = 3600

# One piece of an answer cannot be refreshed while the rest can: the tool, what
# fails, and how far ahead everything has expired.
ONE_PIECE = {
    "career totals of the overview": (
        lambda: server.get_player_overview(riot_id=PLAYER),
        {"career"},
        7 * HOUR,
    ),
    "act stats of the overview": (
        lambda: server.get_player_overview(riot_id=PLAYER, season="E26: A4"),
        {"stats"},
        2 * HOUR,
    ),
    "profile behind a stat table": (
        lambda: server.get_player_maps(riot_id=PLAYER),
        {"profile"},
        2 * HOUR,
    ),
    "a stat table": (lambda: server.get_player_maps(riot_id=PLAYER), {"stats"}, 2 * HOUR),
    "most-played list of the teammate stats": (
        lambda: server.get_teammate_stats(riot_id=PLAYER, ctx=Progress()),
        {"aggregate"},
        HOUR,
    ),
    "Premier team": (lambda: server.get_premier_team(riot_id=PLAYER), {"premier"}, 2 * HOUR),
    "map insights": (lambda: server.get_meta_insights(), {"map_insights"}, 7 * HOUR),
    "lists behind a map filter": (
        lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), map_name="Split"),
        {"game_data"},
        8 * DAY,
    ),
    "lists behind an agent filter": (
        lambda: server.get_round_stats(riot_id=PLAYER, ctx=Progress(), agent="Brimstone"),
        {"game_data"},
        8 * DAY,
    ),
    "lists behind an act filter": (
        lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), season="E26: A5"),
        {"game_data"},
        8 * DAY,
    ),
    "a scoreboard": (
        lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress()),
        {"match"},
        31 * DAY,
    ),
    "profile of a compared player": (
        lambda: server.compare_players(riot_ids=[PLAYER, sp.JETT]),
        {"profile"},
        2 * HOUR,
    ),
    "act stats of compared players": (
        lambda: server.compare_players(riot_ids=[PLAYER, sp.JETT], playlist="unrated"),
        {"stats"},
        2 * HOUR,
    ),
}


@pytest.mark.parametrize("case", ONE_PIECE)
def test_one_piece_that_could_not_be_refreshed_makes_the_answer_stale(case, world):
    make, failing, ahead = ONE_PIECE[case]
    tracker, clock = world
    call(make)
    clock.ahead = ahead
    fail_only(tracker, *failing)

    blocks, answer = call(make)

    meta = answer["meta"]
    assert (meta["is_stale"], meta["stale_reason"]) == (True, "scrape_failed")
    assert len(blocks) == 2
    assert blocks[0].startswith("\u26a0\ufe0f")


def test_old_scoreboards_do_not_make_a_fresh_match_list_look_old(world):
    _, clock = world
    make = ONE_PIECE["a scoreboard"][0]
    call(make)
    # The scoreboard is twenty days old and still in the cache, the match list is new.
    clock.ahead = 20 * DAY

    _, answer = call(make)

    assert answer["meta"]["source"] == "live"
    assert answer["meta"]["age_seconds"] < 60


def test_roles_that_could_not_be_refreshed_make_the_agent_table_stale(world):
    tracker, clock = world
    make = lambda: server.get_player_agents(riot_id=PLAYER, season="E26: A4")
    call(make)
    clock.ahead = 2 * HOUR

    async def keep_the_agents_fresh():
        scope = {"playlist": "competitive", "season": "older-act", "v": server.CACHE_VERSION}
        rid = server.RiotId.parse(PLAYER)
        old = await server.cache.get("agents", rid.key, scope, allow_stale=True)
        await server.cache.set("agents", old.value, 5400, rid.key, scope)

    asyncio.run(keep_the_agents_fresh())
    fail_only(tracker, "stats")

    _, answer = call(make)

    assert answer["meta"]["is_stale"] is True


def ended_lists():
    """Reference lists stored while the act they call current was still on."""
    lists = game_data().dump()
    past = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    lists["acts"][0]["ends"] = past.isoformat()
    lists["acts"][0]["id"] = "ended-act"
    lists["acts"][0]["name"] = "V26: ACT 4"
    return lists


def remember_ended_lists():
    async def store():
        await server.cache.set("game_data", ended_lists(), 7 * DAY, "", {"v": server.CACHE_VERSION})

    asyncio.run(store())


def test_lists_whose_act_has_ended_are_fetched_again(world):
    tracker, clock = world
    remember_ended_lists()
    # Lists from the last hour are not fetched again, even with an act that has ended.
    clock.ahead = 2 * HOUR

    _, answer = call(lambda: server.get_rank_distribution())

    assert "game_data" in tracker.asked_for
    assert answer["data"]["season"] == "V26: ACT 5"
    assert answer["meta"]["is_stale"] is False


def test_lists_whose_act_has_ended_and_cannot_be_fetched_again_are_stale(world):
    tracker, clock = world
    remember_ended_lists()
    clock.ahead = 2 * HOUR
    fail_only(tracker, "game_data")

    blocks, answer = call(lambda: server.get_rank_distribution())

    assert answer["meta"]["is_stale"] is True
    assert len(blocks) == 2


def test_an_unknown_name_on_lists_that_could_not_be_refreshed_says_so(world):
    tracker, clock = world
    call(lambda: server.get_game_data(kind="maps"))
    clock.ahead = 8 * DAY
    fail_only(tracker, "game_data")

    with pytest.raises(ToolError) as refused:
        call(lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), map_name="Ascent"))

    message = str(refused.value)
    assert "Unknown map 'Ascent'" in message
    assert "That list is from 8 days ago, and a newer one could not be fetched" in message
    assert tracker.asked_for.count("game_data") == 2


def test_an_unknown_name_on_lists_from_another_day_is_looked_for_once_more(world):
    tracker, clock = world
    call(lambda: server.get_game_data(kind="maps"))
    # Still within their lifetime, but old enough to look again for a name that is not there.
    clock.ahead = 2 * DAY

    with pytest.raises(ToolError) as refused:
        call(lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), map_name="Ascent"))

    assert "could not be fetched" not in str(refused.value)
    # Once when the lists were first stored, and once more to look for the new name.
    assert tracker.asked_for.count("game_data") == 2


def test_the_lists_are_asked_for_once_for_all_the_filters_of_a_call(world):
    tracker, clock = world
    call(lambda: server.get_game_data(kind="maps"))
    clock.ahead = 8 * DAY
    fail_only(tracker, "game_data")
    before = tracker.asked_for.count("game_data")

    call(
        lambda: server.get_recent_matches(
            riot_id=PLAYER, ctx=Progress(), map_name="Split", agent="Brimstone", season="E26: A5"
        )
    )

    assert tracker.asked_for.count("game_data") - before == 1


def test_a_forced_comparison_does_not_ask_twice_for_the_stats_a_profile_brings(world):
    tracker, _ = world
    call(lambda: server.compare_players(riot_ids=[PLAYER, sp.JETT]))
    before = len(tracker.asked_for)

    call(lambda: server.compare_players(riot_ids=[PLAYER, sp.JETT], force_refresh=True))

    assert tracker.asked_for[before:] == ["profile", "profile"]


class SeveralMatches(FakeTracker):
    """A player whose match list holds several matches, newest first."""

    def __init__(self, count):
        super().__init__()
        self.match_ids = [f"00000000-0000-4000-8000-{number:012}" for number in range(count)]

    async def fetch_match_page(self, rid, playlist, page=0, **filters):
        self.asked("match_page")
        entries = [
            MatchEntry(match_id=match, map="Split", agent="Brimstone") for match in self.match_ids
        ]
        return MatchPage(matches=entries, next_page=None)


def recent_matches():
    return server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), limit=10)


def test_scoreboards_in_the_cache_are_used_after_tracker_turned_one_down(world, monkeypatch):
    _, clock = world
    tracker = SeveralMatches(5)
    monkeypatch.setattr(server, "tracker", tracker)
    call(recent_matches)
    # A new match has been played since, and its scoreboard cannot be fetched.
    tracker.match_ids.insert(0, "00000000-0000-4000-8000-0000000000ff")
    clock.ahead = HOUR
    fail_only(tracker, "match")
    before = tracker.asked_for.count("match")

    _, answer = call(recent_matches)

    assert tracker.asked_for.count("match") - before == 1
    warnings = answer["meta"]["warnings"]
    assert any("loaded for 5 of 6 matches only" in warning for warning in warnings)


def test_after_one_refusal_old_scoreboards_come_from_the_cache_without_asking(world, monkeypatch):
    _, clock = world
    tracker = SeveralMatches(5)
    monkeypatch.setattr(server, "tracker", tracker)
    call(recent_matches)
    clock.ahead = 31 * DAY
    fail_only(tracker, "match")
    before = tracker.asked_for.count("match")

    blocks, answer = call(recent_matches)

    assert tracker.asked_for.count("match") - before == 1
    assert answer["meta"]["is_stale"] is True
    assert len(blocks) == 2
    assert not any("matches only" in warning for warning in answer["meta"].get("warnings", []))


def test_a_forced_overview_refreshes_the_stats_when_the_profile_names_no_act(world, monkeypatch):
    tracker, _ = world
    original = tracker.fetch_profile

    async def without_an_act(rid):
        return (await original(rid)).model_copy(update={"default_season": None})

    monkeypatch.setattr(tracker, "fetch_profile", without_an_act)
    call(lambda: server.get_player_overview(riot_id=PLAYER, season="all"))
    before = len(tracker.asked_for)

    call(lambda: server.get_player_overview(riot_id=PLAYER, season="all", force_refresh=True))

    assert "career" in tracker.asked_for[before:]


def test_lists_whose_act_has_ended_are_not_asked_for_twice_after_a_refusal(world):
    tracker, clock = world
    remember_ended_lists()
    clock.ahead = 8 * DAY
    fail_only(tracker, "game_data")

    _, answer = call(lambda: server.get_rank_distribution())

    assert tracker.asked_for.count("game_data") == 1
    assert answer["meta"]["is_stale"] is True


def test_after_one_refusal_scoreboards_with_no_copy_are_not_asked_for(world, monkeypatch):
    _, clock = world
    tracker = SeveralMatches(5)
    monkeypatch.setattr(server, "tracker", tracker)
    call(recent_matches)
    # Two new matches, neither of which has a scoreboard in the cache.
    tracker.match_ids[:0] = [
        "00000000-0000-4000-8000-0000000000fe",
        "00000000-0000-4000-8000-0000000000ff",
    ]
    clock.ahead = HOUR
    fail_only(tracker, "match")
    before = tracker.asked_for.count("match")

    _, answer = call(recent_matches)

    assert tracker.asked_for.count("match") - before == 1
    assert any("loaded for 5 of 7 matches only" in text for text in answer["meta"]["warnings"])


def test_an_unknown_name_on_lists_from_today_is_not_looked_for_again(world):
    tracker, clock = world
    call(lambda: server.get_game_data(kind="maps"))
    clock.ahead = 2 * HOUR

    with pytest.raises(ToolError, match="Unknown map 'Ascent'"):
        call(lambda: server.get_recent_matches(riot_id=PLAYER, ctx=Progress(), map_name="Ascent"))

    assert tracker.asked_for.count("game_data") == 1
