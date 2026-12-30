"""
What every object of the recording is, by the type id it is created with.

An object's create packet (`61 73 85 fe`, `rec.py`) names its type outright.
From the packet's start: at byte 53 (57 in 2024 files, whose packets have the
10-byte head) the number n of the object's components (u32), then n component
hashes (u32 each), then the type (u64). It is the id of a record in the game's
own archives, and for a gadget that record is the operator's own copy of the
item: Smoke's Barbed Wire and Azami's are two ids. So the item *and* the
operator are read, not worked out from who used something about then.

Which id is whose copy of which item stands in the installed game's archives
only. That table is game data, so it is not part of this program: `heat3d-r6-maps
gadgets --names` writes it from your own installation (`table_path`), with the
replays' name of the item (the record leads to the same item id a replay's
loadout holds) and the operator. Without it gadgets are told by how they moved,
as before. Kept here, by hand, are the things gadgets make: the gas, a fire, a bolt in the air
(`SPAWNS`), each named after the item whose record leads to it, or, where the
archives do not say, after the operator whose object it was in every round.
"""

from __future__ import annotations

import json
import os
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .app.paths import data_dir
from .rec import Rec, packets

FORMAT = "heat3d-r6-things"

CREATE = b"\x61\x73\x85\xfe"
#: No object has more components than this.
COMPONENTS_MAX = 64

#: What gadgets make: type id -> (item, operator, role). Roles: `projectile` in the air (and where it landed),
#: `cloud` gas (one object per cell where the gas comes in cells), `fire`, `swarm`, `barrier`, `plate` (put on a wall in
#: steps), `patch` (one of many laid out on the floor), `charge` (one of several let out), `panel`.
SPAWNS: dict[int, tuple[str, str, str]] = {
    0x54160A8450: ("Remote Gas Grenade", "Smoke", "cloud"),
    0x4F0FF3F201: ("Volcán Canister", "Goyo", "fire"),
    0x5B38C91A9F: ("Tactical Crossbow", "Capitão", "projectile"),
    0x5B52EDBB2D: ("Tactical Crossbow", "Capitão", "projectile"),
    0x59A6BD7FC1: ("Kawan Hive Launcher", "Grim", "projectile"),
    0x59A6BEE650: ("Kawan Hive Launcher", "Grim", "projectile"),
    0x59A6BEE65B: ("Kawan Hive Launcher", "Grim", "swarm"),
    0x57668B10BB: ("Kiba Barrier", "Azami", "barrier"),
    0x5A6B9CE245: ("S.E.L.M.A. Aqua Breacher", "Ace", "plate"),
    0x5B38C96BB1: ("X-Kairos", "Hibana", "projectile"),
    0x562B390A2E: ("Candela", "Ying", "projectile"),
    0x580377EAA9: ("Candela", "Ying", "charge"),
    0x5B52EDC335: ("LV Explosive Lance", "Kali", "projectile"),
    0x593FD30BBC: ("Airjab Launcher", "Nomad", "projectile"),
    0x60DC392A4E: ("D.O.M. Panel Launcher", "Rauora", "projectile"),
    0x5B38C98220: ("Pest Launcher", "Mozzie", "projectile"),
    0x5C50FB6C54: ("Trax Stingers", "Gridlock", "projectile"),
    0x5C50FB7BA8: ("Trax Stingers", "Gridlock", "patch"),
    0x57668B0FC3: ("Gu Mine", "Lesion", "projectile"),
    0x5B3DD052F0: ("F-NATT Dread Mine", "Fenrir", "cloud"),
    **{t: ("Armor Panel", "Castle", "panel") for t in (0x54206C5FDC, 0x54206C5FDF, 0x54206C5FE2, 0x54206C5FE5)},
}


@dataclass(frozen=True)
class Thing:
    type: int
    item: str  # the replays' name of the item
    operator: str  # whose copy of it this is; "" where the record names nobody
    role: str  # "" the item itself, else what it made (`SPAWNS`)


