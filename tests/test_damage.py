"""What happens to the level in a replay (`damage.py`), on synthetic packets only."""

from __future__ import annotations

import struct

import pytest
import zstandard

from heat3d_ext_r6 import damage, output, rec
from test_units import _body, _header

LEVEL = 0x60  # the upper half of the made-up level's entity ids
WALL, SLOT = 0x1000, 0x2000
BODY, PANEL, BOARD = 0xF0010001, 0xF0010002, 0xF0010003
SLUG = 0x3EA4172A81  # 0.3 m
RIFLE = 0x930B0CE3C
STUN = 0xF55E49B50
CHARGE = 0x5C9F2F26CD  # a breach charge: 1.5 x 2 m
HARD = 0x38FD1CF6EE  # a hard breacher's
UPRIGHT = (0.0, 0.0, 0.0, 1.0)
AXES = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def _packet(obj: int, data: bytes, aux: int = 0) -> bytes:
    return struct.pack("<III", obj, aux, len(data)) + data


def _record(points, kind: int, source: int = BODY, strength: float = 1.0) -> bytes:
    b = bytearray(109)
    struct.pack_into("<3f", b, 1, *points[0])
    struct.pack_into("<I", b, 33, source)
    struct.pack_into("<Q", b, 49, kind)
    struct.pack_into("<9f", b, 65, *AXES)
    struct.pack_into("<I", b, 105, len(points))
    for p in points:
        b += struct.pack("<3f3f", *p, 0.0, 1.0, 0.0) + bytes(8) + struct.pack("<if", -1, strength)
    return bytes(b)


def _spawn(place) -> bytes:
    return damage.SPAWN + bytes(12) + struct.pack("<3f4f", *place, *UPRIGHT) + bytes(20)


def _hits(*records: bytes) -> bytes:
    return rec.UPDATE + bytes([0x40, len(records), 0, 0, 0]) + b"".join(records)


def _create(type_id: int) -> bytes:
    return damage.CREATE + bytes(30) + damage.TYPE_MARK + struct.pack("<Q", type_id) + bytes(20)


def _at(place) -> bytes:
    return rec.UPDATE + bytes([0xC0, 3]) + struct.pack("<3f", *place) + bytes(4) + struct.pack("<4f", *UPRIGHT) + bytes(9)


def _onto(slot: int) -> bytes:
    return rec.UPDATE + bytes([0x40, 4]) + struct.pack("<Q", slot)


def _read(tmp_path, ticks, before=b""):
    f = tmp_path / "Match-R01.rec"
    f.write_bytes(_header() + zstandard.ZstdCompressor().compress(before + _body(ticks)))
    return damage.read(rec.read(f))


def test_a_hit_is_named_by_the_levels_own_id_and_placed_in_the_world(tmp_path):
    hits, _ = _read(tmp_path, {
        2: [_packet(WALL, _spawn((10.0, 5.0, 4.0)), LEVEL)],
        9: [_packet(WALL, _hits(_record([(0.5, 0.0, 1.0), (0.7, 0.0, 1.1)], SLUG, strength=0.5)), LEVEL)],
    })
    assert [h.entity for h in hits] == [(LEVEL << 32) | WALL] * 2
    assert hits[0].point == (10.5, 5.0, 5.0) and hits[1].point == (10.7, 5.0, 5.1)
    assert hits[0].source == BODY and hits[0].tick == 9
    assert hits[0].r == 0.15  # half its strength left: half its radius


def test_what_a_kind_opens(tmp_path):
    hits, _ = _read(tmp_path, {
        2: [_packet(WALL, _spawn((0.0, 0.0, 0.0)), LEVEL)],
        3: [_packet(WALL, _hits(_record([(0.0, 0.0, 1.0)], RIFLE)), LEVEL)],
        4: [_packet(WALL, _hits(_record([(1.0, 0.0, 1.0)], STUN)), LEVEL)],
        5: [_packet(WALL, _hits(_record([(2.0, 0.0, 1.0)], CHARGE)), LEVEL)],
    })
    rifle, stun, charge = hits
    assert 0 < rifle.r <= 0.05 and not stun.opens
    assert charge.box == (0.75, 0.3, 1.0) and charge.axes[2] == (0.0, 0.0, 1.0)


def test_a_whole_state_does_not_repeat_the_hits_told_before(tmp_path):
    one = _record([(0.0, 0.0, 1.0)], SLUG)
    state = rec.UPDATE + bytes([0xC0, 0x1F]) + struct.pack("<3f", 0, 0, 0) + bytes(4) + struct.pack("<4f", *UPRIGHT) + bytes(4)
    state += struct.pack("<I", 2) + one + b"\xfe"
    hits, _ = _read(tmp_path, {2: [_packet(WALL, _spawn((0.0, 0.0, 0.0)), LEVEL)],
                               3: [_packet(WALL, _hits(one), LEVEL)], 9: [_packet(WALL, state, LEVEL)]})
    assert len(hits) == 1


