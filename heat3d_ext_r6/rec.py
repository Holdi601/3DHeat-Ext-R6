"""
The Match Replay file (`.rec`, "dissect"): one file a round.

    file     "dissect" and a header of strings, then zstd frames      (Y8S4 on)
             or the whole file one zstd stream holding both          (before)
    header   key/value strings, each `len:u8, 7 zero bytes, bytes`: the
             version, the map (`worldid`), the mode, the round number, the
             teams' names and scores, and per player of the recording's
             team `playerid`, `playername`, `team`, `rolename`...
    body     the frames decompressed and joined:
               a snapshot region (the players' blocks, the pawn table)
               then sections, each a 33-byte head (8-byte id, two u32, zeros)
               and blocks `tick:u32, size:u32, 0:u32, payload[size]`,
               ended by an empty block
             section 0 is the object stream: a block is a game tick,
             `count:u16` then packets `object:u32, aux:u32, size:u32, data`.
             Another section holds the game events (round clock, kill feed,
             defuser) in the tagged form `0x22, hash:u32, len:u8, value`.

The block and packet framing and the tick-tagged sections were worked out
here, from the files. The header strings and the event markers follow what
r6-dissect (github.com/redraskal/r6-dissect, MIT) documents; this is a new
implementation, no code of it is used.
"""

from __future__ import annotations

import bisect
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import zstandard

ZSTD = b"\x28\xb5\x2f\xfd"
MAGIC = b"dissect"
_STRING = re.compile(rb"(?s)([\x00-\xff])\x00{7}")


class RecError(ValueError):
    pass


@dataclass
class Block:
    section: int
    tick: int
    start: int  # payload start in the body
    end: int


@dataclass
class Section:
    index: int
    id: str
    a: int
    b: int
    start: int
    end: int
    blocks: int
    first_tick: int | None
    last_tick: int | None


#: The streams of a round end within an hour of ticks (30 a second) of each other.
TICK_JUMP = 30 * 3600


@dataclass
class Rec:
    path: Path
    header: dict[str, str]
    header_players: list[dict[str, str]]
    gm_settings: list[str]
    body: bytes
    chunked: bool
    frames: int
    sections: list[Section] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    snapshot_end: int = 0
    packet_head: int = 12  # object stream packet head: 12 bytes (Y10 on), 10 (Y9)
    _starts: list[int] = field(default_factory=list, repr=False)
    broken: int = 0  # compressed frames that did not unpack, or not to their end
    marks: set[int] = field(default_factory=set, repr=False)  # body offsets the readers took something from (`keep.py`)

    def code(self) -> int:
        try:
            return int(self.header.get("code", "0"))
        except ValueError:
            return 0

    @property
    def end_tick(self) -> int:
        """The round's last tick: of the object stream and those that run beside it, not of the few bytes some
        recordings end with, which fit a block's layout and give ticks more than a year on."""
        first = self.sections[0].last_tick or 0 if self.sections else 0
        return max((b.tick for b in self.blocks if b.tick <= first + TICK_JUMP), default=0)

    def tick_at(self, offset: int) -> int | None:
        """The tick of the block holding a body offset; None in the snapshot region."""
        i = bisect.bisect_right(self._starts, offset) - 1
        if i < 0:
            return None
        b = self.blocks[i]
        return b.tick if offset < b.end else None

    def section_at(self, offset: int) -> int | None:
        i = bisect.bisect_right(self._starts, offset) - 1
        if i < 0 or offset >= self.blocks[i].end:
            return None
        return self.blocks[i].section


def _decompress_frames(data: bytes, start: int) -> tuple[bytes, int, int]:
    """(the frames joined, how many, how many did not unpack to their end)"""
    out = bytearray()
    d = zstandard.ZstdDecompressor()
    pos = data.find(ZSTD, start)
    n = broken = 0
    while pos != -1:
        obj = d.decompressobj()
        try:
            out += obj.decompress(data[pos:])
        except zstandard.ZstdError:
            broken += 1
            pos = data.find(ZSTD, pos + 4)
            continue
        n += 1
        broken += not obj.eof
        used = len(data) - pos - len(obj.unused_data)
        pos = data.find(ZSTD, pos + max(used, 4))
    return bytes(out), n, broken


