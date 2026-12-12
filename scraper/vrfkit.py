"""The network data of a replay, read with vrfkit when it is installed.

The reader in vrf.py leaves the bulk of a replay alone: the network traffic,
compressed with Oodle and scrambled differently for every patch. vrfkit, an
open-source reader (github.com/yakisoba0728/vrfkit, Apache-2.0), decodes it. It
runs as its own program and writes tables, which are read here with pyarrow:
where each player was and looked many times a second, which account each
character belongs to, and when smokes went up and came down.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# The vrfkit release whose tables this reads.
VERSION = "0.7."
_TIMEOUT_S = 300
# Exports kept on disk, the most recently used first. One is about 40 MB.
_KEEP = 6
# Positions are kept this often, in ms: 20 a second.
STEP_MS = 50
# Where the game puts a character it hides, such as a dead one: far below the map.
_HIDDEN_Z = -10_000
# Smoke radius in cm by the end of the smoke's class name, the default last. Rough figures.
_SMOKES = (("SmokeZone", 335), ("Smoke", 425), ("PoisonCloud", 450), ("Cove", 450))


class VrfkitError(Exception):
    """vrfkit could not read a replay. The message is for the user."""


@dataclass(frozen=True)
class Track:
    """Where one character was and looked, every STEP_MS while it was on the map."""

    # Milliseconds since the replay began.
    t: np.ndarray
    # Centimetres.
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    # Degrees. yaw runs from the game's x towards its y; pitch is up from level.
    yaw: np.ndarray
    pitch: np.ndarray

    def index(self, at_ms: float, within_ms: float = 4 * STEP_MS) -> int | None:
        """The last sample at or before at_ms, if it is no older than within_ms."""
        found = int(np.searchsorted(self.t, at_ms, side="right")) - 1
        if found < 0 or at_ms - self.t[found] > within_ms:
            return None
        return found


@dataclass(frozen=True)
class Smoke:
    """A smoke on the map from start_ms to end_ms, as a circle seen from above."""

    x: float
    y: float
    radius: float
    start_ms: int
    end_ms: int
    kind: str


@dataclass(eq=False)
class Network:
    """What vrfkit read from a replay's network data. Two are the same only if one is."""

    # The account each character belongs to.
    subjects: dict[int, str] = field(default_factory=dict)
    tracks: dict[int, Track] = field(default_factory=dict)
    smokes: list[Smoke] = field(default_factory=list)
    version: str | None = None


def find(setting: Path | None, project: Path) -> Path | None:
    """The vrfkit program: the one in the settings, one on the PATH, or one built into
    .tools/vrfkit in the project."""
    name = "vrfkit.exe" if sys.platform == "win32" else "vrfkit"
    built = project / ".tools" / "vrfkit" / "target" / "release" / name
    for candidate in (setting, shutil.which("vrfkit"), built):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return Path(candidate)
    return None


