"""Who could see whom, on a map's floor as the minimap draws it.

This is the flat picture. A wall is any part of the minimap that is not floor,
and a sight line is blocked by the first wall it crosses. Heights are not
known, so a ledge and the floor under it count as one, and boxes, smokes and
doors never block a line. In view means within VALORANT's field of view of 103
degrees across, centred on where the player looked.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache

import numpy as np

from . import maps
from .maps import CM_PER_METER, GameMap

FOV_DEGREES = 103.0
# Players stand right against walls, and positions and the drawing can be a pixel
# or two apart, so a line may start or end in up to this many pixels of wall.
END_SLACK_PX = 3


@dataclass(frozen=True, slots=True)
class Sight:
    """One player's view of another at one moment."""

    # Whether no wall stands between them. None when either is off the drawn floor,
    # such as inside an ultimate's arena.
    clear: bool | None
    distance_m: float
    # Degrees between where the viewer looked and the other player, 0 to 180. None
    # when it is not known where the viewer looked.
    off_center: float | None

    @property
    def in_view(self) -> bool | None:
        return None if self.off_center is None else self.off_center <= FOV_DEGREES / 2

    @property
    def seen(self) -> bool | None:
        """Clear and in view: what the viewer could have seen on their screen."""
        if self.clear is False or self.in_view is False:
            return False
        if self.clear is None or self.in_view is None:
            return None
        return True


def cells(start: tuple[float, float], end: tuple[float, float]) -> Iterator[tuple[int, int]]:
    """Every pixel a straight line passes through, in order, from start to end.

    A line through the very corner of four pixels takes in both side pixels as
    well, so it cannot slip between two wall pixels that only touch at a corner.
    """
    (x0, y0), (x1, y1) = start, end
    column, row = math.floor(x0), math.floor(y0)
    last = (math.floor(x1), math.floor(y1))
    dx, dy = x1 - x0, y1 - y0
    step_x, step_y = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
    yield column, row
    for _ in range(abs(last[0] - column) + abs(last[1] - row)):
        # How far along the line it leaves this pixel across and down. Worked out from
        # the pixel's edge each time rather than added up, which drifts past the end.
        next_x = (column + (step_x > 0) - x0) / dx if dx else math.inf
        next_y = (row + (step_y > 0) - y0) / dy if dy else math.inf
        # Stop at the end of the line, also when it ends right on a pixel's edge.
        if (column, row) == last or min(next_x, next_y) >= 1:
            return
        if next_x < next_y:
            column += step_x
        elif next_y < next_x:
            row += step_y
        else:
            yield column + step_x, row
            yield column, row + step_y
            column += step_x
            row += step_y
        yield column, row


def near_floor(game_map: GameMap, column: int, row: int, reach: int = END_SLACK_PX) -> bool:
    return any(
        game_map.is_floor(column + dx, row + dy)
        for dx in range(-reach, reach + 1)
        for dy in range(-reach, reach + 1)
    )


def clear_line(game_map: GameMap, a: tuple[float, float], b: tuple[float, float]) -> bool | None:
    """Whether no wall stands between two game positions. None when either one is
    not on or right by the drawn floor, so there is nothing to judge by."""
    start, end = game_map.to_pixel(*a), game_map.to_pixel(*b)
    first = (math.floor(start[0]), math.floor(start[1]))
    last = (math.floor(end[0]), math.floor(end[1]))
    if not (near_floor(game_map, *first) and near_floor(game_map, *last)):
        return None
    path = list(cells(start, end))

    def stood_in(cell: tuple[int, int], end_cell: tuple[int, int]) -> bool:
        """A wall pixel a player at end_cell stands in, rather than one in the way."""
        near = max(abs(cell[0] - end_cell[0]), abs(cell[1] - end_cell[1])) <= END_SLACK_PX
        return near and not game_map.is_floor(*cell)

    low, high = 0, len(path)
    while low < high and stood_in(path[low], first):
        low += 1
    while high > low and stood_in(path[high - 1], last):
        high -= 1
    return all(game_map.is_floor(*cell) for cell in path[low:high])


def off_center(viewer: tuple[float, float], view: float, target: tuple[float, float]) -> float:
    """Degrees between a view direction, in radians in the game's own x and y, and a target."""
    toward = math.atan2(target[1] - viewer[1], target[0] - viewer[0])
    turn = math.degrees(toward - view) % 360
    return min(turn, 360 - turn)


def sight(
    game_map: GameMap,
    viewer: tuple[float, float],
    target: tuple[float, float],
    view: float | None = None,
) -> Sight:
    distance = math.dist(viewer, target) / CM_PER_METER
    return Sight(
        clear=clear_line(game_map, viewer, target),
        distance_m=round(distance, 1),
        off_center=None if view is None else round(off_center(viewer, view, target), 1),
    )


# Half of VALORANT's field of view up and down, from 103 degrees across on a 16:9 screen.
VERTICAL_HALF_FOV = math.degrees(math.atan(math.tan(math.radians(FOV_DEGREES / 2)) * 9 / 16))


