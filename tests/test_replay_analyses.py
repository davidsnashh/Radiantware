"""What the replay tools tell about a match, alone and with its saved scoreboard."""

import asyncio
import dataclasses
import sys

import pytest
import sample_maps
import sample_replays as sample
from mcp.server.mcpserver.exceptions import ToolError

import server
from cache import SQLiteCache
from models import Kill, MatchDetails, MatchPlayer, Round, RoundPlayer
from scraper import replay, sightlines
from scraper import replay_analyses as analyses
from scraper.replay import ReplayEvent


@pytest.fixture
def match(tmp_path):
    """The sample replay, read."""
    path = tmp_path / f"{sample.MATCH_ID}.vrf"
    path.write_bytes(sample.replay())
    return replay.parser.parse(replay.open_replay(path.name, tmp_path))


def with_board(match, board=None):
    return dataclasses.replace(match, scoreboard=board or sample.scoreboard())


def test_a_saved_scoreboard_names_each_character_by_lining_up_the_kills(match):
    cast = analyses.cast_of(with_board(match))

    assert cast.source == "scoreboard"
    assert cast.lined_up == 1.0
    assert cast.names == sample.CHARACTER
    assert cast.teams == {101: "Red", 104: "Red", 102: "Blue", 103: "Blue"}
    assert cast.agents == {101: "Jett", 102: "Sova", 103: "Omen", 104: "Sage"}


@pytest.mark.parametrize("shift", [0.0, -30.0, -45.0, 2.5])
def test_the_two_clocks_are_lined_up_whatever_their_offset(match, shift):
    cast = analyses.cast_of(with_board(match, sample.scoreboard(shift=shift)))

    assert cast.names == sample.CHARACTER


def test_a_scoreboard_whose_kills_do_not_line_up_is_not_used(match):
    elsewhere = sample.scoreboard(
        rounds=[Round(round=1, kills=[Kill(time=90.0, killer=sample.ACE, victim=sample.BEE)])]
    )

    cast = analyses.cast_of(with_board(match, elsewhere))
    rounds = analyses.Rounds().analyze(with_board(match, elsewhere))

    assert cast.source == "kills"
    assert cast.names == {}
    assert set(cast.teams.values()) == {"Team 1", "Team 2"}
    assert rounds["names_note"].startswith(
        "The saved scoreboard was not used, because only 20% of the replay's kills line up"
    )


def test_teams_worked_out_from_kills_put_killers_and_victims_on_different_sides(match):
    assert analyses.cast_of(match).teams == {
        101: "Team 1",
        104: "Team 1",
        102: "Team 2",
        103: "Team 2",
    }


def kills(*pairs):
    return tuple(
        ReplayEvent(round=1, time=float(i), kind="kill", detail={"killer": a, "victim": b})
        for i, (a, b) in enumerate(pairs)
    )


def test_a_kill_within_a_team_does_not_change_the_teams(match):
    events = kills((1, 2), (3, 4), (1, 4), (3, 2), (5, 2), (1, 6), (5, 6), (5, 3))
    split = analyses._teams_from_kills(dataclasses.replace(match, events=events))

    assert split == {1: "Team 1", 3: "Team 1", 5: "Team 1", 2: "Team 2", 4: "Team 2", 6: "Team 2"}


@pytest.mark.parametrize(
    "events",
    [
        (),
        kills((1, 1)),
        kills((1, 0), (0, 2)),
        kills(*((n, n + 100) for n in range(1, 9))),
    ],
)
def test_teams_are_not_guessed_without_enough_to_go_on(match, events):
    assert analyses._teams_from_kills(dataclasses.replace(match, events=events)) == {}


def test_rounds_name_the_killer_and_victim_and_what_could_be_seen(match):
    found = analyses.Rounds().analyze(with_board(match))

    assert found["rounds"][0]["kills"] == [
        {
            "at": 45.0,
            "killer": sample.ACE,
            "victim": sample.BEE,
            "distance_m": 25.2,
            "victim_faced_killer": False,
            "traded_after": 2.5,
        },
        {
            "at": 47.5,
            "killer": sample.CEE,
            "victim": sample.ACE,
            "distance_m": 11.5,
            "victim_faced_killer": False,
        },
    ]
    assert found["rounds"][2]["kills"] == [
        {"at": 35.0, "killer": sample.DEE, "victim": sample.CEE},
        {"at": 36.0, "killer": sample.DEE, "victim": sample.DEE},
    ]
    assert found["characters"][0] == {
        "character": 101,
        "riot_id": sample.ACE,
        "agent": "Jett",
        "team": "Red",
        "kills": 1,
        "deaths": 1,
        "first_kills": 1,
        "first_deaths": 0,
        "deaths_traded": 0,
        "trade_kills": 0,
        "multi_kills": 0,
        "double_kills": 0,
        "triple_kills": 0,
        "quadra_kills": 0,
        "aces": 0,
        "ultimates": 0,
    }
    assert "names_note" not in found


def test_an_ultimate_written_several_times_in_a_round_counts_once(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterUltimateUsed", 20_000, (7,)),
        ("characterUltimateUsed", 20_200, (7,)),
        ("characterUltimateUsed", 25_000, (7,)),
        ("characterUltimateUsed", 26_000, (8,)),
        ("roundStarted", 90_000, (1,)),
        ("characterUltimateUsed", 95_000, (7,)),
    )
    path = tmp_path / "m.vrf"
    path.write_bytes(sample.replay(timeline=timeline))
    match = replay.parser.parse(replay.open_replay(path.name, tmp_path))

    found = analyses.Rounds().analyze(match)

    assert [row.get("ultimates") for row in found["rounds"]] == [2, 1]
    assert {row["character"]: row["ultimates"] for row in found["characters"]} == {7: 2, 8: 1}


def test_round_state_counts_who_is_left_after_every_kill(match):
    found = analyses.RoundState().analyze(with_board(match))

    assert found["teams"] == {"Blue": [sample.BEE, sample.CEE], "Red": [sample.ACE, sample.DEE]}
    assert found["teams_from"] == "the scoreboard"
    assert found["rounds"][0] == {
        "round": 1,
        "winner": "Blue",
        "ending": "Bomb detonated",
        "first_blood": "Red",
        "alive_after_each_kill": [
            {"at": 45.0, "Blue": 1, "Red": 2},
            {"at": 47.5, "Blue": 1, "Red": 1},
        ],
        "clutch": {"player": sample.CEE, "side": "Blue", "against": 2, "won": True},
    }
    assert found["note"] == analyses.REVIVES


