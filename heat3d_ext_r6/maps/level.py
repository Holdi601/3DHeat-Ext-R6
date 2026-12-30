"""
A Siege map as level geometry, from the forge archives' unpacked resources.

    resource   `n:u16, u16, n bytes, size:u32`, then the payload `kind:u32, id:u64, ...`
    mesh       kind 0xABEB2DFB, in the mesh banks. After `kind, id, kind` (12 + 4
               bytes), u32 words: 0, 0, a constant, size, 0x14, LODs, vertex
               stride, vertex bytes, index bytes, ... and at +96 the buffer:
               positions first, one `x, y, z, s: int16` per vertex
               (position = xyz * s / 32768, s signed: a per-vertex scale;
               float32 x, y, z in the 36- and 40-byte layouts),
               then the other vertex streams, then the triangles as u16
               indices (index bytes / 2 of them, in groups of 64 triangles,
               padded with repeats)
    wrapper    kind 0x7DFEB735, in the map: names one mesh (by id) and holds
               its bounds
    entity     kind 0x3ADFCF6C, in the map: `kind, id, kind`, then its 4x4
               world matrix (16 floats, columns, translation in 12-14), then
               its components, which name wrappers (one model) or groups of
               them (kind 0xADBF7FFE, several meshes: breakable objects)

The world matrix is in the frame the replays use: metres, Z up. The level is
written for the viewer the way the replay tables are drawn (up = z, no flips),
so the .glb holds (x, z, y).

All of this was worked out here from the installed game's files; no other
reader's code is used.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MESH = 0xABEB2DFB
WRAPPER = 0x7DFEB735
GROUP = 0xADBF7FFE
ENTITY = 0x3ADFCF6C
#: The map's world: its id is the replays' `worldid`.
WORLD = 0xB4F9751B
#: A material (named by wrappers after their mesh) and the texture slots it names.
MATERIAL = 0x505A2021
TEXTURE = 0x87CE3D94
#: The shader template a material is built on.
SHADER = 0xD01611C7
#: Ids below this are the engine's own built-in resources, not the map's.
BUILT_IN = 0x100000
#: The shader of the maps' invisible volumes: bare unit cubes stretched over rooms and one flat sheet per storey in the
#: building's outline. Its materials name no texture. Players walk through them all.
#: The second one draws the light shafts under lamps: open cones, a room high.
VOLUME_SHADERS = frozenset({0x7CD9FF4E2, 0x30E4E179DF})
#: The material of the solid blocks the game builds its walls with and never draws: one fills every opening of a wall
#: (doors, windows, the hatches the drones drive through), one the inside of some soft walls.
WALL_BLOCK = 0x11AA67ABC
#: The shader of glass: window panes and their shards, lamp covers.
GLASS_SHADERS = frozenset({0x523BA2BF})
#: What stands at every bomb site and secure area of a map at once: the two bombs' and the container's models (by their
#: wrappers). A round has those of one site only.
SITE_OBJECTS = frozenset({0x43BDB880, 0xD400732E})


def head(body: bytes) -> tuple[int, int, int]:
    if len(body) < 4:
        return 0, 0, 0
    n = struct.unpack_from("<H", body, 0)[0]
    at = 4 + n + 4
    if at + 12 > len(body):
        return 0, 0, 0
    kind, rid = struct.unpack_from("<IQ", body, at)
    return kind, rid, at


class Library:
    """Every unpacked archive's resources by id (`unpack.py`'s folders)."""

    def __init__(self, root: str | Path, kinds: tuple[int, ...] = (MESH, WRAPPER, GROUP, MATERIAL, TEXTURE, SHADER)):
        self.root = Path(root)
        self.where: dict[int, tuple[Path, int]] = {}
        self._ids: dict[tuple[int, ...], np.ndarray] = {}
        #: Entities two or more maps hold, under the same id and in the same place: the engine's own templates
        #: (weapon parts, gadgets) laid out round the world's origin in every map.
        self.templates: set[int] = set()
        entities: dict[int, Path] = {}
        wanted = {f"{k:08x}" for k in kinds}
        for idx in sorted(self.root.glob("*/index.json")):
            doc = json.loads(idx.read_text(encoding="utf-8"))
            for e in doc["entries"]:
                for r in e["resources"]:
                    if r["kind"] == f"{ENTITY:08x}" and "_pvp" in idx.parent.name:
                        if entities.setdefault(int(r["id"], 16), idx) != idx:
                            self.templates.add(int(r["id"], 16))
                    elif r["kind"] in wanted:
                        self.where.setdefault(int(r["id"], 16), (idx.parent / r["file"], int(r["kind"], 16)))

    def kind(self, rid: int) -> int | None:
        w = self.where.get(rid)
        return w[1] if w else None

    def read(self, rid: int) -> bytes:
        return self.where[rid][0].read_bytes()

    def ids_of(self, *kinds: int) -> np.ndarray:
        key = tuple(sorted(kinds))
        if key not in self._ids:
            self._ids[key] = np.array(sorted(i for i, (_, k) in self.where.items() if k in kinds), dtype=np.uint64)
        return self._ids[key]


def refs(body: bytes, ids: np.ndarray, start: int = 0) -> list[tuple[int, int]]:
    """(offset, value) of each 8-byte value from `start` on that is one of `ids` (sorted)."""
    out: list[tuple[int, int]] = []
    if not len(ids):
        return out
    for s in range(8):
        n = (len(body) - start - s) // 8
        if n <= 0:
            continue
        v = np.frombuffer(body, "<u8", count=n, offset=start + s)
        at = np.minimum(np.searchsorted(ids, v), len(ids) - 1)
        out += [(start + s + 8 * int(i), int(v[i])) for i in np.nonzero(ids[at] == v)[0]]
    return sorted(out)


#: Triangles per cluster in a clustered mesh's index buffer (`lod_table`).
CLUSTER = 64


def lod_table(body: bytes) -> np.ndarray | None:
    """
    A clustered mesh's submesh table: one row per (level of detail, submesh),
    levels one after the other, `[_, _, vertices, first cluster, clusters,
    material slot, _, _, _]`; None for a mesh without one. A level mesh's wrapper names its materials in the
    order of the rows, not by that slot word (`decode_mesh_slots`).

    Clustered meshes (header word 6 is 1 or 2) cut the triangles into
    clusters of CLUSTER (padded with repeats). Every level of detail is in
    the same index buffer over a shared vertex pool, the finest first. After
    the vertices and the indices come four more blocks (their byte sizes are
    header words 10-13: a second vertex stream, a third, 44 bytes and 256
    bytes per cluster), then this table: header word 17 levels of word 19
    submeshes each, 9 u32 a row. Checked on every clustered mesh of the
    installation: the rows cover the clusters 0..n in order.
    """
    kind, _, at = head(body)
    if kind != MESH or at + 108 > len(body):
        return None
    w = struct.unpack_from("<24I", body, at + 12)
    if w[6] not in (1, 2):
        return None
    lods, per = w[17], w[19]
    off = at + 108 + w[8] + w[9] + w[10] + w[11] + w[12] + w[13]
    if not (1 <= lods <= 16 and 1 <= per <= 256) or off + lods * per * 36 > len(body):
        return None
    rows = np.frombuffer(body, "<u4", count=lods * per * 9, offset=off).reshape(lods * per, 9).astype(np.int64)
    first, count = rows[:, 3], rows[:, 4]
    clusters = -(-w[9] // (CLUSTER * 6))
    if first[0] != 0 or np.any(first[1:] != first[:-1] + count[:-1]) or first[-1] + count[-1] > clusters:
        return None
    return rows


def levels(body: bytes) -> int:
    """How many levels of detail a mesh holds."""
    table = lod_table(body)
    return 1 if table is None else struct.unpack_from("<24I", body, head(body)[2] + 12)[17]


def decode_mesh(body: bytes, lod: int = 0, slots: frozenset[int] | set[int] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """
    (positions float32 [V, 3], triangles int32 [T, 3]) of one level of detail
    of a mesh (0, the finest, by default).

    A clustered mesh holds all its levels of detail in one index buffer
    (`lod_table`); drawing them all put a coarse shell over every detailed
    model (a box around a chair, a flat sheet across an open doorway).

    `slots`: only the triangles drawn with these materials, by their place among
    the mesh's (`materials_of`).
    """
    pos, tris, _ = decode_mesh_slots(body, lod, slots)
    return pos, tris


def decode_mesh_slots(body: bytes, lod: int = 0,
                      slots: frozenset[int] | set[int] | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`decode_mesh`, with each triangle's material slot (its place among the mesh's `materials_of`; 0 for a mesh
    without a submesh table)."""
    kind, _, at = head(body)
    if kind != MESH:
        raise ValueError(f"not a mesh ({kind:#x})")
    w = struct.unpack_from("<24I", body, at + 12)
    stride, vbytes, ibytes = w[7], w[8], w[9]
    if not stride or vbytes % stride:
        raise ValueError("mesh with an unexpected vertex layout")
    count = vbytes // stride
    buf = at + 108
    if stride in FLOAT_POSITIONS:
        pos = np.frombuffer(body, "<f4", count=count * 3, offset=buf).reshape(count, 3).astype(np.float32)
    else:
        q = np.frombuffer(body, "<i2", count=count * 4, offset=buf).reshape(count, 4).astype(np.float32)
        pos = q[:, :3] * (q[:, 3:4] / 32768.0)
    idx = np.frombuffer(body, "<u2", count=ibytes // 2, offset=buf + vbytes)
    slot = np.zeros(len(idx), np.int32)
    table = lod_table(body)
    if table is not None:
        per = w[19]
        level_rows = table[min(lod, len(table) // per - 1) * per:][:per]
        lo = int(level_rows[0, 3]) * CLUSTER * 3
        hi = int(level_rows[-1, 3] + level_rows[-1, 4]) * CLUSTER * 3
        idx = idx[lo:hi]
        slot = np.zeros(len(idx), np.int32)
        # A row's place among its level's rows is its place among the wrapper's materials (`materials_of`), not
        # its own slot word: on 15 % of a level's meshes with several materials that word is another order (a
        # tree's leaf cards came out in its bark and the trunk in its leaves).
        for k, r in enumerate(level_rows):
            slot[int(r[3]) * CLUSTER * 3 - lo:int(r[3] + r[4]) * CLUSTER * 3 - lo] = k
        if slots is not None:
            keep = np.isin(slot, np.fromiter(slots, np.int32, len(slots)))
            idx, slot = idx[keep], slot[keep]
    elif slots is not None and 0 not in slots:
        idx, slot = idx[:0], slot[:0]
    n = len(idx) // 3 * 3
    tris = idx[:n].reshape(-1, 3).astype(np.int32)
    of = slot[:n:3]
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2]) & (tris.max(1, initial=0) < count)
    tris, of = tris[keep], of[keep]
    # The padding repeats triangles: keep each once, in order.
    _, first = np.unique(np.sort(tris, axis=1), axis=0, return_index=True)
    first = np.sort(first)
    return pos, tris[first], of[first]


#: A level mesh's texture coordinates, in the 24-byte vertex layout: after the positions (8 bytes a vertex) three
#: streams of four bytes a vertex, then the coordinates, two half floats a vertex. Found on the installed maps: over
#: these the texture's size on a mesh's faces is steady (as a texture's is), over the other streams it is not. They
#: run past 0..1 where a texture repeats along a wall.
# Where each vertex layout (by its stride) keeps the texture coordinates, half2, as a stream of their own: after the
# int16 positions (8 bytes) and three 4-byte streams in the common 24-byte layout; after float32 positions (12 bytes)
# and three 4-byte streams in the 36- and 40-byte layouts (small props: then a second set or nothing, then a colour).
UV_AFTER = {24: 20, 36: 24, 40: 24}
# The layouts whose positions are float32 x, y, z (12 bytes) in place of `x, y, z, s: int16`.
FLOAT_POSITIONS = frozenset({36, 40})


def texcoords(body: bytes) -> np.ndarray | None:
    """Each vertex's texture coordinates (float32 [V, 2]); None for another vertex layout or implausible values."""
    kind, _, at = head(body)
    if kind != MESH:
        return None
    w = struct.unpack_from("<24I", body, at + 12)
    stride, vbytes = w[7], w[8]
    if stride not in UV_AFTER or not vbytes or vbytes % stride:
        return None
    n = vbytes // stride
    uv = np.frombuffer(body, "<f2", count=n * 2, offset=at + 108 + n * UV_AFTER[stride]).reshape(n, 2).astype(np.float32)
    if not np.isfinite(uv).all() or np.abs(uv).max() > 4096:
        return None
    return uv


def texel_density(pos: np.ndarray, tris: np.ndarray, uv: np.ndarray) -> float | None:
    """How many texture repeats a metre of the surface holds (texture coordinates against world area, square-rooted);
    None where the triangles have no area."""
    if not len(tris):
        return None
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    world = np.linalg.norm(np.cross(b - a, c - a), axis=1).sum()
    ua, ub, uc = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
    d1, d2 = ub - ua, uc - ua
    tex = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]).sum()
    if not np.isfinite(tex) or world <= 1e-9 or tex <= 0:
        return None
    return float(np.sqrt(tex / world))


