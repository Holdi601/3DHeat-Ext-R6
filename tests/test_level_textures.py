"""Textured levels: texture coordinates and material slots of a level mesh, cut-out alphas, and the level file."""

from __future__ import annotations

import json
import struct

import numpy as np

from heat3d_ext_r6.maps import glb, level, levelpaint, mapexport

WORLD_ID = 0x5E00000002


def _resource(kind: int, rid: int, payload: bytes) -> bytes:
    body = struct.pack("<IQ", kind, rid) + payload
    return struct.pack("<HH", 4, 2) + b"meta" + struct.pack("<I", len(body)) + body


def _mesh(rid: int, points, uv, lods_slots: list[tuple[list[tuple[int, int, int]], int]], scale: int = 8) -> bytes:
    """
    A clustered mesh in the 24-byte layout: int16 positions, three 4-byte streams, then the texture coordinates as
    half floats; one level of detail, a submesh per (triangles, material slot).
    """
    n = len(points)
    q = np.round(np.array(points) * 32768 / scale).astype(np.int16)
    verts = np.c_[q, np.full(n, scale, np.int16)].astype("<i2").tobytes()
    verts += b"\x11" * (n * 12) + np.asarray(uv, "<f2").tobytes()
    index, table, at = b"", b"", 0
    for tris, slot in lods_slots:
        clusters = -(-len(tris) // level.CLUSTER)
        index += np.array(list(tris) + [tris[-1]] * (clusters * level.CLUSTER - len(tris)), dtype="<u2").tobytes()
        table += struct.pack("<9I", 0, 0, n, at, clusters, slot, 0, 0, 0)
        at += clusters
    words = [level.MESH, 0, 0, 0xFC9E1595, 0, 0x14, 1, 24, len(verts), len(index)] + [0] * 14
    words[17], words[19] = 1, len(lods_slots)
    return _resource(level.MESH, rid, struct.pack("<24I", *words) + verts + index + table)


QUAD = [(0, 0, 0), (2, 0, 0), (2, 0, 3), (0, 0, 3)]
UV = [(0, 0), (4, 0), (4, 3), (0, 3)]  # a wall's texture repeating 4 times along it, 3 times up it


def test_texture_coordinates_and_slots():
    body = _mesh(1, QUAD, UV, [([(0, 1, 2)], 0), ([(0, 2, 3)], 1)])
    pos, tris, slots = level.decode_mesh_slots(body)
    assert tris.tolist() == [[0, 1, 2], [0, 2, 3]] and slots.tolist() == [0, 1]
    assert np.allclose(level.texcoords(body), UV)
    # The slot filter is unchanged.
    assert level.decode_mesh(body, slots={1})[1].tolist() == [[0, 2, 3]]
    # Another vertex layout has no coordinates read from it.
    other = bytearray(body)
    at = level.head(bytes(other))[2]
    struct.pack_into("<I", other, at + 12 + 28, 36)
    assert level.texcoords(bytes(other)) is None


def test_cut_out_only_where_the_alpha_is_an_outline():
    leaves = np.where(np.random.default_rng(1).random((64, 64)) < 0.3, 255, 0).astype(np.uint8)
    blend = np.tile(np.linspace(0, 255, 64).astype(np.uint8), (64, 1))  # a blend mask or a height: all greys
    solid = np.full((64, 64), 255, np.uint8)
    assert levelpaint.cut_out(5, leaves) and not levelpaint.cut_out(5, blend) and not levelpaint.cut_out(5, solid)
    assert levelpaint.cut_out(3, leaves) and not levelpaint.cut_out(3, solid)


def test_glass_keeps_its_own_material():
    w = glb.Writer()
    w.plain("wall")
    g = w.glass()
    assert g == 1 and w.materials[g]["name"] == "glass" and w.glass() == g


class _Paint:
    """A stand-in for `levelpaint.LevelPaint` with one known material per id: textured, or not (None)."""

    size, failed = 64, {}

    def __init__(self, textured: set[int]):
        self.ids, self._made, self.textured = textured, {}, 0

    def material(self, w, material):
        if material not in self._made:
            self._made[material] = None
            if material in self.ids:
                self._made[material] = w.textured(f"{material:x}", w.image(b"jpeg", "image/jpeg"))
                self.textured += 1
        return self._made[material]

    def mean(self, w, material):
        return (0.2, 0.3, 0.4) if material in self.ids else None


def _write(folder, name, resources):
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    for i, (rid, kind, body) in enumerate(resources):
        f = f"{0x1000 * (i + 1):08x}_{rid:016x}.bin"
        (folder / f).write_bytes(body)
        entries.append({"entry": f"{0x1000 * (i + 1):x}",
                        "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "size": len(body), "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": name, "complete": True, "entries": entries}))


def test_level_drawn_with_its_materials(tmp_path):
    root = tmp_path / "unpacked"
    brick, bare = 0x500401, 0x500402
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, QUAD, UV, [([(0, 1, 2)], 0), ([(0, 2, 3)], 1)])),
    ])
    wrapper = _resource(level.WRAPPER, 0x500201, struct.pack("<QIQQ", 0x500101, 1, brick, bare))
    matrix = np.eye(4)
    entity = _resource(level.ENTITY, 0x500301, struct.pack("<I", level.ENTITY) + matrix.astype("<f4").tobytes()
                       + b"\x01\x02" + b"\xf8\xfb" + struct.pack("<Q", 0x500201))
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, wrapper),
        (0x500301, level.ENTITY, entity),
        (brick, level.MATERIAL, _resource(level.MATERIAL, brick, b"\x00" * 12)),
        (bare, level.MATERIAL, _resource(level.MATERIAL, bare, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    out = tmp_path / "levels"
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", out, "pvp04_clubhouse",
                           paint=_Paint({brick}))
    assert info["textures"]["materials"] == 1
    doc, blob = glb.read(out / "r6_Clubhouse.glb")
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    textured = [p for p in prims if "material" in p]
    assert len(prims) == 2 and len(textured) == 1
    assert doc["materials"][textured[0]["material"]]["name"] == f"{brick:x}"
    assert np.allclose(glb.accessor(doc, blob, textured[0]["attributes"]["TEXCOORD_0"]), UV)
    assert doc["samplers"][0]["wrapS"] == 10497  # repeating along the wall
    # Without paint the same level is untextured, as before.
    plain = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "plain", "pvp04_clubhouse")
    doc2, _ = glb.read(tmp_path / "plain" / "r6_Clubhouse.glb")
    assert plain["textures"] is None and "images" not in doc2
    assert all("TEXCOORD_0" not in p["attributes"] for m in doc2["meshes"] for p in m["primitives"])


