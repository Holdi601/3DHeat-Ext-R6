"""Stance and lean from the body's updates (`stance.py`), on synthetic packets only."""

from __future__ import annotations

import math
import random
import struct

import pytest
import zstandard

from heat3d_ext_r6 import rec, stance

BODIES = {0xF0180001: 0, 0xF0180002: 1}


def _s(text: str) -> bytes:
    b = text.encode()
    return bytes([len(b)]) + b"\x00" * 7 + b


def _header() -> bytes:
    kv = ["version", "Y11S1", "code", "9598646", "worldid", "407193663917", "roundnumber", "0"]
    return b"dissect\x00\x02\x00" + _s("UNKNOWN") + b"".join(_s(x) for x in kv)


def _level(tick: int) -> float:
    """Standing, down to a crouch at 200, prone at 400, up again from 600: a tenth a tick."""
    down = min(1.0, max(0.0, (tick - 200) / 10)) + min(1.0, max(0.0, (tick - 400) / 10))
    return max(0.0, down - max(0.0, (tick - 600) / 10))


def _goal(tick: int) -> int:
    return 0 if tick <= 200 or tick > 610 else 1 if tick <= 400 or tick > 600 else 2


def _lean(tick: int) -> float:
    return {1: -90.0, 2: 90.0}.get((tick // 90) % 4, 0.0)


def _aim(tick: int) -> float:
    """Down the sights from tick 95 to 140 and every 90 after, up and down in five ticks."""
    k = (tick + 85) % 90
    return min(1.0, max(0.0, k / 5)) if k < 50 else max(0.0, 1.0 - (k - 50) / 5)


def _update(rng: random.Random, tick: int, gap: tuple[int, int, int], with_stance: bool) -> bytes:
    """One body update: a head of changing length, an id, then the lean, the byte and the float at their distances."""
    head = b"\x60\x73\x85\xfe\xb8\x03" + struct.pack("<3f", tick * 0.05, 2.0, 0.5) + bytes(rng.choice((0, 13, 41)))
    block = bytearray(420)
    block[0:4] = b"\xd1\x02\xab\x54"
    a, b, c = gap
    if with_stance:
        block[a] = _goal(tick)
        struct.pack_into("<f", block, b, _lean(tick))
        struct.pack_into("<f", block, c, 1.0 - _level(tick))
        struct.pack_into("<f", block, 340, 1.0 if (tick + 85) % 90 < 50 else 0.0)
        struct.pack_into("<f", block, 360, _aim(tick))
    struct.pack_into("<f", block, 380, rng.uniform(-180, 180))
    return head + bytes(block)


def _rec(tmp_path, gap=(34, 182, 238), with_stance=True):
    rng = random.Random(3)
    blocks = b""
    for tick in range(1, 800):
        packets = b""
        for obj, shift in BODIES.items():
            d = _update(rng, tick + shift * 7, gap, with_stance)
            packets += struct.pack("<III", obj, 0, len(d)) + d
        payload = struct.pack("<H", len(BODIES)) + packets
        blocks += struct.pack("<III", tick, len(payload), 0) + payload
    blocks += struct.pack("<III", 800, 0, 0)
    body = b"\x00" * 64 + bytes(8) + struct.pack("<II", 1, 2) + bytes(17) + blocks
    f = tmp_path / "Match-R01.rec"
    f.write_bytes(_header() + zstandard.ZstdCompressor().compress(body))
    return rec.read(f)


@pytest.mark.parametrize("gap", [(34, 182, 238), (60, 90, 300), (300, 40, 20)])
def test_found_wherever_the_season_puts_them(tmp_path, gap):
    r = _rec(tmp_path, gap)
    got = stance.read(r, set(BODIES))
    assert set(got) == set(BODIES)
    t = got[0xF0180001]
    assert [stance.name_of(t.at(k)[0]) for k in (100, 300, 500, 700)] == ["stand", "crouch", "prone", "stand"]
    assert t.at(205)[0] == pytest.approx(0.5, abs=1e-6)  # halfway down
    # None, left, right, and right again before the sights are up: the body stands straight.
    assert [t.at(k)[1] for k in (30, 110, 200, 184)] == [0.0, -1.0, 1.0, 0.0]
    assert t.at(188)[1:] == (pytest.approx(0.6), pytest.approx(0.6))  # on the way: leaning as far as the sights are up


def test_no_stance_where_the_recording_has_none(tmp_path):
    r = _rec(tmp_path, with_stance=False)
    assert stance.find(r, set(BODIES)) is None
    assert stance.read(r, set(BODIES)) == {}


def test_a_stray_id_does_not_decide(monkeypatch):
    """An id that leads to other fields, tried first and scoring as high, once turned standing into crouched."""
    ids = [b"\x80\x3f\x9a\x99", b"aaaa", b"bbbb", b"cccc"]
    update = b"".join(i + bytes(12) for i in ids)
    right = 90  # where the stance is in the update
    monkeypatch.setattr(stance, "_anchors", lambda sample: [(i, False) for i in ids])
    monkeypatch.setattr(stance, "_aligned", lambda sample, anchor, last: None)
    monkeypatch.setattr(stance, "_look", lambda rows, anchor, last: (4, stance.Layout(
        anchor, last, 20 if anchor == ids[0] else right - update.find(anchor), 0, 0)))
    got = stance._candidates([update])
    assert update.find(got.anchor) + got.blend == right


def test_the_ids_come_in_one_order():
    d = b"".join(bytes([k, k + 1, k + 2, k + 3]) + b"\x00" for k in range(1, 200, 5))
    got = [a for a, _last in stance._anchors([d] * 50)]
    assert got == sorted(got) and len(got) == stance.ANCHORS


def test_words_and_fractions():
    assert [stance.name_of(x) for x in (0.0, 0.4, 0.6, 1.0, 1.6, 2.0)] == ["stand", "stand", "crouch", "crouch", "prone", "prone"]
    assert stance.name_of(float("nan")) == ""
    assert stance.fractions(0.25) == (0.25, 0.0)
    assert stance.fractions(1.5) == (1.0, 0.5)
    assert all(math.isnan(x) for x in stance.fractions(float("nan")))


def test_an_update_far_away_in_time_says_nothing():
    t = stance.Track([10, 20], [0.0, 1.0], [0.0, -1.0], [0.0, 1.0])
    assert t.at(25) == (1.0, -1.0, 1.0)
    assert math.isnan(t.at(500)[0])
