"""Local replay files: what can be done with them today, and where a reader plugs in.

A replay only exists on the computer of someone who played in the match and
downloaded it in the game. There is nowhere to fetch another player's replays
from, so everything here works on files that are already on this machine, and
only on those in the replay folder.

Reading what is inside a replay is not built yet, because the format is not
documented. This module finds and checks the files, and lays out the pieces a
reader plugs into:

    ReplayParser      turns a file into a Replay: the match as a list of events
    ReplayAnalyzer    answers one kind of question from a Replay

A reader is plugged in by setting `parser`. analyze() then reads replays with
it and runs the analyzers in ANALYZERS. PLANNED lists those meant to follow.
"""

from __future__ import annotations

import os
import re
import stat
import struct
import sys
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .exceptions import TrackerError

# Guides name both endings for the game's replay files.
REPLAY_SUFFIXES = (".vrf", ".dem")
# Links followed one into the next before a path is given up on.
_MAX_HOPS = 8
# Far longer than any real path to a replay, which keeps the checks quick.
_MAX_PATH = 4096
# What GetDriveTypeW answers for a drive letter mapped to a network share.
_DRIVE_REMOTE = 4
# A drive, or a volume by its ID, written the long way after \\?\, \\.\ or \??\.
_LONG_FORM = re.compile(
    r"(?:\\\\[?.]|\\\?\?)\\(?=[A-Za-z]:|Volume\{[0-9A-F-]{36}\}(?:\\|$))", re.IGNORECASE
)
_VOLUME = re.compile(r"Volume\{[0-9A-F-]{36}\}", re.IGNORECASE)
# The quotes a pasted path can come in, opening and closing.
_QUOTES = {'"': '"', "'": "'", "`": "`", "\u201c": "\u201d", "\u2018": "\u2019", "\u00ab": "\u00bb"}
LOCAL_ONLY = (
    "Replays are local only. A replay exists on the computer of a player who was in the "
    "match and downloaded it in the game, and nowhere else. Other players' replays cannot "
    "be fetched."
)
UNDOCUMENTED = "The replay format is not documented, so nothing inside a replay can be read yet."
NO_FOLDER = (
    "No replay folder is set. The game only runs on Windows, where it keeps replays in "
    "%LOCALAPPDATA%\\VALORANT\\Saved\\Demos. To use replay files on this computer, choose "
    "their folder as the Replay folder in this extension's settings in Claude Desktop, or set "
    "TRN_REPLAY_DIR to it."
)


class ReplayError(TrackerError):
    """A replay file cannot be found or used."""


class _TooManyLinks(ReplayError):
    """Links that go round in a circle, or on through more links than are followed."""


class ReplayNotSupportedError(ReplayError):
    """Reading replays is not built yet."""


@dataclass(frozen=True, slots=True)
class ReplayFile:
    path: Path
    size_bytes: int
    modified_at: float

    def describe(self) -> dict[str, Any]:
        try:
            changed = datetime.fromtimestamp(self.modified_at, UTC).isoformat(timespec="seconds")
        except (OverflowError, OSError, ValueError):
            # A file system can hold times far outside the years a date can.
            changed = None
        return {
            "file": self.path.name,
            "path": str(self.path),
            "size_mb": round(self.size_bytes / 1_000_000, 1),
            "modified_at": changed,
        }


@dataclass(frozen=True, slots=True)
class ReplayEvent:
    """One thing that happened in a match: a shot, an ability, a death, a plant."""

    round: int
    # Seconds into the round.
    time: float
    kind: str
    player: str | None = None
    target: str | None = None
    position: tuple[float, float, float] | None = None
    detail: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Replay:
    """A replay once it has been read: who played, and everything that happened in order."""

    file: ReplayFile
    map: str | None
    players: tuple[str, ...]
    events: tuple[ReplayEvent, ...]


class ReplayParser(Protocol):
    def parse(self, file: ReplayFile) -> Replay:
        """Read a replay file.

        Raises ReplayNotSupportedError for a file it cannot read, such as one
        from a game version it does not know, and ReplayError for a damaged one.
        An OSError, EOFError, ValueError or struct.error on the way is reported
        as ReplayError as well.
        """
        ...


class ReplayAnalyzer(Protocol):
    name: str

    def analyze(self, replay: Replay) -> dict[str, Any]:
        """Answer this analyzer's questions about one replay."""
        ...


@dataclass(frozen=True, slots=True)
class Planned:
    """An analyzer that is meant to exist, and what it has to be given."""

    name: str
    needs: str
    answers: tuple[str, ...]

    def describe(self) -> dict[str, Any]:
        return {"analysis": self.name, "will_answer": list(self.answers), "needs": self.needs}


