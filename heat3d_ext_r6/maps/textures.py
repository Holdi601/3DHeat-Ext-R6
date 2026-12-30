"""
The game's textures, read where they are installed: the colour maps the
operator models are drawn with.

What the archives hold, worked out here from the installed game's files:

    stub          kind 87ce3d94, what a material names: its last 8 bytes are
                  its descriptor's id
    descriptor    kind 07ca0c90 (in the shared archives): after the kind and
                  id, the kind again, then use:u32 (0 colour, 1 normal, 2 and
                  up masks) and format:u32; after the mark 77 7d 69 6f, u32s
                  (_, width, height, depth, mips, ...); then the ids of its
                  data resources
    data          kind d7b5c478, in the texture banks (`*textures*.forge`,
                  not unpacked: `forge.py` reads their longer header records):
                  the mark 3d 4b 0c c3, size:u32 (the pixels plus 4), a u32,
                  then the pixels: one mip, or the tail of the mip chain from
                  some mip down to 1x1, largest first; a short trailer follows
    formats       2 and 3 BC1, 4 BC2 (hair: its alpha cuts the strands out),
                  5 BC3, 6 BC5 (normal maps: x and y in red and green), 14 BC4
                  (8 bytes a block), 16 BC7 (a few levels' colour maps: snow
                  piles; block modes 1, 3, 5 and 6, so not BC6H)

A descriptor's data is split by size: the small mips in one bank, each larger
mip in its own. Only the mip asked for is read and decoded.

Reading the banks needs Oodle, like `unpack` (see `oodle.py`). Decoding the
blocks needs Pillow. The textures stay on your machine.
"""

from __future__ import annotations

import json
import os
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import forge

STUB = 0x87CE3D94
DESCRIPTOR = 0x07CA0C90
DATA = 0xD7B5C478
SIZE_MARK = bytes.fromhex("777d696f")
PIXEL_MARK = bytes.fromhex("3d4b0cc3")
#: Descriptor format -> (Pillow's BCn decoder number, bytes per 4x4 block).
FORMATS = {2: (1, 8), 3: (1, 8), 4: (2, 16), 5: (3, 16), 6: (5, 16), 14: (4, 8), 16: (7, 16)}
#: Uncompressed descriptor formats -> bytes per texel: 0 RGBA8 (ramps), 7 R8 (one channel: light glows, smoke
#: strands, fades; drawn grey, its value its alpha).
RAW = {0: 4, 7: 1}
#: Formats whose alpha is a cut-out (hair cards): BC2.
CUTOUT = {4}
#: Formats with an alpha channel (BC2, BC3, BC7): on a hair card's shader a cut-out too (`models.HAIR_CARDS`).
ALPHA = {4, 5, 16}
#: Uses: a colour map; a normal map; masks (on a level's materials red metal, green gloss); a dye mask (red, green
#: and blue: where each of the material's three dyes goes).
COLOUR, NORMAL, MASKS, DYE_MASK = 0, 1, 2, 7
#: Index file the banks' resource places are kept in, beside the unpacked archives.
INDEX = "texture-banks.json"


class TextureError(ValueError):
    pass


@dataclass
class Descriptor:
    id: int
    use: int
    format: int
    width: int
    height: int
    mips: int
    data: list[int]  # resource ids in the banks, in the descriptor's order


def resize_bands(im, size: tuple[int, int], resample):
    """An image resized channel by channel. Pillow weights an RGBA image's colour by its alpha when it resizes,
    so where alpha is 0 the colour came out black: wrong where alpha is data (masks, gloss)."""
    from PIL import Image

    if im.mode != "RGBA":
        return im.resize(size, resample)
    return Image.merge("RGBA", [band.resize(size, resample) for band in im.split()])


def payload(body: bytes) -> int:
    """Where a resource's payload (kind, id, ...) starts."""
    return forge.head(body)[2]


