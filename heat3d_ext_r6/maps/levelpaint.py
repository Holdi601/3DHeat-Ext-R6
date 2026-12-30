"""
A level's textures: each material's colour map from the game's texture banks
(`textures.Banks`), the way the operators' (`models.Painter`) are read, kept
in the level once per material and drawn with the mesh's own texture
coordinates (`level.texcoords`), repeating where they run past 0..1.

A material's first colour map is drawn, and a two-layer material's second by
its vertices' weights. The maps the game lights a surface with (`surfaces`:
normal, metal and gloss) and the large surfaces' colour at a finer size go in
a second file beside the level, which the viewer reads only at its finest
level detail. A material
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
#: The surface maps' side (`LevelPaint.surfaces`), and the largest a colour map is written at again there where its
#: texture runs over many metres (fewer than `MACRO_DENSITY` repeats a metre: rock faces, terrain).
SURFACE_SIZE = 512
MACRO_SIZE = 2048
MACRO_DENSITY = 0.1
#: JPEG quality of the surface maps.
SURFACE_QUALITY = 90
#: Pixel formats whose alpha may cut a surface out: BC1 with its one-bit alpha (format 3: ivy, fences, grilles), BC2,
#: and BC3 and BC7, whose alpha is as often a blend mask or a height (bricks' mortar, a second layer's reach) as an
#: outline.
CUT_FORMATS = frozenset({0, 3, 4, 5, 7, 16})
#: A BC3 alpha is an outline (leaves strewn on a roof, a tree's leaf cards) where it is almost all fully clear or fully
#: drawn: at most this share of the texels in between. A blend mask or height runs through the greys.
OUTLINE_GREYS = 0.12
#: The decals' shaders (cracks, rust and grime streaks, dirt and leaves strewn on a floor, sheets of stains): their
#: alpha is how much of the decal is there, however soft, so it outlines them at one half (glTF MASK, 0.5). Drawn
#: whole, a decal is the plain rectangle round it.
DECAL_SHADERS = frozenset({0x3F79ACC4, 0x15552754DC, 0x157BF45621})
#: The two-layer shaders: a second colour map (its own block of colour, normal and mask maps) laid over the first by
#: each vertex's weight (`level.layer_weights`). The viewer mixes them per pixel (glTF `extras.layers` with the
#: primitive's `_LAYER_WEIGHTS`). b497a396 (16 of the 26 maps, 1-8 materials each: roofs, yards) lays a second layer
#: (mud, gravel or plain paint) over its own the same way, each layer with a height map (texture use 5) that makes the game's edge between
#: them crisper; the viewer's mix by the weights alone is softer there. At its edges to the next material the weights
#: give the layer both sides share (a gravel roof's vertices beside a dirt bed: 33 % gravel, the dirt's: 0 %), so that edge is
#: hidden as the game hides it.
TWO_LAYER_SHADERS = frozenset({0x8B5CCB684, 0xB497A396})
#: The layer's texture coordinates are the mesh's own: u' = u, v' = v.
SAME_UV = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]

#: The shaders that blend their two layers by height: a vertex's weight lifts its first layer's height map against
#: the second's, and the higher one shows (the stones of a gravel layer stand out of a flat one at a middle weight).
#: The viewer mixes by the weight alone, so the weights are bent by `height_blend_curve` to give each layer the share
#: of the surface it covers in the game.
HEIGHT_BLEND_SHADERS = frozenset({0xB497A396})
#: Texture use of a two-layer material's chip mask (8b5ccb684: plaster or paint over brick or concrete): white where
#: its second layer covers the first, dark in the chips, where the first shows through.
CHIP_MASK = 6
#: The two-layer shaders whose second layer is chipped by its `CHIP_MASK`.
CHIP_SHADERS = frozenset({0x8B5CCB684})
#: A chipped material's mask in the file: an `extras.layers` entry {"slot": -1, "role": "mask", "shapes": 1} with the
#: mask as a grey image. The game shapes the edge between its layers by it: where a vertex is part brick, part plaster,
#: the brick shows in the mask's darkest places first (chips widening), not as a ghost of brick over all the plaster.
#: The second layer keeps its chips baked in (`chipped`), so a reader that skips the entry (slot -1) draws as before.
MASK_LAYER = "mask"
#: The most of a use-6 map that may be dark (under 128) for it to be a chip mask. The same use holds other masks too:
#: scratches or mortar lines white on black, tile checkers. Laid in as chips those wipe the second layer out (a
#: planked floor's wood gone under its scratch mask: 2 % white), so only a mostly white mask chips.
CHIP_DARK_MAX = 0.25
#: Texture use of a layer's height map: one per layer, in the layers' order.
HEIGHT = 5
#: How far below the higher layer the other still shows through (in the height maps' 0-1 range). The game's own
#: value is not in its files; 0.2 is the usual one for this blend.
HEIGHT_BLEND_DEPTH = 0.2
#: Side of the height maps read for the curve.
HEIGHT_SIZE = 128


def height_blend_curve(first: np.ndarray, second: np.ndarray, depth: float = HEIGHT_BLEND_DEPTH) -> np.ndarray:
    """The share of the surface each weight (0-255) gives the first layer when two layers blend by height: per texel,
    the first layer's height plus the weight against the second's plus the rest, the higher showing and the other
    fading in within `depth` of it. `first` and `second` are height maps (0-1) of one size, laid over each other.
    Returns uint8 [256]: 0 stays 0, 255 stays 255, never falling."""
    a = np.asarray(first, np.float32).ravel()[None, :]
    b = np.asarray(second, np.float32).ravel()[None, :]
    w = np.linspace(0.0, 1.0, 256, dtype=np.float32)[:, None]
    ha, hb = a + w, b + (1.0 - w)
    top = np.maximum(ha, hb) - depth
    sa, sb = np.maximum(ha - top, 0.0), np.maximum(hb - top, 0.0)
    share = (sa / np.maximum(sa + sb, 1e-6)).mean(1)
    out = np.round(np.maximum.accumulate(share) * 255.0)
    out[0], out[-1] = 0, 255
    return out.astype(np.uint8)


def chipped(second: np.ndarray, first: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """
    A two-layer material's second layer (RGB) with its first showing through the chips: per texel the mask's share
    (0-255, white: all the second layer) of the second and the rest of the first, at the second's size. The viewer
    mixes the two layers by the vertices' weights, so a vertex all of the second layer draws its chips too, and one
    all of the first draws the first alone, as the game does.
    """
    from PIL import Image

    h, w = second.shape[:2]

    def sized(px: np.ndarray) -> np.ndarray:
        if px.shape[:2] == (h, w):
            return px
        return np.asarray(Image.fromarray(px).resize((w, h), Image.BILINEAR))

    m = sized(np.ascontiguousarray(mask if mask.ndim == 2 else mask[..., 0])).astype(np.float32)[..., None] / 255.0
    a = sized(np.ascontiguousarray(first[..., :3])).astype(np.float32)
    b = second[..., :3].astype(np.float32)
    return np.clip(np.rint(m * b + (1 - m) * a), 0, 255).astype(np.uint8)


def cut_out(fmt: int, alpha: np.ndarray, decal: bool = False) -> bool:
    """Whether a colour map's alpha cuts its surface out: some texels clear, and for BC3 a decal's (`DECAL_SHADERS`)
    or an outline (`OUTLINE_GREYS`)."""
    clear = float((alpha < 128).mean())
    if clear < 0.01:
        return False
    # BC1 with its 1-bit alpha, BC2, a decal, and a one-channel glow or strand map (R8: drawn where it is bright).
    if fmt in (3, 4, 7) or decal:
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
        # Tinted variants (`tinted`): their own id -> (the material, first layer's factor, second layer's factor).
        self._tints: dict[int, tuple[int, tuple, tuple]] = {}
        self._tint_ids: dict[tuple, int] = {}

    def fresh(self) -> "LevelPaint":
        """The same reader for the next level file: images already encoded are kept, the file's materials not."""
        other = object.__new__(LevelPaint)
        other.__dict__.update(self.__dict__)
        other._made, other.textured = {}, 0
        return other

    def base(self, material: int) -> int:
        """The game material a tinted variant (`tinted`) paints; a material itself otherwise."""
        got = self._tints.get(material)
        return got[0] if got else material

    def tinted(self, material: int, colours: tuple | None) -> int:
        """
        The id to draw `material` with as an entity paints it (`level.tints`: four colours, `level.TINT_NEUTRAL`
        changing nothing): the material itself where the colours change nothing, else a variant of its own whose
        colour maps are multiplied by them (`tint`): the first colour on the colour map (a two-layer material's first
        layer), the third on a two-layer material's second layer. Variants share the material's name, so its surface
        maps go with them.
        """
        if colours is None or material < level.BUILT_IN:
            return material
        f0 = tuple(round(c / level.TINT_NEUTRAL, 3) for c in colours[0])
        f2 = tuple(round(c / level.TINT_NEUTRAL, 3) for c in colours[2]) if self._second(material) is not None else (1.0, 1.0, 1.0)
        if all(abs(v - 1) < 0.01 for v in f0 + f2):
            return material
        key = (material, f0, f2)
        if key not in self._tint_ids:
            tid = TINT_IDS + len(self._tint_ids)
            self._tint_ids[key] = tid
            self._tints[tid] = (material, f0, f2)
        return self._tint_ids[key]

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
        tid, material = material, self.base(material)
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
        if tid in self._tints:
            px = tint(px, self._tints[tid][1])
        return px, px.shape[-1] == 4

    def _second(self, material: int) -> int | None:
        """A two-layer material's second colour map (a descriptor): the next colour map after the first that is not
        a plain-white stand-in (an empty layer's); None for any other material."""
        material = self.base(material)
        if self._painter.shader(material) not in TWO_LAYER_SHADERS:
            return None
        body = self.lib.read(material)
        _, _, at = level.head(body)
        colours = []
        for _, stub in level.refs(body, self.lib.ids_of(textures.STUB), at + 12):
            sb = self.lib.read(stub)
            d = textures.stub_target(sb)
            if textures.stub_use(sb) == textures.COLOUR and self.lib.kind(d) == textures.DESCRIPTOR:
                colours.append(d)
        for d in colours[1:]:
            px = self._descriptor_pixels(d)
            if px is not None and not (px[..., :3].min() >= 250):
                return d
        return None

    def _chips(self, material: int) -> np.ndarray | None:
        """A chipped two-layer material's chip mask (`CHIP_MASK`, 0-255); None for another shader, without one, or
        where it is white or black all over."""
        material = self.base(material)
        if self._painter.shader(material) not in CHIP_SHADERS:
            return None
        d = self._painter.maps(material).get(CHIP_MASK)
        px = self._descriptor_pixels(d) if d is not None else None
        if px is None:
            return None
        m = px if px.ndim == 2 else px[..., 0]
        # White all over: nothing chipped. Black all over: a stand-in (a second layer that never shows is no layer).
        # Mostly dark: another kind of mask (scratches, mortar lines, a checker), not chips.
        if m.min() >= 250 or m.max() <= 5 or float((m < 128).mean()) > CHIP_DARK_MAX:
            return None
        return m

    def second_layer(self, material: int, second: int) -> np.ndarray | None:
        """The RGB pixels of a two-layer material's second layer, its chips showing the first (`chipped`), each layer
        in its tint where `material` is a tinted variant (`tinted`)."""
        px = self._descriptor_pixels(second)
        if px is None:
            return None
        _, f0, f2 = self._tints.get(material, (material, None, None))
        px = tint(px[..., :3], f2) if f2 else px[..., :3]
        mask = self._chips(material)
        first = self._descriptor_pixels(self.colour_of(material)) if mask is not None else None
        if mask is None or first is None:
            return px
        return chipped(px, tint(first[..., :3], f0) if f0 else first, mask)

    def _descriptor_pixels(self, descriptor: int) -> np.ndarray | None:
        key = ("d", descriptor)
        if key not in self._encoded:  # type: ignore[comparison-overlap]
            try:
                d = textures.describe(descriptor, self.lib.read(descriptor), self._known)
                self._encoded[key] = textures.colour_map(d, self.banks, self.size, False)  # type: ignore[index]
            except (textures.TextureError, ValueError, KeyError, OSError, struct.error):
                self._encoded[key] = None  # type: ignore[index]
        return self._encoded[key]  # type: ignore[index]

    def _heights(self, material: int) -> list[np.ndarray]:
        """A material's height maps (0-1, `HEIGHT_SIZE` square) in its layers' order; empty where one cannot be read."""
        body = self.lib.read(self.base(material))
        _, _, at = level.head(body)
        out = []
        for _, stub in level.refs(body, self.lib.ids_of(textures.STUB), at + 12):
            sb = self.lib.read(stub)
            if textures.stub_use(sb) != HEIGHT:
                continue
            d = textures.stub_target(sb)
            try:
                D = textures.describe(d, self.lib.read(d), self._known)
                px = textures.colour_map(D, self.banks, HEIGHT_SIZE, False)
            except (textures.TextureError, ValueError, KeyError, OSError, struct.error):
                return []
            px = np.asarray(px)
            if px.shape[0] != HEIGHT_SIZE or px.shape[1] != HEIGHT_SIZE:
                from PIL import Image

                px = np.asarray(Image.fromarray(px[..., 0] if px.ndim == 3 else px).resize((HEIGHT_SIZE, HEIGHT_SIZE)))
            out.append((px[..., 0] if px.ndim == 3 else px).astype(np.float32) / 255.0)
        return out

    def weight_curve(self, material: int) -> np.ndarray | None:
        """How a two-layer material's vertex weights are bent (uint8 [256], `height_blend_curve`) so the viewer's mix
        covers what the game's height blend does; None where they are drawn as they are."""
        key = ("curve", material)
        if key not in self._encoded:  # type: ignore[comparison-overlap]
            curve = None
            if material >= level.BUILT_IN and self._painter.shader(self.base(material)) in HEIGHT_BLEND_SHADERS and self.blends(material):
                hs = self._heights(material)
                if len(hs) == 2:
                    curve = height_blend_curve(hs[0], hs[1])
            self._encoded[key] = curve  # type: ignore[index]
        return self._encoded[key]  # type: ignore[index]

    def curved(self, weights: np.ndarray, tris: np.ndarray, slots: np.ndarray | None, mats) -> np.ndarray:
        """A shape's vertex weights (uint8, a vertex's share of its material's first layer) bent per material by its
        `weight_curve`; a vertex goes by the material of the faces it is a corner of."""
        out = np.asarray(weights, np.uint8).copy()
        if slots is None or len(slots) != len(tris):
            return out
        corner = np.repeat(np.asarray(slots), 3)
        for slot in np.unique(slots).tolist():
            curve = self.weight_curve(mats[slot]) if 0 <= slot < len(mats) else None
            if curve is None:
                continue
            at = np.unique(np.asarray(tris).ravel()[corner == slot])
            out[at] = curve[weights[at]]
        return out

    def colour_of(self, material: int) -> int | None:
        """A material's colour map (a descriptor); None where it has none."""
        return self._painter.maps(self.base(material)).get(textures.COLOUR) if material >= level.BUILT_IN else None

    def blends(self, material: int) -> bool:
        """Whether a material draws a second layer by its vertices' weights."""
        return material >= level.BUILT_IN and self._encode(material) is not None and self._second(material) is not None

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
                first = w.image(data, mime)
                self._made[material] = w.textured(f"{self.base(material):x}", first, cutout)
                self.textured += 1
                second = self._second(material) if not cutout else None
                if second is not None:
                    from PIL import Image

                    buf = BytesIO()
                    Image.fromarray(self.second_layer(material, second)).save(buf, "JPEG", quality=QUALITY)
                    layers = [{"slot": 0, "uv": SAME_UV, "texture": first},
                              {"slot": 1, "uv": SAME_UV, "texture": w.image(buf.getvalue(), "image/jpeg")}]
                    mask = self._chips(material)
                    if mask is not None:
                        # The chip mask itself (`MASK_LAYER`): the viewer lets the first layer through where the
                        # mask is darker than the vertex's weight asks, as the game does, rather than a crossfade.
                        buf = BytesIO()
                        Image.fromarray(np.ascontiguousarray(mask, np.uint8), "L").save(buf, "JPEG", quality=QUALITY)
                        layers.append({"slot": -1, "role": "mask", "shapes": 1, "uv": SAME_UV,
                                       "texture": w.image(buf.getvalue(), "image/jpeg")})
                    w.materials[self._made[material]]["extras"] = {"layers": layers}
        return self._made[material]

    def _surface_pixels(self, material: int, macro: bool):
        """(normal map, metal/roughness map, finer colour map) as glTF draws them, each None where there is none."""
        from PIL import Image

        material = self.base(material)
        maps = self._painter.maps(material)
        out = []
        for use in (textures.NORMAL, textures.MASKS):
            px = None
            if use in maps:
                try:
                    d = textures.describe(maps[use], self.lib.read(maps[use]), self._known)
                    px = textures.colour_map(d, self.banks, SURFACE_SIZE, False)[..., :3]
                except (textures.TextureError, ValueError, KeyError, OSError, struct.error):
                    px = None
            if px is not None and max(px.shape[:2]) > SURFACE_SIZE:
                k = SURFACE_SIZE / max(px.shape[:2])
                px = np.asarray(Image.fromarray(px).resize((max(1, round(px.shape[1] * k)), max(1, round(px.shape[0] * k))),
                                                           Image.BILINEAR))
            out.append(None if px is None else normal_map(px) if use == textures.NORMAL else metal_roughness(px))
        colour = None
        if macro and textures.COLOUR in maps:
            try:
                d = textures.describe(maps[textures.COLOUR], self.lib.read(maps[textures.COLOUR]), self._known)
                if max(d.width, d.height) > self.size:
                    cut = self.cut(material)
                    colour = textures.colour_map(d, self.banks, MACRO_SIZE, cut)
                    colour = colour if cut and colour.shape[-1] == 4 else colour[..., :3]
                    if max(colour.shape[:2]) <= self.size:
                        colour = None
            except (textures.TextureError, ValueError, KeyError, OSError, struct.error):
                colour = None
        out.append(colour)
        return out

    def surfaces(self, w: glb.Writer, material: int, macro: bool = False) -> int | None:
        """
        In `w`, the level's surface file: a material named as `material`'s in the level, with its normal map
        (`normalTexture`), its metal and roughness (`metallicRoughnessTexture`) and, with `macro`, its colour map at
        up to `MACRO_SIZE` (`baseColorTexture`, in place of the level's); None where it has none of them.
        """
        material = self.base(material)
        if material < level.BUILT_IN or self._encode(material) is None:
            return None
        key = ("s", material, macro)
        if key not in self._encoded:  # type: ignore[comparison-overlap]
            from PIL import Image

            got = []
            for px in self._surface_pixels(material, macro):
                if px is None:
                    got.append(None)
                    continue
                buf = BytesIO()
                if px.shape[-1] == 4:  # a cut-out's colour, its outline kept
                    Image.fromarray(np.ascontiguousarray(px)).save(buf, "PNG", optimize=True)
                    got.append((buf.getvalue(), "image/png"))
                else:
                    Image.fromarray(np.ascontiguousarray(px)).save(buf, "JPEG", quality=SURFACE_QUALITY)
                    got.append((buf.getvalue(), "image/jpeg"))
            self._encoded[key] = got  # type: ignore[index]
        normal, mr, colour = self._encoded[key]  # type: ignore[index]
        if normal is None and mr is None and colour is None:
            return None
        pbr: dict = {"metallicFactor": 1.0 if mr is not None else 0.0, "roughnessFactor": 1.0}
        m: dict = {"name": f"{material:x}", "pbrMetallicRoughness": pbr}
        if colour is not None:
            pbr["baseColorTexture"] = {"index": w.image(*colour)}
        if mr is not None:
            pbr["metallicRoughnessTexture"] = {"index": w.image(*mr)}
        if normal is not None:
            m["normalTexture"] = {"index": w.image(*normal)}
        w.materials.append(m)
        return len(w.materials) - 1

    def mean(self, w: glb.Writer, material: int) -> tuple[float, float, float] | None:
        """A material's colour map's mean colour (linear RGB), for a shape drawn without its texture."""
        got = self._encode(material)
        return got[3] if got else None


