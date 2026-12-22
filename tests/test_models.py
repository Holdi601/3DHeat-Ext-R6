"""The operator models on a synthetic unpacked archive: names, uniform and headgear chains, skinned meshes, bones."""

from __future__ import annotations

import json
import struct

import numpy as np

from heat3d_ext_r6 import game
from heat3d_ext_r6.maps import glb, models

OP, ABILITY, UNIFORM, HEADGEAR = 0x5E00000010, 0x5E00000011, 0x5E00000012, 0x5E00000013
LINK, PREFAB, WRAP_BODY, WRAP_HEAD, WRAP_HAT = 0x5E00000020, 0x5E00000021, 0x5E00000030, 0x5E00000031, 0x5E00000032
LINK2, PREFAB2 = 0x5E00000022, 0x5E00000023
BODY, HEAD, HAT = 0x5E00000040, 0x5E00000041, 0x5E00000042


def _resource(kind: int, rid: int, payload: bytes) -> bytes:
    body = struct.pack("<IQ", kind, rid) + payload
    return struct.pack("<HH", 4, 2) + b"meta" + struct.pack("<I", len(body)) + body


def _ids(*ids: int) -> bytes:
    return b"".join(b"\x01\x00\x00\x00" + struct.pack("<Q", i) for i in ids)


def _skinned(rid: int, points: np.ndarray, lods: list[list[tuple[int, int, int]]]) -> bytes:
    """A skinned mesh: float32 positions first in the vertex bytes, u16 triangles after, levels one after the other."""
    stride = 32
    vbytes = len(points) * stride
    vertex_block = np.asarray(points, "<f4").tobytes()
    vertex_block += b"\x00" * (vbytes - len(vertex_block))
    index_block = np.array([t for lod in lods for t in lod], dtype="<u2").tobytes()
    words = [models.MESH, 0, 0, 0, 0, 0, 1, stride, vbytes, len(index_block), 0, 7] + [0] * 12
    return _resource(models.MESH, rid, struct.pack("<24I", *words) + vertex_block + index_block)


def _wrapper(rid: int, mesh: int, bones: dict[int, tuple[float, float, float]]) -> bytes:
    recs = b""
    for h, (x, y, z) in bones.items():
        inv = np.eye(4)
        inv[3, :3] = (-x, -y, -z)  # the inverse bind matrix of a bone at (x, y, z), row-vector form
        recs += models.BONE + struct.pack("<I", h) + inv.astype("<f4").tobytes()
    return _resource(models.WRAPPER, rid, struct.pack("<I", len(bones)) + recs + _ids(mesh))


def _box(lo, hi, n_extra: int = 0) -> np.ndarray:
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    pts = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    return np.array(pts + [(x0, y0, z0)] * n_extra, dtype=np.float64)


