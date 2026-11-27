"""Replay files: only those in the replay folder are used, and reading them waits for a reader."""

import asyncio
import os
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

import server
from scraper import TrackerError, replay
from scraper.replay import Replay, ReplayError, ReplayEvent, ReplayNotSupportedError


def write(folder, name, size=1_500_000, changed=None):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"\0" * size)
    if changed is not None:
        os.utime(path, (changed, changed))
    return path


@pytest.fixture
def folder(tmp_path):
    """The replay folder, with room next to it for files that are not in it."""
    inside = tmp_path / "replays"
    inside.mkdir()
    return inside


@pytest.fixture
def replays_here(folder, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", folder)
    return folder


def call(tool, **arguments):
    return asyncio.run(tool(**arguments)).structured_content


def test_replay_files_are_listed_newest_first(folder):
    write(folder, "older.vrf", changed=1_000)
    write(folder, "newest.dem", changed=3_000)
    write(folder, "middle.VRF", changed=2_000)

    assert [found.path.name for found in replay.find_replays(folder)] == [
        "newest.dem",
        "middle.VRF",
        "older.vrf",
    ]


def test_other_files_and_folders_are_not_replays(folder):
    write(folder, "notes.txt")
    write(folder, "clip.mp4")
    (folder / "folder.vrf").mkdir()

    assert replay.find_replays(folder) == []
    assert replay.scan(folder) == ([], 1)


def test_no_folder_means_no_replays(tmp_path):
    assert replay.find_replays(None) == []
    assert replay.find_replays(tmp_path / "missing") == []


def test_a_replay_is_described_by_name_path_size_and_date(folder):
    path = write(folder, "match.vrf", size=2_340_000, changed=1_800_000_000)

    assert replay.find_replays(folder)[0].describe() == {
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


def test_a_replay_path_has_to_be_a_replay_file_that_exists(folder):
    path = write(folder, "match.vrf")

    assert replay.open_replay(str(path), folder).path == path
    with pytest.raises(ReplayError, match="There is no replay file"):
        replay.open_replay(str(folder / "gone.vrf"), folder)
    with pytest.raises(ReplayError, match="is not a replay file"):
        replay.open_replay(str(write(folder, "notes.txt")), folder)


def test_a_replay_can_be_named_by_its_file_name_alone(folder):
    path = write(folder, "match.vrf")

    assert replay.open_replay("match.vrf", folder).path == path


def test_a_name_is_looked_for_in_the_replay_folder_and_not_the_working_one(
    tmp_path, folder, monkeypatch
):
    write(tmp_path, "match.vrf")
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ReplayError, match="There is no replay file"):
        replay.open_replay("match.vrf", folder)


@pytest.mark.parametrize("way_out", ["{outside}", "../outside.vrf", "{folder}/../outside.vrf"])
def test_a_replay_outside_the_replay_folder_is_refused(way_out, tmp_path, folder):
    outside = write(tmp_path, "outside.vrf")

    with pytest.raises(ReplayError, match="is not in the replay folder"):
        replay.open_replay(way_out.format(outside=outside, folder=folder), folder)


def test_a_link_that_leads_out_of_the_folder_is_neither_listed_nor_opened(tmp_path, folder):
    os.symlink(write(tmp_path, "saved.vrf"), folder / "linked.vrf")

    assert replay.scan(folder) == ([], 1)
    with pytest.raises(ReplayError, match="is not in the replay folder"):
        replay.open_replay("linked.vrf", folder)


def test_a_link_to_a_replay_in_the_folder_opens_under_its_own_name(folder):
    write(folder, "saved.vrf")
    os.symlink("saved.vrf", folder / "linked.vrf")

    listed = replay.find_replays(folder)

    assert sorted(found.path.name for found in listed) == ["linked.vrf", "saved.vrf"]
    assert replay.open_replay("linked.vrf", folder).path == folder / "linked.vrf"


def test_a_replay_folder_may_be_a_link_to_a_folder_on_this_computer(tmp_path):
    real = tmp_path / "real"
    path = write(real, "match.vrf")
    os.symlink(real, tmp_path / "linked")
    folder = tmp_path / "linked"

    assert [found.path for found in replay.find_replays(folder)] == [folder / "match.vrf"]
    assert replay.open_replay("match.vrf", folder).path == folder / "match.vrf"
    assert replay.open_replay(str(path), folder).path == path


def test_without_a_replay_folder_no_replay_is_opened(folder):
    path = write(folder, "match.vrf")

    with pytest.raises(ReplayError, match="No replay folder is set"):
        replay.open_replay(str(path), None)


@pytest.mark.parametrize(
    "link", ["https://tracker.gg/valorant/match/123.vrf", "file:///C:/Demos/match.vrf"]
)
def test_a_url_instead_of_a_path_is_refused_as_local_only(link, folder):
    with pytest.raises(ReplayError, match="is a URL.*Other players' replays cannot be fetched"):
        replay.open_replay(link, folder)


def test_reading_a_replay_is_not_built_and_says_what_to_use_instead(folder):
    found = replay.open_replay(str(write(folder, "match.vrf")), folder)

    with pytest.raises(ReplayNotSupportedError, match="get_match_rounds"):
        replay.parser.parse(found)
    assert issubclass(ReplayNotSupportedError, TrackerError)
    assert replay.can_read() is False


def test_the_planned_analyses_say_what_they_will_answer():
    assert [plan.name for plan in replay.PLANNED] == ["round_state", "line_of_sight", "utility"]
    for plan in replay.PLANNED:
        described = plan.describe()
        assert described["analysis"] == plan.name
        assert described["will_answer"] and described["needs"]


def test_listing_replays_tells_what_is_here_and_that_analysis_is_not(replays_here):
    write(replays_here, "match.vrf", changed=1_800_000_000)

    answer = call(server.list_local_replays)

    assert answer["meta"]["source"] == "local"
    assert answer["meta"]["is_stale"] is False
    data = answer["data"]
    assert (data["folder"], data["count"]) == (str(replays_here), 1)
    assert data["replays"][0]["file"] == "match.vrf"
    assert data["analysis_available"] is False
    assert data["limitations"] == [replay.LOCAL_ONLY, replay.UNDOCUMENTED]
    assert "notes" not in data


def test_listing_an_empty_folder_says_how_replays_get_there(replays_here):
    data = call(server.list_local_replays)["data"]

    assert data["count"] == 0
    assert "downloaded in the game" in data["notes"][0]


def test_listing_without_a_folder_says_how_to_set_one(monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", None)
    monkeypatch.setattr(replay.sys, "platform", "darwin")

    data = call(server.list_local_replays)["data"]

    assert "folder" not in data
    assert data["notes"] == [replay.NO_FOLDER]
    assert "TRN_REPLAY_DIR" in replay.NO_FOLDER


def test_listing_says_how_many_entries_were_left_out_and_why(tmp_path, replays_here):
    write(replays_here, "match.vrf")
    os.symlink(write(tmp_path, "saved.vrf"), replays_here / "linked.vrf")

    data = call(server.list_local_replays)["data"]

    assert data["count"] == 1
    assert data["notes"] == [
        (
            "Left out 1 entry ending in .vrf or .dem: folders, special files, broken links, "
            "links that go round in a circle, and links that lead out of the replay folder or "
            "to another computer are not used."
        )
    ]


def test_analysing_a_replay_answers_not_implemented_with_the_plan(replays_here):
    path = write(replays_here, "match.vrf")
    questions = ["Where did I die most?"]

    answer = call(server.analyze_replay, path=str(path), questions=questions)

    assert answer["meta"]["source"] == "local"
    data = answer["data"]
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
    write(replays_here, "match.vrf")

    assert call(server.analyze_replay, path="match.vrf")["data"]["questions"] == []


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


@pytest.mark.parametrize("tool", [server.analyze_replay, server.get_utility_effectiveness])
def test_a_replay_outside_the_folder_is_a_clear_error(tool, tmp_path, replays_here):
    with pytest.raises(ToolError, match="is not in the replay folder"):
        call(tool, path=str(write(tmp_path, "elsewhere.vrf")))


def test_a_replay_path_may_start_with_the_home_folder(tmp_path, folder, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    path = write(folder, "match.vrf")

    assert replay.open_replay("~/replays/match.vrf", folder).path == path


@pytest.mark.parametrize(
    "path", ["~nosuchuser/match.vrf", "bad\0name.vrf", "", "  ", "x" * 5000 + ".vrf"]
)
def test_a_path_that_cannot_be_used_is_a_short_clear_error(path, folder):
    with pytest.raises(ReplayError) as refused:
        replay.open_replay(path, folder)

    assert len(str(refused.value)) < 700


@pytest.mark.parametrize("tool", [server.analyze_replay, server.get_utility_effectiveness])
def test_a_path_that_cannot_be_used_is_not_an_unexpected_error(tool, replays_here):
    with pytest.raises(ToolError) as refused:
        call(tool, path="~nosuchuser/match.vrf")

    assert "Unexpected" not in str(refused.value)
    assert "is not a path that can be used" in str(refused.value)


def test_a_replay_folder_that_is_missing_is_reported_as_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", tmp_path / "nowhere")

    data = call(server.list_local_replays)["data"]

    assert data["count"] == 0
    assert "does not exist" in data["notes"][0]


def test_a_replay_folder_that_is_a_file_is_reported_as_one(tmp_path, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", write(tmp_path, "match.vrf"))

    assert "is not a folder" in call(server.list_local_replays)["data"]["notes"][0]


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


def test_a_long_list_of_replays_is_cut_to_the_newest_and_says_so(replays_here):
    for number in range(400):
        write(replays_here, f"match-{number:03}.vrf", size=10, changed=1_800_000_000 + number)

    data = call(server.list_local_replays)["data"]

    assert (data["count"], len(data["replays"])) == (400, 50)
    assert data["replays"][0]["file"] == "match-399.vrf"
    assert data["notes"] == [
        "Only the newest 50 of the 400 replay files are listed. A higher limit lists more."
    ]

    data = call(server.list_local_replays, limit=500)["data"]

    assert 50 < len(data["replays"]) < 400
    assert data["notes"] == [
        f"Only the newest {len(data['replays'])} of the 400 replay files are listed."
    ]


NETWORK_PATHS = [
    r"\\server\share\match.vrf",
    "//server/share/match.vrf",
    r"\\?\UNC\server\share\match.vrf",
    r"\??\UNC\server\share\match.vrf",
]
# Windows reads past the start of these, onto a share: \\.\C:\..\UNC is \\.\UNC.
DOTTED_DEVICE_PATHS = [
    r"\\.\C:\..\UNC\server\share\match.vrf",
    "//./c:/../unc/server/share/match.vrf",
    r"\\.\C:\..\Z:\match.vrf",
    r"\\.\C:\.\..\GLOBALROOT\Device\Mup\server\share\match.vrf",
]


def nothing_looked_at(monkeypatch):
    def looked(*args, **kwargs):
        raise AssertionError("the path was looked at")

    for name in ("folder_problem", "leads_elsewhere", "_replay_file"):
        monkeypatch.setattr(replay, name, looked)


@pytest.mark.parametrize("path", NETWORK_PATHS)
def test_a_path_on_another_computer_is_refused_without_looking_at_it(path, folder, monkeypatch):
    nothing_looked_at(monkeypatch)

    with pytest.raises(ReplayError, match="is on another computer"):
        replay.open_replay(path, folder)


@pytest.mark.parametrize("path", DOTTED_DEVICE_PATHS)
def test_a_device_path_with_dots_is_refused_without_looking_at_it(path, folder, monkeypatch):
    nothing_looked_at(monkeypatch)

    with pytest.raises(ReplayError, match="is not a path that can be used: it has . or .. in it"):
        replay.open_replay(path, folder)


def test_a_device_path_without_dots_is_not_called_dotted():
    assert not replay._dotted_device_path(r"\\.\C:\Users\me\Demos\m.vrf")
    assert not replay._dotted_device_path(r"C:\Users\..\me\m.vrf")


@pytest.mark.parametrize(
    ("path", "remote"),
    [
        (r"\\server\share\m.vrf", True),
        ("//server/share/m.vrf", True),
        (r"\\?\UNC\server\share\m.vrf", True),
        (r"\\.\UNC\server\share\m.vrf", True),
        (r"\??\UNC\server\share\m.vrf", True),
        (r"\\?\C:\Users\me\m.vrf", False),
        (r"\\.\C:\Users\me\m.vrf", False),
        (r"\??\C:\Users\me\m.vrf", False),
        (r"\\?\Volume{0b1c2d3e-0000-0000-0000-100000000000}\Demos\m.vrf", False),
        (r"\\?\Volume{0b1c2d3e-0000-0000-0000-100000000000}", False),
        (r"\\?\Volume{nonsense}\Demos\m.vrf", True),
        (r"C:\Users\me\m.vrf", False),
        ("/Users/me/m.vrf", False),
        ("m.vrf", False),
    ],
)
def test_only_real_network_paths_count_as_another_computer(path, remote):
    assert replay._on_another_computer(path) is remote


VOLUME = "Volume{0b1c2d3e-0000-0000-0000-100000000000}"


@pytest.fixture
def mapped_z(monkeypatch):
    """Windows, with Z: mapped to a share on another computer and C: a disk of its own."""
    monkeypatch.setattr(replay.sys, "platform", "win32")
    monkeypatch.setattr(replay, "_drive_type", lambda root: 4 if root == "Z:\\" else 3)


@pytest.mark.parametrize(("kind", "remote"), [(3, False), (4, True)])
def test_a_volume_named_by_its_id_is_asked_about_on_windows(kind, remote, monkeypatch):
    asked = []
    monkeypatch.setattr(replay.sys, "platform", "win32")
    monkeypatch.setattr(replay, "_drive_type", lambda root: asked.append(root) or kind)

    assert replay._on_another_computer(f"\\\\?\\{VOLUME}\\Demos\\m.vrf") is remote
    assert asked == [f"\\\\?\\{VOLUME}\\"]


@pytest.mark.parametrize(
    ("path", "remote"),
    [
        (r"Z:\Demos\m.vrf", True),
        ("z:/Demos/m.vrf", True),
        (r"\\?\Z:\Demos\m.vrf", True),
        (r"C:\Demos\m.vrf", False),
        (r"\\?\C:\Demos\m.vrf", False),
    ],
)
def test_a_drive_letter_mapped_to_another_computer_counts_as_one(path, remote, mapped_z):
    assert replay._on_another_computer(path) is remote


def test_a_replay_on_a_mapped_drive_is_refused(folder, mapped_z):
    with pytest.raises(ReplayError, match="is on another computer"):
        replay.open_replay(r"Z:\Demos\m.vrf", folder)


def test_a_replay_folder_on_a_mapped_drive_is_not_read(mapped_z, monkeypatch):
    monkeypatch.setattr(server.settings, "replay_dir", Path(r"Z:\Demos"))

    data = call(server.list_local_replays)["data"]

    assert data["count"] == 0
    assert "is on another computer, so it is not read" in data["notes"][0]


def test_a_path_is_only_rewritten_the_way_windows_reads_it_on_windows(monkeypatch):
    path = Path("/replays/sub/../m.vrf")
    assert replay._as_opened(path) is path

    given = []
    monkeypatch.setattr(replay.sys, "platform", "win32")
    monkeypatch.setattr(replay.os.path, "abspath", lambda text: given.append(text) or text)

    replay._as_opened(Path(r"\\?\C:\Demos\..\m.vrf"))
    replay._as_opened(Path(r"\\?\UNC\server\share"))

    assert given == [r"C:\Demos\..\m.vrf", r"\\?\UNC\server\share"]


def test_a_drive_letter_is_only_checked_on_windows(monkeypatch):
    def asked(root):
        raise AssertionError("the drive was looked up")

    monkeypatch.setattr(replay, "_drive_type", asked)
    monkeypatch.setattr(replay.sys, "platform", "darwin")

    assert replay._on_another_computer(r"Z:\Demos\m.vrf") is False


def test_a_link_to_another_computer_is_neither_listed_nor_opened(tmp_path, folder):
    real = write(tmp_path, "real.vrf")
    # Two slashes make a network path on Windows. Here they lead to the real file, so
    # only the check keeps the link out.
    os.symlink("/" + str(real), folder / "remote.vrf")

    assert replay.find_replays(folder) == []
    with pytest.raises(ReplayError, match="leads to another computer"):
        replay.open_replay("remote.vrf", folder)


@pytest.mark.parametrize("pasted", ['"{}"', "'{}'", "  {}\n"])
def test_a_pasted_path_with_quotes_or_spaces_is_understood(folder, pasted):
    path = write(folder, "match.vrf")

    assert replay.open_replay(pasted.format(path), folder).path == path


def test_an_ending_in_capitals_is_a_replay(folder):
    path = write(folder, "MATCH.VRF")

    assert replay.open_replay(str(path), folder).path == path


def test_a_long_local_windows_path_is_not_called_remote(folder):
    with pytest.raises(ReplayError) as refused:
        replay.open_replay(r"\\?\C:\Users\me\m.vrf", folder)

    assert "another computer" not in str(refused.value)


def test_a_chain_of_links_to_another_computer_is_not_followed(tmp_path, folder):
    real = write(tmp_path, "real.vrf")
    os.symlink("/" + str(real), folder / "last.vrf")
    os.symlink("last.vrf", folder / "first.vrf")

    assert replay.find_replays(folder) == []
    with pytest.raises(ReplayError, match="leads to another computer"):
        replay.open_replay("first.vrf", folder)


def looked_at(monkeypatch):
    """The paths the replay checks look at, in order."""
    seen = []
    real = replay._is_link

    def is_link(path):
        seen.append(path)
        return real(path)

    monkeypatch.setattr(replay, "_is_link", is_link)
    return seen


@pytest.mark.parametrize("outside", ["{tmp}/remote/m.vrf", "/Volumes/NoSuchShare-7c2e41/x.vrf"])
def test_a_path_outside_the_folder_is_refused_without_being_looked_at(
    outside, tmp_path, folder, monkeypatch
):
    write(tmp_path / "share", "m.vrf")
    os.symlink("/" + str(tmp_path / "share"), tmp_path / "remote")
    seen = looked_at(monkeypatch)

    with pytest.raises(ReplayError, match="is not in the replay folder"):
        replay.open_replay(outside.format(tmp=tmp_path), folder)

    assert seen
    assert all(path == folder or path in folder.parents for path in seen)


def test_a_link_in_the_folder_to_a_path_through_another_computer_is_not_followed(tmp_path, folder):
    write(tmp_path / "share", "m.vrf")
    os.symlink("/" + str(tmp_path / "share"), tmp_path / "remote")
    os.symlink(tmp_path / "remote" / "m.vrf", folder / "m.vrf")

    with pytest.raises(ReplayError, match="leads to another computer"):
        replay.open_replay("m.vrf", folder)


def test_a_folder_that_links_to_another_computer_is_not_looked_into(tmp_path, monkeypatch):
    real = tmp_path / "share"
    write(real, "m.vrf")
    os.symlink("/" + str(real), tmp_path / "replays")

    with pytest.raises(ReplayError, match="is on another computer, so it is not read"):
        replay.open_replay("m.vrf", tmp_path / "replays")
    monkeypatch.setattr(server.settings, "replay_dir", tmp_path / "replays")
    data = call(server.list_local_replays)["data"]
    assert data["count"] == 0
    assert "is on another computer, so it is not read" in data["notes"][0]


class Reader:
    """A reader for the replay format, as one will be plugged in."""

    def __init__(self, failure=None):
        self.failure = failure

    def parse(self, file):
        if self.failure:
            raise self.failure
        events = (
            ReplayEvent(round=1, time=12.5, kind="kill", player="Brim Stone#TST"),
            ReplayEvent(round=1, time=40.0, kind="plant", player="Brim Stone#TST"),
            ReplayEvent(round=2, time=8.0, kind="kill", player="Jett Lag#0001"),
        )
        return Replay(file, "Split", ("Brim Stone#TST", "Jett Lag#0001"), events)


class Utility:
    name = "utility"

    def analyze(self, match):
        return {"flashes": 0}


def test_a_plugged_in_reader_is_used_and_the_planned_analyses_are_named(replays_here, monkeypatch):
    monkeypatch.setattr(replay, "parser", Reader())
    write(replays_here, "match.vrf")

    listed = call(server.list_local_replays)["data"]
    data = call(server.analyze_replay, path="match.vrf")["data"]

    assert listed["analysis_available"] is True
    assert listed["limitations"] == [replay.LOCAL_ONLY]
    assert data["status"] == "partial"
    assert data["results"] == {
        "summary": {
            "map": "Split",
            "players": ["Brim Stone#TST", "Jett Lag#0001"],
            "rounds": 2,
            "events": {"kill": 2, "plant": 1},
        }
    }
    assert [plan["analysis"] for plan in data["not_built_yet"]] == [
        "round_state",
        "line_of_sight",
        "utility",
    ]


def test_an_analyzer_runs_once_it_is_built(replays_here, monkeypatch):
    monkeypatch.setattr(replay, "parser", Reader())
    monkeypatch.setitem(replay.ANALYZERS, "utility", Utility())
    write(replays_here, "match.vrf")

    data = call(server.get_utility_effectiveness, path="match.vrf")["data"]

    assert data["status"] == "ok"
    assert data["results"]["utility"] == {"flashes": 0}
    assert "not_built_yet" not in data


def test_a_replay_the_reader_cannot_read_is_a_clear_error(replays_here, monkeypatch):
    monkeypatch.setattr(replay, "parser", Reader(ReplayError("match.vrf is damaged.")))
    write(replays_here, "match.vrf")

    with pytest.raises(ToolError, match="match.vrf is damaged"):
        call(server.analyze_replay, path="match.vrf")


def test_a_date_outside_what_a_date_can_hold_is_left_out(folder):
    path = write(folder, "match.vrf")

    described = replay.ReplayFile(path, 1, 9.1e11).describe()

    assert (described["file"], described["modified_at"]) == ("match.vrf", None)


def test_a_reader_that_fails_on_a_file_is_a_clear_error(replays_here, monkeypatch):
    monkeypatch.setattr(replay, "parser", Reader(PermissionError(13, "Permission denied")))
    write(replays_here, "match.vrf")

    with pytest.raises(ToolError) as refused:
        call(server.analyze_replay, path="match.vrf")

    assert "Unexpected" not in str(refused.value)
    assert "match.vrf could not be read: [Errno 13] Permission denied" in str(refused.value)


@pytest.mark.parametrize(
    "pasted",
    [
        "\u201c{}\u201d",
        "\u2018{}\u2019",
        "`{}`",
        "\ufeff{}",
        "{}\u200b",
        "\u202a{}",
        " \u00ab {} \u00bb ",
    ],
)
def test_a_path_pasted_with_other_quotes_or_invisible_marks_is_understood(folder, pasted):
    path = write(folder, "match.vrf")

    assert replay.open_replay(pasted.format(path), folder).path == path
    assert replay.open_replay(pasted.format("match.vrf"), folder).path == path


def test_a_path_too_long_to_be_a_replay_is_refused_quickly(folder):
    with pytest.raises(ReplayError, match="is too long to be the path of a replay file"):
        replay.open_replay("a/" * 3000 + "m.vrf", folder)


def test_links_that_go_round_in_a_circle_are_named_as_such(folder):
    write(folder, "match.vrf")
    os.symlink("b.vrf", folder / "a.vrf")
    os.symlink("a.vrf", folder / "b.vrf")

    with pytest.raises(ReplayError) as refused:
        replay.open_replay("a.vrf", folder)

    assert "go round in a circle, or on through more than 8 others" in str(refused.value)
    assert "another computer" not in str(refused.value)
    found, left_out = replay.scan(folder)
    assert ([replay_file.path.name for replay_file in found], left_out) == (["match.vrf"], 2)


def test_a_chain_of_more_than_eight_links_is_not_followed(folder):
    write(folder, "match.vrf")
    names = [f"link{number}.vrf" for number in range(10)]
    for name, target in zip(names, [*names[1:], "match.vrf"], strict=True):
        os.symlink(target, folder / name)

    with pytest.raises(ReplayError, match="on through more than 8 others"):
        replay.open_replay(names[0], folder)
    assert replay.open_replay(names[2], folder).path == folder / names[2]
    found, left_out = replay.scan(folder)
    listed = sorted(replay_file.path.name for replay_file in found)
    assert (listed, left_out) == (sorted([*names[2:], "match.vrf"]), 2)


def test_the_folder_is_known_by_what_it_is_and_not_by_its_times(folder):
    before = folder.stat()
    os.utime(folder, (1_000, 1_000))
    path = write(folder, "match.vrf")

    assert replay._within(path.resolve(), before)


def case_blind(folder):
    probe = write(folder, "Probe.vrf", size=1)
    try:
        return (folder / "PROBE.VRF").exists()
    finally:
        probe.unlink()


def test_a_file_in_the_folder_written_in_other_capitals_is_still_in_it(folder):
    if not case_blind(folder):
        pytest.skip("this file system tells capitals apart")
    write(folder, "match.vrf")

    opened = replay.open_replay(str(folder).upper() + "/MATCH.VRF", folder)

    assert opened.size_bytes == 1_500_000
