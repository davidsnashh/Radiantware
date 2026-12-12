"""Local replay files: finding them safely, reading them, and what they tell.

A replay only exists on the computer of someone who played in the match and
downloaded it in the game. There is nowhere to fetch another player's replays
from, so everything here works on files that are already on this machine, and
only on those in the replay folder.

Reading goes through two pieces:

    ReplayParser      turns a file into a Replay: the match as a list of events
    ReplayAnalyzer    answers one kind of question from a Replay

`parser` reads VALORANT's .vrf files as far as they can be read without the
game (see vrf.py), and analyze() runs the analyzers in ANALYZERS on what it
reads (see replay_analyses.py). PLANNED lists the analyses that need the part
of a replay that cannot be read yet.
"""

from __future__ import annotations

import bisect
import dataclasses
import logging
import os
import re
import stat
import struct
import sys
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, Protocol

from models import MatchDetails

from . import vrf
from .exceptions import TrackerError
from .replay_analyses import (
    LineOfSight,
    Movement,
    NotAvailable,
    Rounds,
    RoundState,
    Summary,
    clock,
)
from .replay_analyses import shown as _shown
from .vrfkit import Network

log = logging.getLogger(__name__)

REPLAY_SUFFIXES = (".vrf",)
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
NOT_READ = (
    "Where players were, what they bought and what their abilities did is not read from a "
    "replay. It is in the replay's network data, which is compressed and scrambled "
    "differently for every patch."
)
NO_NAMES = (
    "A replay does not name its players. It numbers each one's character, and kills and "
    "ultimates name characters by those numbers."
)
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
    """The file is not in a format the reader knows."""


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

    # None for something that happened before the first round began.
    round: int | None
    # Seconds into the round.
    time: float
    kind: str
    player: str | None = None
    target: str | None = None
    position: tuple[float, float, float] | None = None
    detail: Mapping[str, Any] = field(default_factory=dict)
    # Seconds since the replay began.
    at: float | None = None


@dataclass(frozen=True, slots=True)
class Replay:
    """A replay once it has been read: who played, and everything that happened in order."""

    file: ReplayFile
    map: str | None
    players: tuple[str, ...]
    events: tuple[ReplayEvent, ...]
    # What the file says about the match: its ID, length, game version and the like.
    about: Mapping[str, Any] = field(default_factory=dict)
    # Parts of the file that could not be read. Reading went on past each of them.
    problems: tuple[str, ...] = ()
    # What the reader leaves unread in every replay, in words.
    unread: tuple[str, ...] = ()
    # The match's scoreboard from tracker.gg, when it is saved: names, teams and positions.
    scoreboard: MatchDetails | None = None
    # Seconds from the start of the replay to its end, when the whole file could be read.
    ended_at: float | None = None
    # Each player's agent, keyed by their account, as the header lists them.
    loadouts: Mapping[str, str] = field(default_factory=dict)
    # Where everyone stood and looked, from the network data, when vrfkit read it.
    network: Network | None = None


class ReplayParser(Protocol):
    def parse(self, file: ReplayFile) -> Replay:
        """Read a replay file, as far as it can be read.

        Raises ReplayNotSupportedError for a file not in a format it knows. A
        damaged part goes into the Replay's problems, and reading goes on past
        it. An OSError, EOFError, ValueError or struct.error on the way is
        reported as ReplayError.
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


UTILITY = Planned(
    "utility",
    "every ability use, with who it hit and for how long",
    (
        "How many flashes blinded an enemy, and how many blinded a teammate",
        "How many stuns, slows and reveals were followed by a kill",
        "How long smokes and walls covered what they were meant to cover",
    ),
)
PLANNED = (UTILITY,)
# What analyze_replay runs before the planned analyses.
BUILT = ("rounds", "round_state", "line_of_sight", "movement")

# The analyzers that exist, by name. A planned one goes here once it is built.
ANALYZERS: dict[str, ReplayAnalyzer] = {
    analyzer.name: analyzer
    for analyzer in (Summary(), Rounds(), RoundState(), LineOfSight(), Movement())
}


class VrfReader:
    """Reads VALORANT's .vrf files, as far as they can be read without the game."""

    def parse(self, file: ReplayFile) -> Replay:
        try:
            found = vrf.read(file.path)
        except vrf.NotAReplayError as exc:
            raise ReplayNotSupportedError(f"{file.path.name} {exc}") from exc
        return from_vrf(file, found)


