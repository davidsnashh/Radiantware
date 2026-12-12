"""The analyses the replay tools run on a replay that has been read.

Each answers one kind of question from a Replay. Where the replay is silent,
the match's scoreboard from tracker.gg fills in when it is saved: the players'
names, teams and agents, how each round ended, and where everyone stood and
looked at each kill. The two are matched by lining up their kills round by round.
"""

from __future__ import annotations

import statistics
import weakref
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING, Any

from analysis import team_buy
from models import Kill, MatchDetails, Round, RoundPlayer

from . import maps as game_maps
from . import replay_movement, sightlines
from .vrfkit import Network

if TYPE_CHECKING:
    from .replay import Replay, ReplayEvent

ROUND_TIMES = (
    "started_at is the time since the replay began. The other times in a round are seconds "
    "since its buy phase began, which is when the replay starts a round; barriers usually drop "
    "30 seconds in, or 45 in the first round of each half."
)
CHARACTERS = (
    "One row per character: one player's agent, numbered as the replay numbers it. A player "
    "who reconnects can show up twice. A kill on a teammate does not count as a kill, as on "
    "scoreboards. first_deaths counts the rounds in which the character died first, whatever "
    "killed them, and first_kills those in which they made the first kill. multi_kills counts "
    "the rounds with three or more kills, and double_kills to aces the rounds with exactly "
    "two to five. ultimates counts the rounds in which the character used its ultimate."
)
KILLS = (
    "A kill with no killer, or whose killer is the victim, is a death to the spike, a fall or "
    "the like. traded_after is how many seconds later a teammate of the victim killed the "
    "killer, within 5 seconds. multi_kill_players lists the players with two or more kills in "
    "the round. ultimates counts the players who used theirs in a round: the replay writes some "
    "ultimates more than once."
)
_UNMATCHED = (
    "The saved scoreboard was not used, because {why}, so players are known only by the "
    "numbers the replay gives their characters, and teams are worked out from who killed whom."
)
NO_SCOREBOARD = (
    "The match's scoreboard is not saved, so players are known only by the numbers the replay "
    "gives their characters, teams are worked out from who killed whom, and there are no "
    "sight lines. get_match_details with the match_id saves it; then ask again."
)
REVIVES = (
    "The replay's timeline has no revives, so after a Sage or Clove revive a team has one "
    "more player alive than counted here."
)
# How far apart in seconds one kill may be in the replay and on the scoreboard, once the
# two clocks are lined up.
_SAME_KILL_S = 1.0
# Below this share of kills lined up, the scoreboard is not taken to be the same match.
_LINED_UP = 0.6
_MOST_KINDS = 20
_MULTI = {2: "double_kills", 3: "triple_kills", 4: "quadra_kills"}
# A death counts as traded when a teammate kills the killer within this many seconds.
TRADE_S = 5.0
_MOST_CHARACTERS = 30
# Splitting characters into two teams by trying every split stops being quick above this.
_MOST_TO_SPLIT = 14


class NotAvailable(Exception):
    """An analysis that cannot be done for this replay. The message says why, for the user."""


def shown(answer: Mapping[str, Any]) -> dict[str, Any]:
    """answer without the parts that say nothing."""
    return {key: value for key, value in answer.items() if value not in (None, [], {})}


def clock(seconds: float) -> str:
    """seconds as m:ss, or h:mm:ss from an hour on."""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def by_round(events: Iterable[ReplayEvent]) -> dict[int, list[ReplayEvent]]:
    rounds: dict[int, list[ReplayEvent]] = defaultdict(list)
    for event in events:
        if event.round is not None:
            rounds[event.round].append(event)
    return dict(sorted(rounds.items()))


def _known_kill(event: ReplayEvent) -> bool:
    return event.kind == "kill" and "victim" in event.detail


def _counts_as_kill(event: ReplayEvent, cast: Cast) -> bool:
    """A kill by another player on the other side, as the scoreboard counts kills. 0 is no one."""
    killer, victim = event.detail["killer"], event.detail["victim"]
    if not killer or killer == victim:
        return False
    sides = cast.teams.get(killer), cast.teams.get(victim)
    return None in sides or sides[0] != sides[1]


