"""Which packets carry a position, and which positions are places (synthetic packets only)."""

from __future__ import annotations

import struct

import pytest
import zstandard

from heat3d_ext_r6 import rec, round as rnd, validate
from tests.test_rec import _header


def _update(component: int, fields: int, *floats: float, tail: int = 16) -> bytes:
    return b"\x60\x73\x85\xfe" + bytes([fields, component]) + struct.pack(f"<{len(floats)}f", *floats) + bytes(tail)


def _pos(data: bytes):
    return rec.position(data, 0, len(data))


def test_position_field_of_an_odd_component():
    assert _pos(_update(0x03, 0x80, -69.0, 20.5, 6.2)) == pytest.approx((-69.0, 20.5, 6.2))
    assert _pos(_update(0x01, 0xB8, -51.7, -1.0, -0.02)) is not None


def test_rotation_of_an_even_component_is_no_position():
    # Component 2's first field is a quaternion: (0.4999, -0.4999, -0.4999, 0.5) once read as a place.
    assert _pos(_update(0x02, 0x80, 0.4999, -0.4999, -0.4999, 0.5)) is None
    assert _pos(_update(0x02, 0xB8, 0.946, 0.161, -0.089, 0.27)) is None


def test_create_and_spawn_packets_are_no_updates():
    # A create packet: an id ("c8 d5 0b f0") where an update has its mask; read as floats, (8.6e-41, 0, 0).
    create = b"\x61\x73\x85\xfe\xc8\xd5\x0b\xf0" + bytes(30)
    assert _pos(create) is None
    spawn = b"\x62\x73\x85\xfe\x39\x7e\x2f\x57\x60" + bytes(7) + struct.pack("<3f", -58.1, 10.0, -3.8) + bytes(30)
    assert _pos(spawn) is None


def test_numbers_that_are_no_coordinates():
    assert _pos(_update(0x03, 0x80, 8.6e-41, 0.0, 0.0)) is None  # an id's bytes
    assert _pos(_update(0x03, 0x80, 0.0, 0.0, -100.0)) is None  # parked under the map
    assert _pos(_update(0x03, 0x80, float("nan"), 1.0, 1.0)) is None
    assert _pos(_update(0x03, 0x80, 1e9, 1.0, 1.0)) is None
    assert _pos(_update(0x03, 0x40, -60.0, 1.0, 1.0)) is None  # not the first field
    assert _pos(_update(0x03, 0x80, -60.0)[:17]) is None  # too short


def test_attached_component_relative_offset():
    assert _pos(_update(0x1F, 0xC0, 5.3e-9, 0.19, 0.04)) is None  # relative to what it hangs on
    assert _pos(_update(0x1F, 0xC0, -55.0, 12.0, 0.4)) == pytest.approx((-55.0, 12.0, 0.4))


def _track(points, start=0, step=1):
    return [(start + i * step, x, y, z, float("nan"), 0x80, 38) for i, (x, y, z) in enumerate(points)]


def _bodies(n=400):
    # Bodies walking a 40 x 30 m building, 3 floors.
    return [(-60.0 + (i % 40), -10.0 + (i % 30), float(4 * (i % 3))) for i in range(n)]


def test_extent_from_bodies():
    ext = validate.extent(_bodies())
    assert ext is not None
    assert ext.inside(-50.0, 0.0, 4.0)
    assert not ext.inside(0.5, 0.5, 0.5) or ext.x1 >= 0.5  # the origin only where the map reaches it
    assert not ext.inside(-50.0, 0.0, -100.0)
    assert validate.extent(_bodies(10)) is None


def test_placed_gadget_spike_is_dropped():
    # A Nitro Cell: six real rows, five rows of a quaternion-sized number near the origin, then back.
    pts = [(-63.9, -5.26, 0.95)] * 6 + [(0.946, 0.161, -0.089)] * 5 + [(-63.9, -5.26, 0.95)] * 4
    kept, dropped = validate.clean(_track(pts), "gadget", None)
    assert dropped == 5
    assert all(abs(s[1] + 63.9) < 1e-6 for s in kept)