def stub_target(body: bytes) -> int:
    """The descriptor a texture stub names: its last 8 bytes."""
    if len(body) < 8:
        raise TextureError("texture stub too short")
    return struct.unpack_from("<Q", body, len(body) - 8)[0]


def stub_use(body: bytes) -> int:
    """What a stub's texture is for (as the descriptor says, `COLOUR` = 0): the byte 15 before the end."""
    return body[len(body) - 15] if len(body) >= 15 else -1


def describe(rid: int, body: bytes, known) -> Descriptor:
    """A descriptor; `known` tells which ids the banks hold (its data ids are the 8-byte values among them)."""
    at = payload(body)
    kind = struct.unpack_from("<I", body, at)[0]
    if kind != DESCRIPTOR:
        raise TextureError(f"{rid:#x} is no texture descriptor")
    use, fmt = struct.unpack_from("<II", body, at + 16)
    m = body.find(SIZE_MARK, at)
    if m < 0 or m + 24 > len(body):
        raise TextureError(f"{rid:#x}: no size")
    _, w, h, _depth, mips = struct.unpack_from("<5I", body, m + 4)
    data: list[int] = []
    for o in range(m + 4, len(body) - 7):
        v = struct.unpack_from("<Q", body, o)[0]
        if v in known and v not in data:
            data.append(v)
    return Descriptor(rid, use, fmt, w, h, max(1, mips), data)


def mip_sizes(width: int, height: int, mips: int, block: int) -> list[int]:
    out = []
    for k in range(mips):
        w, h = max(1, width >> k), max(1, height >> k)
        out.append(max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block)
    return out


def pixels(body: bytes) -> bytes:
    """A data resource's pixel bytes."""
    at = payload(body)
    m = body.find(PIXEL_MARK, at, at + 96)
    if m < 0:
        raise TextureError("texture data without its mark")
    size = struct.unpack_from("<I", body, m + 4)[0] - 4
    if size <= 0 or m + 12 + size > len(body):
        raise TextureError("texture data shorter than it says")
    return body[m + 12:m + 12 + size]


def raw_sizes(width: int, height: int, mips: int, texel: int) -> list[int]:
    """The byte sizes of an uncompressed format's mips (`RAW`)."""
    return [max(1, width >> k) * max(1, height >> k) * texel for k in range(mips)]


def sizes_of(d: Descriptor) -> list[int] | None:
    """The byte sizes of a descriptor's mips; None for a format not decoded."""
    if d.format in RAW:
        return raw_sizes(d.width, d.height, d.mips, RAW[d.format])
    n = FORMATS.get(d.format)
    return None if n is None else mip_sizes(d.width, d.height, d.mips, n[1])


def first_mip(d: Descriptor, size: int) -> int | None:
    """The first mip a data resource of `size` pixel bytes holds: one mip, or the chain's tail from there."""
    sizes = sizes_of(d)
    if sizes is None:
        return None
    for k in range(len(sizes)):
        if sizes[k] == size or sum(sizes[k:]) == size:
            return k
    return None


def decode(d: Descriptor, data: bytes, largest: int = 512, alpha: bool = False) -> np.ndarray:
    """
    RGB (RGBA with `alpha`) pixels of the largest mip in `data` that is no wider or taller than `largest` (else
    its smallest).
    """
    from PIL import Image

    sizes = sizes_of(d)
    if sizes is None:
        raise TextureError(f"{d.id:#x}: pixel format {d.format} is not decoded")
    n = FORMATS[d.format][0] if d.format in FORMATS else None
    k0 = first_mip(d, len(data))
    if k0 is None:
        raise TextureError(f"{d.id:#x}: {len(data)} bytes are no mip of {d.width}x{d.height}")
    single = sizes[k0] == len(data) and sum(sizes[k0:]) != len(data)
    last = k0 if single else len(sizes) - 1
    at = 0
    for k in range(k0, last + 1):
        w, h = max(1, d.width >> k), max(1, d.height >> k)
        if (w <= largest and h <= largest) or k == last:
            if d.format in RAW:
                px = np.frombuffer(data, np.uint8, sizes[k], at)
                if RAW[d.format] == 1:  # one channel: grey, its value its alpha
                    px = np.repeat(px.reshape(h, w, 1), 4, 2)
                rgba = np.ascontiguousarray(px.reshape(h, w, 4))
                return rgba if alpha else np.ascontiguousarray(rgba[..., :3])
            mode = "L" if n == 4 else "RGB" if n == 5 else "RGBA"
            img = Image.frombytes(mode, (w, h), data[at:at + sizes[k]], "bcn", n)
            return np.asarray(img.convert("RGBA" if alpha else "RGB"))
        at += sizes[k]
    raise TextureError(f"{d.id:#x}: no mip")