#: The first id of the tinted variants (`LevelPaint.tinted`): above every game id.
TINT_IDS = 1 << 62


def tint(px: np.ndarray, factor: tuple | None) -> np.ndarray:
    """A colour map's RGB multiplied by a tint's factor (1 changes nothing); its alpha, if any, as it was."""
    if factor is None or all(abs(v - 1) < 0.01 for v in factor):
        return px
    out = px.copy()
    out[..., :3] = np.clip(np.rint(px[..., :3].astype(np.float32) * np.asarray(factor, np.float32)), 0, 255).astype(np.uint8)
    return out


def normal_map(px: np.ndarray) -> np.ndarray:
    """A two-channel normal map (x in red, y in green, +y up as glTF's) with its z made again: RGB, 128 flat."""
    xy = px[..., :2].astype(np.float32) / 255 * 2 - 1
    z = np.sqrt(np.clip(1 - (xy ** 2).sum(-1), 0, 1))
    return np.round((np.dstack([xy, z]) + 1) / 2 * 255).astype(np.uint8)


def metal_roughness(px: np.ndarray) -> np.ndarray:
    """The game's mask map (red: metal, 0 or 255; green: gloss) as glTF's metal/roughness map (green: roughness,
    blue: metal)."""
    out = np.full(px.shape[:2] + (3,), 255, np.uint8)
    out[..., 1] = 255 - px[..., 1]
    out[..., 2] = px[..., 0]
    return out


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
