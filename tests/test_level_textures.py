"""Textured levels: texture coordinates and material slots of a level mesh, cut-out alphas, and the level file."""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

from heat3d_ext_r6.maps import glb, level, levelpaint, mapexport

WORLD_ID = 0x5E00000002


def _resource(kind: int, rid: int, payload: bytes) -> bytes:
    body = struct.pack("<IQ", kind, rid) + payload
    return struct.pack("<HH", 4, 2) + b"meta" + struct.pack("<I", len(body)) + body


def _mesh(rid: int, points, uv, lods_slots: list[tuple[list[tuple[int, int, int]], int]], scale: int = 8,
          alpha=None) -> bytes:
    """
    A clustered mesh in the 24-byte layout: int16 positions, three 4-byte streams, then the texture coordinates as
    half floats; one level of detail, a submesh per (triangles, material slot).
    """
    n = len(points)
    q = np.round(np.array(points) * 32768 / scale).astype(np.int16)
    verts = np.c_[q, np.full(n, scale, np.int16)].astype("<i2").tobytes()
    colour = np.full((n, 4), 0x11, np.uint8)
    if alpha is not None:
        colour[:, 3] = alpha  # the vertex colour's alpha: its share of a two-layer material's first layer
    verts += b"\x11" * (n * 8) + colour.tobytes() + np.asarray(uv, "<f2").tobytes()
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
    struct.pack_into("<I", other, at + 12 + 28, 32)
    assert level.texcoords(bytes(other)) is None


def test_a_rows_place_names_its_material_not_its_slot_word():
    # A tree whose rows say slots 1 then 0: its wrapper names the materials in the rows' order (the trunk's row
    # first, its bark first), so the first row's triangles are drawn with the first material.
    body = _mesh(1, QUAD, UV, [([(0, 1, 2)], 1), ([(0, 2, 3)], 0)])
    _, tris, slots = level.decode_mesh_slots(body)
    assert tris.tolist() == [[0, 1, 2], [0, 2, 3]] and slots.tolist() == [0, 1]
    assert level.decode_mesh(body, slots={0})[1].tolist() == [[0, 1, 2]]
    # A slot word past the materials (three rows saying 0, 2, 3) still finds the third material.
    three = _mesh(2, QUAD, UV, [([(0, 1, 2)], 0), ([(0, 2, 3)], 2), ([(1, 2, 3)], 3)])
    assert level.decode_mesh_slots(three)[2].tolist() == [0, 1, 2]


def _small_prop(rid: int, points, uv, stride: int) -> bytes:
    """A mesh in the 36- or 40-byte layout: float32 positions, three 4-byte streams, the texture coordinates as half
    floats, then (40 bytes) a second set, then a colour."""
    n = len(points)
    verts = np.asarray(points, "<f4").tobytes() + b"\x11" * (n * 12) + np.asarray(uv, "<f2").tobytes()
    verts += b"\x22" * (n * (stride - 32)) + b"\xff\x00\x00\x00" * n
    index = np.array([0, 1, 2, 0, 2, 3] + [3, 3, 3] * (level.CLUSTER - 2), dtype="<u2").tobytes()
    table = struct.pack("<9I", 0, 0, n, 0, 1, 0, 0, 0, 0)
    words = [level.MESH, 0, 0, 0xFC9E1595, 0, 0x14, 1, stride, len(verts), len(index)] + [0] * 14
    words[17], words[19] = 1, 1
    return _resource(level.MESH, rid, struct.pack("<24I", *words) + verts + index + table)


def test_small_props_have_float_positions_and_their_coordinates():
    # A cup-sized prop: read as int16 positions it was kilometres across, and left out as too far.
    cup = [(0, 0, 0), (0.08, 0, 0), (0.08, 0, 0.12), (0, 0, 0.12)]
    for stride in (36, 40):
        body = _small_prop(2, cup, UV, stride)
        pos, tris = level.decode_mesh(body)
        assert np.allclose(pos, cup, atol=1e-6) and tris.tolist() == [[0, 1, 2], [0, 2, 3]]
        assert np.allclose(level.texcoords(body), UV)


