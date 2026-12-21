"""The map builder on a synthetic unpacked archive: meshes, a wrapper, a breakable group, entities, a world."""

from __future__ import annotations

import json
import struct

import numpy as np

from heat3d_ext_r6.maps import glb, level, mapexport

WORLD_ID = 0x5E00000001


def _resource(kind: int, rid: int, payload: bytes) -> bytes:
    body = struct.pack("<IQ", kind, rid) + payload
    return struct.pack("<HH", 4, 2) + b"meta" + struct.pack("<I", len(body)) + body


def _mesh(rid: int, points: list[tuple[float, float, float]], tris: list[tuple[int, int, int]], scale: int = 4) -> bytes:
    """A mesh the way the banks store it: int16 x, y, z and a per-vertex scale s (position = xyz * s / 32768)."""
    q = np.round(np.array(points) * 32768 / scale).astype(np.int16)
    verts = np.c_[q, np.full(len(q), scale, np.int16)]
    stride = 24
    vbytes = len(points) * stride
    vertex_block = verts.astype("<i2").tobytes() + b"\x00" * (vbytes - verts.nbytes)
    # Padded the way the game pads: whole groups of triangles, the last one repeated.
    padded = list(tris) + [tris[-1]] * 2
    index_block = np.array(padded, dtype="<u2").tobytes()
    words = [level.MESH, 0, 0, 0xFC9E1595, 0, 0x14, 1, stride, vbytes, len(index_block)] + [0] * 14
    return _resource(level.MESH, rid, struct.pack("<24I", *words) + vertex_block + index_block)


def _entity(rid: int, matrix: np.ndarray, *holders: int) -> bytes:
    # kind, id, kind again, the matrix (row-vector form, translation in the last row), then components naming holders.
    payload = struct.pack("<I", level.ENTITY) + matrix.astype("<f4").tobytes() + b"\x01\x02" + \
        b"".join(b"\xf8\xfb" + struct.pack("<Q", h) for h in holders)
    return _resource(level.ENTITY, rid, payload)


def _write(folder, name, resources):
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    for i, (rid, kind, body) in enumerate(resources):
        f = f"{0x1000 * (i + 1):08x}_{rid:016x}.bin"
        (folder / f).write_bytes(body)
        entries.append({"entry": f"{0x1000 * (i + 1):x}",
                        "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "size": len(body), "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": name, "complete": True, "entries": entries}))


def _world(tmp_path):
    root = tmp_path / "unpacked"
    floor = [(-5, -5, 0), (5, -5, 0), (5, 5, 0), (-5, 5, 0)]
    wall = [(0, 0, 0), (0, 2, 0), (0, 2, 3), (0, 0, 3)]
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, floor, [(0, 1, 2), (0, 2, 3)], scale=8)),
        (0x500102, level.MESH, _mesh(0x500102, wall, [(0, 1, 2), (0, 2, 3)], scale=8)),
        # A 30 m ground plate: its material names no texture.
        (0x500103, level.MESH, _mesh(0x500103, [(-15, -15, 0), (15, -15, 0), (15, 15, 0)], [(0, 1, 2)], scale=16)),
    ])
    move = np.eye(4)
    move[3, :3] = (-60.0, 90.0, 0.4)
    wall_at = np.eye(4)
    wall_at[3, :3] = (-58.0, 88.0, 0.4)
    wrapper = _resource(level.WRAPPER, 0x500201, b"\x00" * 9 + struct.pack("<Q", 0x500101))
    group = _resource(level.GROUP, 0x500202, b"\x00" * 5 + struct.pack("<Q", 0x500102))
    volume = _resource(level.WRAPPER, 0x500203, struct.pack("<QIQ", 0x500103, 1, 0x500401))
    material = _resource(level.MATERIAL, 0x500401, b"\x00" * 12)
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, wrapper),
        (0x500202, level.GROUP, group),
        (0x500301, level.ENTITY, _entity(0x500301, move, 0x500201)),
        (0x500302, level.ENTITY, _entity(0x500302, wall_at, 0x500202, 0x500202)),
        (0x500203, level.WRAPPER, volume),
        (0x500401, level.MATERIAL, material),
        (0x500303, level.ENTITY, _entity(0x500303, move, 0x500203)),
    ])
    return root