def test_without_a_scoreboard_a_wiped_out_team_still_decides_the_round(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 30_000, (1, 3)),
        ("characterDeath", 31_000, (2, 4)),
        ("characterDeath", 32_000, (3, 2)),
        ("roundStarted", 60_000, (1,)),
        ("characterDeath", 70_000, (4, 1)),
    )
    path = tmp_path / "m.vrf"
    path.write_bytes(sample.replay(timeline=timeline))
    match = replay.parser.parse(replay.open_replay(path.name, tmp_path))

    found = analyses.RoundState().analyze(match)

    assert found["teams"] == {"Team 1": [1, 2], "Team 2": [3, 4]}
    assert found["teams_from"] == "who killed whom"
    first = found["rounds"][0]
    assert (first["winner"], first["ending"]) == ("Team 1", "Elimination")
    assert first["clutch"] == {"player": 4, "side": "Team 2", "against": 2, "won": False}
    assert "winner" not in found["rounds"][1]


def test_round_state_needs_two_teams(match):
    with pytest.raises(analyses.NotAvailable, match="teams could not be told apart"):
        analyses.RoundState().analyze(dataclasses.replace(match, events=()))


def test_line_of_sight_totals_come_from_the_scoreboard(match):
    found = analyses.LineOfSight().analyze(with_board(match))

    assert found["walls_judged"] is True
    assert {row["riot_id"] for row in found["players"]} == {sample.ACE, sample.BEE, sample.CEE}
    assert "kills" not in found
    assert "get_sight_lines" in found["kills_note"]


def test_line_of_sight_needs_the_scoreboard(match):
    with pytest.raises(analyses.NotAvailable, match="get_match_details"):
        analyses.LineOfSight().analyze(match)


def test_line_of_sight_says_why_a_scoreboard_without_positions_does_not_do(match):
    flat = sample.scoreboard(
        rounds=[Round(round=1, kills=[Kill(time=15.0, killer=sample.ACE, victim=sample.BEE)])]
    )

    with pytest.raises(analyses.NotAvailable, match="force_refresh"):
        analyses.LineOfSight().analyze(with_board(match, flat))


def test_the_summary_has_the_maps_size_and_the_score(match):
    found = analyses.Summary().analyze(with_board(match))

    assert found["map_size_m"] == {"across": 124.6, "down": 111.8}
    assert found["score"] == {"Red": 2, "Blue": 1}


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """A replay in the replay folder, and a cache the scoreboard can be saved in."""
    folder = tmp_path / "replays"
    folder.mkdir()
    (folder / f"{sample.MATCH_ID}.vrf").write_bytes(sample.replay())
    monkeypatch.setattr(server.settings, "replay_dir", folder)
    monkeypatch.setattr(server, "cache", SQLiteCache(tmp_path / "cache.sqlite3"))

    def save(board):
        key = {"id": sample.MATCH_ID, "v": server.CACHE_VERSION}
        asyncio.run(server.cache.set("match", board.dump(), 3600, "", key))

    return save


def ask(tool, **arguments):
    return asyncio.run(tool(**arguments)).structured_content


def test_analysing_a_replay_uses_its_saved_scoreboard_without_fetching(saved):
    saved(sample.scoreboard())

    data = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    assert data["scoreboard"]["source"] == "tracker.gg, saved in the cache"
    assert data["scoreboard"]["saved_at"]
    assert data["results"]["rounds"]["rounds"][0]["kills"][0]["killer"] == sample.ACE
    assert data["results"]["round_state"]["teams_from"] == "the scoreboard"
    assert data["results"]["line_of_sight"]["walls_judged"] is True
    # Without vrfkit movement cannot be done for any replay, which leaves this one whole.
    assert data["status"] == "ok"
    assert set(data["not_available"]) == {"movement"}
    assert data["vrfkit"]["why"] == server.NO_VRFKIT
    assert [plan["analysis"] for plan in data["not_built_yet"]] == ["utility"]


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands in for vrfkit")
def test_vrfkit_failing_on_a_replay_leaves_the_answer_partial(saved, tmp_path, monkeypatch):
    saved(sample.scoreboard())
    broken = tmp_path / "vrfkit"
    broken.write_text('#!/bin/sh\necho "error: unsupported build" >&2\nexit 1\n')
    broken.chmod(0o755)
    monkeypatch.setattr(server.settings, "vrfkit", broken)

    data = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    assert data["status"] == "partial"
    assert data["vrfkit"]["why"].endswith(
        f"could not read {sample.MATCH_ID}.vrf: unsupported build"
    )
    assert set(data["not_available"]) == {"movement"}


def test_analysing_a_replay_without_a_saved_scoreboard_says_how_to_get_one(saved):
    data = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    assert "scoreboard" not in data
    assert "get_match_details" in data["not_available"]["line_of_sight"]
    assert data["results"]["round_state"]["teams_from"] == "who killed whom"


def test_sight_lines_of_a_match_list_its_kills_and_totals(saved):
    saved(sample.scoreboard())

    answer = ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID)

    data = answer["data"]
    assert answer["meta"]["source"] == "cache"
    assert data["map"] == "Haven"
    assert [row["killer"] for row in data["kills"]] == [sample.ACE, sample.CEE]
    assert data["url"].endswith(sample.MATCH_ID)


def test_sight_lines_for_one_player_only_list_their_kills(saved):
    saved(sample.scoreboard())

    data = ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID, riot_id="cee#ccc")["data"]

    assert [(row["killer"], row["victim"]) for row in data["kills"]] == [(sample.CEE, sample.ACE)]


def test_sight_lines_for_someone_not_in_the_match_is_a_clear_error(saved):
    saved(sample.scoreboard())

    with pytest.raises(ToolError, match="did not play in this match"):
        ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID, riot_id="Nobody#NA1")


