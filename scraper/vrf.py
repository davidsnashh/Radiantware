"""VALORANT replay files (.vrf): the parts that can be read without the game.

A .vrf file is an Unreal Engine network replay. The game server records it and
the game downloads it. After a short info section the file is a run of chunks:

    Header      the match: its map, the game version, the agents played
    Event       the server's own timeline: round starts, kills, ultimates,
                and spike plants, defuses and explosions
    ReplayData  the rest of the match, as network traffic
    Checkpoint  snapshots of that traffic, to skip ahead with

Header and Event chunks are stored as they are, and are read here. The network
traffic is compressed with Oodle and scrambled in a way that changes with every
patch, so those chunks are only counted.

The layout is Unreal's local replay format with VALORANT's changes, as worked
out by the vrfkit and ValorantReplayParser projects. Reading does not stop at
the first damaged part: each one is noted in problems and skipped, and reading
goes on with the rest.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
import struct
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

FILE_MAGIC = 0x43F4EFDD
# What other Unreal games start their replays with.
UNREAL_MAGIC = 0x1CA2E27F
HEADER_MAGIC = 0x2CF5A13D
FILE_VERSION = 7
# The custom version that says which layout of the local replay format a file has.
LOCAL_REPLAY = struct.pack("<4I", 0x95A4F03E, 0x7E0B49E4, 0xBA43D356, 0x94FF87D9)
HEADER, REPLAY_DATA, CHECKPOINT, EVENT = 0, 1, 2, 3

# Far above anything in a real replay, so that a damaged file cannot make reading slow or big.
_MAX_INFO = 256 * 1024
_MAX_HEADER = 16 * 1024 * 1024
_MAX_EVENT = 1024 * 1024
_MAX_STRING = 1024 * 1024
_MAX_ITEMS = 1024
_MAX_GAME_DATA = 128
_MAX_KEY = 4096
_MAX_CHUNKS = 100_000
_MAX_EVENTS = 50_000
# A peek for a listing gives up on finding the header after this many chunks.
_PEEK_CHUNKS = 16
# An event payload's own time agrees with its chunk's to within this many ms.
_TIME_SLACK_MS = 1.001
# Unreal counts time in 100 ns ticks from the start of year 1.
_EPOCH = datetime(1, 1, 1)
_TICKS_PER_MICROSECOND = 10
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
_MATCH_ID = re.compile(r"match_?id\W{0,4}(" + _UUID.pattern + ")", re.IGNORECASE)
_VERSION = re.compile(r"release-(?:[a-z]+-)?(\d{1,4})\.(\d{1,4})\b", re.IGNORECASE)
# VALORANT added a block of its own after the branch name in 12.06.
_RIOT_BLOCK_SINCE = (12, 6)

# What valorant-api.com lists for each level on 30 November 2026.
MAPS = {
    "/Game/Maps/Ascent/Ascent": "Ascent",
    "/Game/Maps/Bonsai/Bonsai": "Split",
    "/Game/Maps/Canyon/Canyon": "Fracture",
    "/Game/Maps/Duality/Duality": "Bind",
    "/Game/Maps/Foxtrot/Foxtrot": "Breeze",
    "/Game/Maps/Infinity/Infinity": "Abyss",
    "/Game/Maps/Jam/Jam": "Lotus",
    "/Game/Maps/Juliett/Juliett": "Sunset",
    "/Game/Maps/Pitt/Pitt": "Pearl",
    "/Game/Maps/Plummet/Plummet": "Summit",
    "/Game/Maps/Port/Port": "Icebox",
    "/Game/Maps/Rook/Rook": "Corrode",
    "/Game/Maps/Triad/Triad": "Haven",
    "/Game/Maps/AbilityDraft/AbilityDraft": "Gauntlet",
    "/Game/Maps/Duel/Duel_1/Skirmish_A": "Skirmish A",
    "/Game/Maps/Duel/Duel_2/Skirmish_B": "Skirmish B",
    "/Game/Maps/Duel/Duel_3/Skirmish_C": "Skirmish C",
    "/Game/Maps/Duel/Duel_Platform/Skirmish_D": "Skirmish D",
    "/Game/Maps/Duel/Duel_Heady/Skirmish_E": "Skirmish E",
    "/Game/Maps/HURM/HURM_Alley/HURM_Alley": "District",
    "/Game/Maps/HURM/HURM_Bowl/HURM_Bowl": "Kasbah",
    "/Game/Maps/HURM/HURM_Helix/HURM_Helix": "Drift",
    "/Game/Maps/HURM/HURM_HighTide/HURM_HighTide": "Glitch",
    "/Game/Maps/HURM/HURM_Yard/HURM_Yard": "Piazza",
    "/Game/Maps/NPEV2/NPEV2": "Basic Training",
    "/Game/Maps/Poveglia/Range": "The Range",
    "/Game/Maps/PovegliaV2/RangeV2": "The Range",
}
_MAPS = {path.casefold(): name for path, name in MAPS.items()}

# Agent IDs as valorant-api.com lists them on 30 November 2026.
AGENTS = {
    "41fb69c1-4189-7b37-f117-bcaf1e96f1bf": "Astra",
    "5f8d3a7f-467b-97f3-062c-13acf203c006": "Breach",
    "9f0d8ba9-4140-b941-57d3-a7ad57c6b417": "Brimstone",
    "22697a3d-45bf-8dd7-4fec-84a9e28c69d7": "Chamber",
    "1dbf2edd-4729-0984-3115-daa5eed44993": "Clove",
    "117ed9e3-49f3-6512-3ccf-0cada7e3823b": "Cypher",
    "cc8b64c8-4b25-4ff9-6e7f-37b4da43d235": "Deadlock",
    "dade69b4-4f5a-8528-247b-219e5a1facd6": "Fade",
    "e370fa57-4757-3604-3648-499e1f642d3f": "Gekko",
    "95b78ed7-4637-86d9-7e41-71ba8c293152": "Harbor",
    "ddd5a15c-4fbe-42fa-3789-11a55ca5ee04": "Hush",
    "0e38b510-41a8-5780-5e8f-568b2a4f2d6c": "Iso",
    "add6443a-41bd-e414-f6ad-e58d267f4e95": "Jett",
    "601dbbe7-43ce-be57-2a40-4abd24953621": "KAY/O",
    "1e58de9c-4950-5125-93e9-a0aee9f98746": "Killjoy",
    "7c8a4701-4de6-9355-b254-e09bc2a34b72": "Miks",
    "bb2a4828-46eb-8cd1-e765-15848195d751": "Neon",
    "8e253930-4c05-31dd-1b6c-968525494517": "Omen",
    "eb93336a-449b-9c1b-0a54-a891f7921d69": "Phoenix",
    "f94c3b30-42be-e959-889c-5aa313dba261": "Raze",
    "a3bfb853-43b2-7238-a4f1-ad90e9e46bcc": "Reyna",
    "569fdd95-4d10-43ab-ca70-79becc718b46": "Sage",
    "6f2a04ca-43e0-be17-7f36-b3908627744d": "Skye",
    "320b2a48-4d9b-a075-30f1-1f93a9b638fa": "Sova",
    "b444168c-4e35-8076-db47-ef9bf368f384": "Tejo",
    "92eeef5d-43b5-1d4a-8d03-b3927a09034b": "Veto",
    "707eab51-4836-f488-046a-cda6bf494859": "Viper",
    "efba5359-4016-a1e5-7626-b1ae76895940": "Vyse",
    "df1cb487-4902-002e-5c17-d28e83e78588": "Waylay",
    "7f94d92c-4234-0a36-9646-3a87eb8b5c89": "Yoru",
}


@dataclass(frozen=True, slots=True)
class Layout:
    """How the payload of one kind of event is laid out: a tag, some numbers, a name, a time."""

    kind: str
    words: int
    name: str


# The event groups whose payloads vrfkit measured across a thousand replays.
LAYOUTS = {
    "characterDeath": Layout("kill", 2, "EReplayEventGroup::CharacterDeath"),
    "characterUltimateUsed": Layout("ultimate", 1, "EReplayEventGroup::CharacterUltimateUsed"),
    "roundStarted": Layout("round_start", 1, "EReplayEventGroup::RoundStart"),
    "switchTeams": Layout("side_switch", 1, "EReplayEventGroup::SwitchTeams"),
    "spikePlanted": Layout("plant", 0, "EReplayEventGroup::SpikePlanted"),
    "spikeDefused": Layout("defuse", 0, "EReplayEventGroup::SpikeDefused"),
    "spikeExploded": Layout("detonation", 0, "EReplayEventGroup::SpikeExploded"),
}


class NotAReplayError(Exception):
    """The file is not a VALORANT replay, or not one this reader can find its way into.

    The message is written to follow the file's name: "is not a VALORANT replay...".
    """


class _Damaged(Exception):
    """Part of the file does not hold what its layout says it should."""


@dataclass(frozen=True, slots=True)
class Event:
    """One entry of the timeline the server wrote."""

    group: str
    # Milliseconds since the replay began.
    at_ms: int
    # The numbers the event carries, such as who killed whom. None when the payload is not
    # laid out as known.
    words: tuple[int, ...] | None = None

    @property
    def kind(self) -> str:
        layout = LAYOUTS.get(self.group)
        return layout.kind if layout else self.group


@dataclass(slots=True)
class VrfReplay:
    """Everything that could be read from one file. What could not be read is in problems."""

    size: int
    length_ms: int | None = None
    recorded_at: datetime | None = None
    live: bool = False
    encrypted: bool = False
    name: str = ""
    branch: str | None = None
    engine: str | None = None
    levels: list[str] = field(default_factory=list)
    game_data: list[str] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    chunks: Counter[str] = field(default_factory=Counter)
    problems: list[str] = field(default_factory=list)
    # Whether the chunks were read right to the end of the file.
    whole: bool = False

    @property
    def map(self) -> str | None:
        return map_name(self.levels[0]) if self.levels else None

    @property
    def game_version(self) -> str | None:
        """The patch, such as "13.10", as the branch the game was built from names it."""
        found = _VERSION.search(self.branch or "")
        return f"{found[1]}.{found[2]}" if found else None

    def match_id(self) -> str | None:
        """The match's ID as the replay gives it: in the header, or else as its name."""
        for text in self.game_data:
            found = _MATCH_ID.search(text)
            if found:
                return found[1].lower()
        found = _UUID.search(self.name)
        return found[0].lower() if found else None

    def agents(self) -> list[str]:
        """The agents played, one per player, as far as the header lists them."""
        return sorted(self.loadouts().values())

    def loadouts(self) -> dict[str, str]:
        """Each player's agent by name, keyed by their account where the header gives it."""
        picked: dict[str, str] = {}
        for text in self.game_data:
            for player, agent in _loadouts(text):
                picked.setdefault(player, agent)
        return {
            player: AGENTS.get(agent, f"unknown agent {agent}") for player, agent in picked.items()
        }