def test_mesh_decode_scale_and_padding(tmp_path):
    body = _mesh(1, [(0, 0, 0), (1.5, 0, 0), (0, -2.25, 1)], [(0, 1, 2)])
    pos, tris = level.decode_mesh(body)
    assert np.allclose(pos, [(0, 0, 0), (1.5, 0, 0), (0, -2.25, 1)], atol=1e-3)
    assert tris.tolist() == [[0, 1, 2]]  # the padding repeats are gone


def test_placements_and_level(tmp_path):
    root = _world(tmp_path)
    lib = level.Library(root)
    placed = level.placements(lib, root / "datapc64_pvp04_clubhouse_mod")
    assert {(p.entity, p.mesh, p.group) for p in placed} == {(0x500301, 0x500101, False), (0x500302, 0x500102, True),
                                                             (0x500303, 0x500103, False)}
    out = tmp_path / "levels"
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", out, "pvp04_clubhouse")
    assert info["world_id"] == WORLD_ID and info["breakable_parts"] == 1 and info["plates"] == 1
    assert info["ground_triangles"] == 3 and info["structure_triangles"] == 2  # the plate is ground too
    doc, blob = glb.read(out / "r6_Clubhouse.glb")
    names = sorted(n["name"] for n in doc["nodes"])
    assert names == [f"ground:r6 Clubhouse @{WORLD_ID}", f"ground:r6 Clubhouse @{WORLD_ID} plate",
                     f"structure:r6 Clubhouse @{WORLD_ID} breakable {0x500302}"]
    # The floor lands where the entity put it, in the viewer's frame (x, z, y).
    node = next(n for n in doc["nodes"] if n["name"] == f"ground:r6 Clubhouse @{WORLD_ID}")
    m = np.array(node["matrix"]).reshape(4, 4).T
    local = glb.accessor(doc, blob, doc["meshes"][node["mesh"]]["primitives"][0]["attributes"]["POSITION"])
    world = (np.c_[local, np.ones(len(local))] @ m.T)[:, :3]
    assert np.allclose(world.min(0), (-65, 0.4, 85), atol=1e-3) and np.allclose(world.max(0), (-55, 0.4, 95), atol=1e-3)
    wall = next(n for n in doc["nodes"] if "breakable" in n["name"])
    assert wall["extras"]["r6"] == {"entity": str(0x500302), "group": "500202", "mesh": "500102"}
    saved = json.loads((out / "r6_Clubhouse.json").read_text())
    assert saved["breakables"][0]["min"] == [-58.0, 88.0, 0.4] and saved["breakables"][0]["max"] == [-58.0, 90.0, 3.4]
    assert saved["breakables"][0]["shape"] == "wall"  # 2 m across, no thickness, 3 m high
    assert mapexport.shape_of([2.0, 0.2, 3.0]) == "wall" and mapexport.shape_of([1.2, 1.0, 0.1]) == "floor"


def _clustered(rid: int, points, lods: list[list[tuple[int, int, int]]], scale: int = 8) -> bytes:
    """A mesh in clusters of 64 triangles, every level of detail in one index buffer, with the table of them behind it."""
    q = np.round(np.array(points) * 32768 / scale).astype(np.int16)
    verts = np.c_[q, np.full(len(q), scale, np.int16)].astype("<i2").tobytes()
    index, table, at = b"", b"", 0
    for tris in lods:
        clusters = -(-len(tris) // level.CLUSTER)
        index += np.array(list(tris) + [tris[-1]] * (clusters * level.CLUSTER - len(tris)), dtype="<u2").tobytes()
        table += struct.pack("<9I", 0, 0, len(points), at, clusters, 0, 0, 0, 0)
        at += clusters
    words = [level.MESH, 0, 0, 0xFC9E1595, 0, 0x14, 1, 8, len(verts), len(index)] + [0] * 14
    words[6], words[17], words[19] = 1, len(lods), 1
    return _resource(level.MESH, rid, struct.pack("<24I", *words) + verts + index + table)


def test_only_the_finest_level_of_detail_is_drawn():
    # A chair of four faces whose coarse shape is one big flat sheet over it.
    points = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1)]
    fine, coarse = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)], [(0, 1, 2)]
    body = _clustered(0x500111, points, [fine, coarse])
    assert level.levels(body) == 2
    assert level.decode_mesh(body)[1].tolist() == [list(t) for t in fine]
    assert level.decode_mesh(body, 1)[1].tolist() == [[0, 1, 2]]
    assert level.levels(_mesh(1, points, fine)) == 1