def test_sight_lines_of_a_scoreboard_without_positions_say_how_to_get_them(saved):
    saved(
        MatchDetails(
            match_id=sample.MATCH_ID,
            map="Haven",
            round_log=[
                Round(round=1, kills=[Kill(time=1.0, killer=sample.ACE, victim=sample.BEE)])
            ],
        )
    )

    with pytest.raises(ToolError, match="force_refresh=true"):
        ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID)


def test_sight_lines_that_do_not_fit_say_how_to_see_the_rest(saved, monkeypatch):
    saved(sample.scoreboard())
    monkeypatch.setattr(server, "ANSWER_BUDGET", 1_200)

    data = ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID)["data"]

    assert len(data["kills"]) == 1
    assert "Only the first 1 of 2 kills" in data["note"]


def test_map_info_gives_a_maps_size_and_callouts():
    answer = ask(server.get_map_info, map_name="haven")

    assert answer["meta"]["source"] == "local"
    assert answer["data"]["size_m"] == {"across": 124.6, "down": 111.8}
    assert "A Site" in answer["data"]["callouts"]


def test_map_info_without_a_name_lists_every_map_without_callouts():
    rows = ask(server.get_map_info)["data"]["maps"]

    assert len(rows) == 13
    assert all("callouts" not in row and row["size_m"] for row in rows)


def test_map_info_for_a_map_not_known_here_lists_the_ones_that_are():
    with pytest.raises(ToolError, match="is not one of the maps known here: Abyss, Ascent"):
        ask(server.get_map_info, map_name="Narnia")


def test_a_drawn_map_can_stand_in_for_a_real_one(monkeypatch):
    drawn = sample_maps.drawn()
    monkeypatch.setattr(sightlines.maps, "find", lambda name: drawn)

    found = sightlines.match_sight_lines(sample.scoreboard())

    assert found["map"] == "Drawn"


def read(tmp_path, data, name="m.vrf"):
    path = tmp_path / name
    path.write_bytes(data)
    return replay.parser.parse(replay.open_replay(path.name, tmp_path))


def test_a_replay_with_no_round_start_has_no_rounds_and_nothing_fails(tmp_path):
    timeline = (("characterDeath", 30_000, (1, 2)),)

    match = read(tmp_path, sample.replay(timeline=timeline))
    found = analyses.Rounds().analyze(match)

    assert "rounds" not in found
    assert match.events[0].round is None


def test_the_last_round_of_a_cut_file_has_no_length(tmp_path):
    whole = read(tmp_path, sample.replay(), "whole.vrf")
    cut = read(tmp_path, sample.replay(tail=b"\1\2\3"), "cut.vrf")

    assert whole.ended_at == 300.0
    assert cut.ended_at is None
    assert analyses.Rounds().analyze(whole)["rounds"][-1]["seconds"] == 65.0
    assert "seconds" not in analyses.Rounds().analyze(cut)["rounds"][-1]
    assert analyses.Rounds().analyze(cut)["rounds"][0]["seconds"] == 139.0


def test_rounds_keep_their_own_numbers_when_a_round_start_is_lost(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 10_000, (1, 2)),
        ("characterDeath", 70_000, (2, 1)),
        ("roundStarted", 120_000, (2,)),
        ("characterDeath", 130_000, (1, 2)),
    )

    match = read(tmp_path, sample.replay(timeline=timeline))

    assert [(event.round, event.kind) for event in match.events] == [
        (1, "round_start"),
        (1, "kill"),
        (1, "kill"),
        (3, "round_start"),
        (3, "kill"),
    ]
    assert match.problems == (
        "The start of round 2 could not be read, so its events are counted in round 1.",
    )


def test_a_lost_first_round_start_leaves_its_events_out_of_every_round(tmp_path):
    timeline = (
        ("characterDeath", 10_000, (1, 2)),
        ("roundStarted", 60_000, (2,)),
        ("roundStarted", 90_000, (5,)),
    )

    match = read(tmp_path, sample.replay(timeline=timeline))

    assert [event.round for event in match.events] == [None, 3, 6]
    assert match.problems == (
        "The start of rounds 1 to 2 could not be read, so its events are not placed in any round.",
        "The start of rounds 4 to 5 could not be read, so its events are counted in round 3.",
    )


def test_round_starts_without_their_numbers_are_counted_in_order(tmp_path):
    odd = sample.event("roundStarted", 60_000, body=b"\0" * 4)
    data = sample.replay(
        timeline=(("roundStarted", 1_000, (0,)),),
        tail=sample.chunk(sample.vrf.EVENT, odd),
    )

    match = read(tmp_path, data)

    assert [event.round for event in match.events if event.kind == "round_start"] == [1, 2]


def test_a_suicide_can_be_a_rounds_first_death(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 10_000, (5, 5)),
        ("characterDeath", 20_000, (6, 7)),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    rows = {row["character"]: row for row in found["characters"]}
    assert (rows[5]["first_deaths"], rows[7]["first_deaths"]) == (1, 0)
    assert (rows[6]["first_kills"], rows[5]["kills"]) == (1, 0)
    assert found["kills_note"] == analyses.KILLS


def test_a_replay_whose_event_layouts_changed_still_gives_its_rounds(saved, tmp_path):
    # Every payload carries one more number than known, as after a patch that adds one.
    data = sample.info() + sample.chunk(sample.vrf.HEADER, sample.header())
    for group, at_ms, words in sample.TIMELINE:
        body = sample.payload(group, at_ms, (*words, 0))
        data += sample.chunk(sample.vrf.EVENT, sample.event(group, at_ms, body=body))
    (server.settings.replay_dir / "changed.vrf").write_bytes(data)

    found = ask(server.analyze_replay, path="changed.vrf")["data"]

    assert "failed" not in found
    rounds = found["results"]["rounds"]
    assert [row["round"] for row in rounds["rounds"]] == [1, 2, 3]
    assert rounds["rounds"][0]["kills"] == [{"at": 45.0}, {"at": 47.5}]
    assert rounds["rounds"][0]["ultimates"] == 1
    assert "characters" not in rounds and "characters_note" not in rounds
    assert "laid out differently" in found["problems"][0]