@dataclass
class Cast:
    """Who each character is, as far as the replay and the scoreboard tell."""

    names: dict[int, str] = field(default_factory=dict)
    teams: dict[int, str] = field(default_factory=dict)
    agents: dict[int, str] = field(default_factory=dict)
    # The scoreboard's kill matched to each of the replay's kills, by the replay's event.
    kills: dict[int, Kill] = field(default_factory=dict)
    # "scoreboard" when names and teams come from tracker.gg, "kills" when the teams were
    # worked out from who killed whom, or None when neither could be done.
    source: str | None = None
    lined_up: float | None = None
    # Why a saved scoreboard was not used, in words.
    note: str | None = None

    def who(self, character: int) -> str | int:
        return self.names.get(character, character)


def cast_of(replay: Replay) -> Cast:
    """Names, teams and agents for the replay's characters."""
    note = None
    cast = None
    if replay.scoreboard is not None:
        found = _from_scoreboard(replay, replay.scoreboard)
        if found.source:
            cast = found
        note = found.note
    if cast is None:
        cast = Cast(teams=_teams_from_kills(replay), source="kills", note=note)
    if replay.network is not None:
        # vrfkit knows each character's account, and the header each account's agent.
        for character, subject in replay.network.subjects.items():
            if agent := replay.loadouts.get(subject):
                cast.agents.setdefault(character, agent)
    return cast


def _from_scoreboard(replay: Replay, board: MatchDetails) -> Cast:
    """Who each character is, from the kills the replay and the scoreboard share.

    The kills are lined up round by round, and each character takes the name
    most of its kills point to. They are then lined up again by those names,
    so that two kills a moment apart cannot be swapped. A round with too few
    kills to tell how far apart the two clocks are takes the gap of the rounds
    that can tell.
    """
    theirs = {
        entry.round: [k for k in entry.kills or [] if k.killer and k.victim and k.time is not None]
        for entry in board.round_log or []
    }
    rounds = {
        number: [event for event in events if _known_kill(event)]
        for number, events in by_round(replay.events).items()
    }
    total = sum(len(mine) for mine in rounds.values())
    if not total:
        return Cast(note=_UNMATCHED.format(why="the replay has no kills it can read"))
    if not any(theirs.values()):
        return Cast(note=_UNMATCHED.format(why="the scoreboard has no kills round by round"))
    usual = _usual_shift(rounds, theirs)
    votes: dict[int, Counter[str]] = defaultdict(Counter)
    for number, mine in rounds.items():
        for event, kill in _line_up(mine, theirs.get(number, []), usual=usual):
            votes[event.detail["victim"]][kill.victim] += 1
            killer = event.detail["killer"]
            if killer and killer != event.detail["victim"]:
                votes[killer][kill.killer] += 1
    names = {character: count.most_common(1)[0][0] for character, count in votes.items()}
    cast = Cast()
    for number, mine in rounds.items():
        for event, kill in _line_up(mine, theirs.get(number, []), names, usual):
            cast.kills[id(event)] = kill
    share = len(cast.kills) / total
    if share < _LINED_UP:
        why = f"only {share:.0%} of the replay's kills line up with it"
        return Cast(lined_up=round(share, 3), note=_UNMATCHED.format(why=why))
    players = {player.riot_id: player for player in board.players}
    for character, name in names.items():
        cast.names[character] = name
        if player := players.get(name):
            if player.team:
                cast.teams[character] = player.team
            if player.agent:
                cast.agents[character] = player.agent
    cast.source = "scoreboard"
    cast.lined_up = round(share, 3)
    return cast


def _usual_shift(
    rounds: Mapping[int, Sequence[ReplayEvent]], theirs: Mapping[int, Sequence[Kill]]
) -> float | None:
    """How far apart the two clocks usually are, from the rounds where two kills or more
    line up."""
    shifts = []
    for number, mine in rounds.items():
        pairs = _line_up(mine, theirs.get(number, []))
        if len(pairs) >= 2:
            shifts.append(statistics.median(kill.time - event.time for event, kill in pairs))
    return statistics.median(shifts) if shifts else None