def test_what_the_game_never_shows_is_left_out(tmp_path):
    root = _world(tmp_path)
    folder = root / "datapc64_pvp04_clubhouse_mod"
    index = json.loads((folder / "index.json").read_text())
    extra = [
        # A storey-wide sheet on the volume shader, and a helper shape drawn with a built-in material.
        (0x500501, level.SHADER, _resource(level.SHADER, next(iter(level.VOLUME_SHADERS)), b"")),
        (0x500402, level.MATERIAL, _resource(level.MATERIAL, 0x500402, b"\x00" * 5 +
                                             struct.pack("<Q", next(iter(level.VOLUME_SHADERS))))),
        (0x500204, level.WRAPPER, _resource(level.WRAPPER, 0x500204, struct.pack("<QIQ", 0x500103, 1, 0x500402))),
        (0x500304, level.ENTITY, _entity(0x500304, np.eye(4), 0x500204)),
        (0xBDF, level.MATERIAL, _resource(level.MATERIAL, 0xBDF, b"")),
        (0x500205, level.WRAPPER, _resource(level.WRAPPER, 0x500205, struct.pack("<QIQ", 0x500101, 1, 0xBDF))),
        (0x500305, level.ENTITY, _entity(0x500305, np.eye(4), 0x500205)),
    ]
    for i, (rid, kind, body) in enumerate(extra):
        real = next(iter(level.VOLUME_SHADERS)) if kind == level.SHADER else rid
        f = f"extra{i}.bin"
        (folder / f).write_bytes(body)
        index["entries"].append({"entry": f"e{i}", "resources": [{"id": f"{real:x}", "kind": f"{kind:08x}",
                                                                  "size": len(body), "file": f}]})
    (folder / "index.json").write_text(json.dumps(index))
    info = mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "levels", "pvp04_clubhouse")
    assert info["removed"] == {"volume": 1, "engine helper": 1}
    assert info["ground_triangles"] == 3 and info["structure_triangles"] == 2  # as without them


def test_a_breakable_object_is_its_whole_not_its_pieces_too():
    top = [(0.0, 0, 1), (2, 0, 1), (2, 1, 1), (0, 1, 1)]
    leg = [(0.0, 0, 0), (0.1, 0, 0), (0, 0, 1)]
    table = (np.array(top + leg, float), np.array([(0, 1, 2), (0, 2, 3), (4, 5, 6)]))
    half = (np.array(top + [(1.0, 0, 0.9)], float), np.array([(0, 1, 2), (0, 1, 4)]))  # a face of the table and its broken edge
    splinter = (np.array([(0.0, 0, 1), (2, 0, 1), (1, 0, 0.9)]), np.array([(0, 2, 1)]))  # of the half, not of the table
    book = (np.array([(0.5, 0.5, 0.5), (0.6, 0.5, 0.5), (0.5, 0.6, 0.6)]), np.array([(0, 1, 2)]))
    assert level.fragments({1: table, 2: half, 4: book}) == {2}
    assert level.fragments({1: table, 2: half, 3: splinter}) == {2, 3}
    assert level.fragments({1: table}) == set()