def test_a_match_over_an_hour_long_is_timed_in_hours(saved):
    (server.settings.replay_dir / "long.vrf").write_bytes(
        sample.replay(start=sample.info(length_ms=3_725_000))
    )

    found = ask(server.analyze_replay, path="long.vrf")["data"]
    listed = ask(server.list_local_replays)["data"]["replays"]

    assert found["results"]["summary"]["length"] == "1:02:05"
    assert {row["file"]: row.get("length") for row in listed}["long.vrf"] == "1:02:05"


def test_events_written_out_of_time_order_are_put_in_order(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 50_000, (7, 8)),
        ("characterDeath", 40_000, (9, 7)),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    assert [kill["at"] for kill in found["rounds"][0]["kills"]] == [39.0, 49.0]
    rows = {row["character"]: row for row in found["characters"]}
    assert (rows[9]["first_kills"], rows[7]["first_kills"]) == (1, 0)


def test_characters_with_as_many_kills_are_listed_fewest_deaths_first(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        *(
            ("characterDeath", 10_000 + i * 1_000, pair)
            for i, pair in enumerate([(1, 5), (2, 6), (7, 1), (5, 2), (6, 7), (1, 6), (2, 5)])
        ),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    # 7 has one kill like 5 and 6, but one death to their two.
    assert [row["character"] for row in found["characters"]] == [1, 2, 7, 5, 6]


def test_the_listing_falls_back_to_the_files_name_for_the_match_id(saved):
    (server.settings.replay_dir / f"{sample.MATCH_ID}.vrf").write_bytes(
        sample.replay(start=sample.info(name="Match"), head=sample.header(game_data=()))
    )

    row = ask(server.list_local_replays)["data"]["replays"][0]

    assert row["match_id"] == sample.MATCH_ID


def test_a_listed_file_too_short_to_be_a_replay_says_so(saved):
    (server.settings.replay_dir / "short.vrf").write_bytes(b"\xdd\xef\xf4\x43")

    rows = {row["file"]: row for row in ask(server.list_local_replays)["data"]["replays"]}

    assert rows["short.vrf"] == {
        **{key: rows["short.vrf"][key] for key in ("file", "path", "size_mb", "modified_at")},
        "readable": False,
        "note": "This file is too short to be a replay.",
    }


def test_a_file_that_trips_the_reader_does_not_take_the_listing_down(saved, monkeypatch):
    def trip(path):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(sample.vrf, "peek", trip)

    row = ask(server.list_local_replays)["data"]["replays"][0]

    assert row["note"] == "This file could not be read."


def test_only_the_rounds_asked_for_are_shown(saved):
    found = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf", rounds=[2])["data"]

    assert [row["round"] for row in found["results"]["rounds"]["rounds"]] == [2]
    assert [row["round"] for row in found["results"]["round_state"]["rounds"]] == [2]
    assert "note" not in found


def test_rounds_that_do_not_fit_are_left_off_with_a_note(saved, monkeypatch):
    monkeypatch.setattr(server, "ANSWER_BUDGET", 3_000)

    found = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    shown = [row["round"] for row in found["results"]["rounds"]["rounds"]]
    assert shown[0] == 1 and len(shown) < 3
    assert found["note"] == (
        f"Only rounds 1 to {shown[-1]} fit in this answer. Ask for the others with rounds."
    )


def test_a_summary_lists_at_most_twenty_kinds_of_event(match):
    made_up = tuple(ReplayEvent(round=1, time=0.0, kind=f"kind{n:02}") for n in range(25))

    kinds = analyses.Summary().analyze(dataclasses.replace(match, events=made_up))["events"]

    assert len(kinds) == 21
    assert kinds["other kinds"] == 5


def test_at_most_thirty_characters_are_listed(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        *(("characterDeath", 10_000 + n, (n, n + 1000)) for n in range(1, 41)),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    assert len(found["characters"]) == 30


def test_the_summary_counts_an_ultimate_once_and_no_one_gets_a_row(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterUltimateUsed", 20_000, (7,)),
        ("characterUltimateUsed", 20_060, (7,)),
        ("characterUltimateUsed", 30_000, (0,)),
        ("characterDeath", 40_000, (7, 8)),
    )
    match = read(tmp_path, sample.replay(timeline=timeline))

    summary = analyses.Summary().analyze(match)
    rounds = analyses.Rounds().analyze(match)

    assert summary["events"]["ultimate"] == 2
    assert rounds["rounds"][0]["ultimates"] == 2
    assert 0 not in {row["character"] for row in rounds["characters"]}


def test_a_death_is_traded_when_a_teammate_kills_the_killer_soon_after(tmp_path):
    # Who killed whom puts 1, 3 and 5 on one side and 2, 4 and 6 on the other.
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 10_000, (1, 2)),
        ("characterDeath", 13_000, (4, 1)),
        ("characterDeath", 20_000, (3, 4)),
        ("characterDeath", 22_000, (6, 3)),
        ("characterDeath", 30_000, (5, 6)),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    kills = found["rounds"][0]["kills"]
    # 1 died 7 seconds before 4 was killed, too late to count as a trade.
    assert [kill.get("traded_after") for kill in kills] == [3.0, None, 2.0, None, None]
    rows = {row["character"]: row for row in found["characters"]}
    assert {c: (rows[c]["deaths_traded"], rows[c]["trade_kills"]) for c in rows} == {
        1: (0, 0),
        2: (1, 0),
        3: (0, 0),
        4: (1, 1),
        5: (0, 0),
        6: (0, 1),
    }


def at(*kills):
    return tuple(
        ReplayEvent(round=1, time=float(time), kind="kill", detail={"killer": a, "victim": b})
        for time, a, b in kills
    )


def test_a_trade_needs_the_killer_killed_by_the_victims_own_side():
    cast = analyses.Cast(teams={1: "A", 3: "A", 2: "B", 4: "B"})
    # The killer of 2 is killed by his own teammate, and the killer of 4 by himself.
    events = at((10, 1, 2), (12, 3, 1), (20, 3, 4), (21, 3, 3))

    assert analyses._trades(events, cast) == {}


def test_a_trade_counts_only_within_five_seconds():
    cast = analyses.Cast(teams={1: "A", 2: "B", 4: "B"})

    assert list(analyses._trades(at((10, 1, 2), (15, 4, 1)), cast).values()) == [(5.0, 4)]
    assert analyses._trades(at((10, 1, 2), (15.1, 4, 1)), cast) == {}


def test_multi_kills_and_aces_are_counted_per_round(tmp_path):
    ace = tuple(("characterDeath", 10_000 + n * 1_000, (1, 10 + n)) for n in range(5))
    triple = tuple(("characterDeath", 70_000 + n * 1_000, (2, 20 + n)) for n in range(3))
    timeline = (
        ("roundStarted", 1_000, (0,)),
        *ace,
        ("roundStarted", 60_000, (1,)),
        *triple,
        ("characterDeath", 80_000, (1, 30)),
        ("characterDeath", 81_000, (1, 31)),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    assert found["rounds"][0]["multi_kill_players"] == [{"player": 1, "kills": 5}]
    assert found["rounds"][1]["multi_kill_players"] == [
        {"player": 2, "kills": 3},
        {"player": 1, "kills": 2},
    ]
    rows = {row["character"]: row for row in found["characters"]}
    assert (rows[1]["aces"], rows[1]["double_kills"], rows[1]["multi_kills"]) == (1, 1, 1)
    assert (rows[2]["triple_kills"], rows[2]["multi_kills"], rows[2]["aces"]) == (1, 1, 0)


def test_round_state_from_the_scoreboard_has_the_attackers_and_each_teams_buy(match):
    board = sample.scoreboard()
    board.round_log[0].attackers = "Red"
    board.round_log[0].players = [
        RoundPlayer(riot_id=sample.ACE, buy="full"),
        RoundPlayer(riot_id=sample.DEE, buy="full"),
        RoundPlayer(riot_id=sample.BEE, buy="eco"),
        RoundPlayer(riot_id=sample.CEE, buy="semi"),
    ]

    rows = analyses.RoundState().analyze(with_board(match, board))["rounds"]

    assert (rows[0]["attackers"], rows[0]["buys"]) == ("Red", {"Blue": "semi", "Red": "full"})
    assert "attackers" not in rows[1] and "buys" not in rows[1]


def test_round_state_without_the_scoreboard_has_no_sides_or_buys(match):
    rows = analyses.RoundState().analyze(match)["rounds"]

    assert all("attackers" not in row and "buys" not in row for row in rows)


def kill_event(time, killer, victim):
    return ReplayEvent(round=1, time=time, kind="kill", detail={"killer": killer, "victim": victim})


@pytest.mark.parametrize("shift", [-29.97, -30.04])
def test_a_scoreboard_clock_a_few_hundredths_off_still_lines_up(match, shift):
    cast = analyses.cast_of(with_board(match, sample.scoreboard(shift=shift)))

    assert (cast.names, cast.lined_up) == (sample.CHARACTER, 1.0)


# Kills a few seconds apart, unevenly, as in a real round.
UNEVEN = (0.0, 3.7, 7.9, 10.4, 14.3, 17.1, 20.2, 23.6, 26.9, 30.6)


def ten_kills(tmp_path, spike_death=False):
    """A round of ten kills between 1 and 3 on one side and 2 and 4 on the other."""
    pairs = [(1 if i % 2 == 0 else 3, 2 if i % 4 < 2 else 4) for i in range(10)]
    if spike_death:
        pairs[9] = (0, 2)
    timeline = (
        ("roundStarted", 1_000, (0,)),
        *(
            ("characterDeath", 10_000 + round(UNEVEN[i] * 1000), pair)
            for i, pair in enumerate(pairs)
        ),
    )
    names = {1: "One#AAA", 2: "Two#AAA", 3: "Three#AAA", 4: "Four#AAA"}
    kills = [
        # Tracker.gg gives the victim of a death to the spike as its killer.
        Kill(
            time=round(9.0 + UNEVEN[i] - 30, 1),
            killer=names[killer or victim],
            victim=names[victim],
        )
        for i, (killer, victim) in enumerate(pairs)
    ]
    return read(tmp_path, sample.replay(timeline=timeline)), names, kills


def scoreboard_of(names, kills):
    teams = {1: "Red", 3: "Red", 2: "Blue", 4: "Blue"}
    return MatchDetails(
        match_id=sample.MATCH_ID,
        map="Haven",
        players=[MatchPlayer(riot_id=name, team=teams[c]) for c, name in names.items()],
        round_log=[Round(round=1, kills=kills)],
    )


@pytest.mark.parametrize("listed", [9, 6])
def test_a_scoreboard_is_used_when_six_in_ten_of_the_kills_or_more_line_up(tmp_path, listed):
    match, names, kills = ten_kills(tmp_path)

    cast = analyses.cast_of(with_board(match, scoreboard_of(names, kills[:listed])))

    assert (cast.source, cast.lined_up) == ("scoreboard", listed / 10)
    assert cast.names == names


def test_a_death_to_the_spike_lines_up_with_the_scoreboards(tmp_path):
    # The replay gives it no killer.
    match, names, kills = ten_kills(tmp_path, spike_death=True)

    cast = analyses.cast_of(with_board(match, scoreboard_of(names, kills)))

    assert (cast.source, cast.lined_up) == ("scoreboard", 1.0)


def test_a_kill_more_than_a_second_off_the_rest_of_its_round_does_not_pair(tmp_path):
    match, names, kills = ten_kills(tmp_path)
    kills[5] = kills[5].model_copy(update={"time": kills[5].time + 1.5})

    cast = analyses.cast_of(with_board(match, scoreboard_of(names, kills)))

    assert (cast.source, cast.lined_up) == ("scoreboard", 0.9)
    assert cast.names == names


def test_a_scoreboard_with_half_the_kills_lined_up_is_not_used(tmp_path):
    match, names, kills = ten_kills(tmp_path)

    cast = analyses.cast_of(with_board(match, scoreboard_of(names, kills[:5])))

    assert (cast.source, cast.names) == ("kills", {})
    assert cast.note.startswith(
        "The saved scoreboard was not used, because only 50% of the replay's kills line up"
    )


def test_a_round_with_too_few_kills_to_tell_takes_the_clock_gap_of_the_others(match):
    # Round 1's second kill is 1.5 s off on the scoreboard, so each of its two kills
    # alone could set the gap between the clocks. Round 3 shows the usual gap.
    board = sample.scoreboard()
    first = board.round_log[0]
    late = first.kills[1].model_copy(update={"time": first.kills[1].time + 1.5})
    board.round_log[0] = first.model_copy(update={"kills": [first.kills[0], late]})

    cast = analyses.cast_of(with_board(match, board))

    assert cast.names == {101: sample.ACE, 102: sample.BEE, 103: sample.CEE, 104: sample.DEE}
    assert cast.lined_up == 0.8


def test_one_scoreboard_kill_pairs_with_one_replay_kill_only():
    mine = [kill_event(45.0, 101, 102), kill_event(45.1, 101, 104)]
    theirs = [Kill(time=15.0, killer=sample.ACE, victim=sample.BEE)]

    pairs = analyses._line_up(mine, theirs)

    assert [(event.detail["victim"], kill.victim) for event, kill in pairs] == [(102, sample.BEE)]


def test_between_shifts_that_pair_as_many_kills_the_closest_one_wins():
    mine = [kill_event(11.56, 1, 10), kill_event(11.75, 2, 11), kill_event(11.8, 3, 12)]
    theirs = [
        Kill(time=8.7, killer="K0", victim="V0"),
        Kill(time=8.64, killer="K1", victim="V1"),
        Kill(time=8.86, killer="K2", victim="V2"),
    ]

    pairs = analyses._line_up(mine, theirs)

    # The first shift tried pairs them otherwise, 0.69 s off in all; this one is 0.23 s off.
    assert [(event.time, theirs.index(kill)) for event, kill in pairs] == [
        (11.56, 1),
        (11.75, 2),
        (11.8, 0),
    ]


def test_two_kills_a_moment_apart_are_paired_by_who_was_in_them(tmp_path):
    # The scoreboard has the two kills of round 1 in the other order, a tenth of a second
    # apart. Rounds 2 to 5 show who is who.
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 78_165, (840, 622)),
        ("characterDeath", 78_226, (1358, 526)),
        ("roundStarted", 150_000, (1,)),
        ("characterDeath", 190_000, (840, 526)),
        ("roundStarted", 250_000, (2,)),
        ("characterDeath", 290_000, (1358, 622)),
        ("roundStarted", 350_000, (3,)),
        ("characterDeath", 390_000, (840, 622)),
        ("roundStarted", 450_000, (4,)),
        ("characterDeath", 490_000, (1358, 526)),
    )
    match = read(tmp_path, sample.replay(timeline=timeline))
    names = {840: "Kay#ONE", 622: "Vee#ONE", 1358: "Kay#TWO", 526: "Vee#TWO"}
    teams = {840: "Red", 1358: "Red", 622: "Blue", 526: "Blue"}

    def scored(time, killer, victim):
        return Kill(time=time, killer=names[killer], victim=names[victim])

    board = MatchDetails(
        match_id=sample.MATCH_ID,
        map="Haven",
        players=[MatchPlayer(riot_id=names[c], team=teams[c]) for c in names],
        round_log=[
            Round(round=1, kills=[scored(47.1, 1358, 526), scored(47.2, 840, 622)]),
            Round(round=2, kills=[scored(10.0, 840, 526)]),
            Round(round=3, kills=[scored(10.0, 1358, 622)]),
            Round(round=4, kills=[scored(10.0, 840, 622)]),
            Round(round=5, kills=[scored(10.0, 1358, 526)]),
        ],
    )
    first, second = [e for e in match.events if e.round == 1 and e.kind == "kill"]

    by_time = analyses._line_up([first, second], board.round_log[0].kills)
    cast = analyses.cast_of(with_board(match, board))

    # Going by the clock alone pairs them crosswise.
    assert [kill.killer for _, kill in by_time] == [names[1358], names[840]]
    assert cast.names == names
    assert (cast.kills[id(first)].killer, cast.kills[id(second)].killer) == (
        names[840],
        names[1358],
    )


