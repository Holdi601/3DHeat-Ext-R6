"""The gadgets' records on made-up bytes: an explosion's layers, an item's looks."""

from __future__ import annotations

import struct

from heat3d_ext_r6.maps import gadgets


def _layer(kind: int, amount: float, inner: float, outer: float, mode: int = 5) -> bytes:
    return struct.pack("<QII5f", 0x5E00000031, kind, mode, amount, amount, amount, inner, outer)


def test_an_explosions_layers_and_where_each_was_read():
    body = b"\x07" * 21 + _layer(gadgets.HEALTH, 150, 0, 3.5) + b"\xee" * 13 + _layer(gadgets.FLASH, 1, 3, 15, 2)
    got = gadgets.layers(body)
    assert [(g["type"], g["amount"], g["inner"], g["outer"]) for g in got] == [
        (gadgets.HEALTH, 150, 0, 3.5), (gadgets.FLASH, 1, 3, 15)]
    assert struct.unpack_from("<f", body, got[0]["at"])[0] == 150


def test_what_is_no_layer_is_left_out():
    wrong = struct.pack("<QII5f", 0x5E00000031, gadgets.HEALTH, 5, 1, 2, 1, 0, 3)  # three amounts that differ
    back = _layer(gadgets.HEALTH, 10, 5, 2)  # inner past outer
    assert gadgets.layers(wrong + back + bytes(60)) == []


def test_the_thing_in_the_world_is_the_first_look():
    body = b"abc" + gadgets.LOOKS + struct.pack("<5Q", 0, 7, 8, 9, 10) + b"tail"
    assert gadgets.looks(body) == [0, 7, 8, 9, 10]
    assert gadgets.looks(b"nothing here") == []


def test_the_replay_readers_table():
    t = gadgets.things_table({5: ("Claymore", "Ash", 1), 6: ("Claymore", "", 1)}, {9: "Ash"})
    assert t["types"] == {"5": [0, 1], "6": [0, 0]} and t["items"] == ["Claymore"] and t["bodies"] == {"9": "Ash"}