def _line_up(
    mine: Sequence[ReplayEvent],
    theirs: Sequence[Kill],
    names: Mapping[int, str] | None = None,
    usual: float | None = None,
) -> list[tuple[ReplayEvent, Kill]]:
    """The same kills in both timelines of one round.

    The two clocks start at different moments of a round, so every shift that
    puts one kill on another is tried, and the one that pairs the most kills is
    kept. Between shifts that pair as many, one within a second of the usual
    shift wins, then the one that puts them closest. With names, a kill only
    pairs with one between the same two players.
    """

    def same(event: ReplayEvent, kill: Kill) -> bool:
        if names is None:
            return True
        killer, victim = event.detail["killer"], event.detail["victim"]
        if kill.victim != names.get(victim):
            return False
        if killer and killer != victim:
            return kill.killer == names.get(killer)
        return kill.killer in (None, kill.victim)

    best: tuple[int, bool, float, list[tuple[ReplayEvent, Kill]]] = (0, False, 0.0, [])
    shifts = {round(k.time - e.time, 1) for e in mine for k in theirs if same(e, k)}
    for shift in sorted(shifts):
        used: set[int] = set()
        pairs = []
        off = 0.0
        for event in mine:
            gaps = [
                (abs(kill.time - shift - event.time), index)
                for index, kill in enumerate(theirs)
                if index not in used and same(event, kill)
            ]
            if gaps and (gap := min(gaps))[0] <= _SAME_KILL_S:
                used.add(gap[1])
                pairs.append((event, theirs[gap[1]]))
                off += gap[0]
        near = usual is not None and abs(shift - usual) <= _SAME_KILL_S
        if pairs and (len(pairs), near, -off) > (best[0], best[1], -best[2]):
            best = (len(pairs), near, off, pairs)
    return best[3]


def _teams_from_kills(replay: Replay) -> dict[int, str]:
    """Two teams, worked out as the split of characters with the most kills between them."""
    kills = [
        (event.detail["killer"], event.detail["victim"])
        for event in replay.events
        if _known_kill(event)
        and event.detail["killer"]
        and event.detail["victim"]
        and event.detail["killer"] != event.detail["victim"]
    ]
    characters = sorted({character for pair in kills for character in pair})
    if len(characters) < 2 or len(characters) > _MOST_TO_SPLIT:
        return {}
    first, rest = characters[0], characters[1:]
    best: tuple[int, frozenset[int]] = (-1, frozenset())
    for size in range(len(rest) + 1):
        for others in combinations(rest, size):
            one = frozenset((first, *others))
            across = sum((killer in one) != (victim in one) for killer, victim in kills)
            if across > best[0]:
                best = (across, one)
    one = best[1]
    if len(one) == len(characters):
        return {}
    return {character: "Team 1" if character in one else "Team 2" for character in characters}


class Summary:
    """The match: its map and size, length, date, game version, agents and how many of what."""

    name = "summary"

    def analyze(self, replay: Replay) -> dict[str, Any]:
        game_map = game_maps.find(replay.map) or game_maps.find(replay.about.get("level"))
        board = replay.scoreboard
        return shown(
            {
                "map": replay.map,
                "map_size_m": game_map.describe()["size_m"] if game_map else None,
                **replay.about,
                "score": {t.team: t.rounds_won for t in board.teams} if board else None,
                "players": list(replay.players),
                "rounds": len({event.round for event in replay.events} - {None}),
                "events": _kinds(replay.events),
            }
        )


def _ultimates(events: Iterable[ReplayEvent]) -> set[Any]:
    """Who used their ultimate, once each: the replay writes some ultimates more than once.
    Ultimates whose character could not be read are counted one by one."""
    return {
        (event.round, event.detail.get("character") or id(event))
        for event in events
        if event.kind == "ultimate"
    }


def _kinds(events: Sequence[ReplayEvent]) -> dict[str, int]:
    """How many events there are of each kind, the commonest first, with an ultimate counted
    once per player per round. A damaged file can hold any number of made-up kinds, so past
    twenty the rest are counted together."""
    counts = Counter(event.kind for event in events)
    if counts["ultimate"]:
        counts["ultimate"] = len(_ultimates(events))
    counts = counts.most_common()
    kinds = dict(counts[:_MOST_KINDS])
    if rest := sum(count for _, count in counts[_MOST_KINDS:]):
        kinds["other kinds"] = rest
    return kinds


def _trades(events: Sequence[ReplayEvent], cast: Cast) -> dict[int, tuple[float, int]]:
    """Deaths a teammate avenged within TRADE_S seconds, by event: how soon, and by whom."""
    kills = [event for event in events if _known_kill(event)]
    traded = {}
    for index, event in enumerate(kills):
        killer, victim = event.detail["killer"], event.detail["victim"]
        side = cast.teams.get(victim)
        if not killer or killer == victim or side is None:
            continue
        for later in kills[index + 1 :]:
            if later.time - event.time > TRADE_S:
                break
            avenger = later.detail["killer"]
            if later.detail["victim"] == killer and avenger and cast.teams.get(avenger) == side:
                traded[id(event)] = (round(later.time - event.time, 1), avenger)
                break
    return traded


