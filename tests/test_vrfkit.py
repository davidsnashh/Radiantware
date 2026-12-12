"""Reading a replay's network data with vrfkit, and what the replay tools make of it."""

import asyncio
import json
import math
import os
import stat
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import sample_maps
import sample_replays as sample
from mcp.server.mcpserver.exceptions import ToolError

import server
from scraper import replay, replay_movement, sight, vrfkit
from scraper import replay_analyses as analyses
from scraper.replay import ReplayEvent
from scraper.vrfkit import Network, Smoke, Track, find

at = sample_maps.at
ROOMS = sample_maps.drawn()


def track(points, step=vrfkit.STEP_MS, start=0):
    """A track through (x, y, yaw) points, one per step, at floor height."""
    count = len(points)
    return Track(
        t=np.arange(count, dtype=float) * step + start,
        x=np.array([p[0] for p in points], dtype=float),
        y=np.array([p[1] for p in points], dtype=float),
        z=np.zeros(count),
        yaw=np.array([p[2] for p in points], dtype=float),
        pitch=np.zeros(count),
    )


def toward(source, target):
    return math.degrees(math.atan2(target[1] - source[1], target[0] - source[0]))


def standing(where, yaw, seconds=12):
    return track([(where[0], where[1], yaw)] * int(seconds * 1000 / vrfkit.STEP_MS))


def kill(at_s, killer=1, victim=2, round_number=1):
    return ReplayEvent(
        round=round_number,
        time=at_s,
        kind="kill",
        detail={"killer": killer, "victim": victim},
        at=at_s,
    )


# The tables vrfkit writes.


def write_export(folder, players, movement, actors=()):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(
        json.dumps({"replay_version": "5.3.2", "players": players})
    )
    columns = ["time_ms", "character_net_guid", "pos_x", "pos_y", "pos_z", "yaw", "pitch"]
    pq.write_table(
        pa.table({name: [row[i] for row in movement] for i, name in enumerate(columns)}),
        folder / "movement.parquet",
    )
    names = ["time_ms", "actor_net_guid", "event", "class_path", "spawn_x", "spawn_y"]
    rows = list(actors) or [(0, 0, "open", "/Game/Other.Other_C", 0.0, 0.0)]
    pq.write_table(
        pa.table({name: [row[i] for row in rows] for i, name in enumerate(names)}),
        folder / "actors.parquet",
    )
    return folder


PLAYERS = [
    {"subject": "aaa", "character_net_guid": 101, "character_net_guids": [101]},
    {"subject": "bbb", "character_net_guid": 102, "character_net_guids": [102, 202]},
]


def test_the_tables_give_each_characters_account_track_and_the_smokes(tmp_path):
    movement = [
        (10, 101, 100.0, 200.0, 50.0, 90.0, 350.0),
        (30, 101, 110.0, 200.0, 50.0, 91.0, 10.0),
        (60, 101, 120.0, 200.0, 50.0, 92.0, 0.0),
        (60, 102, -60000.0, 0.0, -49900.0, 0.0, 0.0),
        (70, 102, 300.0, 300.0, 0.0, 180.0, 0.0),
        (70, 999, 1.0, 1.0, 1.0, 0.0, 0.0),
    ]
    actors = [
        (
            1000,
            7,
            "open",
            "/Game/A/GameObject_Wushu_4_SmokeZone.GameObject_Wushu_4_SmokeZone_C",
            5.0,
            6.0,
        ),
        (1000, 8, "open", "/Game/A/Projectile_Wushu_4_Smoke.Projectile_Wushu_4_Smoke_C", 1.0, 1.0),
        (
            2000,
            9,
            "open",
            "/Game/A/GameObject_Wraith_E_Smoke.GameObject_Wraith_E_Smoke_C",
            7.0,
            8.0,
        ),
        (4500, 7, "close", None, None, None),
        (9000, 10, "close", None, None, None),
    ]
    out = write_export(tmp_path / "out", PLAYERS, movement, actors)

    found = vrfkit.read(out)

    assert found.subjects == {101: "aaa", 102: "bbb", 202: "bbb"}
    assert found.version == "5.3.2"
    first = found.tracks[101]
    # One sample per 50 ms step, the last of each; a pitch over 180 is a downward look.
    assert first.t.tolist() == [30.0, 60.0]
    assert first.pitch.tolist() == [10.0, 0.0]
    # The far-below spot a hidden character is parked at is not a position.
    assert found.tracks[102].t.tolist() == [70.0]
    assert 999 not in found.tracks
    assert found.smokes == [
        Smoke(
            x=5.0,
            y=6.0,
            radius=335.0,
            start_ms=1000,
            end_ms=4500,
            kind="GameObject_Wushu_4_SmokeZone",
        ),
        Smoke(
            x=7.0, y=8.0, radius=425.0, start_ms=2000, end_ms=9000, kind="GameObject_Wraith_E_Smoke"
        ),
    ]


