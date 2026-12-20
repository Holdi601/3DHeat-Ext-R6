"""Drones, cameras and pests as units (`units.py`), on synthetic packets only."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

import zstandard

from heat3d_ext_r6 import rec, units


def _s(text: str) -> bytes:
    b = text.encode()
    return bytes([len(b)]) + b"\x00" * 7 + b


def _header() -> bytes:
    kv = ["version", "Y11S1", "code", "9598646", "worldid", "407193663917", "roundnumber", "0"]
    return b"dissect\x00\x02\x00" + _s("UNKNOWN") + b"".join(_s(x) for x in kv)


def _packet(obj: int, data: bytes) -> bytes:
    return struct.pack("<III", obj, 0, len(data)) + data


def _full(mask: int, size: int) -> bytes:
    """A first full update: the head, the mask, a position, padded to the type's size."""
    body = b"\x60\x73\x85\xfe" + struct.pack("<H", mask) + struct.pack("<3f", 1.0, 2.0, 0.5)
    return body + bytes(size - len(body))


def _body(ticks: dict[int, list[bytes]]) -> bytes:
    head = b"\x00" * 64
    sec = bytes(8) + struct.pack("<II", 1, 2) + bytes(17)
    blocks = b""
    for tick in sorted(ticks):
        payload = struct.pack("<H", len(ticks[tick])) + b"".join(ticks[tick])
        blocks += struct.pack("<III", tick, len(payload), 0) + payload
    blocks += struct.pack("<III", max(ticks) + 1, 0, 0)
    return head + sec + blocks


DRONE, SHOCK, YOKAI, EYE, PEST, BOMB = 0xF0190010, 0xF0190011, 0xF0190012, 0xF0190013, 0xF0190014, 0xF0190015


def _rec(tmp_path):
    ticks = {
        2: [_packet(DRONE, _full(0x1FF8, 218)), _packet(YOKAI, _full(0x1FFC, 257))],
        3: [_packet(SHOCK, b"\x61\x73\x85\xfe" + bytes(20))],
        4: [_packet(SHOCK, _full(0x1FFE, 239)), _packet(EYE, _full(0x1FF0, 188)), _packet(PEST, _full(0x1FE0, 76)),
            _packet(BOMB, _full(0x1FE0, 50))],
        9: [_packet(DRONE, b"\x63\x73\x85\xfe")],
    }
    for t in range(10, 120):  # the pest turns: an update without a position every tick
        ticks.setdefault(t, []).append(_packet(PEST, b"\x60\x73\x85\xfe\x04\x04" + bytes(8)))
    f = tmp_path / "Match-R01.rec"
    f.write_bytes(_header() + zstandard.ZstdCompressor().compress(_body(ticks)))
    return rec.read(f)


@dataclass
class P:
    name: str
    team: int
    operator: str
    objects: dict = field(default_factory=dict)


def test_lives(tmp_path):
    life = units.lives(_rec(tmp_path))
    assert life[DRONE].created is None and life[DRONE].removed == 9 and life[DRONE].full == (0x1FF8, 218)
    assert life[SHOCK].created == 3 and life[SHOCK].removed is None and life[SHOCK].full == (0x1FFE, 239)
    assert life[PEST].ticking >= 100 and life[BOMB].ticking == 0


def test_classify_and_fill(tmp_path):
    life = units.lives(_rec(tmp_path))
    ash = P("ash", 0, "Ash", {DRONE: "drone"})
    twitch = P("twitch", 0, "Twitch", {SHOCK: "gadget"})  # few samples: the walker took it for a gadget
    echo = P("echo", 1, "Echo", {YOKAI: "drone"})
    valk = P("valk", 1, "Valkyrie", {EYE: "gadget", BOMB: "gadget"})
    mozzie = P("mozzie", 1, "Mozzie", {PEST: "gadget"})
    players = [ash, twitch, echo, valk, mozzie]
    got = units.classify(players, life, {0: "attack", 1: "defense"})
    assert (got[DRONE].kind, got[DRONE].type) == ("drone", "drone")
    assert (got[SHOCK].kind, got[SHOCK].type) == ("drone", "shock-drone") and twitch.objects[SHOCK] == "drone"
    assert (got[YOKAI].kind, got[YOKAI].type, got[YOKAI].owner) == ("drone", "yokai", "echo")
    assert (got[EYE].kind, got[EYE].type) == ("camera", "black-eye")
    assert (got[PEST].kind, got[PEST].type) == ("pest", "pest")
    assert got[BOMB].kind == "gadget"

    rows = [(DRONE, "drone", "Drone"), (EYE, "gadget", "Impact Grenade"), (BOMB, "gadget", "Black Eye"),
            (BOMB, "gadget", "Black Eye"), (1, "operator", "")]
    cols = {"entity": [r[0] for r in rows], "pawn": [r[1] for r in rows], "gadgetType": [r[2] for r in rows]}
    units.fill(cols, got, lambda tick: tick / 10.0, 100.0, {"valk": {"gadget": "Impact Grenade"}})
    assert cols["unitKind"] == ["drone", "camera", "gadget", "gadget", ""]
    assert cols["unitType"] == ["drone", "black-eye", "impact-grenade", "impact-grenade", ""]
    assert cols["unitOwner"] == ["ash", "valk", "valk", "valk", ""]
    # A Black Eye named by its packets; a "Black Eye" the matching guessed without them is the owner's grenade.
    assert cols["gadgetType"] == ["Drone", "Black Eye", "Impact Grenade", "Impact Grenade", ""]
    assert cols["unitRemoved"][0] == 100.9 and all(math.isnan(v) for v in cols["unitRemoved"][1:])


def test_no_standard_drone_in_round():
    """Only an operator's own drones in a round (no attackers' standard ones seen): each named by its owner."""
    lf = units.Life(full=(0x1FFC, 257))
    echo = P("echo", 1, "Echo", {7: "drone"})
    got = units.classify([echo], {7: lf}, {1: "defense"})
    assert got[7].type == "yokai"


def test_drone_sized_gadget_becomes_drone():
    """A drone with few samples (the walker's count rule calls it a gadget) is a drone by its full update."""
    p = P("glaz", 0, "Glaz", {1: "gadget", 2: "gadget"})
    units.drones([p], {1: units.Life(full=(0x1FF8, 218)), 2: units.Life(full=(0x1FC0, 45))})
    assert p.objects == {1: "drone", 2: "gadget"}