class Rounds:
    """Round by round: when each began, its kills, the spike and the ultimates."""

    name = "rounds"

    def analyze(self, replay: Replay) -> dict[str, Any]:
        cast = cast_of(replay)
        rounds = by_round(replay.events)
        numbers = list(rounds)
        starts = {
            number: next((e.at for e in rounds[number] if e.kind == "round_start"), None)
            for number in numbers
        }
        # The last round ends with the replay, when the whole file was read.
        ends = [starts[after] for after in numbers[1:]] + [replay.ended_at]
        sight = _sight(replay, cast)
        rows = [
            self._row(number, rounds[number], starts[number], end, cast, sight)
            for number, end in zip(numbers, ends, strict=False)
        ]
        characters = self._characters(rounds, cast)
        return shown(
            {
                "times": ROUND_TIMES,
                "kills_note": KILLS,
                "rounds": rows,
                "characters": characters,
                "characters_note": CHARACTERS if characters else None,
                "names_note": None if cast.source == "scoreboard" else cast.note or NO_SCOREBOARD,
            }
        )

    @staticmethod
    def _row(
        number: int,
        events: list[ReplayEvent],
        start: float | None,
        end: float | None,
        cast: Cast,
        sight: Mapping[int, Mapping[str, Any]],
    ) -> dict[str, Any]:
        def first(kind: str) -> float | None:
            return next((round(e.time, 1) for e in events if e.kind == kind), None)

        traded = _trades(events, cast)
        kills = []
        for event in events:
            if event.kind != "kill":
                continue
            row: dict[str, Any] = {"at": round(event.time, 1)}
            if "victim" in event.detail:
                # 0 is no one: a death with no killer.
                if event.detail["killer"]:
                    row["killer"] = cast.who(event.detail["killer"])
                row["victim"] = cast.who(event.detail["victim"])
            row.update(sight.get(id(event), {}))
            if id(event) in traded:
                row["traded_after"] = traded[id(event)][0]
            kills.append(row)
        made = Counter(
            e.detail["killer"] for e in events if _known_kill(e) and _counts_as_kill(e, cast)
        )
        multi = [
            {"player": cast.who(character), "kills": count}
            for character, count in made.most_common()
            if count >= 2
        ]
        used = _ultimates(events)
        length = end - start if start is not None and end is not None and end >= start else None
        return shown(
            {
                "round": number,
                "started_at": clock(start) if start is not None else None,
                "seconds": round(length, 1) if length is not None else None,
                "kills": kills,
                "multi_kill_players": multi,
                "plant_at": first("plant"),
                "defuse_at": first("defuse"),
                "detonation_at": first("detonation"),
                "ultimates": len(used) or None,
                "side_switch_after": any(e.kind == "side_switch" for e in events) or None,
            }
        )

    @staticmethod
    def _characters(rounds: Mapping[int, list[ReplayEvent]], cast: Cast) -> list[dict[str, Any]]:
        """Kills, deaths, multi-kills, trades and ultimates of each character the replay numbers."""
        tally: dict[int, Counter[str]] = defaultdict(Counter)
        for events in rounds.values():
            first_death = first_kill = True
            ulted = set()
            made: Counter[int] = Counter()
            for _, avenger in _trades(events, cast).values():
                tally[avenger]["trade_kills"] += 1
            for event in events:
                # 0 is no one.
                if event.kind == "ultimate" and event.detail.get("character"):
                    ulted.add(event.detail["character"])
                if not _known_kill(event):
                    continue
                killer, victim = event.detail["killer"], event.detail["victim"]
                tally[victim]["deaths"] += 1
                if first_death:
                    tally[victim]["first_deaths"] += 1
                    first_death = False
                if _counts_as_kill(event, cast):
                    tally[killer]["kills"] += 1
                    made[killer] += 1
                    if first_kill:
                        tally[killer]["first_kills"] += 1
                        first_kill = False
            for event_id in _trades(events, cast):
                victim = next(e.detail["victim"] for e in events if id(e) == event_id)
                tally[victim]["deaths_traded"] += 1
            for character, count in made.items():
                if count >= 3:
                    tally[character]["multi_kills"] += 1
                if 2 <= count <= 4:
                    tally[character][_MULTI[count]] += 1
                elif count >= 5:
                    tally[character]["aces"] += 1
            for character in ulted:
                tally[character]["ultimates"] += 1
        counts = (
            "kills",
            "deaths",
            "first_kills",
            "first_deaths",
            "deaths_traded",
            "trade_kills",
            "multi_kills",
            "double_kills",
            "triple_kills",
            "quadra_kills",
            "aces",
            "ultimates",
        )
        rows = []
        for character in tally:
            row: dict[str, Any] = {"character": character}
            if character in cast.names:
                row["riot_id"] = cast.names[character]
            if character in cast.agents:
                row["agent"] = cast.agents[character]
            if character in cast.teams:
                row["team"] = cast.teams[character]
            row.update({count: tally[character][count] for count in counts})
            rows.append(row)
        rows.sort(key=lambda row: (-row["kills"], row["deaths"], row["character"]))
        # A match has ten; a damaged file can make up any number.
        return rows[:_MOST_CHARACTERS]