def test_entity_draws_its_own_material_in_place_of_the_models(tmp_path):
    root = tmp_path / "unpacked"
    stand_in, drawn = 0x500401, 0x500403  # "OVERRIDE ME" in the model, the entity's own material drawn instead
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, QUAD, UV, [([(0, 1, 2), (0, 2, 3)], 0)])),
    ])
    wrapper = _resource(level.WRAPPER, 0x500201, struct.pack("<QIQ", 0x500101, 1, stand_in))
    entity = _resource(level.ENTITY, 0x500301, struct.pack("<I", level.ENTITY) + np.eye(4).astype("<f4").tobytes()
                       + b"\x01\x02" + b"\xf8\xfb" + struct.pack("<Q", 0x500201)
                       + b"\x00" * 6 + level.OVERRIDE + struct.pack("<QQ", stand_in, drawn))
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, wrapper),
        (0x500301, level.ENTITY, entity),
        (stand_in, level.MATERIAL, _resource(level.MATERIAL, stand_in, b"\x00" * 12)),
        (drawn, level.MATERIAL, _resource(level.MATERIAL, drawn, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    placed = level.placements(lib, root / "datapc64_pvp04_clubhouse_mod")
    assert placed[0].swap == {stand_in: drawn}
    out = tmp_path / "levels"
    mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", out, "pvp04_clubhouse",
                    paint=_Paint({stand_in, drawn}))
    doc, _ = glb.read(out / "r6_Clubhouse.glb")
    assert [m["name"] for m in doc["materials"]] == [f"{drawn:x}"]
