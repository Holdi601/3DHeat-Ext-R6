"""
The operators' colour maps on synthetic data: a texture bank's longer header records, descriptors, BC1 pixels, the
skinned mesh's submesh table and texture coordinates, a look's material overrides and dyes, and a pack drawn
with them. Nothing here comes from the game.
"""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

from heat3d_ext_r6.maps import forge, glb, level, models, textures
from test_models import (BODY, HAT, HEAD, LINK, LINK2, OP, PREFAB, PREFAB2, SIDES, UNIFORM, HEADGEAR, ABILITY,
                         WRAP_BODY, WRAP_HAT, WRAP_HEAD, _box, _ids, _resource, _skinned, _wrapper)

MAT_OWN, MAT_LOOK, MAT_SKIN = 0x5E00000050, 0x5E00000051, 0x5E00000052
STUB_RED, STUB_BLUE, STUB_MASK, STUB_MASKS = 0x5E00000060, 0x5E00000061, 0x5E00000062, 0x5E00000063
DESC_RED, DESC_BLUE, DESC_MASK = 0x5E00000070, 0x5E00000071, 0x5E00000072
DATA_RED, DATA_BLUE, DATA_MASK = 0x5E00000080, 0x5E00000081, 0x5E00000082
PREFAB_LOOK = 0x5E00000024
MAT_HAIR, MAT_HAIR_SHARED = 0x5E00000053, 0x5E00000054
MAT_CARDS, MAT_VISOR, MAT_FILM = 0x5E00000055, 0x5E00000056, 0x5E00000057
CARDS_SHADER = 0x55B93242F6
STUB_CARDS, DESC_CARDS, DATA_CARDS = 0x5E00000064, 0x5E00000073, 0x5E00000083