# What could be seen at each kill, kept for each replay's network data so that the
# analyses that need it work it out once.
_SEEN: weakref.WeakKeyDictionary[Network, dict[tuple, dict | None]] = weakref.WeakKeyDictionary()
# What a round's kill rows show of it; the rest is in get_replay_sight_lines.
_ROW_SIGHT = ("distance_m", "victim_faced_killer", "saw_first")


def map_of(replay: Replay) -> game_maps.GameMap | None:
    return game_maps.find(replay.map) or game_maps.find(replay.about.get("level"))


def network_sights(replay: Replay) -> dict[int, dict[str, Any]]:
    """What could be seen at each kill, from where vrfkit says everyone stood and looked."""
    network, game_map = replay.network, map_of(replay)
    if network is None or game_map is None:
        return {}
    known = _SEEN.setdefault(network, {})
    found = {}
    for event in replay.events:
        if not _known_kill(event):
            continue
        key = (event.at, event.detail["killer"], event.detail["victim"])
        if key not in known:
            known[key] = replay_movement.kill_sight(event, network, game_map)
        if known[key]:
            found[id(event)] = known[key]
    return found


def _sight(replay: Replay, cast: Cast) -> dict[int, dict[str, Any]]:
    """For each kill, what could be seen: from vrfkit's positions, or else from those on
    the saved scoreboard, for the kills that line up with it."""
    seen = network_sights(replay) or _scoreboard_sights(replay, cast)
    return {
        key: {k: v for k, v in row.items() if k in _ROW_SIGHT and v is not None}
        for key, row in seen.items()
    }


NETWORK_HOW = (
    "Positions and views are the replay's own, read by vrfkit twenty times a second. Sight is "
    "judged flat on the minimap's floor, with smokes blocking a line while they are up; boxes "
    "and doors do not. fights_seen_first counts the kills and deaths in which the player saw "
    "the other first. median_seconds_seeing_before_kill is how long the player had the victim "
    "in sight before the kill, and deaths_without_seeing_killer the deaths in which the "
    "victim never had the killer in sight. median_aim_off_deg is how many degrees across the "
    "player's view was from the enemy when the line between them opened, over the fights "
    "they won and lost: lower is better crosshair placement."
)
NO_VRFKIT = (
    "Where players were between kills is in the replay's network data, which only vrfkit "
    'reads, and it was not used: "vrfkit" in this answer says why.'
)
MOVEMENT_HOW = (
    "Distances and times count only while a player was alive in a round. time_at is the time "
    "spent nearest each callout, the three longest. at_plants lists where each side's living "
    "players were when the spike went down."
)


def _who(cast: Cast, character: int) -> dict[str, Any]:
    return shown(
        {
            "character": character,
            "riot_id": cast.names.get(character),
            "agent": cast.agents.get(character),
            "team": cast.teams.get(character),
        }
    )


class Movement:
    """How each player moved: how far, for how long, where, and where they were at plants."""

    name = "movement"

    def analyze(self, replay: Replay) -> dict[str, Any]:
        game_map = map_of(replay)
        if replay.network is None:
            raise NotAvailable(NO_VRFKIT)
        if game_map is None:
            raise NotAvailable(
                "The replay's map has no floor drawing here, so places are not known."
            )
        cast = cast_of(replay)
        rounds = by_round(replay.events)
        moved = replay_movement.movement(replay.network, game_map, rounds, replay.ended_at)
        players = [
            {**_who(cast, character), **moved[character]}
            for character in sorted(moved, key=lambda c: (str(cast.teams.get(c)), c))
        ]
        return shown(
            {
                "how": MOVEMENT_HOW,
                "players": players[:_MOST_CHARACTERS],
                "at_plants": self._at_plants(replay.network, game_map, rounds, cast),
            }
        )

    @staticmethod
    def _at_plants(
        network: Network, game_map: game_maps.GameMap, rounds: Mapping[int, list], cast: Cast
    ) -> list[dict[str, Any]]:
        found = []
        for number, events in rounds.items():
            plant = next((e for e in events if e.kind == "plant" and e.at is not None), None)
            if plant is None:
                continue
            dead = {
                e.detail["victim"]
                for e in events
                if _known_kill(e) and e.at is not None and e.at <= plant.at
            }
            alive = [c for c in network.tracks if c not in dead]
            where = replay_movement.at_moment(network, game_map, plant.at * 1000, alive)
            sides: dict[str, list[str]] = defaultdict(list)
            for character, place in where.items():
                sides[str(cast.teams.get(character, "unknown"))].append(place or "unnamed spot")
            found.append(
                {
                    "round": number,
                    "plant_at": round(plant.time, 1),
                    "places": {side: sorted(names) for side, names in sorted(sides.items())},
                }
            )
        return found


