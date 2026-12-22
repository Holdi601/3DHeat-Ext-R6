"""
A level's textures: each material's colour map from the game's texture banks
(`textures.Banks`), the way the operators' (`models.Painter`) are read, kept
in the level once per material and drawn with the mesh's own texture
coordinates (`level.texcoords`), repeating where they run past 0..1.

Only the first colour map a material names is used: the game blends some
surfaces from several layers and lights them with maps of its own; the level
shows the base colour of each surface, not the game's lighting. A material
naming no colour map stays untextured. A colour map whose alpha is an outline
(`cut_out`: ivy, leaf cards, fences, leaves strewn on a roof) is drawn cut out
by it; an alpha that is a blend mask or a height is left out.

The textures stay on your machine, inside the level file.
"""

from __future__ import annotations

import struct
from io import BytesIO

import numpy as np

from . import glb, level, models, textures

#: The largest side a level's colour map is written at (the next smaller mip the game holds). The viewer packs a
#: level's textures into one atlas and shrinks them all alike when they do not fit.
SIZE = 512
#: JPEG quality of the opaque maps.
QUALITY = 85
#: Pixel formats whose alpha may cut a surface out: BC1 with its one-bit alpha (format 3: ivy, fences, grilles), BC2,
#: and BC3, whose alpha is as often a blend mask or a height (bricks' mortar, a second layer's reach) as an outline.
CUT_FORMATS = frozenset({3, 4, 5})
#: A BC3 alpha is an outline (leaves strewn on a roof, a tree's leaf cards) where it is almost all fully clear or fully
#: drawn: at most this share of the texels in between. A blend mask or height runs through the greys.
OUTLINE_GREYS = 0.12
#: The decals' shaders (cracks, rust and grime streaks, dirt and leaves strewn on a floor, sheets of stains): their
#: alpha is how much of the decal is there, however soft, so it outlines them at one half (glTF MASK, 0.5). Drawn
#: whole, a decal is the plain rectangle round it.
DECAL_SHADERS = frozenset({0x3F79ACC4, 0x15552754DC, 0x157BF45621})


def cut_out(fmt: int, alpha: np.ndarray, decal: bool = False) -> bool:
    """Whether a colour map's alpha cuts its surface out: some texels clear, and for BC3 a decal's (`DECAL_SHADERS`)
    or an outline (`OUTLINE_GREYS`)."""
    clear = float((alpha < 128).mean())
    if clear < 0.01:
        return False
    if fmt in (3, 4) or decal:
        return True
    greys = float(((alpha > 38) & (alpha < 217)).mean())
    return greys <= OUTLINE_GREYS and clear <= 0.98


class LevelPaint:
    """The materials of one level file: a glTF material per game material with a colour map, made once."""

    def __init__(self, lib: level.Library, banks: textures.Banks, size: int = SIZE):
        self.lib = lib
        self.banks = banks
        self.size = size
        self._painter = models.Painter(lib, banks)
        self._known = set(banks.where)
        # Encoded once for every map that draws the material: (image, type, cut out, mean colour) or None.
        self._encoded: dict[int, tuple[bytes, str, bool, tuple[float, float, float] | None] | None] = {}
        self._made: dict = {}
        self.failed: dict[str, str] = {}
        self.textured = 0

    def fresh(self) -> "LevelPaint":
        """The same reader for the next level file: images already encoded are kept, the file's materials not."""
        other = object.__new__(LevelPaint)
        other.__dict__.update(self.__dict__)
        other._made, other.textured = {}, 0
        return other

    def _encode(self, material: int):
        if material not in self._encoded:
            self._encoded[material] = None
            got = self._pixels(material)
            if got is not None:
                from PIL import Image

                px, cutout = got
                buf = BytesIO()
                if cutout:
                    Image.fromarray(px).save(buf, "PNG", optimize=True)
                else:
                    Image.fromarray(px[..., :3]).save(buf, "JPEG", quality=QUALITY)
                drawn = px[..., 3] >= 128 if cutout else np.ones(px.shape[:2], bool)
                mean = tuple(float(v) for v in models._linear(px[..., :3][drawn].mean(0))) if drawn.any() else None
                self._encoded[material] = (buf.getvalue(), "image/png" if cutout else "image/jpeg", cutout, mean)
        return self._encoded[material]

    def _pixels(self, material: int) -> tuple[np.ndarray, bool] | None:
        """(RGB or RGBA pixels, cut out) of a material's colour map; None where it has none or it cannot be read."""
        maps = self._painter.maps(material)
        if textures.COLOUR not in maps:
            return None
        colour = maps[textures.COLOUR]
        try:
            d = textures.describe(colour, self.lib.read(colour), self._known)
            px = textures.colour_map(d, self.banks, self.size, d.format in CUT_FORMATS)
        except (textures.TextureError, ValueError, KeyError, OSError, struct.error) as e:
            self.failed[f"{material:x}"] = f"{type(e).__name__}: {e}"
            return None
        if px.shape[-1] == 4 and not cut_out(d.format, px[..., 3], self._painter.shader(material) in DECAL_SHADERS):
            px = px[..., :3]
        return px, px.shape[-1] == 4

    def cut(self, material: int) -> bool:
        """Whether a material's colour map is a cut-out (its alpha outlines what is there)."""
        got = self._encode(material) if material >= level.BUILT_IN else None
        return bool(got and got[2])

    def material(self, w: glb.Writer, material: int) -> int | None:
        """The glTF material drawing `material`'s colour map in `w`; None where it has none."""
        if material not in self._made:
            self._made[material] = None
            got = self._encode(material)
            if got is not None:
                data, mime, cutout, _ = got
                self._made[material] = w.textured(f"{material:x}", w.image(data, mime), cutout)
                self.textured += 1
        return self._made[material]

    def mean(self, w: glb.Writer, material: int) -> tuple[float, float, float] | None:
        """A material's colour map's mean colour (linear RGB), for a shape drawn without its texture."""
        got = self._encode(material)
        return got[3] if got else None


def pieces(paint: LevelPaint, w: glb.Writer, tris: np.ndarray, slots: np.ndarray,
           materials: list[int]) -> list[tuple[np.ndarray, int | None]]:
    """A mesh's triangles by the glTF material each slot draws with (None: untextured), one piece each."""
    by: dict[int | None, list[np.ndarray]] = {}
    for s in np.unique(slots).tolist():
        mat = materials[s] if s < len(materials) else None
        m = paint.material(w, mat) if mat is not None and mat >= level.BUILT_IN else None
        by.setdefault(m, []).append(tris[slots == s])
    return [(np.concatenate(t), m) for m, t in by.items()]


def plain_colour(paint: LevelPaint, w: glb.Writer, slots: np.ndarray, materials: list[int]) -> int | None:
    """One plain material in the mean colour of the slot most of a simplified shape's triangles were drawn with."""
    if not len(slots):
        return None
    s = int(np.bincount(slots).argmax())
    mat = materials[s] if s < len(materials) else None
    c = paint.mean(w, mat) if mat is not None and mat >= level.BUILT_IN else None
    if c is None:
        return None
    key = ("plain", mat)
    if key not in paint._made:  # type: ignore[comparison-overlap]
        paint._made[key] = w.plain(f"{mat:x} mean", c)  # type: ignore[index]
    return paint._made[key]  # type: ignore[index]