def test_nothing_is_drawn_twice_in_one_place(tmp_path):
    root = _world(tmp_path)
    folder = root / "datapc64_pvp04_clubhouse_mod"
    index = json.loads((folder / "index.json").read_text())
    move = np.eye(4)
    move[3, :3] = (-60.0, 90.0, 0.4)
    both = _mesh(0x500104, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 1), (0, 1, 2)])
    beside = np.eye(4)
    beside[3, :3] = (-70.0, 90.0, 0.4)
    extra = [
        (0x500306, level.ENTITY, _entity(0x500306, move, 0x500201)),  # the floor again
        (0x500104, level.MESH, both),
        (0x500206, level.WRAPPER, _resource(level.WRAPPER, 0x500206, b"\x00" * 9 + struct.pack("<Q", 0x500104))),
        (0x500307, level.ENTITY, _entity(0x500307, beside, 0x500206)),
    ]
    for i, (rid, kind, body) in enumerate(extra):
        (folder / f"twice{i}.bin").write_bytes(body)
        index["entries"].append({"entry": f"t{i}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "size": len(body), "file": f"twice{i}.bin"}]})
    (folder / "index.json").write_text(json.dumps(index))
    info = mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "levels", "pvp04_clubhouse")
    assert info["removed"] == {"placed twice": 1}
    # The face written from both sides once, and as ground: the side that looks up.
    assert info["ground_triangles"] == 4 and info["structure_triangles"] == 2


def test_a_soft_walls_face_is_its_groups_own_shape():
    def rec(kind: bytes, payload: bytes) -> bytes:
        return b"\x07\x00\xf8\xfb" + bytes(4) + kind + payload

    # The wall's own plane: u along y, v up, 0.1 m off the entity.
    frame = np.eye(4)
    frame[:3, :3] = [[0, 1, 0], [0, 0, 1], [1, 0, 0]]
    frame[3, :3] = (0.1, 0, 0)
    body = b"\x00" * 40 + frame.astype("<f4").tobytes()
    for uv in ((0, 0), (2, 0), (2, 3), (0, 3)):
        body += rec(level._VERTEX, struct.pack("<2f", *uv))
    body += rec(level._LIST, struct.pack("<2I", 0, 2))
    for t in ((0, 1, 2), (0, 2, 3)):
        body += rec(level._TRIANGLE, struct.pack("<3H", *t))
    pos, tris = level.sheet(body)
    assert np.allclose(pos, [(0.1, 0, 0), (0.1, 2, 0), (0.1, 2, 3), (0.1, 0, 3)])
    assert len(tris) == 4  # both sides
    assert level.sheet(b"\x00" * 300) is None


def test_map_names():
    assert mapexport.map_of("datapc64_pvp04_clubhouse_mod.forge") == ("Clubhouse", "pvp04_clubhouse")
    assert mapexport.map_of("datapc64_pvp04_clubhouse_mod_set01_bnk_gidata.forge") is None
    assert mapexport.map_of("datapc64_merged_bnk_mesh") is None
    assert mapexport.file_stem("Kafe Dostoyevsky") == "r6_Kafe-Dostoyevsky"


def test_map_cli_on_unpacked(tmp_path):
    root = _world(tmp_path)
    out = tmp_path / "levels"
    assert mapexport.main(["--all", "--unpacked", str(root), "--out", str(out)]) == 0
    assert (out / "r6_Clubhouse.glb").exists() and (out / "MAPS.DONE").exists()
    # A second run keeps what is built.
    assert mapexport.main(["--all", "--unpacked", str(root), "--out", str(out)]) == 0
    assert "have  Clubhouse" in (out / "map.log").read_text()


def test_simplify_keeps_the_shape_with_fewer_triangles():
    # A dense 2 m x 2 m sheet, 80 x 80 quads (12,800 triangles), bent into a ridge.
    n = 81
    xs, ys = np.meshgrid(np.linspace(0, 2, n), np.linspace(0, 2, n))
    pos = np.c_[xs.ravel(), ys.ravel(), 0.3 * np.abs(xs.ravel() - 1)].astype(np.float32)
    quads = [(i * n + j, i * n + j + 1, (i + 1) * n + j + 1, (i + 1) * n + j) for i in range(n - 1) for j in range(n - 1)]
    tris = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))], dtype=np.int32)
    p, t = mapexport.simplify(pos, tris)
    assert len(t) <= len(tris) // 8 and len(t) > 0
    assert np.allclose(p.min(0), pos.min(0), atol=0.05) and np.allclose(p.max(0), pos.max(0), atol=0.05)