def test_a_scoreboard_without_kills_round_by_round_is_not_used_and_says_why(match):
    empty = sample.scoreboard(rounds=[Round(round=1, winner="Red")])

    cast = analyses.cast_of(with_board(match, empty))
    rounds = analyses.Rounds().analyze(with_board(match, empty))

    assert cast.source == "kills"
    assert "because the scoreboard has no kills round by round" in cast.note
    assert rounds["names_note"] == cast.note


def test_a_replay_with_no_kills_it_can_read_does_not_use_the_scoreboard(tmp_path):
    odd = sample.event("characterDeath", 5_000, body=b"\0" * 8)
    data = sample.replay(
        timeline=(("roundStarted", 1_000, (0,)),), tail=sample.chunk(sample.vrf.EVENT, odd)
    )
    match = read(tmp_path, data)

    cast = analyses.cast_of(with_board(match))

    assert cast.source == "kills"
    assert "because the replay has no kills it can read" in cast.note


def test_a_player_killed_again_after_a_revive_is_not_counted_dead_twice(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 30_000, (1, 3)),
        ("characterDeath", 35_000, (1, 3)),
        ("characterDeath", 40_000, (2, 4)),
        ("roundStarted", 60_000, (1,)),
        ("characterDeath", 70_000, (1, 4)),
        ("characterDeath", 71_000, (3, 2)),
    )

    found = analyses.RoundState().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    first = found["rounds"][0]
    assert first["alive_after_each_kill"] == [
        {"at": 29.0, "Team 1": 2, "Team 2": 1},
        {"at": 39.0, "Team 1": 2, "Team 2": 0},
    ]
    assert (first["winner"], first["ending"]) == ("Team 1", "Elimination")


