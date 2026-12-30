"""
heat3d-r6-maps gadgets: what the installed game says about its gadgets, from
your own installation, for interoperability and personal analysis.

    heat3d-r6-maps gadgets --cache <unpacked folder> --out <folder> [--game <folder>] [--pack <operators' pack>]
        [--names]

Writes a model pack of the gadgets (`kind: gadget`, one per item, the thing as
it stands in the world), the icons of gadgets, abilities and operators, and
`gadgets.json`: every item record with its operator (the table the replay reader
names gadgets by; `--names` puts it where the reader looks) and the numbers of its explosions, each with the record and
byte it was read from. `--pack` puts the operators' pack in with them.

What the archives hold, worked out here from the installed game's files:

    item record   kind 963a496d: an operator's own copy of an item. It names its operator (11a20649), its looks
                  (7fe5f877) and its page in the menus (39fa6e4a), which names the item's icon. That icon's id is the
                  id a replay's loadout gives the item: the item's name is `catalog.json`'s. A replay's objects are
                  created with the item record's id (`things.py`).
    looks         after the mark `74 25 1f 05 00` the ids of up to five holders (e261ea92), 8 bytes apart: first the
                  thing standing in the world, then the ones in a hand; 0 where it has none (a launcher is never laid
                  down). A holder's entity (3adfcf6c) names the models it is made of (wrappers, 7dfeb735).
    explosion     kind d62f1595: a list of layers, `id:u64, type:u32, mode:u32 (5 or 2), amount:3 x f32 (equal),
                  inner radius:f32, outer radius:f32`, then (mark `1c a0 9e b9 00`) a falloff curve. Two layer types are
                  told apart: `HEALTH` (its amounts are the damage done to players) and `FLASH`.

All of this was worked out here from the installed game's files; no other
reader's code is used. What it writes stays on your machine for your own analysis:
do not share or redistribute it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

from .. import __version__, catalog
from ..things import FORMAT, SPAWNS, table_path
from . import glb, level, models, textures

ITEM, PAGE, HOLDER, EXPLOSION = 0x963A496D, 0x39FA6E4A, 0xE261EA92, 0xD62F1595
ENTITY, WRAPPER, MESH = level.ENTITY, level.WRAPPER, level.MESH
KINDS = models.KINDS + (ITEM, PAGE, HOLDER, EXPLOSION, ENTITY)
LOOKS = bytes.fromhex("74251f0500")
HEALTH, FLASH = 0xF63E979B, 0x9CBD9508
WHAT = {HEALTH: "damage", FLASH: "flash"}
#: Named after the only gadgets that have them (said so with `inferred`): the E.G.S. Disruptor, the Impact EMP Grenade
#: and the Bulletproof Camera; the Grzmot Mine; the Smoke Grenade.
LIKELY = {0x6B83F53B: "emp", 0x1E20F394: "concussion", 0x2A1AF710: "smoke"}
#: Item kinds that are gadgets (the rest are weapons).
GADGET_KINDS = ("gadget", "ability", "drone")
ICON_SIZE = 256
_LAYER = re.compile(rb"(?s)(?=(.{8})(.{4})[\x05\x02]\x00\x00\x00(.{20}))")


def layers(body: bytes) -> list[dict]:
    """An explosion record's layers: {at, id, type, amount, inner, outer}; `at` the byte its amounts start at."""
    out = []
    for m in _LAYER.finditer(body):
        rid, kind = struct.unpack("<Q", m[1])[0], struct.unpack("<I", m[2])[0]
        a, b, c, inner, outer = struct.unpack("<5f", m[3])
        if rid >> 48 or not rid >> 24 or not a or not a == b == c:
            continue
        if not all(v == 0 or 1e-3 < abs(v) < 5000 for v in (a, inner, outer)) or inner < 0 or outer < inner:
            continue
        out.append({"at": m.start() + 16, "id": rid, "type": kind, "amount": round(a, 4),
                    "inner": round(inner, 4), "outer": round(outer, 4)})
    return out


