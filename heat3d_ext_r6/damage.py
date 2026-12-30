"""
What happened to the level: walls and hatches reinforced, openings barricaded,
and every hit on a breakable part with the hole it made, who made it and with
what.

All from the object stream (section 0). A packet's object number and the
number after it are one 64-bit id, and for a part of the level that id is the
level's own entity id: the same id `heat3d-r6-maps` gives the part, so nothing
is guessed from positions.

    61 73 85 fe  an object is created; after `6e a5 1c 35` its type (u64)
    62 73 85 fe  a level part's first change: its place (x, y, z at 16, quaternion at 28)
    60 73 85 fe  an update. Then two bytes, fields and component:
        component 0x1f            its whole state: place (x, y, z at 6, quaternion at 22), count at 42, records from 46
        fields 0x40 or 0x20,
          component 1-7           that many damage records, from byte 9
          component 8             count at 8, damage records from 12 (a batch; an empty one is no destruction)
        component 3, 47 bytes     a placed object's place (x, y, z at 6, quaternion at 22)
        component 4 or 6          on a player's reinforcement or barricade: the level's slot it was put on (u64, last)

The barricades a round begins with (the building's windows and doors to the
outside) are the same objects, created in the snapshot before the first tick;
they name no slot.

    damage record: a byte (0xfe: none, and nothing follows), then
        hit point (3 floats, in the part's own frame), 1.0, direction (3 floats) at 16, source object at 32 (the
        shooter's body, or the gadget that did it), damage kind (u64) at 48, the hole's own axes (3 rows of 3 floats)
        at 64, count at 104, then count x 40 bytes: point, normal (3 floats each), ..., piece at 32 (-1: none),
        strength at 36. A shotgun's shot is one record with a point for each pellet.

What a kind of damage opens (`damage_kinds.json`): the kinds' own volumes and
force in the game's files, a sphere or a box of half extents in the record's
axes. Bullets: slugs and shot open their full radius, a rifle's or a pistol's
bullet only a bullet hole. Measured: no later shot at the same wall landed
inside that radius of an earlier one, while rifle bullets land centimetres
apart. Seen in 2025 and 2026 recordings; 2024's packets have a shorter head
and no level ids. Worked out here from the files.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .rec import UPDATE, Rec, packets

CREATE = b"\x61\x73\x85\xfe"
SPAWN = b"\x62\x73\x85\xfe"
RECORD = 108  # bytes of a damage record after its first byte, without its points
POINT = 40
#: What precedes a created object's type id in its create packet.
TYPE_MARK = b"\x6e\xa5\x1c\x35"
#: What defenders put on the level's slots, by the object's type: what it is and its own size (x along it and y up it,
#: metres, in its own frame; a hatch lies flat), as the game's own panels are built. Counted against the team's own
#: reinforcements left, exact in 13 of 14 rounds looked at on three maps.
_WALLS = {0x614D702E91: 0.6, 0x614D70305D: 0.65, 0x614D703291: 0.7, 0x614D70B566: 0.75, 0x614D70B75D: 0.8,
          0x614D70B9CC: 0.85, 0x614D70BC3B: 0.9, 0x614D70BEAA: 0.95, 0x614D70C119: 1.0, 0x614D70C388: 1.05,
          0x614D70C5F7: 1.1, 0x614D70C866: 1.15, 0x614D70CAD5: 1.2}
TYPES: dict[int, tuple[str, tuple[float, float, float, float]]] = {
    **{t: ("wall", (-w, 0.0, w, 2.98)) for t, w in _WALLS.items()},
    0x5E8C09105A: ("hatch", (-1.0, -1.0, 1.0, 1.0)),
    0x5E8C091069: ("barricade", (-1.3, -2.12, 1.3, 0.08)), 0x54206C5FDC: ("barricade", (-1.3, -2.12, 1.3, 0.08)),
    0x5E8C09106A: ("barricade", (-0.71, -2.12, 0.71, 0.08)), 0x54206C5FDF: ("barricade", (-0.71, -2.12, 0.71, 0.08)),
    0x5E8C09106C: ("barricade", (-0.59, -2.12, 0.59, 0.08)), 0x54206C5FE2: ("barricade", (-0.66, -2.06, 0.66, 0.04)),
}
#: Putting a reinforcement or a barricade up takes seconds; other things (a gadget) take a slot at once.
FIT_TICKS = 100
#: How close (metres, across the floor) the player who puts something on a slot stands to it while doing so.
REACH = 1.8
#: Damage weaker than this opens nothing (a stun grenade, a kick).
OPENS = 100
#: What gets through a reinforced wall or hatch: the hard breachers' charges. A breach charge (1,000,000) does not.
HARD = 2_000_000
#: The share of a barricade a hit of a force takes, and the force that takes it whole. It falls when they add up to 1:
#: after the 3rd blow, the 20th bullet. Measured on 1,732 barricades of 11 matches: of the 314 that somebody later went
#: through, 313 had fallen by this count when the first did.
WEAR = {150: 1 / 20, 175: 1 / 20, 1850: 1 / 18, 4800: 1 / 7, 9998: 1 / 3, 10000: 1 / 3}
FELLS = 40_000

Vec = tuple[float, float, float]


@dataclass
class Hit:
    tick: int
    entity: int  # the level part, or the slot whose reinforcement or barricade it hit
    point: Vec  # in the world: where a bullet went in, the middle of a blast or of a charge's hole
    source: int  # the object that did it: the shooter's body, a gadget
    kind: int  # the game's id of the damage kind
    r: float = 0.0  # the hole's radius (0: nothing opened, or a box)
    box: Vec | None = None  # a charge's hole: half extents along `axes`
    axes: tuple[Vec, Vec, Vec] | None = None
    fitted: int | None = None  # the reinforcement or barricade hit (its object)

    @property
    def opens(self) -> bool:
        return self.r > 0 or self.box is not None


@dataclass
class Fitted:
    tick: int  # in place
    start: int  # begun
    entity: int  # the level's slot
    object: int
    kind: str  # wall | hatch | barricade | "" (a type not in TYPES)
    x: float
    y: float
    z: float
    turn: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    size: tuple[float, float, float, float] | None = None  # x and y from, x and y to, in its own frame
    player: str | None = None
    cleared: int | None = None  # somebody went through it: the tick of the last hit before that
    standing: bool = False  # the round began with it: nobody put it up


@lru_cache(maxsize=1)
def kinds() -> dict[int, dict]:
    raw = json.loads((Path(__file__).parent / "damage_kinds.json").read_text(encoding="utf-8"))
    return {int(k, 16): v for k, v in raw.items()}


def turn(q: tuple[float, ...], v: tuple[float, ...]) -> Vec:
    x, y, z, w = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + y * tz - z * ty, v[1] + w * ty + z * tx - x * tz, v[2] + w * tz + x * ty - y * tx)


def _place(b: bytes, at: int, spin: int) -> tuple[tuple[float, ...], tuple[float, ...]] | None:
    p, q = struct.unpack_from("<3f", b, at), struct.unpack_from("<4f", b, spin)
    if not all(math.isfinite(v) for v in (*p, *q)) or max(map(abs, p)) > 5000 or abs(math.hypot(*q) - 1) > 0.02:
        return None
    return p, q


def records(b: bytes, at: int, count: int) -> list[tuple] | None:
    """`count` damage records of a packet from byte `at`: (point, source, kind, axes, points); None if they do not fit."""
    out = []
    for _ in range(count):
        if at >= len(b):
            return None
        first, at = b[at], at + 1
        if first == 0xFE:
            continue
        if first > 1 or at + RECORD > len(b):
            return None
        n = struct.unpack_from("<I", b, at + 104)[0]
        if n > 256 or at + RECORD + n * POINT > len(b):
            return None
        m = struct.unpack_from("<9f", b, at + 64)
        pts = [(struct.unpack_from("<3f", b, at + RECORD + k * POINT),
                struct.unpack_from("<f", b, at + RECORD + k * POINT + 36)[0]) for k in range(n)]
        out.append((struct.unpack_from("<3f", b, at), struct.unpack_from("<I", b, at + 32)[0],
                    struct.unpack_from("<Q", b, at + 48)[0], (m[:3], m[3:6], m[6:]), pts))
        at += RECORD + n * POINT
    return out


def _damage(b: bytes) -> list[tuple]:
    """The damage records an update packet carries."""
    fields, component = b[4], b[5]
    if component == 0x1F and len(b) >= 46:
        at, n = 46, struct.unpack_from("<I", b, 42)[0]
    elif component == 8 and len(b) >= 12:
        at, n = 12, struct.unpack_from("<I", b, 8)[0]
    elif 1 <= component <= 7 and fields & 0x60 and len(b) >= 10:
        at, n = 9, component
    else:
        return []
    return (records(b, at, n) or []) if 0 < n <= 256 else []


def _sane(v: tuple[float, ...], most: float) -> bool:
    return all(math.isfinite(c) and abs(c) <= most for c in v)


def _strike(tick: int, entity: int, place: tuple, found: list[tuple], fitted: int | None = None) -> list[Hit]:
    p, q = place

    def world(v: tuple[float, ...]) -> Vec:
        w = turn(q, v)
        return (round(w[0] + p[0], 3), round(w[1] + p[1], 3), round(w[2] + p[2], 3))

    out = []
    for point, source, kind, axes, pts in found:
        pts = [x for x in pts if _sane(x[0], 100)] or ([(point, 1.0)] if _sane(point, 100) else [])
        shape = kinds().get(kind, {})
        force = shape.get("force", 0)
        for at, strength in pts:
            h = Hit(tick, entity, world(at), source, kind, fitted=fitted)
            if force >= OPENS:
                if "box" in shape:
                    if all(_sane(a, 1.01) and abs(math.hypot(*a) - 1) < 0.02 for a in axes):
                        mid = shape.get("at", (0.0, 0.0, 0.0))
                        h.point = world(tuple(at[i] + sum(mid[k] * axes[k][i] for k in range(3)) for i in range(3)))
                        h.box = tuple(shape["box"])
                        h.axes = tuple(tuple(round(c, 4) for c in turn(q, a)) for a in axes)
                elif shape.get("bullet"):
                    h.r = round(shape["r"] * (min(max(strength, 0.1), 1.0) if force in (150, 1850) else 1.0), 3)
                else:
                    h.r = shape.get("r", 0.0)
            out.append(h)
    return out


def _begun_with(rec: Rec) -> dict[int, int]:
    """The barricades created before the first tick: object -> type."""
    out: dict[int, int] = {}
    b, at = rec.body, 12
    while (at := b.find(CREATE, at, rec.snapshot_end)) >= 0:
        obj, aux, size = struct.unpack_from("<III", b, at - 12)
        mark = b.find(TYPE_MARK, at, min(at + size, rec.snapshot_end) - 11) if not aux and 16 <= size <= 4096 else -1
        type_id = struct.unpack_from("<Q", b, mark + 4)[0] if mark >= 0 else 0
        if TYPES.get(type_id, ("",))[0] == "barricade":
            out[obj] = type_id
        at += 4
    return out


def read(rec: Rec) -> tuple[list[Hit], list[Fitted]]:
    """(hits on the level and on what was put on its slots, what was put there) of a round, in time order."""
    if rec.packet_head != 12:
        return [], []
    body = rec.body
    places: dict[int, tuple] = {}
    born: dict[int, tuple[int, int]] = {}  # a created object: (tick, type id)
    spot: dict[int, tuple] = {}  # its place
    fitted: dict[int, Fitted] = {}
    hits: list[Hit] = []
    told: set[tuple] = set()  # a whole state repeats the records before it
    begun = _begun_with(rec)

    def add(found: list[Hit]) -> None:
        for h in found:
            key = (h.entity, h.fitted, h.kind, h.source, h.point)
            if key not in told:
                told.add(key)
                hits.append(h)

    for block in rec.blocks:
        if block.section != 0:
            continue
        for obj, aux, at, size in packets(rec, block):
            head = body[at : at + 4]
            if head == SPAWN:
                place = _place(body, at + 16, at + 28) if aux and size >= 44 else None
                if place:
                    places[(aux << 32) | obj] = place
                    rec.marks.add(at)
                continue
            if head == CREATE:
                if not aux and size >= 16:
                    mark = body.find(TYPE_MARK, at, at + size - 11)
                    rec.marks.add(at)
                    born[obj] = (block.tick, struct.unpack_from("<Q", body, mark + 4)[0] if mark >= 0 else 0)
                    spot.pop(obj, None)
                continue
            if head != UPDATE or size < 7:
                continue
            component = body[at + 5]
            if aux:
                entity = (aux << 32) | obj
                if component == 0x1F and size >= 46:
                    place = _place(body, at + 6, at + 22)
                    if place:
                        places[entity] = place
                        rec.marks.add(at)
                if entity in places and (found := _strike(block.tick, entity, places[entity], _damage(body[at : at + size]))):
                    rec.marks.add(at)
                    add(found)
                continue
            if obj in begun and component == 0x1F and size >= 46:
                place = _place(body, at + 6, at + 22)
                if place:
                    kind, extent = TYPES[begun.pop(obj)]
                    spot[obj] = place
                    fitted[obj] = Fitted(block.tick, block.tick, 0, obj, kind, *place[0], place[1], extent, standing=True)
            if obj in fitted:
                if obj in spot and (found := _strike(block.tick, fitted[obj].entity, spot[obj], _damage(body[at : at + size]), obj)):
                    rec.marks.add(at)
                    add(found)
                continue
            # A placed object: its place where a packet has one (once on its slot, the packets are relative to that),
            # then the slot it was put on (always the last field).
            if component in (1, 2, 3, 7, 0x1F) and size >= 22:
                place = _place(body, at + 6, at + 22) if component != 1 and size >= 38 else None
                if place:
                    spot[obj] = place
                elif component == 1 and obj in spot:
                    p = struct.unpack_from("<3f", body, at + 6)
                    if _sane(p, 5000):
                        spot[obj] = (p, spot[obj][1])
            elif component in (4, 6) and body[at + 4] & 0x40:
                slot = struct.unpack_from("<Q", body, at + size - 8)[0] if size in (14, 16, 32) else 0
                tick, type_id = born.get(obj, (block.tick, 0))
                if slot >> 32 and not slot >> 48 and block.tick - tick >= FIT_TICKS and obj in spot:
                    (x, y, z), q = spot[obj]
                    kind, extent = TYPES.get(type_id, ("", None))
                    rec.marks.add(at)
                    fitted[obj] = Fitted(block.tick, tick, slot, obj, kind, x, y, z, q, extent)
    return hits, sorted(fitted.values(), key=lambda f: f.tick)


def who(fits: list[Fitted], defenders: dict[str, list[tuple]]) -> None:
    """Names who put each thing on its slot: the defender who stood at it longest from its start until it was in place."""
    for f in fits:
        if f.standing:
            continue
        best = (0, None)
        for name, track in defenders.items():
            n = sum(1 for s in track if f.start <= s[0] <= f.tick
                    and math.hypot(s[1] - f.x, s[2] - f.y) <= REACH and abs(s[3] - f.z) <= 3.0)
            if n > best[0]:
                best = (n, name)
        f.player = best[1]


def worn(hits: list[Hit]) -> int | None:
    """The tick at which a barricade had taken what fells it (`WEAR`); `hits` on it, in time order."""
    left = 1.0
    for h in hits:
        force = kinds().get(h.kind, {}).get("force", 0)
        left -= 1.0 if force >= FELLS else WEAR.get(force, 0.0)
        if left < 1e-6:
            return h.tick
    return None


def cleared(fits: list[Fitted], hits: list[Hit], tracks: list[list[tuple]]) -> None:
    """
    When a barricade was down for good: the replay tells every hit on it but
    not that it fell, so it is down once it had taken what fells one (`worn`),
    or from the last hit before somebody first went through it (a step across
    its plane, feet between its lower edge and half a metre under it, inside
    its width), whichever is first.
    """
    for f in fits:
        if f.kind != "barricade" or not f.size:
            continue
        back = (-f.turn[0], -f.turn[1], -f.turn[2], f.turn[3])
        first = None
        for track in tracks:
            was = None
            for s in track:
                if s[0] <= f.tick or (first is not None and s[0] >= first):
                    was = None
                    continue
                here = turn(back, (s[1] - f.x, s[2] - f.y, s[3] - f.z))
                if was is not None and s[0] - was[0] < 40 and was[1][2] * here[2] < 0:
                    k = was[1][2] / (was[1][2] - here[2])
                    x, y = (was[1][i] + k * (here[i] - was[1][i]) for i in (0, 1))
                    if f.size[0] <= x <= f.size[2] and f.size[1] - 0.5 <= y <= f.size[3] and abs(here[2]) + abs(was[1][2]) < 1.0:
                        first = s[0]
                was = (s[0], here)
        on = [h for h in hits if h.fitted == f.object]
        fell = worn(on)
        if first is not None and (fell is None or first < fell):
            fell = max((h.tick for h in on if h.tick <= first), default=first)
        f.cleared = fell


def fallen(hits: list[Hit], tracks: list[list[tuple]]) -> list[tuple[int, int]]:
    """
    Parts of the level somebody dropped through, as (tick, part): a hatch shot
    open falls, and the replay tells the shots, not the fall. It is gone from
    the last hit before the first who went down through the place they struck
    (its middle within reach, from its height to half a metre under it). A
    recording does not say which parts are hatches: this is for those the
    level shows to be one.
    """
    struck: dict[int, list[Hit]] = {}
    for h in hits:
        if h.fitted is None and h.opens:
            struck.setdefault(h.entity, []).append(h)
    out = []
    for part, on in struck.items():
        x, y, z = (sorted(h.point[i] for h in on)[len(on) // 2] for i in range(3))
        if max(abs(h.point[2] - z) for h in on) > 0.6 or max(math.hypot(h.point[0] - x, h.point[1] - y) for h in on) > 3.2:
            continue
        first = None
        for track in tracks:
            for a, b in zip(track, track[1:]):
                if first is not None and b[0] >= first:
                    break
                if b[0] > on[0].tick and b[0] - a[0] < 40 and a[3] > z - 0.5 >= b[3] and math.hypot(b[1] - x, b[2] - y) < 1.6:
                    first = b[0]
        if first is not None:
            out.append((max(h.tick for h in on if h.tick <= first), part))
    return sorted(out)


#: What going off means for a gadget (`effect_start` rows), by its name; a game's own radius where a hit on the level
#: names the blast (`damage_kinds.json`; from half a metre, less is the canister's own burst).
EFFECTS = {"Smoke Grenade": "smoke", "Remote Gas Grenade": "gas", "Volcán Canister": "fire", "Stun Grenade": "stun",
           "Impact EMP Grenade": "emp", "Frag Grenade": "frag", "Impact Grenade": "frag", "Nitro Cell": "frag",
           "Breach Charge": "breach", "Hard Breach Charge": "breach", "Exothermic Charge": "breach",
           "S.E.L.M.A. Aqua Breacher": "breach", "X-KAIROS Pellet": "breach", "BU-GI Auto Breacher": "breach"}
#: A blast's hits on the level are written within this many seconds of the gadget's removal.
BLAST = 2.0


@dataclass
class Effect:
    tick: int
    kind: str  # smoke | gas | fire | stun | emp | frag | breach
    object: int
    x: float
    y: float
    z: float
    radius: float | None


def effects(hits: list[Hit], gadgets: list[tuple[int, str, int, int | None]], tracks: dict[int, list[tuple]],
            apart=lambda a, b: (a - b) / 30) -> list[Effect]:
    """
    Each gadget that went off: a gadget's object is removed in the moment it
    does, where it lies. `gadgets`: (object, name, tick of its use, tick it
    was removed); `apart`: the seconds from its second tick to its first. When a cloud or a fire ends is not in the recording: no
    object follows the one that went off.
    """
    blasts: dict[int, list[Hit]] = {}
    for h in hits:
        blasts.setdefault(h.source, []).append(h)
    out = []
    for obj, name, used, removed in gadgets:
        kind = EFFECTS.get(name)
        track = tracks.get(obj)
        if not kind or removed is None or removed < used or not track:
            continue
        near = [h for h in blasts.get(obj, []) if abs(apart(h.tick, removed)) <= BLAST]
        shape = [kinds().get(h.kind, {}) for h in near]
        r = max((s.get("r") or max(s.get("box", (0,))) for s in shape), default=0) or None
        last = track[-1]
        out.append(Effect(removed, kind, obj, last[1], last[2], last[3], round(r, 2) if r and r >= 0.5 else None))
    return sorted(out, key=lambda e: e.tick)


def changes(hits: list[Hit], fits: list[Fitted], seconds, owner, gone: list[tuple[int, int]] = ()) -> list[dict]:
    """
    One round of the match's `level` member (docs/level-changes.md of the
    viewer): what opened in the level and what was put on it, in time order.
    `seconds`: tick -> match time; `owner`: object -> (player, gadget's name);
    `gone`: the parts somebody dropped through (`fallen`).
    """
    out: list[dict] = []
    index = {f.object: i for i, f in enumerate(fits)}
    for i, f in enumerate(fits):
        d = {"t": seconds(f.tick), "from": seconds(f.start), "kind": "fit", "id": i, "what": f.kind,
             **({"standing": True} if f.standing else {"slot": str(f.entity)}), "p": [round(v, 3) for v in (f.x, f.y, f.z)], "q": [round(v, 5) for v in f.turn], "size": list(f.size or ())}
        if f.player:
            d["player"] = f.player
        if f.cleared is not None:
            d["down"] = seconds(f.cleared)
        out.append(d)
    for h in hits:
        if not h.opens or (h.fitted is not None and h.fitted not in index):
            continue
        if h.fitted is not None and fits[index[h.fitted]].kind != "barricade" and kinds()[h.kind]["force"] < HARD:
            continue  # a reinforced panel holds
        d = {"t": seconds(h.tick), "kind": "hole", "p": list(h.point)}
        d.update({"fit": index[h.fitted]} if h.fitted is not None else {"part": str(h.entity)})
        if h.box:
            d["box"] = list(h.box)
            d["axes"] = [list(a) for a in h.axes or ()]
        else:
            d["r"] = h.r
        player, gadget = owner(h.source)
        gadget = kinds().get(h.kind, {}).get("of") or gadget
        if player:
            d["player"] = player
        if gadget:
            d["with"] = gadget
        out.append(d)
    out += [{"t": seconds(t), "kind": "fall", "part": str(part)} for t, part in gone]
    return sorted(out, key=lambda d: d["t"])