def map_name(level: str) -> str:
    """A map's name from its level, or the level's own last part for a level not known here."""
    known = _MAPS.get(level.casefold())
    return known or _printable(level.rstrip("/").rsplit("/", 1)[-1] or level)


def known_level(level: str) -> bool:
    return level.casefold() in _MAPS


def read(path: Path) -> VrfReplay:
    """Read a replay as far as it can be read.

    Raises NotAReplayError for a file that is not a VALORANT replay, or whose
    start is too damaged to find the rest by, and OSError when the file cannot
    be opened or read.
    """
    return _read(path, peek=False)


def peek(path: Path) -> VrfReplay:
    """The info section and the header only: enough to tell which match a replay is of."""
    return _read(path, peek=True)


def _read(path: Path, *, peek: bool) -> VrfReplay:
    with _open(path) as handle:
        size = os.fstat(handle.fileno()).st_size
        found = VrfReplay(size=size)
        start = _read_info(handle, size, found)
        _read_chunks(handle, start, found, peek=peek)
    return found


def _open(path: Path) -> BinaryIO:
    # Without blocking, so that a pipe swapped in for the file cannot hang the read.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise NotAReplayError("is not a file.")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


class _Bytes:
    """Little-endian reads from a block of bytes. Reading past its end raises _Damaged."""

    __slots__ = ("data", "offset")

    def __init__(self, data: bytes, offset: int = 0) -> None:
        self.data = data
        self.offset = offset

    def skip(self, size: int) -> None:
        if size < 0 or size > len(self.data) - self.offset:
            raise _Damaged("it ends sooner than its layout says")
        self.offset += size

    def take(self, size: int) -> bytes:
        start = self.offset
        self.skip(size)
        return self.data[start : self.offset]

    def _unpack(self, code: str) -> Any:
        start = self.offset
        self.skip(struct.calcsize(code))
        return struct.unpack_from(code, self.data, start)[0]

    def u16(self) -> int:
        return self._unpack("<H")

    def u32(self) -> int:
        return self._unpack("<I")

    def i32(self) -> int:
        return self._unpack("<i")

    def i64(self) -> int:
        return self._unpack("<q")

    def f32(self) -> float:
        return self._unpack("<f")

    def count(self, most: int) -> int:
        number = self.i32()
        if not 0 <= number <= most:
            raise _Damaged(f"it gives a count of {number}, where at most {most} make sense")
        return number

    def string(self, most: int = _MAX_STRING) -> str:
        """An Unreal string: a length, then one byte per letter or, for a negative
        length, two. Either way the length counts a closing zero."""
        length = self.i32()
        wide = length < 0
        size = -length * 2 if wide else length
        if size > most:
            raise _Damaged("a piece of text in it is far longer than any real one")
        raw = self.take(size)
        text = raw.decode("utf-16-le", "replace") if wide else raw.decode("latin-1")
        return re.split("[\0￿]", text, maxsplit=1)[0]


