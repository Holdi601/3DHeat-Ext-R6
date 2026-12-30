"""
The operators' movements: the game's animation clips and the skeleton they turn, as a pack's
`<unit>.clips.glb`.

What the archives hold, worked out here from the installed game's files:

    clip          kind 47b2697d. After the record's head (`u16 n, u16 2, n bytes, u32`): `kind:u32, id:u64,
                  kind:u32, seconds:f32, tag:u32, 1.0:f32, 0:u32, flag:u8, words:u32`, then that many u16: the shared
                  times in quarters of a frame, 30 frames a second. Flag 0: one list, `F` and its F - 1 times, the
                  first (0) left out. Flag 1: several, each after a mask of the tracks it belongs to, one bit a
                  track that turns or places a bone, in u16.
    tracks        16 bytes each, `9d b5 c3 6f, bone:u32 (its name's hash), 0:u64`; 31 bytes after the last their
                  number:u32, then as many records `kind:u8, size:u32, F:u32, K:u32`:
                  kind % 3   whose times: 0 its own in bytes, 1 its own in u16 (F - 1 each), 2 the shared ones
                  1 < K < F  which of its K keys stands at each of the F times (bytes, u16 past 256 keys)
                  kind // 3  what a key is: 0 a turn (x y z w), 1 a place (x y z), 2 one number; f32, not packed
                  Turns and places are the bone's on its parent. Tracks of events come after the bones' (15 and up);
                  they are not read.
    skeleton      kind 8a6e72cb, a bone: `id:u64, e3 fd ed 71, name's hash:u32, parent's id << 8:u64`, then (mark
                  `0b c9 37 8d`) place and turn in the figure and on its parent, 4 x 4 f32.

A clip of another layout raises `ClipError`; nothing is guessed. All of this was worked out here from the installed
game's files; no other reader's code is used. What it writes stays on your machine for your own analysis: do not
share or redistribute it.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

import numpy as np

CLIP, SKELETON, SWAPS = 0x47B2697D, 0x8A6E72CB, 0x4E940857
TRACK = bytes.fromhex("9db5c36f")
BONE, PLACE = bytes.fromhex("e3fded71"), bytes.fromhex("0bc9378d")
#: Frames a second of the times, in quarters.
TICKS = 30 * 4
#: Numbers of a key, by kind // 3.
WIDTH = {0: 4, 1: 3, 2: 1}
#: Longest list a clip may hold (a wrong layout must not ask for gigabytes).
MOST = 20000


class ClipError(ValueError):
    """The record is no clip of the layout read here."""


@dataclass
class Clip:
    seconds: float
    #: bone's name hash -> (times in seconds, turns x y z w), and -> (times, places in metres), on its parent
    turns: dict[int, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)
    places: dict[int, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)


def _need(body: bytes, at: int, size: int) -> None:
    if at < 0 or size < 0 or at + size > len(body):
        raise ClipError("cut short")


def _shared(body: bytes, at: int, tracks: int) -> list[np.ndarray | None]:
    """The shared times of each track, in ticks."""
    _need(body, at, 5)
    flag, words = struct.unpack_from("<BI", body, at)
    if flag > 1 or not 0 < words <= MOST * 8:
        raise ClipError("another list of times")
    _need(body, at + 5, words * 2)
    w = np.frombuffer(body, "<u2", words, at + 5).astype(np.int64)
    if not flag:
        return [np.concatenate([[0], w[1:]])] * tracks
    # The masks leave the events' tracks out, whose number stands nowhere: the longest mask with which the lists end
    # where the words do.
    most = (tracks + 15) // 16
    for m in range(most, max(0, most - 3), -1):
        out: list[np.ndarray | None] = [None] * tracks
        p = 0
        while p + m < words:
            count = int(w[p + m])
            times = np.concatenate([[0], w[p + m + 1:p + m + count]])
            if not count or len(times) != count or (np.diff(times) <= 0).any():
                break
            for j in np.nonzero(np.unpackbits(w[p:p + m].astype("<u2").view(np.uint8), bitorder="little")[:tracks])[0]:
                out[j] = times
            p += m + count
        if p == words:
            return out
    raise ClipError("another list of times")


def decode(body: bytes) -> Clip:
    _need(body, 0, 4)
    n, two = struct.unpack_from("<HH", body, 0)
    at = 4 + n + 4
    _need(body, at, 37)
    if two != 2 or struct.unpack_from("<I", body, at)[0] != CLIP:
        raise ClipError("no clip")
    seconds = struct.unpack_from("<f", body, at + 16)[0]
    if not 0 <= seconds < 600:
        raise ClipError("no length")
    # The first track after the times, then one every 16 bytes.
    words = struct.unpack_from("<I", body, at + 33)[0]
    _need(body, at + 37, words * 2)
    first = body.find(TRACK, at + 37 + words * 2)
    if first < 0:
        raise ClipError("no tracks")
    names = []
    p = first
    while body[p:p + 4] == TRACK and len(names) < MOST:
        _need(body, p, 16)
        names.append(struct.unpack_from("<I", body, p + 4)[0])
        p += 16
    _need(body, p, 35)
    if struct.unpack_from("<I", body, p + 31)[0] != len(names):
        raise ClipError("another list of tracks")
    shared = _shared(body, at + 32, len(names))
    p += 35
    clip = Clip(float(seconds))
    for j, name in enumerate(names):
        _need(body, p, 13)
        kind, _size, count, keys = struct.unpack_from("<BIII", body, p)
        p += 13
        if kind // 3 not in WIDTH:
            break  # events, after the last bone
        if not 1 <= keys <= count <= MOST:
            raise ClipError("another kind of track")
        times = shared[j]
        if kind % 3 < 2:
            size = 1 + kind % 3
            _need(body, p, (count - 1) * size)
            times = np.concatenate([[0], np.frombuffer(body, f"<u{size}", count - 1, p).astype(np.int64)])
            p += (count - 1) * size
        which = np.arange(count) if keys == count else np.zeros(count, np.int64)
        if 1 < keys < count:
            size = 1 if keys <= 256 else 2
            _need(body, p, count * size)
            which = np.frombuffer(body, f"<u{size}", count, p).astype(np.int64)
            p += count * size
        width = WIDTH[kind // 3]
        _need(body, p, keys * width * 4)
        value = np.frombuffer(body, "<f4", keys * width, p).reshape(keys, width).astype(np.float64)
        p += keys * width * 4
        if times is None or len(times) != count or (np.diff(times) < 0).any() or which.max() >= keys:
            raise ClipError("times and keys do not match")
        if not np.isfinite(value).all():
            raise ClipError("no numbers")
        if width == 1:
            continue
        if width == 4 and np.abs(np.linalg.norm(value, axis=1) - 1).max() > 0.02:
            raise ClipError("turns that are none")
        (clip.turns if width == 4 else clip.places)[name] = (times / TICKS, value[which])
    if not clip.turns:
        raise ClipError("turns no bone")
    return clip


def at(track: tuple[np.ndarray, np.ndarray], when: np.ndarray) -> np.ndarray:
    """A track's values at the times `when`: straight between two keys, turns the short way round."""
    t, v = track
    if len(t) == 1:
        return np.repeat(v[:1], len(when), axis=0)
    k = np.clip(np.searchsorted(t, when, side="right") - 1, 0, len(t) - 2)
    f = np.clip((when - t[k]) / np.maximum(t[k + 1] - t[k], 1e-9), 0, 1)[:, None]
    a, b = v[k], v[k + 1]
    if v.shape[1] == 4:
        b = np.where((a * b).sum(1, keepdims=True) < 0, -b, b)
    out = a + (b - a) * f
    return out / np.linalg.norm(out, axis=1, keepdims=True) if v.shape[1] == 4 else out


