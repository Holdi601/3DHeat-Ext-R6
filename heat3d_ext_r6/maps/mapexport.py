"""
heat3d-r6-maps map: your own Siege installation's maps as 3D levels for the
3DHeat viewer, for interoperability and personal analysis.

    heat3d-r6-maps map --all --game <your game folder> --out <folder> --oodle <path to oo2core_9_win64.dll>
    heat3d-r6-maps map Clubhouse Bank --game <folder> --out <folder> --oodle <dll>
    heat3d-r6-maps map --list --game <folder>

Reads the game folder you name (read-only; it must hold the game's `.forge`
archives), unpacks the map archives (all of them: maps share models), the
mesh banks and the shared archives into a cache folder on your machine
(`--cache`, resumable), and writes per map `r6_<Map>.glb` and `r6_<Map>.json`:

- every placed mesh of the map, in the replays' frame (metres; the .glb holds
  (x, z, -y), the way the viewer draws the replay tables, and says so with the
  mark `"frame": "right-handed"`; levels from before 0.19.0 held (x, z, y), in
  mirror image, and the viewer turns those itself), so the players' tracks
  stand on the floors;
- parts named for the viewer: `ground:r6 <Map>` (surfaces facing up: floors,
  stairs, roofs, terrain) and `structure:r6 <Map>` (walls and everything
  else); breakable objects (barricades, wooden walls, furniture, glass...)
  as their own parts, `ground:` / `structure:r6 <Map> @<world> breakable <entity>`,
  with the entity's id in the node's `extras` and in the .json (the wide
  untextured ground plates that run under the buildings likewise end in
  ` plate`). The entity id is the level-object id the replays give a mark's
  `surface`, so a converted match and its level name the same object;
- the map's world id (the replays' `worldid`, which changes when a map is
  reworked) in every part name after `@`, so the viewer offers the level for
  replays of the same version of the map;
- the surfaces textured with their materials' colour maps from the game's
  texture banks (`--no-textures`: untextured, as before 0.20.0);
- the .json: the map, the archive it came from, counts, and the breakables
  with their ids and bounds.

Oodle: the archives are Oodle-compressed and this tool includes no Oodle
library. Pass the path of an `oo2core_9_win64.dll` from software you have
installed (`--oodle`, or `HEAT3D_OODLE`). It is used where it is, never copied.

The levels stay on your machine, for your own analysis: do not share or
redistribute them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np

from .. import __version__
from . import glb, level, levelpaint, textures

#: Archive name (`datapc64_<this>...forge`) -> the map's name as the replays give it (game.MAPS).
ARCHIVE_MAPS = {
    "pvp01_house": "House",
    "pvp02_oregon": "Oregon",
    "pvp04_clubhouse": "Clubhouse",
    "pvp05_plane": "Presidential Plane",
    "pvp06_yacht": "Yacht",
    "pvp07_consulate": "Consulate",
    "pvp08_bank": "Bank",
    "pvp09_kanal": "Kanal",
    "pvp10_chalet": "Chalet",
    "pvp11_university": "Bartlett University",
    "pvp12_russiancafe": "Kafe Dostoyevsky",
    "pvp13_border": "Border",
    "pvp14_favela": "Favela",
    "pvp15_temple": "Skyscraper",
    "pvp16_ibiza": "Coastline",
    "pvp17_themepark": "Theme Park",
    "pvp19_tower": "Tower",
    "pvp20_italy": "Villa",
    "pvp22_morocco": "Fortress",
    "pvp23_australia": "Outback",
    "pvp24_countryclub": "Emerald Plains",
    "pvp25_nighthaven": "Nighthaven Labs",
    "pvp26_viperstrike": "Lair",
    "pvp27_stadiumalpha": "Stadium Alpha",
    "pvp28_stadiumbeta": "Stadium Bravo",
    "pvp29_privatecasino": "Private Casino",
}
#: What a level is built from: the meshes and their placements, their materials and the textures those name.
LEVEL_KINDS = (level.MESH, level.WRAPPER, level.GROUP, level.MATERIAL, level.TEXTURE, level.SHADER, textures.DESCRIPTOR)
#: Props simplified (`detail="props"`): more triangles than this and smaller than PROP_SIZE across.
PROP_TRIANGLES = 1500
PROP_SIZE = 15.0
PROP_BUDGET = 600
#: `build`'s ways of writing the props (see there).
#: "props" stays the default until the 3DHeat viewer draws an instanced kind with the structures' see-through look
#: (R6 replays show the building at 0.2-0.25 opacity; instanced kinds are drawn solid, so furniture would hide
#: the players behind it). The kinds already carry extras.drawAs = "structure" for that.
DETAILS = ("props", "instanced", "full")
DEFAULT_DETAIL = "props"
#: Meshes this wide or wider drawn only with untextured materials are the ground plates (their own part).
VOLUME = 20.0
#: A face whose normal points at least this far up is ground (walkable).
GROUND = 0.7
#: Meshes reaching further than this from the map's middle are backdrop (sky, distant hills).
REACH = 600.0


def map_of(archive: str) -> tuple[str, str] | None:
    """(map name, archive key) for a map archive's file or folder name, None for anything else."""
    m = re.match(r"(?:datapc64_)?(pvp\d+_[a-z]+)", Path(archive).stem)
    if not m or "_bnk_" in archive:
        return None
    key = m.group(1)
    return ARCHIVE_MAPS.get(key, key), key