def test_outside_the_map_is_dropped():
    ext = validate.extent(_bodies())
    pts = [(-55.0, 0.0, 1.0), (-55.0, 0.0, 1.0), (-55.0, 0.0, -150.0), (-55.0, 0.0, 1.0)]
    kept, dropped = validate.clean(_track(pts), "gadget", ext)
    assert dropped == 1 and len(kept) == 3


def test_stray_first_sample_is_dropped():
    pts = [(0.5, -0.5, -0.5)] + [(-60.0, 2.0, 1.0)] * 10
    kept, dropped = validate.clean(_track(pts), "gadget", None)
    assert dropped == 1 and kept[0][1] == -60.0


def test_pick_up_and_place_elsewhere_is_kept():
    # Placed, picked up, placed 30 m away 20 s later: a jump that stays, kept (a viewer shows it as a jump).
    pts = [(-60.0, 2.0, 1.0)] * 5
    later = [(-30.0, 2.0, 1.0)] * 5
    track = _track(pts) + _track(later, start=600)
    kept, dropped = validate.clean(track, "gadget", None)
    assert dropped == 0 and len(kept) == 10


def test_thrown_arc_is_kept():
    # Thrown at 12 m/s, 29 ticks a second, landing 10 m away: every step fits a gadget's speed.
    g, v = 9.81, 12.0
    pts = []
    for i in range(30):
        t = i / 29.0
        z = 1.5 + 5.0 * t - 0.5 * g * t * t
        if z < 0:
            break
        pts.append((-60.0 + v * t, 2.0, z))
    kept, dropped = validate.clean(_track(pts), "gadget", None)
    assert dropped == 0


def test_drone_teleport_to_the_corner_is_dropped():
    pts = [(-40.0 + 0.1 * i, 3.0, 0.1) for i in range(20)]
    pts[10] = (0.4999, -0.4999, -0.4999)
    kept, dropped = validate.clean(_track(pts), "drone", None)
    assert dropped == 1
    assert max(abs(a[1] - b[1]) for a, b in zip(kept, kept[1:])) < 0.5


def test_round_reads_only_position_fields(tmp_path):
    # One object, ticks 1-4: positions in component 3, a rotation in component 2 and a create packet between.
    head = b"\x00" * 64
    sec = bytes(8) + struct.pack("<II", 1, 2) + bytes(17)
    packets = {
        1: [_update(0x03, 0x80, -60.0, 5.0, 1.0)],
        2: [_update(0x02, 0x80, 0.4999, -0.4999, -0.4999, 0.5), b"\x61\x73\x85\xfe\xc8\xd5\x0b\xf0" + bytes(30)],
        3: [_update(0x03, 0x80, -60.1, 5.0, 1.0)],
        4: [_update(0x03, 0x80, -60.2, 5.0, 1.0)],
    }
    blocks = b""
    for tick, datas in packets.items():
        payload = struct.pack("<H", len(datas)) + b"".join(
            struct.pack("<III", 0xF0190001, 0, len(d)) + d for d in datas)
        blocks += struct.pack("<III", tick, len(payload), 0) + payload
    blocks += struct.pack("<III", 5, 0, 0)
    f = tmp_path / "Match-R01.rec"
    f.write_bytes(_header() + zstandard.ZstdCompressor().compress(head + sec + blocks))
    rd = rnd.read_round(rec.read(f))
    assert [t[0] for t in rd.tracks[0xF0190001]] == [1, 3, 4]
    assert all(t[1] < -59 for t in rd.tracks[0xF0190001])


def test_mark_class_by_shots():
    from heat3d_ext_r6 import impacts
    m = lambda t: impacts.Impact(t, 1, 2, -60.0, 1.0, 1.0, 0.0, 0.0, 1.0, 1.0)  # noqa: E731
    marks = [m(100), m(120), m(400), m(98)]
    assert impacts.classify(marks, [90, 101]) == ["bullet hole", "bullet hole", "other", "bullet hole"]
    assert impacts.classify(marks, []) == ["other"] * 4