class RoundState:
    """How many were alive on each side after every kill, first blood, and clutches."""

    name = "round_state"

    def analyze(self, replay: Replay) -> dict[str, Any]:
        cast = cast_of(replay)
        sides = sorted(set(cast.teams.values()))
        if len(sides) != 2:
            raise NotAvailable(
                "The teams could not be told apart, so how many were alive on each side is "
                "not known."
            )
        members = {side: {c for c, team in cast.teams.items() if team == side} for side in sides}
        # A player who reconnects has two characters, so players are counted by name when known.
        size = {
            side: min(5, len({cast.who(character) for character in members[side]}))
            for side in sides
        }
        board_rounds = (
            {entry.round: entry for entry in (replay.scoreboard.round_log or [])}
            if replay.scoreboard and cast.source == "scoreboard"
            else {}
        )
        team_of = {p.riot_id: p.team for p in replay.scoreboard.players} if board_rounds else {}
        rows = []
        for number, events in by_round(replay.events).items():
            here = _present(board_rounds.get(number), team_of, sides) or size
            row = self._row(number, events, sides, members, here, cast, board_rounds)
            if entry := board_rounds.get(number):
                row = {**row, **_sides_and_buys(entry, team_of)}
            rows.append(row)
        return shown(
            {
                "teams": {
                    side: sorted({cast.who(c) for c in members[side]}, key=str)[:_MOST_CHARACTERS]
                    for side in sides
                },
                "teams_from": "the scoreboard"
                if cast.source == "scoreboard"
                else "who killed whom",
                "rounds": rows,
                "note": REVIVES,
            }
        )

    @staticmethod
    def _row(
        number: int,
        events: list[ReplayEvent],
        sides: list[str],
        members: Mapping[str, set[int]],
        size: Mapping[str, int],
        cast: Cast,
        board_rounds: Mapping[int, Any],
    ) -> dict[str, Any]:
        alive = dict(size)
        dead: set[str | int] = set()
        after: list[dict[str, Any]] = []
        first_blood = clutch = None
        for event in events:
            if not _known_kill(event):
                continue
            victim, killer = event.detail["victim"], event.detail["killer"]
            side = cast.teams.get(victim)
            if side is None or cast.who(victim) in dead:
                continue
            dead.add(cast.who(victim))
            alive[side] = max(0, alive[side] - 1)
            if first_blood is None and cast.teams.get(killer) not in (None, side):
                first_blood = cast.teams[killer]
            after.append({"at": round(event.time, 1), **alive})
            other = sides[1] if side == sides[0] else sides[0]
            if clutch is None and alive[side] == 1 and alive[other] >= 1:
                left = {cast.who(c) for c in members[side]} - dead
                clutch = {
                    "player": next(iter(left)) if len(left) == 1 else None,
                    "side": side,
                    "against": alive[other],
                }
        entry = board_rounds.get(number)
        if entry:
            winner, ending = entry.winner, entry.ending
        else:
            winner, ending = _decided(events, sides, size, cast)
        if clutch and winner:
            clutch["won"] = clutch["side"] == winner
        return shown(
            {
                "round": number,
                "winner": winner,
                "ending": ending,
                "first_blood": first_blood,
                "alive_after_each_kill": after,
                "clutch": shown(clutch) if clutch else None,
            }
        )


def _present(
    entry: Round | None, team_of: Mapping[str, str | None], sides: Sequence[str]
) -> dict[str, int] | None:
    """How many players of each side were in the game for a round, by the scoreboard."""
    if entry is None or not entry.players:
        return None
    count = Counter(team_of.get(line.riot_id) for line in entry.players if not line.away)
    return {side: count[side] for side in sides}