@cache
def floor_array(packed: str, size: int) -> np.ndarray:
    """A map's floor as an array of booleans, row by row."""
    bits = np.frombuffer(maps._floor(packed), dtype=np.uint8)
    return np.unpackbits(bits)[: size * size].reshape(size, size).astype(bool)


@cache
def near_floor_array(packed: str, size: int) -> np.ndarray:
    """Pixels on or within END_SLACK_PX of the floor."""
    floor = floor_array(packed, size)
    near = np.zeros_like(floor)
    reach = END_SLACK_PX
    padded = np.pad(floor, reach)
    for dx in range(-reach, reach + 1):
        for dy in range(-reach, reach + 1):
            near |= padded[reach + dy : reach + dy + size, reach + dx : reach + dx + size]
    return near


def clear_lines(
    game_map: GameMap,
    a: np.ndarray,
    b: np.ndarray,
    smokes: Sequence[tuple[float, float, float]] = (),
    step: float = 0.25,
) -> np.ndarray:
    """clear_line for many lines at once: 1 where clear, 0 where blocked and NaN where
    either end is off the drawn floor. a and b are (n, 2) game positions. A smoke, given
    as (x, y, radius), blocks every line that passes through it.

    The lines are sampled every step pixels rather than walked pixel by pixel. That
    finds every wall a line crosses, and lets through a line that only clips the
    corner of a wall pixel by less than step, a centimetre or two.
    """
    count = len(a)
    if not count:
        return np.zeros(0)
    floor = floor_array(game_map.packed_floor, game_map.size)
    near = near_floor_array(game_map.packed_floor, game_map.size)
    size = game_map.size
    start = np.column_stack(
        (
            (a[:, 1] * game_map.x_multiplier + game_map.x_add) * size,
            (a[:, 0] * game_map.y_multiplier + game_map.y_add) * size,
        )
    )
    end = np.column_stack(
        (
            (b[:, 1] * game_map.x_multiplier + game_map.x_add) * size,
            (b[:, 0] * game_map.y_multiplier + game_map.y_add) * size,
        )
    )
    span = end - start
    length = np.hypot(span[:, 0], span[:, 1])
    t = np.linspace(0.0, 1.0, max(2, math.ceil(length.max() / step) + 1))
    columns = np.floor(start[:, :1] + span[:, :1] * t).astype(np.int64)
    rows = np.floor(start[:, 1:] + span[:, 1:] * t).astype(np.int64)
    inside = (columns >= 0) & (columns < size) & (rows >= 0) & (rows < size)
    on = np.zeros(columns.shape, dtype=bool)
    on[inside] = floor[rows[inside], columns[inside]]
    # Only the wall a player stands in at either end is let off.
    lead = np.logical_and.accumulate(~on & (length[:, None] * t <= END_SLACK_PX), axis=1)
    tail = (~on & (length[:, None] * (1 - t) <= END_SLACK_PX))[:, ::-1]
    trail = np.logical_and.accumulate(tail, axis=1)[:, ::-1]
    blocked = (~on & ~lead & ~trail).any(axis=1)
    for x, y, radius in smokes:
        blocked |= through(a, b, x, y, radius)
    ends_known = _at(near, start) & _at(near, end)
    return np.where(ends_known, (~blocked).astype(float), np.nan)


def _at(grid: np.ndarray, points: np.ndarray) -> np.ndarray:
    size = grid.shape[0]
    columns = np.floor(points[:, 0]).astype(np.int64)
    rows = np.floor(points[:, 1]).astype(np.int64)
    inside = (columns >= 0) & (columns < size) & (rows >= 0) & (rows < size)
    found = np.zeros(len(points), dtype=bool)
    found[inside] = grid[rows[inside], columns[inside]]
    return found


def through(a: np.ndarray, b: np.ndarray, x: float, y: float, radius: float) -> np.ndarray:
    """Which lines from a to b pass within radius of (x, y)."""
    span = b - a
    reach = np.einsum("ij,ij->i", span, span)
    along = np.einsum("ij,ij->i", np.array([x, y]) - a, span) / np.where(reach > 0, reach, 1)
    nearest = a + span * np.clip(along, 0, 1)[:, None]
    return np.hypot(nearest[:, 0] - x, nearest[:, 1] - y) < radius


def in_view(
    viewer: np.ndarray, yaw: np.ndarray, pitch: np.ndarray, target: np.ndarray
) -> np.ndarray:
    """Whether each target is within each viewer's field of view, across and up and down.
    viewer and target are (n, 3) game positions, yaw and pitch in degrees."""
    span = target - viewer
    toward = np.degrees(np.arctan2(span[:, 1], span[:, 0]))
    across = np.abs((toward - yaw + 180) % 360 - 180)
    up = np.degrees(np.arctan2(span[:, 2], np.hypot(span[:, 0], span[:, 1])))
    return (across <= FOV_DEGREES / 2) & (np.abs(up - pitch) <= VERTICAL_HALF_FOV)
