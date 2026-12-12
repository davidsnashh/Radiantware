"""Sight lines at each kill of a match, from where tracker.gg says everyone stood and looked.

Tracker.gg records every living player's position and view at each kill, plant
and defuse, and only then, so this tells who could see whom at those moments and
not in between. It is the flat picture of sight.py: heights are not known, and
boxes, smokes and doors do not block a line.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from models import Kill, MatchDetails, Spot

from . import maps, sight
from .maps import GameMap

# Below this share of players' positions on the drawn floor, the drawing and the
# positions do not line up, and walls are not judged.
ALIGNED = 0.9
HOW = (
    "Positions and view directions are tracker.gg's, taken at the moment of each kill. "
    "Sight is judged flat, on the minimap's floor: heights are not known, and boxes, smokes "
    "and doors do not block a line. faced means within the 103 degree field of view; "
    "off_center is how many degrees away from where the player looked."
)
NO_WALLS = (
    "This map's drawing does not line up with the positions in this match, so walls are not "
    "judged: only distances, places and which way players faced."
)


class NoSightLines(Exception):
    """Why sight lines cannot be worked out for a match. The message is for the user."""


def floor_share(game_map: GameMap, spots: Iterable[Spot]) -> float | None:
    """The share of positions on or right by the drawn floor, or None without positions."""
    positions = [game_map.to_pixel(spot.x, spot.y) for spot in spots]
    if not positions:
        return None
    on = sum(sight.near_floor(game_map, math.floor(c), math.floor(r)) for c, r in positions)
    return on / len(positions)


def kill_sight(
    kill: Kill, game_map: GameMap, team_of: Mapping[str, str | None], walls: bool
) -> dict[str, Any] | None:
    """What could be seen at one kill, or None when tracker.gg did not say where they were."""
    spots = {spot.riot_id: spot for spot in kill.spots or []}
    killer = spots.get(kill.killer or "")
    if killer is None or kill.victim is None or kill.victim == kill.killer:
        return None
    victim = spots.get(kill.victim)
    fell = kill.victim_pos or ([victim.x, victim.y] if victim else None)
    if fell is None:
        return None
    stood, target = (killer.x, killer.y), (fell[0], fell[1])
    line = sight.sight(game_map, stood, target, killer.view)
    side = team_of.get(kill.victim)
    row: dict[str, Any] = {
        "killer": kill.killer,
        "victim": kill.victim,
        "distance_m": line.distance_m,
        "killer_place": game_map.place(*stood),
        "victim_place": game_map.place(*target),
    }
    if side is not None and team_of.get(kill.killer) == side:
        row["team_kill"] = True
    if walls and line.clear is not None:
        row["wall_between"] = not line.clear
    if victim is not None and victim.view is not None:
        turned = sight.off_center(target, victim.view, stood)
        row["victim_off_center"] = round(turned, 1)
        row["victim_faced_killer"] = turned <= sight.FOV_DEGREES / 2
    if walls and side:
        watching, open_line = [], []
        for name, spot in spots.items():
            if name in (kill.killer, kill.victim) or team_of.get(name) != side:
                continue
            look = sight.sight(game_map, (spot.x, spot.y), stood, spot.view)
            # Where a player looked can be unknown, and then neither list fits.
            if look.clear and look.in_view is not None:
                (watching if look.in_view else open_line).append(name)
        row["teammates_watching_killer"] = sorted(watching)
        row["teammates_with_line_on_killer"] = sorted(open_line)
    return row


def match_sight_lines(
    board: MatchDetails, *, rounds: Iterable[int] | None = None, focus: str | None = None
) -> dict[str, Any]:
    """Each kill's sight lines, and each player's totals over the match.

    rounds and focus only narrow the kills listed; the totals cover every kill.
    Raises NoSightLines when the map has no drawn floor here or the scoreboard
    has no positions.
    """
    game_map = maps.find(board.map)
    if game_map is None:
        raise NoSightLines(
            f"{board.map or 'This map'} has no floor drawing here to judge sight by."
        )
    played = [entry for entry in board.round_log or [] if entry.kills]
    every = [spot for entry in played for kill in entry.kills or [] for spot in kill.spots or []]
    if not every:
        raise NoSightLines(
            "The saved scoreboard of this match has no positions. It was saved before they "
            "were kept: force_refresh=true fetches it again."
        )
    share = floor_share(game_map, every)
    walls = share is not None and share >= ALIGNED
    team_of = {player.riot_id: player.team for player in board.players}
    wanted = set(rounds or ())
    listed, tally = [], _Tally()
    for entry in played:
        for kill in entry.kills or []:
            row = kill_sight(kill, game_map, team_of, walls)
            if row is None:
                continue
            tally.add(row)
            if wanted and entry.round not in wanted:
                continue
            if focus and focus not in (kill.killer, kill.victim):
                continue
            listed.append({"round": entry.round, "time": kill.time, **row})
    return {
        "map": game_map.name,
        "map_size_m": game_map.describe()["size_m"],
        "walls_judged": walls,
        "positions_on_floor": round(share, 3) if share is not None else None,
        "how": HOW if walls else f"{HOW} {NO_WALLS}",
        "players": tally.rows(team_of),
        "kills": listed,
    }


class _Tally:
    """Each player's totals over the kills of a match."""

    def __init__(self) -> None:
        self.counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.distances: dict[str, list[float]] = defaultdict(list)
        self.kill_places: dict[str, Counter[str]] = defaultdict(Counter)
        self.death_places: dict[str, Counter[str]] = defaultdict(Counter)

    def add(self, row: Mapping[str, Any]) -> None:
        killer, victim = row["killer"], row["victim"]
        self.counts[victim]["deaths"] += 1
        if row.get("team_kill"):
            # Not a kill on the scoreboard, and the rest is about fights between sides.
            return
        self.counts[killer]["kills"] += 1
        self.distances[killer].append(row["distance_m"])
        if row.get("killer_place"):
            self.kill_places[killer][row["killer_place"]] += 1
        if row.get("victim_place"):
            self.death_places[victim][row["victim_place"]] += 1
        faced = row.get("victim_faced_killer")
        if faced is not None:
            self.counts[victim]["deaths_facing_killer" if faced else "deaths_facing_away"] += 1
            self.counts[killer]["kills_on_facing" if faced else "kills_on_facing_away"] += 1
        if row.get("wall_between"):
            self.counts[killer]["kills_through_walls"] += 1
        if row.get("teammates_watching_killer"):
            self.counts[victim]["deaths_with_teammate_watching"] += 1

    def rows(self, team_of: Mapping[str, str | None]) -> list[dict[str, Any]]:
        names = sorted(self.counts, key=lambda name: (team_of.get(name) or "", name))
        rows = []
        for name in names:
            counts = self.counts[name]
            distances = self.distances[name]
            row: dict[str, Any] = {"riot_id": name, "team": team_of.get(name)}
            row.update(sorted(counts.items(), key=lambda item: _ORDER.index(item[0])))
            if distances:
                row["average_kill_distance_m"] = round(sum(distances) / len(distances), 1)
            row["kills_from"] = dict(self.kill_places[name].most_common(3)) or None
            row["deaths_at"] = dict(self.death_places[name].most_common(3)) or None
            rows.append({key: value for key, value in row.items() if value is not None})
        return rows


_ORDER = (
    "kills",
    "deaths",
    "kills_on_facing",
    "kills_on_facing_away",
    "deaths_facing_killer",
    "deaths_facing_away",
    "deaths_with_teammate_watching",
    "kills_through_walls",
)