def _reinforced(tmp_path, more=None):
    ticks = {
        10: [_packet(PANEL, _create(0x614D70C119))],
        12: [_packet(PANEL, _at((4.0, 2.0, 0.0)))],
        400: [_packet(PANEL, _onto((LEVEL << 32) | SLOT))],
        # On its slot, a panel's packets are relative to that: no new place.
        401: [_packet(PANEL, _at((0.1, 0.0, 0.0)))],
    }
    ticks.update(more or {})
    return _read(tmp_path, ticks)


def test_a_reinforced_wall_is_its_slot_with_its_size_from_when_it_was_begun(tmp_path):
    _, (f,) = _reinforced(tmp_path)
    assert (f.kind, f.entity, f.start, f.tick) == ("wall", (LEVEL << 32) | SLOT, 10, 400)
    assert (f.x, f.y, f.z) == (4.0, 2.0, 0.0) and f.size == (-1.0, 0.0, 1.0, 2.98)


def test_something_put_on_a_slot_at_once_is_no_reinforcement(tmp_path):
    _, fits = _read(tmp_path, {10: [_packet(PANEL, _create(0x614D70C119)), _packet(PANEL, _at((4.0, 2.0, 0.0)))],
                               20: [_packet(PANEL, _onto((LEVEL << 32) | SLOT))]})
    assert fits == []


def test_only_a_hard_breacher_opens_a_reinforced_panel(tmp_path):
    hits, fits = _reinforced(tmp_path, {
        500: [_packet(PANEL, rec.UPDATE + bytes([0x20, 1, 0, 0, 0]) + _record([(0.0, 1.0, 0.0)], CHARGE))],
        600: [_packet(PANEL, rec.UPDATE + bytes([0x20, 1, 0, 0, 0]) + _record([(0.0, 1.0, 0.0)], HARD))],
    })
    assert [h.fitted for h in hits] == [PANEL, PANEL] and hits[0].point == (4.0, 3.0, 0.0)
    out = damage.changes(hits, fits, float, lambda _o: ("someone", ""))
    assert [(c["kind"], c["t"]) for c in out] == [("fit", 400.0), ("hole", 600.0)]
    assert out[1]["fit"] == 0 and out[0]["what"] == "wall" and out[0]["slot"] == str((LEVEL << 32) | SLOT)


def test_who_put_it_up_and_when_a_barricade_was_down():
    # x along the opening, y up from its top edge (2.12 m over the floor), z through it.
    f = damage.Fitted(100, 10, 1, BOARD, "barricade", 0.0, 0.0, 2.12, (0.7071068, 0.0, 0.0, 0.7071068),
                      size=damage.TYPES[0x5E8C09106A][1])
    builder = [(t, 0.3, 0.8, 0.0) for t in range(0, 110, 10)]
    passer = [(200 + 10 * i, 0.1, 1.0 - 0.3 * i, 0.0) for i in range(8)]
    beside = [(150 + 10 * i, 3.0, 1.0 - 0.3 * i, 0.0) for i in range(8)]
    damage.who([f], {"builder": builder, "far": [(t, 9.0, 0.8, 0.0) for t in range(0, 110, 10)]})
    assert f.player == "builder"
    damage.cleared([f], [damage.Hit(180, 1, (0, 0, 1), BODY, RIFLE, 0.03, fitted=BOARD)], [beside, passer])
    assert f.cleared == 180
    f.cleared = None
    damage.cleared([f], [], [beside])
    assert f.cleared is None


def _window(tmp_path, more=None):
    """A window's barricade the round began with: created before the first tick, its whole state in it."""
    state = rec.UPDATE + bytes([0xE0, 0x1F]) + struct.pack("<3f", 4.0, 2.0, 3.0) + bytes(4) + struct.pack("<4f", *UPRIGHT) + bytes(12)
    ticks = {1: [_packet(0xF0010009, _at((9.0, 9.0, 9.0)))], 5: [_packet(BOARD, state)]}
    ticks.update(more or {})
    before = _packet(0xF0010008, _create(0x1234)) + _packet(BOARD, _create(0x5E8C09106C))
    return _read(tmp_path, ticks, before)