def test_a_player_with_two_characters_after_reconnecting_is_counted_once(tmp_path):
    timeline = (
        *sample.TIMELINE,
        ("roundStarted", 330_000, (3,)),
        ("characterDeath", 375_000, (105, 103)),
    )
    board = sample.scoreboard()
    board.round_log.append(
        Round(
            round=4,
            winner="Red",
            ending="Elimination",
            kills=[Kill(time=15.0, killer=sample.ACE, victim=sample.CEE)],
        )
    )
    match = with_board(read(tmp_path, sample.replay(timeline=timeline)), board)

    found = analyses.RoundState().analyze(match)

    assert analyses.cast_of(match).names[105] == sample.ACE
    assert found["teams"]["Red"] == [sample.ACE, sample.DEE]
    assert found["rounds"][3]["alive_after_each_kill"] == [{"at": 45.0, "Blue": 1, "Red": 2}]


def test_a_side_with_a_sixth_character_still_starts_a_round_with_five(tmp_path):
    # Who killed whom puts 1 to 6 on one side: one of them reconnected as a new character.
    timeline = (
        ("roundStarted", 1_000, (0,)),
        *(
            ("characterDeath", 10_000 + n * 1_000, pair)
            for n, pair in enumerate([(1, 7), (2, 8), (3, 9), (4, 10), (6, 11)])
        ),
        ("roundStarted", 60_000, (1,)),
        *(
            ("characterDeath", 70_000 + n * 1_000, pair)
            for n, pair in enumerate([(7, 2), (8, 3), (9, 4), (10, 5), (11, 1)])
        ),
    )

    found = analyses.RoundState().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    assert sorted(found["teams"]["Team 1"]) == [1, 2, 3, 4, 5, 6]
    second = found["rounds"][1]
    assert second["alive_after_each_kill"][-1] == {"at": 14.0, "Team 1": 0, "Team 2": 5}
    assert (second["winner"], second["ending"]) == ("Team 2", "Elimination")