class Banks:
    """The texture banks of an installation: which archive entry holds each data resource, read on demand."""

    def __init__(self, game: str | Path, decompress: forge.Decompress, index: str | Path | None = None):
        self.game = Path(game)
        self.decompress = decompress
        self.where: dict[int, tuple[str, int, int, int]] = {}  # id -> (archive, entry, resource, size)
        self._open: dict[str, forge.Forge] = {}
        self._index(Path(index) if index else None)

    def archives(self) -> list[Path]:
        return sorted(p for p in self.game.glob("*.forge") if "textures" in p.name)

    def _index(self, path: Path | None) -> None:
        saved = {}
        if path and path.exists():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                saved = {}
        out = {}
        for p in self.archives():
            st = p.stat()
            stamp = [st.st_size, st.st_mtime_ns]
            rec = saved.get(p.name)
            if not rec or rec.get("stamp") != stamp:
                rec = {"stamp": stamp, "res": []}
                with forge.Forge(p) as f:
                    for e in f.entries(self.decompress):
                        rec["res"] += [[f"{rid:x}", e.start, k, size] for k, (rid, size) in enumerate(e.resources)]
            out[p.name] = rec
            for rid, start, k, size in rec["res"]:
                self.where[int(rid, 16)] = (p.name, start, k, size)
        if path and out != saved:
            tmp = path.with_name(path.name + ".part")
            tmp.write_text(json.dumps(out), encoding="utf-8")
            os.replace(tmp, path)

    def __contains__(self, rid: int) -> bool:
        return rid in self.where

    def size(self, rid: int) -> int:
        return self.where[rid][3]

    def read(self, rid: int) -> bytes:
        name, start, k, _ = self.where[rid]
        f = self._open.get(name)
        if f is None:
            f = self._open[name] = forge.Forge(self.game / name)
        entry = forge.read_entry(f.data, start, self.decompress)
        for i, (r, body) in enumerate(forge.resources(f.data, entry, self.decompress)):
            if i == k:
                if r != rid:
                    raise TextureError(f"{rid:#x}: the bank holds {r:#x} there")
                return body
        raise TextureError(f"{rid:#x}: not in its entry")

    def close(self) -> None:
        for f in self._open.values():
            f.close()
        self._open.clear()


def colour_map(d: Descriptor, banks: Banks, largest: int = 512, alpha: bool = False) -> np.ndarray:
    """A descriptor's colour map, from the smallest of its data resources that holds a mip of `largest` or more."""
    held = [r for r in d.data if r in banks]
    if not held:
        raise TextureError(f"{d.id:#x}: its data is in no bank")
    if sizes_of(d) is None:
        raise TextureError(f"{d.id:#x}: pixel format {d.format} is not decoded")
    # Smallest first: the chain's tail, then the larger mips one by one; stop at the first that reaches `largest`.
    best = None
    for r in sorted(held, key=banks.size):
        data = pixels(banks.read(r))
        k = first_mip(d, len(data))
        if k is None:
            continue
        best = data
        if max(d.width >> k, d.height >> k) >= largest:
            break
    if best is None:
        raise TextureError(f"{d.id:#x}: no data resource is a mip of it")
    return decode(d, best, largest, alpha)
