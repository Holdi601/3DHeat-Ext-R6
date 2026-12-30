"""The movements, on made-up records: clips, a skeleton, replacement tables, state names, and a pack's clips file."""

from __future__ import annotations

import json
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from heat3d_ext_r6.maps import clips

HIP, KNEE = 0xAAAA0001, 0xAAAA0002
H = np.sqrt(0.5)


def _record(kind: int, times: bytes, which: bytes, keys: np.ndarray, count: int) -> bytes:
    return struct.pack("<BIII", kind, 0, count, len(keys)) + times + which + np.asarray(keys, "<f4").tobytes()


def _clip(records: list[bytes], bones: list[int], words: list[int], flag: int = 0, seconds: float = 1.0) -> bytes:
    head = struct.pack("<HH", 4, 2) + b"meta" + b"\0\0\0\0"
    body = struct.pack("<IQIfI", clips.CLIP, 0x5E00000001, clips.CLIP, seconds, 0) + struct.pack("<fI", 1.0, 0)
    body += struct.pack("<BI", flag, len(words)) + np.array(words, "<u2").tobytes() + b"\0" * 7
    for b in bones:
        body += clips.TRACK + struct.pack("<IQ", b, 0)
    return head + body + b"\0" * 31 + struct.pack("<I", len(bones)) + b"".join(records)


def test_a_clip_with_shared_own_and_indexed_times():
    turn = _record(2, b"", b"", np.array([[0, 0, 0, 1], [0, 0, H, H], [0, 0, 1, 0]]), 3)
    place = _record(3, bytes([60, 120]), bytes([0, 1, 0]), np.array([[0, 0, 1], [0, 0, 2]]), 3)
    still = _record(1, struct.pack("<H", 120), b"", np.array([[0, 0, 0, 1]]), 2)
    c = clips.decode(_clip([turn, place, still], [HIP, HIP, KNEE], [3, 60, 120]))
    assert c.seconds == 1.0
    assert np.allclose(c.turns[HIP][0], [0, 0.5, 1])
    assert np.allclose(clips.at(c.places[HIP], np.array([0, 0.25, 0.5, 1]))[:, 2], [1, 1.5, 2, 1])
    assert np.allclose(clips.at(c.turns[HIP], np.array([0.5]))[0], [0, 0, H, H])
    assert len(c.turns[KNEE][1]) == 2


def test_shared_times_by_mask():
    a = _record(2, b"", b"", np.array([[0, 0, 0, 1], [0, 0, 1, 0]]), 2)
    b = _record(2, b"", b"", np.array([[0, 0, 0, 1], [0, 0, H, H], [0, 0, 1, 0]]), 3)
    c = clips.decode(_clip([a, b], [HIP, KNEE], [0b01, 2, 120, 0b10, 3, 40, 120], flag=1))
    assert len(c.turns[HIP][0]) == 2 and np.allclose(c.turns[KNEE][0], [0, 1 / 3, 1])


def test_masks_leave_the_events_out():
    """16 bones and an event: 17 tracks, but masks of one word."""
    a = _record(2, b"", b"", np.array([[0, 0, 0, 1], [0, 0, 1, 0]]), 2)
    bones = list(range(1, 17))
    c = clips.decode(_clip([a] * 16 + [b"\x0f" + bytes(40)], [*bones, KNEE], [0xFFFF, 2, 120], flag=1))
    assert set(c.turns) == set(bones)


def test_events_end_the_bones_and_other_layouts_are_refused():
    a = _record(2, b"", b"", np.array([[0, 0, 0, 1], [0, 0, 1, 0]]), 2)
    assert set(clips.decode(_clip([a, b"\x0f" + bytes(40)], [HIP, KNEE], [2, 120])).turns) == {HIP}
    good = _clip([a], [HIP], [2, 120])
    for bad in (good[:40], good[:-8], good.replace(struct.pack("<I", clips.CLIP), b"\1\1\1\1"), b""):
        with pytest.raises(clips.ClipError):
            clips.decode(bad)
    huge = bytearray(good)
    at = good.index(clips.TRACK) + 16 + 31
    huge[at:at + 4] = struct.pack("<I", 1 << 30)  # a wrong number of tracks must not be believed
    with pytest.raises(clips.ClipError):
        clips.decode(bytes(huge))
    with pytest.raises(clips.ClipError):
        clips.decode(_clip([_record(2, b"", b"", np.array([[0, 0, 0, 3], [0, 0, 1, 0]]), 2)], [HIP], [2, 120]))


def _skeleton() -> bytes:
    def bone(rid, name, parent, place):
        f = [0, 0, 0, 1, 0, 0, 0, 1, *place, 1, 0, 0, 0, 1]
        return (struct.pack("<Q", rid) + clips.BONE + struct.pack("<IQ", name, parent << 8) + b"\0" * 4 + clips.PLACE
                + struct.pack("<16f", *f))

    return b"head" * 4 + bone(0x5E00000010, HIP, 0, (0, 0, 1)) + bone(0x5E00000011, KNEE, 0x5E00000010, (0, 0.5, 0))


