"""
heat3d-r6-maps models: each operator's look (body, head, headgear) from your
own installation, as a 3DHeat model pack, for interoperability and personal
analysis.

    heat3d-r6-maps models --cache <unpacked folder> --out <folder> [OPERATOR...]

Reads the archives as `unpack` (or `map`) left them in the cache folder: the
shared archives (`datapc64`, `ondemand*`) and the mesh banks. Writes
`model-pack.json` and one `<operator>.glb` per operator, ids the operator's
name in lower case (`ash`, `capitao`, ...), `domain: person`,
`kind: operator`.

What the archives hold, worked out here from the installed game's files:

    operator      kind 11a20649 (the replays' operator ids are these records'
                  ids); its ability record (kind d0ec9ccc) carries its working
                  name ("!!THERMITE")
    uniform       kind 03590dc3, headgear kind 9095abae: a look an operator can
                  wear; each names its operator record and, through a link
                  (7fe5f877) and prefabs (590e73fb), the skinned models
                  (wrappers, kind 7dfeb735) it is made of
    wrapper       a skinned model: bone records `dc 1a 32 f8, hash:u32,
                  4x4 matrix` (the inverse bind pose, row-vector form), then
                  the mesh and its materials by id
    skinned mesh  kind abeb2dfb with a skin stream (header word 11 non-zero):
                  positions float32 x, y, z first, one after the other, then
                  the other vertex streams; triangles u16 after the vertex
                  bytes, the levels of detail one after the other (each starts
                  again at the first vertices)

The look written is each operator's default: the body most of the operator's
uniforms use, the head and headgear most of the headgear records use. The
models are in the game's bind pose (an A-pose: arms out and down, about 45
degrees); `rig.pose` says so, with the joints from the body's own bones.

All of this was worked out here from the installed game's files; no other
reader's code is used. The models stay on your machine for your own analysis:
do not share or redistribute them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import __version__
from . import glb, level

OPERATOR, ABILITY = 0x11A20649, 0xD0EC9CCC
UNIFORM, HEADGEAR = 0x03590DC3, 0x9095ABAE
LINK, PREFAB = 0x7FE5F877, 0x590E73FB
WRAPPER, MESH = level.WRAPPER, level.MESH
#: Kinds walked from a uniform or headgear record to its models.
WALK = (LINK, PREFAB, WRAPPER)
KINDS = (OPERATOR, ABILITY, UNIFORM, HEADGEAR, LINK, PREFAB, WRAPPER, MESH)
NAME = re.compile(rb"\x4d\xce\xc9\x5f(.{4})", re.S)
BONE = bytes.fromhex("dc1a32f8")
#: Working names -> public names (as the catalogue has them).
PUBLIC = {"PANACHE": "Sens", "HEIST": "Denari", "FIREWORKS": "Noor", "DIAMOND": "Solid Snake", "NOKK": "Nøkk",
          "CAPITAO": "Capitão", "JAGER": "Jäger", "TUBARAO": "Tubarão", "IQ": "IQ"}
#: Levels of detail written (the pack's lod0..lod2).
LODS = 3


@dataclass
class Part:
    mesh: int
    wrapper: int
    lods: list[tuple[np.ndarray, np.ndarray]]  # per level of detail: positions (pack frame), triangles
    top: float  # highest point, metres
    height: float


@dataclass
class Look:
    name: str
    records: list[int]
    parts: dict[str, Part] = field(default_factory=dict)
    bones: list[tuple[int, np.ndarray]] = field(default_factory=list)  # (hash, place in the game frame)
    head: np.ndarray | None = None  # the head model's centre, game frame


def names(body: bytes) -> list[str]:
    out = []
    for m in NAME.finditer(body):
        n = struct.unpack("<I", m.group(1))[0]
        s = body[m.end():m.end() + n]
        if 0 < n < 256 and len(s) == n and all(32 <= c < 127 for c in s):
            out.append(s.decode("ascii"))
    return out


def display(working: str) -> str:
    w = working.strip().lstrip("!$").strip().upper()
    return PUBLIC.get(w) or w.capitalize()


def slug(name: str) -> str:
    import unicodedata

    s = name.replace("ø", "o").replace("Ø", "O").replace("æ", "ae").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _refs(lib: level.Library, rid: int, *kinds: int) -> list[int]:
    body = lib.read(rid)
    _, _, at = level.head(body)
    return [v for _, v in level.refs(body, lib.ids_of(*kinds), at + 12) if v != rid]


def operators(lib: level.Library) -> dict[int, str]:
    """Operator record -> its name (from its ability record's working name; records without one are left out)."""
    out = {}
    for o in lib.ids_of(OPERATOR).tolist():
        ab = _refs(lib, o, ABILITY)
        nm = names(lib.read(ab[0])) if ab else []
        if nm and re.fullmatch(r"!*[A-Z][A-Z ]+", nm[0].strip()):
            out[o] = display(nm[0])
    return out


def looks(lib: level.Library, kind: int, ops: dict[int, str]) -> dict[str, list[int]]:
    """Operator name -> its uniform (or headgear) records."""
    out: dict[str, list[int]] = {}
    opset = np.array(sorted(ops), dtype=np.uint64)
    for r in lib.ids_of(kind).tolist():
        body = lib.read(r)
        _, _, at = level.head(body)
        for _, v in level.refs(body, opset, at + 12):
            out.setdefault(ops[v], []).append(r)
            break
    return out


def models_of(lib: level.Library, record: int, depth: int = 5) -> list[tuple[int, int]]:
    """(wrapper, mesh) of each skinned model a uniform or headgear record reaches."""
    seen, todo, out = {record}, [(record, 0)], []
    while todo:
        r, d = todo.pop(0)
        if lib.kind(r) == WRAPPER:
            out += [(r, m) for m in _refs(lib, r, MESH)]
            continue
        if d >= depth:
            continue
        for v in _refs(lib, r, *WALK):
            if v not in seen:
                seen.add(v)
                todo.append((v, d + 1))
    return out


def skinned(body: bytes) -> bool:
    kind, _, at = level.head(body)
    return kind == MESH and struct.unpack_from("<I", body, at + 12 + 44)[0] != 0


def decode_skinned(body: bytes) -> tuple[np.ndarray, list[np.ndarray]]:
    """(positions [V, 3] in the game frame, triangles of each level of detail)."""
    _, _, at = level.head(body)
    w = struct.unpack_from("<24I", body, at + 12)
    stride, vbytes, ibytes = w[7], w[8], w[9]
    if not stride or vbytes % stride:
        raise ValueError("skinned mesh with an unexpected vertex layout")
    n = vbytes // stride
    buf = at + 108
    pos = np.frombuffer(body, "<f4", count=n * 3, offset=buf).reshape(n, 3).astype(np.float64)
    idx = np.frombuffer(body, "<u2", count=ibytes // 2, offset=buf + vbytes)
    tris = idx[: len(idx) // 3 * 3].reshape(-1, 3).astype(np.int64)
    if not np.isfinite(pos).all() or (len(tris) and tris.max() >= n):
        raise ValueError("skinned mesh does not decode")
    return pos, split_lods(tris)


def split_lods(tris: np.ndarray) -> list[np.ndarray]:
    """
    The levels of detail. Each level runs through the vertices submesh by
    submesh, each submesh over its own range of vertices, ranges rising; the
    next level starts again among the first submesh's vertices. A mesh whose
    triangles never start again is one level.
    """
    if not len(tris):
        return []
    lo, hi = tris.min(1), tris.max(1)
    segs, s, smin, smax = [], 0, int(lo[0]), int(hi[0])
    for k in range(1, len(tris)):
        if lo[k] > smax + 1 or hi[k] < smin - 1:
            segs.append((s, smin))
            s, smin, smax = k, int(lo[k]), int(hi[k])
        else:
            smin, smax = min(smin, int(lo[k])), max(smax, int(hi[k]))
    segs.append((s, smin))
    first_max = int(hi[: segs[1][0]].max()) if len(segs) > 1 else int(hi.max())
    starts = [0] + [segs[j][0] for j in range(1, len(segs)) if segs[j][1] <= first_max < segs[j - 1][1]]
    starts.append(len(tris))
    return [tris[a:b] for a, b in zip(starts, starts[1:])]


def bones(body: bytes) -> list[tuple[int, np.ndarray]]:
    """A wrapper's bones: (name hash, place in the game frame) from each inverse bind matrix."""
    out = []
    p = body.find(BONE)
    while p != -1 and p + 72 <= len(body):
        m = np.array(struct.unpack_from("<16f", body, p + 8), dtype=np.float64).reshape(4, 4)
        if np.isfinite(m).all() and abs(m[3, 3] - 1) < 1e-3 and np.abs(m[:3, 3]).max() < 1e-3:
            try:
                out.append((struct.unpack_from("<I", body, p + 4)[0], np.linalg.inv(m)[3, :3]))
            except np.linalg.LinAlgError:
                pass
        p = body.find(BONE, p + 4)
    return out


def to_pack(p: np.ndarray) -> np.ndarray:
    """Game frame (x right, y forward, z up) -> the pack's (x forward, y up, z right): a rotation, winding kept."""
    return np.stack([p[..., 1], p[..., 2], p[..., 0]], axis=-1)


#: The joints the viewer animates, by the bone's name hash: the operators share one skeleton (the
#: names are hashes; which is which was read from the bind pose). Left is the character's left (-x
#: in the game frame).
JOINTS = {
    "pelvis": (0xDED10611,), "spine": (0x1630ABF4,), "neck": (0xD27C95DF,),
    "hip_l": (0xCEFA24D8, 0xFEDFE094), "hip_r": (0xDC54D032, 0xCC559E90),
    "knee_l": (0x7F9D9777, 0x060DF401), "knee_r": (0x78C2D910, 0x863D09FC),
    "ankle_l": (0x58988870,), "ankle_r": (0x9B14362C,),
    "shoulder_l": (0x78819F37, 0xEB830ADA), "shoulder_r": (0x384C3AA5, 0x6BB3F727),
    "elbow_l": (0x89B93A80, 0x38E4FAFF), "elbow_r": (0x7257A1AA, 0xEB35514A),
    "wrist_l": (0xB675F36C,), "wrist_r": (0x75F94D30,),
}
#: The collarbones: the neck sits between them when a body does not name its neck bone.
CLAVICLES = (0x2D4660A8, 0xF60647E5)


def rig_points(bs: list[tuple[int, np.ndarray]], head: np.ndarray | None = None) -> dict[str, list[float]]:
    """The rig's points (pack frame) from the body's bind-pose bones; `head` is the head model's centre."""
    at = dict(bs)
    pts: dict[str, np.ndarray] = {}
    for name, hashes in JOINTS.items():
        for h in hashes:
            if h in at:
                pts[name] = at[h]
                break
    if "neck" not in pts and all(h in at for h in CLAVICLES):
        pts["neck"] = (at[CLAVICLES[0]] + at[CLAVICLES[1]]) / 2
    if head is not None:
        pts["head"] = head
    return {k: [round(float(v), 4) for v in to_pack(np.asarray(p))] for k, p in pts.items()}


def _most(counts: Counter) -> int | None:
    return counts.most_common(1)[0][0] if counts else None


def default_look(lib: level.Library, name: str, uniforms: list[int], headgear: list[int],
                 cache: dict[int, tuple[float, float] | None] | None = None) -> Look:
    """The body most uniforms use; the head and headgear most headgear records use."""
    look = Look(name, sorted(uniforms) + sorted(headgear))
    cache = {} if cache is None else cache

    def size(mesh: int) -> tuple[float, float] | None:
        if mesh not in cache:
            body = lib.read(mesh)
            if not skinned(body):
                cache[mesh] = None
            else:
                try:
                    pos, _ = decode_skinned(body)
                    up = _up(pos)
                    cache[mesh] = (float(up.max()), float(up.max() - up.min()))
                except ValueError:
                    cache[mesh] = None
        return cache[mesh]

    bodies, heads, gear = Counter(), Counter(), Counter()
    wrapper_of: dict[int, int] = {}
    for r in uniforms:
        for wr, m in models_of(lib, r):
            s = size(m)
            if s and s[1] > 1.2:
                bodies[m] += 1
                wrapper_of[m] = wr
    for r in headgear:
        for wr, m in models_of(lib, r):
            s = size(m)
            if not s or s[0] < 1.4 or s[1] > 0.7:
                continue  # not on the head (a detached piece at the origin) or not head-sized
            # The head reaches down to the chin and neck; headgear sits above it and is at least 15 cm high
            # (the small earpiece every operator wears is left out).
            if s[0] - s[1] < 1.5:
                heads[m] += 1
            elif s[1] >= 0.15:
                gear[m] += 1
            else:
                continue
            wrapper_of[m] = wr
    pick = {"body": _most(bodies), "head": _most(heads), "headgear": _most(gear)}
    for part, m in pick.items():
        if m is None:
            continue
        pos, lods = decode_skinned(lib.read(m))
        pos = _z_up(pos)
        out = []
        for t in lods[:LODS]:
            used = np.unique(t)
            remap = np.full(len(pos), -1, dtype=np.int64)
            remap[used] = np.arange(len(used))
            out.append((to_pack(pos[used]).astype(np.float32), remap[t].astype(np.uint32)))
        look.parts[part] = Part(m, wrapper_of[m], out, float(pos[:, 2].max()), float(np.ptp(pos[:, 2])))
        if part == "head" or (part == "headgear" and look.head is None):
            look.head = (pos.min(0) + pos.max(0)) / 2
        if part == "body":
            look.bones = bones(lib.read(wrapper_of[m]))
    return look


def _y_up(pos: np.ndarray) -> bool:
    """A few models (headgear, faces) are stored with y up instead of z."""
    return bool(len(pos)) and pos[:, 1].max() > 1.0 > pos[:, 2].max()


def _up(pos: np.ndarray) -> np.ndarray:
    return pos[:, 1] if _y_up(pos) else pos[:, 2]


def _z_up(pos: np.ndarray) -> np.ndarray:
    """Into the game frame (x right, y forward, z up)."""
    return np.stack([pos[:, 0], -pos[:, 2], pos[:, 1]], axis=1) if _y_up(pos) else pos


def write_glb(look: Look, path: Path, build: str) -> dict:
    w = glb.Writer()
    lod_nodes, tris = [], []
    for k in range(LODS):
        children, count = [], 0
        for part, p in look.parts.items():
            pos, t = p.lods[min(k, len(p.lods) - 1)]
            m = w.mesh(part, w.positions(pos), t)
            children.append(w.node(part, m))
            count += len(t)
        src = f"lod{min(k, max(len(p.lods) for p in look.parts.values()) - 1)}"
        lod_nodes.append(w.node(f"lod{k}", None, extras={"triangles": count, "sourceLod": src, "simplified": False},
                                children=children))
        tris.append(count)
    allp = np.concatenate([p.lods[0][0] for p in look.parts.values()])
    lo, hi = allp.min(0), allp.max(0)
    key = slug(look.name)
    unit = {
        "unit": key, "kind": "operator", "domain": "person", "key": key, "anchor": "ground", "name": look.name,
        "displayName": look.name, "box": [round(float(v), 4) for v in (*lo, *hi)],
        "length": round(float(hi[0] - lo[0]), 3), "width": round(float(hi[2] - lo[2]), 3),
        "height": round(float(hi[1] - lo[1]), 3), "parts": list(look.parts), "tris": tris,
        "lodSources": [w.nodes[n]["extras"]["sourceLod"] for n in lod_nodes],
        "simplified": [False] * LODS, "pivots": {},
    }
    rig = {"format": 1, "pose": "apose", "armed": False}
    points = rig_points(look.bones, look.head)
    if points:
        rig["points"] = points
    unit["rig"] = rig
    root = w.node("unit", None, extras=unit, children=lod_nodes)
    w.write(path, roots=[root], extras={"game": "r6siege", "gameBuild": build, "unit": key, "scale": 1, "version": 1})
    data = path.read_bytes()
    unit.update({"file": path.name, "sha256": hashlib.sha256(data).hexdigest(),
                 "fingerprint": hashlib.sha256(json.dumps(
                     {k: unit[k] for k in ("box", "tris", "parts")}, sort_keys=True).encode()).hexdigest()[:16],
                 "aliases": [], "names": [look.name], "model": ",".join(f"{p.mesh:x}" for p in look.parts.values()),
                 "gameBuild": build, "source": f"heat3d-r6-maps {__version__}", "type": "operator"})
    return unit


def build(cache: Path, out: Path, only: list[str] | None = None, build_id: str = "") -> dict:
    lib = level.Library(cache, kinds=KINDS)
    ops = operators(lib)
    uni = looks(lib, UNIFORM, ops)
    hg = looks(lib, HEADGEAR, ops)
    out.mkdir(parents=True, exist_ok=True)
    units: dict[str, dict] = {}
    failed: dict[str, str] = {}
    want = {slug(x) for x in only} if only else None
    sizes: dict[int, tuple[float, float] | None] = {}
    for name in sorted(set(uni) | set(hg)):
        key = slug(name)
        if want is not None and key not in want:
            continue
        try:
            look = default_look(lib, name, uni.get(name, []), hg.get(name, []), sizes)
            if "body" not in look.parts:
                failed[key] = "no body found"
                continue
            units[key] = write_glb(look, out / f"{key}.glb", build_id)
            print(f"  {name}: {', '.join(look.parts)}; {units[key]['tris'][0]} triangles, "
                  f"{len(units[key]['rig'].get('points', {}))} joints", flush=True)
        except (ValueError, KeyError, struct.error) as e:
            failed[key] = f"{type(e).__name__}: {e}"
    pack = {"format": "3dheat-model-pack", "version": 1, "game": "r6siege", "gameBuild": build_id,
            "source": f"heat3d-r6-maps {__version__}", "units": units}
    if failed:
        pack["failed"] = failed
    (out / "model-pack.json").write_text(json.dumps(pack, indent=1, ensure_ascii=False), encoding="utf-8")
    return pack


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="heat3d-r6-maps models", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("operators", nargs="*", help="only these operators (default: all)")
    ap.add_argument("--cache", required=True, help="the folder `unpack` or `map` unpacked the archives into")
    ap.add_argument("--out", required=True)
    ap.add_argument("--build", default="", help="the game's build, written into the pack")
    args = ap.parse_args(argv)
    t0 = time.time()
    pack = build(Path(args.cache), Path(args.out), args.operators or None, args.build)
    print(f"{len(pack['units'])} operators written, {len(pack.get('failed', {}))} failed, "
          f"{time.time() - t0:.0f} s", flush=True)
    return 0 if pack["units"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