def test_alignment_on_a_synthetic_level(tmp_path):
    from heat3d_ext_r6.maps import alignment

    root = _world(tmp_path)
    out = tmp_path / "levels"
    mapexport.build(level.Library(root), root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", out, "pvp04_clubhouse")
    tris, breakable = alignment.triangles(out / "r6_Clubhouse.glb")
    # Back in the replays' frame: the floor at z = 0.4 around (-60, 90), the wall a breakable.
    floor = tris[~breakable]
    assert np.allclose(floor[:, :, 2], 0.4, atol=1e-4) and np.allclose(floor[:, :, :2].mean((0, 1)), (-60, 90), atol=1e-3)
    assert breakable.sum() == 3  # the wall's two triangles and the plate's one
    feet = np.array([[-60.0, 90.0, 0.45], [-62.0, 91.0, 0.4], [-80.0, 90.0, 0.4]])
    grid = alignment.Grid(tris, feet)
    h, _ = grid.heights(-60.0, 90.0)
    assert np.allclose(h, 0.4, atol=1e-4) and len(h) >= 1
    assert len(grid.heights(-80.0, 90.0)[0]) == 0


def test_game_folder_is_the_one_given(tmp_path, monkeypatch):
    from heat3d_ext_r6 import install

    game = tmp_path / "game"
    game.mkdir()
    monkeypatch.delenv("HEAT3D_R6_GAME", raising=False)
    assert install.game_folder(game) is None  # no archives in it
    (game / "datapc64.forge").write_bytes(b"scimitar\x00")
    assert install.game_folder(game) == game
    assert install.game_folder() is None  # nothing given, nothing searched
    monkeypatch.setenv("HEAT3D_R6_GAME", str(game))
    assert install.game_folder() == game


def test_oodle_only_from_the_path_given(tmp_path, monkeypatch):
    import pytest

    from heat3d_ext_r6.maps import oodle

    monkeypatch.delenv("HEAT3D_OODLE", raising=False)
    monkeypatch.setattr(oodle, "_lib", None)
    with pytest.raises(oodle.OodleUnavailable):
        oodle.load()
    not_a_dll = tmp_path / "oo2core_9_win64.dll"
    not_a_dll.write_bytes(b"MZ" + b"\x00" * 200)
    with pytest.raises(oodle.OodleUnavailable):
        oodle.load(not_a_dll)


def test_templates_site_objects_and_engine_shapes_are_not_the_maps(tmp_path):
    root = _world(tmp_path)
    folder = root / "datapc64_pvp04_clubhouse_mod"
    other = root / "datapc64_pvp08_bank_mod"
    other.mkdir()
    index = json.loads((folder / "index.json").read_text())
    before = mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "before", "pvp04_clubhouse")
    at = np.eye(4)
    at[3, :3] = (1.0, 0.5, 0.0)
    site = min(level.SITE_OBJECTS)
    mesh = _mesh(0x500104, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    extra = [
        (0x500104, level.MESH, mesh),
        (0x500206, level.WRAPPER, _resource(level.WRAPPER, 0x500206, b"\x00" * 9 + struct.pack("<Q", 0x500104))),
        (0x400001, level.ENTITY, _entity(0x400001, at, 0x500206)),  # in every map's archive: the engine's template
        (site, level.WRAPPER, _resource(level.WRAPPER, site, b"\x00" * 9 + struct.pack("<Q", 0x500104))),
        (0x500308, level.ENTITY, _entity(0x500308, at, site)),  # a bomb of one of the sites
        (0xE23, level.MESH, _mesh(0xE23, [(0, 0, 0), (9, 0, 0), (0, 9, 0)], [(0, 1, 2)])),
        (0x500207, level.GROUP, _resource(level.GROUP, 0x500207, b"\x00" * 9 + struct.pack("<Q", 0xE23))),
        (0x500309, level.ENTITY, _entity(0x500309, at, 0x500207)),  # a breakable group naming an engine shape
    ]
    for i, (rid, kind, body) in enumerate(extra):
        (folder / f"more{i}.bin").write_bytes(body)
        entry = {"entry": f"m{i}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "size": len(body), "file": f"more{i}.bin"}]}
        index["entries"].append(entry)
        if rid == 0x400001:
            (other / f"more{i}.bin").write_bytes(body)
            (other / "index.json").write_text(json.dumps({**index, "entries": [entry]}))
    (folder / "index.json").write_text(json.dumps(index))
    info = mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "levels", "pvp04_clubhouse")
    assert info["removed"] == {**before["removed"], "template": 1, "site object": 1, "engine helper": before["removed"].get("engine helper", 0) + 1}
    assert info["placements"] == before["placements"]


def test_a_rock_of_the_surroundings_ends_at_the_building():
    # A cone, 40 m across and high, against a shell of the same size with straight walls.
    ring = [(20 * np.cos(a), 20 * np.sin(a), 0.0) for a in np.linspace(0, 2 * np.pi, 12, endpoint=False)]
    pos = np.array([*ring, (0, 0, 40.0)], dtype=np.float32)
    tris = np.array([(i, (i + 1) % 12, 12) for i in range(12)])
    assert level.is_landscape(pos, tris)
    assert not level.is_landscape(pos * 0.2, tris)
    box = np.array([(x, y, z) for x in (0, 40) for y in (0, 40) for z in (0, 40)], dtype=np.float32)
    assert not level.is_landscape(box, np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1)]))
    # The building: 10 x 10 m, 6 m high. A face through it is cut, one beside or above it is not.
    hull = level.Hull(np.array([(x, y, z) for x in (0, 10) for y in (0, 10) for z in (0, 6)] + [(5, 5, 3)], dtype=np.float64))
    assert len(hull.outline) == 4
    faces = np.array([[(-5, 5, 2), (15, 5, 2), (5, 5, 5)], [(12, 0, 2), (20, 0, 2), (12, 9, 2)], [(0, 0, 9), (9, 0, 9), (0, 9, 9)]], dtype=np.float64)
    assert hull.cuts(faces).tolist() == [True, False, False]