def _read_info(handle: BinaryIO, size: int, found: VrfReplay) -> int:
    """Read the info section into found, and return where the chunks begin."""
    data = handle.read(min(size, _MAX_INFO))
    if len(data) < 8:
        raise NotAReplayError("is too short to be a replay.")
    magic, version = struct.unpack_from("<II", data)
    if magic == UNREAL_MAGIC:
        raise NotAReplayError("is a replay from another Unreal Engine game, not from VALORANT.")
    if magic != FILE_MAGIC:
        raise NotAReplayError("is not a VALORANT replay: it does not start the way one does.")
    if version != FILE_VERSION:
        raise NotAReplayError(
            f"is a VALORANT replay in a version of the format this reader does not know "
            f"({version}, where it knows {FILE_VERSION})."
        )
    info = _Bytes(data, 8)
    try:
        for _ in range(info.count(_MAX_ITEMS)):
            key, layout = info.take(16), info.i32()
            if key == LOCAL_REPLAY and layout != FILE_VERSION:
                raise NotAReplayError(
                    f"is a VALORANT replay in a version of the format this reader does not "
                    f"know ({layout}, where it knows {FILE_VERSION})."
                )
        length = info.i32()
        # The network version and changelist here say nothing the header does not.
        info.skip(8)
        found.name = info.string(64 * 1024).strip()
        found.live = info.u32() != 0
        found.recorded_at = _date(info.i64())
        info.skip(4)
        found.encrypted = info.u32() != 0
        info.skip(info.count(_MAX_KEY))
    except _Damaged as exc:
        raise NotAReplayError(f"is damaged at its start, where {exc}.") from exc
    found.length_ms = length if length > 0 else None
    if found.live:
        found.problems.append(
            "The replay is marked as still being recorded, so it may stop before the match did."
        )
    return info.offset