def _decided(
    events: Sequence[ReplayEvent], sides: Sequence[str], size: Mapping[str, int], cast: Cast
) -> tuple[str | None, str | None]:
    """Who won a round and how, from the replay alone.

    A defuse or a detonation ends a round, so kills after it do not count. When
    the attackers are all dead after a plant the round goes on until the spike
    is defused or goes off, so a side wiped out before a defuse attacked and
    lost, and one wiped out before a detonation attacked and won. Which side
    attacked is not in the replay, so otherwise the winner is not known.
    """
    over = next((e for e in events if e.kind in ("defuse", "detonation")), None)
    alive = dict(size)
    dead: set[str | int] = set()
    wiped = None
    for event in events:
        if over is not None and event.at is not None and over.at is not None and event.at > over.at:
            break
        if not _known_kill(event):
            continue
        victim = event.detail["victim"]
        side = cast.teams.get(victim)
        if side is None or cast.who(victim) in dead:
            continue
        dead.add(cast.who(victim))
        alive[side] = max(0, alive[side] - 1)
        if wiped is None and alive[side] == 0:
            wiped = side
    other = {sides[0]: sides[1], sides[1]: sides[0]}
    if over is not None and over.kind == "detonation":
        return wiped, "Bomb detonated"
    if over is not None:
        return (other[wiped] if wiped else None), "Bomb defused"
    if wiped:
        return other[wiped], "Elimination"
    return None, None


def _sides_and_buys(entry: Round, team_of: Mapping[str, str | None]) -> dict[str, Any]:
    """Which team attacked in a round, and each team's buy, from the scoreboard."""
    lines: dict[str, list[RoundPlayer]] = defaultdict(list)
    for line in entry.players or []:
        if team := team_of.get(line.riot_id):
            lines[team].append(line)
    buys = {team: buy for team, rows in sorted(lines.items()) if (buy := team_buy(rows))}
    return shown({"attackers": entry.attackers, "buys": buys})


class LineOfSight:
    """Each player's sight-line totals over the match: from the replay's own positions when
    vrfkit read them, or else from the saved scoreboard's, taken at each kill."""

    name = "line_of_sight"

    def analyze(self, replay: Replay) -> dict[str, Any]:
        if seen := network_sights(replay):
            return self._from_network(replay, seen)
        if replay.scoreboard is None:
            raise NotAvailable(
                "Sight lines need where everyone stood and looked, which comes from the match's "
                "scoreboard. It is not saved: get_match_details with the match_id saves it."
            )
        if not any(
            k.spots for entry in replay.scoreboard.round_log or [] for k in entry.kills or []
        ):
            raise NotAvailable(
                "The saved scoreboard was saved before positions were kept. get_sight_lines with "
                "the match_id and force_refresh=true fetches it again with them; then ask again."
            )
        try:
            found = sightlines.match_sight_lines(replay.scoreboard)
        except sightlines.NoSightLines as exc:
            raise NotAvailable(str(exc)) from exc
        found.pop("kills")
        return shown(
            {
                **found,
                "kills_note": "Each kill's sight lines are in rounds; get_sight_lines with the "
                "match_id lists them with the teammates who had a line on the killer.",
            }
        )

    @staticmethod
    def _from_network(replay: Replay, seen: Mapping[int, Mapping[str, Any]]) -> dict[str, Any]:
        cast = cast_of(replay)
        game_map = map_of(replay)
        tally: dict[int, Counter[str]] = defaultdict(Counter)
        distances: dict[int, list[float]] = defaultdict(list)
        seeing: dict[int, list[float]] = defaultdict(list)
        aims: dict[int, list[float]] = defaultdict(list)
        kill_places: dict[int, Counter[str]] = defaultdict(Counter)
        death_places: dict[int, Counter[str]] = defaultdict(Counter)
        for event in replay.events:
            row = seen.get(id(event))
            if not row:
                continue
            killer, victim = event.detail["killer"], event.detail["victim"]
            tally[victim]["deaths"] += 1
            faced = row.get("victim_faced_killer")
            tally[victim]["deaths_facing_killer" if faced else "deaths_facing_away"] += 1
            if not row.get("victim_saw_killer_for"):
                tally[victim]["deaths_without_seeing_killer"] += 1
            if row.get("victim_place"):
                death_places[victim][row["victim_place"]] += 1
            if row.get("saw_first") == "victim":
                tally[victim]["fights_seen_first"] += 1
            if not _counts_as_kill(event, cast):
                continue
            if "killer_aim_off_deg" in row:
                aims[killer].append(row["killer_aim_off_deg"])
                aims[victim].append(row["victim_aim_off_deg"])
            tally[killer]["kills"] += 1
            tally[killer]["kills_on_facing" if faced else "kills_on_facing_away"] += 1
            if row.get("wall_between"):
                tally[killer]["kills_through_walls"] += 1
            if row.get("saw_first") == "killer":
                tally[killer]["fights_seen_first"] += 1
            distances[killer].append(row["distance_m"])
            if row.get("killer_saw_victim_for") is not None:
                seeing[killer].append(row["killer_saw_victim_for"])
            if row.get("killer_place"):
                kill_places[killer][row["killer_place"]] += 1
        counts = (
            "kills",
            "deaths",
            "kills_on_facing",
            "kills_on_facing_away",
            "deaths_facing_killer",
            "deaths_facing_away",
            "deaths_without_seeing_killer",
            "fights_seen_first",
            "kills_through_walls",
        )
        players = []
        for character in sorted(tally, key=lambda c: (str(cast.teams.get(c)), c)):
            row = {**_who(cast, character), **{c: tally[character][c] for c in counts}}
            if distances[character]:
                row["average_kill_distance_m"] = round(
                    sum(distances[character]) / len(distances[character]), 1
                )
            if seeing[character]:
                row["median_seconds_seeing_before_kill"] = round(
                    statistics.median(seeing[character]), 2
                )
            if aims[character]:
                row["median_aim_off_deg"] = round(statistics.median(aims[character]), 1)
            row["kills_from"] = dict(kill_places[character].most_common(3)) or None
            row["deaths_at"] = dict(death_places[character].most_common(3)) or None
            players.append(shown(row))
        return shown(
            {
                "source": "the replay's own positions, read by vrfkit",
                "map": game_map.name if game_map else None,
                "map_size_m": game_map.describe()["size_m"] if game_map else None,
                "how": NETWORK_HOW,
                "players": players[:_MOST_CHARACTERS],
                "kills_note": "get_replay_sight_lines lists each kill's sight lines: places, "
                "heights and how long each had the other in sight.",
            }
        )