def test_cut_out_only_where_the_alpha_is_an_outline():
    leaves = np.where(np.random.default_rng(1).random((64, 64)) < 0.3, 255, 0).astype(np.uint8)
    blend = np.tile(np.linspace(0, 255, 64).astype(np.uint8), (64, 1))  # a blend mask or a height: all greys
    solid = np.full((64, 64), 255, np.uint8)
    assert levelpaint.cut_out(5, leaves) and not levelpaint.cut_out(5, blend) and not levelpaint.cut_out(5, solid)
    assert levelpaint.cut_out(3, leaves) and not levelpaint.cut_out(3, solid)
    # A decal's alpha is its coverage, soft or not: outlined at one half, never drawn as its whole rectangle.
    assert levelpaint.cut_out(5, blend, decal=True) and not levelpaint.cut_out(5, solid, decal=True)


def test_glass_keeps_its_own_material():
    w = glb.Writer()
    w.plain("wall")
    g = w.glass()
    assert g == 1 and w.materials[g]["name"] == "glass" and w.glass() == g


class _Paint:
    """A stand-in for `levelpaint.LevelPaint` with one known material per id: textured, or not (None)."""

    size, failed = 64, {}

    def __init__(self, textured: set[int], cuts: set[int] = frozenset()):
        self.ids, self.cuts, self._made, self.textured = textured, cuts, {}, 0

    def cut(self, material):
        return material in self.cuts

    def colour_of(self, material):
        return material if material in self.ids else None

    #: Materials with surface maps (`LevelPaint.surfaces`), and the large ones asked for a finer colour.
    surfaced: set[int] = set()

    def surfaces(self, w, material, macro=False):
        if material not in self.surfaced:
            return None
        self.asked = getattr(self, "asked", {}) | {material: macro}
        pbr = {"metallicRoughnessTexture": {"index": w.image(b"mr", "image/jpeg")}}
        if macro:
            pbr["baseColorTexture"] = {"index": w.image(b"fine", "image/jpeg")}
        w.materials.append({"name": f"{material:x}", "pbrMetallicRoughness": pbr,
                            "normalTexture": {"index": w.image(b"normal", "image/jpeg")}})
        return len(w.materials) - 1

    def blends(self, material):
        return material in self.layered

    layered: set[int] = set()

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


def _detailed_prop(tmp_path, cut: bool, glass: bool = False):
    """A level with one prop of more than PROP_TRIANGLES triangles (a 30 x 30 grid of 0.1 m squares), drawn with one
    textured material, a cut-out or not."""
    root = tmp_path / ("glass" if glass else "cut" if cut else "solid") / "unpacked"
    leaves = 0x500401
    k = 31
    pts = [(x * 0.1, y * 0.1, 0.0) for y in range(k) for x in range(k)]
    uv = [(x / 30, y / 30) for y in range(k) for x in range(k)]
    tris = []
    for y in range(k - 1):
        for x in range(k - 1):
            a = y * k + x
            tris += [(a, a + 1, a + k + 1), (a, a + k + 1, a + k)]
    assert len(tris) > mapexport.PROP_TRIANGLES
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, pts, uv, [(tris, 0)])),
    ])
    wrapper = _resource(level.WRAPPER, 0x500201, struct.pack("<QIQ", 0x500101, 1, leaves))
    entity = _resource(level.ENTITY, 0x500301, struct.pack("<I", level.ENTITY) + np.eye(4).astype("<f4").tobytes()
                       + b"\x01\x02" + b"\xf8\xfb" + struct.pack("<Q", 0x500201))
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, wrapper),
        (0x500301, level.ENTITY, entity),
        (leaves, level.MATERIAL, _resource(level.MATERIAL, leaves, b"\x00" * 12
                                           + (struct.pack("<Q", next(iter(level.GLASS_SHADERS))) if glass else b""))),
        *([(next(iter(level.GLASS_SHADERS)), level.SHADER,
            _resource(level.SHADER, next(iter(level.GLASS_SHADERS)), b"\x00" * 12))] if glass else []),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    out = root.parent / "levels"
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", out, "pvp04_clubhouse",
                           paint=_Paint({leaves}, {leaves} if cut else set()))
    doc, _ = glb.read(out / "r6_Clubhouse.glb")
    return info, doc


