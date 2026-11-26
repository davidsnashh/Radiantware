"""Replay files: finding them works, reading them is a documented placeholder."""

import asyncio
import os

import pytest
from mcp.server.mcpserver.exceptions import ToolError

import server
from scraper import TrackerError, replay
from scraper.replay import ReplayError, ReplayNotSupportedError


def write(folder, name, size=1_500_000, changed=None):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"\0" * size)
    if changed is not None:
        os.utime(path, (changed, changed))
    return path


@pytest.fixture
def replays_here(tmp_path, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", tmp_path)
    return tmp_path


def call(tool, **arguments):
    return asyncio.run(tool(**arguments)).structured_content


def test_replay_files_are_listed_newest_first(tmp_path):
    write(tmp_path, "older.vrf", changed=1_000)
    write(tmp_path, "newest.dem", changed=3_000)
    write(tmp_path, "middle.VRF", changed=2_000)

    assert [found.path.name for found in replay.find_replays(tmp_path)] == [
        "newest.dem",
        "middle.VRF",
        "older.vrf",
    ]


def test_other_files_and_folders_are_not_replays(tmp_path):
    write(tmp_path, "notes.txt")
    write(tmp_path, "clip.mp4")
    (tmp_path / "folder.vrf").mkdir()

    assert replay.find_replays(tmp_path) == []


def test_no_folder_means_no_replays(tmp_path):
    assert replay.find_replays(None) == []
    assert replay.find_replays(tmp_path / "missing") == []


def test_a_replay_is_described_by_name_path_size_and_date(tmp_path):
    path = write(tmp_path, "match.vrf", size=2_340_000, changed=1_800_000_000)

    assert replay.find_replays(tmp_path)[0].describe() == {
        "file": "match.vrf",
        "path": str(path),
        "size_mb": 2.3,
        "modified_at": "2027-01-15T08:00:00+00:00",
    }


def test_the_games_own_folder_is_only_known_on_windows(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\brim\AppData\Local")
    monkeypatch.setattr(replay.sys, "platform", "darwin")
    assert replay.default_folder() is None

    monkeypatch.setattr(replay.sys, "platform", "win32")
    assert replay.default_folder().parts[-3:] == ("VALORANT", "Saved", "Demos")

    monkeypatch.delenv("LOCALAPPDATA")
    assert replay.default_folder() is None


def test_a_replay_path_has_to_be_a_replay_file_that_exists(tmp_path):
    path = write(tmp_path, "match.vrf")

    assert replay.open_replay(str(path)).path == path
    with pytest.raises(ReplayError, match="There is no replay file"):
        replay.open_replay(str(tmp_path / "gone.vrf"))
    with pytest.raises(ReplayError, match="is not a replay file"):
        replay.open_replay(str(write(tmp_path, "notes.txt")))


def test_a_replay_somewhere_else_is_refused_as_local_only():
    with pytest.raises(ReplayError, match="Other players' replays cannot be fetched"):
        replay.open_replay("https://tracker.gg/valorant/match/123.vrf")


def test_reading_a_replay_is_not_built_and_says_what_to_use_instead(tmp_path):
    found = replay.open_replay(str(write(tmp_path, "match.vrf")))

    with pytest.raises(ReplayNotSupportedError, match="get_match_rounds"):
        replay.parser.parse(found)
    assert issubclass(ReplayNotSupportedError, TrackerError)


def test_the_planned_analyses_say_what_they_will_answer():
    assert [plan.name for plan in replay.PLANNED] == ["round_state", "line_of_sight", "utility"]
    for plan in replay.PLANNED:
        described = plan.describe()
        assert described["analysis"] == plan.name
        assert described["will_answer"] and described["needs"]


def test_listing_replays_tells_what_is_here_and_that_analysis_is_not(replays_here):
    write(replays_here, "match.vrf", changed=1_800_000_000)

    answer = call(server.list_local_replays)

    assert "meta" not in answer
    data = answer["data"]
    assert (data["folder"], data["count"]) == (str(replays_here), 1)
    assert data["replays"][0]["file"] == "match.vrf"
    assert data["analysis_available"] is False
    assert replay.LOCAL_ONLY in data["limitations"]
    assert "note" not in data


def test_listing_an_empty_folder_says_how_replays_get_there(replays_here):
    data = call(server.list_local_replays)["data"]

    assert data["count"] == 0
    assert "downloaded in the game" in data["note"]


def test_listing_without_a_folder_says_how_to_set_one(monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", None)
    monkeypatch.setattr(replay.sys, "platform", "darwin")

    data = call(server.list_local_replays)["data"]

    assert "folder" not in data
    assert "TRN_REPLAY_DIR" in data["note"]


def test_analysing_a_replay_answers_not_implemented_with_the_plan(replays_here):
    path = write(replays_here, "match.vrf")
    questions = ["Where did I die most?"]

    data = call(server.analyze_replay, path=str(path), questions=questions)["data"]

    assert data["status"] == "not_implemented"
    assert data["replay"]["file"] == "match.vrf"
    assert data["questions"] == questions
    assert [plan["analysis"] for plan in data["planned"]] == [
        "round_state",
        "line_of_sight",
        "utility",
    ]
    assert "get_match_rounds" in data["meanwhile"]
    assert data["limitations"] == [replay.LOCAL_ONLY, replay.UNDOCUMENTED]


def test_analysing_without_questions_returns_an_empty_list(replays_here):
    path = write(replays_here, "match.vrf")

    assert call(server.analyze_replay, path=str(path))["data"]["questions"] == []


def test_utility_effectiveness_names_the_questions_it_will_answer(replays_here):
    path = write(replays_here, "match.vrf")

    data = call(server.get_utility_effectiveness, path=str(path))["data"]

    assert data["status"] == "not_implemented"
    assert [plan["analysis"] for plan in data["planned"]] == ["utility"]
    answers = " ".join(data["planned"][0]["will_answer"])
    assert "flashes blinded an enemy" in answers
    assert "followed by a kill" in answers


@pytest.mark.parametrize("tool", [server.analyze_replay, server.get_utility_effectiveness])
def test_a_replay_that_is_not_on_this_computer_is_a_clear_error(tool, replays_here):
    with pytest.raises(ToolError, match="Replays are local only"):
        call(tool, path=str(replays_here / "someone-elses.vrf"))


def test_a_replay_path_may_start_with_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    path = write(tmp_path / "replays", "match.vrf")

    assert replay.open_replay("~/replays/match.vrf").path == path


def test_a_replay_named_from_the_working_folder_is_answered_with_its_whole_path(
    tmp_path, monkeypatch
):
    path = write(tmp_path, "match.vrf")
    monkeypatch.chdir(tmp_path)

    assert replay.open_replay("match.vrf").path == path


@pytest.mark.parametrize(
    "path", ["~nosuchuser/match.vrf", "bad\0name.vrf", "", "x" * 5000 + ".vrf"]
)
def test_a_path_that_cannot_be_used_is_a_short_clear_error(path):
    with pytest.raises(ReplayError) as refused:
        replay.open_replay(path)

    assert len(str(refused.value)) < 700


@pytest.mark.parametrize("tool", [server.analyze_replay, server.get_utility_effectiveness])
def test_a_path_that_cannot_be_used_is_not_an_unexpected_error(tool):
    with pytest.raises(ToolError) as refused:
        call(tool, path="~nosuchuser/match.vrf")

    assert "Unexpected" not in str(refused.value)
    assert "is not a path that can be used" in str(refused.value)


def test_a_replay_folder_that_is_missing_is_reported_as_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", tmp_path / "nowhere")

    data = call(server.list_local_replays)["data"]

    assert data["count"] == 0
    assert "does not exist" in data["note"]


def test_a_replay_folder_that_is_a_file_is_reported_as_one(tmp_path, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", write(tmp_path, "match.vrf"))

    assert "is not a folder" in call(server.list_local_replays)["data"]["note"]


def test_a_replay_folder_that_may_not_be_read_is_a_clear_error(replays_here, monkeypatch):
    def refuse(folder):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(type(replays_here), "iterdir", refuse)

    with pytest.raises(ToolError, match="cannot be read"):
        call(server.list_local_replays)


def test_the_replay_tools_are_marked_as_working_on_this_computer_only():
    tools = {tool.name: tool.annotations for tool in asyncio.run(server.mcp.list_tools())}

    for name in ("list_local_replays", "analyze_replay", "get_utility_effectiveness"):
        assert (tools[name].read_only_hint, tools[name].open_world_hint) == (True, False)
    assert tools["get_player_overview"].open_world_hint is True


def test_a_long_list_of_replays_is_cut_to_fit_and_says_so(replays_here):
    for number in range(400):
        write(replays_here, f"match-{number:03}.vrf", size=10, changed=1_800_000_000 + number)

    data = call(server.list_local_replays)["data"]

    assert data["count"] == 400
    assert 0 < len(data["replays"]) < 400
    assert data["replays"][0]["file"] == "match-399.vrf"
    assert data["note"] == (
        f"Only the newest {len(data['replays'])} of the 400 replay files are listed."
    )


@pytest.mark.parametrize(
    "path",
    [r"\\server\share\match.vrf", "//server/share/match.vrf", r"\\?\UNC\server\share\match.vrf"],
)
def test_a_path_on_another_computer_is_refused_without_looking_at_it(path, monkeypatch):
    def looked(*args):
        raise AssertionError("the path was looked at")

    monkeypatch.setattr(replay, "_replay_file", looked)

    with pytest.raises(ReplayError, match="is on another computer"):
        replay.open_replay(path)


def test_a_link_to_another_computer_is_neither_listed_nor_opened(tmp_path):
    folder = tmp_path / "replays"
    folder.mkdir()
    real = write(tmp_path, "real.vrf")
    # Two slashes make a network path on Windows. Here they lead to the real file, so
    # only the check keeps the link out.
    os.symlink("/" + str(real), folder / "remote.vrf")

    assert replay.find_replays(folder) == []
    with pytest.raises(ReplayError, match="leads to another computer"):
        replay.open_replay(str(folder / "remote.vrf"))


@pytest.mark.parametrize("pasted", ['"{}"', "'{}'", "  {}\n"])
def test_a_pasted_path_with_quotes_or_spaces_is_understood(tmp_path, pasted):
    path = write(tmp_path, "match.vrf")

    assert replay.open_replay(pasted.format(path)).path == path


def test_a_listed_link_opens_under_its_own_name(tmp_path):
    folder = tmp_path / "replays"
    folder.mkdir()
    os.symlink(write(tmp_path, "saved.bin"), folder / "linked.vrf")

    listed = replay.find_replays(folder)

    assert [found.path.name for found in listed] == ["linked.vrf"]
    assert replay.open_replay(str(listed[0].path)).path == folder / "linked.vrf"


def test_an_ending_in_capitals_is_a_replay(tmp_path):
    path = write(tmp_path, "MATCH.VRF")

    assert replay.open_replay(str(path)).path == path


@pytest.mark.parametrize(
    ("path", "remote"),
    [
        (r"\\server\share\m.vrf", True),
        ("//server/share/m.vrf", True),
        (r"\\?\UNC\server\share\m.vrf", True),
        (r"\\.\UNC\server\share\m.vrf", True),
        (r"\\?\C:\Users\me\m.vrf", False),
        (r"\\.\C:\Users\me\m.vrf", False),
        (r"C:\Users\me\m.vrf", False),
        ("/Users/me/m.vrf", False),
        ("m.vrf", False),
    ],
)
def test_only_real_network_paths_count_as_another_computer(path, remote):
    assert replay._on_another_computer(path) is remote


def test_a_long_local_windows_path_is_not_called_remote():
    with pytest.raises(ReplayError) as refused:
        replay.open_replay(r"\\?\C:\Users\me\m.vrf")

    assert "another computer" not in str(refused.value)


def test_a_chain_of_links_to_another_computer_is_not_followed(tmp_path):
    folder = tmp_path / "replays"
    folder.mkdir()
    real = write(tmp_path, "real.vrf")
    os.symlink("/" + str(real), folder / "last.vrf")
    os.symlink("last.vrf", folder / "first.vrf")

    assert replay.find_replays(folder) == []
    with pytest.raises(ReplayError, match="leads to another computer"):
        replay.open_replay(str(folder / "first.vrf"))


def test_a_folder_that_links_to_another_computer_is_not_looked_into(tmp_path, monkeypatch):
    real = tmp_path / "share"
    write(real, "m.vrf")
    os.symlink("/" + str(real), tmp_path / "replays")

    with pytest.raises(ReplayError, match="leads to another computer"):
        replay.open_replay(str(tmp_path / "replays" / "m.vrf"))
    monkeypatch.setattr(server.settings, "replay_dir", tmp_path / "replays")
    data = call(server.list_local_replays)["data"]
    assert data["count"] == 0
    assert "is on another computer, so it is not read" in data["note"]