def _date(ticks: int) -> datetime | None:
    try:
        return (
            _EPOCH + timedelta(microseconds=ticks // _TICKS_PER_MICROSECOND) if ticks > 0 else None
        )
    except OverflowError:
        return None


def _read_chunks(handle: BinaryIO, position: int, found: VrfReplay, *, peek: bool) -> None:
    size = found.size
    header = False
    chunks = 0
    bad_events = 0
    odd_events: Counter[str] = Counter()
    stopped = False
    while position < size:
        if peek and (header or chunks == _PEEK_CHUNKS):
            return
        if chunks == _MAX_CHUNKS:
            found.problems.append(
                f"Reading stopped after {_MAX_CHUNKS:,} chunks, far more than a match has, "
                f"and the last {_amount(size - position)} were not read."
            )
            stopped = True
            break
        handle.seek(position)
        head = handle.read(8)
        if len(head) < 8:
            found.problems.append(
                f"The file ends with {_amount(size - position)} that are not a whole chunk, the "
                "way a replay that was cut short does."
            )
            stopped = True
            break
        kind, length = struct.unpack("<Ii", head)
        body = position + 8
        if kind == HEADER and length == 0:
            # No real header is empty, so this is where the file stops holding anything.
            left = _amount(size - position)
            found.problems.append(
                f"The last {left} of the file are empty, the way a download that was cut off "
                "leaves it. Everything before was read."
                if _zeros_from(handle, position)
                else f"The file is damaged {_amount(position)} in, where a chunk is empty. "
                f"Everything before it was read, and the last {left} were not."
            )
            stopped = True
            break
        if length < 0 or length > size - body:
            claim = (
                "gives its size as below zero"
                if length < 0
                else f"claims {_amount(length)} where {_amount(size - body)} are left"
            )
            found.problems.append(
                f"The file is cut short or damaged {_amount(position)} in: a chunk there "
                f"{claim}. Everything before it was read, and the last "
                f"{_amount(size - position)} were not."
            )
            stopped = True
            break
        chunks += 1
        if kind == HEADER and not header:
            header = True
            _read_header(handle, length, found)
        elif kind == EVENT:
            found.chunks["events"] += 1
            if not peek and not _read_event(handle, length, found, odd_events):
                bad_events += 1
        elif kind == REPLAY_DATA:
            found.chunks["network_data"] += 1
        elif kind == CHECKPOINT:
            found.chunks["checkpoints"] += 1
        else:
            found.chunks["other"] += 1
        position = body + length
    if peek:
        return
    found.whole = not stopped
    if not header:
        found.problems.append(
            "The file has no header, so its map, game version and agents are not known."
        )
    if bad_events:
        verb = "is" if bad_events == 1 else "are"
        found.problems.append(
            f"{bad_events} of the {found.chunks['events']} events could not be read and "
            f"{verb} left out."
        )
    if len(found.events) == _MAX_EVENTS and found.chunks["events"] > _MAX_EVENTS:
        found.problems.append(
            f"Only the first {_MAX_EVENTS:,} events were kept, far more than a match has."
        )
    if odd_events:
        if found.encrypted:
            found.problems.append(
                "The replay is encrypted, so what the events carry, such as who killed whom, "
                "cannot be read. When each one happened still can."
            )
        else:
            kinds = ", ".join(
                f"{LAYOUTS[group].kind} {count}" for group, count in odd_events.items()
            )
            found.problems.append(
                f"Some events are laid out differently from what this reader knows ({kinds}), "
                "so what they carry, such as who killed whom, is missing for them. When each "
                "one happened is still known."
            )


def _zeros_from(handle: BinaryIO, position: int) -> bool:
    """Whether the file holds nothing but zero bytes from position to its end."""
    handle.seek(position)
    while block := handle.read(1 << 20):
        if block.count(0) != len(block):
            return False
    return True


def _amount(size: int) -> str:
    if size < 1000:
        return f"{size} byte" if size == 1 else f"{size} bytes"
    if size < 1_000_000:
        return f"{size / 1000:.1f} KB"
    return f"{size / 1_000_000:.1f} MB"


def _read_header(handle: BinaryIO, length: int, found: VrfReplay) -> None:
    if length > _MAX_HEADER:
        found.problems.append(
            f"The header is {_amount(length)}, far bigger than a real one, so it was not read "
            "and the map, game version and agents are not known. The rest of the file was "
            "still read."
        )
        return
    data = handle.read(length)
    try:
        version, offset = _header_start(data, found)
    except _Damaged as exc:
        found.problems.append(
            f"The header could not be read, because {exc}, so the map, game version and agents "
            "are not known. The rest of the file was still read."
        )
        return
    try:
        levels, game_data = _header_rest(data, offset, version, found.branch or "")
    except _Damaged as exc:
        found.problems.append(
            f"The header could not be read past the game version, because {exc}, so the map "
            "and agents are not known. The rest of the file was still read."
        )
        return
    found.levels = levels
    if game_data is None:
        found.problems.append(
            "The header's game data could not be read, so the agents are not known."
        )
    else:
        found.game_data = game_data


def _header_start(data: bytes, found: VrfReplay) -> tuple[int, int]:
    """Read the header as far as the branch the game was built from, into found. Returns
    the header's version and where its next part starts."""
    head = _Bytes(data)
    if head.u32() != HEADER_MAGIC:
        raise _Damaged("it does not start the way a replay header does")
    version = head.u32()
    if version < 13:
        raise _Damaged(f"its version, {version}, is older than any VALORANT has used")
    if version >= 19:
        head.skip(20 * head.count(_MAX_ITEMS))
    # Network checksum and protocol versions, then a GUID that is new for every recording.
    head.skip(12 + 16)
    found.engine = f"{head.u16()}.{head.u16()}.{head.u16()}"
    head.skip(4)
    found.branch = head.string()
    return version, head.offset


def _header_rest(
    data: bytes, offset: int, version: int, branch: str
) -> tuple[list[str], list[str] | None]:
    """The levels and the game's own data, which follow the branch. VALORANT put a block
    of its own in between in 12.06. If the layout the branch calls for does not read,
    the other one is tried, and taken only if it names a map."""
    found = _VERSION.search(branch)
    riot_block = not found or (int(found[1]), int(found[2])) >= _RIOT_BLOCK_SINCE
    try:
        return _levels_and_game_data(data, offset, version, riot_block)
    except _Damaged as first:
        try:
            return _levels_and_game_data(data, offset, version, not riot_block)
        except _Damaged:
            raise first from None


def _levels_and_game_data(
    data: bytes, offset: int, version: int, riot_block: bool
) -> tuple[list[str], list[str] | None]:
    """The levels, and the game data or None when that part cannot be read."""
    head = _Bytes(data, offset)
    if riot_block:
        head.skip(head.u32())
    if version >= 17:
        # Package versions.
        head.skip(12)
    levels = []
    for _ in range(head.count(_MAX_ITEMS)):
        levels.append(head.string())
        head.skip(4)
    if not levels or not levels[0].startswith("/"):
        raise _Damaged("the map it names is not a map")
    try:
        # Flags, then the game's own data. Nothing after it is used.
        head.skip(4)
        return levels, [head.string() for _ in range(head.count(_MAX_GAME_DATA))]
    except _Damaged:
        return levels, None


def _read_event(handle: BinaryIO, length: int, found: VrfReplay, odd: Counter[str]) -> bool:
    """Read one event into found. False when it could not be read at all."""
    if length > _MAX_EVENT:
        return False
    chunk = _Bytes(handle.read(length))
    try:
        chunk.string()
        group = _printable(chunk.string(256))
        chunk.string()
        at_ms = chunk.u32()
        chunk.skip(4)
    except _Damaged:
        return False
    try:
        payload = chunk.take(chunk.i32())
    except _Damaged:
        # What it was and when are known, so it is kept without what it carries.
        payload = b""
    words = _words(group, at_ms, payload)
    if words is None and group in LAYOUTS:
        odd[group] += 1
    if len(found.events) < _MAX_EVENTS:
        found.events.append(Event(group or "unnamed", at_ms, words))
    return True


def _words(group: str, at_ms: int, payload: bytes) -> tuple[int, ...] | None:
    """The numbers in a payload of a known layout, if it really has that layout."""
    layout = LAYOUTS.get(group)
    if layout is None:
        return None
    body = _Bytes(payload)
    try:
        # The group's tag comes first. Riot may renumber tags, so it is not checked.
        body.skip(4)
        words = tuple(body.u32() for _ in range(layout.words))
        name = body.string(256)
        seconds = body.f32()
    except _Damaged:
        return None
    exact = body.offset == len(payload) and name == layout.name
    on_time = math.isfinite(seconds) and abs(seconds * 1000 - at_ms) <= _TIME_SLACK_MS
    return words if exact and on_time else None


def _printable(text: str) -> str:
    return "".join(char for char in text if char.isprintable())[:64]


def _loadouts(text: str) -> list[tuple[str, str]]:
    """(player, agent ID) pairs from the header's game data, which holds them as JSON.

    The exact shape is not documented, so any object with a character ID counts,
    named by its subject or by the key it sits under.
    """
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(text, start)
    except (ValueError, RecursionError):
        return []
    found: list[tuple[str, str]] = []
    stack: list[tuple[str, Any]] = [("", data)]
    seen = 0
    while stack and seen < 100_000:
        owner, node = stack.pop()
        seen += 1
        if isinstance(node, dict):
            keys = {str(key).casefold(): value for key, value in node.items()}
            agent = keys.get("characterid")
            if isinstance(agent, str) and _UUID.fullmatch(agent):
                player = keys.get("subject")
                player = player if isinstance(player, str) and player else owner
                found.append((player or f"player {len(found) + 1}", agent.lower()))
                continue
            stack.extend((str(key), value) for key, value in node.items())
        elif isinstance(node, list):
            stack.extend((f"{owner}[{index}]", value) for index, value in enumerate(node))
    return found