#: The box's six sides, then the same sides again as the next level of detail.
SIDES = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
         (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
#: A body in two submeshes over their own vertex ranges (vertices 0-7 and 10-17), per level.
BODY_LOD0 = SIDES + [(a + 10, b + 10, c + 10) for a, b, c in SIDES]
BODY_LOD1 = SIDES[:6] + [(a + 10, b + 10, c + 10) for a, b, c in SIDES[:6]]

BONES = {0xDED10611: (0, 0, 1.0), 0x1630ABF4: (0, 0, 1.22), 0x2D4660A8: (-0.02, 0, 1.49),
         0xF60647E5: (0.02, 0, 1.49), 0xCEFA24D8: (-0.09, 0, 0.97), 0xDC54D032: (0.09, 0, 0.97),
         0x7F9D9777: (-0.16, 0, 0.52), 0x78C2D910: (0.16, 0, 0.52), 0x58988870: (-0.23, 0, 0.11),
         0x9B14362C: (0.23, 0, 0.11), 0x78819F37: (-0.19, 0, 1.45), 0x384C3AA5: (0.19, 0, 1.45),
         0x38E4FAFF: (-0.36, 0, 1.26), 0x7257A1AA: (0.38, 0, 1.25), 0xB675F36C: (-0.49, 0.15, 1.14),
         0x75F94D30: (0.49, 0.15, 1.14), 0x12345678: (0.5, 0.2, 1.1)}


def _cache(tmp_path, ability: bytes | None = None):
    root = tmp_path / "unpacked"
    name = b"!!PANACHE"
    if ability is None:
        ability = b"\x4d\xce\xc9\x5f" + struct.pack("<I", len(name)) + name
    body_pts = np.r_[_box((-0.3, -0.15, 0.0), (0.3, 0.15, 0.9), n_extra=2), _box((-0.3, -0.15, 0.9), (0.3, 0.15, 1.5))]
    resources = [
        (OP, models.OPERATOR, _resource(models.OPERATOR, OP, _ids(ABILITY))),
        (ABILITY, models.ABILITY, _resource(models.ABILITY, ABILITY, ability)),
        (UNIFORM, models.UNIFORM, _resource(models.UNIFORM, UNIFORM, _ids(LINK, OP))),
        (HEADGEAR, models.HEADGEAR, _resource(models.HEADGEAR, HEADGEAR, _ids(LINK2, OP))),
        (LINK, models.LINK, _resource(models.LINK, LINK, _ids(PREFAB))),
        (PREFAB, models.PREFAB, _resource(models.PREFAB, PREFAB, _ids(WRAP_BODY))),
        (LINK2, models.LINK, _resource(models.LINK, LINK2, _ids(PREFAB2))),
        (PREFAB2, models.PREFAB, _resource(models.PREFAB, PREFAB2, _ids(WRAP_HEAD, WRAP_HAT))),
        (WRAP_BODY, models.WRAPPER, _wrapper(WRAP_BODY, BODY, BONES)),
        (WRAP_HEAD, models.WRAPPER, _wrapper(WRAP_HEAD, HEAD, {})),
        (WRAP_HAT, models.WRAPPER, _wrapper(WRAP_HAT, HAT, {})),
        (BODY, models.MESH, _skinned(BODY, body_pts, [BODY_LOD0, BODY_LOD1])),
        # The head reaches down to the neck (z up); the hat is one of the few models stored with y up.
        (HEAD, models.MESH, _skinned(HEAD, _box((-0.1, -0.1, 1.4), (0.1, 0.1, 1.8)), [SIDES])),
        (HAT, models.MESH, _skinned(HAT, _box((-0.12, 1.65, -0.13), (0.12, 1.86, 0.14)), [SIDES])),
    ]
    folder = root / "datapc64"
    folder.mkdir(parents=True)
    entries = []
    for i, (rid, kind, body) in enumerate(resources):
        f = f"{i:04d}_{rid:016x}.bin"
        (folder / f).write_bytes(body)
        entries.append({"entry": f"{i:x}", "resources": [{"id": f"{rid:x}", "kind": f"{kind:08x}", "file": f}]})
    (folder / "index.json").write_text(json.dumps({"archive": "datapc64.forge", "complete": True, "entries": entries}))
    return root


def test_split_lods():
    lods = models.split_lods(np.array(BODY_LOD0 + BODY_LOD1))
    assert [len(t) for t in lods] == [24, 12]
    assert len(models.split_lods(np.array(SIDES))) == 1


def test_decode_and_up_axis():
    body = _skinned(HAT, _box((-0.12, 1.65, -0.13), (0.12, 1.86, 0.14)), [SIDES, SIDES])
    pos, lods = models.decode_skinned(body)
    assert models.skinned(body) and len(pos) == 8 and len(lods) == 1
    z = models._z_up(pos)
    assert np.isclose(z[:, 2].max(), 1.86) and np.isclose(z[:, 2].min(), 1.65)
    # Into the pack frame: game y (forward) -> x, z (up) -> y, x (right) -> z.
    assert models.to_pack(np.array([1.0, 2.0, 3.0])).tolist() == [2.0, 3.0, 1.0]


def test_names():
    assert models.display("!!PANACHE") == "Sens"
    assert models.display("!!THERMITE") == "Thermite"
    assert models.slug("Nøkk") == "nokk" and models.slug("Capitão") == "capitao" and models.slug("Solid Snake") == "solid-snake"


def test_pack(tmp_path):
    out = tmp_path / "pack"
    pack = models.build(_cache(tmp_path), out)
    assert pack["format"] == "3dheat-model-pack" and list(pack["units"]) == ["sens"]
    u = pack["units"]["sens"]
    assert u["domain"] == "person" and u["kind"] == "operator" and u["name"] == "Sens"
    assert u["parts"] == ["body", "head", "headgear"]
    assert u["tris"] == [24 + 12 + 12, 12 + 12 + 12, 12 + 12 + 12]  # body levels 0, 1, 1 again; head, hat
    assert u["lodSources"] == ["lod0", "lod1", "lod1"]
    assert abs(u["height"] - 1.86) < 1e-3
    rig = u["rig"]
    assert rig["format"] == 1 and rig["pose"] == "apose" and rig["armed"] is False
    pts = rig["points"]
    assert len(pts) == 16  # neck from the collarbones, head from the head model, left elbow from its twist bone
    assert pts["pelvis"] == [0.0, 1.0, 0.0]
    assert pts["wrist_l"] == [0.15, 1.14, -0.49] and pts["wrist_r"][2] > 0
    assert np.isclose(pts["neck"][1], 1.49) and np.isclose(pts["head"][1], 1.6)
    doc, blob = glb.read(out / "sens.glb")
    root = doc["nodes"][doc["scenes"][0]["nodes"][0]]
    assert doc["scenes"][0]["nodes"] == [len(doc["nodes"]) - 1]
    assert root["name"] == "unit" and root["extras"]["rig"] == rig
    lods = [doc["nodes"][c] for c in root["children"]]
    assert [n["name"] for n in lods] == ["lod0", "lod1", "lod2"]
    hat = next(doc["nodes"][c] for c in lods[0]["children"] if doc["nodes"][c]["name"] == "headgear")
    p = glb.accessor(doc, blob, doc["meshes"][hat["mesh"]]["primitives"][0]["attributes"]["POSITION"])
    assert np.isclose(p[:, 1].max(), 1.86)  # stood up: y is up in the pack
    on_disk = json.loads((out / "model-pack.json").read_text(encoding="utf-8"))
    assert on_disk["units"]["sens"]["sha256"] == u["sha256"]


def test_operator_named_by_the_replays_id(tmp_path):
    """An ability record without a working name (Thorn's) still names its operator: by the replay id it holds."""
    thorn = next(i for i, n in game.OPERATORS.items() if n == "Thorn")
    pack = models.build(_cache(tmp_path, ability=b"\x00" * 12 + struct.pack("<Q", thorn) + b"\x00" * 8), tmp_path / "p")
    assert list(pack["units"]) == ["thorn"] and pack["units"]["thorn"]["name"] == "Thorn"
    # The replays' name wins over the working name, so a replay's operator always finds its model.
    sens = next(i for i, n in game.OPERATORS.items() if n == "Sens")
    assert models.replay_name(b"\x09\x00\x00\x00!!PANACHE" + struct.pack("<Q", sens)) == "Sens"
    # Two different operators' ids in one record say nothing.
    assert models.replay_name(struct.pack("<QQ", thorn, sens)) is None and models.replay_name(b"") is None


def test_resizing_keeps_colour_where_alpha_is_zero(monkeypatch):
    # Alpha here is data (a mask), not opacity: Pillow alone would weight the colour by it and turn it black.
    from types import SimpleNamespace

    from heat3d_ext_r6.maps import textures

    rgba = np.zeros((64, 64, 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 200, 120, 40
    monkeypatch.setattr(textures, "describe", lambda *a: None)
    monkeypatch.setattr(textures, "colour_map", lambda *a: rgba)
    painter = models.Painter(SimpleNamespace(read=lambda rid: b""), None)
    small = painter._decode(1, True, (16, 16))
    assert small.shape == (16, 16, 4) and small[..., 3].max() == 0
    assert np.abs(small[..., :3].astype(int) - [200, 120, 40]).max() <= 1
