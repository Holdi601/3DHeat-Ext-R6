---
title: Before you start
nav_order: 2
---

# Before you start

## The standalone program (no Python needed)

Each [release](https://github.com/Holdi601/3DHeat-Ext-R6/releases/latest)
has a ready-to-run program for Windows (`heat3d-r6-<version>-windows-x64.zip`)
with a `SHA256SUMS` file to check the download. Unpack it anywhere and start
`heat3d-r6.exe`.

Started without arguments it opens a window that:

- asks for your game folder (*Choose folder...*, the one holding
  `MatchReplay` and the game's `.forge` files); nothing is searched for;
- says what is missing: the game folder, free disk space, and for the maps the
  Oodle library (it is taken from the folder you chose when it is there, or
  from `HEAT3D_OODLE`; it is used where it is and never copied);
- converts the matches in that `MatchReplay` folder, or any folder you pick,
  into `.3dheat` files (by default into `%LOCALAPPDATA%\3DHeat\matches\r6siege`);
- lists the installation's maps as new, changed by a game update, built by an
  older version, or up to date, and builds the ones you pick, one at a time,
  into the 3DHeat levels folder (`HEAT3D_LEVELS`, by default
  `%LOCALAPPDATA%\3DHeat\levels`; the maps go to its `r6siege` folder), where
  the viewer finds them;
- checks for updates and asks before installing one, unless you tick
  *Update automatically*.

Each built map is recorded in `<levels>/r6siege/.heat3d-extract.json`, so after
a game update only the new and changed maps need building. The same program
runs every command below: `heat3d-r6 heat3d-r6-replay --game "<your game folder>" -o matches`
and `heat3d-r6 heat3d-r6-maps map --list --game "<your game folder>"`.
For scripts: `heat3d-r6 --check --json` says what is found and missing,
`heat3d-r6 status --json` reports the maps' state and
`heat3d-r6 extract --new` builds only the new ones.
The 3DHeat app's Extractors panel installs, updates and starts it for you.

The window walks through four steps (find the game, choose, work, done) in the 3DHeat look, dark or light. On Windows the program opens only its window, with no console window; in a terminal it prints as usual, and `heat3d-r6-cli.cmd` in the same folder makes the terminal wait for it and pass on its exit code.

Replays from the command line: `heat3d-r6 convert <replay>... -o <folder> [--progress-json]` converts them (one JSON line per replay with `--progress-json`), and `heat3d-r6 info <replay> --json` prints what a replay says about its match (map, mode, date, length, players, teams, result, game version), read from its header without converting it. The 3DHeat Library uses both.

**Used 3DHeat R6 Maps before?** Until version 0.8.0 the maps were a program of
their own, `heat3d-r6-maps.exe`. This program does its work now: it reads the
game folder you chose there, and the maps it built stay up to date.

## 1. Python

Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/)
(tick "Add python.exe to PATH"). Then, in the folder of this tool:

```text
pip install -e .
```

That installs the `heat3d-r6-replay` and `heat3d-r6-maps` commands. Check them
with `heat3d-r6-replay --version` and `heat3d-r6-maps --version`.

## 2. The replays

Siege keeps your last matches in the folder `MatchReplay` inside the game's
folder. Pass your game folder with `--game "<your game folder>"` (or set
`HEAT3D_R6_GAME` to it once) and the tool reads that `MatchReplay` folder, or
name the replays yourself (see [Replays](replays.md)). Nothing is searched
for.

The game does not have to run, and should not: the tool only reads the files.

## 3. Your installation (for the maps)

The levels are built from **your own installation** of the game. Name its
folder with `--game "<your game folder>"` (the folder that holds the game's
`.forge` files), or set `HEAT3D_R6_GAME` to it once. The tool does not search
for it; it only checks that the folder holds `.forge` files.

## 4. An Oodle library (for the maps)

The game's archives are compressed with **Oodle**, a commercial library by
RAD Game Tools (Epic Games). It may not be passed around, so **this tool does
not include it, link to it or download it, and does not search for it.**
The standalone program takes it from the game folder you chose when it is
there; otherwise:

Pass the path of an `oo2core_9_win64.dll` from software you have installed:

```text
heat3d-r6-maps map --all --game "<your game folder>" --out levels --oodle "<path to oo2core_9_win64.dll>"
```

or set `HEAT3D_OODLE` to it once. The file is loaded where it is, used on your
machine only, and never copied. It must be a 64-bit (x64) build. The replays
do not need it.

## 5. Where the files go

| What | Where | Size |
|---|---|---|
| matches | the folder you give with `-o` | 5-20 MB per match |
| levels | the folder you give with `--out` | 30-70 MB per map |
| unpacked archives (a cache) | `<out>/.unpacked`, or `--cache <folder>` | about 10 GB |

The cache lets an interrupted run continue where it stopped. Delete it when
the levels are built; a later run (after a game update) unpacks again.

**Keep the levels and the cache to yourself.** They hold the game's own
geometry, which belongs to Ubisoft: use them on your machine for your
personal analysis; do not share, publish or redistribute them, and do not use
them to train AI models.