def _strings(buf: bytes, start: int, stop: int) -> tuple[list[str], int]:
    """The header's strings from `start`, until one does not fit the layout."""
    out: list[str] = []
    p = start
    while p + 8 <= stop:
        if buf[p + 1 : p + 8] != b"\x00" * 7:
            break
        n = buf[p]
        s = buf[p + 8 : p + 8 + n]
        if len(s) < n:
            break
        out.append(s.decode("utf-8", "replace"))
        p += 8 + n
    return out, p


def _header(buf: bytes, limit: int) -> tuple[dict[str, str], list[dict[str, str]], list[str], int]:
    m = None
    for m in _STRING.finditer(buf, 0, min(limit, len(buf))):
        n = m.group(1)[0]
        if buf[m.end() : m.end() + n] in (b"playerid", b"version"):
            break
    else:
        raise RecError("no header strings")
    strings, end = _strings(buf, m.start(), limit)
    props: dict[str, str] = {}
    players: list[dict[str, str]] = []
    gm: list[str] = []
    cur: dict[str, str] | None = None
    player_keys = {"playerid", "profileid", "playername", "team", "heroname", "alliance", "roleimage", "rolename",
                   "roleportrait"}
    for k, v in zip(strings[0::2], strings[1::2]):
        if k == "playerid":
            cur = {}
            players.append(cur)
        elif k not in player_keys:
            cur = None
        if cur is not None and k in player_keys:
            cur[k] = v
        elif k == "gmsetting":
            gm.append(v)
        else:
            props[k] = v
    return props, players, gm, end


def _walk_sections(body: bytes, start: int) -> tuple[list[Section], list[Block]]:
    sections: list[Section] = []
    blocks: list[Block] = []
    p = start
    while p + 33 + 12 <= len(body):
        sid = body[p : p + 8].hex()
        a, b = struct.unpack_from("<II", body, p + 8)
        q = p + 33
        first = last = None
        n = 0
        while q + 12 <= len(body):
            tick, size, zero = struct.unpack_from("<III", body, q)
            if zero != 0 or q + 12 + size > len(body) or (last is not None and tick < last):
                break
            first = tick if first is None else first
            last = tick
            n += 1
            if size == 0:
                q += 12
                break
            blocks.append(Block(len(sections), tick, q + 12, q + 12 + size))
            q += 12 + size
        if n == 0:
            break
        sections.append(Section(len(sections), sid, a, b, p, q, n, first, last))
        p = q
    return sections, blocks


def _packets_fit(body: bytes, start: int, end: int, head: int) -> bool:
    """Do one block's packets fill it exactly with `head`-byte packet heads?"""
    count = struct.unpack_from("<H", body, start)[0]
    q = start + 2
    for _ in range(count):
        if q + head > end:
            return False
        size = struct.unpack_from("<I" if head == 12 else "<H", body, q + 8)[0]
        q += head + size
    return q == end


def _first_section(body: bytes) -> tuple[int, int]:
    """
    The first section: a 33-byte head followed by blocks of the object stream
    (packets marked `?? 73 85 fe`). Returns its start and the packet head size:
    12 bytes (object, aux, size:u32; Y10 on) or 10 (size:u16; Y9).
    """
    p = body.find(b"\x73\x85\xfe")
    while p != -1:
        for head in (12, 10):
            # block head (12) + packet count (2) + packet head + first data byte
            s = p - 1 - head - 2 - 12 - 33
            if s >= 0:
                secs, blocks = _walk_sections(body[s : s + 4_000_000], 0)
                if secs and secs[0].blocks >= 3 and all(
                        _packets_fit(body, s + k.start, s + k.end, head) for k in blocks[:3]):
                    return s, head
        p = body.find(b"\x73\x85\xfe", p + 3)
    raise RecError("no object stream found")


