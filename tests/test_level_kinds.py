"""Props as instanced kinds in the game's levels of detail (`mapexport` detail "instanced", `kinds`), on synthetic data."""

from __future__ import annotations

import json
import math
import struct

import numpy as np
import pytest

from heat3d_ext_r6.maps import glb, kinds, level, mapexport
from test_level import WORLD_ID, _clustered, _entity, _mesh, _resource, _world

CUBE = [(x, y, z) for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.5)]
FINE = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
        (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
COARSE = [(0, 4, 7), (0, 7, 3), (2, 6, 5), (2, 5, 1)]
PROP, HOLDER, BREAKABLE, GROUP_ID = 0x500150, 0x500250, 0x500151, 0x500251


def _turn(angle: float) -> np.ndarray:
    m = np.eye(4)
    m[0, 0], m[0, 1], m[1, 0], m[1, 1] = math.cos(angle), math.sin(angle), -math.sin(angle), math.cos(angle)
    return m


def _add(folder, resources):
    index = json.loads((folder / "index.json").read_text())
    for i, (rid, kind, body) in enumerate(resources):
        (folder / f"k{i}.bin").write_bytes(body)
        index["entries"].append({"entry": f"k{i}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}",
                                                                  "size": len(body), "file": f"k{i}.bin"}]})
    (folder / "index.json").write_text(json.dumps(index))


def _props_world(tmp_path):
    """The synthetic world and a chair (two levels of detail) placed four times: as stored, turned, turned again and
    mirrored; and the same chair as a breakable object's piece."""
    root = _world(tmp_path)
    folder = root / "datapc64_pvp04_clubhouse_mod"
    places = []
    for i, m in enumerate([np.eye(4), _turn(0.7), _turn(2.0), np.diag([-1.0, 1.0, 1.0, 1.0])]):
        m = m.copy()
        m[3, :3] = (-60.0 + 2 * i, 90.0, 0.4)
        places.append((0x500350 + i, level.ENTITY, _entity(0x500350 + i, m, HOLDER)))
    piece = np.eye(4)
    piece[3, :3] = (-50.0, 90.0, 0.4)
    _add(folder, [
        (PROP, level.MESH, _clustered(PROP, CUBE, [FINE, COARSE])),
        (BREAKABLE, level.MESH, _clustered(BREAKABLE, CUBE, [FINE, COARSE])),
        (HOLDER, level.WRAPPER, _resource(level.WRAPPER, HOLDER, b"\x00" * 9 + struct.pack("<Q", PROP))),
        (GROUP_ID, level.GROUP, _resource(level.GROUP, GROUP_ID, b"\x00" * 5 + struct.pack("<Q", BREAKABLE))),
        *places,
        (0x500360, level.ENTITY, _entity(0x500360, piece, GROUP_ID)),
    ])
    return root, folder


def _world_points(doc, blob, node) -> np.ndarray:
    """Every corner a node draws, in the glb frame: by its matrix, or by each instance's rows / TRS."""
    pos = glb.accessor(doc, blob, doc["meshes"][node["mesh"]]["primitives"][0]["attributes"]["POSITION"]).astype(np.float64)
    ext = node.get("extensions", {}).get("EXT_mesh_gpu_instancing")
    if ext is None:
        m = np.array(node.get("matrix", np.eye(4).reshape(-1).tolist())).reshape(4, 4).T
        return (np.c_[pos, np.ones(len(pos))] @ m.T)[:, :3]
    at = ext["attributes"]
    t = glb.accessor(doc, blob, at["TRANSLATION"]).astype(np.float64)
    if "_ROW0" in at:
        rows = np.stack([glb.accessor(doc, blob, at[f"_ROW{k}"]) for k in range(3)], 1).astype(np.float64)
        return np.concatenate([pos @ r[:, :3].T + r[:, 3] for r in rows])
    q = glb.accessor(doc, blob, at["ROTATION"]).astype(np.float64)
    s = glb.accessor(doc, blob, at["SCALE"]).astype(np.float64)
    out = []
    for (x, y, z, w), sc, tt in zip(q, s, t):
        r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        out.append((pos * sc) @ r.T + tt)
    return np.concatenate(out)


def _rounded(points) -> set:
    return {tuple(p) for p in np.round(points, 3).tolist()}


