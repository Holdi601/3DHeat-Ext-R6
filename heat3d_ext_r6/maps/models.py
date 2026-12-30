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

    operator      kind 11a20649; its ability record (kind d0ec9ccc) holds
                  the replays' id of the operator (u64) and, for most, its
                  working name ("!!THERMITE")
    uniform       kind 03590dc3, headgear kind 9095abae: a look an operator can
                  wear; each names its operator record and, through a link
                  (7fe5f877) and prefabs (590e73fb), the skinned models
                  (wrappers, kind 7dfeb735) it is made of
    wrapper       a skinned model: bone records `dc 1a 32 f8, hash:u32,
                  4x4 matrix` (the inverse bind pose, row-vector form), then
                  the mesh and its materials by id
    skinned mesh  kind abeb2dfb with a skin stream (header word 10 or 11
                  non-zero):
                  positions float32 x, y, z first, one after the other, then
                  the other vertex streams; triangles u16 after the vertex
                  bytes, the levels of detail one after the other (each starts
                  again at the first vertices)

The look written is each operator's default: the body most of the operator's
uniforms use, the head and headgear most of the headgear records use, each
drawn with the materials of the first record (in the operator's own order) that
wears it, its colour maps read from the installation's texture banks
(`textures.py`) and dyed as the game dyes them. The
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

from .. import __version__, game
from . import glb, level, textures

OPERATOR, ABILITY = 0x11A20649, 0xD0EC9CCC
UNIFORM, HEADGEAR = 0x03590DC3, 0x9095ABAE
LINK, PREFAB = 0x7FE5F877, 0x590E73FB
WRAPPER, MESH = level.WRAPPER, level.MESH
#: Kinds walked from a uniform or headgear record to its models.
WALK = (LINK, PREFAB, WRAPPER)
KINDS = (OPERATOR, ABILITY, UNIFORM, HEADGEAR, LINK, PREFAB, WRAPPER, MESH,
         level.MATERIAL, level.SHADER, textures.STUB, textures.DESCRIPTOR)
#: In a prefab: a material a look draws in place of a model's own, `ac 6c f8 73, model's:u64, look's:u64`.
OVERRIDE = bytes.fromhex("ac6cf873")
#: Triangles per cluster in a skinned mesh's index buffer (its submesh table counts clusters).
CLUSTER = 64
#: Widest colour map written (pixels); the models are seen small.
TEXTURE_SIZE = 512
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
    slots: list[np.ndarray] | None = None  # per level of detail: each triangle's material slot
    uvs: list[np.ndarray] | None = None  # per level of detail: each vertex's texture coordinates
    materials: list[int] = field(default_factory=list)  # per slot: the material the look draws it with
    skin: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)  # per level: each vertex's 4 bones, weights
    bones: list[tuple[int, np.ndarray]] = field(default_factory=list)  # what the skin's numbers are (`bones`)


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


#: The replays' operator ids as they stand in the ability records (u64, little-endian) -> the replays' names.
_REPLAY_IDS = {struct.pack("<Q", i): n for i, n in game.OPERATORS.items()}


def replay_name(ability: bytes) -> str | None:
    """The replays' name of the operator whose ability record this is: the one replay operator id it holds."""
    found = {n for p, n in _REPLAY_IDS.items() if p in ability}
    return found.pop() if len(found) == 1 else None


def operators(lib: level.Library) -> dict[int, str]:
    """
    Operator record -> its name: the replays' name for the operator id its ability record holds, so that a
    replay's operator finds its model; else the ability record's working name. Records with neither are left out
    (Thorn's ability record names no working name, only its id).
    """
    out = {}
    for o in lib.ids_of(OPERATOR).tolist():
        ab = _refs(lib, o, ABILITY)
        body = lib.read(ab[0]) if ab else b""
        nm = names(body)
        by_id = replay_name(body)
        if by_id:
            out[o] = by_id
        elif nm and re.fullmatch(r"!*[A-Z][A-Z ]+", nm[0].strip()):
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
    """A skinned mesh: it names a stream of bone weights (word 10) or the stream after it (word 11); some bodies
    (Skopos' shells) carry the weights only."""
    kind, _, at = level.head(body)
    w10, w11 = struct.unpack_from("<2I", body, at + 12 + 40)
    return kind == MESH and (w10 != 0 or w11 != 0)


