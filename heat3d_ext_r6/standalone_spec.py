"""
The standalone app's description of this tool (app/spec.py): the game folder
you name (nothing is searched for), whose `MatchReplay` folder holds your last
matches and whose `.forge` archives hold the maps; the Oodle library from that
same installation; the conversion of the replays as a task, and the maps (new
ones after a game update are found by app/manifest.py). `python -m
heat3d_ext_r6.standalone_spec` runs the app from a checkout; the release
executable runs the same.

Until 0.8.0 the maps were a program of their own, heat3d-r6-maps
(3DHeat-Ext-R6-Maps). Its levels go to the same folder with the same names and
the same output version, so maps it extracted stay `current`, and the game
folder chosen in its window is read when this program has none.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import __version__
from .app import paths
from .app.spec import Check, GameSpec, Input, MapSource, Replays, Spec, Task, load_settings

TOOL_ID = "heat3d-r6"
#: The maps program before 0.8.0: its settings are read when this one has no game folder.
OLD_MAPS_ID = "heat3d-r6-maps"
#: Free space the maps want (their unpacked cache is about 10 GB, the levels 30 to 70 MB each).
MAPS_FREE_GB = 20.0


def _chosen(given: str | None = None) -> str | None:
    if given:
        return given
    for tool in (TOOL_ID, OLD_MAPS_ID):
        games = load_settings(tool).get("games")
        folder = games.get("r6siege") if isinstance(games, dict) else None
        if folder:
            return folder
    return os.environ.get("HEAT3D_R6_GAME") or None


def _find(given: str | None) -> Path | None:
    """The folder chosen when it holds the replays (`MatchReplay`) or the maps (`.forge` archives)."""
    from .install import game_folder, replay_folder

    chosen = _chosen(given)
    if not chosen:
        return None
    return Path(chosen) if replay_folder(chosen) or game_folder(chosen) else None


def _replays(levels: Path) -> str:
    from .install import replay_folder

    folder = replay_folder(_chosen())
    return str(folder) if folder else ""


def _replay_info(path: Path) -> dict:
    """`info <replay> --json`: the header only (replay_info.py)."""
    from .replay_info import info

    return info(path)


def _maps(game: Path) -> list[MapSource]:
    from .maps.mapexport import file_stem, map_of

    found: dict[str, tuple[str, list[Path]]] = {}
    for p in sorted(game.glob("datapc64_pvp*.forge")):
        m = map_of(p.name)
        if m:
            found.setdefault(m[1], (m[0], []))[1].append(p)
    return [MapSource(file_stem(name), name, files, note=key) for key, (name, files) in sorted(found.items())]


def _oodle(game: Path | None) -> Path | None:
    """HEAT3D_OODLE when set, else the Oodle library in the game folder you chose; never searched elsewhere."""
    given = os.environ.get("HEAT3D_OODLE", "").strip()
    if given:
        p = Path(given)
        p = p / "oo2core_9_win64.dll" if p.is_dir() else p
        return p if p.is_file() else None
    if game is None:
        return None
    return next(iter(sorted(game.glob("oo2core_*_win64.dll"), reverse=True)), None)


def _extract(game: Path, m: MapSource, out: Path, log) -> list[Path]:
    from .maps import mapexport

    lib = _oodle(game)
    if lib is None:
        raise RuntimeError("no Oodle library: set HEAT3D_OODLE to an oo2core_9_win64.dll from your own installation")
    code = mapexport.main([m.note, "--game", str(game), "--out", str(out), "--oodle", str(lib), "--force"])
    if code != 0:
        raise RuntimeError(f"heat3d-r6-maps map exited {code}")
    return [p for p in (out / f"{m.id}.glb", out / f"{m.id}.json") if p.is_file()]


def _checks(found: dict, levels: Path) -> list[Check]:
    """The maps' own needs, asked only of a folder that holds the map archives (replays need neither)."""
    from .install import game_folder

    game = found.get("r6siege")
    if game is None or game_folder(game) is None:
        return []
    lib = _oodle(game)
    free = paths.free_bytes(levels)
    need = int(MAPS_FREE_GB * 1024**3)
    return [
        Check("oodle", "Oodle library for the maps (from your own installation)", lib is not None,
              str(lib) if lib else "not found in the game folder you chose; set HEAT3D_OODLE to an "
              "oo2core_9_win64.dll from software you have installed. It is used where it is, never copied."),
        Check("disk-maps", "Free disk space for the maps", free is None or free >= need,
              "unknown" if free is None else f"{free / 1024**3:.1f} GB free where the maps go"
              + ("" if free >= need else f"; {MAPS_FREE_GB:g} GB or more advised. Free some space or choose another folder.")),
    ]


SPEC = Spec(
    id=TOOL_ID,
    name="3DHeat R6",
    repo="Holdi601/3DHeat-Ext-R6",
    version=__version__,
    tools={"heat3d-r6-replay": "heat3d_ext_r6.cli:main", "heat3d-r6-maps": "heat3d_ext_r6.maps.cli:main"},
    default_tool="heat3d-r6-replay",
    description="Rainbow Six Siege Match Replays and the maps of your own installation for the 3DHeat viewer",
    module="heat3d_ext_r6.standalone_spec",
    games=[GameSpec(
        key="r6siege", label="Rainbow Six Siege", find=_find, subdir="r6siege",
        maps=_maps, extract=_extract,
        existing_outputs=lambda out, m: [out / f"{m.id}.glb", out / f"{m.id}.json"],
        output_version="0.16.1",
        platforms=("windows-x64",),
    )],
    checks=_checks,
    tasks=[Task(
        "replays", "Convert Match Replays",
        [Input("src", "Folder with match replays (MatchReplay in your game folder)", "folder", default=_replays),
         Input("out", "Where the matches go", "folder",
               default=lambda levels: str(paths.data_dir() / "matches" / "r6siege"))],
        lambda v, levels: ["heat3d-r6-replay", v["src"], "-o", v["out"]],
        help="each match becomes one .3dheat file the viewer opens; build its map in the maps tab to see the building under it",
    )],
    min_free_gb=1.0,
    replays=Replays("r6", (".rec",), lambda r, out: ["heat3d-r6-replay", str(r), "-o", str(out)], info=_replay_info),
    notice="Not affiliated with or endorsed by Ubisoft. The levels stay on your machine for your personal analysis.",
)

if __name__ == "__main__":
    from . import update
    from .app.entry import main

    raise SystemExit(main(SPEC, apply_source=update.apply))
