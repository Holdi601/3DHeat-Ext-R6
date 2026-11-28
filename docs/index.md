---
title: Home
nav_order: 1
---

# 3DHeat R6

**What is it?** A tool for Rainbow Six Siege and the
[3DHeat](https://github.com/Holdi601/3DHeat) viewer
([documentation](https://holdi601.github.io/3DHeat/)). It does two things:

- **Replays:** Siege records your matches as *Match Replays* (`.rec` files,
  one per round). The tool reads them and writes one `.3dheat` file per match:
  where every player was, tick by tick, their operators and loadouts, kills,
  plants and defuses, and how each round ended. See [Replays](replays.md).
- **Maps:** it reads **your own installation** of the game, for
  interoperability and personal analysis, and builds its maps as 3D levels:
  floors, stairs and walls, with the breakable walls, hatches and barricades
  as separate parts. See [Maps](map.md).

![Replays and your installation go through the tool into the viewer](assets/img/flow.svg)

**Why would I use it?** To see where a team stood, moved and fought, on the
real building, floor by floor. The viewer puts the players' tracks on the
level by itself.

**Example:**

```text
heat3d-r6-replay --game "<your game folder>" -o matches   # your recent matches -> matches/r6_<Map>_<date>.3dheat
heat3d-r6-maps map --all --game "<your game folder>" --out levels --oodle "<path to oo2core_9_win64.dll>"
                                                          # the maps -> levels/r6_<Map>.glb + .json
```

Then open the `.3dheat` in the viewer (**One file…**, then **Load**), and load
a map's `.glb` once (**Background / level** -> **3D model…**); from then on the
viewer picks it up by itself for matches on that map.

**What you need:** Python 3.10 or newer, or the standalone program; for the
maps also your installation of Rainbow Six Siege and an Oodle library from
software you have installed - see [Before you start](before-you-start.md).

**What it never does:** start or touch the game, its anti-cheat or its memory;
change anything in the game folder; upload, download or share game data or
Oodle. See [Terms and licence](terms.md).

**Its own project:** each game reader is its own small project with its own licence file,
releases and issue tracker, so it can be installed, updated, maintained - or
withdrawn on a rights holder's request - on its own, without affecting the
viewer or the other tools.

**Notice:** not affiliated with or endorsed by Ubisoft; Rainbow Six Siege and
related names and trademarks belong to their owners. The levels stay on your
machine for your personal analysis: do not share or redistribute them. Meant
for non-commercial use; do not use the output to train AI models. Rights
holders: open an issue at
[github.com/Holdi601/3DHeat-Ext-R6/issues](https://github.com/Holdi601/3DHeat-Ext-R6/issues) -
we respond quickly and remove anything on request.

Until version 0.8.0 the maps were a tool of their own,
[3DHeat R6 Maps](https://github.com/Holdi601/3DHeat-Ext-R6-Maps). Its
command, `heat3d-r6-maps`, is part of this tool now and works as before; maps
it built stay up to date.

## Quick start

You need Windows, Python 3.10 or later ("Add python.exe to PATH" ticked in its
installer) and Match Replays: Siege keeps your last matches in the
`MatchReplay` folder inside its game folder, which you give; no
Git. For the maps also a 64-bit `oo2core_9_win64.dll` from software you have
installed (you give its path) and about 10 GB of free disk space for a cache.
More in [Before you start](before-you-start.md).

```bash
python -m pip install https://github.com/Holdi601/3DHeat-Ext-R6/archive/refs/tags/v0.8.0.zip
heat3d-r6-replay --game "<your game folder>" -o matches   # your recent matches
heat3d-r6-maps map --list --game "<your game folder>"     # the maps your installation has
heat3d-r6-maps map --all --game "<your game folder>" --out levels --oodle "<path to oo2core_9_win64.dll>"
```

`HEAT3D_R6_GAME` and `HEAT3D_OODLE` can hold the two paths instead; match
folders, `.rec` files and zips can be named instead of `--game`
([Replays](replays.md)). The replays become one `.3dheat` per match in the `-o`
folder, e.g. `matches\r6_Clubhouse_2026-01-02-20-15-00.3dheat` (5 to 20 MB).
`map Clubhouse Bank ...` builds only those maps; per map it writes
`levels\r6_<Map>.glb` (the level, 30 to 70 MB) and `levels\r6_<Map>.json`. The
first map run unpacks the game's archives into `levels\.unpacked` (a few
minutes, about 10 GB, resumable; `--cache <folder>` puts it elsewhere): delete
it when the levels are built ([Maps](map.md)).

Then open them in the [3DHeat viewer](https://github.com/Holdi601/3DHeat#quick-start):
download it (**Code -> Download ZIP**, unpack), double-click `start.bat` (it
offers to install Node.js when it is missing and opens `http://127.0.0.1:5273`),
then **Source -> Files...**, pick the `.3dheat` (or drop it on the Source
panel) and click **Load file** ([In the viewer](replays.md#in-the-viewer)).
For the building under it, **Background / level -> 3D model...** and pick
`r6_<Map>.glb` once: the viewer keeps it in its level library and from then on
offers it for matches on that map ([In the viewer](map.md#in-the-viewer)).

When a new release is out, the tool says so when it starts and offers to
update itself (`python -m heat3d_ext_r6.update` does the same).

## Pages

| Page | What it covers |
|---|---|
| [Before you start](before-you-start.md) | installing, where the replays are, the Oodle library, where the files go |
| [Replays](replays.md) | turning Match Replays into `.3dheat` matches |
| [Maps](map.md) | building the levels, their parts, loading them in the viewer, checking them |
| [Terms and licence](terms.md) | what this tool reads, does and does not do, and writes |
| [Command reference](cli-reference.md) | every option, generated from the program |
