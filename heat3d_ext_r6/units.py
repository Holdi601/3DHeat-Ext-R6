"""
The small units players send out: drones, cameras, pests and other gadget
objects, each told apart by what its own packets say, with when it was
created and when it left the game.

Every object in the object stream (`rec.py`, section 0) has packets that
start with a 4-byte head:

    60 73 85 fe  an update: a u16 field mask, then the fields it names
                 (mask bit 0x80: a position, `round.py`)
    61 73 85 fe  the object is created (in the round; objects already there
                 when the recording starts have none)
    63 73 85 fe  the object is removed (4 bytes, nothing after): destroyed,
                 used up, picked up or otherwise gone

An object's first full update (all of the mask's high bits set: 0x1f.. in
2025-2026 files, 0x3f.. in 2024) lists its fields; the mask and the packet's
size are its type's own, so the same kind of object has the same pair in a
round:

    the throwable drone          mask ..f8, over 200 bytes (2026: 0x1ff8, 218)
    an operator's own drone      another pair of the same family (2026: Twitch's
                                 shock drone 0x1ffe 239, Echo's Yokai 0x1ffc 257,
                                 Flores' RCE-Ratero 0x1ffc 242, Maestro's Evil
                                 Eye 0x1ffa 244)
    Valkyrie's Black Eye         a smaller full update (2026: 0x1ff0, 188)
    Mozzie's pest                sends a non-position update almost every tick
                                 once it has landed (like a camera turning)

The standard drone's pair is the one most of the attackers' drones share in
the round; a drone-sized object of another pair is its owner's own drone or
camera, named after the owner's operator. Worked out here from the files.

Not in the replay as far as read: whose a drone is after Mozzie's pest takes
it over (the drone keeps the player id of its first owner), and a drone or
gadget's health. A removed object's `removed` tick says when it left the
game, not why.
"""

from __future__ import annotations

import math
import unicodedata
from collections import Counter
from dataclasses import dataclass

from .rec import Rec, packets

UPDATE = b"\x60\x73\x85\xfe"
CREATE = b"\x61\x73\x85\xfe"
REMOVE = b"\x63\x73\x85\xfe"
#: A full update of a drone-like object is at least this big (smaller ones are grenades, charges, cameras).
DRONE_BYTES = 200
#: A Black Eye's full update is at least this big (grenades and charges are under 100 bytes).
CAMERA_BYTES = 150
#: Non-position updates an object must send to count as a turning device (Mozzie's pests).
TICKING = 100

#: An operator's own drone-like unit: (unitType, unitKind, label as the game names it).
OWN = {
    "Twitch": ("shock-drone", "drone", "Shock Drone"),
    "Echo": ("yokai", "drone", "Yokai"),
    "Flores": ("rce-ratero", "drone", "RCE-Ratero Charge"),
    "Brava": ("kludge-drone", "drone", "Kludge Drone"),
    "Maestro": ("evil-eye", "camera", "Evil Eye"),
}
#: Gadgets that are cameras, by the name the converter gives a gadget object (`gadgetType`).
CAMERAS = {"Bulletproof Camera": "bulletproof-camera", "Argus Launcher": "argus"}
#: Names only an object's own packets may give (`classify`): a gadget object named one of these by the use and
#: loadout matching (`output.match_uses`, `gadget_type`) without those packets is its owner's secondary gadget.
SIGNED = {"Shock Drone", "Yokai", "RCE-Ratero Charge", "Kludge Drone", "Black Eye", "Evil Eye", "Pest Launcher"}
#: Every unit kind written (`unitKind`).
KINDS = ("drone", "camera", "pest", "gadget")


@dataclass
class Life:
    created: int | None = None  # tick of the create packet (None: there from the recording's start)
    removed: int | None = None  # tick of the remove packet (None: still there when the recording ends)
    last: int | None = None  # tick of the last packet
    full: tuple[int, int] | None = None  # (mask, size) of the first full update
    ticking: int = 0  # updates without a position


@dataclass
class Unit:
    kind: str  # drone | camera | pest | gadget
    type: str  # drone, shock-drone, yokai, rce-ratero, kludge-drone, ability-drone, black-eye, evil-eye, pest, ...
    label: str  # the game's name for it, "" where the converter's gadgetType stands
    owner: str
    life: Life


def lives(rec: Rec, objects: set[int] | None = None) -> dict[int, Life]:
    """Each object's create and remove ticks and its first full update (all objects, or the ones named)."""
    b = rec.body
    out: dict[int, Life] = {}
    for bl in rec.blocks:
        if bl.section != 0:
            continue
        for obj, _aux, q, size in packets(rec, bl):
            if objects is not None and obj not in objects:
                continue
            lf = out.get(obj)
            if lf is None:
                lf = out[obj] = Life()
            lf.last = bl.tick
            head = b[q:q + 4]
            if head == UPDATE and size >= 6:
                mask = b[q + 4] | (b[q + 5] << 8)
                if lf.full is None and mask & 0x1f00 == 0x1f00:
                    lf.full = (mask, size)
                if not mask & 0x80:
                    lf.ticking += 1
            elif head == CREATE:
                if lf.created is None:
                    lf.created = bl.tick
            elif head == REMOVE and size == 4:
                lf.removed = bl.tick
    return out


def _drone_like(lf: Life) -> bool:
    return lf.full is not None and lf.full[1] >= DRONE_BYTES and bool(lf.full[0] & 0x80)


