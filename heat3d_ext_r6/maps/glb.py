"""
Just enough glTF binary for a level: shared meshes placed by nodes.

Each mesh is stored once (positions float32, triangle indices uint16, or
uint32 where it has more corners) and
every placement is a node with its matrix, so a prop used 400 times costs
400 small nodes, not 400 copies. The viewer reads node names as part names
(`ground:...`, `structure:...`) and node `extras` are kept for tools that want
the ids behind a part.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np


#: The viewer's world is right-handed with y up: the game's (x, y, z), z up, is (x, z, -y) there: a turn, no mirror.
TURN = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=np.float64)
#: What a file says whose world is the right way round (`asset.extras.heat3d.frame`, a table's hints, a layouts file).
FRAME = "right-handed"


def viewer(pos: np.ndarray) -> np.ndarray:
    """Points of the game's frame in the viewer's."""
    return np.stack([pos[:, 0], pos[:, 2], -pos[:, 1]], axis=1)


class Writer:
    def __init__(self) -> None:
        self.blob = bytearray()
        self.views: list[dict] = []
        self.accessors: list[dict] = []
        self.meshes: list[dict] = []
        self.nodes: list[dict] = []
        self.materials: list[dict] = []
        self.images: list[dict] = []
        self.textures: list[dict] = []
        self._glass: int | None = None

    def _add(self, array: np.ndarray, target: int | None, kind: str, component: int, bounds: bool = False) -> int:
        while len(self.blob) % 4:
            self.blob.append(0)
        raw = array.tobytes()
        view = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(raw)}
        if target is not None:
            view["target"] = target
        self.views.append(view)
        self.blob.extend(raw)
        acc = {"bufferView": len(self.views) - 1, "componentType": component, "count": int(len(array)), "type": kind}
        if bounds:
            acc["min"] = array.min(axis=0).astype(float).tolist()
            acc["max"] = array.max(axis=0).astype(float).tolist()
        self.accessors.append(acc)
        return len(self.accessors) - 1

    def positions(self, points: np.ndarray) -> int:
        return self._add(np.ascontiguousarray(points, dtype=np.float32), 34962, "VEC3", 5126, bounds=True)

    def texcoords(self, uv: np.ndarray) -> int:
        return self._add(np.ascontiguousarray(uv, dtype=np.float32), 34962, "VEC2", 5126)

    def image(self, data: bytes, mime: str = "image/jpeg") -> int:
        """An encoded image kept in the file; returns its texture's index (one texture per image, repeating)."""
        while len(self.blob) % 4:
            self.blob.append(0)
        self.views.append({"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data)})
        self.blob.extend(data)
        self.images.append({"bufferView": len(self.views) - 1, "mimeType": mime})
        self.textures.append({"source": len(self.images) - 1, "sampler": 0})
        return len(self.textures) - 1

    def textured(self, name: str, texture: int, cutout: bool = False, see_through: float | None = None,
                 kind: str | None = None) -> int:
        """
        A plain, rough material drawing a texture (`cutout`: its alpha cuts it out; `see_through`: glass of that
        opacity; `kind`: its `extras.kind`, such as "paint"); returns its index.
        """
        m = {"name": name, "pbrMetallicRoughness": {
            "baseColorTexture": {"index": texture}, "metallicFactor": 0.0, "roughnessFactor": 1.0}}
        if see_through is not None:
            m["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 1.0, 1.0, float(see_through)]
            m.update({"alphaMode": "BLEND", "doubleSided": True, "extras": {"kind": "glass"}})
        elif cutout:
            m.update({"alphaMode": "MASK", "alphaCutoff": 0.5, "doubleSided": True})
        if kind and see_through is None:
            m["extras"] = {"kind": kind}
        self.materials.append(m)
        return len(self.materials) - 1

    def see_through(self, name: str, colour: tuple[float, float, float], opacity: float) -> int:
        """Glass of one colour (linear rgb) and opacity; returns its index."""
        self.materials.append({"name": name, "alphaMode": "BLEND", "doubleSided": True, "extras": {"kind": "glass"},
                               "pbrMetallicRoughness": {"baseColorFactor": [*map(float, colour), float(opacity)],
                                                        "metallicFactor": 0.0, "roughnessFactor": 0.1}})
        return len(self.materials) - 1

    def plain(self, name: str, colour: tuple[float, float, float] = (0.6, 0.6, 0.6), kind: str | None = None) -> int:
        """A rough material of one colour (linear rgb; `kind`: its `extras.kind`); returns its index."""
        m = {"name": name, "pbrMetallicRoughness": {
            "baseColorFactor": [*map(float, colour), 1.0], "metallicFactor": 0.0, "roughnessFactor": 1.0}}
        if kind:
            m["extras"] = {"kind": kind}
        self.materials.append(m)
        return len(self.materials) - 1

    def layer_weights(self, first: np.ndarray) -> int:
        """The vertices' layer weights (`_LAYER_WEIGHTS`: VEC4, normalised bytes, a share of up to four layers adding
        up to 255) for two layers, from each vertex's share of the first (uint8)."""
        a = np.asarray(first, np.uint8)
        quad = np.zeros((len(a), 4), np.uint8)
        quad[:, 0], quad[:, 1] = a, 255 - a
        acc = self._add(np.ascontiguousarray(quad), 34962, "VEC4", 5121)
        self.accessors[acc]["normalized"] = True
        return acc

    def mesh_slots(self, name: str, positions: int, texcoords: int | None,
                   parts: list[tuple[np.ndarray, int | None]], weights: int | None = None) -> int:
        """A mesh of one primitive per (triangles, material) over shared positions and texture coordinates; the
        layer weights (`weights`) on the primitives whose material mixes layers (`extras.layers`)."""
        small = self.accessors[positions]["count"] < 65535
        prims = []
        for triangles, material in parts:
            tris = np.ascontiguousarray(triangles, dtype=np.uint16 if small else np.uint32).reshape(-1)
            attrs = {"POSITION": positions}
            if texcoords is not None:
                attrs["TEXCOORD_0"] = texcoords
                if weights is not None and material is not None and "layers" in self.materials[material].get("extras", {}):
                    attrs["_LAYER_WEIGHTS"] = weights
            prim = {"attributes": attrs, "indices": self._add(tris, 34963, "SCALAR", 5123 if small else 5125)}
            if material is not None:
                prim["material"] = material
            prims.append(prim)
        self.meshes.append({"name": name, "primitives": prims})
        return len(self.meshes) - 1

    def glass(self) -> int:
        """The see-through material: the viewer draws its parts last and lets what is behind them show."""
        # Its own material however many others the level has (once only the first, while it was the only one).
        if self._glass is None:
            self.materials.append({"name": "glass", "alphaMode": "BLEND", "doubleSided": True,
                                   "pbrMetallicRoughness": {"baseColorFactor": [0.75, 0.85, 0.9, 0.35], "metallicFactor": 0.0, "roughnessFactor": 0.1}})
            self._glass = len(self.materials) - 1
        return self._glass

    def mesh(self, name: str, positions: int, triangles: np.ndarray, material: int | None = None) -> int:
        """A mesh over an existing position accessor; returns its index."""
        small = self.accessors[positions]["count"] < 65535
        tris = np.ascontiguousarray(triangles, dtype=np.uint16 if small else np.uint32).reshape(-1)
        prim = {"attributes": {"POSITION": positions}, "indices": self._add(tris, 34963, "SCALAR", 5123 if small else 5125)}
        if material is not None:
            prim["material"] = material
        self.meshes.append({"name": name, "primitives": [prim]})
        return len(self.meshes) - 1

    def node(self, name: str, mesh: int | None, matrix: np.ndarray | None = None, extras: dict | None = None,
             children: list[int] | None = None) -> int:
        n: dict = {"name": name}
        if mesh is not None:
            n["mesh"] = mesh
        if children:
            n["children"] = list(children)
        if matrix is not None and not np.allclose(matrix, np.eye(4)):
            # glTF matrices are column-major.
            n["matrix"] = [float(v) for v in np.asarray(matrix, dtype=np.float64).T.reshape(-1)]
        if extras:
            n["extras"] = extras
        self.nodes.append(n)
        return len(self.nodes) - 1

    def instanced(self, label: str, kind) -> int:
        """A kind (`kinds.Kind`) as one node with `EXT_mesh_gpu_instancing`: its mesh the finest shape, `extras.lods`
        the coarser shapes' meshes, `extras.lodDistances` where each but the last ends; returns the node."""
        ids = []
        for i, (pos, tris) in enumerate(kind.shapes):
            ids.append(self.mesh(label if i == 0 else f"{label} {kind.levels[i]}", self.positions(pos), tris))
        f32 = lambda a: np.ascontiguousarray(a, dtype=np.float32)
        t = f32(kind.translation)
        attrs = {"TRANSLATION": self._add(t, None, "VEC3", 5126, bounds=True),
                 "ROTATION": self._add(f32(kind.rotation), None, "VEC4", 5126),
                 "SCALE": self._add(f32(kind.scale), None, "VEC3", 5126)}
        if kind.rows is not None:
            for r in range(3):
                attrs[f"_ROW{r}"] = self._add(f32(kind.rows[:, r, :]), None, "VEC4", 5126)
        extras = {**kind.extras, "lods": ids[1:], "levels": list(kind.levels), "triangles": kind.triangles,
                  "count": int(kind.count)}
        if kind.lod_distances:
            extras["lodDistances"] = [float(d) for d in kind.lod_distances]
        self.nodes.append({"name": label, "mesh": ids[0],
                           "extensions": {"EXT_mesh_gpu_instancing": {"attributes": attrs}}, "extras": extras})
        return len(self.nodes) - 1

    def write(self, path: str | Path, extras: dict | None = None, roots: list[int] | None = None,
              more: dict | None = None) -> int:
        """`roots`: the scene's top nodes (default: every node, for flat files); `more`: further top-level lists (skins,
        animations)."""
        doc = {
            "asset": {"version": "2.0", "generator": "heat3d-r6-maps"},
            "scene": 0,
            "scenes": [{"nodes": list(range(len(self.nodes))) if roots is None else list(roots)}],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "accessors": self.accessors,
            "bufferViews": self.views,
            "buffers": [{"byteLength": len(self.blob)}],
            **(more or {}),
        }
        if not self.meshes:
            del doc["meshes"]
        if self.materials:
            doc["materials"] = self.materials
        if self.images:
            doc["images"] = self.images
            doc["textures"] = self.textures
            doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
        if any("extensions" in n for n in self.nodes):
            # Not required: a reader without it shows each kind's finest shape once, at the origin.
            doc["extensionsUsed"] = ["EXT_mesh_gpu_instancing"]
        if extras:
            doc["asset"]["extras"] = extras
        text = json.dumps(doc, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        while len(self.blob) % 4:
            self.blob.append(0)
        out = bytearray(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(self.blob)))
        out += struct.pack("<II", len(text), 0x4E4F534A) + text
        out += struct.pack("<II", len(self.blob), 0x004E4942) + self.blob
        tmp = Path(str(path) + ".part")
        tmp.write_bytes(bytes(out))
        tmp.replace(path)
        return len(out)


def read(path: str | Path) -> tuple[dict, bytes]:
    """The JSON document and binary chunk of a .glb (for checks and tests)."""
    data = Path(path).read_bytes()
    magic, _, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        raise ValueError(f"{path} is not a .glb")
    doc, blob, at = None, b"", 12
    while at < length:
        size, kind = struct.unpack_from("<II", data, at)
        chunk = data[at + 8 : at + 8 + size]
        if kind == 0x4E4F534A:
            doc = json.loads(chunk)
        elif kind == 0x004E4942:
            blob = chunk
        at += 8 + size
    if doc is None:
        raise ValueError(f"{path} has no JSON chunk")
    return doc, blob


def accessor(doc: dict, blob: bytes, index: int) -> np.ndarray:
    a = doc["accessors"][index]
    view = doc["bufferViews"][a["bufferView"]]
    kind = {5125: np.uint32, 5126: np.float32, 5123: np.uint16, 5121: np.uint8}[a["componentType"]]
    width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
    arr = np.frombuffer(blob, kind, count=a["count"] * width, offset=view.get("byteOffset", 0) + a.get("byteOffset", 0))
    return arr.reshape(a["count"], width) if width > 1 else arr