def sight_lines(
    replay: Replay, *, rounds: Iterable[int] | None = None, focus: str | None = None
) -> dict[str, Any]:
    """Each kill's sight lines and each player's totals: from the replay's own positions
    when vrfkit read them, or else from the saved scoreboard's, taken at each kill.

    rounds and focus, a Riot ID, only narrow the kills listed. Raises NotAvailable
    when there are no positions to judge by.
    """
    cast = cast_of(replay)
    game_map = map_of(replay)
    seen = network_sights(replay)
    if seen:
        rows = seen
        totals = LineOfSight._from_network(replay, seen)
        source, how = totals["source"], NETWORK_HOW
    else:
        totals = LineOfSight().analyze(replay)
        rows = _scoreboard_sights(replay, cast)
        source, how = (
            "tracker.gg's positions at each kill, from the saved scoreboard",
            totals["how"],
        )
    wanted = set(rounds or ())
    kills = []
    for number, events in by_round(replay.events).items():
        if wanted and number not in wanted:
            continue
        for event in events:
            row = rows.get(id(event))
            if not row:
                continue
            killer, victim = cast.who(event.detail["killer"]), cast.who(event.detail["victim"])
            if focus and focus not in (killer, victim):
                continue
            details = {k: v for k, v in row.items() if k not in ("killer", "victim")}
            kills.append(
                {
                    "round": number,
                    "at": round(event.time, 1),
                    "killer": killer,
                    "victim": victim,
                    **details,
                }
            )
    return shown(
        {
            "source": source,
            "map": game_map.name if game_map else None,
            "map_size_m": game_map.describe()["size_m"] if game_map else None,
            "how": how,
            "players": totals.get("players"),
            "kills": kills,
        }
    )


def _scoreboard_sights(replay: Replay, cast: Cast) -> dict[int, dict[str, Any]]:
    """Each kill's sight lines from the saved scoreboard, for the kills that line up with it."""
    board = replay.scoreboard
    game_map = game_maps.find(board.map) if board else None
    if board is None or game_map is None:
        return {}
    every = [spot for kill in cast.kills.values() for spot in kill.spots or []]
    share = sightlines.floor_share(game_map, every)
    walls = share is not None and share >= sightlines.ALIGNED
    team_of = {player.riot_id: player.team for player in board.players}
    found = {}
    for event_id, kill in cast.kills.items():
        if row := sightlines.kill_sight(kill, game_map, team_of, walls):
            found[event_id] = row
    return found
