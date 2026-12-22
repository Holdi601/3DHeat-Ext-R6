"""
Props as instanced kinds: each mesh once in every level of detail the game has for it, every placement of it one
instance (glTF `EXT_mesh_gpu_instancing`), so the 3DHeat viewer draws a chair close by in the game's finest shape and
across the map in a coarser one ("Level detail: Full" draws the finest everywhere).

A kind is a node `props:r6 <map> @<world> <mesh>`: its mesh the finest shape (LOD0), `extras.lods` the coarser ones,
`extras.lodDistances` the distance up to which each but the last is drawn.

Siege's meshes hold their levels of detail (`level.lod_table`) but no distance at which the game switches between
them that we could find (the table's spare words are zero; the header's two floats past the table counts are one pair
per mesh, not one per level). The distances are therefore estimated, the same rule for every mesh
(`extras.lodDistanceSource`): a level is drawn until its triangles would average under `TRIANGLE_PIXELS` square
pixels on a 1080-pixel-high, 60-degree view, taking the mesh's diagonal as its size on screen:

    distance_i = diagonal * REF_FOCAL_PX / sqrt(TRIANGLE_PIXELS * triangles_i)

So a big plain mesh keeps its finest shape far out, a small dense one steps down close by; every level ends past the
one before it, as each has fewer triangles.

Frames: a level stores each placed mesh as the viewer draws the replays, (x, z, -y) (`glb.TURN`), a turn without a
mirror, so the shapes' faces keep their winding. A placement is A = (TURN M^T TURN^T)[:3, :3] with translation
(TURN M^T TURN^T)[:3, 3] (M the entity's row-vector matrix). One the game mirrors (det A < 0) cannot be an instance of that shape with a
positive determinant: it goes to a kind of its own whose shapes are mirrored once more along x (G = diag(-1, 1, 1)),
placed by A G. Each placement's exact rows are written as `_ROW0`.. `_ROW2` where a rotation and a size along the
mesh's axes (glTF's translation, rotation, scale) do not say it exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

#: The view the distances hold at, as the viewer counts it (`LOD_REF_FOCAL_PX`): 1080 pixels high, 60 degrees.
REF_FOCAL_PX = 540 / math.tan(math.pi / 6)
#: The square pixels a level's triangle may shrink to, on average, before the next coarser level takes over.
TRIANGLE_PIXELS = 8.0
G = np.array([-1.0, 1.0, 1.0])


@dataclass
class Kind:
    """One mesh's placements of one handedness, for `glb.Writer.instanced`."""

    name: str
    shapes: list  # [(positions float32 (k, 3) in the glb frame, triangles (m, 3) wound for it)], finest first
    levels: list  # what each shape is: "lod0", "lod1", ... or "simplified"
    lod_distances: list  # the distance up to which each shape but the last is drawn
    translation: np.ndarray  # (n, 3) float32
    rotation: np.ndarray  # (n, 4) float32 x y z w
    scale: np.ndarray  # (n, 3) float32
    rows: np.ndarray | None  # (n, 3, 4) float32, or None where TRS is exact for every placement
    extras: dict

    @property
    def count(self) -> int:
        return len(self.translation)

    @property
    def triangles(self) -> list[int]:
        return [int(len(s[1])) for s in self.shapes]


def estimated_distances(diagonal: float, triangles: list[int]) -> list[float]:
    """The distance up to which each level but the last is drawn (see the module), rising."""
    out: list[float] = []
    for n in triangles[:-1]:
        d = diagonal * REF_FOCAL_PX / math.sqrt(TRIANGLE_PIXELS * max(n, 1))
        if out and d <= out[-1]:
            d = out[-1] * 1.25
        out.append(round(max(d, 0.5), 3))
    return out