def test_a_skeleton_posed_by_a_clip():
    bones = clips.skeleton(_skeleton())
    assert [(b.name, b.parent) for b in bones] == [(HIP, -1), (KNEE, 0)]
    c = clips.decode(_clip([_record(2, b"", b"", np.array([[0, 0, 0, 1], [0, 0, H, H]]), 2)], [HIP], [2, 120]))
    P, _ = clips.pose(bones, c, np.array([0.0, 1.0]))
    assert np.allclose(P[0, 1], [0, 0.5, 1]) and np.allclose(P[1, 1], [-0.5, 0, 1])


def test_an_items_clips_stand_behind_the_general_ones():
    a, b, c = 0x5E00000021, 0x5E00000022, 0x5E00000023
    q = lambda v: struct.pack("<Q", v)
    body = b"\1" * 8 + b"\x05\x78\x00\x0a" + q(a) + b"\x00\x00\x00\x0a" + q(b) + b"\x00\x00\x00\x0a" + q(c)
    assert clips.swaps(body, {a, b, c}) == [(a, b)]


def test_a_states_name_stands_after_its_clips():
    a, b = 0x5E00000021, 0x5E00000022
    name = lambda s: b"\xff\xff\xff\xff" + bytes([len(s), 1]) + s
    body = (struct.pack("<HH", 4, 2) + b"meta" + b"\0" * 20 + struct.pack("<Q", a) + b"\0" * 9 + name(b"ThrowHigh")
            + b"\0" * 5 + struct.pack("<Q", b) + b"\0" * 9 + name(b"DeployProne"))
    assert clips.states(body, np.array([a, b], np.uint64)) == {a: {"ThrowHigh"}, b: {"DeployProne"}}


def test_a_figure_and_its_clips_file(tmp_path):
    """The joints a part hangs on, a bone the skeleton does not know going with the nearest, and what a layer leaves out."""
    m = clips.Movements.__new__(clips.Movements)
    m.bones = [clips.Bone(HIP, -1, np.array([0, 0, 1.0]), np.array([0, 0, 0, 1.0])),
               clips.Bone(clips.SPINE, 0, np.array([0, 0, 0.5]), np.array([0, 0, 0, 1.0])),
               clips.Bone(KNEE, 0, np.array([0, 0, -0.5]), np.array([0, 0, 0, 1.0]))]
    m.index = {b.name: k for k, b in enumerate(m.bones)}
    P, Q = clips.pose(m.bones, None, np.zeros(1))
    m.rest_place, m.rest_turn = P[0], Q[0]
    turn = np.array([[0, 0, 0, 1], [0, 0, H, H]])
    m._sampled = {clips.BASE["idle"][0]: (1.0, {0: turn, 1: turn, 2: turn}, {})}
    part = SimpleNamespace(bones=[(clips.SPINE, np.zeros(3)), (0x1234, np.array([0, 0, 1.45]))],
                           skin=[(np.array([[0, 1, 0, 0]], np.uint8), np.array([[200, 55, 0, 0]], np.uint8))])
    f = clips.Figure(m, {"head": part})
    j, w = f.skin("head", *part.skin[0])
    assert j.tolist() == [[2, 2, 0, 0]] and w.tolist() == [[200, 55, 0, 0]]  # 0 is the figure, 1 the hip, 2 the spine
    idle = clips.BASE["idle"][0]
    d = {"clip": idle, "state": "Idle", "loop": True, "speed": 0, "layer": False}
    names = f.write(tmp_path / "x.clips.glb", {"idle": d, "cast:x": {**d, "layer": True, "loop": False}}, "", "x")
    assert names["idle"]["seconds"] == 1.0 and names["cast:x"]["layer"] and names["idle"]["mappedFrom"].startswith("Idle ")
    raw = (tmp_path / "x.clips.glb").read_bytes()
    doc = json.loads(raw[20:20 + struct.unpack_from("<I", raw, 12)[0]])
    moved = [{doc["nodes"][c["target"]["node"]]["name"] for c in a["channels"]} for a in doc["animations"]]
    assert moved == [{f"{HIP:08x}", f"{clips.SPINE:08x}", f"{KNEE:08x}"}, {f"{clips.SPINE:08x}"}]
    bind = f.bind()
    top = np.linalg.inv(bind[1])[:3, 3]
    assert np.allclose(top, [0, 1, 0])  # the hip, 1 m up: the pack's y


def test_a_meshs_weights_four_or_eight_bones(monkeypatch):
    from heat3d_ext_r6.maps import models

    def read(share):
        share = np.array(share, np.uint8)
        n, each = share.shape
        stride = 28 + 2 * each
        monkeypatch.setattr(models, "_layout", lambda body: (5, n, stride, n * stride, 0, 0))
        joints = np.tile(np.arange(each, dtype=np.uint8), (n, 1))
        streams = [a[:, k:k + 4].tobytes() for a in (joints, share) for k in range(0, each, 4)]
        return models.weights(bytes(5 + n * 28) + b"".join(streams))

    joints, share = read([[200, 55, 0, 0], [100, 80, 40, 35]])
    assert joints.tolist() == [[0, 1, 2, 3]] * 2 and share.tolist() == [[200, 55, 0, 0], [100, 80, 40, 35]]
    joints, share = read([[255] + [0] * 7, [100, 80, 40, 20, 15, 0, 0, 0]])
    assert joints.shape == (2, 4) and share.sum(1).tolist() == [255, 255] and share[1, 0] > 100
    assert read([[10, 10, 0, 0]]) is None  # no weights in this layout
