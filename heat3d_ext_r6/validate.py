"""
Every position the reader writes is checked twice: the packet must carry a
position (`rec.position`), and the position must be a plausible one here.

    extent      inside the map: the players' bodies outline it (their 0.1 and
                99.9 percentiles), widened by `MARGIN_XY` metres around and
                `MARGIN_Z` up and down (thrown gadgets and drones fly over
                the roof, debris falls into the yard; nothing is 50 m outside)
    continuity  on the object's own track: a sample, or a short run of them,
                that leaves the track faster than the kind of object can move
                (`SPEED`) and comes back to where it left is no place it was
                (a spike) and is dropped. A jump that stays (a gadget picked
                up and put down elsewhere, a drone that comes back after a
                while) is kept: a viewer draws it as a jump, never a slide.

Placed gadgets stay put until picked up; thrown ones fly an arc at a few to
twenty metres a second: both fit `SPEED`. Times are ticks at the slowest
rate the server ticks (`TICKS_PER_SECOND`), so speeds are never overrated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: Metres the map's extent is widened by: around (x, y) and up and down (z).
MARGIN_XY = 25.0
MARGIN_Z = 12.0
#: Fewer body samples than this give no extent (a synthetic or broken round): then only continuity is checked.
EXTENT_MIN_SAMPLES = 200
#: The slowest tick rate seen (the preparation phase, ~29 a second): seconds = ticks / this, never shorter.
TICKS_PER_SECOND = 29.0
#: Metres a second a kind of object can move: a body (running, falling a floor, rappelling), a drone (driven,
#: thrown), a gadget (thrown), anything else (debris, a camera).
SPEED = {"operator": 15.0, "drone": 25.0, "gadget": 40.0}
SPEED_OTHER = 40.0
#: A step shorter than this is never a jump, whatever the time (two samples in one tick).
JUMP_MIN = 2.0
#: A spike: at most this many samples away before the track is back where a sample could have got from where it left.
SPIKE_MAX = 12


@dataclass(frozen=True)
class Extent:
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float

    def inside(self, x: float, y: float, z: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1 and self.z0 <= z <= self.z1


def extent(samples: list[tuple[float, float, float]]) -> Extent | None:
    """The map's extent from body positions (x, y, z), widened (`MARGIN_XY`, `MARGIN_Z`); None for too few."""
    if len(samples) < EXTENT_MIN_SAMPLES:
        return None

    def span(vals: list[float]) -> tuple[float, float]:
        vals = sorted(vals)
        n = len(vals) - 1
        return vals[int(0.001 * n)], vals[int(math.ceil(0.999 * n))]

    (x0, x1), (y0, y1), (z0, z1) = (span([s[i] for s in samples]) for i in range(3))
    return Extent(x0 - MARGIN_XY, x1 + MARGIN_XY, y0 - MARGIN_XY, y1 + MARGIN_XY, z0 - MARGIN_Z, z1 + MARGIN_Z)


def _fast(a, b, speed: float) -> bool:
    """Whether going from sample a to b (tick, x, y, z, ...) is faster than `speed` (and longer than `JUMP_MIN`)."""
    d = math.dist(a[1:4], b[1:4])
    if d <= JUMP_MIN:
        return False
    dt = max(b[0] - a[0], 1) / TICKS_PER_SECOND
    return d / dt > speed


def clean(track: list, kind: str, ext: Extent | None) -> tuple[list, int]:
    """
    A track's samples (tick, x, y, z, ...) without those outside the map and without spikes; (kept, dropped).
    """
    speed = SPEED.get(kind, SPEED_OTHER)
    pts = [s for s in track if ext is None or ext.inside(s[1], s[2], s[3])]
    dropped = len(track) - len(pts)
    out: list = []
    i = 0
    while i < len(pts):
        s = pts[i]
        if out and _fast(out[-1], s, speed):
            # Left the track too fast: a spike if it comes back to where it left within a few samples.
            home = out[-1]
            back = next((j for j in range(i + 1, min(i + 1 + SPIKE_MAX, len(pts)))
                         if not _fast(home, pts[j], speed)), None)
            if back is not None:
                dropped += back - i
                i = back
                continue
        out.append(s)
        i += 1
    # A stray first sample (an object written somewhere before it is put out): the track leaves it too fast and
    # never comes back.
    while len(out) >= 3 and _fast(out[0], out[1], speed) and not _fast(out[1], out[2], speed):
        out.pop(0)
        dropped += 1
    return out, dropped


def clean_tracks(tracks: dict[int, list], kind_of: dict[int, str]) -> dict[str, int]:
    """
    Cleans every track in place (`clean`), the map's extent from the bodies (`kind_of` object -> "operator",
    "drone", "gadget"; objects not in it are other things). Returns counts: samples dropped per kind.
    """
    bodies = [s[1:4] for o, k in kind_of.items() if k == "operator" for s in tracks.get(o, [])]
    ext = extent(bodies)
    dropped: dict[str, int] = {}
    for obj in list(tracks):
        kind = kind_of.get(obj, "other")
        kept, n = clean(tracks[obj], kind, ext)
        if n:
            dropped[kind] = dropped.get(kind, 0) + n
        if kept:
            tracks[obj] = kept
        else:
            del tracks[obj]
    return dropped