def test_a_barricade_the_round_began_with_stands_and_is_nobodys(tmp_path):
    board = rec.UPDATE + bytes([0x20, 1, 0, 0, 0])
    hits, (f,) = _window(tmp_path, {500: [_packet(BOARD, board + _record([(0.1, -1.0, 0.0)], RIFLE))]})
    assert (f.kind, f.standing, f.tick, f.x, f.y, f.z) == ("barricade", True, 5, 4.0, 2.0, 3.0)
    assert f.size == damage.TYPES[0x5E8C09106C][1]
    damage.who([f], {"near": [(t, 4.0, 2.0, 2.0) for t in range(10)]})
    assert f.player is None
    fit, hole = damage.changes(hits, [f], float, lambda _o: ("", ""))
    assert fit["standing"] and "slot" not in fit and "player" not in fit
    assert (hole["fit"], hole["p"]) == (0, [4.1, 1.0, 3.0])


def test_a_barricade_falls_when_it_has_taken_enough():
    f = damage.Fitted(5, 5, 0, BOARD, "barricade", 0.0, 0.0, 2.12, size=damage.TYPES[0x5E8C09106C][1], standing=True)
    blow = next(k for k, v in damage.kinds().items() if v["force"] == 10000)
    shots = [damage.Hit(100 + i, 0, (0, 0, 1), BODY, RIFLE, 0.03, fitted=BOARD) for i in range(30)]
    blows = [damage.Hit(200 + i, 0, (0, 0, 1), BODY, blow, fitted=BOARD) for i in range(4)]
    assert damage.worn(shots) == 119 and damage.worn(blows) == 202 and damage.worn(shots[:19]) is None
    assert damage.worn(shots[:10] + blows) == 201
    damage.cleared([f], shots[:19], [])
    assert f.cleared is None
    damage.cleared([f], shots, [])
    assert f.cleared == 119


def test_a_gadget_goes_off_where_it_lay_as_its_object_leaves():
    lay = [(5, 0.0, 0.0, 1.0), (50, 4.0, 1.0, 0.1)]
    hit = damage.Hit(62, 1, (4.0, 1.0, 0.1), 7, STUN)
    out = damage.effects([hit], [(7, "Stun Grenade", 5, 55), (8, "Smoke Grenade", 5, 60), (9, "Smoke Grenade", 5, None),
                                 (10, "Barbed Wire", 5, 60)], {o: lay for o in (7, 8, 9, 10)})
    assert [(e.kind, e.tick, e.x, e.radius) for e in out] == [("stun", 55, 4.0, 3.0), ("smoke", 60, 4.0, None)]


def test_every_damage_kind_has_a_shape_and_a_force():
    for kind, shape in damage.kinds().items():
        assert kind > 0 and shape["force"] >= 0 and ("r" in shape) != ("box" in shape)
    assert damage.kinds()[HARD]["force"] >= damage.HARD > damage.kinds()[CHARGE]["force"]


@pytest.mark.parametrize("cut", [40, 100, 130])
def test_a_cut_packet_costs_nothing(tmp_path, cut):
    hits, fits = _read(tmp_path, {2: [_packet(WALL, _spawn((0.0, 0.0, 0.0)), LEVEL)],
                                  3: [_packet(WALL, _hits(_record([(0.0, 0.0, 1.0)], SLUG))[:cut], LEVEL)]})
    assert hits == [] and fits == []


def test_not_read_says_what_is_missing():
    text = " ".join(output.NOT_READ)
    assert "smoke grenade" in text and "2024" in text


def test_a_hatch_somebody_dropped_through_has_fallen():
    def shot(t, x, y=0.0, z=4.0, part=7):
        return damage.Hit(t, part, (x, y, z), 1, 0x92B315EA4, r=0.2)

    hits = [shot(100, 0.1), shot(100, 0.5), shot(160, 0.3), shot(900, 0.2)]
    down = [(t, 0.4, 0.2, 4.0 - max(0, t - 300) * 0.1) for t in range(200, 340, 5)]
    assert damage.fallen(hits, [down]) == [(160, 7)]
    # Not where nobody went down, before the first shot, beside it, or for a wall's holes one over another.
    assert damage.fallen(hits, [[(t, 0.4, 0.2, 4.0) for t in range(200, 340, 5)]]) == []
    assert damage.fallen([shot(400, 0.1)], [down]) == []
    assert damage.fallen(hits, [[(t, x + 3, y, z) for t, x, y, z in down]]) == []
    assert damage.fallen([shot(100, 0.1, z=z) for z in (3.0, 4.0, 5.0)], [down]) == []
    assert damage.changes(hits[:1], [], float, lambda _o: ("", ""), [(160, 7)])[-1] == {"t": 160.0, "kind": "fall", "part": "7"}
