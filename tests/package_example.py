"""
The made-up example the packed program runs on a clean machine (tools/check_package.py): a round becomes a match, and
archives unpacked before a level with its bomb sites and an operator's model.

Unpacking itself (`extract <map>`) is left out: it asks for the Oodle library of an installed Rainbow Six Siege before
it opens any archive.
"""

from __future__ import annotations

import struct
from pathlib import Path

import zstandard
from test_level import _world
from test_match import _snapshot
from test_models import _cache
from test_rec import _header
from test_units import _body, _packet

ROUND = "Match-2026-01-01_00-00-00-1-R01.rec"
PLAYER = 11  # the player id of test_rec's header
BODY = 0xF0190001


def _round() -> bytes:
    """One player who walks for three seconds: a body is an object with big updates whose first one names the player."""
    def update(tick: int) -> bytes:
        data = b"\x60\x73\x85\xfe\xb8\x03" + struct.pack("<3f", 0.15 * tick - 20, 5.0, 1.0) + bytes(82)
        return _packet(BODY, (data + struct.pack("<Q", PLAYER if tick == 1 else 0)).ljust(900, b"\x00"))

    return _header() + zstandard.ZstdCompressor().compress(_snapshot([("alpha", [])]) + _body({t: [update(t)] for t in range(1, 91)}))


def make(folder: Path) -> dict:
    (folder / ROUND).write_bytes(_round())
    _world(folder / "maps")
    _cache(folder / "operators")
    return {"run": [["info", ROUND, "--json"], ["convert", ROUND, "-o", "out"],
                    ["heat3d-r6-maps", "map", "--all", "--unpacked", "maps/unpacked", "--out", "levels/r6siege"],
                    ["heat3d-r6-replay", "layouts", "levels/r6siege"],
                    ["heat3d-r6-maps", "models", "--cache", "operators/unpacked", "--out", "levels/model-packs/r6siege"]],
            "expect": ["out/Clubhouse/*.3dheat", "levels/r6siege/r6_Clubhouse.glb", "levels/r6siege/r6_Clubhouse.json",
                       "levels/r6siege/r6_Clubhouse.layouts.json", "levels/model-packs/r6siege/sens.glb"]}