def table_path() -> Path:
    """This PC's table of the type ids: `HEAT3D_R6_THINGS`, else `r6-things.json` in the program's data folder."""
    return Path(os.environ.get("HEAT3D_R6_THINGS") or data_dir() / "r6-things.json")


@lru_cache(maxsize=1)
def _table() -> dict:
    try:
        raw = json.loads(table_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return raw if raw.get("format") == FORMAT else {}


@lru_cache(maxsize=1)
def _named() -> dict[int, tuple[str, str]]:
    raw = _table()
    if not raw:
        return {}
    names, operators = raw["items"], raw["operators"]
    return {int(k, 16): (names[i], operators[o]) for k, (i, o) in raw["types"].items()}


@lru_cache(maxsize=None)
def thing(type_id: int | None) -> Thing | None:
    """What a type id is; None where it is no gadget or not known."""
    if not type_id:
        return None
    if type_id in SPAWNS:
        return Thing(type_id, *SPAWNS[type_id])
    d = _named().get(type_id)
    return Thing(type_id, d[0], d[1], "") if d else None


@lru_cache(maxsize=None)
def operators_of(item: str) -> frozenset[str]:
    """The operators whose copy of an item the archives hold."""
    return frozenset(op for name, op in _named().values() if name == item and op)


@lru_cache(maxsize=1)
def _bodies() -> dict[int, str]:
    return {int(k, 16): v for k, v in _table().get("bodies", {}).items()}


def body_operator(type_id: int | None) -> str | None:
    """The operator a body is, by its type: the operator's own record."""
    return _bodies().get(type_id or 0)


#: What is put on the level's own slots, by its kind in `damage.TYPES`.
PANELS = {"wall": "Reinforcement", "hatch": "Hatch Reinforcement", "barricade": "Barricade"}


def known(rec: Rec, of: dict[int, int] | None = None) -> dict[int, Thing]:
    """Every object of the recording whose type is a gadget's, something a gadget made, or a panel (`of`: its objects'
    types, where already read)."""
    from .damage import TYPES

    out: dict[int, Thing] = {}
    for obj, t in (types(rec) if of is None else of).items():
        what = thing(t)
        if what is None and t in TYPES:
            what = Thing(t, PANELS[TYPES[t][0]], "", "panel")
        if what is not None:
            out[obj] = what
    return out


def type_of(body: bytes, q: int, size: int, head: int) -> int | None:
    """The type id in a create packet at `q` (its data, `size` bytes; `head` the packet head's size)."""
    at = q + (53 if head == 12 else 57)
    if at + 4 > q + size:
        return None
    n = struct.unpack_from("<I", body, at)[0]
    at += 4 + 4 * n
    if n > COMPONENTS_MAX or at + 8 > q + size:
        return None
    return struct.unpack_from("<Q", body, at)[0] or None


def types(rec: Rec) -> dict[int, int]:
    """Every object's type id: those the recording begins with (created in the snapshot) and those created in the round."""
    b, head = rec.body, rec.packet_head
    fmt = "<III" if head == 12 else "<IIH"
    out: dict[int, int] = {}
    at = b.find(CREATE, head, rec.snapshot_end)
    while at >= 0:
        obj, aux, size = struct.unpack_from(fmt, b, at - head)
        # In a create packet of the object stream the object's id stands again behind the mark.
        if not aux and size >= 60 and struct.unpack_from("<I", b, at + 4)[0] == obj:
            t = type_of(b, at, size, head)
            if t:
                out.setdefault(obj, t)
        at = b.find(CREATE, at + 4, rec.snapshot_end)
    for bl in rec.blocks:
        if bl.section != 0:
            continue
        for obj, _aux, q, size in packets(rec, bl):
            if b[q:q + 4] == CREATE:
                t = type_of(b, q, size, head)
                if t:
                    out[obj] = t
    return out
