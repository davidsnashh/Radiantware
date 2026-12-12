"""Small maps drawn by hand, where every wall is known."""

import base64
import zlib

from scraper.maps import Callout, GameMap

# One pixel is one meter: game x runs down the drawing and game y across, as on the minimap.
ROOMS = (
    "................",
    "................",
    "................",
    "........#.......",
    "........#.......",
    "........#.......",
    "........#.......",
    "................",
    "........#.......",
    "........#.......",
    "........#.......",
    "........#.......",
    "................",
    "................",
    "................",
    "################",
)


def drawn(rows=ROOMS, callouts=()):
    """A map from rows of text: "." is floor, anything else is wall."""
    size = len(rows)
    assert all(len(row) == size for row in rows)
    bits = bytearray((size * size + 7) // 8)
    for row, line in enumerate(rows):
        for column, mark in enumerate(line):
            if mark == ".":
                index = row * size + column
                bits[index >> 3] |= 0x80 >> (index & 7)
    return GameMap(
        name="Drawn",
        uuid="00000000-0000-0000-0000-000000000000",
        level="/Game/Maps/Drawn/Drawn",
        sites="A/B Sites",
        x_multiplier=1 / (size * 100),
        y_multiplier=1 / (size * 100),
        x_add=0,
        y_add=0,
        size=size,
        packed_floor=base64.b64encode(zlib.compress(bytes(bits))).decode(),
        callouts=tuple(callouts),
    )


def at(column, row):
    """The game position at the middle of a pixel of a drawn map."""
    return (row + 0.5) * 100, (column + 0.5) * 100


A_MAIN = Callout("Main", "A", *at(2, 2), 0)
B_SITE = Callout("Site", "B", *at(13, 13), 0)
