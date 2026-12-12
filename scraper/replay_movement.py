"""Where players were and what they could see, from the replay's own network data.

This needs vrfkit (see vrfkit.py), which reads where each player stood and looked
twenty times a second. From that come the sight lines at every kill without
tracker.gg, who saw whom first in the seconds before it, and how each player
moved. Sight is judged as in sight.py: flat on the minimap's floor, now with
smokes blocking a line while they are up.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from . import sight
from .maps import CALLOUT_REACH_M, CM_PER_METER, GameMap
from .vrfkit import STEP_MS, Network, Track

if TYPE_CHECKING:
    from .replay import ReplayEvent

# How far back before a kill to look for when the two first saw each other.
LOOKBACK_MS = 10_000
# A sample older than this does not say where a player is now.
_FRESH_MS = 4 * STEP_MS
# The victim's last sample can be a little older: dying stops their updates.
_VICTIM_FRESH_MS = 1_000
# Faster than this between two samples is a respawn or a teleport, not movement.
_TELEPORT_CM_PER_S = 1_500
_MOST_PLACES = 3


def kill_sight(event: ReplayEvent, network: Network, game_map: GameMap) -> dict[str, Any] | None:
    """What the killer and the victim could see at a kill and in the seconds before it."""
    killer, victim = event.detail.get("killer"), event.detail.get("victim")
    if not killer or killer == victim or event.at is None:
        return None
    hunter, prey = network.tracks.get(killer), network.tracks.get(victim)
    if hunter is None or prey is None:
        return None
    at_ms = event.at * 1000
    here, there = hunter.index(at_ms), prey.index(at_ms, within_ms=_VICTIM_FRESH_MS)
    if here is None or there is None:
        return None
    stood = _where(hunter, here)
    fell = _where(prey, there)
    clear = _clear(game_map, network, stood[None, :2], fell[None, :2], np.array([at_ms]))[0]
    faced = sight.in_view(
        fell[None], np.array([prey.yaw[there]]), np.array([prey.pitch[there]]), stood[None]
    )[0]
    row: dict[str, Any] = {
        "distance_m": round(math.dist(stood[:2], fell[:2]) / CM_PER_METER, 1),
        "height_m": round((stood[2] - fell[2]) / CM_PER_METER, 1),
        "killer_place": game_map.place(*stood[:2]),
        "victim_place": game_map.place(*fell[:2]),
        "wall_between": None if np.isnan(clear) else not bool(clear),
        "victim_faced_killer": bool(faced),
    }
    row.update(first_sight(hunter, prey, at_ms, network, game_map))
    return {key: value for key, value in row.items() if value is not None}


def first_sight(
    hunter: Track, prey: Track, at_ms: float, network: Network, game_map: GameMap
) -> dict[str, Any]:
    """How long each had the other in sight before the kill, who saw the other first, and
    where each was aiming when the line between them opened.

    Sight means a clear line, no smoke in the way, and the other within the field
    of view. Only the last stretch counts: one that ended before the kill, when a
    player turned away or the other went behind a wall, does not. Aim is how many
    degrees across each one's view was from the other at the first moment of the
    last stretch of clear line: crosshair placement, in short.
    """
    times = np.arange(at_ms - LOOKBACK_MS, at_ms + 1, STEP_MS)
    mine = _indices(hunter, times, _FRESH_MS)
    theirs = _indices(prey, times, _VICTIM_FRESH_MS)
    both = (mine >= 0) & (theirs >= 0)
    if not both.any():
        return {}
    times, mine, theirs = times[both], mine[both], theirs[both]
    stood = np.column_stack((hunter.x[mine], hunter.y[mine], hunter.z[mine]))
    fell = np.column_stack((prey.x[theirs], prey.y[theirs], prey.z[theirs]))
    clear = _clear(game_map, network, stood[:, :2], fell[:, :2], times) == 1
    hunter_sees = clear & sight.in_view(stood, hunter.yaw[mine], hunter.pitch[mine], fell)
    prey_sees = clear & sight.in_view(fell, prey.yaw[theirs], prey.pitch[theirs], stood)
    hunter_from = _last_run(times, hunter_sees, at_ms, grace_ms=_FRESH_MS)
    prey_from = _last_run(times, prey_sees, at_ms, grace_ms=_VICTIM_FRESH_MS)
    line_from = _last_run(times, clear, at_ms, grace_ms=_VICTIM_FRESH_MS)
    aims = {}
    if line_from is not None:
        first = int(np.flatnonzero(times == line_from)[0])
        aims = {
            "line_open_for": _seconds(at_ms - line_from),
            "killer_aim_off_deg": _aim(stood[first], hunter.yaw[mine[first]], fell[first]),
            "victim_aim_off_deg": _aim(fell[first], prey.yaw[theirs[first]], stood[first]),
        }
    found: dict[str, Any] = {
        "killer_saw_victim_for": _seconds(at_ms - hunter_from) if hunter_from is not None else None,
        "victim_saw_killer_for": _seconds(at_ms - prey_from) if prey_from is not None else 0.0,
    }
    if hunter_from is not None or prey_from is not None:
        if prey_from is None or (hunter_from is not None and hunter_from < prey_from - STEP_MS):
            found["saw_first"] = "killer"
        elif hunter_from is None or prey_from < hunter_from - STEP_MS:
            found["saw_first"] = "victim"
        else:
            found["saw_first"] = "both"
    return {**aims, **found}


def _aim(viewer: np.ndarray, yaw: float, target: np.ndarray) -> float:
    """Degrees across between where a player looked and another player."""
    return round(
        sight.off_center((viewer[0], viewer[1]), math.radians(yaw), (target[0], target[1])), 1
    )


def _indices(track: Track, times: np.ndarray, fresh_ms: float) -> np.ndarray:
    """The sample for each time, or -1 where the track has none recent enough."""
    found = np.searchsorted(track.t, times, side="right") - 1
    stale = (found < 0) | (times - track.t[np.clip(found, 0, None)] > fresh_ms)
    return np.where(stale, -1, found)


def _last_run(times: np.ndarray, seen: np.ndarray, at_ms: float, grace_ms: float) -> float | None:
    """When the last unbroken stretch of sight began, if it lasted until the kill."""
    if not len(seen) or not seen[-1] or at_ms - times[-1] > grace_ms:
        return None
    broken = np.flatnonzero(~seen)
    return float(times[broken[-1] + 1] if len(broken) else times[0])


def _seconds(milliseconds: float) -> float:
    return round(milliseconds / 1000, 2)


def _where(track: Track, index: int) -> np.ndarray:
    return np.array([track.x[index], track.y[index], track.z[index]])


def _clear(
    game_map: GameMap, network: Network, a: np.ndarray, b: np.ndarray, times: np.ndarray
) -> np.ndarray:
    """clear_lines, with each smoke blocking the lines through it while it is up."""
    clear = sight.clear_lines(game_map, a, b)
    first, last = times.min(), times.max()
    for smoke in network.smokes:
        if smoke.end_ms < first or smoke.start_ms > last:
            continue
        up = (times >= smoke.start_ms) & (times <= smoke.end_ms)
        hidden = up & sight.through(a, b, smoke.x, smoke.y, smoke.radius)
        clear = np.where(hidden & ~np.isnan(clear), 0.0, clear)
    return clear


def places(game_map: GameMap, x: np.ndarray, y: np.ndarray) -> list[str | None]:
    """The callout nearest each position, as GameMap.place gives it, for many at once."""
    if not game_map.callouts or not len(x):
        return [None] * len(x)
    spots = np.array([(callout.x, callout.y) for callout in game_map.callouts])
    gaps = np.hypot(x[:, None] - spots[None, :, 0], y[:, None] - spots[None, :, 1])
    nearest = gaps.argmin(axis=1)
    close = gaps[np.arange(len(x)), nearest] <= CALLOUT_REACH_M * CM_PER_METER
    names = [callout.full_name for callout in game_map.callouts]
    return [names[index] if ok else None for index, ok in zip(nearest, close, strict=True)]


def movement(
    network: Network,
    game_map: GameMap,
    rounds: Mapping[int, Sequence[ReplayEvent]],
    ended_at: float | None,
) -> dict[int, dict[str, Any]]:
    """How far each character moved while alive, for how long, and where it spent its time."""
    spans = _alive_spans(rounds, ended_at)
    found = {}
    for character, track in network.tracks.items():
        distance = alive = 0.0
        where: Counter[str] = Counter()
        for start, end, dead in spans:
            stop = dead.get(character, end)
            inside = (track.t >= start * 1000) & (track.t <= stop * 1000)
            if inside.sum() < 2:
                continue
            x, y, t = track.x[inside], track.y[inside], track.t[inside]
            steps = np.hypot(np.diff(x), np.diff(y))
            gaps = np.diff(t) / 1000
            walking = steps <= _TELEPORT_CM_PER_S * np.maximum(gaps, STEP_MS / 1000)
            distance += float(steps[walking].sum())
            alive += float(gaps[gaps <= 1].sum())
            for place in places(game_map, x, y):
                if place:
                    where[place] += STEP_MS / 1000
        if not alive:
            continue
        found[character] = {
            "distance_m": round(distance / CM_PER_METER),
            "seconds_alive": round(alive),
            "average_speed_m_s": round(distance / CM_PER_METER / alive, 2),
            "time_at": {
                place: round(seconds) for place, seconds in where.most_common(_MOST_PLACES)
            },
        }
    return found


def _alive_spans(
    rounds: Mapping[int, Sequence[ReplayEvent]], ended_at: float | None
) -> list[tuple[float, float, dict[int, float]]]:
    """Each round's start and end in seconds, and when each character died in it."""
    starts = {
        number: next((e.at for e in events if e.kind == "round_start" and e.at is not None), None)
        for number, events in rounds.items()
    }
    numbers = [number for number in rounds if starts[number] is not None]
    spans = []
    for index, number in enumerate(numbers):
        later = starts[numbers[index + 1]] if index + 1 < len(numbers) else ended_at
        if later is None:
            last = max((e.at for e in rounds[number] if e.at is not None), default=None)
            later = last
        if later is None:
            continue
        dead: dict[int, float] = {}
        for event in rounds[number]:
            victim = event.detail.get("victim") if event.kind == "kill" else None
            if victim and victim not in dead and event.at is not None:
                dead[victim] = event.at
        spans.append((starts[number], later, dead))
    return spans


def at_moment(
    network: Network, game_map: GameMap, at_ms: float, characters: Sequence[int]
) -> dict[int, str | None]:
    """Where each of the characters was at a moment, by callout, if it was on the map."""
    found = {}
    for character in characters:
        track = network.tracks.get(character)
        index = track.index(at_ms) if track else None
        if index is not None:
            found[character] = game_map.place(track.x[index], track.y[index])
    return found