def drones(players, life: dict[int, Life]) -> None:
    """A drone-sized object the stream walker (`round._link`) took for a gadget (few samples) is a drone."""
    for p in players:
        for o, k in p.objects.items():
            if k == "gadget" and o in life and _drone_like(life[o]):
                p.objects[o] = "drone"


#: An item whose object is more than a gadget: its (unitType, unitKind).
UNIT_OF = {"Drone": ("drone", "drone"), **{name: (t, kind) for t, kind, name in OWN.values()},
           "Black Eye": ("black-eye", "camera"), "Bulletproof Camera": ("bulletproof-camera", "camera"),
           "Argus Launcher": ("argus", "camera"), "Pest Launcher": ("pest", "pest")}


def _typed(thing, owner: str, lf: Life) -> Unit:
    """A unit whose type id names it (`things.py`)."""
    typ, kind = UNIT_OF.get(thing.item, (slug(thing.item), "gadget"))
    return Unit(kind, typ, thing.item, owner, lf)


def classify(players, life: dict[int, Life], roles: dict[int, str] | None = None,
             things: dict | None = None) -> dict[int, Unit]:
    """
    What each player's non-body object is. A drone-sized object the stream
    walker (`round._link`) took for a gadget (few samples) becomes a drone in
    the player's objects (`objects[obj] = "drone"`), and a drone-kind object
    that is an operator's camera (Evil Eye) a gadget. Where an object's type id
    names it (`things`: object -> `things.Thing`), that is what it is.
    """
    roles = roles or {}
    things = things or {}
    attackers = {p.name for p in players if roles.get(p.team) == "attack"}
    sig = Counter(life[o].full for p in players for o, k in p.objects.items()
                  if k != "operator" and o in life and _drone_like(life[o])
                  and (p.name in attackers or not attackers) and (p.operator or "") not in OWN)
    standard = sig.most_common(1)[0][0] if sig else None
    out: dict[int, Unit] = {}
    for p in players:
        op = p.operator or ""
        for o, k in list(p.objects.items()):
            if k == "operator":
                continue
            lf = life.get(o) or Life()
            if o in things:
                unit = _typed(things[o], p.name, lf)
                p.objects[o] = "drone" if unit.kind == "drone" else "gadget"
            elif _drone_like(lf):
                if lf.full == standard or op not in OWN:
                    unit = Unit("drone", "drone" if lf.full == standard or standard is None else "ability-drone",
                                "Drone" if lf.full == standard or standard is None else "", p.name, lf)
                else:
                    t, kind, name = OWN[op]
                    unit = Unit(kind, t, name, p.name, lf)
                p.objects[o] = "drone" if unit.kind == "drone" else "gadget"
            elif op == "Valkyrie" and lf.full is not None and lf.full[1] >= CAMERA_BYTES:
                unit = Unit("camera", "black-eye", "Black Eye", p.name, lf)
            elif op == "Mozzie" and lf.ticking >= TICKING:
                unit = Unit("pest", "pest", "Pest Launcher", p.name, lf)
            else:
                unit = Unit("gadget", "", "", p.name, lf)
            out[o] = unit
    return out


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = "".join(c.lower() if c.isalnum() else "-" for c in s)
    while "--" in s:
        s = s.replace("--", "-")
    return s.strip("-")


def fill(cols: dict[str, list], units: dict[int, Unit], seconds, offset: float,
         kit: dict[str, dict[str, str]] | None = None) -> None:
    """
    The unit columns of a round's rows (`output._rows`), from each row's
    object (`entity`) where the row is a drone's or gadget's (`pawn`):
    `unitKind`, `unitType`, `unitOwner`, `unitRemoved` (match seconds; NaN
    when the object stayed to the end). A unit the packets name (a shock
    drone, a Yokai, a Black Eye...) also gets that name as its `gadgetType`;
    a gadget object the earlier matching gave one of those names (`SIGNED`)
    without its packets saying so gets its owner's secondary gadget (`kit`:
    each player's loadout, `output.gear`).
    """
    kit = kit or {}
    n = len(cols["entity"])
    for c in ("unitKind", "unitType", "unitOwner"):
        cols[c] = [""] * n
    cols["unitRemoved"] = [float("nan")] * n
    removed: dict[int, float] = {}
    for i in range(n):
        if cols["pawn"][i] not in ("drone", "gadget"):
            continue
        u = units.get(cols["entity"][i])
        if u is None:
            continue
        kind, typ = u.kind, u.type
        if u.label:
            cols["gadgetType"][i] = u.label
        elif kind == "gadget":
            g = cols["gadgetType"][i]
            if g in SIGNED:  # a guess the packets do not back: the owner's secondary gadget, never a camera
                g = kit.get(u.owner, {}).get("gadget") or g
                cols["gadgetType"][i] = g
                typ = slug(g)
            elif g in CAMERAS:
                kind, typ = "camera", CAMERAS[g]
            else:
                typ = slug(g)
        cols["unitKind"][i] = kind
        cols["unitType"][i] = typ
        cols["unitOwner"][i] = u.owner
        if u.life.removed is not None:
            t = removed.get(id(u))
            if t is None:
                s = seconds(u.life.removed)
                t = removed[id(u)] = offset + s if s is not None and math.isfinite(s) else float("nan")
            cols["unitRemoved"][i] = t
