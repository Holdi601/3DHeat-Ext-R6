# Licences and what this tool touches

This package is MIT licensed (see `LICENSE`). It ships code only.

## What it reads

**Match replays** (`.rec`) that the game wrote on your machine, in its
`MatchReplay` folder, or that a tournament organiser published for download.
They are read in place and never sent anywhere. With `--game` the tool reads
the `MatchReplay` folder inside the game folder you name; it searches for
nothing.

**Your own installation's archives** (`.forge`), for the maps
(`heat3d-r6-maps`), read-only, from the folder you name (`--game`), for
interoperability and personal analysis. Nothing in the game folder is
changed. The file table at the start of an archive is not read; entries are
found by walking the archives' data. You need your own installed copy of the
game: the tool does not download game data and does not build maps without
an installation.

The game is never started, and its anti-cheat, memory and network traffic are
never touched.

## Oodle

The archives are compressed with Oodle (RAD Game Tools / Epic Games), which
has no redistributable build. This tool **does not include, bundle, download
or link to** an Oodle library, and does not look for one: you pass the path of
an `oo2core_9_win64.dll` from software you have installed (`--oodle` or
`HEAT3D_OODLE`); the standalone program also takes it from the game folder you
chose, when it is there. It is used where it is, for decompression on your
machine only, and is never copied. The replays do not need it.

## What it writes

Matches (`.3dheat`) on your machine, for the 3DHeat viewer. Replays you
recorded yourself are yours to keep; for replays a tournament organiser
published, follow their terms when you share anything made from them.

Levels (`.glb`, `.json`) and unpacked resources, on your machine, for your
personal analysis. They hold the game's geometry, which belongs to Ubisoft:
do not share, publish or redistribute them, and do not use them to train AI
models. The repository ignores them (`.gitignore`); no Ubisoft asset, image,
logo or content taken from the game is part of this repository, its
documentation or its releases (the documentation's pictures are drawn, not
taken from the game).

## Facts, not assets

`game.py` and the catalogue files list identifiers (map ids, operator ids,
item ids and their names) gathered as facts about the game, partly from
[r6-dissect](https://github.com/redraskal/r6-dissect) (MIT), credited there,
and from Ubisoft's public operator pages (each operator's weapons and gadgets,
`tools/ubisoft-loadouts.json`). Room names and the bomb-site table
(`sites.json`) are derived from converted matches. The table of map names in
`maps/mapexport.py` names the game's map archives; world ids are read from
your installation's archives. None of them is a copy of game data files.

## How the format was worked out

From the files themselves. r6-dissect (MIT) was studied for the replay header
and event markers; its code is not used. For the map archives no other tool's
code is used.

## Maps

Until 0.8.0 the maps were a separate tool,
[3DHeat-Ext-R6-Maps](https://github.com/Holdi601/3DHeat-Ext-R6-Maps); its code
and these notes are part of this package now.

## Non-commercial

The tool is meant for non-commercial, personal analysis.

## Notice and contact

Nothing from the game is shipped: no game assets, no game code, no DLLs.

Each game reader is its own small project with its own licence file,
releases and issue tracker, so it can be installed, updated, maintained - or
withdrawn on a rights holder's request - on its own, without affecting the
viewer or the other tools.

This project is not affiliated with or endorsed by Ubisoft. Rainbow Six Siege
and related names and trademarks belong to their owners. Rights holders: open an issue at
[github.com/Holdi601/3DHeat-Ext-R6/issues](https://github.com/Holdi601/3DHeat-Ext-R6/issues) -
we respond quickly and remove anything on request.