def file_stem(name: str) -> str:
    return "r6_" + re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")


def _normals_up(pos: np.ndarray, tris: np.ndarray, up: np.ndarray) -> np.ndarray:
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    n = np.cross(b - a, c - a)
    length = np.linalg.norm(n, axis=1)
    return np.divide(n @ up, length, out=np.zeros(len(n)), where=length > 0)


def _cluster(pos: np.ndarray, tris: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray]:
    """Vertex clustering: every vertex in a cell of `cell` metres becomes their mean; collapsed triangles go."""
    q = np.floor((pos - pos.min(0)) / cell).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    count = np.bincount(inv)
    merged = np.zeros((len(count), 3))
    np.add.at(merged, inv, pos)
    merged /= count[:, None]
    t = inv[tris]
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
    if len(t):
        _, first = np.unique(np.sort(t, axis=1), axis=0, return_index=True)
        t = t[np.sort(first)]
    used = np.unique(t)
    remap = np.full(len(merged), -1, np.int64)
    remap[used] = np.arange(len(used))
    return merged[used].astype(np.float32), remap[t].astype(np.int32)


def simplify(pos: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    A detailed prop with fewer triangles: at most an eighth (never under
    PROP_BUDGET), by clustering its vertices on a grid grown until it fits.
    Floors, walls and breakables never come here (see `build`).
    """
    budget = max(PROP_BUDGET, len(tris) // 8)
    diag = float(np.linalg.norm(pos.max(0) - pos.min(0)))
    cell = diag / 256
    best = pos, tris
    while cell < diag / 6:
        p, t = _cluster(pos, tris, cell)
        if len(t) == 0:
            break
        best = p, t
        if len(t) <= budget:
            break
        cell *= 1.4
    return best


def game_lighter(body: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """A detailed prop's finest level of detail of the game's own within PROP_TRIANGLES: (positions, triangles, their
    material slots), the positions the mesh's whole pool of corners (its texture coordinates fit); None without one."""
    if level.lod_table(body) is None:
        return None
    for lod in range(1, level.levels(body)):
        p, t, of = level.decode_mesh_slots(body, lod)
        if len(t) and len(t) <= PROP_TRIANGLES:
            return p, t, of
    return None


def instanced_prop(lib: level.Library, p: level.Placed, m: tuple[np.ndarray, np.ndarray], diag: float,
                   sheets: set[int], chained: dict[int, bool]) -> bool:
    """Whether a placed mesh is a prop written as an instanced kind (detail "instanced"): not part of a breakable
    object, not a soft wall's face, under PROP_SIZE across, and with something to step down to - levels of detail of
    the game's own, or more than PROP_TRIANGLES triangles (then a simplified shape is its coarser one). The building
    and the breakables stay as they are, split into ground, structure and glass."""
    if p.group or p.mesh in sheets or diag >= PROP_SIZE:
        return False
    if p.mesh not in chained:
        try:
            chained[p.mesh] = level.levels(lib.read(p.mesh)) > 1 or len(m[1]) > PROP_TRIANGLES
        except (KeyError, OSError, ValueError):
            chained[p.mesh] = False
    return chained[p.mesh]


def kind_shapes(body: bytes, finest: tuple[np.ndarray, np.ndarray]) -> tuple[list, list]:
    """A mesh's shapes finest first, each compacted to the corners it uses and put in the viewer's frame ((x, z, -y),
    `glb.viewer`, a turn, so the faces keep their winding): the game's levels of detail, each with fewer triangles than the one before; a mesh
    with one level and more than PROP_TRIANGLES gets `simplify`'s shape as its coarser one. Returns (shapes,
    their names)."""
    levels_of = [(finest, "lod0")]
    n = level.levels(body)
    for lod in range(1, n):
        shape = level.decode_mesh(body, lod)
        if 0 < len(shape[1]) < len(levels_of[-1][0][1]):
            levels_of.append((shape, f"lod{lod}"))
    if n == 1 and len(finest[1]) > PROP_TRIANGLES:
        shape = simplify(*finest)
        if 0 < len(shape[1]) < len(finest[1]):
            levels_of.append((shape, "simplified"))
    shapes, names = [], []
    for (pos, tris), label in levels_of:
        used, local = np.unique(np.asarray(tris), return_inverse=True)
        shapes.append((glb.viewer(np.asarray(pos)[used]).astype(np.float32), local.reshape(-1, 3).astype(np.int64)))
        names.append(label)
    return shapes, names


def write_kinds(w: glb.Writer, lib: level.Library, label: str, instanced: dict[int, list[np.ndarray]],
                meshes: dict) -> dict:
    """The props of detail "instanced" as kinds (`kinds.make_kinds`) into `w`; returns the counts for the JSON."""
    from . import kinds

    out = {"instanced_kinds": 0, "instanced_placements": 0, "instanced_mirrored": 0, "instanced_left_out": 0,
           "instanced_triangles_finest": 0, "instanced_triangles_coarsest": 0, "instanced_triangles_in_file": 0}
    for mesh, nodes in sorted(instanced.items()):
        finest = meshes[mesh]
        shapes, names = kind_shapes(lib.read(mesh), finest)
        pos = np.asarray(finest[0])[np.unique(finest[1])]
        diag = float(np.linalg.norm(pos.max(0) - pos.min(0)))
        tris = [len(s[1]) for s in shapes]
        dists = kinds.estimated_distances(diag, tris)
        extras = {"kind": f"{mesh:x}", "family": "props", "r6": {"mesh": f"{mesh:x}"},
                  "lodDistanceSource": f"estimated: a level ends where its triangles would average under "
                                       f"{kinds.TRIANGLE_PIXELS:g} square pixels (1080-pixel, 60-degree view)",
                  # How the viewer should draw it: as the building around it (see-through with it), not as a plant.
                  "drawAs": "structure"}
        made, bad = kinds.make_kinds(f"{mesh:x}", shapes, names, dists, np.stack(nodes), extras)
        out["instanced_left_out"] += bad
        for k in made:
            w.instanced(f"props:{label} {k.name}", k)
            out["instanced_kinds"] += 1
            out["instanced_placements"] += k.count
            out["instanced_mirrored"] += k.count if k.name.endswith(" mirrored") else 0
            out["instanced_triangles_finest"] += k.count * tris[0]
            out["instanced_triangles_coarsest"] += k.count * tris[-1]
            out["instanced_triangles_in_file"] += sum(tris)
    return out


def _surface(w: glb.Writer, name: str, acc: int, uvacc: int | None, tris: np.ndarray, slots: np.ndarray | None,
             which: np.ndarray, paint: "levelpaint.LevelPaint | None", mats: list[int],
             weights: int | None = None) -> int | None:
    """The mesh of a shape's `which` triangles: with `paint` and slots, drawn with their materials' colour maps
    (texture coordinates `uvacc`; a two-layer material's with its vertices' layer weights `weights`) or, without
    coordinates, in the main material's mean colour; else untextured."""
    if not which.any():
        return None
    if paint is None or slots is None or not mats:
        return w.mesh(name, acc, tris[which])
    if uvacc is None:
        return w.mesh(name, acc, tris[which], levelpaint.plain_colour(paint, w, slots[which], mats))
    return w.mesh_slots(name, acc, uvacc, levelpaint.pieces(paint, w, tris[which], slots[which], mats), weights)


def shape_of(extent) -> str:
    """What a breakable object's bounds look like: a wall, a floor or hatch, or an object (furniture, glass...)."""
    across, thin, high = max(extent[0], extent[1]), min(extent[0], extent[1]), extent[2]
    if across >= 1.5 and thin <= 0.5 and high >= 2.0:
        return "wall"
    if high <= 0.5 and thin >= 0.8:
        return "floor"
    return "object"


def world_of(folder: str | Path) -> int | None:
    """The map's world id: the id of its world resource, the same number the replays give as `worldid`."""
    doc = json.loads((Path(folder) / "index.json").read_text(encoding="utf-8"))
    for e in doc["entries"]:
        for r in e["resources"]:
            if int(r["kind"], 16) == level.WORLD:
                return int(r["id"], 16)
    return None


def build(lib: level.Library, folder: str | Path, name: str, out: str | Path, archive_key: str,
          detail: str = DEFAULT_DETAIL, paint: "levelpaint.LevelPaint | None" = None, surfaces: bool = True) -> dict:
    """
    One map's level: `<out>/r6_<Map>.glb` and `.json`; returns the summary.

    `detail`: "props" (default) simplifies detailed props - trees, furniture,
    clutter: meshes of more than PROP_TRIANGLES triangles and under PROP_SIZE
    across - so a map stays light to draw; the building (floors, walls, stairs:
    large meshes) and every breakable object keep their exact geometry.
    "full" keeps everything exact. "instanced" keeps everything exact too and
    writes the props (`instanced_prop`) as instanced kinds in every level of
    detail the game has for them (`kinds`): the viewer draws each copy in the
    level its distance asks for, the finest everywhere at Level detail: Full.

    `paint` (`levelpaint.LevelPaint`): the surfaces drawn with their materials' colour maps, by the meshes' own
    texture coordinates; a simplified prop takes its main material's mean colour. Without it the level is
    untextured, as before. With `paint` and `surfaces`, `<out>/r6_<Map>.surfaces.glb` beside it: the materials'
    normal and metal/roughness maps and the large surfaces' colour maps at a finer size (`LevelPaint.surfaces`), named
    as the level's materials, for the viewer's finest level detail only.
    """
    folder = Path(folder)
    out = Path(out)
    t0 = time.time()
    world = world_of(folder)
    placed = level.placements(lib, folder)
    # What the game never shows: its own helper shapes and the invisible volumes (phantom walls, storey-wide sheets).
    removed: dict[str, int] = {}
    hidden: dict[int, str | None] = {}
    seen = []
    for p in placed:
        why = "template" if p.entity in lib.templates else level.invisible(lib, p.mesh, p.via, hidden)
        if why:
            removed[why] = removed.get(why, 0) + 1
        else:
            seen.append(p)
    placed = seen
    sheets: set[int] = set()
    meshes: dict[int, tuple[np.ndarray, np.ndarray] | None] = {}
    bounds: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    # A mesh's panes of glass, as faces to know them by again (`level.keys`).
    panes: dict[int, np.ndarray] = {}
    # With `paint`: a mesh's triangles' material slots and its texture coordinates.
    looks: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    # With `paint`: each vertex's share of a two-layer material's first layer, where any vertex shows the second.
    weights: dict[int, np.ndarray] = {}
    # A shape's layer weights in the file (`glb.Writer.layer_weights`), made where a material of it mixes layers.
    shape_weights: dict[tuple, int | None] = {}
    # With `paint`: a soft wall's or floor's face's material.
    sheet_of: dict[int, int] = {}
    # A mesh's material slots drawn as glass (`level.glass`).
    glass_slots: dict[int, frozenset[int]] = {}
    # With `paint`: how many repeats a metre each colour map is drawn at where a mesh has texture coordinates
    # (`level.texel_density`), for the sheets, which have none.
    density: dict[int, list[float]] = {}
    sheet_uv: dict[str, int] = {}
    for p in placed:
        if p.mesh in meshes:
            continue
        try:
            if p.mesh == p.via:  # a soft wall's or floor's face: the group is its own shape
                sheets.add(p.mesh)
                found = level.sheet(lib.read(p.mesh))
                if found is None:
                    raise ValueError("group without a shape")
                pos, tris = found
                named = [v for _, v in level.refs(lib.read(p.mesh), lib.ids_of(level.MATERIAL))]
                if named and level.glass_material(lib, named[0]):
                    # A pane: a breakable window's face, drawn as glass whatever its colour map is.
                    glass_slots[p.mesh] = frozenset({0})
                    panes[p.mesh] = level.keys(pos[tris])
                if paint is not None:
                    # Its one material: the face has no texture coordinates, it gets them below (`level.planar_uv`).
                    if named:
                        sheet_of[p.mesh] = named[0]
            else:
                body = lib.read(p.mesh)
                pos, tris, of = level.decode_mesh_slots(body)
                uv = level.texcoords(body) if paint is not None else None
                if uv is not None:
                    looks[p.mesh] = (of, uv)
                    mats = level.materials_of(lib, p.mesh, p.via)
                    for slot in np.unique(of).tolist():
                        colour = paint.colour_of(mats[slot]) if slot < len(mats) else None
                        d = level.texel_density(pos, tris[of == slot], uv) if colour is not None else None
                        if d is not None:
                            density.setdefault(colour, []).append(d)
                    wt = level.layer_weights(body)
                    if wt is not None and (wt != 255).any():
                        weights[p.mesh] = wt
                clear = level.glass(lib, p.mesh, p.via)
                if clear:
                    glass_slots[p.mesh] = clear
                    of = level.decode_mesh(lib.read(p.mesh), slots=clear)[1]
                    if len(of):
                        panes[p.mesh] = level.keys(pos[of])
            meshes[p.mesh] = (pos, tris) if len(tris) else None
            if len(tris):
                bounds[p.mesh] = (pos.min(0), pos.max(0))
        except (ValueError, KeyError, OSError):
            meshes[p.mesh] = None
    # The sheets drawn with their colour maps, projected flat at the density the map has elsewhere; a map used
    # nowhere else at the level's middle density.
    if sheet_of:
        middle = float(np.median([np.median(v) for v in density.values()])) if density else None
        for mesh, material in sheet_of.items():
            colour = paint.colour_of(material) if paint is not None else None
            shape = meshes.get(mesh)
            if colour is None or shape is None:
                continue
            d = float(np.median(density[colour])) if colour in density else middle
            if d is None:
                continue
            got = "sheet_uv" if colour in density else "sheet_uv_fallback"
            sheet_uv[got] = sheet_uv.get(got, 0) + 1
            looks[mesh] = (np.zeros(len(shape[1]), np.int32), level.planar_uv(shape[0], shape[1], d))
    # A breakable object is its whole; the pieces it breaks into are not drawn on top of it. Nor is anything twice in
    # one place (some props are placed by two entities).
    of_group: dict[int, dict[int, tuple[np.ndarray, np.ndarray]]] = {}
    for p in placed:
        if p.group and p.mesh != p.via and meshes.get(p.mesh) is not None:
            of_group.setdefault(p.via, {})[p.mesh] = meshes[p.mesh]
    broken = {via: level.fragments(shapes) for via, shapes in of_group.items() if len(shapes) > 1}
    there: set[tuple] = set()
    seen = []
    for p in placed:
        at = (p.mesh, tuple(np.round(p.matrix.reshape(-1), 3)))
        why = "fragment" if p.group and p.mesh in broken.get(p.via, ()) else "placed twice" if not p.group and at in there else None
        if why:
            removed[why] = removed.get(why, 0) + 1
            continue
        there.add(at)
        seen.append(p)
    placed = seen
    # The map's middle: where its pieces are placed.
    centre = np.median(np.array([p.matrix[3, :3] for p in placed]), axis=0) if placed else np.zeros(3)
    # Rocks of the surroundings sunk into the building are hollow: from its rooms the game shows nothing of them (only
    # their backs are there), the viewer, which draws both sides, would. Their faces inside it are left out.
    rocks = {m for m, shape in meshes.items() if shape is not None and level.is_landscape(*shape)}
    soft = [(meshes[p.mesh][0] @ p.matrix[:3, :3] + p.matrix[3, :3]) for p in placed if p.mesh in sheets and meshes.get(p.mesh)] if rocks else []
    hull = level.Hull(np.concatenate(soft)) if soft else None
    # What is glued on them would stand in the soft walls' and floors' holes (`level.SoftFaces`).
    faces = level.SoftFaces([(meshes[p.mesh][0] @ p.matrix[:3, :3] + p.matrix[3, :3], meshes[p.mesh][1]) for p in placed if p.mesh in sheets and meshes.get(p.mesh)])
    w = glb.Writer()
    variants: dict[tuple, tuple[int | None, int | None, int | None]] = {}
    counts = {"placements": 0, "skipped_far": 0, "skipped_broken": 0, "ground_triangles": 0, "structure_triangles": 0,
              "breakable_parts": 0, "simplified_meshes": 0, "triangles_before_simplifying": 0, "plates": 0, "glass_triangles": 0, **sheet_uv}
    # detail "instanced": the props' placements by mesh (each the node matrix in the viewer's frame).
    instanced: dict[int, list[np.ndarray]] = {}
    chained: dict[int, bool] = {}
    # A shape's corners, in the file once however many ways it is turned.
    shapes: dict[tuple, tuple[int, np.ndarray, np.ndarray]] = {}
    plain: dict[int, bool] = {}
    breakables: dict[int, dict] = {}
    for p in placed:
        m = meshes.get(p.mesh)
        if m is None:
            counts["skipped_broken"] += 1
            continue
        of = looks[p.mesh][0] if p.mesh in looks else None
        # The entity's own materials where it names them in place of the model's (`level.swaps`).
        mats = tuple(p.swap.get(x, x) for x in level.materials_of(lib, p.mesh, p.via)) if of is not None else ()
        if p.mesh in sheet_of:
            of, mats = np.zeros(len(m[1]), np.int32), (p.swap.get(sheet_of[p.mesh], sheet_of[p.mesh]),)
        # As the entity paints them (`level.tints`): a tinted material is a variant of its own (`LevelPaint.tinted`).
        if paint is not None and p.tint:
            mats = tuple(paint.tinted(x, p.tint.get(x)) for x in mats)
        lo, hi = bounds[p.mesh]
        corners = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) @ p.matrix
        wlo, whi = corners[:, :3].min(0), corners[:, :3].max(0)
        if (np.abs(wlo[:2] - centre[:2]) > REACH).any() or (np.abs(whi[:2] - centre[:2]) > REACH).any() \
                or (whi - wlo).max() > 2 * REACH:
            counts["skipped_far"] += 1
            continue
        # A wide mesh drawn only with untextured materials: the ground plates that run under and
        # through the buildings (in a sunken room the plate passes overhead). Kept, as its own part.
        plate = bool(not p.group and (whi[:2] - wlo[:2]).max() >= VOLUME and level.untextured(lib, p.via, plain))
        counts["plates"] += int(plate)
        rot = p.matrix[:3, :3]
        up = rot[:, 2] / max(np.linalg.norm(rot[:, 2]), 1e-12)
        diag = float(np.linalg.norm(hi - lo))
        light = detail == "props" and not p.group and len(m[1]) > PROP_TRIANGLES and diag < PROP_SIZE
        cut = None
        if hull is not None and p.mesh in rocks:
            cut = hull.cuts((m[0] @ p.matrix[:3, :3] + p.matrix[3, :3])[m[1]])
            if cut.any():
                removed["rock in the building"] = removed.get("rock in the building", 0) + 1
                m = (m[0], m[1][~cut])
                of = of[~cut] if of is not None else None
                if cut.all():
                    continue
            else:
                cut = None
        if cut is None and not p.group and (wlo < faces.top).all() and (whi > faces.bottom).all():
            cut = faces.dressing((m[0] @ p.matrix[:3, :3] + p.matrix[3, :3])[m[1]])
            if cut.any():
                removed["dressing on a soft wall"] = removed.get("dressing on a soft wall", 0) + 1
                m = (m[0], m[1][~cut])
                of = of[~cut] if of is not None else None
                if cut.all():
                    continue
            else:
                cut = None
        if detail == "instanced" and cut is None and not plate and p.mesh not in panes \
                and instanced_prop(lib, p, m, diag, sheets, chained):
            instanced.setdefault(p.mesh, []).append(glb.TURN @ p.matrix.T @ glb.TURN.T)
            counts["triangles_before_simplifying"] += len(m[1])
            counts["placements"] += 1
            continue
        key = (p.mesh, tuple(np.round(up, 3)), light and cut is None, *(() if cut is None else (p.entity,)), mats)
        if key not in variants:
            shape = (key[0], *key[2:-1])
            if shape not in shapes:
                pos, tris = m
                uv = looks[p.mesh][1] if p.mesh in looks else None
                sl = of
                if light and cut is None:
                    body = lib.read(p.mesh)
                    own = game_lighter(body)
                    if own is not None:
                        # The game's own coarser level: the same corners, so the same texture coordinates.
                        counts["simplified_meshes"] += 1
                        pos, tris, lod_of = own
                        sl = lod_of if of is not None else None
                    elif paint is not None and of is not None and any(
                            paint.cut(mats[s]) for s in np.unique(of).tolist() if s < len(mats)):
                        # A cut-out (leaves, debris, a decal's outline) simplified would be a solid sheet in one
                        # colour where the game draws a few leaves or scraps: kept as it is.
                        counts["kept_cut_out"] = counts.get("kept_cut_out", 0) + 1
                    else:
                        counts["simplified_meshes"] += 1
                        pos, tris = simplify(pos, tris)
                        # The simplified shape keeps no texture coordinates: drawn in its main material's colour.
                        uv = None
                        sl = np.full(len(tris), int(np.bincount(of).argmax()), np.int32) if of is not None and len(of) else None
                # A mesh's levels of detail share one pool of corners: only those of the level drawn go in.
                used, tris = np.unique(tris, return_inverse=True)
                pos, tris = pos[used], tris.reshape(-1, 3)
                shapes[shape] = (w.positions(glb.viewer(pos)), pos, tris,
                                 w.texcoords(uv[used]) if uv is not None else None, sl, used if uv is not None else None)
            acc, pos, tris, uvacc, sl, used = shapes[shape]
            wacc = None
            if used is not None and p.mesh in weights and paint is not None and any(paint.blends(x) for x in set(mats)):
                if (shape, mats) not in shape_weights:
                    shape_weights[shape, mats] = w.layer_weights(paint.curved(weights[p.mesh][used], tris, sl, mats))
                wacc = shape_weights[shape, mats]
            facing = _normals_up(pos, tris, up)
            # A face written from both sides is one face (the viewer draws both): the side that looks up is kept.
            order = np.argsort(-facing, kind="stable")
            _, first = np.unique(level.keys(pos[tris[order]]), axis=0, return_index=True)
            one = np.sort(order[first])
            tris, ground = tris[one], facing[one] >= GROUND
            sl = sl[one] if sl is not None and len(sl) == len(order) else None
            see = level.among(level.keys(pos[tris]), panes[p.mesh]) if p.mesh in panes else np.zeros(len(tris), bool)
            if sl is not None and p.mesh in glass_slots:
                # By the slot too: a lighter shape's panes are not the finest shape's faces.
                see |= np.isin(sl, np.fromiter(glass_slots[p.mesh], np.int32))
            ground &= ~see
            solid = ~ground & ~see
            g = _surface(w, f"{p.mesh:x} ground", acc, uvacc, tris, sl, ground, paint, list(mats), wacc)
            s = _surface(w, f"{p.mesh:x} structure", acc, uvacc, tris, sl, solid, paint, list(mats), wacc)
            c = w.mesh(f"{p.mesh:x} glass", acc, tris[see], w.glass()) if see.any() else None
            variants[key] = (g, s, c)
            variants[key + ("n",)] = (int(ground.sum()), int(solid.sum()), int(see.sum()))
        g, s, c = variants[key]
        ng, ns, nc = variants[key + ("n",)]
        counts["triangles_before_simplifying"] += len(m[1])
        node_matrix = glb.TURN @ p.matrix.T @ glb.TURN.T
        label = f"r6 {name} @{world}" if world else f"r6 {name}"
        extras = None
        if plate:
            label += " plate"
            extras = {"r6": {"entity": str(p.entity), "plate": True}}
        if p.group:
            label += f" breakable {p.entity}"
            extras = {"r6": {"entity": str(p.entity), "group": f"{p.via:x}", "mesh": f"{p.mesh:x}"}}
            if p.mesh in sheets:
                extras["r6"]["sheet"] = True
            b = breakables.setdefault(p.entity, {"entity": str(p.entity), "group": f"{p.via:x}", "pieces": 0,
                                                 "min": wlo.tolist(), "max": whi.tolist(), "sheet": False,
                                                 "matrix": [round(float(v), 5) for v in p.matrix[:, :3].reshape(-1)]})
            b["sheet"] = b["sheet"] or p.mesh in sheets
            b["pieces"] += 1
            b["min"] = np.minimum(b["min"], wlo).round(3).tolist()
            b["max"] = np.maximum(b["max"], whi).round(3).tolist()
        if g is not None:
            w.node(f"ground:{label}", g, node_matrix, extras)
            counts["ground_triangles"] += ng
        if s is not None:
            w.node(f"structure:{label}", s, node_matrix, extras)
            counts["structure_triangles"] += ns
        if c is not None:  # a part of the walls and everything else, drawn see-through
            w.node(f"structure:{label}", c, node_matrix, extras)
            counts["glass_triangles"] += nc
        counts["placements"] += 1
    counts["breakable_parts"] = len(breakables)
    for b in breakables.values():
        b["shape"] = shape_of(np.subtract(b["max"], b["min"]))
    if detail == "instanced":
        label = f"r6 {name} @{world}" if world else f"r6 {name}"
        counts.update(write_kinds(w, lib, label, instanced, meshes))
    out.mkdir(parents=True, exist_ok=True)
    stem = file_stem(name)
    info = {
        "game": "r6siege", "map": name, "world_id": world, "archive": archive_key, "converter": {"name": "heat3d-r6-maps", "version": __version__},
        "frame": glb.FRAME, "coordinates": "here the replays' frame: metres, z up; the .glb holds (x, z, -y) as the viewer draws r6 tables",
        "parts": {"ground": f"ground:r6 {name} @{world}", "structure": f"structure:r6 {name} @{world}",
                  "breakable": f"ground:|structure:r6 {name} @{world} breakable <entity>"},
        **counts, "removed": removed, "sheets": sum(b["sheet"] for b in breakables.values()), "unique_meshes": len({k[0] for k in variants}), "detail": detail,
        "textures": {"materials": paint.textured, "size": paint.size, "unread": len(paint.failed)} if paint else None,
        "breakables": sorted(breakables.values(), key=lambda b: int(b["entity"])),
    }
    size = w.write(out / f"{stem}.glb", extras={"heat3d": {"game": "r6siege", "map": name, "world_id": world,
                                                                     "archive": archive_key, "frame": glb.FRAME}})
    info["bytes"] = size
    if paint is not None and surfaces:
        sw = glb.Writer()
        macro = 0
        # The materials drawn with their colour maps (the paint also keeps its plain colours there, by other keys).
        # A tinted variant shares its material's surface maps (by name): each material once.
        base = getattr(paint, "base", lambda m: m)
        for material in sorted({base(m) for m, made in paint._made.items() if isinstance(m, int) and made is not None}):
            colour = paint.colour_of(material)
            large = colour in density and float(np.median(density[colour])) < levelpaint.MACRO_DENSITY
            got = paint.surfaces(sw, material, large)
            macro += int(got is not None and "baseColorTexture" in sw.materials[got]["pbrMetallicRoughness"])
        info["surfaces"] = {
            "file": f"{stem}.surfaces.glb", "materials": len(sw.materials), "finer_colour": macro,
            "normal": sum("normalTexture" in m for m in sw.materials),
            "metal_roughness": sum("metallicRoughnessTexture" in m["pbrMetallicRoughness"] for m in sw.materials),
            "bytes": sw.write(out / f"{stem}.surfaces.glb", extras={"heat3d": {
                "game": "r6siege", "map": name, "surfaces_of": f"{stem}.glb", "detail": "full"}}),
        }
    info["seconds"] = round(time.time() - t0, 1)
    (out / f"{stem}.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def _map_folders(unpacked: Path) -> list[tuple[str, str, Path]]:
    out = []
    for d in sorted(unpacked.iterdir()):
        found = map_of(d.name)
        if found and (d / "index.json").exists():
            out.append((found[0], found[1], d))
    return out


def _log(out: Path, text: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}"
    print(line, flush=True)
    with open(out / "map.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _wanted(names: list[str], name: str, key: str) -> bool:
    if not names:
        return True
    flat = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    return any(flat(n) in (flat(name), flat(key)) or flat(n) == flat(key.split("_", 1)[-1]) for n in names)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="heat3d-r6-maps map", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("maps", nargs="*", help="map names (Clubhouse, Bank, ...); none with --all")
    ap.add_argument("--all", action="store_true", help="all maps of your installation")
    ap.add_argument("--out", help="where the levels go (on your machine)")
    ap.add_argument("--oodle", help="path of an oo2core_9_win64.dll from software you have installed (or set HEAT3D_OODLE)")
    ap.add_argument("--game", help="your Rainbow Six Siege installation's folder (or set HEAT3D_R6_GAME)")
    ap.add_argument("--cache", help="where the archives are unpacked (default: <out>/.unpacked)")
    ap.add_argument("--unpacked", help="use archives unpacked earlier (`unpack`) instead of unpacking")
    ap.add_argument("--force", action="store_true", help="rebuild levels that exist already")
    ap.add_argument("--list", action="store_true", help="list the maps found and stop")
    ap.add_argument("--detail", choices=DETAILS, default=DEFAULT_DETAIL,
                    help="props (default): detailed props replaced by a lighter shape; instanced: every mesh exact, props once "
                         "in each of the game's levels of detail, every copy an instance the viewer draws at the "
                         "level its distance asks for (drawn solid by the viewer for now); full: every mesh exact, "
                         "melted in")
    ap.add_argument("--full", action="store_true", help="the same as --detail full")
    ap.add_argument("--no-textures", action="store_true",
                    help="untextured levels (as before 0.20.0): no colour maps read from the texture banks")
    ap.add_argument("--texture-size", type=int, default=levelpaint.SIZE,
                    help=f"largest side of a level's colour maps (default {levelpaint.SIZE})")
    ap.add_argument("--no-surfaces", action="store_true",
                    help="no <map>.surfaces.glb beside each level (its normal and metal/roughness maps and the large "
                         "surfaces' finer colour, for the viewer's finest level detail)")
    args = ap.parse_args(argv)

    if args.unpacked:
        unpacked = Path(args.unpacked)
    else:
        from .. import install
        from . import oodle, unpack

        game = install.game_folder(args.game)
        if game is None:
            print("Name your Rainbow Six Siege installation's folder with --game <folder> (or HEAT3D_R6_GAME):\n"
                  "the folder that holds the game's .forge files.", file=sys.stderr)
            return 1
        archives = [p for p in sorted(game.glob("datapc64_pvp*.forge")) if map_of(p.name)]
        if args.list:
            for p in archives:
                print(f"{map_of(p.name)[0]:<22} {p.name}")
            return 0
        chosen = [p for p in archives if _wanted(args.maps, *map_of(p.name))] if (args.all or args.maps) else []
        if not chosen:
            print("name the maps to build, or --all (see --list)", file=sys.stderr)
            return 2
        if not args.out:
            print("--out <folder> is needed", file=sys.stderr)
            return 2
        unpacked = Path(args.cache) if args.cache else Path(args.out) / ".unpacked"
        # Every map archive, not only the chosen ones: maps share their models, and a map's
        # wrappers and breakables often live in another map's archive (Clubhouse alone places
        # under half of its meshes without them). Plus the mesh banks and the shared archives.
        banks = [p for p in sorted(game.glob("*.forge"))
                 if unpack._is_mesh_bank(p.name) or unpack._is_shared(p.name)]
        others = [p for p in archives if p not in chosen]
        try:
            oodle.load(args.oodle)
        except oodle.OodleUnavailable as e:
            print(e, file=sys.stderr)
            return 1
        unpack._below_normal()
        unpacked.mkdir(parents=True, exist_ok=True)
        print(f"unpacking {len(archives)} map archives and {len(banks)} shared archives to {unpacked} "
              "(resumes if interrupted)", flush=True)
        unpack.run(chosen + banks + others, unpacked, oodle.decompress)
    if args.list:
        for name, key, d in _map_folders(unpacked):
            print(f"{name:<22} {d.name}")
        return 0
    if not args.out:
        print("--out <folder> is needed", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    todo = [(n, k, d) for n, k, d in _map_folders(unpacked) if args.all or _wanted(args.maps, n, k)]
    if not todo:
        print("no map archives to build (name them, or --all)", file=sys.stderr)
        return 2
    lib = level.Library(unpacked, kinds=LEVEL_KINDS)
    _log(out, f"{len(todo)} maps; {len(lib.where):,} mesh resources known")
    paint = None
    if not args.no_textures:
        from . import models

        banks, why = models.open_banks(args.game, args.oodle, unpacked)
        if banks is None:
            _log(out, f"levels untextured: {why}")
        else:
            paint = levelpaint.LevelPaint(lib, banks, args.texture_size)
    built = failed = 0
    for name, key, d in todo:
        target = out / f"{file_stem(name)}.glb"
        if target.exists() and (out / f"{file_stem(name)}.json").exists() and not args.force:
            _log(out, f"have  {name}")
            continue
        try:
            info = build(lib, d, name, out, key, detail="full" if args.full else args.detail,
                         paint=paint.fresh() if paint else None, surfaces=not args.no_surfaces)
            built += 1
            _log(out, f"built {name}: {info['placements']:,} placements, {info['ground_triangles']:,} ground and "
                      f"{info['structure_triangles']:,} structure triangles, {info['breakable_parts']} breakables, "
                      f"{info['bytes'] / 1e6:.0f} MB"
                      + (f" (+{info['surfaces']['bytes'] / 1e6:.0f} MB surfaces)" if info.get("surfaces") else "")
                      + f" in {info['seconds']} s")
        except Exception as e:  # one map failing must not stop the others
            failed += 1
            _log(out, f"FAILED {name}: {type(e).__name__}: {e}")
    _log(out, f"done: {built} built, {failed} failed")
    if args.all:
        (out / "MAPS.DONE").write_text(json.dumps({"built": built, "failed": failed}), encoding="utf-8")
    return 0 if not failed else 1