def read(path: str | Path) -> Rec:
    path = Path(path)
    data = path.read_bytes()
    if data[:7] == MAGIC:
        first = data.find(ZSTD)
        if first < 0:
            raise RecError("no compressed data")
        props, players, gm, _ = _header(data, first)
        body, frames, broken = _decompress_frames(data, first)
        chunked = True
    elif data[:4] == ZSTD:
        body, frames, broken = _decompress_frames(data, 0)
        if body[:7] != MAGIC:
            raise RecError("not a dissect replay")
        props, players, gm, end = _header(body, min(len(body), 2_000_000))
        body = body[end:]
        chunked = False
    else:
        raise RecError("not a dissect replay")
    rec = Rec(path, props, players, gm, body, chunked, frames, broken=broken)
    try:
        start, rec.packet_head = _first_section(body)
    except RecError:
        return rec  # events can still be read; positions not
    rec.snapshot_end = start
    rec.sections, rec.blocks = _walk_sections(body, start)
    rec._starts = [b.start for b in rec.blocks]
    return rec


#: An object's property update: `60 73 85 fe`, then a 16-bit field mask (low byte the fields, high byte the
#: component they belong to). `61` creates an object (its id follows, no position), `62` spawns a thing at a
#: transform of its own (position at byte 16), `63` (4 bytes) removes it.
UPDATE = b"\x60\x73\x85\xfe"
#: Field 0x80 of a component holds the first of its 16-byte fields at byte 6. Where the component is odd (bit
#: 0x100 of the mask: components 1, 3, 5, 7 ...) that is the position (x, y, z, 0); in an even one it is a
#: rotation (a quaternion, x, y, z, w) or no vector at all. Measured on Y11 rounds: odd components give positions
#: on the object's own track, component 2 quaternions ((0.5, -0.5, -0.5, 0.5) and the like), 4, 6, 8 and up
#: ids and counters (as floats: denormals such as 8.6e-41, or huge).
FIELD_FIRST = 0x80
COMPONENT_POSITION = 0x01
#: Component 31 holds a world position, or one relative to the thing it is attached to (under a metre or two
#: from 0, 0, 0): such a relative one is no place in the world.
COMPONENT_ATTACHED = 0x1F
ATTACHED_MIN = 1.5
#: Floats closer to zero than this are not coordinates but bytes of something else (an id's high half).
DENORMAL = 1e-30
#: Siege's maps lie within a few hundred metres of the origin.
POSITION_MAX = 5000.0


def position(body: bytes, q: int, size: int) -> tuple[float, float, float] | None:
    """
    The position an object-stream packet carries (`packets` gives `q`, `size`), or None for a packet that has
    none: not an update, not the position field, or numbers that are no position (see `UPDATE`).
    """
    if size < 18 or body[q : q + 4] != UPDATE:
        return None
    fields, component = body[q + 4], body[q + 5]
    if not fields & FIELD_FIRST or not component & COMPONENT_POSITION:
        return None
    x, y, z = struct.unpack_from("<3f", body, q + 6)
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
        return None
    if max(abs(x), abs(y), abs(z)) > POSITION_MAX:
        return None
    if x == 0.0 and y == 0.0:  # an update relative to the object itself (0, 0, height), or parked below the map
        return None
    if any(c != 0.0 and abs(c) < DENORMAL for c in (x, y, z)):
        return None
    if component == COMPONENT_ATTACHED and math.sqrt(x * x + y * y + z * z) < ATTACHED_MIN:
        return None
    return x, y, z


def packets(rec: Rec, block: Block):
    """The packets of one object-stream block: (object, aux, data offset, size)."""
    b = rec.body
    if block.end - block.start < 2:
        return
    count = struct.unpack_from("<H", b, block.start)[0]
    head = rec.packet_head
    fmt = "<III" if head == 12 else "<IIH"
    q = block.start + 2
    for _ in range(count):
        if q + head > block.end:
            return
        obj, aux, size = struct.unpack_from(fmt, b, q)
        if q + head + size > block.end:
            return
        yield obj, aux, q + head, size
        q += head + size
