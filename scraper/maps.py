"""The Spike maps as the minimap draws them: size in meters, callouts and floor.

maps.json is written by tools/build_map_data.py from valorant-api.com. Game
positions are in centimetres. The minimap's x runs along the game's y and its
y along the game's x, each scaled to run from 0 at the top left to 1 at the
bottom right.
"""

from __future__ import annotations

import base64
import json
import math
import zlib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).with_name("maps.json")
CM_PER_METER = 100
# How far a spot may be from the nearest callout and still be named after it.
CALLOUT_REACH_M = 25


@dataclass(frozen=True, slots=True)
class Callout:
    name: str
    # A, B, C, Mid, Attacker Side or Defender Side.
    region: str
    x: float
    y: float
    z: float

    @property
    def full_name(self) -> str:
        """Such as "A Main", "Mid Courtyard" or "Attacker Side Spawn"."""
        return f"{self.region} {self.name}" if self.region else self.name


@dataclass(frozen=True)
class GameMap:
    name: str
    uuid: str
    level: str
    sites: str
    x_multiplier: float
    y_multiplier: float
    x_add: float
    y_add: float
    # The floor is size by size pixels, one bit each, row by row, compressed.
    size: int
    packed_floor: str
    callouts: tuple[Callout, ...]

    def to_minimap(self, x: float, y: float) -> tuple[float, float]:
        """A game position as minimap (x, y), from 0 at the top left to 1 at the bottom right."""
        return y * self.x_multiplier + self.x_add, x * self.y_multiplier + self.y_add

    def to_pixel(self, x: float, y: float) -> tuple[float, float]:
        across, down = self.to_minimap(x, y)
        return across * self.size, down * self.size

    @property
    def meters_per_pixel(self) -> tuple[float, float]:
        """How many meters one minimap pixel covers, across and down."""
        across = 1 / abs(self.x_multiplier) / self.size / CM_PER_METER
        down = 1 / abs(self.y_multiplier) / self.size / CM_PER_METER
        return across, down

    def is_floor(self, column: int, row: int) -> bool:
        if not (0 <= column < self.size and 0 <= row < self.size):
            return False
        index = row * self.size + column
        return bool(_floor(self.packed_floor)[index >> 3] & (0x80 >> (index & 7)))

    def on_floor(self, x: float, y: float) -> bool:
        column, row = self.to_pixel(x, y)
        return self.is_floor(math.floor(column), math.floor(row))

    def place(self, x: float, y: float) -> str | None:
        """The callout nearest a game position, such as "A Main", if one is near enough."""
        if not self.callouts:
            return None
        nearest = min(self.callouts, key=lambda c: (c.x - x) ** 2 + (c.y - y) ** 2)
        if math.hypot(nearest.x - x, nearest.y - y) / CM_PER_METER > CALLOUT_REACH_M:
            return None
        return nearest.full_name

    def describe(self) -> dict[str, Any]:
        """The map's size in meters, its sites and its callouts."""
        across, down = self.meters_per_pixel
        (left, right), (top, bottom), pixels = _extent(self.packed_floor, self.size)
        wide, deep = (right - left + 1, bottom - top + 1) if pixels else (0, 0)
        return {
            "map": self.name,
            "sites": self.sites,
            "size_m": {"across": round(across * wide, 1), "down": round(down * deep, 1)},
            "floor_area_m2": round(pixels * across * down),
            "minimap_covers_m": {
                "across": round(across * self.size, 1),
                "down": round(down * self.size, 1),
            },
            "callouts": sorted(callout.full_name for callout in self.callouts),
        }


@cache
def _floor(packed: str) -> bytes:
    return zlib.decompress(base64.b64decode(packed))


@cache
def _extent(packed: str, size: int) -> tuple[tuple[int, int], tuple[int, int], int]:
    """The columns and rows the floor spans, and how many pixels of floor there are."""
    bits = _floor(packed)
    width = size // 8
    left, right, rows = size, -1, []
    for row in range(size):
        line = bits[row * width : (row + 1) * width]
        set_bytes = [i for i, byte in enumerate(line) if byte]
        if not set_bytes:
            continue
        rows.append(row)
        first, last = line[set_bytes[0]], line[set_bytes[-1]]
        # The most significant bit is the leftmost pixel.
        left = min(left, set_bytes[0] * 8 + 8 - first.bit_length())
        right = max(right, set_bytes[-1] * 8 + 8 - (last & -last).bit_length())
    if not rows:
        return (0, 0), (0, 0), 0
    return (left, right), (rows[0], rows[-1]), sum(byte.bit_count() for byte in bits)


@cache
def all_maps() -> tuple[GameMap, ...]:
    data = json.loads(DATA.read_text())
    return tuple(
        GameMap(
            name=entry["name"],
            uuid=entry["uuid"],
            level=entry["level"],
            sites=entry["sites"],
            x_multiplier=entry["projection"]["x_multiplier"],
            y_multiplier=entry["projection"]["y_multiplier"],
            x_add=entry["projection"]["x_add"],
            y_add=entry["projection"]["y_add"],
            size=entry["floor"]["size"],
            packed_floor=entry["floor"]["bits"],
            callouts=tuple(Callout(**callout) for callout in entry["callouts"]),
        )
        for entry in data["maps"]
    )


def find(name_or_level: str | None) -> GameMap | None:
    """A map by its name ("Haven") or its level ("/Game/Maps/Triad/Triad"), in any capitals."""
    if not name_or_level:
        return None
    wanted = name_or_level.strip().casefold()
    return next(
        (each for each in all_maps() if wanted in (each.name.casefold(), each.level.casefold())),
        None,
    )