def in_round(number, *kills):
    return tuple(
        ReplayEvent(round=number, time=float(time), kind="kill", detail={"killer": a, "victim": b})
        for time, a, b in kills
    )


def test_first_blood_is_not_a_team_kill_or_a_suicide(match):
    # 1, 3 and 5 are on one side, 2, 4 and 6 on the other. 3 kills himself in round 1,
    # and 5 kills 3 in round 2, before the other side's first kill.
    events = (
        *in_round(1, (1, 3, 3), (2, 6, 1)),
        *in_round(2, (1, 5, 3), (2, 4, 5)),
        *in_round(3, (1, 1, 2), (2, 3, 4), (3, 1, 4), (4, 3, 2)),
        *in_round(4, (1, 5, 2), (2, 1, 6), (3, 5, 6)),
    )
    played = dataclasses.replace(match, events=events)

    rows = analyses.RoundState().analyze(played)["rounds"]

    assert analyses.cast_of(played).teams == {
        1: "Team 1",
        3: "Team 1",
        5: "Team 1",
        2: "Team 2",
        4: "Team 2",
        6: "Team 2",
    }
    assert [row["first_blood"] for row in rows[:2]] == ["Team 2", "Team 2"]


def test_round_state_with_a_scoreboard_that_does_not_line_up_goes_by_the_replay(match):
    elsewhere = sample.scoreboard(
        rounds=[
            Round(
                round=1,
                winner="Red",
                ending="Elimination",
                attackers="Red",
                kills=[Kill(time=90.0, killer=sample.ACE, victim=sample.BEE)],
            )
        ]
    )

    found = analyses.RoundState().analyze(with_board(match, elsewhere))

    first = found["rounds"][0]
    assert found["teams_from"] == "who killed whom"
    assert "winner" not in first and "attackers" not in first
    assert first["ending"] == "Bomb detonated"


SPIKE_ROUNDS = (
    # A side wiped out before the spike went off.
    ("roundStarted", 1_000, (0,)),
    ("spikePlanted", 20_000, ()),
    ("characterDeath", 30_000, (1, 3)),
    ("characterDeath", 31_000, (2, 4)),
    ("spikeExploded", 60_000, ()),
    # A side wiped out before the spike was defused.
    ("roundStarted", 100_000, (1,)),
    ("spikePlanted", 120_000, ()),
    ("characterDeath", 130_000, (3, 1)),
    ("characterDeath", 131_000, (4, 2)),
    ("spikeDefused", 150_000, ()),
    # The last one dies only after the spike went off.
    ("roundStarted", 200_000, (2,)),
    ("spikePlanted", 220_000, ()),
    ("characterDeath", 230_000, (1, 3)),
    ("spikeExploded", 260_000, ()),
    ("characterDeath", 262_000, (2, 4)),
    # No spike and no side wiped out.
    ("roundStarted", 300_000, (3,)),
    ("characterDeath", 330_000, (1, 3)),
    ("characterDeath", 331_000, (4, 1)),
)


def test_without_a_scoreboard_the_spike_decides_the_rounds_it_can(tmp_path):
    found = analyses.RoundState().analyze(read(tmp_path, sample.replay(timeline=SPIKE_ROUNDS)))

    assert found["teams"] == {"Team 1": [1, 2], "Team 2": [3, 4]}
    assert [(row.get("winner"), row.get("ending")) for row in found["rounds"]] == [
        # Those wiped out before a detonation planted it, and won.
        ("Team 2", "Bomb detonated"),
        # Those wiped out before a defuse planted it, and lost.
        ("Team 2", "Bomb defused"),
        (None, "Bomb detonated"),
        (None, None),
    ]


def test_round_state_counts_only_the_players_in_the_game_that_round(match):
    board = sample.scoreboard()
    board.round_log[1].players = [
        RoundPlayer(riot_id=sample.ACE),
        RoundPlayer(riot_id=sample.DEE),
        RoundPlayer(riot_id=sample.BEE),
        RoundPlayer(riot_id=sample.CEE, away=True),
    ]

    rows = analyses.RoundState().analyze(with_board(match, board))["rounds"]

    assert rows[0]["alive_after_each_kill"][0] == {"at": 45.0, "Blue": 1, "Red": 2}
    assert rows[1]["alive_after_each_kill"] == [{"at": 35.0, "Blue": 1, "Red": 1}]


