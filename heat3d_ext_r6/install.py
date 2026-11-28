"""
The installation you name: its replay folder and its map archives.

Nothing is searched for: with `--game <your game folder>` (or `HEAT3D_R6_GAME`)
the tool reads that folder's `MatchReplay` subfolder, where the game keeps
your last matches, and the game's `.forge` archives in it, read-only, for the
maps.
"""

from __future__ import annotations

import os
from pathlib import Path


def replay_folder(given: str | os.PathLike[str] | None = None) -> Path | None:
    """`MatchReplay` inside the folder given (or in `HEAT3D_R6_GAME`), or None."""
    chosen = given or os.environ.get("HEAT3D_R6_GAME")
    if not chosen:
        return None
    for name in ("MatchReplay", "matchreplay"):
        p = Path(chosen) / name
        if p.is_dir():
            return p
    return None


def game_folder(given: str | os.PathLike[str] | None = None) -> Path | None:
    """The folder given (or in `HEAT3D_R6_GAME`) when it holds the game's `.forge` archives, else None.

    The maps are read from these archives, read-only; nothing is searched for."""
    chosen = given or os.environ.get("HEAT3D_R6_GAME")
    if not chosen:
        return None
    p = Path(chosen)
    try:
        return p if p.is_dir() and any(p.glob("*.forge")) else None
    except OSError:
        return None
