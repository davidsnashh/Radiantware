"""VALORANT replay files built byte by byte, laid out the way the game lays them out."""

import json
import math
import struct

from models import Kill, MatchDetails, MatchPlayer, MatchTeam, Round, Spot
from scraper import vrf

MATCH_ID = "02d4d478-1dfb-4412-9a77-29ca29105a9d"
LOCAL_REPLAY = struct.pack("<4I", 0x95A4F03E, 0x7E0B49E4, 0xBA43D356, 0x94FF87D9)
# 2026-11-20 19:03:12, in Unreal's 100 ns ticks since the start of year 1.
RECORDED = 639_307_981_920_000_000
TAGS = {
    "characterDeath": 8,
    "characterUltimateUsed": 11,
    "roundStarted": 2,
    "switchTeams": 3,
    "spikePlanted": 4,
    "spikeDefused": 5,
    "spikeExploded": 6,
}
# The names the game writes into each kind of event, as vrfkit found them.
NAMES = {
    "characterDeath": "EReplayEventGroup::CharacterDeath",
    "characterUltimateUsed": "EReplayEventGroup::CharacterUltimateUsed",
    "roundStarted": "EReplayEventGroup::RoundStart",
    "switchTeams": "EReplayEventGroup::SwitchTeams",
    "spikePlanted": "EReplayEventGroup::SpikePlanted",
    "spikeDefused": "EReplayEventGroup::SpikeDefused",
    "spikeExploded": "EReplayEventGroup::SpikeExploded",
}
JETT = "add6443a-41bd-e414-f6ad-e58d267f4e95"
SOVA = "320b2a48-4d9b-a075-30f1-1f93a9b638fa"
LOADOUTS = json.dumps(
    {
        "playerLoadouts": [
            {"subject": "11111111-1111-1111-1111-111111111111", "characterId": JETT, "items": {}},
            {"subject": "22222222-2222-2222-2222-222222222222", "characterId": SOVA, "items": {}},
        ],
        "matchID": MATCH_ID,
    }
)


