---
title: Terms and licence
nav_order: 8
---

# Terms and licence

This page says what this tool reads, what it does and does not do, and what
it writes.

## The replays

Match Replays are files the game writes for you to watch your own matches
again; tournament organisers publish theirs for download. The tool reads them
from disk and works out their layout from the files themselves (the header
and event markers follow what [r6-dissect](https://github.com/redraskal/r6-dissect),
MIT, documents; its code is not used).

Nothing from the game is shipped with this tool or its documentation: no
game assets, no game code, no DLLs.

**Not a cheat.** The tool never runs with the game, never reads its memory,
never touches its anti-cheat or its network traffic, and changes nothing in
the game folder. It works on files, after the match.

## What the tool does and does not do

| Does | Does not |
|---|---|
| read replay files, read-only | start, change or patch the game |
| read the `MatchReplay` folder of the game folder you name | read the game's memory, its anti-cheat or its network traffic |
| read that game folder's archives, read-only, for the maps | read the archives' file tables: entries are found by walking the data |
| load an Oodle library whose path you give, where it is | include, link to, download, look for or copy Oodle |
| write matches and levels on your machine | upload, publish or share anything |

## Your matches

Matches made from your own replays are yours. For replays a tournament
organiser published, follow their terms when you share anything made from
them.

## The maps

Building the maps as 3D levels (`heat3d-r6-maps`) reads the files of your own
installation of Rainbow Six Siege, read-only, from the folder you name. The
3DHeat viewer uses the levels to show your match replays on the map, for your
personal analysis.

The levels (`.glb`) and the unpacked cache are made of the game's geometry,
which belongs to Ubisoft. Keep them on your machine for your personal
analysis; do not share, publish, redistribute or sell them, and do not use
them to train AI models. The 3DHeat viewer keeps a loaded level in its local
library, in the browser on this computer; it has no way to upload or share
one.

## Its own project

Each game reader is its own small project with its own licence file,
releases and issue tracker, so it can be installed, updated, maintained - or
withdrawn on a rights holder's request - on its own, without affecting the
viewer or the other tools.

## This tool's licence

MIT (see `LICENSE`). What it reads and what it ships is listed in
[`LICENSES.md`](https://github.com/Holdi601/3DHeat-Ext-R6/blob/main/LICENSES.md).

## Notice and contact

This project is not affiliated with or endorsed by Ubisoft. Rainbow Six Siege
and related names and trademarks belong to their owners. The tool is meant
for non-commercial use. Rights holders: open an issue at
[github.com/Holdi601/3DHeat-Ext-R6/issues](https://github.com/Holdi601/3DHeat-Ext-R6/issues) -
we respond quickly and remove anything on request.