def test_a_levels_file_holds_each_corner_once():
    w = glb.Writer()
    acc = w.positions(np.zeros((3, 3), np.float32))
    mesh = w.mesh("small", acc, np.array([[0, 1, 2]]))
    prim = w.meshes[mesh]["primitives"][0]
    assert w.accessors[prim["indices"]]["componentType"] == 5123
    big = w.positions(np.zeros((70000, 3), np.float32))
    prim = w.meshes[w.mesh("big", big, np.array([[0, 1, 69999]]))]["primitives"][0]
    assert w.accessors[prim["indices"]]["componentType"] == 5125


def test_corners_of_coarser_detail_and_turned_copies_are_not_stored(tmp_path):
    root = _world(tmp_path)
    folder = root / "datapc64_pvp04_clubhouse_mod"
    index = json.loads((folder / "index.json").read_text())
    pool = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (7, 7, 7), (8, 8, 8)]  # the last two: another level of detail's
    extra = [
        (0x500104, level.MESH, _mesh(0x500104, pool, [(0, 1, 2)])),
        (0x500206, level.WRAPPER, _resource(level.WRAPPER, 0x500206, b"\x00" * 9 + struct.pack("<Q", 0x500104))),
    ]
    upside = np.diag([1.0, -1.0, -1.0, 1.0])
    for i, turn in enumerate((np.eye(4), upside)):
        at = turn.copy()
        at[3, :3] = (-60.0 - 3 * i, 90.0, 0.4)
        extra.append((0x500310 + i, level.ENTITY, _entity(0x500310 + i, at, 0x500206)))
    for i, (rid, kind, body) in enumerate(extra):
        (folder / f"pool{i}.bin").write_bytes(body)
        index["entries"].append({"entry": f"p{i}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "size": len(body), "file": f"pool{i}.bin"}]})
    (folder / "index.json").write_text(json.dumps(index))
    mapexport.build(level.Library(root), folder, "Clubhouse", tmp_path / "levels", "pvp04_clubhouse")
    doc, _ = glb.read(tmp_path / "levels" / "r6_Clubhouse.glb")
    own = [m["primitives"][0]["attributes"]["POSITION"] for m in doc["meshes"] if m["name"].startswith("500104 ")]
    assert len(own) == 2 and len(set(own)) == 1  # turned up and down: ground and structure, one set of corners
    assert doc["accessors"][own[0]]["count"] == 3