def test_a_team_kill_is_not_a_kill_in_the_counts_or_a_multi_kill(tmp_path):
    # Who killed whom puts 1, 3 and 5 on one side and 2, 4 and 6 on the other.
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterDeath", 10_000, (5, 3)),
        ("characterDeath", 12_000, (5, 2)),
        ("roundStarted", 60_000, (1,)),
        *(
            ("characterDeath", 70_000 + n * 1_000, pair)
            for n, pair in enumerate([(1, 2), (3, 4), (1, 4), (3, 2), (1, 6), (5, 6)])
        ),
    )

    found = analyses.Rounds().analyze(read(tmp_path, sample.replay(timeline=timeline)))

    assert "multi_kill_players" not in found["rounds"][0]
    rows = {row["character"]: row for row in found["characters"]}
    assert (rows[5]["kills"], rows[5]["double_kills"], rows[5]["first_kills"]) == (2, 0, 1)
    assert (rows[3]["deaths"], rows[3]["first_deaths"]) == (1, 1)


def test_ultimates_whose_character_could_not_be_read_are_counted_one_by_one(tmp_path):
    timeline = (
        ("roundStarted", 1_000, (0,)),
        ("characterUltimateUsed", 20_000, (0,)),
        ("characterUltimateUsed", 20_100, (0,)),
        ("characterUltimateUsed", 30_000, (7,)),
        ("characterUltimateUsed", 30_100, (7,)),
    )
    match = read(tmp_path, sample.replay(timeline=timeline))

    assert analyses.Rounds().analyze(match)["rounds"][0]["ultimates"] == 3
    assert analyses.Summary().analyze(match)["events"]["ultimate"] == 3


def without_positions():
    return sample.scoreboard(
        rounds=[Round(round=1, kills=[Kill(time=15.0, killer=sample.ACE, victim=sample.BEE)])]
    )


def test_line_of_sight_without_positions_names_the_tool_that_fetches_them(match):
    with pytest.raises(analyses.NotAvailable) as raised:
        analyses.LineOfSight().analyze(with_board(match, without_positions()))

    assert "get_sight_lines" in str(raised.value)
    assert "force_refresh=true" in str(raised.value)


def no_positions():
    with pytest.raises(sightlines.NoSightLines) as raised:
        sightlines.match_sight_lines(without_positions())
    return raised.value


def test_sight_lines_of_an_old_saved_scoreboard_say_to_fetch_it_again():
    loaded = server.Loaded(value={}, fetched_at=0.0, cached=True)

    assert server.why_no_sight_lines(no_positions(), loaded) == str(no_positions())
    assert "force_refresh=true" in str(no_positions())


def test_sight_lines_say_when_a_fresh_scoreboard_could_not_be_fetched():
    loaded = server.Loaded(
        value={}, fetched_at=0.0, cached=True, warning="Tracker.gg is busy.", stale=True
    )

    assert server.why_no_sight_lines(no_positions(), loaded) == (
        "The saved scoreboard of this match has no positions, and a fresh copy could not be "
        "fetched: Tracker.gg is busy."
    )


def test_sight_lines_say_when_tracker_gg_itself_has_no_positions():
    loaded = server.Loaded(value={}, fetched_at=0.0, cached=False)

    assert server.why_no_sight_lines(no_positions(), loaded) == (
        "Tracker.gg has no positions for this match, so sight lines cannot be worked out."
    )


def test_sight_lines_pass_other_problems_on_as_they_are():
    problem = sightlines.NoSightLines("Narnia has no floor drawing here to judge sight by.")
    loaded = server.Loaded(value={}, fetched_at=0.0, cached=False)

    assert server.why_no_sight_lines(problem, loaded) == str(problem)


def fetched(monkeypatch, board=None, failure=None):
    """tracker.gg's answer for the match, and the list of times it was asked."""
    asked = []

    async def fetch_match(match_id):
        asked.append(match_id)
        if failure:
            raise failure
        return board

    monkeypatch.setattr(server.tracker, "fetch_match", fetch_match)
    return asked


def test_sight_lines_fetch_a_saved_scoreboard_again_when_asked(saved, monkeypatch):
    saved(without_positions())
    asked = fetched(monkeypatch, sample.scoreboard())

    data = ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID, force_refresh=True)["data"]

    assert asked == [sample.MATCH_ID]
    assert [row["killer"] for row in data["kills"]] == [sample.ACE, sample.CEE]


def test_sight_lines_say_why_when_a_fresh_copy_could_not_be_fetched(saved, monkeypatch):
    saved(without_positions())
    fetched(monkeypatch, failure=server.TransientError("Tracker.gg is busy."))

    with pytest.raises(ToolError, match="a fresh copy could not be fetched: Tracker.gg is busy"):
        ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID, force_refresh=True)


def test_sight_lines_of_a_match_tracker_gg_has_no_positions_for_say_so(saved, monkeypatch):
    fetched(monkeypatch, without_positions())

    with pytest.raises(ToolError, match="Tracker.gg has no positions for this match"):
        ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID)


def test_sight_lines_of_a_match_without_rounds_say_so(saved):
    saved(MatchDetails(match_id=sample.MATCH_ID, map="Haven", round_log=[]))

    with pytest.raises(ToolError, match="Tracker.gg has no round-by-round data for this match"):
        ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID)


def test_sight_lines_for_some_rounds_still_total_every_kill(saved):
    saved(sample.scoreboard())

    data = ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID, rounds=[2])["data"]

    # Round 2's kill has no positions, so none of its kills can be listed.
    assert data.get("kills", []) == []
    assert {row["riot_id"] for row in data["players"]} == {sample.ACE, sample.BEE, sample.CEE}
    assert "note" not in data


def test_sight_lines_for_a_round_not_played_say_which_were(saved):
    saved(sample.scoreboard())

    data = ask(server.get_sight_lines, match_id_or_url=sample.MATCH_ID, rounds=[9])["data"]

    assert data["note"] == "No such round. This match has rounds 1 to 3."


def test_analysing_rounds_not_in_the_replay_says_which_are(saved):
    found = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf", rounds=[9])["data"]

    assert found["note"] == "No such round. This replay has rounds 1 to 3."


def test_analysing_a_replay_without_its_scoreboard_is_only_partly_answered(saved):
    found = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    assert found["status"] == "partial"
    assert "rounds" in found["results"] and "round_state" in found["results"]