def planar_uv(pos: np.ndarray, tris: np.ndarray, density: float) -> np.ndarray:
    """Texture coordinates for a flat face that has none (a soft wall's or floor's sheet): projected along its normal
    at `density` repeats a metre, a wall's v down its height, a floor's u and v along x and y."""
    p = np.asarray(pos, np.float64)
    if len(tris):
        n = np.cross(p[tris[:, 1]] - p[tris[:, 0]], p[tris[:, 2]] - p[tris[:, 0]])
        ref = n[np.argmax(np.linalg.norm(n, axis=1))]
        n = np.where((n @ ref)[:, None] < 0, -n, n).sum(0)
    else:
        n = np.array([0.0, 0.0, 1.0])
    n = n / max(np.linalg.norm(n), 1e-12)
    if abs(n[2]) > 0.7:
        t, b = np.array([1.0, 0.0, 0.0]), np.array([0.0, -1.0, 0.0])
    else:
        t = np.cross([0.0, 0.0, 1.0], n)
        t /= max(np.linalg.norm(t), 1e-12)
        b = np.array([0.0, 0.0, -1.0])
    return (np.stack([p @ t, p @ b], axis=1) * density).astype(np.float32)


#: Where the 24-byte layout keeps each vertex's colour (RGBA, one byte each): its alpha is how much of a two-layer
#: material's first layer the vertex shows (255: all of it; 0: all of the second).
COLOUR_AFTER = 16