def looks(body: bytes) -> list[int]:
    """The holders a look record names, in its order: the thing in the world first (0 where it has none)."""
    at = body.find(LOOKS)
    if at < 0:
        return []
    at += len(LOOKS)
    n = min(5, (len(body) - at) // 8)
    return list(struct.unpack_from(f"<{n}Q", body, at))


def _refs(lib: level.Library, rid: int, *kinds: int) -> list[int]:
    return list(dict.fromkeys(models._refs(lib, rid, *kinds)))


def definitions(lib: level.Library) -> dict[int, tuple[str, str, int]]:
    """Item record -> (the item's name, its operator, its item id): gadgets, abilities and drones."""
    ops = models.operators(lib)
    known = {int(k) for k in catalog.data()["items"]}
    out = {}
    for rid in lib.ids_of(ITEM).tolist():
        page = [p for p in _refs(lib, rid, PAGE)]
        icons = [v for p in page for v in _refs(lib, p, textures.STUB) if v in known]
        icons += [v for v in _refs(lib, rid, textures.STUB) if v in known]
        for icon in icons:
            d = catalog.item(icon)
            if d.get("name") and d.get("kind") in GADGET_KINDS:
                op = next((ops[o] for o in _refs(lib, rid, models.OPERATOR) if o in ops), "")
                out[rid] = (d["name"], op, icon)
                break
    return out


def things_table(defs: dict[int, tuple[str, str, int]], bodies: dict[int, str] | None = None) -> dict:
    """The replay reader's table (`things.table_path`); `bodies`: operator record -> name (a body's type is its operator's record)."""
    items = sorted({d[0] for d in defs.values()})
    ops = sorted({d[1] for d in defs.values()} | {""})
    i, o = {n: k for k, n in enumerate(items)}, {n: k for k, n in enumerate(ops)}
    return {"format": FORMAT, "version": 1, "source": f"heat3d-r6-maps {__version__}",
            "items": items, "operators": ops,
            "types": {f"{t:x}": [i[d[0]], o[d[1]]] for t, d in sorted(defs.items())},
            "bodies": {f"{t:x}": n for t, n in sorted((bodies or {}).items())}}


def explosions(lib: level.Library, defs: dict[int, tuple[str, str, int]]) -> dict[str, dict]:
    """
    Item name -> {record, layers} of the explosion its thing in the world names: the entity of the item's first look
    names the explosion record itself. Of several (event modes have their own), the one most of its records lead to.
    """
    votes: dict[str, Counter] = {}
    for rid, (name, _op, _icon) in defs.items():
        found = set()
        for link in _refs(lib, rid, models.LINK):
            for holder in looks(lib.read(link))[:1]:
                if holder and lib.kind(holder) == HOLDER:
                    for e in _refs(lib, holder, ENTITY)[:1]:
                        found.update(_refs(lib, e, EXPLOSION))
        votes.setdefault(name, Counter()).update(found)
    out = {}
    for name, c in sorted(votes.items()):
        if c:
            rec = min(c, key=lambda r: (-c[r], r))
            got = [{**la, "id": f"{la['id']:x}", "type": f"{la['type']:x}", "what": WHAT.get(la["type"]) or LIKELY.get(la["type"], ""),
                    **({"inferred": True} if la["type"] in LIKELY else {})}
                   for la in layers(lib.read(rec))]
            if got:
                out[name] = {"record": f"{rec:x}", "layers": got}
    return out


def _part(lib: level.Library, wrapper: int, mesh: int) -> models.Part | None:
    """A model's mesh as a pack part: skinned or not, the pack's axes, its levels of detail, its materials."""
    body = lib.read(mesh)
    out, uvs, slots = [], [], []
    try:
        if not models.skinned(body):
            raise ValueError
        pos, lods, of = models.decode_skinned_slots(body)
        uv = models.texcoords(body)
        each = [(pos, t, of[k] if of is not None else np.zeros(len(t), np.int64)) for k, t in enumerate(lods[:models.LODS])]
    except ValueError:  # a mesh of the levels' kind, which names a stream of its own where a skinned one has weights
        uv = level.texcoords(body)
        each = [level.decode_mesh_slots(body, k) for k in range(min(models.LODS, level.levels(body)))]
    for pos, t, of in each:
        if not len(t):
            continue
        used, inv = np.unique(t, return_inverse=True)
        p = pos[used]
        if not np.isfinite(p).all() or np.abs(p).max() > 20:
            return None
        out.append((models.to_pack(p).astype(np.float32), inv.reshape(-1, 3).astype(np.uint32)))
        slots.append(np.asarray(of, np.int64))
        if uv is not None:
            uvs.append(uv[used])
    if not out:
        return None
    lo, hi = out[0][0].min(0), out[0][0].max(0)
    part = models.Part(mesh, wrapper, out, float(hi[1]), float(hi[1] - lo[1]))
    if uvs:
        part.uvs, part.slots, part.materials = uvs, slots, level.materials_of(lib, mesh, wrapper)
    return part


#: Smaller than this across, a model is an attachment point or a light, not a part to draw.
SMALLEST = 0.012


def drawn(lib: level.Library, material: int) -> bool:
    """Whether a material names a texture of its own (the stand-ins an entity replaces name none)."""
    return lib.kind(material) == level.MATERIAL and bool(level.refs(lib.read(material), lib.ids_of(textures.STUB)))


def parts_of(lib: level.Library, holder: int) -> dict[str, models.Part]:
    """The models of a holder's entity; where that names none itself, those of the entities it names."""
    todo, seen = _refs(lib, holder, ENTITY)[:1] or [holder], set()
    for _ in range(3):
        parts: dict[str, models.Part] = {}
        nxt = []
        for e in todo:
            seen.add(e)
            worn = models.overrides(lib, e, 0)  # the models name stand-in materials, the entity the real ones
            for w in _refs(lib, e, WRAPPER):
                for m in _refs(lib, w, MESH)[:1]:
                    p = _part(lib, w, m)
                    if p is not None and np.ptp(p.lods[0][0], axis=0).max() >= SMALLEST:
                        p.materials = [worn.get(v, v) for v in p.materials]
                        parts.setdefault(f"part{len(parts)}", p)
            nxt += [v for v in _refs(lib, e, ENTITY) if v not in seen]
        if parts or not nxt:
            real = {k: p for k, p in parts.items() if any(drawn(lib, v) for v in p.materials)}
            return real or parts  # next to real ones, a model all in stand-ins is a helper (a rope, a beam)
        todo = nxt[:4]
    return {}


def look_of(lib: level.Library, rid: int) -> tuple[int, str] | None:
    """(holder, `world` or `hand`) of the look to draw a thing with."""
    for link in _refs(lib, rid, models.LINK):
        hs = looks(lib.read(link))
        for k, h in enumerate(hs):
            if h and lib.kind(h) == HOLDER:
                return h, "world" if k == 0 else "hand"
    return None


def icon(paint: models.Painter, stub: int, path: Path) -> bool:
    """A menu picture (named by its texture stub) as WebP, no wider than `ICON_SIZE`."""
    from PIL import Image

    lib = paint.lib
    d = textures.stub_target(lib.read(stub))
    if lib.kind(d) != textures.DESCRIPTOR:
        raise textures.TextureError(f"{stub:x}: names no texture")
    px = textures.colour_map(textures.describe(d, lib.read(d), paint._known), paint.banks, ICON_SIZE, True)
    im = Image.fromarray(np.asarray(px))
    if max(im.size) > ICON_SIZE:
        k = ICON_SIZE / max(im.size)
        im = textures.resize_bands(im, (max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "WEBP", quality=90, method=6)
    return True


def _role_name(item: str, role: str) -> str:
    return f"{item} ({role})"


def build(cache: Path, out: Path, build_id: str = "", banks: textures.Banks | None = None, why: str = "",
          operators_pack: Path | None = None) -> dict:
    lib = level.Library(cache, kinds=KINDS)
    defs = definitions(lib)
    paint = models.Painter(lib, banks, why)
    out.mkdir(parents=True, exist_ok=True)
    units: dict[str, dict] = {}
    failed: dict[str, str] = {}
    pack: dict = {"format": "3dheat-model-pack", "version": 1, "game": "r6siege", "gameBuild": build_id,
                  "source": f"heat3d-r6-maps {__version__}", "units": units}
    old: dict = {}
    if operators_pack:
        old = json.loads((operators_pack / "model-pack.json").read_text(encoding="utf-8"))
        for k, u in old["units"].items():
            for f in (u["file"], u.get("clips", {}).get("file")):
                if f and operators_pack.resolve() != out.resolve():
                    shutil.copy2(operators_pack / f, out / f)
            units[k] = u
        failed.update(old.get("failed", {}))

    # One look per item: the one most of its records name (the others are liveries of special modes).
    votes: dict[str, Counter] = {}
    for rid, (name, _op, _icon) in defs.items():
        lk = look_of(lib, rid)
        if lk:
            votes.setdefault(name, Counter())[lk] += 1
    todo = {name: ([lk for lk, _ in sorted(c.items(), key=lambda kv: (kv[0][1] != "world", -kv[1], kv[0][0]))], "")
            for name, c in votes.items()}
    for t, (item, _op, role) in SPAWNS.items():
        if role in ("cloud", "fire", "swarm") or lib.kind(t) is None:
            continue
        lk = look_of(lib, t)
        if lk:
            todo.setdefault(_role_name(item, role), ([], role))[0].append(lk)
    for name, (choices, role) in sorted(todo.items()):
        key = models.slug(name)
        try:
            for holder, where in choices:
                parts = parts_of(lib, holder)
                if parts:
                    break
            else:
                failed[key] = "no model found"
                continue
            look = models.Look(name, [holder], parts)
            u = models.write_glb(look, out / f"{key}.glb", build_id, paint)
        except (ValueError, KeyError, struct.error, IndexError) as e:
            failed[key] = f"{type(e).__name__}: {e}"
            continue
        u.pop("rig", None)
        u.update({"kind": "gadget", "domain": "object", "type": "gadget", "look": where, "holder": f"{holder:x}"})
        if role:
            u["role"], u["of"] = role, models.slug(name.rsplit(" (", 1)[0])
        units[key] = u
        print(f"  {name}: {len(parts)} parts, {u['tris'][0]} triangles, {u['textured']} colour maps, "
              f"{u['length']} x {u['width']} x {u['height']} m ({where})", flush=True)

    icons: dict[str, str] = {}
    kinds: dict[str, str] = {}
    if banks is not None:
        for name, stub in {d[0]: d[2] for d in defs.values()}.items():
            key = models.slug(name)
            try:
                icon(paint, stub, out / "icons" / f"{key}.webp")
                icons[key], kinds[key] = f"icons/{key}.webp", "ability"
            except (textures.TextureError, ValueError, KeyError, OSError, struct.error) as e:
                failed[f"icon {key}"] = f"{type(e).__name__}: {e}"
    pack["icons"], pack["iconKinds"] = icons, kinds
    before = old.get("textures", {})  # the operators' own count and failures stay said
    pack["textures"] = {"read": before.get("read", 0) + len([v for v in paint._images.values() if v]),
                        "failed": {**before.get("failed", {}), **paint.failed}} if banks else {"read": 0, "why": paint.reason}
    if "noClips" in old:
        pack["noClips"] = old["noClips"]
    if failed:
        pack["failed"] = failed
    (out / "model-pack.json").write_text(json.dumps(pack, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "gadgets.json").write_text(json.dumps(
        {"things": things_table(defs, models.operators(lib)), "explosions": explosions(lib, defs)}, indent=1, ensure_ascii=False), encoding="utf-8")
    return pack


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="heat3d-r6-maps gadgets", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", required=True, help="the folder `unpack` or `map` unpacked the archives into")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pack", help="an operators' pack (`models`) to put in with the gadgets")
    ap.add_argument("--build", default="", help="the game's build, written into the pack")
    ap.add_argument("--game", help="your Rainbow Six Siege installation's folder, for the colour maps and icons "
                                   "(or set HEAT3D_R6_GAME)")
    ap.add_argument("--oodle", help="path of an oo2core_9_win64.dll from software you have installed "
                                    "(or set HEAT3D_OODLE); needed to read the texture banks")
    ap.add_argument("--names", action="store_true",
                    help="also keep the table of item records on this PC, where heat3d-r6-replay names gadgets by it")
    args = ap.parse_args(argv)
    t0 = time.time()
    banks, why = models.open_banks(args.game, args.oodle, Path(args.cache))
    if banks is None:
        print(f"gadgets without colour maps and icons: {why}", flush=True)
    try:
        pack = build(Path(args.cache), Path(args.out), args.build, banks, why, Path(args.pack) if args.pack else None)
    finally:
        if banks is not None:
            banks.close()
    if args.names:
        table = json.loads((Path(args.out) / "gadgets.json").read_text(encoding="utf-8"))["things"]
        table_path().parent.mkdir(parents=True, exist_ok=True)
        table_path().write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
        print(f"{len(table['types'])} item records kept in {table_path()}", flush=True)
    n = sum(u["kind"] == "gadget" for u in pack["units"].values())
    print(f"{n} gadgets written, {len(pack['icons'])} icons, {len(pack.get('failed', {}))} failed, "
          f"{time.time() - t0:.0f} s", flush=True)
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