def test_a_cut_out_prop_is_not_simplified_into_a_solid_sheet(tmp_path):
    # Simplified, a leaf card or a scatter of debris is one solid sheet in one colour (white blotches in the viewer).
    info, doc = _detailed_prop(tmp_path, cut=True)
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    assert info["simplified_meshes"] == 0 and info["kept_cut_out"] == 1
    assert prims and all("TEXCOORD_0" in p["attributes"] for p in prims)
    assert all(not doc["materials"][p["material"]]["name"].endswith("mean") for p in prims)
    # An opaque prop is still simplified, in its material's colour.
    info, doc = _detailed_prop(tmp_path, cut=False)
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    assert info["simplified_meshes"] == 1
    assert all(doc["materials"][p["material"]]["name"].endswith("mean") for p in prims)


def test_a_soft_wall_is_drawn_in_its_materials_colour(tmp_path):
    from test_level import _face

    root = tmp_path / "unpacked"
    plaster, wall = 0x500401, 0x500209
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, QUAD, UV, [([(0, 1, 2), (0, 2, 3)], 0)])),
    ])
    entity = _resource(level.ENTITY, 0x500301, struct.pack("<I", level.ENTITY) + np.eye(4).astype("<f4").tobytes()
                       + b"\x01\x02" + b"\xf8\xfb" + struct.pack("<Q", wall))
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (wall, level.GROUP, _resource(level.GROUP, wall, _face(0.0) + struct.pack("<Q", plaster))),
        (0x500301, level.ENTITY, entity),
        (plaster, level.MATERIAL, _resource(level.MATERIAL, plaster, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "levels",
                           "pvp04_clubhouse", paint=_Paint({plaster}))
    doc, _ = glb.read(tmp_path / "levels" / "r6_Clubhouse.glb")
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    assert info["ground_triangles"] + info["structure_triangles"] > 0
    # Not left untextured (the viewer's white): its material's mean colour.
    assert prims and all(doc["materials"][p["material"]]["name"] == f"{plaster:x} mean" for p in prims)


def _entity(rid: int, holder: int, at=(0.0, 0.0, 0.0)) -> bytes:
    matrix = np.eye(4)
    matrix[3, :3] = at
    return _resource(level.ENTITY, rid, struct.pack("<I", level.ENTITY) + matrix.astype("<f4").tobytes()
                     + b"\x01\x02" + b"\xf8\xfb" + struct.pack("<Q", holder))


def test_a_soft_wall_takes_its_texture_at_the_density_it_has_elsewhere(tmp_path):
    from test_level import _face

    # A brick wall with texture coordinates (QUAD, UV: 2 x 3 m, the texture 4 times along and 3 times up: 1.41
    # repeats a metre over its area), and two soft walls without any: one of the same brick, one of a plaster used
    # nowhere else.
    root = tmp_path / "unpacked"
    brick, plaster, wall, other = 0x500401, 0x500402, 0x500209, 0x50020A
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, QUAD, UV, [([(0, 1, 2), (0, 2, 3)], 0)])),
    ])
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, _resource(level.WRAPPER, 0x500201, struct.pack("<QIQ", 0x500101, 1, brick))),
        (wall, level.GROUP, _resource(level.GROUP, wall, _face(0.0) + struct.pack("<Q", brick))),
        (other, level.GROUP, _resource(level.GROUP, other, _face(0.0) + struct.pack("<Q", plaster))),
        (0x500301, level.ENTITY, _entity(0x500301, 0x500201, (0.0, 8.0, 0.0))),
        (0x500302, level.ENTITY, _entity(0x500302, wall)),
        (0x500303, level.ENTITY, _entity(0x500303, other, (4.0, 0.0, 0.0))),
        (brick, level.MATERIAL, _resource(level.MATERIAL, brick, b"\x00" * 12)),
        (plaster, level.MATERIAL, _resource(level.MATERIAL, plaster, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "levels",
                           "pvp04_clubhouse", paint=_Paint({brick, plaster}))
    assert info["sheet_uv"] == 1 and info["sheet_uv_fallback"] == 1
    doc, blob = glb.read(tmp_path / "levels" / "r6_Clubhouse.glb")
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    names = [doc["materials"][p["material"]]["name"] for p in prims]
    # All three textured (no mean colour), each soft wall at the brick wall's density, its v running down the wall.
    assert sorted(names) == sorted([f"{brick:x}", f"{brick:x}", f"{plaster:x}"])
    for p in prims:
        pos = glb.accessor(doc, blob, p["attributes"]["POSITION"])
        uv = glb.accessor(doc, blob, p["attributes"]["TEXCOORD_0"])
        tris = glb.accessor(doc, blob, p["indices"]).reshape(-1, 3)
        assert np.isclose(level.texel_density(pos, tris, uv), np.sqrt(2), rtol=1e-3)
        up = pos[:, 1]  # the viewer's up
        assert np.corrcoef(up, uv[:, 1])[0, 1] < -0.99 or np.ptp(uv[:, 1]) == np.ptp(UV, axis=0)[1]


def test_a_windows_pane_is_glass(tmp_path):
    from test_level import _face

    # A breakable window's face (a group that is its own shape) with a glass material, whose colour map is a plain
    # white stand-in: drawn see-through, with paint or without, never as a white or grey sheet.
    clear = next(iter(level.GLASS_SHADERS))
    root = tmp_path / "unpacked"
    pane, window = 0x500405, 0x50020B
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [])
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (window, level.GROUP, _resource(level.GROUP, window, _face(0.0) + struct.pack("<Q", pane))),
        (0x500301, level.ENTITY, _entity(0x500301, window)),
        (pane, level.MATERIAL, _resource(level.MATERIAL, pane, b"\x00" * 12 + struct.pack("<Q", clear))),
        (clear, level.SHADER, _resource(level.SHADER, clear, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    for paint, out in ((_Paint({pane}), "textured"), (None, "plain")):
        info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / out,
                               "pvp04_clubhouse", paint=paint)
        doc, _ = glb.read(tmp_path / out / "r6_Clubhouse.glb")
        prims = [p for m in doc["meshes"] for p in m["primitives"]]
        assert info["glass_triangles"] == 2
        assert prims and all(doc["materials"][p["material"]]["alphaMode"] == "BLEND" for p in prims)


@pytest.mark.parametrize("uv, large", [(UV, False), ([(0, 0), (0.1, 0), (0.1, 0.1), (0, 0.1)], True)])
def test_the_surface_maps_go_in_a_file_of_their_own(tmp_path, uv, large):
    # The level of test_level_drawn_with_its_materials, its brick with surface maps: written beside the level, named as
    # the level's material, the level itself unchanged. A wall repeating every metre or so is no large surface; one whose
    # texture runs 25 m is (a rock face): its colour map goes there finer too.
    root = tmp_path / "unpacked"
    brick = 0x500401
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [
        (0x500101, level.MESH, _mesh(0x500101, QUAD, uv, [([(0, 1, 2), (0, 2, 3)], 0)])),
    ])
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, _resource(level.WRAPPER, 0x500201, struct.pack("<QIQ", 0x500101, 1, brick))),
        (0x500301, level.ENTITY, _entity(0x500301, 0x500201)),
        (brick, level.MATERIAL, _resource(level.MATERIAL, brick, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    paint = _Paint({brick})
    paint.surfaced = {brick}
    paint._made[("mean", brick)] = None  # a plain colour, as `LevelPaint` keeps them beside the textured materials
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "levels",
                           "pvp04_clubhouse", paint=paint)
    assert info["surfaces"]["materials"] == 1 and info["surfaces"]["normal"] == 1 and paint.asked == {brick: large}
    assert info["surfaces"]["finer_colour"] == int(large)
    doc, _ = glb.read(tmp_path / "levels" / "r6_Clubhouse.surfaces.glb")
    assert [m["name"] for m in doc["materials"]] == [f"{brick:x}"] and "meshes" not in doc or not doc["meshes"]
    assert doc["asset"]["extras"]["heat3d"]["surfaces_of"] == "r6_Clubhouse.glb"
    main, _ = glb.read(tmp_path / "levels" / "r6_Clubhouse.glb")
    assert all("normalTexture" not in m for m in main["materials"])
    # Without: no file.
    info = mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "plain",
                           "pvp04_clubhouse", paint=_Paint({brick}), surfaces=False)
    assert "surfaces" not in info and not (tmp_path / "plain" / "r6_Clubhouse.surfaces.glb").exists()