def layer_weights(body: bytes) -> np.ndarray | None:
    """Each vertex's share of a two-layer material's first layer (uint8 [V], 255 all of it); None for another vertex
    layout."""
    kind, _, at = head(body)
    if kind != MESH:
        return None
    w = struct.unpack_from("<24I", body, at + 12)
    stride, vbytes = w[7], w[8]
    if stride != 24 or not vbytes or vbytes % stride:
        return None
    n = vbytes // stride
    return np.frombuffer(body, np.uint8, count=n * 4, offset=at + 108 + n * COLOUR_AFTER)[3::4].copy()


def matrix_of(body: bytes) -> np.ndarray | None:
    """An entity's world matrix (4x4, row-vector form: p' = [p, 1] @ M), or None."""
    kind, _, at = head(body)
    if at + 80 > len(body) or struct.unpack_from("<I", body, at + 12)[0] != kind:
        return None
    m = np.array(struct.unpack_from("<16f", body, at + 16), dtype=np.float64).reshape(4, 4)
    if not np.all(np.isfinite(m)) or abs(m[3, 3] - 1) > 1e-4 or np.abs(m[:3, 3]).max() > 1e-4:
        return None
    return m


def untextured(lib: Library, holder: int, cache: dict[int, bool]) -> bool:
    """
    Whether a wrapper draws its mesh only with materials that name no texture.

    Such materials dress the wide flat ground plates that run under and
    through a map's buildings.
    """
    if holder in cache:
        return cache[holder]
    mats = [v for _, v in refs(lib.read(holder), lib.ids_of(MATERIAL))] if lib.kind(holder) == WRAPPER else []
    textures = lib.ids_of(TEXTURE)
    cache[holder] = bool(mats) and all(not refs(lib.read(m), textures) for m in dict.fromkeys(mats))
    return cache[holder]


