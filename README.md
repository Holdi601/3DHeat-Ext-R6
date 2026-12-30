# heat3d-r6

Rainbow Six Siege for the [3DHeat](https://github.com/Holdi601/3DHeat) viewer,
in one program (`heat3d-r6`) with two commands:

- **`heat3d-r6-replay`**: the **Match Replays** (`.rec`, the game's "dissect"
  files, one a round) into the tables the viewer reads: one `.3dheat` per match
  with every player's position tick by tick and the room they are in, their
  operator and loadout, their drones and gadgets, the kill feed with the weapon
  or gadget of each kill, every shot fired and reload, every use of an ability
  and every gadget thrown, placed, picked up or destroyed, every plant and
  defuse attempt (interrupted ones too), the reinforcements, barricades and
  holes made in the level, the marks left on
  the level with who most likely made them, the bomb sites as the match's
  objectives and each round's result.
- **`heat3d-r6-maps`**: reads **your own installation**, for interoperability
  and personal analysis, and builds its maps as 3D levels: floors, stairs and
  walls in the frame the match replays use, so the players' tracks stand on the
  floors, with each breakable object (soft walls, hatches, barricades,
  furniture) as its own part.

Until 0.8.0 the maps were a separate tool,
[3DHeat-Ext-R6-Maps](https://github.com/Holdi601/3DHeat-Ext-R6-Maps). Its
command `heat3d-r6-maps` is part of this program now and works as before: the
levels go to the same folder under the same names, so maps it built stay up to
date, and the game folder chosen in its window is read when this program has
none yet.

Files only: the tool opens replay files and the game folder you name,
read-only. It never starts or touches the game, its memory or its anti-cheat.

Documentation: `docs/` (published as the project's site): before you start,
replays, maps, terms, command reference.

## Notice

- Each game reader is its own small project with its own licence file,
  releases and issue tracker, so it can be installed, updated, maintained - or
  withdrawn on a rights holder's request - on its own, without affecting the
  viewer or the other tools.
- Nothing from the game is shipped: no game assets, no game code, no DLLs.
- Not affiliated with or endorsed by Ubisoft; Rainbow Six Siege and all other
  trademarks belong to their owners.
- The levels and the unpacked cache stay on your machine, for your personal
  analysis. Do not share or redistribute them.
- Meant for non-commercial, personal analysis. Do not use the tool's output
  to train AI models.
- Rights holders: open an issue or get in touch through the GitHub profile; we
  respond within 48 hours and remove on request.

## The standalone program

No Python needed: download `heat3d-r6-<version>-windows-x64.zip` from the
[latest release](https://github.com/Holdi601/3DHeat-Ext-R6/releases/latest), check it against
`SHA256SUMS`, unpack it and start `heat3d-r6.exe`. Its window asks for your game folder
(*Choose folder...*; nothing is searched for) and says what is missing (the game folder, disk space,
and for the maps the Oodle library from that installation). It converts the matches in its
`MatchReplay` folder (or any folder you pick) into `.3dheat` files, lists the maps as new, changed by
a game update, built by an older version or up to date, and builds the ones you pick into the 3DHeat
levels folder. It asks before it updates itself. `heat3d-r6 --help` lists its commands
(`heat3d-r6 heat3d-r6-replay ...` and `heat3d-r6 heat3d-r6-maps ...` run every command below).
The 3DHeat app's Extractors panel can install and update it for you. See
[Before you start](https://holdi601.github.io/3DHeat-Ext-R6/before-you-start.html).

The window walks through four steps (find the game, choose, work, done) in the 3DHeat look, dark or light. On Windows the program opens only its window, with no console window; in a terminal it prints as usual, and `heat3d-r6-cli.cmd` in the same folder makes the terminal wait for it and pass on its exit code.

Replays from the command line: `heat3d-r6 convert <replay>... -o <folder> [--progress-json]` converts them (one JSON line per replay with `--progress-json`), and `heat3d-r6 info <replay> --json` prints what a replay says about its match (map, mode, date, length, players, teams, result, game version), read from its header without converting it. The 3DHeat Library uses both.

Maps from the command line: `heat3d-r6 status --json` reports each map's state (new, changed, outdated, current), `heat3d-r6 extract [--new] [--changed] [--outdated] [--all] [MAP...] [--progress-json]` builds them, and `heat3d-r6 --check --json` says what is found and missing. Each built map is recorded in `<levels>/r6siege/.heat3d-extract.json`.

## Quick start for new users (Python)

You need: Windows, [Python](https://www.python.org/downloads/) 3.10 or later
("Add python.exe to PATH" ticked in its installer), and Match Replays: Siege
keeps your last matches in the `MatchReplay` folder inside its game folder. The tool does not
search for it: you give the game folder. No Git is needed. For the maps also
Rainbow Six Siege installed (the folder holding the game's `.forge` files), a
64-bit `oo2core_9_win64.dll` (Oodle) from software you have installed (the tool
includes none and looks for none: you give its path), and about 10 GB of free
disk space for a cache.

1. Install the tool (one line, in PowerShell or a command prompt):

   ```bash
   python -m pip install https://github.com/Holdi601/3DHeat-Ext-R6/archive/refs/tags/v0.8.0.zip
   ```

2. Convert your recent matches (or name match folders, `.rec` files or zips
   yourself instead of `--game`; `HEAT3D_R6_GAME` can hold the game folder):

   ```bash
   heat3d-r6-replay --game "<your game folder>" -o matches
   ```

   The output is one `.3dheat` per match in the `-o` folder, e.g.
   `matches\r6_Clubhouse_2026-01-02-20-15-00.3dheat` (5 to 20 MB).
3. List the maps of your installation, then build all of them (or name some,
   e.g. `map Clubhouse Bank ...`):

   ```bash
   heat3d-r6-maps map --list --game "<your game folder>"
   heat3d-r6-maps map --all --game "<your game folder>" --out levels --oodle "<path to oo2core_9_win64.dll>"
   ```

   `HEAT3D_OODLE` can hold the Oodle path instead. The output is, per map,
   `levels\r6_<Map>.glb` (the level, 30 to 70 MB) and `levels\r6_<Map>.json`
   (what is in it) in the `--out` folder. The first run unpacks the game's
   archives into `levels\.unpacked` (a few minutes, about 10 GB, resumable;
   `--cache <folder>` puts it elsewhere): delete it when the levels are built.
4. Open them in the [3DHeat viewer](https://github.com/Holdi601/3DHeat#quick-start):
   download the viewer (**Code -> Download ZIP**, unpack) and double-click
   `start.bat`; it offers to install [Node.js](https://nodejs.org/) when it is
   missing and opens Chrome or Edge at `http://127.0.0.1:5273`. There,
   **Source -> Files...**, pick the `.3dheat` (or drop it on the Source panel)
   and click **Load file**. The **Match** tab has the rounds, kills and
   scoreboard. For the real building under it, **Background / level ->
   3D model...** and pick `r6_<Map>.glb` once: the viewer keeps it in its level
   library and from then on offers it for matches on that map.

When a new release is out, the tool says so when it starts and offers to
update itself (`python -m heat3d_ext_r6.update` does the same).

## Use

```
pip install -e .
heat3d-r6-replay <file.rec | match folder | folder of matches | bundle.zip>... -o <out folder>
heat3d-r6-replay --again <converted matches or folders> -o <out folder>   # once more, without the replays
heat3d-r6-replay info <file.rec>        # what one round holds, as JSON
```

A match is the folder of its rounds (`Match-<date>-<id>/Match-...-R01.rec`).
The esports bundles (zips) are read in place. `--loose` keeps the separate
files instead of the `.3dheat` container.

Where replays are: the game writes them to `MatchReplay\` in its game folder,
the last 12 matches. `--game <your game folder>` reads that folder (or name
the replays yourself).

**Load in the viewer:** open the `.3dheat` in 3DHeat (One file... -> Load). With
the map's level built (see Maps below) and loaded once, the viewer puts it
under the match by itself.

## What is read

| Data | Where in the file | Notes |
|---|---|---|
| map, mode, version, teams, score, round number | header strings | `worldid` named by `game.py` |
| players, spawn | each player's record | |
| operator and loadout as the action phase starts | player records and item objects, followed through the preparation phase (`loadout.py`) | primary, secondary, secondary gadget, ability, drone: item ids named by the catalogue |
| positions, x y z in metres, Z up, facing | object stream, every tick (~30-40 a second) | operator body, attackers' drones, gadgets (owner known, type not) |
| kills, deaths, headshots, the weapon or gadget of each kill | kill feed in the event section | with the tick, so at the killer's and victim's positions |
| defuser plant / disable: start, done, interrupted | the defuser timer's runs of packets (`round._attempts`) | at the planter's or defuser's position; an attempt that stops before the timer runs out is `plant_interrupted` / `defuse_interrupted`, with the time it had left. The player is named by the packet in older seasons; in Y11 files it is not, and the player is the one of the side who stood still through the attempt, on the site (`inferred` = 1) |
| room callouts ("2F CCTV Room") | the location field of small per-player objects in the event section (`callouts.py`) | `callout` on every body sample and on the events at a player's position; marks get the callout said most near them |
| reinforcements and barricades | the panel's own object in the object stream and the level's slot it was put on (`damage.py`) | a `reinforce` or `barricade` row as it is in place, at the player who stood at it, with the wall, hatch or opening (`detail`) and its place (`placedX/Y/Z`). Exact against the team's own count in 13 of 14 rounds looked at. 2024 recordings hold only the count: there the row stands where it drops, at the defender who stood still (`inferred`) |
| what broke in the level | the level parts' updates in the object stream (`damage.py`) | the match's `level` member: every hole with its place, size and time, the part of the level it is in (by the level's own id), who made it. Measured on eight rounds: the hits lie on their part (half within 1 cm), and nobody walks through a soft wall or floor that was not hit before |
| gadgets going off | a gadget's object leaves the game in that moment | an `effect_start` row where it lay: smoke, gas, fire, stun, emp, frag, breach |
| round clock (preparation, action) | clock packets | gives every tick its time; pauses squeeze out |
| winner, how, match result | header scores and the events | `won`, `roundEndReason`, `matchWon` on every row |
| site | site packets | on every row of the round |
| bomb sites | the rooms' callouts and where players stood in them (`sites.py`), the table `sites.json` | the match document's `objectives`: each played site's two rooms as floor outlines, the map's other sites from the table, with the rounds and times each was played |
| shots, reloads, ability and gadget uses | the item tree of the snapshot and the event section (`items.py`): each carried item's slot holds its ammunition (rounds in the magazine, in all, reloading), its charges left, and one object per charge of a deployable (carried, out, gone) | `shot` (rounds fired in that tick), `reload`, `ability_use`, `gadget_deploy`, `gadget_destroyed`, `gadget_pickup`, at the user's position; a thrown or placed gadget's object, where one appears as it is used, gives where it came to rest |
| marks on the level (bullet holes and the like) | a tick-indexed section of records (`impacts.py`) | exact position, the level object it sits on, the mark's kind; the shooter where one player faced the mark as it appeared (`byPlayer`, with a confidence) |

**What is not read is kept.** Every piece of a recording (each packet of the
object stream, each block of the other sections) is counted by kind in the
match document (`selfCheck.completeness`: read, partly read, not read, lost)
and kept whole in the `packets` sidecar, which is checked by putting the
recording together again from it. About two thirds of the pieces are not read
yet. The sidecar is nearly as big as the replay (some 45 to 70 MB a match), and it
makes the replay spare: `heat3d-r6-replay --again <converted matches> -o <out>`
converts a match once more with a newer version, without the replay. The online
profile ids are zeros in it. `--no-packets` leaves the sidecar out; the
verdict then says that nobody counted what was lost, and the replay should be
kept.

Every other moving object no player owns (debris and dropped pieces, the
observer's camera, doors' moving parts) goes to the `entities` sidecar with
its id, tick and position. Its positions are read and checked the way the
players' are; what each object is, is not read.

Every position is one the packet says is a position (the first field of a
component that holds one; a rotation or an id is never read as a place), and
one that is a place: inside the map (the bodies' extent, widened) and on the
object's own track (a sample, or a short run of them, that leaves faster than
that kind of thing moves and comes back is dropped, `validate.py`). A placed
gadget that is picked up and put down elsewhere jumps; it never flies.

## Columns

Every row: `time`, `x`, `y`, `z`, `yaw` (degrees from +X, counter-clockwise),
`dirX/Y/Z`, `player`, `team`, `teamName`, `side` (attack/defense), `round`,
`roundTime`, `clock`, `phase` (prep/action/planted/end), `site`, `won` (the
row's side won the round), `roundEndReason` (elimination, defuser disabled,
defuser detonated, elimination after plant, time), `matchWon` (1 won, 0 lost,
0.5 drawn), `teamAlive`, `enemyAlive`, `state_planted`, `event`, `pawn`
(operator/drone/gadget/mark), `callout` (the room, as the game names it;
empty outside named rooms), `track` (each object its own track: the body is
the player's name, a drone or gadget `<player> drone|gadget <round>.<n>` in
the order they appear), `inferred`, `detail`, `entity`.

`mapSide` (int8) and `mapSideFrom` (string): the side of the map the row's
team plays in its round, so that laid over each other the defenders always
have the same number while the team indices (`team` 0/1, -1 none) change
roles from round to round. `mapSide` is 1 for defence and 2 for attack, 0
for a row of no team; `mapSideFrom` is `declared` (taken from the round's
`side`, which the replay states) or `unknown` (`mapSide` 0). `team` stays as
the game numbers it. The rule, the same in every 3DHeat converter:
[map-side.md](https://github.com/Holdi601/3DHeat/blob/main/docs/map-side.md).
The match document's `selfCheck.mapSide` counts the rows per side and names,
per round, which team index is side 1 and side 2.

`inferred` says how sure a worked-out value is, 0 to 1, empty where nothing
was worked out: on attempts and reinforcements the player, on marks the
shooter, on gadget rows the gadget's type.

Drone and gadget rows: `gadgetType`, what the object is. A drone is the
drone (sure). A gadget is named by the type its object was created with
(`inferred` 1.0; 93% of the gadget rows of 19 matches), where
`heat3d-r6-maps gadgets --names` has read the types from your own installation once
([Gadgets](#gadgets)). Without it, or for a type it does not name, it is one of its owner's two deployables (secondary
gadget and ability), told by how it moved: one that flew is the thrown one,
one that stayed the placed one (`inferred` 0.6-0.7); where both are placed
the two names are joined with ` / `.

What each drone and gadget object is, from its own packets (`unitKind`,
`unitType`, `unitOwner`, `unitRemoved`, empty on other rows):

| `unitKind` | `unitType` | what |
|---|---|---|
| `drone` | `drone` | the throwable drone, from the preparation phase on |
| `drone` | `shock-drone`, `yokai`, `rce-ratero`, `kludge-drone`, `ability-drone` | an operator's own drone (Twitch, Echo, Flores, Brava; another operator's) |
| `camera` | `black-eye`, `evil-eye`, `bulletproof-camera`, `argus` | Valkyrie's, Maestro's, the secondary gadget, Zero's |
| `pest` | `pest` | Mozzie's pest |
| `gadget` | the gadget's name in lower case (`frag-grenade`...) | everything else |

`unitOwner` is the player whose object it is (who deployed it), `unitRemoved`
the match second it left the game (destroyed, used up or picked up; empty
while it stayed to the end). Each object's first full update has a field
mask and size of its type's own: the standard drone's is the one most
attackers' drones share in the round, a drone-sized object of another kind
is its owner's own drone or camera. A drone or camera so named also gets
that name as `gadgetType`. Not in the file as read: who controls a drone
after Mozzie's pest takes it over (it keeps its first owner), and health.

How the player stands, on their position rows (columns and their meaning are the
same in every 3DHeat converter:
[stances.md](https://github.com/Holdi601/3DHeat/blob/main/docs/stances.md)):

| column | what |
|---|---|
| `stance` | `stand`, `crouch` or `prone`: the one the player is in or changing to |
| `crouch` | 0 to 1, how far down into the crouch the body is; a change takes about a third of a second |
| `prone` | 0 to 1, how far down onto the ground the body is |
| `lean` | -1 to 1, how far the body leans: -1 to the player's own left, 1 to the right. A lean that is set shows only while the player aims |
| `aiming` | 0 to 1, how far the player is aiming down the sights |

They come from the body's own updates. Where the fields lie changes with the
seasons, so they are looked for in each recording by what they hold, and
checked against each other (the stance byte against the body's height, the
speeds of the three stances). A recording where they are not found has these
columns empty. Checked on recordings of Y9S1, Y10S2 and Y11S1.

What the player plays and carries in the round, on all of their rows:
`operator`, `operatorRole`, `primary`, `primaryClass`, `secondary`,
`secondaryClass`, `gadget`, `gadgetRole`, `ability`, `abilityRole` and
`loadout` (the four joined with `|`, one breakdown factor each).

Kill and death rows: `weapon` (what the kill was made with: the death row
names the killer's weapon, as in the CS2 tables), `weaponClass` (assault
rifle, smg, shotgun, dmr, lmg, handgun, machine pistol, hand cannon, shield,
or gadget / ability), `weaponSlot` (primary, secondary, gadget, ability),
`other` (the victim or killer), `otherOperator`, `headshot`.

Mark rows (`event` = `impact`, `pawn` = `mark`, no player): `surface` (the
level object's id; `entity` holds it too), `markKind` (the mark's type id),
`markClass` (`bullet hole` where a shot was fired within 0.7 s before it, else
`other`), `callout`, and who
most likely made it: `byPlayer`, `byOperator`, `inferred` (the confidence),
and `byItem` / `byItemClass` where that player's kill within 1.5 s names the
weapon. The shooter is the player facing the mark as it appeared (heading
within 2 degrees, or 0.4 m to the side at the mark's distance). Checked on a
pro match: 89% of the marks have such a player, but with the marks' times
moved by 7 s 22% still do, so about one attribution in four is a player who
merely faced that way; two players facing it halve the confidence. Marks
have no direction: their rotation is in the surface object's own frame,
which the file does not place (`impacts.py`).

Attempt rows (`plant_start`, `plant`, `plant_interrupted`, `defuse_start`,
`defuse`, `defuse_interrupted`): `detail` holds the timer as it started and
as it stopped (`{"of": 7.0, "left": 2.05}`). Reinforcement rows (`reinforce`)
and barricade rows (`barricade`): `detail` holds what it is (`what`: wall,
hatch, barricade), the level's slot (`slot`), since when it was being put up
(`from`, match seconds) and the team's reinforcements left (`left`);
`placedX/Y/Z` is where it stands. Effect rows (`effect_start`): `detail` holds
the `effect` and, where the game names one, its `radius` in metres. When a
smoke grenade's cloud ends is not in the recording, so there is no `effect_end`; Smoke's gas, Goyo's
fire and Grim's bees are objects of their own, whose `ability_object_end` is their end.

Ability rows, the same in every 3DHeat converter. `text` is the gadget's or ability's id (its name in lower case
with dashes: `kiba-barrier`), `item` its name:

| `event` | what |
|---|---|
| `ability` | a gadget or ability is used, at the player: beside each `ability_use`, and each `gadget_deploy` but a drone's. `toX/Y/Z` where its object came to rest, `toFrom` `paired` (the object of that type and player that appeared with the use); empty where no object goes with it |
| `cast_start` | a reinforcement or barricade is begun (`text` `reinforce`, `barricade`), at the player; `toX/Y/Z` where it stands, `toFrom` `recorded` |
| `ability_object` | a gadget's object, a row where it appears and each time it moves: `value` its number in the round, x, y, z its place, `inferred` 1.0 by its type, 0.9 by its owner's use. `detail` `{"role": ...}` for what a gadget lets out: `projectile`, `cloud` (gas; Fenrir's a cell each), `fire`, `swarm`, `barrier`, `plate`, `patch`, `charge`, `panel`; `dropped` for a scanner or shield lying where its owner died |
| `ability_object_end` | it left the game, at its last place; `detail` `why` where the owner's item says so |

What a use was aimed at, and whom it affected, is not in the recording.

The container's `level` member (`<match>.level.json`, format
`heat3d-level-changes`): per round a list of `changes` in time order. `fit`:
something put on a slot (`id`, `what`, `slot`, `from`, `t` in place, `p` and
`q` its place and turn, `size` its panel in its own frame, `player`, and for
a barricade `down` once it fell; one the round began with has `standing` and no
slot or player). `hole`: an opening (`t`, `p`, a radius
`r` or a `box` of half extents along `axes`, the level `part` or the `fit` it
is in, `player`, `with` the gadget). Only what opens is listed: a stun
grenade opens nothing, a reinforced panel only a hard breacher's charge. `fall`: a `part`
somebody dropped through, open from `t`, the last hit before: a hatch has fallen.

Use rows (`shot`, `reload`, `ability_use`, `gadget_deploy`,
`gadget_destroyed`, `gadget_pickup`; `items.py`): `item` (the weapon, gadget,
ability or drone, named by the catalogue), `itemClass` (the weapon's class,
else gadget / ability / drone), `count` (rounds fired, or charges used, in
that tick), `left` (rounds left in all after a shot, charges left after an
ability use counted from the charges), `placedX/Y/Z` (where the thrown or
placed object came to rest: its last place) and `detail` `{"object": <its
track>}` where the object is in the stream. A gadget object that appears
(up to about 4 s before, 1 s after) as its owner uses a gadget or ability is
named after it on its own rows (`gadgetType`, `inferred` 0.9); a drone's
`gadget_deploy` is the moment its object appears.

Events: `position`, `drone`, `gadget`, `kill`, `death`, `plant_start`,
`plant`, `plant_interrupted`, `defuse_start`, `defuse`, `defuse_interrupted`,
`reinforce`, `barricade`, `effect_start`, `round_end`, `impact`, `shot`, `reload`, `ability_use`,
`gadget_deploy`, `gadget_destroyed`, `gadget_pickup`, `ability`, `cast_start`, `ability_object`, `ability_object_end`.

## Shots, abilities and gadgets

Each carried item is a small tree of objects in the snapshot and the event
section (`items.py`): the slot, a holder with the item object (its item id),
the ammunition object (rounds in the magazine, rounds in all, reloading) and,
for a deployable, one object per charge whose state is carried, out (placed,
thrown, deployed) or gone (used up, set off, destroyed). The slots hang under
the player's inventory, which hangs under the player's record, so each use is
tied to its player by the file itself. A drop of the rounds in all is that many shots; a
charge going out is a deploy, coming back a pick-up, gone after being out a
destruction. Items without per-charge objects (most abilities) count their
charges left, written only once they change: the first value written is one
use when the item was in hand just before.

Checked on a pro match (8 rounds): 3,652 shots, 343 reloads, 223 ability
charges and 166 deploys (82 of them drones); the per-player gadget deploys
agree with each team's count of that gadget left in 46 of 53 cases; in the
others the team's count also drops when a carrier dies. Shots have no
direction or target here: what a shot hit is not read.

In 9% of the uses that tree hangs under another player's record. Such a use (its item is not in that player's
loadout) is given to the player whose operator's copy of the item appeared within 4.5 seconds, else to the only one
whose ability it is. Likewise the body's type names the operator played, where the picks say otherwise.

## Bomb sites

The match document (`<match>.match.json`) lists the bomb sites as
`objectives`, the way the viewer reads War Thunder's capture zones: per room
`{"type": "bomb_site", "name": "B Church", "site": "B Church, B Arsenal Room",
"shape": "outline", "points": [[x, y, z]...], "position", "radius", "rounds",
"active": [[from, to]...]}` (`active`: the table's seconds of the rounds it was
played). A room's outline is the hull of where players stood while their
callout named it (the outermost 3% dropped), on its floor. A site of the map
that nobody walked into in the match is drawn from `heat3d_ext_r6/sites.json`
as a circle (`shape` `cylinder`, `from` `table`).

`sites.json` is derived from the converted esports matches
(`tools/sites_build.py survey <folder> <survey.jsonl>`, then `build`): per map
version (`worldid`) each site with English callouts, the median of the plants
made there (else of the defenders late in the preparation phase), floor
height and spread. Derived coordinates only, no game asset. 20 map versions,
79 sites; the converted matches it was built from were mostly written by 0.1.0,
which missed Y11 plants, so most sites come from the defenders.

## The catalogue

`heat3d_ext_r6/catalog.json` names the item ids the replays use (205 ids:
weapons, secondary gadgets, abilities, the drone), with each operator's
loadout from Ubisoft's operator pages and weapon classes; `catalog.py` adds
roles (an operator's usual job, a gadget's or ability's purpose: this
project's classification). The ids are named from the replays themselves: an
id is the weapon or gadget that the loadouts of all operators carrying it
share (`tools/catalog_survey.py` lists who carries what over many rounds,
`tools/catalog_build.py` names them). Each id says how sure that is:

- `sure`: one name fits the operators carrying it (181 ids, from 734 rounds
  of 2024-2026 esports replays).
- `by`: named by a further fact, which `by` states (14 ids): the headshot
  share of its kills (a shotgun against a rifle), another operator carrying
  the same id (Flores's T-95 LSW is Ying's too), the operator's other weapon
  being named already, or the id's range (a weapon from the game's launch
  keeps its launch-era id, 1366019xxx, for everyone carrying it; a weapon
  added with an operator gets an id of that season). These facts and their
  reasons are `RESOLVE` in `tools/catalog_build.py`.
- otherwise `candidates`: the names that fit; the table shows them joined
  with ` / `. Still open: Gridlock's two primaries (F90 / M249 SAW: both
  rifles, the headshot share does not tell), two of Jackal's (C7E / ITA12L /
  PDW9) and one of Caveira's (M12 / SPAS-15), each seen in a few rounds; one
  ability id seen in 3 rounds with no carrier named.

A rebuild keeps the names the previous catalogue gave and lists where the
bigger survey's slot vote disagrees (four ids: a breach charge or claymore,
Jäger's ADS or an observation blocker, a bulletproof camera or nitro cell,
Frost's Super 90 or 9mm C1, whose headshot share is 39% of 33 kills).

Loadouts change with seasons; the operator pages are those of 2026-11. Not in
the catalogue: weapon damage, fire rate and magazine size, operator speed and
health (they change with balance patches; no official text source was used,
so none is guessed). No game assets (icons, models, textures) are used or
shipped.

## Not read (yet)

Attachments (the weapon's record holds small numbers, not named ids), health
and damage, the fall of a barricade (every hit on it is read; it counts as
down once it had taken what fells one, 3 blows or 20 bullets, or before
somebody first went through it), holes and the
places of reinforcements in 2024 recordings (their packets carry no ids of
the level's parts), camera use. Online
profile ids are read but kept out of the output on purpose.

Found but not used: each team's count of each secondary gadget left
(`66 6b 18 44`, with the item id under `e5 86 a6 c5`): it also drops when a
carrier dies, so the uses come from each player's own slot instead.

The marks' `surface` ids are the map's own: they keep their value across the
matches of one version of a map (a rework gives the map a new `worldid` and
new ids).

## Seasons

Verified on Y9S1 to Y11S3 replays (2024-2026 esports bundles). The event
markers and their per-season offsets (Y7 to Y10) follow what r6-dissect
documents; the object stream (positions), the loadouts and the marks were
worked out on Y9-Y11 files.

## How the format was worked out

The header strings, the event markers and the operator and map ids follow
[r6-dissect](https://github.com/redraskal/r6-dissect) (MIT), studied and
credited; no code of it is used. The section and block framing, the tick
index shared by all sections, the object packets with their positions, the
owner id in each object's first update, the millisecond round clock, the
player records and item objects, the kill feed's item field and the mark
records were worked out here from the files. See `heat3d_ext_r6/rec.py`,
`round.py`, `loadout.py` and `impacts.py`.

## Maps

```
heat3d-r6-maps map --all --game <your game folder> --out levels --oodle <path to oo2core_9_win64.dll>
heat3d-r6-maps map Clubhouse Bank --game <folder> --out levels --oodle <dll>
heat3d-r6-maps map --list --game <folder>
heat3d-r6-maps check levels/r6_Clubhouse.glb matches/r6_Clubhouse_*.3dheat
```

`--game` is your installation's folder (the one holding the game's `.forge`
files); `HEAT3D_R6_GAME` can hold it instead. Nothing is searched for.
`map` unpacks the map archives (all of them, as maps share models), the mesh
banks and the shared archives into a cache on your machine
(`<out>/.unpacked`, about 10 GB, resumable) and writes per map
`r6_<Map>.glb` and `r6_<Map>.json`. `<out>/map.log` keeps a line per map;
`<out>/MAPS.DONE` marks a finished `--all` run; existing levels are skipped
unless `--force`.

**Load it in the viewer:** Background / level -> 3D model... -> pick
`r6_<Map>.glb` once. The viewer keeps it in its local level library (in the
browser, on this computer) and from then on offers it for matches on that map
version.

The levels name each breakable object by the same level-object id the replay
reader gives a mark's `surface`, and the map version by the same world id.

### The level

- Every placed mesh in the replays' own frame (metres, Z up; the `.glb` holds
  `(x, z, -y)`, the way the viewer draws R6 tables, and carries the mark
  `"frame": "right-handed"`; levels made before 0.19.0 are in mirror image, and
  the viewer turns them as it loads them).
- Parts: `ground:r6 <Map> @<world id>` (surfaces facing up),
  `structure:r6 <Map> @<world id>` (the rest), each breakable object
  `... breakable <level-object id>` (the id a converted match gives a bullet
  mark's `surface`), and the wide untextured ground plates `... plate`.
- The world id is the replays' `worldid`; it changes when a map is reworked.
- Detailed props are replaced by a lighter shape by default (`--detail props`);
  `--detail instanced` writes them exact, once in each of the game's levels of
  detail, every copy an instance the viewer draws at the level its distance
  asks for; `--detail full` melts them in exact. The building and the
  breakables keep their exact geometry.
- The `.json`: the map, its world id and archive, counts, and every breakable
  with its id, bounds and a rough shape (`wall`, `floor`, `object`).
- Textured (since 0.20.0): every surface is drawn with its material's colour
  map, by the mesh's own texture coordinates, repeating where a texture runs
  along a wall. The colour maps are read from the game's texture banks where
  they are installed (the same as the operator models': `--game` and Oodle),
  at most 512 pixels (`--texture-size`), JPEG, or PNG where the alpha cuts the
  surface out (ivy, leaf cards, fences, leaves strewn on a roof, decals at
  half their alpha). Where a
  placed object names its own material in place of its model's (the models'
  "override me" stand-ins), its own is drawn. A two-layer material mixes its
  second layer by its vertices' weights; the game's lighting is not rebuilt. A detailed prop is drawn lighter in the
  game's own coarser level with its texture, else simplified in its main
  material's mean colour (a cut-out prop is never simplified); soft walls'
  and floors' faces, which have no texture coordinates, are projected flat at
  the density their colour map has elsewhere in the level. Beside each level,
  `r6_<Map>.surfaces.glb` holds the materials' normal and metal/roughness maps
  and the large surfaces' colour maps at a finer size, for the viewer's finest
  level detail (`--no-surfaces` leaves it out). `--no-textures` writes the levels untextured, as
  before; the `.json` says how many materials were textured (`textures`).

### Oodle

The game's archives are Oodle-compressed. This tool includes no Oodle library,
links to none and searches for none: pass the path of an `oo2core_9_win64.dll`
from software you have installed (`--oodle`, or `HEAT3D_OODLE`). The standalone
program also takes one from the game folder you chose, when it is there. It is used
where it is and never copied. The replays do not need it. See `LICENSES.md`.

### How the archives are read

`maps/forge.py`, `maps/level.py`: the file table at the start of an archive is
not read. Every entry starts on a 4 KB boundary with a block
(`37 aa fb 57 99 fa 15 10`), so entries are found by walking the data:

```
block    magic, version:u16, compression:u8, flags:u32, chunks:u32,
         (uncompressed:u32, compressed:u32) per chunk,
         then per chunk checksum:u32 and its bytes (stored when both sizes match)
entry    a header block: count:u32, (id:u64, size:u32) per resource;
         then data blocks holding the resources back to back
mesh     int16 x, y, z, s per vertex (position = xyz * s / 32768), u16 triangles
entity   kind, id, kind, a 4x4 world matrix, then components naming the meshes
```

For example, an entry with resources `0x11` (14 bytes) and `0x22` (6 bytes)
is a header block of 28 bytes and a data block of 20.

`unpack` writes the archives' resources as plain files on your machine (for
development); `probe` looks inside them. `check` measures how far the players'
feet are from the floors of a level.

## Operator models

```
heat3d-r6-maps models --cache <out>/.unpacked --out <folder> [--game <folder>] [--oodle <dll>] [OPERATOR...]
```

Reads the archives `map` (or `unpack`) unpacked and writes a 3DHeat model
pack: `model-pack.json` and one `<operator>.glb` per operator (`ash`,
`capitao`, `nokk`, ...; `domain: person`, `kind: operator`). Each glb's
`unit` node holds `lod0`..`lod2`, each with the operator's `body`, `head` and
`headgear`; y up, x forward, z right, metres, standing on y = 0. The look is
the operator's default: the body most of the operator's uniforms use, the head
and headgear most of its headgear records use. The models are in the game's
bind pose, an A-pose (`rig.pose: "apose"`, `armed: false`); `rig.points` are
the joints from the body's own bones (pelvis, spine, neck, head, hips, knees,
ankles, shoulders, elbows, wrists; left is the operator's left, -z). Each
operator is named as the replays name it (`Thorn`, `Nøkk`, ...), from the
replay operator id its ability record holds, so a replay finds its model;
Skopos is written with the body of its shells.

Each model is drawn as the operator wears its first uniform and headgear (the
first the operator's record names): one primitive per material slot, with
texture coordinates and that material's colour map (at most 512 pixels, JPEG;
hair strands PNG, cut out by their alpha: BC2 maps and the BC3 maps of the hair
shaders 3051c028 and 55b93242f6). Glass (shader 3bd13b9e: lenses, visors,
goggles) and materials that name no map at all (films over eyes and lenses) are
see-through (`alphaMode` BLEND, `extras.kind` "glass"). The clothing (the body's and the headgear's
materials, never the head's, the hair's or glass) carries `extras.kind` "paint": what a viewer may wash in a team's
colour. The colour maps are read from the
game's texture banks where they are installed (`--game` or `HEAT3D_R6_GAME`,
read only), which needs Oodle (`--oodle` or `HEAT3D_OODLE`) and Pillow; the
banks' tables are kept in `<cache>/texture-banks.json` for the next run.
Without them the models are written untextured and `model-pack.json` says why
(`textures.why`); `--no-textures` asks for that. The cloth is dyed as the game
dyes it: where a material's dye mask (or, without one, its colour map's alpha)
says, the colour map times twice the dye (0.5 changes nothing).

```
operator   kind 11a20649; its ability record (d0ec9ccc) holds the replays'
           operator id (u64) and, for most, its working name, a string
           `4d ce c9 5f, length:u32, text`
uniform    kind 03590dc3, headgear kind 9095abae: name the operator record
           and, through 7fe5f877 and prefabs (590e73fb), the skinned models
wrapper    kind 7dfeb735: bones `dc 1a 32 f8, name hash:u32, 4x4 matrix`
           (the inverse bind pose), then the mesh
skinned    kind abeb2dfb with header word 10 or 11 non-zero: float32 x, y, z per
mesh       vertex first, then three streams of 4 bytes a vertex, then the
           texture coordinates (two half floats a vertex), then the rest;
           u16 triangles; the levels of detail one after the other, each over
           the same vertices. After the triangles a table, per level and
           material slot nine u32s (_, first vertex, vertices, first cluster,
           clusters, slot, the level's triangles, 0, 0), clusters of 64
           triangles, the last of a submesh padded; header word 19 is the
           number of slots. A mesh with more vertices than u16 reaches gives
           each slot its own vertices (first vertex > 0), its triangles
           counted from there, the level's triangles 0
material   kind 505a2021: its texture stubs; float4 dyes (name hashes
           b89d11a6, da050c32, 5a5f42a7, type byte 0d); a wrapper names its
           mesh's materials by slot right after the mesh
override   in a uniform's prefab: `ac 6c f8 73, model's material:u64, look's
           material:u64`
stub       kind 87ce3d94: its last 8 bytes name its descriptor; the byte 15
           before the end its use (0 colour, 1 normal, 2 masks, 7 dye mask)
descriptor kind 07ca0c90: use:u32, format:u32 (2 and 3 BC1, 4 BC2, 5 BC3,
           6 BC5, 14 BC4); after `77 7d 69 6f`: _, width, height, depth,
           mips; then its data resources' ids
data       kind d7b5c478 in the texture banks (`*textures*.forge`, whose
           header records are 28 bytes, the size's top bits flags): after
           `3d 4b 0c c3`, size:u32 (+4), a u32, the pixels: one mip, or the
           mip chain's tail from some mip down
```

**Movements.** Beside each model stands `<operator>.clips.glb`: the game's own clips on the operators' shared
skeleton at 15 keys a second, and `clips` in the unit names them: `idle`, `walk`, `run`, `sprint`, `crouch`,
`prone`, `death` ... and `cast:<id>` for the operator's gadgets (`castWall:<id>` where the game has another one on a
wall), each with its seconds, whether it loops, `layer` (only the upper body) and `mappedFrom`, the game's own state
and clip. A gadget without a clip of its own is left out; a thrown one takes the throw every operator shares. The
moment of a clip at which a grenade leaves the hand is not read. The records' layout is described in
`heat3d_ext_r6/maps/clips.py`.

The operators share one skeleton: the joints are picked by their bones' name
hashes. A few models (headgear) are stored with y up and are stood up.
The models stay on your machine for your personal analysis.

### Gadgets

```
heat3d-r6-maps gadgets --cache <out>/.unpacked --out <folder> [--pack <operators' pack>] [--names] [--game <folder>] [--oodle <dll>]
```

Writes the gadgets as units of a model pack (`kind: gadget`, the thing as it stands in the world), the icons of
gadgets, abilities and operators, and `gadgets.json`: each item record with its operator, and the layers of each
gadget's explosion (what, amount, inner and outer radius) with the record and byte they were read from. A layer's kind
is named where the game's use of it is clear (`damage`, `flash`); `emp`, `concussion` and `smoke` are inferred from the
gadgets that have them, the rest stay numbers. The radii fit the replays: all 26 Nitro Cell kills in 19
matches lie inside its outer radius. How long a gadget lasts and how many an operator carries
were not found in the archives. `--names` also keeps the table of which record is whose copy of which item in the program's
data folder (`r6-things.json`, or the file `HEAT3D_R6_THINGS` names), where the replay reader finds it. The records'
layout is described in `heat3d_ext_r6/maps/gadgets.py`.

## Watcher

The Watcher (3DHeat-Watcher) can later call this tool for new MatchReplay
files as an optional step; not wired yet.

## What the files are called

Every match is named by what it is: `<Map>/<Map>_<Mode>_<Type>[_<Event>-<Year>][_<TeamA>-vs-<TeamB>]_[<date>-]<id>`, for example
`Clubhouse/Clubhouse_Bomb_Ranked_2026-04-01-203727.3dheat`. Sorted by name, the matches that belong together
stand together, so a group is picked and loaded in one go. `_` stands only between the fields; what a file does not say is
`unknown-mode` or `unknown-type`, never a guess; event and teams are there only when the file names them.

## Licence

MIT. The tool is meant for non-commercial, personal analysis. Replays, game
files, levels and Oodle are not included and never committed; see
`LICENSES.md`.
