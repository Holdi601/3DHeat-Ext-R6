"""
How each player holds themselves, tick by tick: standing, crouching, prone, the way between them, and leaning.

An operator's body update (`rec.UPDATE`) holds a block of the body's movement state at fixed distances from each other:

- a byte: 0 standing, 1 crouched, 2 prone - what the player goes to;
- a float32, the same as the body is now: 1 standing, 0 crouched, -1 prone, moving about 0.1 a tick from one to the
  next (a third of a second a step);
- a float32, the lean: -90 to the left, 0 none, 90 to the right. It stays as the player set it, aiming or not, and
  the body only leans while it aims;
- a float32, 1 while the player aims down the sights, 0 otherwise, and another that goes from 0 to 1 and back with it
  in a few ticks: how far the weapon is up. The lean times it is how far the body leans.

Where in the packet they are changes with the season, and so do the ids round them. So they are looked for in each
recording by what they are (`find`): a float of -1..1 that rests at 1 and 0, a byte that says the same, a float of
only -90, 0 and 90, a float of only 0 and 1 with a smooth one that follows it, all at one distance from an id every
update holds. A recording where stance is not found has none, one without the lean or the aiming no lean: nothing is
guessed.

Checked on rounds of 2024, 2025 and 2026: the byte and the float say the same in 97-98 % of the updates (the rest are
on their way), the fastest players move at 0.16, 0.08 and 0.05 m a tick standing, crouched and prone, and of 141 still,
aimed, leaning holds next to cover 131 see further on the side the lean says.
"""

from __future__ import annotations

import bisect
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .rec import UPDATE, Rec, packets

#: Body updates looked at to find the fields, taken evenly over all bodies.
SAMPLE = 4000
#: How far from the id the fields are looked for, bytes (2024: 216 bytes between lean and stance).
REACH = 640
#: The byte and the float must say the same in this share of the updates; fields that do not are something else.
AGREE = 0.93
#: At least this many ids are tried.
ANCHORS = 24
#: Enough ids that lead to one place to stop looking.
AGREED = 6

NAMES = ("stand", "crouch", "prone")


@dataclass(frozen=True)
class Layout:
    """Where the fields are: offsets from the first or last place of the id `anchor` in an update."""

    anchor: bytes
    last: bool
    blend: int
    lean: int | None
    aim: int | None = None


@dataclass
class Track:
    """One body's stance: per tick the level (0 standing, 1 crouched, 2 prone, between them on the way), how far it leans
    (-1 its own left, 1 right) and how far it aims down the sights (0-1)."""

    ticks: list[int] = field(default_factory=list)
    level: list[float] = field(default_factory=list)
    lean: list[float] = field(default_factory=list)
    aim: list[float] = field(default_factory=list)

    def at(self, tick: int) -> tuple[float, float, float]:
        """(level, lean, aim) at a tick: the last update's at or before it, within a second; else NaN."""
        i = bisect.bisect_right(self.ticks, tick) - 1
        if i < 0:
            i = 0
        if not self.ticks or abs(self.ticks[i] - tick) > 45:
            return float("nan"), float("nan"), float("nan")
        return self.level[i], self.lean[i], self.aim[i]


def name_of(level: float) -> str:
    """The stance a level is nearest to; '' for none."""
    return NAMES[min(2, max(0, int(level + 0.5)))] if level == level else ""


def fractions(level: float) -> tuple[float, float]:
    """(crouch, prone) of a level: how far down to a crouch and how far on from there to lying, 0-1 each."""
    if level != level:
        return level, level
    return min(1.0, max(0.0, level)), min(1.0, max(0.0, level - 1.0))


def _updates(rec: Rec, bodies: set[int]):
    b = rec.body
    for blk in rec.blocks:
        if blk.section != 0:
            continue
        for obj, _aux, q, size in packets(rec, blk):
            if obj in bodies and size > 300 and b[q : q + 4] == UPDATE:
                yield obj, blk.tick, b[q : q + size], q