def from_vrf(file: ReplayFile, found: vrf.VrfReplay) -> Replay:
    """What was read from a .vrf file, as a Replay whose events are placed in rounds."""
    events = sorted(found.events, key=lambda event: event.at_ms)
    starts, numbers, lost = _round_starts(events)
    timeline = []
    for event in events:
        index = bisect.bisect_right(starts, event.at_ms) - 1
        began = starts[index] if index >= 0 else 0
        timeline.append(
            ReplayEvent(
                round=numbers[index] if index >= 0 else None,
                time=(event.at_ms - began) / 1000,
                kind=event.kind,
                detail=_detail(event),
                at=event.at_ms / 1000,
            )
        )
    seconds = found.length_ms / 1000 if found.length_ms else None
    level = found.levels[0] if found.levels else None
    about = {
        "match_id": found.match_id() or uuid_in(file.path.stem),
        "length": clock(seconds) if seconds else None,
        "length_seconds": round(seconds) if seconds else None,
        "recorded_at": found.recorded_at.isoformat(timespec="seconds")
        if found.recorded_at
        else None,
        "game_version": found.game_version,
        # The level as the file names it, when the map's name is not known here.
        "level": level[:200] if level and not vrf.known_level(level) else None,
        "agents": found.agents(),
    }
    return Replay(
        file,
        found.map,
        (),
        tuple(timeline),
        about=_shown(about),
        problems=(*found.problems, *lost),
        unread=(NOT_READ, NO_NAMES),
        # A file cut short still says how long the whole match was, which its last round did not.
        ended_at=seconds if found.whole else None,
        loadouts=found.loadouts(),
    )


def _round_starts(events: Sequence[vrf.Event]) -> tuple[list[int], list[int], list[str]]:
    """When each round began, in ms, the round's number, and what is missing.

    A round start carries the game's own round number, counting from 0, so a
    start that could not be read leaves a gap rather than shifting every round
    after it. A start sent twice for one round counts once.
    """
    starts: list[int] = []
    given: list[int | None] = []
    for event in events:
        if event.kind != "round_start":
            continue
        number = event.words[0] if event.words else None
        if number is not None and given and number == given[-1]:
            continue
        starts.append(event.at_ms)
        given.append(number)
    own = [number for number in given if number is not None]
    if len(own) != len(given) or any(b <= a for a, b in pairwise(own)):
        return starts, list(range(1, len(starts) + 1)), []
    numbers = [number + 1 for number in own]
    lost = []
    for before, after in pairwise([0, *numbers]):
        if after > before + 1:
            missing = (
                f"round {before + 1}"
                if after == before + 2
                else f"rounds {before + 1} to {after - 1}"
            )
            where = f"counted in round {before}" if before else "not placed in any round"
            lost.append(f"The start of {missing} could not be read, so its events are {where}.")
    return starts, numbers, lost


def _detail(event: vrf.Event) -> dict[str, int]:
    if event.words is None:
        return {}
    if event.kind == "kill":
        return {"killer": event.words[0], "victim": event.words[1]}
    if event.kind == "ultimate":
        return {"character": event.words[0]}
    return {}


def uuid_in(text: str) -> str | None:
    """The UUID text is, such as a replay named after its match, or None."""
    found = re.fullmatch(
        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", text.strip(), re.IGNORECASE
    )
    return found[0].lower() if found else None


parser: ReplayParser = VrfReader()


def look_inside(file: ReplayFile) -> dict[str, Any]:
    """A quick look at a replay's start: which match it is of, without reading it all."""
    try:
        found = vrf.peek(file.path)
    except vrf.NotAReplayError as exc:
        return {"readable": False, "note": f"This file {exc}"}
    except OSError as exc:
        return {"readable": False, "note": f"This file could not be read: {exc.strerror or exc}"}
    except Exception:
        # One odd file must not take the whole listing down.
        log.exception("looking inside %s failed", file.path.name)
        return {"readable": False, "note": "This file could not be read."}
    seconds = found.length_ms / 1000 if found.length_ms else None
    return _shown(
        {
            "match_id": found.match_id() or uuid_in(file.path.stem),
            "map": found.map,
            "length": clock(seconds) if seconds else None,
            "recorded_at": found.recorded_at.isoformat(timespec="seconds")
            if found.recorded_at
            else None,
            "game_version": found.game_version,
        }
    )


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