def decode_skinned(body: bytes) -> tuple[np.ndarray, list[np.ndarray]]:
    """(positions [V, 3] in the game frame, triangles of each level of detail)."""
    pos, lods, _ = decode_skinned_slots(body)
    return pos, lods


def _layout(body: bytes) -> tuple[int, int, int, int, int, int]:
    """(vertex bytes' start, vertices, stride, vertex bytes, index bytes, material slots) of a skinned mesh."""
    _, _, at = level.head(body)
    w = struct.unpack_from("<24I", body, at + 12)
    stride, vbytes, ibytes = w[7], w[8], w[9]
    if not stride or vbytes % stride:
        raise ValueError("skinned mesh with an unexpected vertex layout")
    return at + 108, vbytes // stride, stride, vbytes, ibytes, w[19]


def decode_skinned_slots(body: bytes) -> tuple[np.ndarray, list[np.ndarray], list[np.ndarray] | None]:
    """
    (positions [V, 3] in the game frame, triangles of each level of detail, each triangle's material slot per
    level or None). With the mesh's submesh table (`submeshes`) the levels and slots are the table's, the padding
    triangles left out; without one the levels are guessed (`split_lods`) and the slots unknown.
    """
    buf, n, _stride, vbytes, ibytes, _ = _layout(body)
    with np.errstate(invalid="ignore", over="ignore"):  # a mesh that is no skinned body may hold anything here
        pos = np.frombuffer(body, "<f4", count=n * 3, offset=buf).reshape(n, 3).astype(np.float64)
    idx = np.frombuffer(body, "<u2", count=ibytes // 2, offset=buf + vbytes)
    tris = idx[: len(idx) // 3 * 3].reshape(-1, 3).astype(np.int64)
    if not np.isfinite(pos).all() or (len(tris) and tris.max() >= n):
        raise ValueError("skinned mesh does not decode")
    table = submeshes(body)
    if table is not None and any(c and int(tris[a:a + c].max()) + base >= n for lv in table for a, c, _, base in lv):
        raise ValueError("skinned mesh does not decode")
    if table is None:
        return pos, split_lods(tris), None
    lods, slots = [], []
    for level_ in table:
        t = np.concatenate([tris[a:a + c] + base for a, c, _, base in level_])
        s = np.concatenate([np.full(c, k, dtype=np.int64) for _, c, k, _ in level_])
        keep = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
        lods.append(t[keep])
        slots.append(s[keep])
    return pos, lods, slots


def submeshes(body: bytes) -> list[list[tuple[int, int, int, int]]] | None:
    """
    A skinned mesh's submesh table: per level of detail its submeshes as (first triangle, triangles, material
    slot, first vertex). The table stands after the index bytes: per level and slot nine u32s, `(_, first vertex,
    vertices, first cluster, clusters, slot, the level's triangles, 0, 0)`, the clusters (`CLUSTER` triangles
    each, the last of a submesh padded) running on from 0 to the end of the index bytes; a slot a level leaves
    out has none. Most meshes share one vertex range (first vertex 0); a mesh with more vertices than its 16-bit
    indices reach (Skopos' shells) gives each slot its own range, its indices counted from the range's first
    vertex, and leaves the level's triangles 0. None where no such table is found.
    """
    buf, n, _stride, vbytes, ibytes, nslots = _layout(body)
    total = ibytes // 6
    if total % CLUSTER or not nslots:
        return None
    clusters = total // CLUSTER
    start = buf + vbytes + ibytes
    for align in range(4):
        m = (len(body) - start - align) // 4
        if m < 9:
            continue
        u = np.frombuffer(body, "<u4", count=m, offset=start + align)
        # A first record: (_, 0, vertices, 0, clusters, slot, _, 0, 0).
        cand = np.nonzero((u[1:m - 7] == 0) & (u[3:m - 5] == 0) & (u[5:m - 3] < nslots) & (u[7:m - 1] == 0)
                          & (u[8:m] == 0) & (u[2:m - 6] > 0) & (u[2:m - 6] <= n) & (u[4:m - 4] > 0))[0]
        for c in cand.tolist():
            table = _read_table(u, c, n, clusters, nslots)
            if table:
                return table
    return None


def _read_table(u: np.ndarray, at: int, n: int, clusters: int,
                nslots: int) -> list[list[tuple[int, int, int, int]]] | None:
    levels: list[list[tuple[int, int, int, int]]] = []
    nxt, seen, prev_total = 0, set(), None
    while nxt < clusters:
        if at + 9 > len(u):
            return None
        r = u[at:at + 9].tolist()
        if r[7] or r[8] or r[3] != nxt or r[5] >= nslots or not 0 < r[2] <= n or r[1] + r[2] > n:
            return None
        # A level's submeshes share its triangle count and each slot once (in any order).
        if prev_total is None or r[5] in seen or r[6] != prev_total:
            levels.append([])
            seen = set()
        seen.add(r[5])
        if r[4]:  # a slot a level leaves out has no clusters
            levels[-1].append((r[3] * CLUSTER, r[4] * CLUSTER, r[5], r[1]))
        nxt, prev_total = r[3] + r[4], r[6]
        at += 9
    return levels if nxt == clusters else None


def texcoords(body: bytes) -> np.ndarray | None:
    """
    Each vertex's texture coordinates: after the positions three streams of four bytes a vertex, then the
    coordinates, two half floats a vertex. None where they are not plausible coordinates (a tiled wire runs to 300;
    single vertices of a few models hold far values, those are put at 0).
    """
    buf, n, stride, vbytes, _, _ = _layout(body)
    if stride < 28 or n * 28 > vbytes:
        return None
    uv = np.frombuffer(body, "<f2", count=n * 2, offset=buf + n * 24).reshape(n, 2).astype(np.float32)
    if not np.isfinite(uv).all():
        return None
    far = np.abs(uv).max(1) > 1024
    if far.mean() > 0.01:
        return None
    if far.any():
        uv[far] = 0
    return uv


def weights(body: bytes) -> tuple[np.ndarray, np.ndarray] | None:
    """
    Each vertex's four bones (numbers in its wrapper's list, `bones`) and their weights (0-255, together about 255):
    the streams after the texture coordinates. A few faces hold eight, heaviest first: the first four, raised to the
    same sum. None for another vertex layout.
    """
    buf, n, stride, vbytes, _, _ = _layout(body)
    if stride not in (36, 44) or n * stride > vbytes or not n:
        return None
    each = (stride - 28) // 2
    # Streams of four: the bones' first (and second) four of every vertex, then the weights'.
    four = [np.frombuffer(body, np.uint8, n * 4, buf + n * o).reshape(n, 4) for o in range(28, stride, 4)]
    joints, share = np.hstack(four[:each // 4]), np.hstack(four[each // 4:])
    total = share.sum(1, dtype=np.int64)
    if total.min() < 240 or total.max() > 256:
        return None
    if each > 4:
        joints, share = joints[:, :4], share[:, :4].astype(np.int64)
        share = share * 255 // np.maximum(share.sum(1, keepdims=True), 1)
        share[:, 0] += 255 - share.sum(1)
        share = share.astype(np.uint8)
    return joints, share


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


def overrides(lib: level.Library, record: int, depth: int = 5) -> dict[int, int]:
    """The materials a uniform or headgear record draws in place of its models' own (`OVERRIDE`)."""
    mats = set(lib.ids_of(level.MATERIAL).tolist())
    out: dict[int, int] = {}
    seen, todo = {record}, [(record, 0)]
    while todo:
        r, d = todo.pop(0)
        if lib.kind(r) == WRAPPER:
            continue
        body = lib.read(r)
        p = body.find(OVERRIDE)
        while p != -1 and p + 20 <= len(body):
            own, drawn = struct.unpack_from("<QQ", body, p + 4)
            if own in mats and drawn in mats:
                out.setdefault(own, drawn)
            p = body.find(OVERRIDE, p + 4)
        if d < depth:
            for v in _refs(lib, r, LINK, PREFAB):
                if v not in seen:
                    seen.add(v)
                    todo.append((v, d + 1))
    return out


def ranks(lib: level.Library, operator: int) -> dict[int, int]:
    """Uniform and headgear records by their place in the operator's record (its first is its default look)."""
    body = lib.read(operator)
    _, _, at = level.head(body)
    out: dict[int, int] = {}
    for k, (_, v) in enumerate(level.refs(body, lib.ids_of(UNIFORM, HEADGEAR), at + 12)):
        out.setdefault(v, k)
    return out


def default_look(lib: level.Library, name: str, uniforms: list[int], headgear: list[int],
                 cache: dict[int, tuple[float, float] | None] | None = None,
                 order: dict[int, int] | None = None) -> Look:
    """
    The body most uniforms use; the head and headgear most headgear records use. Each part is drawn with the
    materials of the first record (in the operator's own order, `order`) that wears it.
    """
    look = Look(name, sorted(uniforms) + sorted(headgear))
    cache = {} if cache is None else cache
    order = order or {}
    worn: dict[int, list[int]] = {}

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
                worn.setdefault(m, []).append(r)
    for r in headgear:
        for wr, m in models_of(lib, r):
            worn.setdefault(m, []).append(r)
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
        body = lib.read(m)
        pos, lods, slots = decode_skinned_slots(body)
        uv = texcoords(body)
        pos = _z_up(pos)
        out, uvs, skin = [], [], []
        hung = weights(body)
        names_ = bones(lib.read(wrapper_of[m]))
        if hung is not None and (not names_ or hung[0][hung[1] > 0].max() >= len(names_)):
            hung = None
        for t in lods[:LODS]:
            used = np.unique(t)
            remap = np.full(len(pos), -1, dtype=np.int64)
            remap[used] = np.arange(len(used))
            out.append((to_pack(pos[used]).astype(np.float32), remap[t].astype(np.uint32)))
            if uv is not None:
                uvs.append(uv[used])
            if hung is not None:
                skin.append((hung[0][used], hung[1][used]))
        p = Part(m, wrapper_of[m], out, float(pos[:, 2].max()), float(np.ptp(pos[:, 2])))
        p.skin, p.bones = skin, names_
        if slots is not None and uv is not None:
            own = level.materials_of(lib, m, wrapper_of[m])
            wearer = min(worn.get(m, []), key=lambda r: (order.get(r, 1 << 30), r), default=None)
            swap = overrides(lib, wearer) if wearer is not None else {}
            p.slots, p.uvs, p.materials = slots[:LODS], uvs, [swap.get(x, x) for x in own]
        look.parts[part] = p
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


#: A material's three dyes: float4 parameters `hash:u32, 0:u32, 00 00 0d 00, 0:u32, r, g, b, a` (the type byte
#: 0x0d: a colour), by the hashes of their names; 0.5 leaves the colour map as it is.
DYES = (0xB89D11A6, 0xDA050C32, 0x5A5F42A7)
_COLOUR_PARAM = bytes.fromhex("00000d0000000000")


def dyes(body: bytes) -> list[np.ndarray | None]:
    """A material's three dye colours (RGB), None where it names one not."""
    out: list[np.ndarray | None] = []
    for h in DYES:
        i = body.find(struct.pack("<I", h))
        while i != -1 and body[i + 8:i + 16] != _COLOUR_PARAM:
            i = body.find(struct.pack("<I", h), i + 1)
        if i == -1 or i + 32 > len(body):
            out.append(None)
            continue
        c = np.array(struct.unpack_from("<3f", body, i + 16), dtype=np.float64)
        out.append(c if np.isfinite(c).all() and (c >= 0).all() and (c <= 4).all() else None)
    return out


def dyed(rgba: np.ndarray, colours: list[np.ndarray | None], mask: np.ndarray | None) -> np.ndarray:
    """
    The colour map as a look wears it: where a dye goes, the map times twice the dye (0.5 changes nothing). With a
    dye mask, its red, green and blue say where the first, second and third dye go; without, the map's own alpha
    says where the first goes.
    """
    rgb = rgba[..., :3].astype(np.float64) / 255
    if mask is not None:
        weights = [mask[..., k].astype(np.float64) / 255 for k in range(3)]
    else:
        weights = [rgba[..., 3].astype(np.float64) / 255 if rgba.shape[-1] == 4 else np.zeros(rgb.shape[:2])]
    tint = np.ones_like(rgb)
    for w_, c in zip(weights, colours):
        if c is not None:
            tint += w_[..., None] * (2 * c - 1)
    return (np.clip(rgb * tint, 0, 1) * 255 + 0.5).astype(np.uint8)


#: The hair shader. A hair material of a look names a colour map, a normal map and masks; the one every look
#: shares names no masks, and its first map is a sheet of eye and flow maps, not a colour: it is drawn in the
#: colour of the part's hair (the mean of its hair cards' strands).
HAIR_SHADER = 0x3051C028
#: The shaders of hair cards (the hair shader and the strands of some looks): the alpha of their colour map is the
#: outline of the strands, never where a dye goes. Drawn whole, the light gaps between the strands showed as specks.
HAIR_CARDS = {HAIR_SHADER, 0x55B93242F6}
#: The glass shader: lenses, visors and goggles, see-through in the game.
GLASS_SHADER = 0x3BD13B9E
#: Glass drawn without a colour map (linear RGB, opacity): a faint dark tint.
GLASS = (0.05, 0.06, 0.07, 0.3)
#: The parts that are clothing, and the `extras.kind` that marks their materials: what a viewer may wash in a team's
#: colour (the head is face and skin, never washed).
CLOTHED = {"body", "headgear"}
PAINT = "paint"
#: Hair where a part has none to take its colour from (linear RGB): dark brown.
HAIR = (0.03, 0.02, 0.012)


def _linear(srgb: np.ndarray) -> np.ndarray:
    c = srgb / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


class Painter:
    """
    The colour maps of the operators' materials, from the game's texture banks (`textures.Banks`): each
    material's first colour map with its dyes (`dyed`), made once and kept as JPEG.
    """

    def __init__(self, lib: level.Library, banks: textures.Banks | None, reason: str = ""):
        self.lib = lib
        self.banks = banks
        self.reason = reason  # why there are no textures, where `banks` is None
        self._known = set(banks.where) if banks else set()
        self._images: dict[int, tuple[bytes, str, bool] | None] = {}
        self.mean: dict[int, tuple[float, float, float]] = {}  # a cut-out's mean colour where it is drawn, linear
        self.failed: dict[str, str] = {}

    def hair(self, material: int) -> bool:
        """A hair material whose colour map is no hair (see `HAIR_SHADER`)."""
        if self.lib.kind(material) != level.MATERIAL:
            return False
        body = self.lib.read(material)
        if not any(v == HAIR_SHADER for _, v in level.refs(body, self.lib.ids_of(level.SHADER))):
            return False
        maps = self.maps(material)
        return textures.COLOUR not in maps or textures.MASKS not in maps

    def shader(self, material: int) -> int | None:
        """A material's shader (the first it names), None where it is no material."""
        if self.lib.kind(material) != level.MATERIAL:
            return None
        return next((v for _, v in level.refs(self.lib.read(material), self.lib.ids_of(level.SHADER))), None)

    def glass(self, material: int) -> bool:
        """
        A see-through material: the glass shader's, and one naming no map at all (the films over eyes and lenses;
        drawn solid they were grey sheets over faces).
        """
        if self.lib.kind(material) != level.MATERIAL:
            return False
        return self.shader(material) == GLASS_SHADER or not self.maps(material)

    def maps(self, material: int) -> dict[int, int]:
        """A material's descriptors by use (the first of each)."""
        out: dict[int, int] = {}
        if self.lib.kind(material) != level.MATERIAL:
            return out
        body = self.lib.read(material)
        _, _, at = level.head(body)
        for _, stub in level.refs(body, self.lib.ids_of(textures.STUB), at + 12):
            sb = self.lib.read(stub)
            d = textures.stub_target(sb)
            if self.lib.kind(d) == textures.DESCRIPTOR:
                out.setdefault(textures.stub_use(sb), d)
        return out

    def _decode(self, descriptor: int, alpha: bool, size: tuple[int, int] | None = None) -> np.ndarray:
        d = textures.describe(descriptor, self.lib.read(descriptor), self._known)
        px = textures.colour_map(d, self.banks, TEXTURE_SIZE, alpha)
        if size is not None and px.shape[:2] != size:
            from PIL import Image

            px = np.asarray(textures.resize_bands(Image.fromarray(px), (size[1], size[0]), Image.BILINEAR))
        return px

    def image(self, material: int) -> tuple[bytes, str, bool] | None:
        """
        The material's colour map as worn: (encoded image, its type, cut out by its alpha), JPEG or for a cut-out
        PNG; None where it has none or it cannot be read.
        """
        if self.banks is None:
            return None
        if material not in self._images:
            self._images[material] = None
            maps = self.maps(material)
            if textures.COLOUR not in maps or self.hair(material):
                return None
            try:
                colour = maps[textures.COLOUR]
                d = textures.describe(colour, self.lib.read(colour), self._known)
                cutout = d.format in textures.CUTOUT or (d.format in textures.ALPHA and self.shader(material) in HAIR_CARDS)
                rgba = self._decode(colour, True)
                mask = self._decode(maps[textures.DYE_MASK], False, rgba.shape[:2]) if textures.DYE_MASK in maps else None
                # A cut-out's alpha is its outline, never where a dye goes.
                rgb = dyed(rgba if not cutout else rgba[..., :3], dyes(self.lib.read(material)), mask)
                from io import BytesIO

                from PIL import Image

                buf = BytesIO()
                if cutout:
                    drawn = rgba[..., 3] >= 128
                    if drawn.any():
                        self.mean[material] = tuple(float(v) for v in _linear(rgb[drawn].mean(0)))
                    Image.fromarray(np.dstack([rgb, rgba[..., 3]])).save(buf, "PNG", optimize=True)
                    self._images[material] = (buf.getvalue(), "image/png", True)
                else:
                    Image.fromarray(rgb).save(buf, "JPEG", quality=88)
                    self._images[material] = (buf.getvalue(), "image/jpeg", False)
            except (textures.TextureError, ValueError, KeyError, OSError, struct.error) as e:
                self.failed[f"{material:x}"] = f"{type(e).__name__}: {e}"
        return self._images[material]


def _hang(w: glb.Writer, mesh: int, part: str, p: Part, k: int, figure) -> int:
    """A mesh's vertices with the figure's joints (`clips.Figure`)."""
    joints, share = figure.skin(part, *p.skin[min(k, len(p.skin) - 1)])
    a = w._add(joints, 34962, "VEC4", 5121)
    b = w._add(share, 34962, "VEC4", 5121)
    w.accessors[b]["normalized"] = True
    for prim in w.meshes[mesh]["primitives"]:
        prim["attributes"].update({"JOINTS_0": a, "WEIGHTS_0": b})
    return mesh


def _part_mesh(w: glb.Writer, part: str, p: Part, k: int, paint: Painter | None, made: dict) -> int:
    """One part's mesh at level `k`: one primitive per material slot with its colour map where it has one."""
    lod = min(k, len(p.lods) - 1)
    pos, t = p.lods[lod]
    acc = w.positions(pos)
    if paint is None or paint.banks is None or p.slots is None or p.uvs is None or not p.materials:
        return w.mesh(part, acc, t)
    slots = p.slots[lod]
    pieces = []
    images = {m: paint.image(m) for m in p.materials}
    # The flat hair takes the colour of the part's hair cards; another cut-out (lashes, a strap) only without them.
    means = [m for m in p.materials if m in paint.mean]
    hair = paint.mean[next((m for m in means if paint.shader(m) in HAIR_CARDS), means[0])] if means else HAIR
    for slot in np.unique(slots).tolist():
        mat = p.materials[slot] if slot < len(p.materials) else None
        img = images.get(mat)
        glass = mat is not None and paint.glass(mat)
        # Clothing is "paint", the surfaces a viewer may wash in its team's colour: the body's and the headgear's,
        # never the head (face, skin), hair or glass. Washed with the rest, faces turned violet.
        hairy = mat is not None and (paint.hair(mat) or paint.shader(mat) in HAIR_CARDS)
        kind = PAINT if part in CLOTHED and not glass and not hairy else None
        if img:
            key = (mat, kind)
        elif mat is not None and paint.hair(mat):
            key = ("hair", hair)
        elif glass:
            key = "glass"
        else:
            key = ("untextured", kind)
        if key not in made:
            if img:
                made[key] = w.textured(f"{mat:x}", w.image(img[0], img[1]), img[2],
                                       see_through=GLASS[3] if glass else None, kind=kind)
            elif key == "glass":
                made[key] = w.see_through("glass", GLASS[:3], GLASS[3])
            elif key[0] == "hair":
                made[key] = w.plain("hair", hair)
            else:
                made[key] = w.plain("untextured", kind=kind)
        pieces.append((t[slots == slot], made[key]))
    return w.mesh_slots(part, acc, w.texcoords(p.uvs[lod]), pieces)


def write_glb(look: Look, path: Path, build: str, paint: Painter | None = None, moves=None) -> dict:
    """The unit's file; with `moves` (`clips.Movements`) its vertices hang on the operators' skeleton and its clips
    stand beside it (`<unit>.clips.glb`)."""
    figure = None
    if moves is not None and all(p.skin for p in look.parts.values()):
        from . import clips

        figure = clips.Figure(moves, look.parts)
    w = glb.Writer()
    lod_nodes, tris = [], []
    made: dict = {}
    for k in range(LODS):
        children, count = [], 0
        for part, p in look.parts.items():
            t = p.lods[min(k, len(p.lods) - 1)][1]
            m = _part_mesh(w, part, p, k, paint, made)
            children.append(w.node(part, m))
            if figure is not None:
                _hang(w, m, part, p, k, figure)
                w.nodes[-1]["skin"] = 0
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
        "textured": len({key[0] for key in made if isinstance(key, tuple) and isinstance(key[0], int)}),
    }
    rig = {"format": 1, "pose": "apose", "armed": False}
    points = rig_points(look.bones, look.head)
    if points:
        rig["points"] = points
    unit["rig"] = rig
    more, tops = None, []
    if figure is not None:
        names = figure.write(path.with_name(f"{key}.clips.glb"), moves.of(look.name), build, key)
        if names:
            unit["clips"] = {"format": 1, "file": f"{key}.clips.glb", "fps": clips.FPS, "names": names}
        joints, top = figure.nodes(w)
        bind = figure.bind()
        flat = lambda a: a.transpose(0, 2, 1).reshape(-1, 16).astype(np.float32)
        more = {"skins": [{"joints": joints, "skeleton": top, "inverseBindMatrices": w._add(flat(bind), None, "MAT4", 5126),
                           "extras": {"bindToIdle": w._add(flat(np.repeat(np.eye(4)[None], len(joints), 0)), None, "MAT4", 5126),
                                      "matrices": "column-major, figure frame (x forward, y up, z right)", "positions": "bind"}}]}
        tops = [top]
    root = w.node("unit", None, extras=unit, children=lod_nodes)
    w.write(path, roots=[root, *tops], more=more, extras={"game": "r6siege", "gameBuild": build, "unit": key, "scale": 1, "version": 1})
    data = path.read_bytes()
    unit.update({"file": path.name, "sha256": hashlib.sha256(data).hexdigest(),
                 "fingerprint": hashlib.sha256(json.dumps(
                     {k: unit[k] for k in ("box", "tris", "parts")}, sort_keys=True).encode()).hexdigest()[:16],
                 "aliases": [], "names": [look.name], "model": ",".join(f"{p.mesh:x}" for p in look.parts.values()),
                 "gameBuild": build, "source": f"heat3d-r6-maps {__version__}", "type": "operator"})
    return unit


def build(cache: Path, out: Path, only: list[str] | None = None, build_id: str = "",
          banks: textures.Banks | None = None, no_textures: str = "") -> dict:
    """
    The pack. With `banks` (the installation's texture banks) each model is drawn with its look's colour maps;
    without, untextured, and the pack says why (`no_textures`).
    """
    from . import clips, gadgets  # they build on this module

    lib = level.Library(cache, kinds=tuple(dict.fromkeys(KINDS + gadgets.KINDS + clips.KINDS)))
    ops = operators(lib)
    try:
        moves, no_clips = clips.Movements(lib, gadgets.definitions(lib)), ""
    except (ValueError, KeyError, struct.error, IndexError) as e:  # another season's files: the figures without movements
        moves, no_clips = None, f"{type(e).__name__}: {e}"
        print(f"no movements: {no_clips}", flush=True)
    uni = looks(lib, UNIFORM, ops)
    hg = looks(lib, HEADGEAR, ops)
    op_of = {n: o for o, n in sorted(ops.items(), reverse=True)}
    paint = Painter(lib, banks, no_textures or ("" if banks else "no texture banks given"))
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
            order = ranks(lib, op_of[name]) if name in op_of else {}
            look = default_look(lib, name, uni.get(name, []), hg.get(name, []), sizes, order)
            if "body" not in look.parts:
                failed[key] = "no body found"
                continue
            units[key] = write_glb(look, out / f"{key}.glb", build_id, paint, moves)
            print(f"  {name}: {', '.join(look.parts)}; {units[key]['tris'][0]} triangles, "
                  f"{units[key]['textured']} colour maps, "
                  f"{len(units[key]['rig'].get('points', {}))} joints, "
                  f"{len(units[key].get('clips', {}).get('names', {}))} movements", flush=True)
        except (ValueError, KeyError, struct.error, IndexError) as e:
            failed[key] = f"{type(e).__name__}: {e}"
    pack = {"format": "3dheat-model-pack", "version": 1, "game": "r6siege", "gameBuild": build_id,
            "source": f"heat3d-r6-maps {__version__}", "units": units}
    if no_clips:
        pack["noClips"] = no_clips
    if failed:
        pack["failed"] = failed
    pack["textures"] = {"read": len([v for v in paint._images.values() if v]),
                        "failed": paint.failed} if banks else {"read": 0, "why": paint.reason}
    (out / "model-pack.json").write_text(json.dumps(pack, indent=1, ensure_ascii=False), encoding="utf-8")
    return pack


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="heat3d-r6-maps models", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("operators", nargs="*", help="only these operators (default: all)")
    ap.add_argument("--cache", required=True, help="the folder `unpack` or `map` unpacked the archives into")
    ap.add_argument("--out", required=True)
    ap.add_argument("--build", default="", help="the game's build, written into the pack")
    ap.add_argument("--game", help="your Rainbow Six Siege installation's folder, for the colour maps "
                                   "(or set HEAT3D_R6_GAME)")
    ap.add_argument("--oodle", help="path of an oo2core_9_win64.dll from software you have installed "
                                    "(or set HEAT3D_OODLE); needed to read the texture banks")
    ap.add_argument("--no-textures", action="store_true", help="write the models without their colour maps")
    args = ap.parse_args(argv)
    t0 = time.time()
    banks, why = None, "not asked for (--no-textures)"
    if not args.no_textures:
        banks, why = open_banks(args.game, args.oodle, Path(args.cache))
        if banks is None:
            print(f"models without colour maps: {why}", flush=True)
    try:
        pack = build(Path(args.cache), Path(args.out), args.operators or None, args.build, banks, why)
    finally:
        if banks is not None:
            banks.close()
    print(f"{len(pack['units'])} operators written, {len(pack.get('failed', {}))} failed, "
          f"{pack['textures']['read']} colour maps, {time.time() - t0:.0f} s", flush=True)
    return 0 if pack["units"] else 1


def open_banks(game: str | None, oodle_path: str | None, cache: Path) -> tuple[textures.Banks | None, str]:
    """The installation's texture banks, or None and why not."""
    from ..install import game_folder
    from . import oodle

    folder = game_folder(game)
    if folder is None:
        return None, "the game's folder is not known (--game or HEAT3D_R6_GAME)"
    try:
        oodle.load(oodle_path)
    except oodle.OodleUnavailable:
        return None, "Oodle is not available (--oodle or HEAT3D_OODLE)"
    try:
        import PIL  # noqa: F401
    except ImportError:
        return None, "Pillow is not installed"
    print("reading the texture banks' tables (kept for the next run) ...", flush=True)
    return textures.Banks(folder, oodle.decompress, cache / textures.INDEX), ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