def test_a_track_finds_the_last_sample_at_or_before_a_moment():
    found = track([(0, 0, 0)] * 3)

    assert (found.index(0), found.index(120), found.index(-1)) == (0, 2, None)
    assert found.index(1_000) is None
    assert found.index(1_000, within_ms=2_000) == 2


# Finding and running vrfkit.


def program(folder, body):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "vrfkit"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="a shell script stands in for vrfkit"
)


# conftest stands in for vrfkit.find in the other tests; find, imported above, is the real one.
@posix_only
def test_vrfkit_is_found_in_the_settings_then_on_the_path_then_in_the_project(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    built = program(tmp_path / "project" / ".tools" / "vrfkit" / "target" / "release", "")
    own = program(tmp_path / "own", "")

    assert find(None, tmp_path / "project") == built
    assert find(own, tmp_path / "project") == own
    assert find(None, tmp_path / "elsewhere") is None
    own.chmod(0o644)
    assert find(own, tmp_path / "elsewhere") is None


@posix_only
def test_vrfkit_says_its_version(tmp_path):
    assert vrfkit.version(program(tmp_path, 'echo "vrfkit 0.7.0"\n')) == "0.7.0"
    assert vrfkit.version(program(tmp_path / "broken", "exit 3\n")) == ""


@posix_only
def test_a_replay_is_exported_once_and_the_tables_are_kept(tmp_path):
    template = write_export(tmp_path / "template", PLAYERS, [(0, 101, 0.0, 0.0, 0.0, 0.0, 0.0)])
    runs = tmp_path / "runs"
    fake = program(
        tmp_path / "bin", f'echo run >> "{runs}"\nmkdir -p "$4"\ncp -R "{template}"/. "$4"\n'
    )
    replay_file = tmp_path / "match.vrf"
    replay_file.write_bytes(b"one")

    first = vrfkit.export(fake, replay_file, tmp_path / "store")
    again = vrfkit.export(fake, replay_file, tmp_path / "store")
    replay_file.write_bytes(b"two")
    changed = vrfkit.export(fake, replay_file, tmp_path / "store")

    assert first == again != changed
    assert runs.read_text().count("run") == 2
    assert vrfkit.read(first).subjects[101] == "aaa"


@posix_only
def test_vrfkit_failing_on_a_replay_says_why(tmp_path):
    fake = program(
        tmp_path / "bin", 'echo "reading..."\necho "error: unsupported build 99.01" >&2\nexit 1\n'
    )
    replay_file = tmp_path / "match.vrf"
    replay_file.write_bytes(b"x")

    with pytest.raises(
        vrfkit.VrfkitError, match="could not read match.vrf: unsupported build 99.01"
    ):
        vrfkit.export(fake, replay_file, tmp_path / "store")


@posix_only
def test_vrfkit_taking_too_long_is_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(vrfkit, "_TIMEOUT_S", 1)
    replay_file = tmp_path / "match.vrf"
    replay_file.write_bytes(b"x")

    with pytest.raises(vrfkit.VrfkitError, match="was stopped"):
        vrfkit.export(program(tmp_path / "bin", "sleep 5\n"), replay_file, tmp_path / "store")


def test_only_the_most_recently_used_exports_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(vrfkit, "_KEEP", 2)
    store = tmp_path / "store"
    for age, name in enumerate(["newest", "middle", "oldest", ".staging-left-over"]):
        (store / name).mkdir(parents=True)
        os.utime(store / name, (10_000 - age * 4_000, 10_000 - age * 4_000))

    vrfkit._prune(store)

    assert sorted(entry.name for entry in store.iterdir()) == ["middle", "newest"]


# Sight before a kill.


def network(*tracks, smokes=()):
    return Network(subjects={}, tracks=dict(enumerate(tracks, start=1)), smokes=list(smokes))


def test_a_kill_in_the_open_says_who_saw_whom_and_where_each_aimed():
    me, them = at(2, 2), at(2, 12)
    found = network(standing(me, toward(me, them) + 2), standing(them, toward(them, me) + 30))

    row = replay_movement.kill_sight(kill(10.0), found, ROOMS)

    assert row["distance_m"] == 10.0
    assert row["wall_between"] is False
    assert row["victim_faced_killer"] is True
    assert row["line_open_for"] == 10.0
    assert (row["killer_aim_off_deg"], row["victim_aim_off_deg"]) == (2.0, 30.0)
    assert row["saw_first"] == "both"


def test_the_one_who_turns_towards_the_other_first_saw_first():
    me, them = at(2, 2), at(2, 12)
    away = toward(them, me) + 180
    turning = [(them[0], them[1], away)] * 180 + [(them[0], them[1], toward(them, me))] * 21
    found = network(standing(me, toward(me, them)), track(turning))

    row = replay_movement.kill_sight(kill(10.0), found, ROOMS)

    assert row["saw_first"] == "killer"
    assert row["killer_saw_victim_for"] == 10.0
    assert row["victim_saw_killer_for"] == 1.0


def test_a_victim_who_never_turned_round_never_saw_the_killer():
    me, them = at(2, 2), at(2, 12)
    found = network(standing(me, toward(me, them)), standing(them, toward(them, me) + 180))

    row = replay_movement.kill_sight(kill(10.0), found, ROOMS)

    assert (row["victim_faced_killer"], row["victim_saw_killer_for"]) == (False, 0.0)
    assert row["saw_first"] == "killer"


def test_a_wall_between_them_is_no_sight_line():
    me, them = at(2, 5), at(13, 5)
    found = network(standing(me, toward(me, them)), standing(them, toward(them, me)))

    row = replay_movement.kill_sight(kill(10.0), found, ROOMS)

    assert row["wall_between"] is True
    assert "saw_first" not in row
    assert row["victim_saw_killer_for"] == 0.0


def test_a_smoke_blocks_the_line_while_it_is_up():
    me, them = at(2, 2), at(2, 12)
    middle = at(2, 7)
    smoke = Smoke(x=middle[0], y=middle[1], radius=150, start_ms=0, end_ms=8_000, kind="Smoke")
    found = network(
        standing(me, toward(me, them)), standing(them, toward(them, me)), smokes=[smoke]
    )

    row = replay_movement.kill_sight(kill(10.0), found, ROOMS)

    # Up until 8 seconds in: the line opened the step after it came down.
    assert row["wall_between"] is False
    assert row["line_open_for"] == 1.95


def test_a_kill_without_both_tracks_or_by_no_one_has_no_sight():
    me = at(2, 2)
    found = network(standing(me, 0))

    assert replay_movement.kill_sight(kill(10.0), found, ROOMS) is None
    assert replay_movement.kill_sight(kill(10.0, killer=0, victim=1), found, ROOMS) is None
    assert replay_movement.kill_sight(kill(10.0, killer=1, victim=1), found, ROOMS) is None


def test_many_sight_lines_at_once_agree_with_one_at_a_time():
    # Off the middle of each pixel, so that no line runs exactly through a pixel's corner,
    # which the pixel walk counts as touching both pixels beside it.
    places = [
        ((row + 0.31) * 100, (column + 0.57) * 100)
        for column in (1, 4, 7, 9, 13)
        for row in (1, 5, 7, 10, 14)
    ]
    a = np.array([p for p in places for _ in places])
    b = np.array([q for _ in places for q in places])
    walked = [float(sight.clear_line(ROOMS, tuple(p), tuple(q))) for p, q in zip(a, b, strict=True)]

    fine = sight.clear_lines(ROOMS, a, b, step=0.01)
    rough = sight.clear_lines(ROOMS, a, b)

    assert fine.tolist() == walked
    # Sampled every quarter pixel, a line that only clips a wall pixel's corner can pass.
    differ = [i for i, (x, y) in enumerate(zip(rough, walked, strict=True)) if x != y]
    assert len(differ) <= len(walked) * 0.03
    assert all((rough[i], walked[i]) == (1.0, 0.0) for i in differ)


# How players moved.


def test_movement_counts_distance_and_time_only_while_alive():
    walk = [(at(1, 1)[0] + step * 10, at(1, 1)[1], 0) for step in range(100)]
    events = {
        1: [
            ReplayEvent(round=1, time=0.0, kind="round_start", at=0.0),
            kill(3.0, killer=2, victim=1),
        ]
    }

    moved = replay_movement.movement(network(track(walk)), ROOMS, events, ended_at=10.0)

    # Ten cm a step for the three seconds before the death.
    assert moved[1]["distance_m"] == 6
    assert moved[1]["seconds_alive"] == 3


def test_a_jump_far_across_the_map_between_two_samples_is_not_walking():
    hop = [(at(1, 1)[0], at(1, 1)[1], 0)] * 10 + [(at(14, 14)[0], at(14, 14)[1], 0)] * 10
    events = {1: [ReplayEvent(round=1, time=0.0, kind="round_start", at=0.0)]}

    moved = replay_movement.movement(network(track(hop)), ROOMS, events, ended_at=1.0)

    assert moved[1]["distance_m"] == 0


# What the tools answer with vrfkit's data.


@pytest.fixture
def match(tmp_path):
    path = tmp_path / f"{sample.MATCH_ID}.vrf"
    path.write_bytes(sample.replay())
    return replay.parser.parse(replay.open_replay(path.name, tmp_path))


def haven_network():
    """Characters 101 to 104 of the sample replay, standing still on Haven, facing each other."""
    spots = {101: sample.COURTYARD, 102: sample.B_SITE, 103: sample.WINDOW, 104: sample.A_SITE}
    tracks = {}
    for character, where in spots.items():
        other = sample.B_SITE if where != sample.B_SITE else sample.COURTYARD
        tracks[character] = standing(where, toward(where, other), seconds=300)
    return Network(
        subjects={
            101: "11111111-1111-1111-1111-111111111111",
            102: "22222222-2222-2222-2222-222222222222",
        },
        tracks=tracks,
    )


def test_with_vrfkit_each_character_has_its_agent_without_the_scoreboard(match):
    found = analyses.cast_of(replace(match, network=haven_network()))

    assert found.agents == {101: "Jett", 102: "Sova"}
    assert found.names == {}


def test_with_vrfkit_kill_rows_say_who_saw_first(match):
    rows = analyses.Rounds().analyze(replace(match, network=haven_network()))["rounds"]

    first = rows[0]["kills"][0]
    assert set(first) >= {"distance_m", "victim_faced_killer", "saw_first"}
    assert first["distance_m"] == 25.2


def test_with_vrfkit_line_of_sight_comes_from_the_replay(match):
    found = analyses.LineOfSight().analyze(replace(match, network=haven_network()))

    assert found["source"] == "the replay's own positions, read by vrfkit"
    ace = next(row for row in found["players"] if row["character"] == 101)
    assert ace["kills"] == 1
    assert "median_aim_off_deg" in ace


def test_movement_needs_vrfkit(match):
    with pytest.raises(analyses.NotAvailable, match="vrfkit"):
        analyses.Movement().analyze(match)


def test_movement_with_vrfkit_says_where_everyone_was_at_each_plant(match):
    found = analyses.Movement().analyze(replace(match, network=haven_network()))

    assert {row["character"] for row in found["players"]} == {101, 102, 103, 104}
    first = found["at_plants"][0]
    # Round 1's plant came after 102 and 101 died.
    assert first["round"] == 1
    assert sorted(place for places in first["places"].values() for place in places) == [
        "A Site",
        "Mid Window",
    ]


def test_sight_lines_of_a_replay_need_positions_from_somewhere(match):
    with pytest.raises(analyses.NotAvailable):
        analyses.sight_lines(match)


def test_sight_lines_of_a_replay_list_every_kill_with_vrfkit(match):
    found = analyses.sight_lines(replace(match, network=haven_network()), rounds=[1])

    assert [(row["round"], row["killer"], row["victim"]) for row in found["kills"]] == [
        (1, 101, 102),
        (1, 103, 101),
    ]
    assert "killer_aim_off_deg" in found["kills"][0]


def replace(match, **changes):
    import dataclasses

    return dataclasses.replace(match, **changes)


@pytest.fixture
def replays_here(tmp_path, monkeypatch):
    folder = tmp_path / "replays"
    folder.mkdir()
    (folder / f"{sample.MATCH_ID}.vrf").write_bytes(sample.replay())
    monkeypatch.setattr(server.settings, "replay_dir", folder)
    monkeypatch.setattr(server.settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(server.settings, "vrfkit", None)
    monkeypatch.setattr(server, "BASE_DIR", tmp_path / "no-project")
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    return folder


def ask(tool, **arguments):
    return asyncio.run(tool(**arguments)).structured_content


def test_without_vrfkit_the_tools_say_it_was_not_used(replays_here):
    data = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    assert data["vrfkit"]["used"] == "no"
    assert data["vrfkit"]["why"].startswith("vrfkit is not set up: build it as the README says")
    assert '"vrfkit" in this answer says why' in data["not_available"]["movement"]


def test_replay_sight_lines_without_vrfkit_or_a_scoreboard_say_what_is_missing(replays_here):
    with pytest.raises(ToolError, match="vrfkit was not used: vrfkit is not set up"):
        ask(server.get_replay_sight_lines, path=f"{sample.MATCH_ID}.vrf")


def test_replay_sight_lines_for_a_player_need_the_scoreboard(replays_here):
    with pytest.raises(ToolError, match="riot_id needs the match's scoreboard saved"):
        ask(server.get_replay_sight_lines, path=f"{sample.MATCH_ID}.vrf", riot_id="Ace#AAA")


@posix_only
def test_with_vrfkit_set_the_tools_use_it(replays_here, tmp_path, monkeypatch):
    movement = [
        (t, character, x, y, 0.0, toward((x, y), sample.B_SITE), 0.0)
        for t in range(0, 300_000, 50)
        for character, (x, y) in {101: sample.COURTYARD, 102: sample.B_SITE}.items()
    ]
    template = write_export(
        tmp_path / "template",
        PLAYERS[:1] + [{"subject": "bbb", "character_net_guid": 102}],
        movement,
    )
    fake = program(
        tmp_path / "bin",
        f'if [ "$1" = "--version" ]; then echo "vrfkit 0.7.0"; exit 0; fi\n'
        f'/bin/mkdir -p "$4"\n/bin/cp -R "{template}"/. "$4"\n',
    )
    monkeypatch.setattr(server.settings, "vrfkit", fake)

    data = ask(server.analyze_replay, path=f"{sample.MATCH_ID}.vrf")["data"]

    assert data["vrfkit"] == {"used": "yes", "version": "0.7.0"}
    assert (
        data["results"]["line_of_sight"]["source"] == "the replay's own positions, read by vrfkit"
    )
    assert (tmp_path / "data" / "replay-exports").is_dir()


SAMPLE = os.environ.get("TRN_TEST_VRFKIT_SAMPLE")


@pytest.mark.skipif(
    not SAMPLE, reason="set TRN_TEST_VRFKIT_SAMPLE to a real .vrf to run vrfkit on it"
)
def test_a_real_replay_through_the_real_vrfkit(tmp_path):
    program_path = find(None, Path(server.BASE_DIR))
    assert program_path, "vrfkit is not built"
    out = vrfkit.export(program_path, Path(SAMPLE), tmp_path / "store")
    found = vrfkit.read(out)

    assert len(found.tracks) >= 10
    assert all(len(t.t) > 1000 for t in found.tracks.values())