def quaternions(r: np.ndarray) -> np.ndarray:
    """Rotation matrices (n, 3, 3), column vectors, as unit quaternions x y z w."""
    r = np.asarray(r, np.float64)
    q = np.zeros((len(r), 4))
    tr = r[:, 0, 0] + r[:, 1, 1] + r[:, 2, 2]
    case = np.stack([tr, r[:, 0, 0], r[:, 1, 1], r[:, 2, 2]], 1).argmax(1)
    for c in range(4):
        s = case == c
        if not s.any():
            continue
        x = r[s]
        if c == 0:
            k = np.sqrt(np.maximum(tr[s] + 1.0, 1e-12)) * 2
            q[s] = np.stack([(x[:, 2, 1] - x[:, 1, 2]) / k, (x[:, 0, 2] - x[:, 2, 0]) / k, (x[:, 1, 0] - x[:, 0, 1]) / k, 0.25 * k], 1)
        elif c == 1:
            k = np.sqrt(np.maximum(1.0 + x[:, 0, 0] - x[:, 1, 1] - x[:, 2, 2], 1e-12)) * 2
            q[s] = np.stack([0.25 * k, (x[:, 0, 1] + x[:, 1, 0]) / k, (x[:, 0, 2] + x[:, 2, 0]) / k, (x[:, 2, 1] - x[:, 1, 2]) / k], 1)
        elif c == 2:
            k = np.sqrt(np.maximum(1.0 + x[:, 1, 1] - x[:, 0, 0] - x[:, 2, 2], 1e-12)) * 2
            q[s] = np.stack([(x[:, 0, 1] + x[:, 1, 0]) / k, 0.25 * k, (x[:, 1, 2] + x[:, 2, 1]) / k, (x[:, 0, 2] - x[:, 2, 0]) / k], 1)
        else:
            k = np.sqrt(np.maximum(1.0 + x[:, 2, 2] - x[:, 0, 0] - x[:, 1, 1], 1e-12)) * 2
            q[s] = np.stack([(x[:, 0, 2] + x[:, 2, 0]) / k, (x[:, 1, 2] + x[:, 2, 1]) / k, 0.25 * k, (x[:, 1, 0] - x[:, 0, 1]) / k], 1)
    return q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)


def nearest_trs(a: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each A (n, 3, 3, det > 0): the nearest rotation (x y z w), the size along the mesh's axes, and whether
    rotation times size gives A exactly (to 1e-4 of its size)."""
    u, _s, vt = np.linalg.svd(a)
    r = u @ vt
    bad = np.linalg.det(r) < 0
    if bad.any():
        u[bad, :, -1] *= -1
        r = u @ vt
    s = np.einsum("nji,nji->ni", r, a)
    s = np.where(np.abs(s) > 1e-9, s, 1e-9)
    exact = np.abs(r * s[:, None, :] - a).max((1, 2)) <= 1e-4 * np.maximum(np.abs(a).max((1, 2)), 1e-9)
    return quaternions(r), s, exact


def make_kinds(name: str, shapes: list, levels: list, distances: list, nodes: np.ndarray,
               extras: dict) -> tuple[list[Kind], int]:
    """The kinds of one mesh: `shapes` in the glb frame (positions (x, z, -y), faces as the game winds them), finest
    first; `nodes` (n, 4, 4) each placement's column-vector matrix in the glb frame (`TURN @ M.T @ TURN.T`). Returns
    the kinds and the placements left out (not finite, flat)."""
    nodes = np.asarray(nodes, np.float64)
    a, t = nodes[:, :3, :3], nodes[:, :3, 3]
    with np.errstate(invalid="ignore", over="ignore"):
        det = np.linalg.det(a) if len(a) else np.zeros(0)
        ok = np.isfinite(a).all((1, 2)) & np.isfinite(t).all(1) & np.isfinite(det)
        ok &= np.abs(det) > 1e-9 * np.maximum(np.abs(a).max((1, 2)) ** 3, 1e-30)
    out: list[Kind] = []
    for flip in (False, True):
        sel = ok & ((det < 0) == flip)
        if not sel.any():
            continue
        aa = a[sel] * G[None, None, :] if flip else a[sel]
        q, s, exact = nearest_trs(aa)
        own = [((p * G).astype(np.float32), f[:, [0, 2, 1]]) if flip else (p.astype(np.float32), f) for p, f in shapes]
        tt = t[sel]
        rows = None if exact.all() else np.concatenate([aa, tt[:, :, None]], 2).astype(np.float32)
        out.append(Kind(name + (" mirrored" if flip else ""), own, list(levels), list(distances), tt.astype(np.float32),
                        q.astype(np.float32), s.astype(np.float32), rows, dict(extras)))
    return out, int((~ok).sum())