def _bc1(rgb565: int, w: int, h: int) -> bytes:
    """A BC1 image of one colour (every texel takes the first endpoint)."""
    return struct.pack("<HHI", rgb565, rgb565, 0) * (max(1, w // 4) * max(1, h // 4))


def _bc3(rgb565: int, w: int, h: int) -> bytes:
    """A BC3 image of one colour, each block's first half opaque and its second half clear (strands and gaps)."""
    clear = sum(1 << (3 * i) for i in range(8, 16))  # alpha index 1 (the second endpoint, 0) for texels 8..15
    alpha = struct.pack("<BB", 255, 0) + clear.to_bytes(6, "little")
    return (alpha + struct.pack("<HHI", rgb565, rgb565, 0)) * (max(1, w // 4) * max(1, h // 4))


def _data(rid: int, pixels: bytes) -> bytes:
    """A texture bank's data resource: its mark, size (pixels + 4), a word, the pixels, a trailer."""
    payload = bytes(12) + textures.PIXEL_MARK + struct.pack("<II", len(pixels) + 4, 7) + pixels + bytes(40)
    return _resource(textures.DATA, rid, payload)


def _descriptor(rid: int, use: int, fmt: int, w: int, h: int, data: list[int]) -> bytes:
    head = struct.pack("<IIIQ", textures.DESCRIPTOR, use, fmt, 0) + bytes(20)
    sizes = textures.SIZE_MARK + struct.pack("<8I", 1, w, h, 1, 1, 5, 0, 0)
    return _resource(textures.DESCRIPTOR, rid, head + sizes + b"".join(struct.pack("<Q", d) for d in data))


def _stub(rid: int, use: int, descriptor: int) -> bytes:
    return _resource(textures.STUB, rid, struct.pack("<I", textures.STUB) + bytes([use]) + bytes(6)
                     + struct.pack("<Q", descriptor))


def _material(rid: int, stubs: list[int], dyes: list[tuple[float, float, float]] | None = None) -> bytes:
    out = _ids(*stubs) + bytes(16)
    for h, c in zip(models.DYES, dyes or []):
        out += struct.pack("<II", h, 0) + bytes.fromhex("00000d0000000000") + struct.pack("<4f", *c, 1.0)
    return _resource(level.MATERIAL, rid, out)


def _bank(path, resources: list[tuple[int, bytes]]) -> None:
    """A texture bank: one entry per resource, header records of 28 bytes with the size flagged."""
    def block(*chunks: bytes) -> bytes:
        head = forge.BLOCK + struct.pack("<HBII", 3, 0x0F, 0x80040000, len(chunks))
        head += b"".join(struct.pack("<II", len(c), len(c)) for c in chunks)
        return head + b"".join(b"\x00\x00\x00\x00" + c for c in chunks)

    out = bytearray(forge.MAGIC + struct.pack("<I", 34))
    out += bytes(-len(out) % forge.PAGE)
    for rid, body in resources:
        header = struct.pack("<IQI", 1, rid, len(body) | 0x40000000) + bytes(16)
        out += block(header) + block(body)
        out += bytes(-len(out) % forge.PAGE)
    path.write_bytes(bytes(out))


def _no_oodle(data: bytes, size: int) -> bytes:
    raise AssertionError("nothing here is packed")


#: Red, blue and a mid grey in RGB565.
RED, BLUE, GREY = 0xF800, 0x001F, 0x8410


def test_bank_entries_with_long_records(tmp_path):
    _bank(tmp_path / "x_textures0.forge", [(DATA_RED, _data(DATA_RED, _bc1(RED, 8, 8)))])
    with forge.Forge(tmp_path / "x_textures0.forge") as f:
        (entry,) = list(f.entries())
        assert entry.resources == [(DATA_RED, len(_data(DATA_RED, _bc1(RED, 8, 8))))]  # the size's flag is dropped


def _bc7_mode6(r: int, g: int, b: int, a: int, p: int) -> bytes:
    """A BC7 mode-6 block whose pixels all take endpoint 0: 7-bit endpoints and one P-bit, (v << 1) | p a channel."""
    bits, at = 1 << 6, 7
    for v in (r, 0, g, 0, b, 0, a, 0):
        bits |= v << at
        at += 7
    bits |= p << at
    return bits.to_bytes(16, "little")


def test_descriptor_mips_and_decode():
    d = textures.describe(DESC_RED, _descriptor(DESC_RED, 0, 2, 16, 8, [DATA_RED, 0x1234]), {DATA_RED})
    assert (d.use, d.format, d.width, d.height, d.data) == (0, 2, 16, 8, [DATA_RED])
    d.mips = 5
    sizes = textures.mip_sizes(16, 8, 5, 8)
    assert sizes == [64, 16, 8, 8, 8]
    assert textures.first_mip(d, 64) == 0 and textures.first_mip(d, 16 + 8 + 8 + 8) == 1
    tail = _bc1(BLUE, 8, 4) + _bc1(BLUE, 4, 4) * 3
    px = textures.decode(d, tail, largest=8)
    assert px.shape == (4, 8, 3) and (px == [0, 0, 255]).all()
    assert textures.pixels(_data(DATA_RED, b"abcd")) == b"abcd"
    with pytest.raises(textures.TextureError):
        textures.decode(textures.Descriptor(1, 0, 99, 4, 4, 1, []), b"", 4)
    # A normal map (format 6, BC5): two BC4 blocks a 4x4 block, x in red and y in green (blue 0).
    bc5 = bytes([200, 100]) + bytes(6) + bytes([50, 10]) + bytes(6)
    px = textures.decode(textures.Descriptor(2, 1, 6, 4, 4, 1, []), bc5, 4)
    assert px.shape == (4, 4, 3) and (px == [200, 50, 0]).all()
    # A colour map with alpha (format 16, BC7): one mode-6 block, endpoint 0 everywhere (all indices 0).
    px = textures.decode(textures.Descriptor(3, 0, 16, 4, 4, 1, []), _bc7_mode6(100, 50, 20, 127, 1), 4, alpha=True)
    assert px.shape == (4, 4, 4) and (px == [201, 101, 41, 255]).all()
    assert textures.stub_use(_stub(STUB_RED, 7, DESC_RED)) == 7
    assert textures.stub_target(_stub(STUB_RED, 7, DESC_RED)) == DESC_RED


def test_uncompressed_formats_rgba8_and_r8():
    from heat3d_ext_r6.maps import levelpaint

    # Format 0: RGBA8 (a 2x8 ramp, 3 mips: 2x8, 1x4, 1x2), the chain's tail from mip 1 found by its size.
    d = textures.Descriptor(4, 0, 0, 2, 8, 3, [])
    assert textures.sizes_of(d) == [64, 16, 8]
    assert textures.first_mip(d, 64) == 0 and textures.first_mip(d, 24) == 1
    ramp = bytes(v for y in range(8) for _ in range(2) for v in (y * 30, y * 30, y * 30, 255))
    px = textures.decode(d, ramp, largest=8, alpha=True)
    assert px.shape == (8, 2, 4) and px[3, 1].tolist() == [90, 90, 90, 255]
    # Format 7: R8, one byte a texel: drawn grey, its value its alpha; a glow cut out where it is bright.
    d7 = textures.Descriptor(5, 0, 7, 4, 4, 1, [])
    glow = bytes([0] * 12 + [200] * 4)
    px = textures.decode(d7, glow, largest=4, alpha=True)
    assert px.shape == (4, 4, 4) and px[3].tolist() == [[200] * 4] * 4 and px[0, 0].tolist() == [0, 0, 0, 0]
    assert textures.decode(d7, glow, largest=4).shape == (4, 4, 3)
    assert levelpaint.cut_out(7, px[..., 3])
    with pytest.raises(textures.TextureError, match="is not decoded"):
        textures.decode(textures.Descriptor(6, 0, 1, 4, 4, 1, []), bytes(16), 4)


def test_banks_read_and_keep_their_index(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "a_bnk_textures1.forge", [(DATA_RED, _data(DATA_RED, _bc1(RED, 4, 4))),
                                           (DATA_BLUE, _data(DATA_BLUE, _bc1(BLUE, 4, 4)))])
    (game / "a_bnk_mesh.forge").write_bytes(b"not a bank")
    index = tmp_path / textures.INDEX
    banks = textures.Banks(game, _no_oodle, index)
    assert DATA_RED in banks and DATA_BLUE in banks
    assert textures.pixels(banks.read(DATA_BLUE)) == _bc1(BLUE, 4, 4)
    banks.close()
    saved = json.loads(index.read_text(encoding="utf-8"))
    assert list(saved) == ["a_bnk_textures1.forge"]
    again = textures.Banks(game, _no_oodle, index)  # read from the index, the archive not walked again
    assert again.where == banks.where
    again.close()


def _textured_mesh(rid: int, points: np.ndarray, uv: np.ndarray, levels: list[list[tuple[int, list]]],
                   nslots: int) -> bytes:
    """
    A skinned mesh with its submesh table: per level, (slot, triangles) in the order given; each submesh padded to
    clusters of 64 triangles with degenerate ones, its table record naming the slot.
    """
    n, stride = len(points), 36
    vb = np.asarray(points, "<f4").tobytes() + bytes(n * 12) + np.asarray(uv, "<f2").tobytes() + bytes(n * 8)
    tris, records, cluster = [], [], 0
    for lv in levels:
        total = sum(len(t) for _, t in lv)
        for slot, t in lv:
            count = -(-len(t) // models.CLUSTER)
            tris += t + [(0, 0, 0)] * (count * models.CLUSTER - len(t))
            records.append((3, 0, n, cluster, count, slot, total, 0, 0))
            cluster += count
    ib = np.array(tris, dtype="<u2").tobytes()
    words = [models.MESH, 0, 0, 0, 0, 0, 1, stride, len(vb), len(ib), 0, 7] + [0] * 7 + [nslots] + [0] * 4
    table = bytes(64) + b"".join(struct.pack("<9I", *r) for r in records) + bytes(40)
    return _resource(models.MESH, rid, struct.pack("<24I", *words) + vb + ib + table)


BOX_PTS = _box((-0.3, -0.15, 0.0), (0.3, 0.15, 1.5))
BOX_UV = np.array([[0.1 * k, 0.05 * k] for k in range(8)], dtype=np.float32)


def test_submesh_table_and_texture_coordinates():
    body = _textured_mesh(BODY, BOX_PTS, BOX_UV,
                          [[(1, SIDES[:4]), (0, SIDES[4:])],  # slots in any order
                           [(0, SIDES[:6]), (1, [])]],        # a level that leaves a slot out
                          nslots=2)
    table = models.submeshes(body)
    assert table == [[(0, 64, 1, 0), (64, 64, 0, 0)], [(128, 64, 0, 0)]]
    pos, lods, slots = models.decode_skinned_slots(body)
    assert [len(t) for t in lods] == [12, 6]  # the padding left out
    assert slots[0].tolist() == [1] * 4 + [0] * 8 and slots[1].tolist() == [0] * 6
    assert np.allclose(models.texcoords(body), BOX_UV, atol=1e-3)
    # A mesh without a table keeps the guessed levels and no slots.
    plain = _skinned(HEAD, BOX_PTS, [SIDES])
    assert models.submeshes(plain) is None and models.decode_skinned_slots(plain)[2] is None


def test_dyes():
    body = _material(MAT_LOOK, [], [(0.25, 0.5, 0.5), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0)])
    d = models.dyes(body)
    assert np.allclose(d[0], [0.25, 0.5, 0.5]) and np.allclose(d[2], [1, 1, 1])
    assert models.dyes(_material(MAT_OWN, [])) == [None, None, None]
    grey = np.full((2, 2, 4), 200, dtype=np.uint8)
    mask = np.zeros((2, 2, 3), dtype=np.uint8)
    mask[0, 0, 0] = 255  # the first dye at one texel only
    out = models.dyed(grey, d, mask)
    assert out[0, 0].tolist() == [100, 200, 200] and out[1, 1].tolist() == [200, 200, 200]
    # Without a dye mask the map's alpha says where the first dye goes.
    grey[..., 3] = 0
    grey[1, 1, 3] = 255
    out = models.dyed(grey, d, None)
    assert out[1, 1].tolist() == [100, 200, 200] and out[0, 0].tolist() == [200, 200, 200]


def _cache_and_game(tmp_path):
    """The operator of test_models, its body drawn with two slots; its uniform swaps slot 0's material for red."""
    root = tmp_path / "unpacked"
    name = b"!!PANACHE"
    body = _textured_mesh(BODY, BOX_PTS, BOX_UV, [[(0, SIDES[:6]), (1, SIDES[6:])]], nslots=2)
    resources = [
        (OP, models.OPERATOR, _resource(models.OPERATOR, OP, _ids(ABILITY, UNIFORM, HEADGEAR))),
        (ABILITY, models.ABILITY, _resource(models.ABILITY, ABILITY,
                                            b"\x4d\xce\xc9\x5f" + struct.pack("<I", len(name)) + name)),
        (UNIFORM, models.UNIFORM, _resource(models.UNIFORM, UNIFORM, _ids(LINK, OP))),
        (HEADGEAR, models.HEADGEAR, _resource(models.HEADGEAR, HEADGEAR, _ids(LINK2, OP))),
        (LINK, models.LINK, _resource(models.LINK, LINK, _ids(PREFAB, PREFAB_LOOK))),
        (PREFAB, models.PREFAB, _resource(models.PREFAB, PREFAB, _ids(WRAP_BODY))),
        (PREFAB_LOOK, models.PREFAB, _resource(models.PREFAB, PREFAB_LOOK,
                                               bytes(8) + models.OVERRIDE + struct.pack("<QQ", MAT_OWN, MAT_LOOK))),
        (LINK2, models.LINK, _resource(models.LINK, LINK2, _ids(PREFAB2))),
        (PREFAB2, models.PREFAB, _resource(models.PREFAB, PREFAB2, _ids(WRAP_HEAD, WRAP_HAT))),
        # A wrapper names its mesh, then (4 bytes on) the mesh's materials by slot, 8 bytes apart.
        (WRAP_BODY, models.WRAPPER, _resource(models.WRAPPER, WRAP_BODY,
                                              _ids(BODY) + bytes(4) + struct.pack("<QQ", MAT_OWN, MAT_SKIN))),
        (WRAP_HEAD, models.WRAPPER, _wrapper(WRAP_HEAD, HEAD, {})),
        (WRAP_HAT, models.WRAPPER, _wrapper(WRAP_HAT, HAT, {})),
        (BODY, models.MESH, body),
        (HEAD, models.MESH, _skinned(HEAD, _box((-0.1, -0.1, 1.4), (0.1, 0.1, 1.8)), [SIDES])),
        (HAT, models.MESH, _skinned(HAT, _box((-0.12, 1.65, -0.13), (0.12, 1.86, 0.14)), [SIDES])),
        (MAT_OWN, level.MATERIAL, _material(MAT_OWN, [STUB_BLUE])),
        # The look's material: red, a dye mask that dyes nothing (black), neutral dyes.
        (MAT_LOOK, level.MATERIAL, _material(MAT_LOOK, [STUB_RED, STUB_MASK], [(0.5, 0.5, 0.5)] * 3)),
        (MAT_SKIN, level.MATERIAL, _material(MAT_SKIN, [STUB_BLUE])),
        # Hair: a look's own names a colour map and masks; the shared one no masks.
        (MAT_HAIR, level.MATERIAL, _material(MAT_HAIR, [models.HAIR_SHADER, STUB_BLUE, STUB_MASKS])),
        (MAT_HAIR_SHARED, level.MATERIAL, _material(MAT_HAIR_SHARED, [models.HAIR_SHADER, STUB_BLUE])),
        (models.HAIR_SHADER, level.SHADER, _resource(level.SHADER, models.HAIR_SHADER, b"")),
        # Hair cards on a BC3 map whose alpha is the strands' outline, with a white first dye; glass with a colour
        # map; a film naming no map at all.
        (MAT_CARDS, level.MATERIAL, _material(MAT_CARDS, [CARDS_SHADER, STUB_CARDS], [(1.0, 1.0, 1.0)] * 3)),
        (MAT_VISOR, level.MATERIAL, _material(MAT_VISOR, [models.GLASS_SHADER, STUB_BLUE])),
        (MAT_FILM, level.MATERIAL, _material(MAT_FILM, [])),
        (CARDS_SHADER, level.SHADER, _resource(level.SHADER, CARDS_SHADER, b"")),
        (models.GLASS_SHADER, level.SHADER, _resource(level.SHADER, models.GLASS_SHADER, b"")),
        (STUB_CARDS, textures.STUB, _stub(STUB_CARDS, textures.COLOUR, DESC_CARDS)),
        (DESC_CARDS, textures.DESCRIPTOR, _descriptor(DESC_CARDS, 0, 5, 8, 8, [DATA_CARDS])),
        (STUB_MASKS, textures.STUB, _stub(STUB_MASKS, textures.MASKS, DESC_MASK)),
        (STUB_RED, textures.STUB, _stub(STUB_RED, textures.COLOUR, DESC_RED)),
        (STUB_BLUE, textures.STUB, _stub(STUB_BLUE, textures.COLOUR, DESC_BLUE)),
        (STUB_MASK, textures.STUB, _stub(STUB_MASK, textures.DYE_MASK, DESC_MASK)),
        (DESC_RED, textures.DESCRIPTOR, _descriptor(DESC_RED, 0, 2, 8, 8, [DATA_RED])),
        (DESC_BLUE, textures.DESCRIPTOR, _descriptor(DESC_BLUE, 0, 2, 8, 8, [DATA_BLUE])),
        (DESC_MASK, textures.DESCRIPTOR, _descriptor(DESC_MASK, 7, 2, 8, 8, [DATA_MASK])),
    ]
    folder = root / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, b) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(b)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "x_bnk_textures0.forge", [(DATA_RED, _data(DATA_RED, _bc1(RED, 8, 8))),
                                           (DATA_BLUE, _data(DATA_BLUE, _bc1(BLUE, 8, 8))),
                                           (DATA_MASK, _data(DATA_MASK, _bc1(0, 8, 8))),
                                           (DATA_CARDS, _data(DATA_CARDS, _bc3(GREY, 8, 8)))])
    return root, game


def _colour_of(doc: dict, blob: bytes, prim: dict) -> np.ndarray:
    from io import BytesIO

    from PIL import Image

    tex = doc["materials"][prim["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    view = doc["bufferViews"][doc["images"][doc["textures"][tex]["source"]]["bufferView"]]
    data = blob[view["byteOffset"]:view["byteOffset"] + view["byteLength"]]
    return np.asarray(Image.open(BytesIO(data)).convert("RGB")).reshape(-1, 3).mean(0)


def test_pack_with_colour_maps(tmp_path):
    root, game = _cache_and_game(tmp_path)
    banks = textures.Banks(game, _no_oodle, root / textures.INDEX)
    pack = models.build(root, tmp_path / "pack", banks=banks)
    banks.close()
    u = pack["units"]["sens"]
    assert u["textured"] == 2 and pack["textures"]["read"] == 2 and not pack["textures"]["failed"]
    doc, blob = glb.read(tmp_path / "pack" / "sens.glb")
    lod0 = doc["nodes"][doc["nodes"][doc["scenes"][0]["nodes"][0]]["children"][0]]
    body = next(doc["nodes"][c] for c in lod0["children"] if doc["nodes"][c]["name"] == "body")
    prims = doc["meshes"][body["mesh"]]["primitives"]
    assert len(prims) == 2 and all("TEXCOORD_0" in p["attributes"] for p in prims)
    assert len(glb.accessor(doc, blob, prims[0]["indices"])) == 6 * 3
    # Slot 0 wears the uniform's material (red), slot 1 its own (blue).
    assert np.allclose(_colour_of(doc, blob, prims[0]), [255, 0, 0], atol=8)
    assert np.allclose(_colour_of(doc, blob, prims[1]), [0, 0, 255], atol=8)
    uv = glb.accessor(doc, blob, prims[0]["attributes"]["TEXCOORD_0"])
    assert uv.shape[1] == 2 and np.allclose(sorted(uv[:, 0]), sorted(BOX_UV[:, 0]), atol=1e-3)
    # The body's (and headgear's) materials are clothing, "paint" a viewer may wash in the team's colour; the head's
    # never (washed, faces turned violet).
    kinds = {doc["nodes"][c]["name"]: {doc["materials"][q["material"]].get("extras", {}).get("kind")
                                       if "material" in q else None
                                       for q in doc["meshes"][doc["nodes"][c]["mesh"]]["primitives"]}
             for c in lod0["children"]}
    assert kinds["body"] == {"paint"} and "paint" not in kinds["head"]


def test_hair_cards_glass_and_the_head_are_never_paint(tmp_path):
    root, game = _cache_and_game(tmp_path)
    lib = level.Library(root, kinds=models.KINDS)
    banks = textures.Banks(game, _no_oodle, None)
    paint = models.Painter(lib, banks)
    pts = np.array(BOX_PTS, dtype=np.float32)
    tris = np.array(SIDES[:6], dtype=np.uint32).reshape(-1, 3)
    part = models.Part(mesh=1, wrapper=2, lods=[(pts, tris)], top=1.0, height=1.0,
                       slots=[np.array([0, 0, 1, 1, 2, 2])], uvs=[np.array(BOX_UV, dtype=np.float32)],
                       materials=[MAT_SKIN, MAT_CARDS, MAT_VISOR])
    for name, want in (("headgear", [models.PAINT, None, None]), ("head", [None, None, None])):
        w = glb.Writer()
        mesh = models._part_mesh(w, name, part, 0, paint, {})
        got = [w.materials[q["material"]].get("extras", {}).get("kind") for q in w.meshes[mesh]["primitives"]]
        assert [g if g != "glass" else None for g in got] == want, name
    banks.close()


def test_pack_without_banks_says_why(tmp_path):
    root, _ = _cache_and_game(tmp_path)
    pack = models.build(root, tmp_path / "pack", no_textures="Oodle is not available")
    assert pack["textures"] == {"read": 0, "why": "Oodle is not available"}
    assert pack["units"]["sens"]["textured"] == 0
    doc, _ = glb.read(tmp_path / "pack" / "sens.glb")
    assert "images" not in doc


def test_shared_hair_material_is_no_colour_map(tmp_path):
    root, game = _cache_and_game(tmp_path)
    lib = level.Library(root, kinds=models.KINDS)
    banks = textures.Banks(game, _no_oodle, None)
    paint = models.Painter(lib, banks)
    assert not paint.hair(MAT_HAIR) and paint.hair(MAT_HAIR_SHARED) and not paint.hair(MAT_SKIN)
    assert paint.image(MAT_HAIR_SHARED) is None and paint.image(MAT_HAIR)[1] == "image/jpeg"
    banks.close()


def test_cut_out_material():
    w = glb.Writer()
    m = w.textured("hair", w.image(b"png", "image/png"), cutout=True)
    assert w.materials[m]["alphaMode"] == "MASK" and w.materials[m]["doubleSided"] is True
    assert textures.CUTOUT == {4} and textures.FORMATS[4] == (2, 16)  # BC2: its alpha cuts the strands out


def test_hair_cards_are_cut_out_and_never_dyed_by_their_alpha(tmp_path):
    # Drawn whole with the alpha taken as the first dye's weight, the gaps between the strands showed as light specks.
    from io import BytesIO

    from PIL import Image

    root, game = _cache_and_game(tmp_path)
    lib = level.Library(root, kinds=models.KINDS)
    banks = textures.Banks(game, _no_oodle, None)
    paint = models.Painter(lib, banks)
    data, mime, cutout = paint.image(MAT_CARDS)
    assert mime == "image/png" and cutout and not paint.hair(MAT_CARDS)
    px = np.asarray(Image.open(BytesIO(data)).convert("RGBA"))
    assert set(np.unique(px[..., 3]).tolist()) == {0, 255}
    kept = px[px[..., 3] == 255][:, :3]
    assert np.allclose(kept, [132, 130, 132], atol=6)  # the map's grey, not dyed white
    assert MAT_CARDS in paint.mean
    # The same map on another shader stays a colour map whose alpha may place a dye.
    assert textures.ALPHA == {4, 5, 16} and models.HAIR_CARDS == {models.HAIR_SHADER, CARDS_SHADER}
    banks.close()


def test_glass_and_films_are_see_through(tmp_path):
    root, game = _cache_and_game(tmp_path)
    lib = level.Library(root, kinds=models.KINDS)
    banks = textures.Banks(game, _no_oodle, None)
    paint = models.Painter(lib, banks)
    assert paint.glass(MAT_VISOR) and paint.glass(MAT_FILM) and not paint.glass(MAT_SKIN) and not paint.glass(MAT_CARDS)
    # One part with three slots: skin, a visor with its map, a film with none.
    pts = np.array(BOX_PTS, dtype=np.float32)
    tris = np.array(SIDES[:6], dtype=np.uint32).reshape(-1, 3)
    part = models.Part(mesh=1, wrapper=2, lods=[(pts, tris)], top=1.0, height=1.0,
                       slots=[np.array([0, 0, 1, 1, 2, 2])], uvs=[np.array(BOX_UV, dtype=np.float32)],
                       materials=[MAT_SKIN, MAT_VISOR, MAT_FILM])
    w = glb.Writer()
    mesh = models._part_mesh(w, "head", part, 0, paint, {})
    mats = [w.materials[p["material"]] for p in w.meshes[mesh]["primitives"]]
    assert "alphaMode" not in mats[0]
    assert mats[1]["alphaMode"] == "BLEND" and mats[1]["extras"]["kind"] == "glass"
    assert "baseColorTexture" in mats[1]["pbrMetallicRoughness"]
    assert mats[1]["pbrMetallicRoughness"]["baseColorFactor"][3] == models.GLASS[3]
    assert mats[2]["alphaMode"] == "BLEND" and mats[2]["extras"]["kind"] == "glass"
    assert mats[2]["pbrMetallicRoughness"]["baseColorFactor"] == [*models.GLASS[:3], models.GLASS[3]]
    assert not any(m["name"] == "untextured" for m in mats)  # no grey sheet over a face
    banks.close()


def test_slots_with_their_own_vertex_ranges():
    """
    A body with more vertices than 16-bit indices reach (Skopos' shells): each slot has its own vertex range, its
    indices counted from the range's first vertex, the level's triangle count left 0; only the bone weights stream
    is named (header word 10), not the one after it. It is a skinned body all the same.
    """
    pts = np.r_[BOX_PTS, BOX_PTS + (0, 0, 0.1)]  # slot 0 over vertices 0-7, slot 1 over 8-15
    uv = np.r_[BOX_UV, BOX_UV]
    n, stride = len(pts), 36
    vb = np.asarray(pts, "<f4").tobytes() + bytes(n * 12) + np.asarray(uv, "<f2").tobytes() + bytes(n * 8)
    tris = SIDES[:6] + [(0, 0, 0)] * 58 + SIDES[6:] + [(0, 0, 0)] * 58  # both counted from their own first vertex
    ib = np.array(tris, dtype="<u2").tobytes()
    words = [models.MESH, 0, 0, 0, 0, 0, 2, stride, len(vb), len(ib), n * 12, 0] + [0] * 7 + [2] + [0] * 4
    records = [(3, 0, 8, 0, 1, 0, 0, 0, 0), (3, 8, 8, 1, 1, 1, 0, 0, 0)]
    table = bytes(64) + b"".join(struct.pack("<9I", *r) for r in records) + bytes(40)
    body = _resource(models.MESH, BODY, struct.pack("<24I", *words) + vb + ib + table)
    assert models.skinned(body)
    assert models.submeshes(body) == [[(0, 64, 0, 0), (64, 64, 1, 8)]]
    pos, lods, slots = models.decode_skinned_slots(body)
    assert len(lods) == 1 and lods[0].tolist() == [list(t) for t in SIDES[:6]] + [[a + 8, b + 8, c + 8] for a, b, c in SIDES[6:]]
    assert slots[0].tolist() == [0] * 6 + [1] * 6
    # A static mesh (no weights stream) is not a body.
    static = bytearray(body)
    struct.pack_into("<I", static, len(body) - len(struct.pack("<24I", *words) + vb + ib + table) + 40, 0)
    assert not models.skinned(bytes(static))


def test_flat_hair_takes_the_colour_of_the_hair_cards(tmp_path):
    """Another cut-out of the part (lashes, a strap) named first gave Thorn's hair a flat grey."""
    root, game = _cache_and_game(tmp_path)
    lib = level.Library(root, kinds=models.KINDS)
    banks = textures.Banks(game, _no_oodle, None)
    paint = models.Painter(lib, banks)
    paint.image(MAT_CARDS)
    paint.mean[MAT_SKIN] = (0.5, 0.5, 0.5)  # a grey cut-out that is no hair card, before the cards in the part
    pts = np.array(BOX_PTS, dtype=np.float32)
    tris = np.array(SIDES[:6], dtype=np.uint32).reshape(-1, 3)
    part = models.Part(mesh=1, wrapper=2, lods=[(pts, tris)], top=1.0, height=1.0,
                       slots=[np.array([0, 0, 1, 1, 2, 2])], uvs=[np.array(BOX_UV, dtype=np.float32)],
                       materials=[MAT_SKIN, MAT_HAIR_SHARED, MAT_CARDS])
    w = glb.Writer()
    models._part_mesh(w, "head", part, 0, paint, {})
    flat = next(m for m in w.materials if m["name"] == "hair")
    assert np.allclose(flat["pbrMetallicRoughness"]["baseColorFactor"][:3], paint.mean[MAT_CARDS], atol=1e-3)
    banks.close()


def _bc3_opaque(rgb565: int, w: int, h: int) -> bytes:
    """A BC3 image of one colour, opaque."""
    block = struct.pack("<BB", 255, 255) + bytes(6) + struct.pack("<HHI", rgb565, rgb565, 0)
    return block * (max(1, w // 4) * max(1, h // 4))


def _bc5(x: int, y: int, w: int, h: int) -> bytes:
    """A BC5 normal map of one direction: x in red, y in green."""
    return (struct.pack("<BB", x, x) + bytes(6) + struct.pack("<BB", y, y) + bytes(6)) * (max(1, w // 4) * max(1, h // 4))


def test_a_level_materials_surface_maps(tmp_path):
    from io import BytesIO

    from PIL import Image

    from heat3d_ext_r6.maps import levelpaint, mapexport

    # A rock: its colour map (BC3, opaque, 16 px), a normal map tilted to +x (BC5) and its masks (red: metal, green:
    # gloss about half).
    rock, sc, sn, sm, dc, dn, dm = (0x5E000000A0 + i for i in range(7))
    xc, xn, xm = 0x5E000000B0, 0x5E000000B1, 0x5E000000B2
    # And ground strewn with leaves: a cut-out (BC3, its alpha an outline) whose finer colour keeps its outline.
    leaves, sl, dl, xl = 0x5E000000C0, 0x5E000000C1, 0x5E000000C2, 0x5E000000C3
    resources = [
        (leaves, level.MATERIAL, _material(leaves, [sl])),
        (sl, textures.STUB, _stub(sl, textures.COLOUR, dl)),
        (dl, textures.DESCRIPTOR, _descriptor(dl, 0, 5, 16, 16, [xl])),
        (rock, level.MATERIAL, _material(rock, [sc, sn, sm])),
        (sc, textures.STUB, _stub(sc, textures.COLOUR, dc)),
        (sn, textures.STUB, _stub(sn, textures.NORMAL, dn)),
        (sm, textures.STUB, _stub(sm, textures.MASKS, dm)),
        (dc, textures.DESCRIPTOR, _descriptor(dc, 0, 5, 16, 16, [xc])),
        (dn, textures.DESCRIPTOR, _descriptor(dn, 1, 6, 16, 16, [xn])),
        (dm, textures.DESCRIPTOR, _descriptor(dm, 2, 2, 8, 8, [xm])),
    ]
    folder = tmp_path / "unpacked" / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, b) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(b)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "x_bnk_textures0.forge", [(xc, _data(xc, _bc3_opaque(GREY, 16, 16))),
                                           (xn, _data(xn, _bc5(220, 128, 16, 16))),
                                           (xm, _data(xm, _bc1(0xFC00, 8, 8))),
                                           (xl, _data(xl, _bc3(GREY, 16, 16)))])
    banks = textures.Banks(game, _no_oodle, None)
    paint = levelpaint.LevelPaint(level.Library(tmp_path / "unpacked", kinds=mapexport.LEVEL_KINDS), banks, size=8)
    w = glb.Writer()
    assert paint.material(w, rock) is not None
    sw = glb.Writer()
    m = sw.materials[paint.surfaces(sw, rock, macro=True)]
    assert paint.material(w, leaves) is not None and paint.cut(leaves)
    cut = sw.materials[paint.surfaces(sw, leaves, macro=True)]
    banks.close()
    assert sw.images[sw.textures[cut["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]["mimeType"] == "image/png"
    assert m["name"] == f"{rock:x}"

    def px(index):
        return np.asarray(Image.open(BytesIO(bytes(sw.blob[sw.views[sw.images[index]["bufferView"]]["byteOffset"]:][
            :sw.views[sw.images[index]["bufferView"]]["byteLength"]]))).convert("RGB")).reshape(-1, 3).mean(0)

    # The normal leans to +x and keeps facing out (its z made again); metal 255, roughness about half; the rock's
    # colour finer than the level's 8 px.
    n = px(sw.textures[m["normalTexture"]["index"]]["source"])
    assert n[0] > 200 and abs(n[1] - 128) < 6 and n[2] > 160
    mr = px(sw.textures[m["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"]]["source"])
    assert mr[2] > 245 and 100 < mr[1] < 150
    fine = sw.images[sw.textures[m["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]
    assert fine["mimeType"] == "image/jpeg"
    # Not a large surface: no finer colour.
    again = glb.Writer()
    assert "baseColorTexture" not in again.materials[paint.surfaces(again, rock)]["pbrMetallicRoughness"]


@pytest.mark.parametrize("shader", [0x8B5CCB684, 0xB497A396])
def test_a_level_material_on_a_two_layer_shader_mixes_its_second_colour_map(tmp_path, shader):
    from heat3d_ext_r6.maps import levelpaint, mapexport

    # Gravel (grey) on a two-layer shader with mud (brown) as its second colour map, and the same with an empty
    # (plain white) second layer: only the first is drawn with a second layer.
    mat, white_mat, s1, s2, sw, d1, d2, dw, x1, x2, xw = (0x5E000000D0 + i for i in range(11))
    resources = [
        (shader, level.SHADER, _resource(level.SHADER, shader, b"")),
        (mat, level.MATERIAL, _material(mat, [shader, s1, s2])),
        (white_mat, level.MATERIAL, _material(white_mat, [shader, s1, sw])),
        (s1, textures.STUB, _stub(s1, textures.COLOUR, d1)),
        (s2, textures.STUB, _stub(s2, textures.COLOUR, d2)),
        (sw, textures.STUB, _stub(sw, textures.COLOUR, dw)),
        (d1, textures.DESCRIPTOR, _descriptor(d1, 0, 2, 16, 16, [x1])),
        (d2, textures.DESCRIPTOR, _descriptor(d2, 0, 2, 16, 16, [x2])),
        (dw, textures.DESCRIPTOR, _descriptor(dw, 0, 2, 16, 16, [xw])),
    ]
    folder = tmp_path / "unpacked" / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, b) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(b)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "x_bnk_textures0.forge", [(x1, _data(x1, _bc1(GREY, 16, 16))), (x2, _data(x2, _bc1(0x7A04, 16, 16))),
                                           (xw, _data(xw, _bc1(0xFFFF, 16, 16)))])
    banks = textures.Banks(game, _no_oodle, None)
    paint = levelpaint.LevelPaint(level.Library(tmp_path / "unpacked", kinds=mapexport.LEVEL_KINDS), banks, size=8)
    w = glb.Writer()
    m = w.materials[paint.material(w, mat)]
    plain = w.materials[paint.material(w, white_mat)]
    blends, white_blends = paint.blends(mat), paint.blends(white_mat)
    banks.close()
    assert blends and not white_blends
    layers = m["extras"]["layers"]
    assert [l["slot"] for l in layers] == [0, 1] and layers[0]["texture"] != layers[1]["texture"]
    assert "layers" not in plain.get("extras", {})


def test_a_height_blend_bends_weights_toward_the_higher_layer():
    from heat3d_ext_r6.maps import levelpaint

    flat = np.full((16, 16), 0.5)
    even = levelpaint.height_blend_curve(flat, flat)
    assert even[0] == 0 and even[255] == 255 and (np.diff(even.astype(int)) >= 0).all()
    # Two flat layers of one height: half each at the middle weight, the edge crisper than a plain mix.
    assert abs(int(even[128]) - 128) <= 3 and even[96] < 30 and even[160] > 225
    # Stones (high) over a flat bed (low): the stones show over most of the surface at the middle weight.
    stones = np.random.default_rng(3).uniform(0.5, 0.9, (16, 16))
    bed = np.full((16, 16), 0.3)
    up = levelpaint.height_blend_curve(stones, bed)
    assert up[128] > 200 and up[0] == 0 and up[255] == 255
    # The other way round, the bed gives way to the stones.
    assert levelpaint.height_blend_curve(bed, stones)[128] < 55


def _bc4(value: int, w: int, h: int) -> bytes:
    return (bytes([value, value]) + bytes(6)) * ((w // 4) * (h // 4))


@pytest.mark.parametrize("shader,bent", [(0xB497A396, True), (0x8B5CCB684, False)])
def test_a_height_blended_materials_vertex_weights_are_bent_by_its_height_maps(tmp_path, shader, bent):
    from heat3d_ext_r6.maps import levelpaint, mapexport

    # A high first layer (height 220) over a low second (40), each with its height map (use 5, BC4) in the layers'
    # order; on the height-blend shader a vertex at the middle weight shows mostly the first layer.
    mat, s1, s2, h1, h2, d1, d2, e1, e2, x1, x2, y1, y2 = (0x5E000000E0 + i for i in range(13))
    resources = [
        (shader, level.SHADER, _resource(level.SHADER, shader, b"")),
        (mat, level.MATERIAL, _material(mat, [shader, s1, s2, h1, h2])),
        (s1, textures.STUB, _stub(s1, textures.COLOUR, d1)),
        (s2, textures.STUB, _stub(s2, textures.COLOUR, d2)),
        (h1, textures.STUB, _stub(h1, levelpaint.HEIGHT, e1)),
        (h2, textures.STUB, _stub(h2, levelpaint.HEIGHT, e2)),
        (d1, textures.DESCRIPTOR, _descriptor(d1, 0, 2, 16, 16, [x1])),
        (d2, textures.DESCRIPTOR, _descriptor(d2, 0, 2, 16, 16, [x2])),
        (e1, textures.DESCRIPTOR, _descriptor(e1, levelpaint.HEIGHT, 14, 16, 16, [y1])),
        (e2, textures.DESCRIPTOR, _descriptor(e2, levelpaint.HEIGHT, 14, 16, 16, [y2])),
    ]
    folder = tmp_path / "unpacked" / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, b) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(b)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "x_bnk_textures0.forge", [(x1, _data(x1, _bc1(GREY, 16, 16))), (x2, _data(x2, _bc1(0x7A04, 16, 16))),
                                           (y1, _data(y1, _bc4(220, 16, 16))), (y2, _data(y2, _bc4(40, 16, 16)))])
    banks = textures.Banks(game, _no_oodle, None)
    paint = levelpaint.LevelPaint(level.Library(tmp_path / "unpacked", kinds=mapexport.LEVEL_KINDS), banks, size=8)
    # Two faces: the first of the material (slot 0), the second of another (slot 1, a plain material).
    weights = np.array([0, 128, 255, 128, 128, 128], np.uint8)
    tris = np.array([[0, 1, 2], [3, 4, 5]])
    out = paint.curved(weights, tris, np.array([0, 1]), (mat, 0x1234))
    banks.close()
    assert out[0] == 0 and out[2] == 255
    assert (out[3:] == 128).all()
    assert out[1] > 200 if bent else out[1] == 128


def test_chipped_lays_the_first_layer_in_the_second_layers_chips():
    from heat3d_ext_r6.maps import levelpaint

    brick = np.zeros((4, 4, 3), np.uint8) + np.array([180, 150, 110], np.uint8)
    plaster = np.full((8, 8, 3), 128, np.uint8)
    mask = np.full((8, 8), 255, np.uint8)
    mask[:4, :4] = 0  # a chip in one corner
    mask[4:, 4:] = 128
    out = levelpaint.chipped(plaster, brick, mask)
    assert out.shape == (8, 8, 3) and out.dtype == np.uint8
    assert (out[:4, :4] == [180, 150, 110]).all()  # the brick through the chip
    assert (out[:4, 4:] == 128).all()  # the plaster where the mask is white
    assert np.allclose(out[6, 6], [154, 139, 119], atol=1)  # half of each


@pytest.mark.parametrize("shader,chip,second", [(0x8B5CCB684, "top", "top"), (0x8B5CCB684, 255, "second"),
                                                (0x8B5CCB684, 0, "second"), (0xB497A396, "top", "second"),
                                                (0x8B5CCB684, "scratches", "second")])
def test_a_plaster_layers_chips_show_the_layer_under_it(tmp_path, shader, chip, second):
    from heat3d_ext_r6.maps import levelpaint, mapexport

    # Grey brick (first), brown plaster (second) and the plaster's chip mask (use 6, BC4): chipped in its top half,
    # or white or black all over (no chips; black is a stand-in), or mostly dark (a scratch mask: no chips).
    mat, s1, s2, s3, d1, d2, d3, x1, x2, x3 = (0x5E000001E0 + i for i in range(10))
    resources = [
        (shader, level.SHADER, _resource(level.SHADER, shader, b"")),
        (mat, level.MATERIAL, _material(mat, [shader, s1, s2, s3])),
        (s1, textures.STUB, _stub(s1, textures.COLOUR, d1)),
        (s2, textures.STUB, _stub(s2, textures.COLOUR, d2)),
        (s3, textures.STUB, _stub(s3, levelpaint.CHIP_MASK, d3)),
        (d1, textures.DESCRIPTOR, _descriptor(d1, 0, 2, 16, 16, [x1])),
        (d2, textures.DESCRIPTOR, _descriptor(d2, 0, 2, 16, 16, [x2])),
        (d3, textures.DESCRIPTOR, _descriptor(d3, levelpaint.CHIP_MASK, 14, 16, 16, [x3])),
    ]
    folder = tmp_path / "unpacked" / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, b) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(b)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "x_bnk_textures0.forge", [(x1, _data(x1, _bc1(GREY, 16, 16))), (x2, _data(x2, _bc1(0x7A04, 16, 16))),
                                           (x3, _data(x3, _bc4(0, 16, 4) + _bc4(255, 16, 12) if chip == "top"
                                                      else _bc4(255, 16, 4) + _bc4(0, 16, 12) if chip == "scratches"
                                                      else _bc4(chip, 16, 16)))])
    banks = textures.Banks(game, _no_oodle, None)
    paint = levelpaint.LevelPaint(level.Library(tmp_path / "unpacked", kinds=mapexport.LEVEL_KINDS), banks, size=8)
    got = paint.second_layer(mat, d2)
    first, plaster = paint._descriptor_pixels(d1)[..., :3], paint._descriptor_pixels(d2)[..., :3]
    w = glb.Writer()
    layers = w.materials[paint.material(w, mat)]["extras"]["layers"]
    banks.close()
    assert got.shape == plaster.shape
    # The chip mask goes into the file as its own entry (slot -1, so an older reader skips it) only where it chips.
    masks = [l for l in layers if l.get("role") == levelpaint.MASK_LAYER]
    assert [l["slot"] for l in layers if l["slot"] >= 0] == [0, 1]
    if second == "top":
        assert len(masks) == 1 and masks[0]["slot"] == -1 and masks[0]["shapes"] == 1
        from io import BytesIO

        from PIL import Image

        view = w.views[w.images[w.textures[masks[0]["texture"]]["source"]]["bufferView"]]
        im = Image.open(BytesIO(bytes(w.blob[view["byteOffset"]:view["byteOffset"] + view["byteLength"]])))
        px = np.asarray(im.convert("L"))  # dark in the top quarter (the chips), white below
        assert px[: px.shape[0] // 8].mean() < 60 and px[px.shape[0] // 2:].mean() > 200
    else:
        assert masks == []
    if second == "top":
        q = got.shape[0] // 4  # chipped in its top quarter
        assert (got[:q - 1] == first[:q - 1]).all() and (got[q + 1:] == plaster[q + 1:]).all()
    else:
        assert (got == plaster).all()


def test_an_entitys_tint_record_is_read():
    mat = 0x5E000002A0
    cols = [(0.73, 0.73, 0.73), (0.73, 0.73, 0.73), (0.404, 0.486, 0.627), (0.73, 0.73, 0.73)]
    body = b"\x00" * 7 + level.TINT + struct.pack("<Q", mat) + b"".join(struct.pack("<4f", *c, 1.0) for c in cols) + b"\x00" * 4
    got = level.tints(body, np.array([mat], np.uint64))
    assert list(got) == [mat] and np.allclose(got[mat][2], cols[2], atol=1e-6)
    # Not a material, or not four colours: nothing.
    assert level.tints(body, np.array([mat + 1], np.uint64)) == {}
    broken = body.replace(struct.pack("<f", 1.0), struct.pack("<f", 0.5), 1)
    assert level.tints(broken, np.array([mat], np.uint64)) == {}


def test_a_tinted_plaster_is_painted_in_its_entitys_colour(tmp_path):
    from heat3d_ext_r6.maps import levelpaint, mapexport

    # Two-layer wall (8b5ccb684): grey first layer, light grey plaster second, no chips (mask white all over); an entity
    # paints the plaster blue (third colour) and leaves the first layer (first colour 0.73: as it is).
    shader = 0x8B5CCB684
    mat, s1, s2, s3, d1, d2, d3, x1, x2, x3 = (0x5E000003E0 + i for i in range(10))
    resources = [
        (shader, level.SHADER, _resource(level.SHADER, shader, b"")),
        (mat, level.MATERIAL, _material(mat, [shader, s1, s2, s3])),
        (s1, textures.STUB, _stub(s1, textures.COLOUR, d1)),
        (s2, textures.STUB, _stub(s2, textures.COLOUR, d2)),
        (s3, textures.STUB, _stub(s3, levelpaint.CHIP_MASK, d3)),
        (d1, textures.DESCRIPTOR, _descriptor(d1, 0, 2, 16, 16, [x1])),
        (d2, textures.DESCRIPTOR, _descriptor(d2, 0, 2, 16, 16, [x2])),
        (d3, textures.DESCRIPTOR, _descriptor(d3, levelpaint.CHIP_MASK, 14, 16, 16, [x3])),
    ]
    folder = tmp_path / "unpacked" / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, b) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(b)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    game = tmp_path / "game"
    game.mkdir()
    _bank(game / "x_bnk_textures0.forge", [(x1, _data(x1, _bc1(GREY, 16, 16))), (x2, _data(x2, _bc1(0xC618, 16, 16))),
                                           (x3, _data(x3, _bc4(255, 16, 16)))])
    banks = textures.Banks(game, _no_oodle, None)
    paint = levelpaint.LevelPaint(level.Library(tmp_path / "unpacked", kinds=mapexport.LEVEL_KINDS), banks, size=8)
    n = level.TINT_NEUTRAL
    assert paint.tinted(mat, ((n, n, n),) * 4) == mat  # neutral: the material itself
    blue = ((n, n, n), (n, n, n), (0.404, 0.486, 0.627), (n, n, n))
    tid = paint.tinted(mat, blue)
    assert tid != mat and paint.tinted(mat, blue) == tid and paint.base(tid) == mat
    plain, painted = paint.second_layer(mat, d2), paint.second_layer(tid, d2)
    grey = plain.reshape(-1, 3).mean(0)
    want = np.clip(np.rint(grey * np.array([0.404, 0.486, 0.627]) / n), 0, 255)
    assert np.abs(painted.reshape(-1, 3).mean(0) - want).max() <= 1 and painted[..., 2].mean() > painted[..., 0].mean() + 30
    # The first layer is left as it is; the variant keeps the material's name (its surface maps go with it).
    assert (paint._pixels(tid)[0] == paint._pixels(mat)[0]).all()
    w = glb.Writer()
    assert w.materials[paint.material(w, tid)]["name"] == f"{mat:x}"
    banks.close()