def test_props_become_kinds_in_their_levels_of_detail(tmp_path):
    root, folder = _props_world(tmp_path)
    info = mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "inst", "pvp04_clubhouse",
                           detail="instanced")
    assert info["detail"] == "instanced"
    assert mapexport.DEFAULT_DETAIL == "props"  # until the viewer draws kinds as see-through structures
    assert info["instanced_kinds"] == 2 and info["instanced_placements"] == 4 and info["instanced_mirrored"] == 1
    assert info["instanced_triangles_finest"] == 4 * 12 and info["instanced_triangles_coarsest"] == 4 * 4
    doc, blob = glb.read(tmp_path / "inst" / "r6_Clubhouse.glb")
    assert doc["extensionsUsed"] == ["EXT_mesh_gpu_instancing"]
    nodes = {n["name"]: n for n in doc["nodes"]}
    base = f"props:r6 Clubhouse @{WORLD_ID} {PROP:x}"
    chair, mirrored = nodes[base], nodes[base + " mirrored"]
    ex = chair["extras"]
    assert ex["levels"] == ["lod0", "lod1"] and ex["triangles"] == [12, 4] and len(ex["lods"]) == 1 and ex["count"] == 3
    assert ex["drawAs"] == "structure" and ex["lodDistanceSource"].startswith("estimated")
    diag = math.sqrt(1 + 1 + 1.5 ** 2)
    assert ex["lodDistances"] == [pytest.approx(diag * kinds.REF_FOCAL_PX / math.sqrt(kinds.TRIANGLE_PIXELS * 12), abs=1e-3)]
    # The breakable's piece stays in the melted parts, and the chair is not melted in a second time.
    assert any(n.endswith(f"breakable {0x500360}") for n in nodes)
    assert not any("extensions" not in n and doc["meshes"][n["mesh"]]["name"].startswith(f"{PROP:x} ")
                   for n in doc["nodes"] if "mesh" in n)
    # Every copy lands where the melted level ("full") puts it, the mirrored one too.
    mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "full", "pvp04_clubhouse", detail="full")
    fdoc, fblob = glb.read(tmp_path / "full" / "r6_Clubhouse.glb")
    melted = np.concatenate([_world_points(fdoc, fblob, n) for n in fdoc["nodes"]
                             if "mesh" in n and fdoc["meshes"][n["mesh"]]["name"].startswith(f"{PROP:x} ")])
    got = np.concatenate([_world_points(doc, blob, chair), _world_points(doc, blob, mirrored)])
    assert _rounded(got) == _rounded(melted)


def test_a_mirrored_copy_keeps_its_faces_outward():
    shape = (np.array(CUBE, np.float32)[:, [0, 2, 1]], np.array(FINE)[:, [0, 2, 1]])
    node = np.diag([-1.0, 1.0, 1.0, 1.0])
    (k,), bad = kinds.make_kinds("m", [shape], ["lod0"], [], node[None], {})
    assert bad == 0 and k.name == "m mirrored" and (k.scale[0] > 0).all()

    def outward(p, f):
        c = p.mean(0)
        n = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
        return np.einsum("ij,ij->i", n, p[f].mean(1) - c)

    placed = k.shapes[0][0].astype(np.float64) * k.scale[0]  # rotation is the identity here
    want = shape[0].astype(np.float64) @ node[:3, :3].T
    assert _rounded(placed) == _rounded(want)
    assert np.sign(outward(placed, k.shapes[0][1])).tolist() == np.sign(outward(shape[0].astype(np.float64), shape[1])).tolist()


def test_a_stretched_copy_keeps_its_exact_rows():
    turn = _turn(0.5)[:3, :3]
    node = np.eye(4)
    node[:3, :3] = np.diag([2.0, 1.0, 1.0]) @ turn  # stretched along the world's x after turning
    node[:3, 3] = (1, 2, 3)
    shape = (np.array(CUBE, np.float32), np.array(FINE))
    (k,), _ = kinds.make_kinds("s", [shape], ["lod0"], [], node[None], {})
    assert k.rows is not None and np.allclose(k.rows[0], node[:3], atol=1e-6)
    (k,), _ = kinds.make_kinds("s", [shape], ["lod0"], [], np.eye(4)[None], {})
    assert k.rows is None


def test_estimated_distances_rise_and_follow_size():
    d = kinds.estimated_distances(2.0, [8000, 2000, 500, 100])
    assert len(d) == 3 and d == sorted(d) and d[0] < d[1] < d[2]
    assert kinds.estimated_distances(4.0, [8000, 10])[0] == pytest.approx(2 * kinds.estimated_distances(2.0, [8000, 10])[0], abs=0.01)
    assert kinds.estimated_distances(1.0, [100]) == []


def test_props_and_full_melt_them_as_before(tmp_path):
    root, folder = _props_world(tmp_path)
    for detail in ("props", "full"):
        info = mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / detail, "pvp04_clubhouse", detail=detail)
        doc, _ = glb.read(tmp_path / detail / f"r6_Clubhouse.glb")
        assert "instanced_kinds" not in info and not any("extensions" in n for n in doc["nodes"])
        assert "extensionsUsed" not in doc


def test_a_dense_prop_of_one_level_steps_down_to_a_simplified_shape():
    grid = 40
    pts = [(x / grid, y / grid, math.sin(x * 0.4) * 0.1 + math.cos(y * 0.3) * 0.1) for x in range(grid + 1) for y in range(grid + 1)]
    tris = []
    for x in range(grid):
        for y in range(grid):
            a = x * (grid + 1) + y
            tris += [(a, a + grid + 1, a + 1), (a + 1, a + grid + 1, a + grid + 2)]
    body = _mesh(1, pts, tris, scale=2)
    finest = level.decode_mesh(body)
    assert len(finest[1]) > mapexport.PROP_TRIANGLES
    shapes, names = mapexport.kind_shapes(body, finest)
    assert names == ["lod0", "simplified"] and len(shapes[1][1]) < len(shapes[0][1])
    # In the viewer's frame: (x, z, -y), turned, not mirrored.
    assert np.allclose(shapes[0][0][:, 1].max(), np.asarray(finest[0])[:, 2].max())
    assert np.allclose(shapes[0][0][:, 2].min(), -np.asarray(finest[0])[:, 1].max())