def test_normal_and_metal_roughness_maps_as_gltf_draws_them():
    # A flat texel (128, 128) faces straight out; a tilted one keeps its x and y and has its z made again.
    n = levelpaint.normal_map(np.array([[[128, 128, 0], [255, 128, 0]]], np.uint8))
    assert n[0, 0].tolist() == [128, 128, 255] and n[0, 1, 0] == 255 and n[0, 1, 2] < 140
    # Metal (red 255) and gloss (green) in, glTF's roughness (green) and metal (blue) out.
    mr = levelpaint.metal_roughness(np.array([[[255, 200, 255], [0, 30, 255]]], np.uint8))
    assert mr[0, 0].tolist() == [255, 55, 255] and mr[0, 1].tolist() == [255, 225, 0]


def test_planar_coordinates_of_a_floor_and_a_wall():
    square = np.array([(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)], float)
    tris = np.array([(0, 1, 2), (0, 2, 3)])
    uv = level.planar_uv(square, tris, 0.5)
    assert np.allclose(uv, [(0, 0), (1, 0), (1, -1), (0, -1)])
    wall = square[:, [0, 2, 1]]  # the same square standing up along x
    uv = level.planar_uv(wall, tris, 0.5)
    assert np.isclose(level.texel_density(wall, tris, uv), 0.5) and np.allclose(uv[:, 1], -wall[:, 2] * 0.5)