def materials_of(lib: Library, mesh: int, holder: int) -> list[int]:
    """The materials a wrapper draws a mesh with, by slot: they stand right after the mesh in it, 8 bytes apart."""
    body = lib.read(holder)
    mats = dict(refs(body, lib.ids_of(MATERIAL)))
    for at, found in refs(body, lib.ids_of(MESH)):
        if found == mesh:
            out = []
            while at + 12 + 8 * len(out) in mats:
                out.append(mats[at + 12 + 8 * len(out)])
            if out:
                return out
    return []


def glass_material(lib: Library, material: int) -> bool:
    """Whether a material is drawn as glass (`GLASS_SHADERS`)."""
    return material >= BUILT_IN and any(v in GLASS_SHADERS for _, v in refs(lib.read(material), lib.ids_of(SHADER)))


def glass(lib: Library, mesh: int, holder: int) -> frozenset[int]:
    """The slots of a mesh drawn as glass (`GLASS_SHADERS`)."""
    return frozenset(k for k, m in enumerate(materials_of(lib, mesh, holder)) if glass_material(lib, m))


def invisible(lib: Library, mesh: int, holder: int, cache: dict[int, str | None]) -> str | None:
    """
    Why a placed mesh is never seen in the game, or None for one that is:

    - "engine helper": one of the engine's built-in shapes, or drawn only with a built-in material;
    - "volume": drawn only with untextured materials on a volume shader (`VOLUME_SHADERS`);
    - "wall block": the blocks in the walls' openings and inside soft walls (`WALL_BLOCK`): with them doors and windows
      are shut and every hole in such a soft wall is closed;
    - "site object": the bombs and containers of every site (`SITE_OBJECTS`).
    """
    if mesh < BUILT_IN:
        return "engine helper"
    if holder in SITE_OBJECTS:
        return "site object"
    if holder not in cache:
        cache[holder] = None
        if lib.kind(holder) == WRAPPER:
            mats = list(dict.fromkeys(v for _, v in refs(lib.read(holder), lib.ids_of(MATERIAL))))
            bodies = [lib.read(m) for m in mats if m >= BUILT_IN]
            if mats == [WALL_BLOCK]:
                cache[holder] = "wall block"
            elif mats and not bodies:
                cache[holder] = "engine helper"
            elif bodies and all(
                not refs(b, lib.ids_of(TEXTURE)) and any(v in VOLUME_SHADERS for _, v in refs(b, lib.ids_of(SHADER)))
                for b in bodies
            ):
                cache[holder] = "volume"
    return cache[holder]