def _anchors(sample: list[bytes]) -> list[tuple[bytes, bool]]:
    """Ids (4 bytes, none of them 0) that nearly every update holds."""
    seen: Counter[bytes] = Counter()
    for d in sample[:: max(1, len(sample) // 40)]:
        a = np.frombuffer(d, np.uint8)
        full = np.flatnonzero((a[:-3] != 0) & (a[1:-2] != 0) & (a[2:-1] != 0) & (a[3:] != 0))
        seen.update({d[i : i + 4] for i in full.tolist()})
    need = 0.97 * len(sample[:: max(1, len(sample) // 40)])
    out: list[tuple[bytes, bool]] = []
    # Ties in the bytes' own order: the same recording gives the same result every time.
    for a, n in sorted(seen.items(), key=lambda x: (-x[1], x[0]))[:400]:
        if n < need or a == UPDATE:
            continue
        if sum(a in d for d in sample) >= 0.97 * len(sample):
            out += [(a, False), (a, True)] if any(d.count(a) > 1 for d in sample[::50]) else [(a, False)]
        if len(out) >= ANCHORS:
            break
    return out


def _aligned(sample: list[bytes], anchor: bytes, last: bool) -> np.ndarray:
    rows = []
    for d in sample:
        k = d.rfind(anchor) if last else d.find(anchor)
        if k < 0:
            continue
        w = d[max(0, k - REACH) : k + REACH]
        rows.append(np.frombuffer(b"\xff" * max(0, REACH - k) + w + b"\xff" * (REACH - max(0, len(d) - k)), np.uint8)[:2 * REACH])
    return np.array(rows, np.uint8)


def _look(rows: np.ndarray, anchor: bytes, last: bool) -> tuple[int, Layout] | None:
    """The fields at fixed distances from an anchor in `rows` (one update a row); with how many of them were found."""
    n = len(rows)
    best: tuple[int, Layout] | None = None
    small = [c for c in range(rows.shape[1]) if (rows[:, c] <= 2).mean() > 0.99 and (rows[:, c] == 1).mean() > 0.01]
    blends, leans, flags, ways = [], [], [], []
    for c in range(rows.shape[1] - 3):
        # A float32 of 1, -1, 90, -90 or 0 most of the time, by its bytes (little endian), before it is read as one.
        hi = rows[:, c + 3]
        rest = (hi == 0) | (hi == 63) | (hi == 191) | (hi == 66) | (hi == 194) | (hi == 62) | (hi == 190) | (hi == 61)
        if rest.mean() < 0.97:
            continue
        v = rows[:, c : c + 4].copy().view("<f4")[:, 0]
        ok = np.isfinite(v)
        if ok.mean() < 0.99:
            continue
        a = np.where(ok, v, 0.0)
        flat = np.abs(a)
        if (flat <= 1.0001).mean() > 0.99 and (a > 0.99).mean() > 0.2 and (a == 0).mean() > 0.01 and \
                ((flat > 0.05) & (flat < 0.95)).mean() > 0.002 and ((flat > 0) & (flat < 1e-6)).mean() < 0.001:
            blends.append((c, a))
        elif ((a == 0) | (flat == 90.0)).mean() > 0.99 and (a == 90.0).mean() > 0.01 and (a == -90.0).mean() > 0.01:
            leans.append(c)
        if ((a >= 0) & (a <= 1.0001) & ((a == 0) | (a > 1e-3))).mean() > 0.995 and 0.02 < (a > 0.5).mean() < 0.8:
            between = ((a > 0) & (a < 1)).mean()
            if between < 0.0005:
                flags.append((c, a > 0.5))
            elif 0.005 < between < 0.2:
                ways.append((c, a > 0.5))
    # The smooth one that follows a flag of its own.
    pairs = [(float((w == f).mean()), c) for c, w in ways for _k, f in flags]
    aim = max((p for p in pairs if p[0] >= 0.9), default=(0.0, None))[1]
    for c, a in blends:
        want = np.clip(1 - np.round(a), 0, 2)
        crouched = (want > 0).mean()
        if not 0.005 < crouched < 0.9:
            continue
        # A byte beside it says the same: more often right than by everybody standing.
        for s in small:
            same = (rows[:, s] == want).mean()
            down = (rows[want > 0, s] == want[want > 0]).mean()
            if same >= AGREE and down >= 0.85 and n >= 200:
                near = min(leans, key=lambda x: abs(x - c), default=None)
                score = 2 + (near is not None) + (near is not None and aim is not None)
                if best is None or score > best[0]:
                    best = (score, Layout(anchor, last, c - REACH, None if near is None else near - REACH,
                                          None if aim is None else aim - REACH))
                break
    return best


def _candidates(sample: list[bytes]) -> Layout | None:
    """
    The fields most ids agree on. A stray id (bytes that are part of a float) can stand at one distance from other
    fields that look alike and say crouched for standing: few name that place, nearly all name the right one.
    """
    d = sample[len(sample) // 2]
    ids: dict[int, set[bytes]] = {}  # the stance's place in one update -> the ids that lead there
    best: dict[int, tuple[int, Layout]] = {}
    for anchor, last in _anchors(sample):
        k = d.rfind(anchor) if last else d.find(anchor)
        got = _look(_aligned(sample, anchor, last), anchor, last) if k >= 0 else None
        if not got:
            continue
        place = k + got[1].blend
        ids.setdefault(place, set()).add(anchor)
        if place not in best or got[0] > best[place][0]:
            best[place] = got
        if best[place][0] == 4 and len(ids[place]) >= AGREED and len(ids[place]) > sum(map(len, ids.values())) / 2:
            break
    return best[max(best, key=lambda p: (len(ids[p]), best[p][0], -p))][1] if best else None


def find(rec: Rec, bodies: set[int]) -> Layout | None:
    """Where this recording's body updates hold the stance and the lean; None where they are not to be found."""
    every = [d for _o, _t, d, _q in _updates(rec, bodies)]
    if len(every) < 200:
        return None
    return _candidates(every[:: max(1, len(every) // SAMPLE)])


def read(rec: Rec, bodies: set[int], layout: Layout | None = None) -> dict[int, Track]:
    """Every body's stance and lean (`Track`); empty where the recording's are not to be found (`find`)."""
    layout = layout or find(rec, bodies)
    out: dict[int, Track] = {}
    if layout is None:
        return out
    good = bad = 0
    for obj, tick, d, q in _updates(rec, bodies):
        k = d.rfind(layout.anchor) if layout.last else d.find(layout.anchor)
        p = k + layout.blend
        if k < 0 or p < 0 or p + 4 > len(d):
            continue
        b = float(np.frombuffer(d, "<f4", 1, p)[0])
        if not -1.0001 <= b <= 1.0001:
            bad += 1
            continue
        good += 1
        rec.marks.add(q)
        lean = aim = float("nan")
        if layout.aim is not None and 0 <= k + layout.aim <= len(d) - 4:
            v = float(np.frombuffer(d, "<f4", 1, k + layout.aim)[0])
            aim = v if 0.0 <= v <= 1.0001 else float("nan")
        if layout.lean is not None and 0 <= k + layout.lean <= len(d) - 4:
            v = float(np.frombuffer(d, "<f4", 1, k + layout.lean)[0])
            # Set but not aiming: the body stands straight.
            lean = v / 90.0 * aim if v in (-90.0, 0.0, 90.0) else float("nan")
        tr = out.setdefault(obj, Track())
        if tr.ticks and tr.ticks[-1] == tick:
            tr.level[-1], tr.lean[-1], tr.aim[-1] = 1.0 - b, lean, aim
        else:
            tr.ticks.append(tick), tr.level.append(1.0 - b), tr.lean.append(lean), tr.aim.append(aim)
    return out if good and bad <= 0.02 * good else {}