ROUND_STATE = Planned(
    "round_state",
    "where every player was, with health and equipment, at each moment of a round",
    (
        "Who was alive and where at any moment of a round",
        "How a round was won or lost: the trades, the retake, the time left",
    ),
)
LINE_OF_SIGHT = Planned(
    "line_of_sight",
    "player positions and view directions, and the shape of the map",
    (
        "Who could see whom, and when",
        "Which angles a player held, and which ones they were killed from",
    ),
)
UTILITY = Planned(
    "utility",
    "every ability use, with who it hit and for how long",
    (
        "How many flashes blinded an enemy, and how many blinded a teammate",
        "How many stuns, slows and reveals were followed by a kill",
        "How long smokes and walls covered what they were meant to cover",
    ),
)
PLANNED = (ROUND_STATE, LINE_OF_SIGHT, UTILITY)


class Summary:
    """What any reader of the format gives: the map, the players and what happened."""

    name = "summary"

    def analyze(self, replay: Replay) -> dict[str, Any]:
        return {
            "map": replay.map,
            "players": list(replay.players),
            "rounds": len({event.round for event in replay.events}),
            "events": dict(Counter(event.kind for event in replay.events).most_common()),
        }


# The analyzers that exist, by name. A planned one goes here once it is built.
ANALYZERS: dict[str, ReplayAnalyzer] = {"summary": Summary()}


class NoParser:
    """Stands in until a reader for the format exists."""

    def parse(self, file: ReplayFile) -> Replay:
        raise ReplayNotSupportedError(
            f"{file.path.name} cannot be read. {UNDOCUMENTED} get_match_rounds has the "
            "round-by-round data tracker.gg keeps for a match."
        )


parser: ReplayParser = NoParser()


def can_read() -> bool:
    """Whether a reader for the replay format is plugged in."""
    return not isinstance(parser, NoParser)


def default_folder() -> Path | None:
    """Where the game keeps replays, on the one system it runs on."""
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform != "win32" or not local:
        return None
    return Path(local) / "VALORANT" / "Saved" / "Demos"


def _drive_type(root: str) -> int:
    import ctypes

    return ctypes.windll.kernel32.GetDriveTypeW(root)  # type: ignore[attr-defined]


def _on_another_computer(path: str) -> bool:
    """A network path such as \\\\server\\share, or a drive letter mapped to one. Looking at
    one sends the user's login to that computer.

    \\\\?\\C:\\ and \\\\.\\C:\\ are local paths written the long way, as long as C: is
    local, and so is a volume named by its ID.
    """
    text = path.replace("/", "\\")
    long_form = _LONG_FORM.match(text)
    if long_form:
        text = text[long_form.end() :]
    elif text.startswith(("\\\\", "\\??\\")):
        return True
    if sys.platform != "win32":
        return False
    volume = _VOLUME.match(text)
    if volume:
        return _drive_type(f"\\\\?\\{volume.group()}\\") == _DRIVE_REMOTE
    drive = re.match(r"[A-Za-z]:", text)
    return bool(drive) and _drive_type(f"{text[0].upper()}:\\") == _DRIVE_REMOTE


def _dotted_device_path(path: str) -> bool:
    """A \\\\.\\ path with a . or .. in it. Windows takes such a part from the start of the
    path itself, so that \\\\.\\C:\\..\\UNC\\server\\share is a share on another computer."""
    text = path.replace("/", "\\")
    return text.startswith("\\\\.\\") and any(part in (".", "..") for part in text.split("\\")[3:])


def _as_opened(path: Path) -> Path:
    """The path Windows opens for this one. It takes out .. parts and trailing dots as text,
    before it follows any link, so that is what has to be checked. Other systems follow
    links first, and the path stays as it is."""
    if sys.platform != "win32":
        return path
    text = re.sub(r"^\\\\\?\\(?=[A-Za-z]:)", "", str(path))
    return Path(os.path.abspath(text))


def _parts(path: Path | str) -> tuple[str, ...]:
    """A path's parts as text, for comparing two paths whatever case or Unicode form."""
    parts = Path(os.path.normpath(path)).parts
    return tuple(unicodedata.normalize("NFC", part).casefold() for part in parts)


def _written_inside(path: Path, *folders: Path) -> bool:
    """Whether a path is in one of the folders as it is written, before anything is looked at."""
    parts = _parts(path)
    return any(
        len(parts) > len(base) and parts[: len(base)] == base for base in map(_parts, folders)
    )


def _within(path: Path, folder: os.stat_result) -> bool:
    """Whether a resolved path lies in the folder whose stat is given."""
    for parent in path.parents:
        try:
            if os.path.samestat(os.stat(parent), folder):
                return True
        except OSError:
            # Not there yet, as for a file that does not exist. The folder may still be above.
            continue
    return False


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def leads_elsewhere(path: Path, *, hops: int = 0) -> bool:
    """Whether a path, or a link anywhere along it, leads to another computer.

    Links are read, not followed, so nothing is sent anywhere to find out. The
    folders are looked at from the top down for the same reason. Links that go
    round in a circle, or on through too many others, raise ReplayError.
    """
    if _on_another_computer(str(path)):
        return True
    if hops > _MAX_HOPS:
        raise _TooManyLinks(
            f"its links go round in a circle, or on through more than {_MAX_HOPS} others."
        )
    for part in (*reversed(path.parents), path):
        try:
            if not _is_link(part):
                continue
            target = Path(os.readlink(part))
        except (OSError, ValueError):
            # Not there or not readable. Looking further would not reach anywhere.
            return False
        if not target.is_absolute():
            target = part.parent / target
        return leads_elsewhere(_as_opened(target / path.relative_to(part)), hops=hops + 1)
    return False


def folder_problem(folder: Path | None) -> str | None:
    """Why replays cannot be read from a folder, in words, or None when they can."""
    if folder is None:
        return NO_FOLDER
    elsewhere = (
        f"The replay folder {folder} is on another computer, so it is not read. {LOCAL_ONLY}"
    )
    if _on_another_computer(str(folder)):
        return elsewhere
    try:
        home = _as_opened(folder.absolute())
        if leads_elsewhere(home):
            return elsewhere
        if not home.exists():
            return f"The replay folder {folder} does not exist."
        if not home.is_dir():
            return f"{folder} is not a folder, so it holds no replays."
    except _TooManyLinks as exc:
        return f"The replay folder {folder} cannot be used: {exc}"
    except (OSError, ValueError) as exc:
        return f"The replay folder {folder} cannot be read: {exc}"
    return None


def _replay_file(path: Path, folder: os.stat_result) -> ReplayFile | None:
    """path as a replay file, if it really is one in the folder whose stat is given."""
    try:
        if path.suffix.lower() not in REPLAY_SUFFIXES or leads_elsewhere(path):
            return None
        real = path.resolve(strict=True)
        info = real.stat()
    except (OSError, RuntimeError, ValueError, ReplayError):
        # ValueError is what a path with a null character in it gives, and RuntimeError
        # a loop of links on older Pythons.
        return None
    if not stat.S_ISREG(info.st_mode) or not _within(real, folder):
        return None
    return ReplayFile(path, info.st_size, info.st_mtime)


def scan(folder: Path) -> tuple[list[ReplayFile], int]:
    """The replay files in a folder, newest first, and how many other entries with a
    replay ending were left out: folders, special files, broken or looping links, and
    links that lead out of the folder."""
    home = _as_opened(folder.absolute())
    try:
        inside = list(home.iterdir())
        here = home.stat()
    except OSError as exc:
        raise ReplayError(f"The replay folder {folder} cannot be read: {exc}") from exc
    named = [path for path in inside if path.suffix.lower() in REPLAY_SUFFIXES]
    found = [replay for path in named if (replay := _replay_file(path, here))]
    found.sort(key=lambda replay: replay.modified_at, reverse=True)
    return found, len(named) - len(found)


def find_replays(folder: Path | None) -> list[ReplayFile]:
    """The replay files in a folder, newest first."""
    if folder is None or folder_problem(folder):
        return []
    return scan(folder)[0]


def _trimmed(text: str) -> str:
    """text without whitespace or invisible marks, such as a byte order mark, at either end."""
    blank = [char.isspace() or unicodedata.category(char) == "Cf" for char in text]
    if all(blank):
        return ""
    return text[blank.index(False) : len(blank) - blank[::-1].index(False)]


def _cleaned(path: str) -> str:
    """A path as typed or pasted, without the spaces, marks and quotes around it."""
    typed = _trimmed(path)
    if len(typed) > 1 and _QUOTES.get(typed[0]) == typed[-1]:
        # Pasted with the quotes a terminal, a file manager or a chat puts around a path.
        typed = _trimmed(typed[1:-1])
    return typed