def keys(tri: np.ndarray) -> np.ndarray:
    """[T, 3, 3] triangles -> one row each that is the same for the same three corners (2 mm), in any order and winding."""
    q = np.round(np.asarray(tri, dtype=np.float64) * 500).astype(np.int64)
    return np.sort(q @ np.array([1, 1 << 20, 1 << 40]), axis=1)


def among(tri: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Which rows of `keys` are among others."""
    row = np.dtype((np.void, 3 * tri.dtype.itemsize))
    return np.isin(np.ascontiguousarray(tri).view(row).ravel(), np.ascontiguousarray(known).view(row).ravel())


#: How far a fragment may reach past its whole, metres.
_PAST = 0.02


def fragments(shapes: dict[int, tuple[np.ndarray, np.ndarray]]) -> set[int]:
    """
    Which of a breakable group's meshes are fragments of another of them.

    A group names the whole object and, beside it, the pieces it breaks into
    (and the pieces those break into): the game shows the whole until it is
    struck, then the pieces. All of them drawn at once put a second and third
    copy, with its broken edges, inside every table and door. A fragment lies
    within a larger mesh of the group and has faces of it, corner for corner;
    a book in a shelf lies within it and has none.
    """
    rows = []
    for mesh, (pos, tris) in shapes.items():
        t = pos[tris]
        lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
        rows.append((float(np.prod(hi - lo + _PAST)), len(tris), mesh, lo, hi, {tuple(k) for k in keys(t).tolist()}))
    rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
    out = set()
    for i, (_, _, mesh, lo, hi, faces) in enumerate(rows):
        # Of the whole, or of a piece of it: a splinter may have no face of the whole left.
        if any((lo >= r[3] - _PAST).all() and (hi <= r[4] + _PAST).all() and not faces.isdisjoint(r[5]) for r in rows[:i]):
            out.add(mesh)
    return out


def is_landscape(pos: np.ndarray, tris: np.ndarray) -> bool:
    """
    Whether a mesh is a rock of the surroundings: over LANDSCAPE metres in every direction and hardly any face along
    its axes (a building's shell has nearly all of them so, terrain is flat).
    """
    if not len(tris):
        return False
    t = pos[tris].astype(np.float64)
    p = t.reshape(-1, 3)
    if (p.max(0) - p.min(0)).min() < LANDSCAPE:
        return False
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    size = np.linalg.norm(n, axis=1)
    straight = size[np.abs(n).max(1) > 0.985 * size].sum()
    return bool(straight < 0.2 * size.sum())


LANDSCAPE = 20.0


def pieces(tris: np.ndarray) -> list[np.ndarray]:
    """The corners of each piece of a mesh: triangles that share corners are one."""
    root = np.arange(int(tris.max()) + 1 if len(tris) else 0)
    while True:
        low = root[tris].min(1)
        was = root.copy()
        for k in range(3):
            np.minimum.at(root, tris[:, k], low)
        root = root[root]
        if (root == was).all():
            break
    used = np.unique(tris)
    return [used[root[used] == r] for r in np.unique(root[used])]


def _overlap(tri: np.ndarray, half: np.ndarray) -> float:
    """The area of a triangle [3, 2] inside the rectangle +-half."""
    if (np.abs(tri) <= half).all():
        p = tri
    else:
        p = list(tri)
        for k in (0, 1):
            for sign in (1, -1):
                out = []
                for i, b in enumerate(p):
                    a = p[i - 1]
                    da, db = half[k] - sign * a[k], half[k] - sign * b[k]
                    if da * db < 0:
                        out.append(a + (b - a) * da / (da - db))
                    if db >= 0:
                        out.append(b)
                p = out
        if len(p) < 3:
            return 0.0
        p = np.array(p)
    x, y = p[:, 0], p[:, 1]
    return abs(float(x @ np.roll(y, -1) - y @ np.roll(x, -1))) / 2


class SoftFaces:
    """
    The flat dressings laid on soft walls and floors: panelling, stains, paper on the floor.

    The replays name every hole a shot makes in a soft wall's or floor's two faces (`sheet`), and none in what is glued on
    them. Left whole, a dressing closes the holes behind it, though the same shots struck the face through it. Flat as a
    sheet, it shows nothing the face right under it does not: there it is left out.
    """

    #: How near a dressing lies to its face, metres.
    NEAR = 0.03
    #: The share of a dressing's triangle that must lie on the face.
    MOSTLY = 0.6

    def __init__(self, faces: list[tuple[np.ndarray, np.ndarray]]):
        """`faces`: (corners [V, 3], triangles [T, 3]) of each soft wall's shape, in one frame; its flat pieces are taken apart."""
        mid, axes, half = [], [], []
        for f in (pos[ids] for pos, tris in faces for ids in pieces(tris)):
            c = f.mean(0)
            _, _, a = np.linalg.svd(f - c, full_matrices=False)  # along, up, the normal
            lo, hi = ((f - c) @ a.T).min(0), ((f - c) @ a.T).max(0)
            if hi[2] - lo[2] > 0.02 or hi[1] - lo[1] < 0.05:
                continue
            mid.append(c + (lo + hi) / 2 @ a)
            axes.append(a)
            half.append((hi - lo) / 2)
        self.mid = np.array(mid).reshape(-1, 3)
        self.axes = np.array(axes).reshape(-1, 3, 3)
        self.half = np.array(half).reshape(-1, 3)
        self.top = np.full(3, -np.inf)
        self.bottom = np.full(3, np.inf)
        reach = np.abs(np.einsum("fa,fax->fax", self.half, self.axes)).sum(1) if len(mid) else np.zeros((0, 3))
        self.lo, self.hi = self.mid - reach, self.mid + reach
        if len(self.mid):
            self.bottom, self.top = self.lo.min(0) - self.NEAR, self.hi.max(0) + self.NEAR

    def dressing(self, tri: np.ndarray) -> np.ndarray:
        """Which triangles [T, 3, 3] of a placed mesh are a dressing on a soft face."""
        out = np.zeros(len(tri), bool)
        if not len(self.mid) or not len(tri):
            return out
        lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
        near = np.nonzero(((self.lo - self.NEAR < hi) & (self.hi + self.NEAR > lo)).all(1))[0]
        if not len(near):
            return out
        area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
        for i in near:
            at = tri - self.mid[i]
            off = at @ self.axes[i, 2]
            if np.abs(off).max() < self.NEAR and np.ptp(off) < 0.01:
                # Panels are longer than the room is high: what of one lies past the face is under the floor or on the wall beside.
                flat = at @ self.axes[i, :2].T
                out |= np.array([a > 0 and _overlap(t, self.half[i, :2]) > self.MOSTLY * a for t, a in zip(flat, area)])
        return out


def _turn(a: np.ndarray, b: np.ndarray) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


class Hull:
    """The building: the outline (convex, seen from above) and the height of its soft walls and floors."""

    def __init__(self, points: np.ndarray):
        p = np.unique(np.round(points[:, :2], 2), axis=0)
        self.low, self.high = float(points[:, 2].min()) + 0.3, float(points[:, 2].max()) - 0.3
        order = p[np.lexsort((p[:, 1], p[:, 0]))]

        def half(rows: np.ndarray) -> list[np.ndarray]:
            out: list[np.ndarray] = []
            for r in rows:
                while len(out) > 1 and _turn(out[-1] - out[-2], r - out[-1]) <= 0:
                    out.pop()
                out.append(r)
            return out[:-1]

        self.outline = np.array(half(order) + half(order[::-1]))

    def cuts(self, tri: np.ndarray) -> np.ndarray:
        """Which of [T, 3, 3] triangles reach into it (corners, edges' middles and centre)."""
        q = np.concatenate([tri, (tri + tri[:, [1, 2, 0]]) / 2, tri.mean(1, keepdims=True)], axis=1)
        inside = (q[..., 2] > self.low) & (q[..., 2] < self.high)
        a, b = self.outline, np.roll(self.outline, -1, axis=0)
        for (ax, ay), (bx, by) in zip(a, b):
            inside &= (bx - ax) * (q[..., 1] - ay) - (by - ay) * (q[..., 0] - ax) > 0
        return inside.any(1)


#: Records inside a group that builds its own shape (`sheet`): `..f8 fb, u32 0`, then one of these types.
_VERTEX = bytes.fromhex("f4c52263")  # u, v: float32
_LIST = bytes.fromhex("1bce53b2")  # u32 0, u32 count: the drawn triangles, the next `count` triangle records
_TRIANGLE = bytes.fromhex("055a1aaf")  # three u16 corners


def _records(body: bytes, kind: bytes) -> list[int]:
    out, at = [], body.find(kind)
    while at >= 0:
        if at >= 6 and body[at - 6 : at - 4] == b"\xf8\xfb":
            out.append(at + 4)
        at = body.find(kind, at + 1)
    return out


def _frame(body: bytes, start: int, stop: int) -> np.ndarray | None:
    """The first rigid 4x4 matrix (unit rows at right angles, last column 0 0 0 1) in body[start:stop]."""
    best: tuple[int, np.ndarray] | None = None
    for s in range(start, start + 4):
        n = (stop - s) // 4
        if n < 16:
            continue
        a = np.frombuffer(body, "<f4", count=n, offset=s)
        m = np.lib.stride_tricks.sliding_window_view(a, 16).reshape(-1, 4, 4)
        with np.errstate(all="ignore"):
            gram = np.matmul(m[:, :3, :3], m[:, :3, :3].transpose(0, 2, 1))
            ok = (np.abs(gram - np.eye(3)).max((1, 2)) < 1e-3) & (np.abs(m[:, :3, 3]).max(1) < 1e-6) \
                & (np.abs(m[:, 3, 3] - 1) < 1e-4) & (np.abs(m[:, 3, :3]).max(1) < 500)
        at = np.nonzero(ok)[0]
        if len(at) and (best is None or s + 4 * int(at[0]) < best[0]):
            best = s + 4 * int(at[0]), m[at[0]].astype(np.float64)
    return None if best is None else best[1]


def sheet(body: bytes) -> tuple[np.ndarray, np.ndarray] | None:
    """
    (positions [V, 3], triangles [T, 3]) of a breakable group that names no
    mesh but holds its shape itself: the faces of the soft walls, soft floors
    and ceilings, some panes. Each piece is a flat polygon in its own plane
    (u, v) with the plane's 4x4 frame in the entity; both sides are written.
    None where nothing of the kind is in the record.
    """
    verts, corners = _records(body, _VERTEX), _records(body, _TRIANGLE)
    out_p, out_t, base, start = [], [], 0, 0
    for at in _records(body, _LIST):
        count = struct.unpack_from("<I", body, at + 4)[0]
        tri_at = [t for t in corners if t > at][:count]
        own = [v for v in verts if start <= v < at]
        begin, start = start, (tri_at[-1] if tri_at else at)
        if not own or not count or len(tri_at) < count:
            continue
        frame = _frame(body, begin, own[0])
        tris = np.array([struct.unpack_from("<3H", body, t) for t in tri_at], dtype=np.int32)
        n = int(tris.max()) + 1
        if frame is None or len(own) < n:
            continue
        uv = np.array([struct.unpack_from("<2f", body, v) for v in own[:n]], dtype=np.float64)
        if not np.isfinite(uv).all() or np.abs(uv).max() > 200:
            continue
        out_p.append(uv @ frame[:2, :3] + frame[3, :3])
        out_t.append(tris + base)
        base += n
    if not out_p:
        return None
    tris = np.concatenate(out_t)
    return np.concatenate(out_p).astype(np.float32), np.concatenate([tris, tris[:, [0, 2, 1]]])


@dataclass
class Placed:
    entity: int
    mesh: int  # the mesh's id; the group's own for a `sheet` (via == mesh)
    via: int  # the wrapper or group that named the mesh
    group: bool  # through a breakable group
    matrix: np.ndarray = field(repr=False)
    #: The materials the entity draws in place of its models' own (`OVERRIDE`): own -> drawn.
    swap: dict[int, int] = field(default_factory=dict, repr=False)
    #: The colours the entity paints its materials with (`TINT`): material -> four RGB colours.
    tint: dict[int, tuple] = field(default_factory=dict, repr=False)


#: In an entity: a material it draws in place of its model's own, `ac 6c f8 73, own:u64, drawn:u64` (the operators'
#: looks use the same record). A model's own material is then often a stand-in the game never shows: "OVERRIDE ME"
#: lettering in magenta or red.
OVERRIDE = bytes.fromhex("ac6cf873")


def swaps(body: bytes, materials: np.ndarray) -> dict[int, int]:
    """An entity's material overrides (`OVERRIDE`), where both are materials (`materials`: their ids, sorted)."""
    out: dict[int, int] = {}
    p = body.find(OVERRIDE)
    while p != -1 and p + 20 <= len(body):
        own, drawn = struct.unpack_from("<QQ", body, p + 4)
        if len(materials) and all(materials[min(np.searchsorted(materials, np.uint64(v)), len(materials) - 1)] == v
                                  for v in (own, drawn)):
            out.setdefault(own, drawn)
        p = body.find(OVERRIDE, p + 4)
    return out


#: In an entity: the colours it paints a material with, `7c cf bd aa, material:u64`, then four float4 RGBA colours
#: (alpha 1). 0.73 grey is the material's own (no change); the first colours the material's colour map (a two-layer
#: material's first layer), the third a two-layer material's second layer: the blue paint on a greyscale plaster.
TINT = bytes.fromhex("7ccfbdaa")
#: The colour of a tint that changes nothing.
TINT_NEUTRAL = 0.73


def tints(body: bytes, materials: np.ndarray) -> dict[int, tuple]:
    """An entity's material colours (`TINT`): material -> four (r, g, b); only where all four read as colours."""
    out: dict[int, tuple] = {}
    p = body.find(TINT)
    while p != -1 and p + 12 + 64 <= len(body):
        m = struct.unpack_from("<Q", body, p + 4)[0]
        k = int(np.searchsorted(materials, np.uint64(m))) if len(materials) else 0
        if k < len(materials) and materials[k] == m:
            cols = [struct.unpack_from("<4f", body, p + 12 + 16 * i) for i in range(4)]
            if all(np.isfinite(c).all() and all(0 <= v <= 8 for v in c[:3]) and abs(c[3] - 1) < 1e-3 for c in cols):
                out.setdefault(m, tuple(tuple(float(v) for v in c[:3]) for c in cols))
        p = body.find(TINT, p + 4)
    return out


def placements(lib: Library, map_folder: str | Path) -> list[Placed]:
    """Every mesh an entity of the map places, with its world matrix."""
    folder = Path(map_folder)
    doc = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    holders = lib.ids_of(WRAPPER, GROUP)
    meshes = lib.ids_of(MESH)
    materials = lib.ids_of(MATERIAL)
    mesh_of: dict[int, list[int]] = {}
    out: list[Placed] = []
    for e in doc["entries"]:
        for r in e["resources"]:
            if int(r["kind"], 16) != ENTITY:
                continue
            body = (folder / r["file"]).read_bytes()
            m = matrix_of(body)
            if m is None:
                continue
            eid = int(r["id"], 16)
            swap = swaps(body, materials)
            tint = tints(body, materials)
            for _, h in dict.fromkeys(refs(body, holders, 80)):
                if h not in mesh_of:
                    hb = lib.read(h)
                    mesh_of[h] = list(dict.fromkeys(v for _, v in refs(hb, meshes)))
                    if not mesh_of[h] and lib.kind(h) == GROUP and _VERTEX in hb:
                        mesh_of[h] = [h]  # the group is its own shape
                for mid in mesh_of[h]:
                    out.append(Placed(eid, mid, h, lib.kind(h) == GROUP, m, swap, tint))
    # One entity naming the same holder twice places it once.
    seen, unique = set(), []
    for p in out:
        key = (p.entity, p.mesh, p.via)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique
