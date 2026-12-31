"""What a recording holds unread is counted and kept (`keep.py`); synthetic recordings only."""

from __future__ import annotations

import struct
from types import SimpleNamespace

import pyarrow.parquet as pq
import pytest
import zstandard
from test_units import DRONE, PEST, SHOCK, _full, _header, _packet, _s

from heat3d_ext_r6 import cli, keep, output, rec
from heat3d_ext_r6 import heat3d_check

PROFILE = "0a1b2c3d-1111-2222-3333-0123456789ab"


def _block(tick: int, payload: bytes) -> bytes:
    return struct.pack("<III", tick, len(payload), 0) + payload


def _body() -> bytes:
    head = bytes(20) + PROFILE.encode() + bytes(20)
    sec = lambda n: bytes([n]) * 8 + struct.pack("<II", 1, 2) + bytes(17)  # noqa: E731
    stream = {2: [_packet(DRONE, _full(0x1FF8, 218))], 3: [_packet(SHOCK, b"\x61\x73\x85\xfe" + bytes(20))],
              4: [_packet(PEST, b"\x60\x73\x85\xfe\x04\x04" + bytes(8)), _packet(PEST, b"\x01\x02\x03\x04\x05\x06")],
              9: [_packet(DRONE, b"\x63\x73\x85\xfe"), _packet(SHOCK, b"\x63\x73\x85\xfe")]}
    s0 = b"".join(_block(t, struct.pack("<H", len(p)) + b"".join(p)) for t, p in stream.items())
    # Two blocks of one tick, and one whose packets do not fill it.
    s0 += _block(9, struct.pack("<H", 1) + _packet(PEST, b"\x60\x73\x85\xfe\x04\x04")) + _block(11, b"\x05\x00abc")
    s1 = _block(3, b"one") + _block(5, b"two") + _block(3_000_000_000, b"far")
    return head + sec(0) + s0 + _block(12, b"") + sec(7) + s1 + _block(3_000_000_001, b"") + b"tail"


def _round(tmp_path, cut: int = 0):
    f = tmp_path / "Match-R01.rec"
    packed = zstandard.ZstdCompressor().compress(_body())
    f.write_bytes(_header() + _s("playerid") + _s("7") + _s("profileid") + _s(PROFILE) + _s("playername") + _s("ash")
                  + (packed[:-cut] if cut else packed))
    r = rec.read(f)
    return SimpleNamespace(rec=r, number=1, players=[SimpleNamespace(objects={DRONE: "drone"})], uses=[],
                           events=[SimpleNamespace(tick=5)])


def test_every_piece_is_counted_once(tmp_path):
    r = _round(tmp_path)
    assert len(r.rec.sections) == 2
    types, lost = keep.count(r)
    assert lost == 0
    assert types["update 31"] == {"seen": 1, "decoded": 0, "partial": 1, "raw": 0}  # a position
    assert types["update 4"] == {"seen": 2, "decoded": 0, "partial": 0, "raw": 2}
    assert types["remove"] == {"seen": 2, "decoded": 1, "partial": 0, "raw": 1}  # only a player's object's end is told
    assert types["packet other"]["raw"] == types["stream block"]["raw"] == types["tail"]["raw"] == 1
    r.rec.marks.add(next(p for p in keep.pieces(r.rec) if p[4] == "update 4")[5])  # a reader took something from it
    assert keep.count(r)[0]["update 4"]["partial"] == 1


def test_the_recording_can_be_put_together_again(tmp_path):
    r = _round(tmp_path)
    path = tmp_path / "m.packets.parquet"
    assert keep.write([r, r], path, "m")
    recs, skipped = keep.rebuild(path)
    assert len(recs) == 2 and skipped == []
    again = recs[1]
    assert again.body == r.rec.body.replace(PROFILE.encode(), keep.NO_PROFILE)
    assert again.sections == r.rec.sections and again.blocks == r.rec.blocks and again.snapshot_end == r.rec.snapshot_end
    assert again.header == r.rec.header and again.header_players == [{"playerid": "7", "playername": "ash"}]


def test_no_profile_id_is_kept(tmp_path):
    r = _round(tmp_path)
    assert r.rec.header_players[0]["profileid"] == PROFILE
    path = tmp_path / "m.packets.parquet"
    keep.write([r], path, "m")
    assert not any(PROFILE.encode() in p for p in pq.read_table(path).column("payload").to_pylist())


def _undecoded(doc: dict):
    return heat3d_check.facts_of("r6", {"selfCheck": {"completeness": doc}}).lost


def test_the_verdict_counts_what_is_gone(tmp_path):
    r = _round(tmp_path)
    assert _undecoded(keep.completeness([r], [], True)) == 0
    assert _undecoded(keep.completeness([r], ["R02.rec"], True)) == 1  # a round that could not be read
    assert _undecoded(keep.completeness([r], [], False)) is None  # not kept: nobody may call the replay spare


def test_data_that_does_not_unpack_is_lost(tmp_path):
    assert _round(tmp_path, cut=6).rec.broken == 1


def test_a_copy_that_differs_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(keep, "_body", lambda t, head: b"")
    path = tmp_path / "m.packets.parquet"
    assert keep.write([_round(tmp_path)], path, "m") is False and not path.exists()


def test_a_last_copy_is_never_written_over_by_one_that_lost_it(tmp_path, monkeypatch):
    """`--again` into the folder the match lies in: the converted match is then the only place the recording is."""
    r = _round(tmp_path)
    for k, v in {"map": "House", "mode": "Bomb", "site": None}.items():
        setattr(r, k, v)
    r.seconds = lambda tick: 1.0
    monkeypatch.setattr(output, "_rows", lambda *a: ({}, {}, {}))
    monkeypatch.setattr(output, "_round_doc", lambda *a: {})
    monkeypatch.setattr(output, "level_changes", lambda *a: {"changes": []})
    monkeypatch.setattr(output, "match_name", lambda rounds: "m")
    monkeypatch.setattr(keep, "_body", lambda t, head: b"")  # a version that cuts the recording another way
    with pytest.raises(ValueError, match="stays as it is"):
        output.write([r], tmp_path, [], True, must_keep=True)
    assert not list(tmp_path.glob("m.*"))


def test_converting_again_asks_for_that(tmp_path, monkeypatch):
    asked = {}
    monkeypatch.setattr(keep, "rebuild", lambda path: (["round"], []))
    monkeypatch.setattr(cli, "read_round", lambda rec: rec)

    def write(rounds, out, skipped, packets, must_keep=False):
        asked.update(packets=packets, must_keep=must_keep)
        raise ValueError("stop here")

    monkeypatch.setattr(output, "write", write)
    with pytest.raises(ValueError, match="stop here"):
        cli.again(tmp_path / "m.3dheat", tmp_path)
    assert asked == {"packets": True, "must_keep": True}