@dataclass
class Bone:
    name: int  # hash
    parent: int  # index, -1 for the root
    place: np.ndarray  # on its parent
    turn: np.ndarray


def skeleton(body: bytes) -> list[Bone]:
    """A skeleton's bones, parents first."""
    out: list[Bone] = []
    index: dict[int, int] = {}
    for m in re.finditer(re.escape(PLACE), body):
        a = body.rfind(BONE, max(0, m.start() - 60), m.start())
        if a < 8 or m.end() + 64 > len(body):
            continue
        rid, name, parent = struct.unpack_from("<Q", body, a - 8)[0], *struct.unpack_from("<IQ", body, a + 4)
        f = np.array(struct.unpack_from("<16f", body, m.end()), np.float64)
        up = index.get(parent >> 8, -1)
        index[rid] = len(out)
        out.append(Bone(name, up, f[8:11], f[12:16]))
    return out


def turned(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Points `v` turned by the quaternions `q` (x y z w), row by row."""
    u, w = q[..., :3], q[..., 3:]
    return v + 2 * np.cross(u, np.cross(u, v) + w * v)


def times(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The turn `b`, then `a`."""
    av, aw, bv, bw = a[..., :3], a[..., 3:], b[..., :3], b[..., 3:]
    return np.concatenate([aw * bv + bw * av + np.cross(av, bv), aw * bw - (av * bv).sum(-1, keepdims=True)], axis=-1)


def pose(bones: list[Bone], clip: Clip | None, when: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Places [T, B, 3] and turns [T, B, 4] of the bones in the figure (the game's frame) at the times `when`; a bone
    the clip leaves alone keeps its rest."""
    n = len(when)
    P, Q = np.zeros((n, len(bones), 3)), np.zeros((n, len(bones), 4))
    for k, b in enumerate(bones):
        p = at(clip.places[b.name], when) if clip and b.name in clip.places else np.repeat(b.place[None], n, 0)
        q = at(clip.turns[b.name], when) if clip and b.name in clip.turns else np.repeat(b.turn[None], n, 0)
        if b.parent >= 0:
            p = P[:, b.parent] + turned(Q[:, b.parent], p)
            q = times(Q[:, b.parent], q)
        P[:, k], Q[:, k] = p, q
    return P, Q


def swaps(body: bytes, clips: set[int]) -> list[tuple[int, int]]:
    """(general clip, the item's own clip) pairs of a replacement table (4e940857)."""
    out, last = [], None
    for p in range(4, len(body) - 7):
        v = struct.unpack_from("<Q", body, p)[0]
        if v not in clips:
            continue
        mark = body[p - 4:p]
        if mark == b"\x05\x78\x00\x0a":
            last = v
        elif mark == b"\x00\x00\x00\x0a" and last is not None:
            out.append((last, v))
            last = None
    return out


# --- the pack's side: which clip is which movement, the figure's joints, the files -----------------------------------

MACHINE = 0x49B72A1D
KINDS = (CLIP, SKELETON, SWAPS, MACHINE)
#: A state's name in a state machine: `ff ff ff ff, length:u8, 01, name`. It stands after the clips the state plays.
STATE = re.compile(rb"(?s)\xff\xff\xff\xff(.)\x01")
#: The state machines of the figure others see (the player's own arms have theirs, with the same names).
MACHINES = (0x28C22BBC68, 0x28C22BBC69, 0x28C22BBC6A, 0x28C22BBC6B, 0x28C22BBC6C, 0x2BA06426E5, 0x2BA06426E7,
            0x2BA06426E8, 0x2BA06426E9, 0x3962EA2215, 0x3962EA2216, 0x3257C56486, 0xBD168A539)
#: The operators' skeleton: every operator's body is bound in its rest pose.
OPERATORS_SKELETON = 0x5D13F10F43
#: Everybody's movements: name -> (clip, its state in the game, loops, metres a second it steps: measured from the foot
#: that stands on the ground).
BASE = {
    "idle": (0x69CEB19, "Idle", True, 0), "walk": (0xBFCB16A1, "Two_Speed_Navigation", True, 1.47),
    "run": (0xD8A733405, "Two_Speed_Navigation", True, 2.3), "sprint": (0x28C2284B35, "Forward_Axial_Sprint", True, 3.51),
    "crouch": (0x29C0FCB672, "Idle", True, 0), "crouchRun": (0x29C0FCB679, "Two_Speed_Navigation", True, 1.51),
    "prone": (0x89682CFA, "ForwardSweep", True, 0), "proneRun": (0x46FC771F, "Forward", True, 0.22),
    "death": (0x1DAF8202, "UpperBody_Randomized", False, 0), "cast:reinforce": (0x654EC1A1, "Reinforcements", False, 0),
}
#: The states an item is used in, the first an item has a clip of its own for is its use.
USES = ("ThrowHigh", "DeployGroundStand", "Deploy_LayeredOffset", "DeployStand", "Stand_Activation", "Watch_Activation",
        "StealthGlove_Activation", "SPECIO_Activation", "Radar_Activation", "Activation", "JegeoPayload_Trigger",
        "Lion_Tagger", "JackalTrigger", "RushTrigger", "Trigger", "Prologue", "Fire")
WALL = "Deploy_LayeredOffset"
#: An item readied in the throwing states but with no throw of its own is thrown with everybody's.
READIED = "Stand_Cr_ProneBelly"
THROW = 0x5C1A9ED5
#: Throws move the upper body only: the legs go on with what they do.
SPINE = 0x1630ABF4
FPS = 15
#: Smaller changes are no movement (quaternion component, metres).
STILL = (5e-4, 2e-4)
#: The turn from the game's figure frame to the pack's (`models.to_pack`).
TO_PACK = (-0.5, -0.5, -0.5, 0.5)


def states(body: bytes, ids: np.ndarray) -> dict[int, set[str]]:
    """Clip -> the names of the states a state machine plays it in."""
    from . import level

    found: list[tuple[int, int | str]] = [(o, int(v)) for o, v in level.refs(body, ids)]
    for m in STATE.finditer(body):
        name = body[m.end():m.end() + m[1][0]]
        if len(name) > 1 and re.fullmatch(rb"[\x20-\x7e]+", name):
            found.append((m.start(), name.decode()))
    out: dict[int, set[str]] = {}
    waiting: list[int] = []
    for _, v in sorted(found, key=lambda e: e[0]):
        if isinstance(v, int):
            waiting.append(v)
        else:
            for c in waiting:
                out.setdefault(c, set()).add(v)
            waiting = []
    return out


class Movements:
    """The archive's movements for the operators' packs."""

    def __init__(self, lib, defs: dict[int, tuple[str, str, int]]):
        from . import gadgets, level, models

        self.lib = lib
        self.bones = skeleton(lib.read(OPERATORS_SKELETON))
        self.index = {b.name: k for k, b in enumerate(self.bones)}
        P, Q = pose(self.bones, None, np.zeros(1))
        self.rest_place, self.rest_turn = P[0], Q[0]
        ids = lib.ids_of(CLIP)
        known = set(ids.tolist())
        self.states: dict[int, set[str]] = {}
        for m in MACHINES:
            if lib.kind(m) == MACHINE:
                for c, names in states(lib.read(m), ids).items():
                    self.states.setdefault(c, set()).update(names)
        general: dict[int, set[int]] = {}
        for t in lib.ids_of(SWAPS).tolist():
            for a, b in swaps(lib.read(t), known):
                general.setdefault(b, set()).add(a)
        # Item -> state -> its own clips, the one most of its records name first.
        votes: dict[str, dict[str, dict[int, int]]] = {}
        links: dict[int, list[int]] = {}
        self.items_of: dict[str, set[str]] = {}
        for rid, (item, op, _icon) in defs.items():
            if op:
                self.items_of.setdefault(op, set()).add(item)
            for link in gadgets._refs(lib, rid, models.LINK):
                if link not in links:
                    links[link] = [int(v) for _, v in level.refs(lib.read(link), ids)]
                for c in links[link]:
                    for g in general.get(c, set()) | {c}:
                        for name in self.states.get(g, ()):
                            v = votes.setdefault(item, {}).setdefault(name, {})
                            v[c] = v.get(c, 0) + 1
        self.uses = {item: {s: sorted(v, key=lambda c: (-v[c], c)) for s, v in by.items()} for item, by in votes.items()}
        self._sampled: dict[int, tuple[float, dict, dict] | None] = {}

    def sampled(self, clip: int) -> tuple[float, dict[int, np.ndarray], dict[int, np.ndarray]] | None:
        """(seconds, bone index -> turns, bone index -> places) at `FPS` keys a second; None for one not readable."""
        if clip not in self._sampled:
            try:
                c = decode(self.lib.read(clip))
                when = np.linspace(0, c.seconds, max(2, round(c.seconds * FPS) + 1))
                self._sampled[clip] = (c.seconds, {self.index[b]: at(t, when) for b, t in c.turns.items() if b in self.index},
                                       {self.index[b]: at(t, when) for b, t in c.places.items() if b in self.index})
            except (ClipError, KeyError, struct.error):
                self._sampled[clip] = None
        return self._sampled[clip]

    def of_item(self, item: str, states_: tuple[str, ...] = USES) -> tuple[int, str] | None:
        by = self.uses.get(item, {})
        if states_ is USES and READIED in by and "ThrowHigh" not in by and "DeployGroundStand" not in by and self.sampled(THROW):
            return THROW, "ThrowHigh"
        return next(((c, s) for s in states_ for c in by.get(s, ()) if self.sampled(c)), None)

    def of(self, operator: str) -> dict[str, dict]:
        """Name -> {clip, state, loop, speed, layer} of an operator's movements."""
        from .models import slug

        out = {n: {"clip": c, "state": s, "loop": loop, "speed": speed, "layer": False}
               for n, (c, s, loop, speed) in BASE.items() if self.sampled(c) if self.lib.kind(c) == CLIP}
        for item in sorted(self.items_of.get(operator, ())):
            got = self.of_item(item)
            if got:
                out[f"cast:{slug(item)}"] = {"clip": got[0], "state": got[1], "loop": False, "speed": 0,
                                             "layer": got[1].startswith("Throw")}
                wall = self.of_item(item, (WALL,)) if got[1] == "DeployGroundStand" else None
                if wall:
                    out[f"castWall:{slug(item)}"] = {"clip": wall[0], "state": WALL, "loop": False, "speed": 0, "layer": False}
        return out

    def under(self, bone: int, top: int) -> bool:
        while bone >= 0:
            if bone == top:
                return True
            bone = self.bones[bone].parent
        return False


class Figure:
    """One operator's joints: the skeleton's bones its models hang on, and those above them."""

    def __init__(self, moves: Movements, parts: dict):
        self.moves = moves
        body = moves.sampled(BASE["idle"][0])
        moved = sorted(body[1]) if body else list(range(len(moves.bones)))
        self.of: dict[str, np.ndarray] = {}
        used: set[int] = set()
        for name, p in parts.items():
            ids = []
            for h, place in p.bones:
                k = moves.index.get(h)
                if k is None:  # a face's or a strap's bone: it goes with the nearest one that moves
                    k = moved[int(np.argmin(np.linalg.norm(moves.rest_place[moved] - place, axis=1)))]
                ids.append(k)
            self.of[name] = np.array(ids, np.int64)
        for name, p in parts.items():
            for joints, weights in p.skin:
                used.update(self.of[name][np.unique(joints[weights > 0])].tolist())
        for k in list(used) + moved:
            while k >= 0 and k not in used:
                used.add(k)
                k = moves.bones[k].parent
        for k in list(used):
            k = moves.bones[k].parent
            while k >= 0 and k not in used:
                used.add(k)
                k = moves.bones[k].parent
        self.joints = sorted(used)
        self.place = {k: i + 1 for i, k in enumerate(self.joints)}  # joint 0 is the figure itself

    def skin(self, part: str, joints: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """A part's vertices' joints and weights (uint8), in this figure's joints."""
        table = np.array([self.place.get(k, 0) for k in self.of[part]], np.uint8)
        w = weights.astype(np.uint8)
        return np.where(w > 0, table[np.minimum(joints, len(table) - 1)], 0).astype(np.uint8), w

    def nodes(self, w) -> tuple[list[int], int]:
        """The joints as nodes of a glb; (their nodes, the top one)."""
        base = len(w.nodes)
        kids: dict[int, list[int]] = {}
        for i, k in enumerate(self.joints):
            kids.setdefault(self.place.get(self.moves.bones[k].parent, 0), []).append(base + i + 1)
        w.nodes.append({"name": "figure", "rotation": list(TO_PACK), "children": kids.get(0, [])})
        for i, k in enumerate(self.joints):
            b = self.moves.bones[k]
            q = b.turn / np.linalg.norm(b.turn)
            node = {"name": f"{b.name:08x}", "translation": [float(v) for v in b.place], "rotation": [float(v) for v in q]}
            if kids.get(i + 1):
                node["children"] = kids[i + 1]
            w.nodes.append(node)
        return list(range(base, base + 1 + len(self.joints))), base

    def bind(self) -> np.ndarray:
        """Each joint's inverse bind matrix in the pack's frame [J, 4, 4]."""
        turn = np.eye(4)
        turn[:3, :3] = _matrix(np.array(TO_PACK))
        out = [np.linalg.inv(turn)]
        for k in self.joints:
            m = np.eye(4)
            m[:3, :3] = _matrix(self.moves.rest_turn[k])
            m[:3, 3] = self.moves.rest_place[k]
            out.append(np.linalg.inv(turn @ m))
        return np.stack(out)

    def write(self, path, moves: dict[str, dict], build: str, unit: str) -> dict[str, dict]:
        """`<unit>.clips.glb`; returns the pack's `clips.names`."""
        from . import glb

        w = glb.Writer()
        nodes, top = self.nodes(w)
        spine = self.moves.index.get(SPINE, -1)
        animations, names = [], {}
        times_: dict[tuple[float, int], int] = {}
        done: dict[tuple, tuple[list, list]] = {}
        for name, d in moves.items():
            seconds, turns, places = self.moves.sampled(d["clip"])
            key = (d["clip"], d["layer"])
            if key not in done:
                samplers, channels = [], []
                n = len(next(iter(turns.values())))
                full = times_.setdefault((seconds, n), None)
                if full is None:
                    full = times_[seconds, n] = w._add(np.linspace(0, seconds, n).astype(np.float32), None, "SCALAR", 5126, bounds=True)
                    a = w.accessors[full]
                    a["min"], a["max"] = [a["min"]], [a["max"]]
                one = times_.get((0.0, 1))
                if one is None:
                    one = times_[0.0, 1] = w._add(np.zeros(1, np.float32), None, "SCALAR", 5126)
                    w.accessors[one].update({"min": [0.0], "max": [0.0]})
                first = True
                for path_, tracks, small in (("rotation", turns, STILL[0]), ("translation", places, STILL[1])):
                    for k, v in sorted(tracks.items()):
                        if k not in self.place or d["layer"] and not self.moves.under(k, spine):
                            continue
                        still = np.abs(v - v[:1]).max() < small
                        if path_ == "translation" and still and np.abs(v[0] - self.moves.bones[k].place).max() < small:
                            continue
                        if first:  # one track over the whole length, moving or not: it says how long the clip is
                            still, first = False, False
                        v = v[:1] if still else v
                        if path_ == "rotation":
                            out = w._add(np.round(np.clip(v, -1, 1) * 32767).astype(np.int16), None, "VEC4", 5122)
                            w.accessors[out]["normalized"] = True
                        else:
                            out = w._add(v.astype(np.float32), None, "VEC3", 5126)
                        samplers.append({"input": one if still else full, "output": out, "interpolation": "LINEAR"})
                        channels.append({"sampler": len(samplers) - 1, "target": {"node": nodes[self.place[k]], "path": path_}})
                done[key] = (samplers, channels)
            samplers, channels = done[key]
            if not channels:
                continue
            animations.append({"name": name, "samplers": samplers, "channels": channels})
            names[name] = {"seconds": round(seconds, 3), "loop": d["loop"], **({"speed": d["speed"]} if d["speed"] else {}),
                           **({"layer": True} if d["layer"] else {}), "mappedFrom": f"{d['state']} {d['clip']:x}"}
        w.write(path, roots=[top], extras={"game": "r6siege", "gameBuild": build, "unit": unit}, more={"animations": animations})
        return names


def _matrix(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, float) / np.linalg.norm(q)
    return np.stack([turned(q[None], np.eye(3)[k][None])[0] for k in range(3)], axis=1)