def version(program: Path) -> str:
    """vrfkit's version, such as "0.7.0"."""
    try:
        done = subprocess.run(
            [str(program), "--version"], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VrfkitError(f"vrfkit at {program} could not be started: {exc}") from exc
    words = done.stdout.split()
    return words[-1] if done.returncode == 0 and words else ""


def export(program: Path, replay: Path, store: Path) -> Path:
    """The folder of vrfkit's tables for a replay, made now or kept from before."""
    store.mkdir(parents=True, exist_ok=True)
    out = store / _digest(replay)
    if (out / "manifest.json").is_file():
        os.utime(out)
        return out
    try:
        done = subprocess.run(
            [str(program), "export", str(replay), "--out", str(out)],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise VrfkitError(
            f"vrfkit took more than {_TIMEOUT_S // 60} minutes on {replay.name} and was stopped."
        ) from exc
    except OSError as exc:
        raise VrfkitError(f"vrfkit could not be started: {exc.strerror or exc}") from exc
    if done.returncode != 0 or not (out / "manifest.json").is_file():
        lines = [line for line in (done.stderr or done.stdout).splitlines() if line.strip()]
        reason = lines[-1].removeprefix("error: ").strip() if lines else "no reason given"
        raise VrfkitError(f"vrfkit could not read {replay.name}: {reason}")
    _prune(store)
    return out


def _digest(replay: Path) -> str:
    """A name for a replay's tables that changes when the file does."""
    digest = hashlib.sha256()
    with replay.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()[:24]


def _prune(store: Path) -> None:
    """Keep the most recently used exports, and clear what an interrupted one left."""
    now = time.time()
    exports = []
    for entry in store.iterdir():
        if not entry.is_dir() or entry.is_symlink():
            continue
        if entry.name.startswith("."):
            # vrfkit's own staging folders, left by a run that was killed.
            if now - entry.stat().st_mtime > 3600:
                shutil.rmtree(entry, ignore_errors=True)
            continue
        exports.append(entry)
    exports.sort(key=lambda entry: entry.stat().st_mtime, reverse=True)
    for old in exports[_KEEP:]:
        shutil.rmtree(old, ignore_errors=True)


def read(out: Path) -> Network:
    """Read vrfkit's tables: the players' accounts, their tracks and the smokes."""
    import pyarrow.parquet as pq

    manifest = json.loads((out / "manifest.json").read_text())
    found = Network(version=manifest.get("replay_version"))
    for player in manifest.get("players") or []:
        subject = player.get("subject")
        characters = player.get("character_net_guids") or [player.get("character_net_guid")]
        for character in characters:
            if character and subject:
                found.subjects[int(character)] = subject
    found.tracks = _tracks(
        pq.read_table(
            out / "movement.parquet",
            columns=["time_ms", "character_net_guid", "pos_x", "pos_y", "pos_z", "yaw", "pitch"],
        ),
        set(found.subjects),
    )
    found.smokes = _smokes(
        pq.read_table(
            out / "actors.parquet",
            columns=["time_ms", "actor_net_guid", "event", "class_path", "spawn_x", "spawn_y"],
        ).to_pylist()
    )
    return found


def _tracks(table, characters: set[int]) -> dict[int, Track]:
    guid = table.column("character_net_guid").to_numpy()
    keep = np.isin(guid, list(characters)) & (table.column("pos_z").to_numpy() > _HIDDEN_Z)
    columns = {
        name: table.column(name).to_numpy()[keep]
        for name in ("time_ms", "pos_x", "pos_y", "pos_z", "yaw", "pitch")
    }
    guid = guid[keep]
    tracks = {}
    for character in np.unique(guid):
        rows = np.flatnonzero(guid == character)
        rows = rows[np.argsort(columns["time_ms"][rows], kind="stable")]
        step = columns["time_ms"][rows] // STEP_MS
        # The last sample of each step.
        rows = rows[np.r_[step[1:] != step[:-1], True]]
        pitch = columns["pitch"][rows].astype(float)
        tracks[int(character)] = Track(
            t=columns["time_ms"][rows].astype(float),
            x=columns["pos_x"][rows].astype(float),
            y=columns["pos_y"][rows].astype(float),
            z=columns["pos_z"][rows].astype(float),
            yaw=columns["yaw"][rows].astype(float),
            # Above 180 is a downward look.
            pitch=np.where(pitch > 180, pitch - 360, pitch),
        )
    return tracks


def _smokes(rows: list[dict]) -> list[Smoke]:
    opened: dict[int, dict] = {}
    smokes = []
    for row in sorted(rows, key=lambda row: row["time_ms"]):
        name = (row.get("class_path") or "").rsplit("/", 1)[-1].split(".")[0]
        radius = _radius(name)
        if row["event"] == "open" and radius:
            opened[row["actor_net_guid"]] = {**row, "name": name, "radius": radius}
        elif row["event"] == "close" and (start := opened.pop(row["actor_net_guid"], None)):
            smokes.append(_smoke(start, row["time_ms"]))
    last = max((row["time_ms"] for row in rows), default=0)
    smokes.extend(_smoke(start, last) for start in opened.values())
    return sorted(smokes, key=lambda smoke: smoke.start_ms)


def _radius(name: str) -> float | None:
    if not name.startswith("GameObject_"):
        return None
    return next((radius for word, radius in _SMOKES if word in name), None)


def _smoke(start: dict, end_ms: int) -> Smoke:
    return Smoke(
        x=float(start["spawn_x"] or 0),
        y=float(start["spawn_y"] or 0),
        radius=float(start["radius"]),
        start_ms=int(start["time_ms"]),
        end_ms=int(end_ms),
        kind=start["name"],
    )