def text(value, *, wide=None):
    """An Unreal string: its length with a closing zero, then the letters."""
    if value == "":
        return struct.pack("<i", 0)
    if wide if wide is not None else not value.isascii():
        data = (value + "\0").encode("utf-16-le")
        return struct.pack("<i", -(len(data) // 2)) + data
    data = (value + "\0").encode("latin-1")
    return struct.pack("<i", len(data)) + data


def info(
    *,
    magic=vrf.FILE_MAGIC,
    version=7,
    length_ms=300_000,
    name=MATCH_ID,
    live=False,
    ticks=RECORDED,
    encrypted=False,
    key=b"",
    layout=7,
):
    custom = struct.pack("<i", 1) + LOCAL_REPLAY + struct.pack("<i", layout)
    return (
        struct.pack("<II", magic, version)
        + custom
        + struct.pack("<iII", length_ms, 480_767_974, 5_090_349)
        + text(name.ljust(256), wide=True)
        + struct.pack("<IqII", live, ticks, 1, encrypted)
        + struct.pack("<i", len(key))
        + key
    )


# The branches vrfkit lists as having no block of Riot's own after the branch name.
WITHOUT_RIOT_BLOCK = {
    f"++Ares-Core+release-{patch}"
    for patch in (
        "11.06",
        "11.07",
        "11.08",
        "11.09",
        "11.10",
        "11.11",
        "12.00",
        "12.01",
        "12.02",
        "12.03",
        "12.04",
        "12.05",
    )
}


def header(
    *,
    branch="++Ares-Core+release-13.10",
    levels=("/Game/Maps/Triad/Triad", "/Game/Maps/Triad/Triad_Callout_Volumes"),
    game_data=(LOADOUTS,),
    riot_block=None,
    version=19,
):
    if riot_block is None:
        riot_block = branch not in WITHOUT_RIOT_BLOCK
    out = struct.pack("<II", vrf.HEADER_MAGIC, version)
    if version >= 19:
        out += struct.pack("<i", 1) + bytes(16) + struct.pack("<i", 9)
    out += struct.pack("<III", 1234, 32, 0) + bytes(16)
    out += struct.pack("<HHHI", 5, 3, 2, 2_152_573_997) + text(branch)
    if riot_block:
        # vrfkit found it holds a short string such as "18".
        out += text("18")
    if version >= 17:
        out += struct.pack("<III", 522, 1009, 0)
    out += struct.pack("<i", len(levels))
    for level in levels:
        out += text(level) + struct.pack("<I", 0)
    out += struct.pack("<I", 2)
    out += struct.pack("<i", len(game_data)) + b"".join(text(entry) for entry in game_data)
    if version >= 18:
        out += struct.pack("<4f", 0, 8, 0, 0) + text("LinuxServer") + bytes([4, 2])
    return out


def payload(group, at_ms, words=(), *, name=None, seconds=None, tag=None):
    """An event's payload: its tag, its numbers, its name and its time."""
    return (
        struct.pack("<I", TAGS.get(group, 99) if tag is None else tag)
        + b"".join(struct.pack("<I", word) for word in words)
        + text(name if name is not None else NAMES.get(group, "EReplayEventGroup::Other"))
        + struct.pack("<f", at_ms / 1000 if seconds is None else seconds)
    )


def event(group, at_ms, words=(), *, body=None, **layout):
    body = payload(group, at_ms, words, **layout) if body is None else body
    return (
        text(f"{MATCH_ID}_{at_ms:032x}")
        + text(group)
        + text("")
        + struct.pack("<IIi", at_ms, at_ms, len(body))
        + body
    )


def chunk(kind, body):
    return struct.pack("<Ii", kind, len(body)) + body


def network(start_ms, end_ms, size=64):
    data = bytes(range(256)) * (size // 256 + 1)
    return struct.pack("<IIii", start_ms, end_ms, size, size * 4) + data[:size]


def checkpoint(at_ms):
    return (
        text(f"checkpoint{at_ms}")
        + text("checkpoint")
        + text("0")
        + struct.pack("<IIi", at_ms, at_ms, 4)
        + b"\0\0\0\0"
    )


# A short match: 3 rounds, characters 101 to 104.
TIMELINE = (
    ("roundStarted", 1_000, (0,)),
    ("characterDeath", 46_000, (101, 102)),
    ("characterDeath", 48_500, (103, 101)),
    ("characterUltimateUsed", 60_000, (103,)),
    ("spikePlanted", 80_000, ()),
    ("spikeExploded", 125_000, ()),
    ("roundStarted", 140_000, (1,)),
    ("characterDeath", 175_000, (102, 104)),
    ("spikePlanted", 190_000, ()),
    ("spikeDefused", 220_000, ()),
    ("switchTeams", 230_000, (12,)),
    ("roundStarted", 235_000, (2,)),
    ("characterDeath", 270_000, (104, 103)),
    ("characterDeath", 271_000, (104, 104)),
)


def replay(*, timeline=TIMELINE, start=None, head=None, tail=b""):
    """A whole replay: the info section, the header, then events among network data."""
    out = info() if start is None else start
    out += chunk(vrf.HEADER, header() if head is None else head)
    out += chunk(vrf.REPLAY_DATA, network(0, 1_000))
    for group, at_ms, words in timeline:
        out += chunk(vrf.EVENT, event(group, at_ms, words))
        out += chunk(vrf.REPLAY_DATA, network(at_ms, at_ms + 500))
    out += chunk(vrf.CHECKPOINT, checkpoint(150_000))
    return out + tail


# The same match as tracker.gg keeps it. Characters 101 to 104 are these players.
ACE, BEE, CEE, DEE = "Ace#AAA", "Bee#BBB", "Cee#CCC", "Dee#DDD"
CHARACTER = {101: ACE, 102: BEE, 103: CEE, 104: DEE}
# Places on Haven: the courtyard sees B Site and the window, and A Site sees none of them.
COURTYARD = (1822.1, -6712.7)
B_SITE = (1884.7, -9231.3)
WINDOW = (1950.2, -5567.9)
A_SITE = (6309.3, -9225.7)


def facing(source, target):
    """The view, in radians, of someone at source looking at target."""
    return math.atan2(target[1] - source[1], target[0] - source[0])


def stand(name, where, view):
    return Spot(riot_id=name, x=where[0], y=where[1], view=view)


def scoreboard(*, shift=-30.0, rounds=None):
    """Tracker.gg's scoreboard of the sample replay's match. shift moves tracker.gg's clock
    against the replay's: its rounds start when the barriers drop, not with the buy phase."""
    first = [
        Kill(
            time=45.0 + shift,
            killer=ACE,
            victim=BEE,
            victim_pos=list(B_SITE),
            spots=[
                stand(ACE, COURTYARD, facing(COURTYARD, B_SITE)),
                stand(BEE, B_SITE, facing(COURTYARD, B_SITE)),
                stand(CEE, WINDOW, facing(WINDOW, COURTYARD)),
                stand(DEE, A_SITE, 0.0),
            ],
        ),
        Kill(
            time=47.5 + shift,
            killer=CEE,
            victim=ACE,
            victim_pos=list(COURTYARD),
            spots=[
                stand(ACE, COURTYARD, facing(COURTYARD, B_SITE)),
                stand(CEE, WINDOW, facing(WINDOW, COURTYARD)),
                stand(DEE, A_SITE, 0.0),
            ],
        ),
    ]
    log = rounds or [
        Round(round=1, winner="Blue", ending="Bomb detonated", kills=first),
        Round(
            round=2,
            winner="Red",
            ending="Bomb defused",
            kills=[Kill(time=35.0 + shift, killer=BEE, victim=DEE)],
        ),
        Round(
            round=3,
            winner="Red",
            ending="Elimination",
            kills=[
                Kill(time=35.0 + shift, killer=DEE, victim=CEE),
                Kill(time=36.0 + shift, killer=DEE, victim=DEE),
            ],
        ),
    ]
    return MatchDetails(
        match_id=MATCH_ID,
        map="Haven",
        teams=[
            MatchTeam(team="Red", rounds_won=2),
            MatchTeam(team="Blue", rounds_won=1),
        ],
        players=[
            MatchPlayer(riot_id=ACE, team="Red", agent="Jett"),
            MatchPlayer(riot_id=DEE, team="Red", agent="Sage"),
            MatchPlayer(riot_id=BEE, team="Blue", agent="Sova"),
            MatchPlayer(riot_id=CEE, team="Blue", agent="Omen"),
        ],
        round_log=log,
    )