def open_replay(path: str, folder: Path | None) -> ReplayFile:
    """The replay file a path names, if it is in the replay folder. Raises ReplayError.

    A bare file name, or any other path that is not absolute, is taken to be in
    the folder. A path that is not in the folder as it is written is refused
    before anything is looked at, and so is one on another computer.
    """
    typed = _cleaned(path)
    shown = typed if len(typed) <= 200 else f"{typed[:200]}..."
    if not typed:
        raise ReplayError("No replay file was named. list_local_replays shows the ones there are.")
    if len(typed) > _MAX_PATH:
        raise ReplayError(f"'{shown}' is too long to be the path of a replay file.")
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]+://", typed):
        raise ReplayError(
            f"'{shown}' is a URL. Give the replay's file name, or its path as "
            f"list_local_replays shows it. {LOCAL_ONLY}"
        )
    if _on_another_computer(typed):
        raise ReplayError(f"'{shown}' is on another computer. {LOCAL_ONLY}")
    if _dotted_device_path(typed):
        raise ReplayError(f"'{shown}' is not a path that can be used: it has . or .. in it.")
    problem = folder_problem(folder)
    if folder is None or problem:
        raise ReplayError(problem or NO_FOLDER)
    try:
        home = _as_opened(folder.absolute())
        real = home.resolve(strict=True)
        here = real.stat()
        chosen = Path(typed).expanduser()
        if not chosen.is_absolute():
            chosen = home / chosen
        # absolute() and not resolve(), so that a link keeps the name it is listed under.
        chosen = _as_opened(chosen.absolute())
    except (OSError, RuntimeError, ValueError) as exc:
        raise ReplayError(f"'{shown}' is not a path that can be used: {exc}") from exc
    if _on_another_computer(str(chosen)):
        raise ReplayError(f"'{shown}' is on another computer. {LOCAL_ONLY}")
    outside = (
        f"'{shown}' is not in the replay folder {folder}, and only replays in that folder are "
        "read. list_local_replays shows them."
    )
    if not _written_inside(chosen, home, real):
        raise ReplayError(outside)
    try:
        if leads_elsewhere(chosen):
            raise ReplayError(f"'{shown}' leads to another computer. {LOCAL_ONLY}")
    except _TooManyLinks as exc:
        raise ReplayError(f"'{shown}' cannot be used: {exc}") from exc
    if chosen.suffix.lower() not in REPLAY_SUFFIXES:
        endings = " or ".join(REPLAY_SUFFIXES)
        raise ReplayError(f"'{shown}' is not a replay file. Replay files end in {endings}.")
    try:
        target = chosen.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ReplayError(f"'{shown}' is not a path that can be used: {exc}") from exc
    if not _within(target, here):
        raise ReplayError(outside)
    found = _replay_file(chosen, here)
    if found is None:
        raise ReplayError(
            f"There is no replay file at '{shown}'. {LOCAL_ONLY} list_local_replays shows the "
            f"ones in {folder}."
        )
    return found


def analyze(
    replay: ReplayFile, planned: Sequence[Planned], feature: str, meanwhile: str
) -> dict[str, Any]:
    """Read a replay and run the analyzers that exist, or say why that cannot be done yet.

    planned are the analyses asked for. Those without an analyzer in ANALYZERS
    are listed as not built yet.
    """
    try:
        match = parser.parse(replay)
    except ReplayNotSupportedError:
        return not_built(feature, replay, planned, meanwhile)
    except ReplayError:
        raise
    except (OSError, EOFError, ValueError, struct.error) as exc:
        raise ReplayError(f"{replay.path.name} could not be read: {exc}") from exc
    wanted = ["summary", *(plan.name for plan in planned)]
    missing = [plan.describe() for plan in planned if plan.name not in ANALYZERS]
    answer: dict[str, Any] = {
        "status": "partial" if missing else "ok",
        "replay": replay.describe(),
        "results": {name: ANALYZERS[name].analyze(match) for name in wanted if name in ANALYZERS},
    }
    if missing:
        answer["not_built_yet"] = missing
    return {**answer, "limitations": [LOCAL_ONLY]}


def not_built(
    feature: str, replay: ReplayFile, planned: Sequence[Planned], meanwhile: str
) -> dict[str, Any]:
    """What a replay tool answers for as long as replays cannot be read."""
    return {
        "status": "not_implemented",
        "message": f"{feature} is not built yet. {UNDOCUMENTED}",
        "replay": replay.describe(),
        "planned": [plan.describe() for plan in planned],
        "meanwhile": meanwhile,
        "limitations": [LOCAL_ONLY, UNDOCUMENTED],
    }
