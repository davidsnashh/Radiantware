"""Writes scraper/maps.json: each Spike map's minimap projection, callouts and floor.

    uv run python tools/build_map_data.py

It downloads valorant-api.com's map list and each map's minimap picture once.
The server itself never goes online for maps; run this again after a new map
comes out. The floor is the minimap's non-transparent area: walls and the space
around the map are transparent, and walls between rooms are one pixel wide.
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import zlib
from datetime import UTC, datetime
from pathlib import Path

import httpx

MAPS_URL = "https://valorant-api.com/v1/maps"
OUT = Path(__file__).resolve().parent.parent / "scraper" / "maps.json"


def fetch(url: str) -> bytes:
    response = httpx.get(url, headers={"User-Agent": "map-data-builder"}, timeout=60)
    response.raise_for_status()
    return response.content


def rgba_png(data: bytes) -> tuple[int, int, bytes]:
    """The pixels of an 8-bit RGBA PNG that is not interlaced, which is what the minimaps are."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    position, compressed, header = 8, b"", None
    while position < len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        kind = data[position + 4 : position + 8]
        body = data[position + 8 : position + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            compressed += body
        position += 12 + length
    if header is None:
        raise ValueError("PNG without a header")
    width, height, depth, color, _, _, interlace = header
    if (depth, color, interlace) != (8, 6, 0):
        raise ValueError(f"PNG layout not handled here: depth {depth}, colour {color}")
    raw = zlib.decompress(compressed)
    stride = width * 4
    pixels = bytearray(height * stride)
    above = bytearray(stride)
    offset = 0
    for row in range(height):
        kind, line = raw[offset], bytearray(raw[offset + 1 : offset + 1 + stride])
        offset += 1 + stride
        for i in range(stride):
            left = line[i - 4] if i >= 4 else 0
            up = above[i]
            corner = above[i - 4] if i >= 4 else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + ((left + up) >> 1)) & 255
            elif kind == 4:
                guess = left + up - corner
                a, b, c = abs(guess - left), abs(guess - up), abs(guess - corner)
                line[i] = (
                    line[i] + (left if a <= b and a <= c else up if b <= c else corner)
                ) & 255
        pixels[row * stride : (row + 1) * stride] = line
        above = line
    return width, height, bytes(pixels)


def floor_bits(width: int, height: int, pixels: bytes) -> bytes:
    """One bit per pixel, row by row, set where the minimap draws floor."""
    bits = bytearray((width * height + 7) // 8)
    for index in range(width * height):
        if pixels[index * 4 + 3]:
            bits[index >> 3] |= 0x80 >> (index & 7)
    return bytes(bits)


def build() -> dict:
    listed = json.loads(fetch(MAPS_URL))["data"]
    spike_maps = [entry for entry in listed if entry.get("tacticalDescription")]
    maps = []
    for entry in sorted(spike_maps, key=lambda entry: entry["displayName"]):
        print(f"{entry['displayName']}: {entry['displayIcon']}", file=sys.stderr)
        width, height, pixels = rgba_png(fetch(entry["displayIcon"]))
        if width != height:
            raise ValueError(f"{entry['displayName']}: the minimap is not square")
        maps.append(
            {
                "name": entry["displayName"],
                "uuid": entry["uuid"],
                "level": entry["mapUrl"],
                "sites": entry["tacticalDescription"],
                "projection": {
                    "x_multiplier": entry["xMultiplier"],
                    "y_multiplier": entry["yMultiplier"],
                    "x_add": entry["xScalarToAdd"],
                    "y_add": entry["yScalarToAdd"],
                },
                "floor": {
                    "size": width,
                    "bits": base64.b64encode(
                        zlib.compress(floor_bits(width, height, pixels), 9)
                    ).decode(),
                },
                "callouts": [
                    {
                        "name": callout["regionName"],
                        "region": callout["superRegionName"],
                        "x": round(callout["location"]["x"], 1),
                        "y": round(callout["location"]["y"], 1),
                        "z": round(callout["location"]["z"], 1),
                    }
                    for callout in entry.get("callouts") or []
                ],
            }
        )
    return {
        "source": "valorant-api.com",
        "fetched": datetime.now(UTC).date().isoformat(),
        "maps": maps,
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=1) + "\n")
    print(f"wrote {OUT}", file=sys.stderr)