def test_a_simplified_window_stays_glass(tmp_path):
    # A lighter shape's panes are not the finest shape's faces: known by their material, not drawn in its mean colour.
    info, doc = _detailed_prop(tmp_path, cut=False, glass=True)
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    assert info["simplified_meshes"] == 1 and info["glass_triangles"] > 0
    assert prims and all(doc["materials"][p["material"]]["alphaMode"] == "BLEND" for p in prims)


class _LayeredPaint(_Paint):
    """`_Paint` whose materials in `layered` mix a second layer, as `LevelPaint.material` writes them."""

    def __init__(self, textured, layered):
        super().__init__(textured)
        self.layered = layered

    def material(self, w, material):
        got = material in self._made
        m = super().material(w, material)
        if not got and m is not None and material in self.layered:
            first = w.materials[m]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            w.materials[m]["extras"] = {"layers": [
                {"slot": 0, "uv": levelpaint.SAME_UV, "texture": first},
                {"slot": 1, "uv": levelpaint.SAME_UV, "texture": w.image(b"second", "image/jpeg")}]}
        return m

    def curved(self, weights, tris, slots, mats):
        return weights


def test_a_two_layer_floor_mixes_its_layers_by_the_vertices_weights(tmp_path):
    # A floor 4 m long whose vertices go from all first layer (grey concrete) to all second (brown mud).
    alpha = [255, 0, 0, 255]  # QUAD: x = 0 at corners 0 and 3, x = 2 at 1 and 2
    body = _mesh(0x500101, QUAD, UV, [([(0, 1, 2), (0, 2, 3)], 0)], alpha=alpha)
    assert level.layer_weights(body).tolist() == alpha
    root = tmp_path / "unpacked"
    floor = 0x500401
    _write(root / "datapc64_merged_bnk_mesh", "datapc64_merged_bnk_mesh.forge", [(0x500101, level.MESH, body)])
    wrapper = _resource(level.WRAPPER, 0x500201, struct.pack("<QIQ", 0x500101, 1, floor))
    entity = _resource(level.ENTITY, 0x500301, struct.pack("<I", level.ENTITY) + np.eye(4).astype("<f4").tobytes()
                       + b"\x01\x02" + b"\xf8\xfb" + struct.pack("<Q", 0x500201))
    _write(root / "datapc64_pvp04_clubhouse_mod", "datapc64_pvp04_clubhouse_mod.forge", [
        (WORLD_ID, level.WORLD, _resource(level.WORLD, WORLD_ID, b"\x00" * 16)),
        (0x500201, level.WRAPPER, wrapper),
        (0x500301, level.ENTITY, entity),
        (floor, level.MATERIAL, _resource(level.MATERIAL, floor, b"\x00" * 12)),
    ])
    lib = level.Library(root, kinds=mapexport.LEVEL_KINDS)
    mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "levels", "pvp04_clubhouse",
                    paint=_LayeredPaint({floor}, {floor}))
    doc, blob = glb.read(tmp_path / "levels" / "r6_Clubhouse.glb")
    prims = [p for m in doc["meshes"] for p in m["primitives"]]
    assert prims and all("_LAYER_WEIGHTS" in p["attributes"] for p in prims)
    layers = doc["materials"][prims[0]["material"]]["extras"]["layers"]
    assert [l["slot"] for l in layers] == [0, 1] and layers[0]["texture"] != layers[1]["texture"]
    acc = doc["accessors"][prims[0]["attributes"]["_LAYER_WEIGHTS"]]
    assert acc["type"] == "VEC4" and acc["componentType"] == 5121 and acc["normalized"]
    # The colour the viewer draws at each corner: grey where the first layer is, brown where the second is, and
    # between them a gradient along the floor.
    pos = glb.accessor(doc, blob, prims[0]["attributes"]["POSITION"])
    wts = glb.accessor(doc, blob, prims[0]["attributes"]["_LAYER_WEIGHTS"]).astype(float) / 255
    grey, brown = np.array([0.5, 0.5, 0.5]), np.array([0.4, 0.25, 0.1])
    colour = wts[:, :1] * grey + wts[:, 1:2] * brown
    along = np.linspace(0, 1, 5)
    x = pos[:, 0] / pos[:, 0].max()
    line = np.array([np.interp(along, x[np.argsort(x)], colour[np.argsort(x), k]) for k in range(3)]).T
    assert np.allclose(line[0], grey) and np.allclose(line[-1], brown)
    assert (np.diff(line[:, 1]) < 0).all()  # green falls steadily from grey to brown: a gradient
    # A material without a second layer gets no weights.
    plain = _Paint({floor})
    mapexport.build(lib, root / "datapc64_pvp04_clubhouse_mod", "Clubhouse", tmp_path / "plain", "pvp04_clubhouse",
                    paint=plain)
    doc2, _ = glb.read(tmp_path / "plain" / "r6_Clubhouse.glb")
    assert all("_LAYER_WEIGHTS" not in p["attributes"] for m in doc2["meshes"] for p in m["primitives"])