def load(
    replay: ReplayFile,
    *,
    scoreboard: MatchDetails | None = None,
    network: Network | None = None,
) -> Replay:
    """Read a replay with the parser, with the match's scoreboard and network data added.

    Raises ReplayNotSupportedError for a file not in a format the parser knows,
    and ReplayError for one that cannot be read.
    """
    try:
        match = parser.parse(replay)
    except ReplayError:
        raise
    except (OSError, EOFError, ValueError, struct.error) as exc:
        raise ReplayError(f"{replay.path.name} could not be read: {exc}") from exc
    if scoreboard is not None or network is not None:
        match = dataclasses.replace(match, scoreboard=scoreboard, network=network)
    return match


def analyze(
    replay: ReplayFile,
    planned: Sequence[Planned],
    meanwhile: str,
    *,
    also: Sequence[str] = (),
    mention: Sequence[Planned] = (),
    scoreboard: MatchDetails | None = None,
    network: Network | None = None,
    optional: Collection[str] = (),
) -> dict[str, Any]:
    """Read a replay and run the analyses asked for, as far as they go.

    "summary" always runs, then the analyzers named in also, then those of the
    planned analyses that are built. The others are listed as not built yet,
    with meanwhile: the tools that answer something like them today. An
    analysis that cannot be done for this replay says why in not_available,
    one that fails is named in failed, and the rest still run. What could not
    be read from the file is in problems. mention lists more planned analyses
    as not built yet without making the answer partial. scoreboard is the
    match's saved scoreboard from tracker.gg, and network what vrfkit read from
    the replay's network data, for the analyses that use them. optional names
    analyses this setup cannot do for any replay, such as movement without
    vrfkit: they say why in not_available without making the answer partial.
    """
    try:
        match = load(replay, scoreboard=scoreboard, network=network)
    except ReplayNotSupportedError as exc:
        return unreadable(replay, str(exc), meanwhile)
    results: dict[str, Any] = {}
    unavailable: dict[str, str] = {}
    failed: dict[str, str] = {}
    for name in dict.fromkeys(["summary", *also, *(plan.name for plan in planned)]):
        analyzer = ANALYZERS.get(name)
        if analyzer is None:
            continue
        try:
            results[name] = analyzer.analyze(match)
        except NotAvailable as exc:
            unavailable[name] = str(exc)
        except Exception as exc:
            # One analysis going wrong leaves the others standing.
            log.exception("replay analysis %s failed", name)
            failed[name] = f"{type(exc).__name__}: {exc}"
    missing = [plan.describe() for plan in planned if plan.name not in ANALYZERS]
    later = [plan.describe() for plan in mention if plan.name not in ANALYZERS]
    partial = missing or set(unavailable) - set(optional) or failed or match.problems
    return _shown(
        {
            "status": "partial" if partial else "ok",
            "replay": replay.describe(),
            "results": results,
            "not_available": unavailable,
            "failed": failed,
            "problems": list(match.problems),
            "not_built_yet": missing + later,
            "meanwhile": meanwhile if missing or later else None,
            "limitations": [LOCAL_ONLY, *match.unread],
        }
    )


def unreadable(replay: ReplayFile, reason: str, meanwhile: str) -> dict[str, Any]:
    """What a replay tool answers for a file that is not in a format the reader knows."""
    match_id = uuid_in(replay.path.stem)
    return _shown(
        {
            "status": "unreadable",
            "message": reason,
            "replay": replay.describe(),
            "match_id": match_id,
            "match_id_note": "Taken from the file's name. The game names a replay after its "
            "match, so get_match_details takes it."
            if match_id
            else None,
            "meanwhile": meanwhile,
            "limitations": [LOCAL_ONLY],
        }
    )
