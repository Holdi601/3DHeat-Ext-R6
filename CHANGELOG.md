# Changelog

## 0.20.0

- **Maps look like the game's.** Walls, floors and props have their pictures and colours, windows are glass, and
  walls that are not there in the game are gone. Extract your maps again to get this.
- **See gadgets and abilities in use.** Who used what, where it flew and landed, and when it was gone. Convert older
  matches again to get it.
- **Barricades, reinforcements and holes are in the match.** You see which wall was opened, where, when and by whom.
- **Operators look and move like in the game.** They stand, crouch, lie and lean as in the replay.
- **Left and right are no longer swapped, and rounds follow each other as played.** In some recordings every later
  round was put a year on. Older matches and maps are turned by 3DHeat itself.
- **Coming from 0.19.0 or older:** updating inside the old program does not work on Windows. Close it, click the
  file that ends in `windows-x64.zip` under **Assets** on this page, unpack it into a new folder and start it from
  there. Your settings stay. You do this only once: after that, updates install themselves. If you use the 3DHeat
  app, it updates its tools for you.

### Details

- Every conversion checks itself: are all people of the replay there, inside the map, moving at a plausible speed,
  for the whole length, with their kills and the winner? The answer, `good` or `incomplete` with the reason, is in the
  table's footer (`heat3d_check`), in the match document (`selfCheck.check`) and on one `HEAT3D_CHECK` line per file
  (https://github.com/Holdi601/3DHeat/blob/main/docs/converters.md#the-verdict).
- Everything a recording holds is counted by kind (`selfCheck.completeness`), and kept whole in the `packets` sidecar
  of the match, checked by putting the recording together again. `--again` converts a match once more from that,
  without the replay; `--no-packets` leaves it out. Online profile ids are blanked in it. The files grow to about the
  size of the replay.
- Standing and crouching are no longer swapped in some rounds: where a recording holds them was at times taken from
  a wrong place, by chance different from one run to the next. The place most of the recording agrees on is taken
  now, and the same replay gives the same result every time.
- Operator models: the crawling movement says how fast it crawls (0.22 m a second), so it is played as fast as the
  operator moves.
- `recorder` in the match document: the player whose own recording this is, by the name in the rows.
- A round's end is no longer put more than a year on, and with it every round after it, by stray bytes at the end of
  some recordings (seen in a 2024 match).
- Round files that cannot be read are listed in the document (`skipped_files`) and make the match incomplete.
- Plaster chips the game's way: a chipped two-layer material (plaster or paint over brick) also writes its chip
  mask as an `extras.layers` entry `{"slot": -1, "role": "mask", "shapes": 1}`. A viewer that reads it lets the
  brick through where the mask is darkest first as a vertex turns from plaster to brick (chips widening), instead of
  fading brick over the whole wall. Readers that do not know the entry skip it (slot -1) and draw as before.

- Gadgets in use as rows: `ability` (each use, with where the thing came to rest), `cast_start` (a reinforcement or
  barricade begun), `ability_object` and `ability_object_end` (every gadget, projectile, gas cloud, fire, swarm and
  barrier: where it is, along its flight, and when it is gone), in the columns every 3DHeat converter uses.
- Gadget objects are named by the type they were created with instead of by how they moved, once
  `heat3d-r6-maps gadgets --names` has read the types from your installation; Smoke's gas, Goyo's fire, Azami's
  barriers, Grim's bees and Ace's plates are told apart from their canisters.
- A use whose item hangs under another player's record goes to the player it belongs to (9% of the uses), the operator
  is the one whose body the player wore, and after a change of operator the ability is the new operator's.
- A use finds its gadget's object in every recording: the time allowed between them is counted in seconds, no longer in
  ticks, of which recordings write 29 to 485 a second. In the fast ones most objects went without their use.
- Operator models move: their vertices hang on the operators' skeleton and `<operator>.clips.glb` holds the game's
  own clips (standing, walking, running, crouching, prone, dying, and using each gadget).
- New command `gadgets`: the gadgets' models, their and the abilities' icons, and the radii and damage of explosions,
  each with the record and byte it was read from.

- Surfaces in the colours the level paints them: an entity's tint record (four colours per material; 0.73 grey
  changes nothing) multiplies the colour map (the first colour; a two-layer material's first layer) and a two-layer
  material's second layer (the third colour). Greyscale plaster, paint and floor markings were grey or white before;
  now e.g. Border's customs walls are blue paint over brick, frames red, floor paint yellow. A tinted material is a
  variant with the material's name, so its surface maps go with it.

- Uncompressed colour maps are read: texture format 0 (RGBA8: a grey ramp shared by 13 materials) and format 7 (one
  channel: light glows, smoke strands, fades; drawn grey and cut out where bright). Before, 17 materials stayed
  untextured with "no data resource is a mip of it"; a format still unknown now says so.

- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.
- Resized colour maps keep their colour where alpha is 0 or low: each channel is resized on its own (Pillow
  weights an RGBA picture's colour by its alpha, which turned masked texels black).
- Plaster and paint laid over brick, concrete or metal (the two-layer wall shader) show the layer under them through
  their chips, by the material's chip mask (texture use 6), baked into the second layer's colour map; a mask white or
  black all over, or mostly dark (the same use also holds scratch, mortar-line and tile masks, which would wipe a
  planked floor's wood out), leaves the layer as it is.
- Colour maps in BC7 (texture format 16: the snow piles on one map, about 750 of them) are read; they were left
  untextured in their mean colour. Their alpha may cut them out, as BC3's may.
- A level mesh with several materials draws each part with the material its placement names in that place: on about
  one in seven such meshes the parts were matched in another order (trees with bark on their leaf cards).
- Roofs and yards on the height-blended shader (16 of the 26 maps) mix their second layer (mud, gravel or plain paint)
  by the vertices' weights, as the two-layer floors do; the edges between their materials no longer show hard. The
  weights are bent by the two layers' height maps, so the higher layer (snow over roof gravel) covers as much as in
  the game where a vertex is between the two.
- Levels are textured: every surface is drawn with its material's colour map from the game's texture banks (read where
  they are installed, as the operator models' are), by the mesh's own texture coordinates, repeating along walls. Ivy,
  leaf cards, fences and leaves strewn on roofs are cut out by their alpha; an alpha that is a blend mask or a height
  is left out. Where a placed object names its own material in place of its model's, its own is drawn (the models'
  "override me" stand-ins no longer show). The game's lighting is not rebuilt. A detailed prop is drawn lighter in the game's own coarser level with its texture, else
  simplified in its main material's mean colour; a cut-out prop (leaves, debris) is never simplified into a solid
  sheet. Decals (cracks, stains, rust and grime streaks, dirt strewn on floors) are cut out at half their alpha
  rather than drawn as their whole rectangle. Soft walls' and floors' faces, which have no texture coordinates, are
  textured too: projected flat along the face at the density their colour map has on the meshes that do have them
  (the median of its texels a metre), or the level's median density for a map used nowhere else (`sheet_uv` and
  `sheet_uv_fallback` in the `.json`); a face whose material has no colour map takes its mean colour. A
  breakable window's pane (a face of its own, like the soft walls') is glass by its material, as a mesh's are: it
  was drawn opaque in its colour map's plain white stand-in. A
  lighter prop's windows stay glass (they were drawn in the glass's mean colour, white).
  `--texture-size` (default 512) and `--no-textures` (untextured, as before). A level file is about twice as large.
- Two-layer materials (concrete with mud, plaster with grime) draw their second layer where their vertices say: each
  vertex's share is written as `_LAYER_WEIGHTS` with the material's two layers in `extras.layers`, which 3DHeat mixes
  per pixel. Single-layer materials are drawn as the game's greyscale maps are, without a tint.
- A second file beside each level, `r6_<Map>.surfaces.glb`, for the viewer's finest level detail only: each
  material's normal map (the game's two-channel BC5 maps, now read, with their z made again) and its metal and
  roughness (the game's mask map: red metal, green gloss), and the colour maps of large surfaces whose texture runs
  over many metres (rock faces, terrain: under 0.1 repeats a metre) at up to 2048 in place of 512. Named as the
  level's materials; the level file itself is unchanged. `--no-surfaces` leaves it out.
- Small props with 36- and 40-byte vertices (float positions) are read right: they were kilometres across and left
  out as too far away, now they stand where they are, textured.
- Glass keeps its own material in a level that has others (it took the first material of the file).
- A check for new maps reads a game's item lists and hashes its big archives again only when the game or the tool changed,
  and no longer holds the PC up while it runs.
- Converted matches go to the 3DHeat library's own folder for the game by default, so they show up in the Library by
  themselves. Matches converted before stay where they are.
- Everything since 0.13.0 is in this version too; the changes of 0.14.0 to 0.19.0 are listed in `CHANGELOG.md`.

## 0.19.0

- The world is the right way round: tables, levels and bomb sites were written in mirror image, so writing on the walls read
  backwards and left and right were exchanged. A table's axes (`flipY`), a level's points (`(x, z, -y)`) and a site's position
  are right now and say so with `"frame": "right-handed"`. A table's columns are the same as before. Needs 3DHeat 0.3.0,
  which knows the mark; it turns what older versions wrote as it loads it, so old and new matches and levels go together
  and nothing has to be converted again. The instanced props of `--detail instanced` (0.18.0) are written in the same frame.
- A pre-release on purpose: 3DHeat 0.2.0 and older only look at the latest full release, and keep the latest full release before it.
- Maps extracted before 0.16.1 are offered for extraction again: since then walls the game never draws are left out,
  openings are open and glass is glass.

## 0.18.0

- `--detail instanced` keeps the game's own props: furniture, trees and clutter are not replaced by a lighter
  shape. Each prop mesh is written once in every level of detail the game has for it, every copy an instance
  (`props:r6 <Map> @<version> <mesh>`, glTF `EXT_mesh_gpu_instancing`, `extras.lods`, `extras.lodDistances`), so the
  3DHeat viewer draws each copy at the level its distance asks for and its Level detail: Full shows the game's finest
  everywhere. The game's files hold no switch distances, so they are estimated by one rule (a level ends where its
  triangles would average under 8 square pixels on a 1080-pixel, 60-degree view; `extras.lodDistanceSource`).
  Mirrored copies get a kind of their own, stretched ones their exact rows (`_ROW0..2`). The building and the
  breakables are written as before. The default stays `--detail props` (simplified props) until the 3DHeat viewer
  draws instanced kinds with the structures' see-through look (the kinds carry `extras.drawAs = "structure"`);
  `--detail full` melts every mesh in exactly.

## 0.17.5

- The clothing is marked: the body's and the headgear's materials carry `extras.kind` "paint", the head's (face,
  skin), the hair's and the glass never. A viewer that washes figures in their team's colour washes the clothing only;
  before, faces were washed too and looked violet.

## 0.17.4

- The flat hair under the strands takes the colour of the part's hair cards. It took the first cut-out of the part,
  which on Thorn and Flores was a grey one (lashes, a strap), so their hair was drawn flat grey.

## 0.17.3

- Every operator is named as the replays name it: by the replay operator id its ability record holds, the working
  name only where there is none. Thorn's ability record has no working name, so Thorn was left out and drawn as a
  box figure in replays.
- Skopos is written. Its body gives each material its own vertices (more than 16-bit triangles reach) and names only
  its bone weights, so it was taken for a static mesh and Skopos left out (a box figure in replays).

## 0.17.2

- Hair drawn as strands: the BC3 colour maps of hair cards are cut out by their alpha like the BC2 ones. Before, the
  alpha was taken as where a dye goes and the card drawn whole, so light specks covered the hair.
- Lenses, visors, goggles and the films over eyes are see-through glass (`alphaMode` BLEND, `extras.kind` "glass").
  Before, those without a colour map were drawn as solid grey sheets over faces.

## 0.17.1

- Operator models in their own colours: `models` reads the colour maps from the game's texture banks where they are
  installed (`--game`, `--oodle`; read only, the banks' tables kept in `<cache>/texture-banks.json`) and draws each
  model as the operator wears its first uniform: one primitive per material slot, texture coordinates, the uniform's
  own materials, the cloth dyed as the game dyes it, hair cut out by its alpha. Before, the models were shapes
  without any colour. Without the banks the models are written as before and `model-pack.json` says why
  (`textures.why`).
- Heads and other parts were written with all their levels of detail on top of each other in `lod0`; the levels now
  come from the mesh's own table.
- The pack stays on your machine like the maps: never share it.

## 0.17.0

- How a player stands is read: `stance` (stand, crouch, prone), `crouch` and `prone` (0 to 1, how far the body is on its
  way), `lean` (-1 the player's own left, 1 right), `aiming` (0 to 1), on every position row. The fields lie elsewhere in every season, so
  they are looked for in each recording by what they hold and left empty where they are not found.

## 0.16.1

- Levels: windows, doors and drone hatches are open once their barricade is gone, and a hole in a soft wall can be
  looked through. Two more things the maps' files hold are left out, by class (`removed` in the level's `.json`):
  - `wall block`: the solid blocks the game builds its walls with and never draws, one in every opening of a wall and
    one inside some soft walls;
  - `dressing on a soft wall`: the panelling, stains and paper laid flat on a soft wall's or floor's face. The match
    says which holes the shots made in the face and none in what is glued on it, so it closed them.
- Window panes and lamp covers are glass: drawn see-through, as parts of the level of their own (`structure:... glass`,
  `glass_triangles` in the level's `.json`). A closed window was a grey wall.

## 0.16.0

- Every match is named by what it is: `<Map>/<Map>_<Mode>_<Type>[_<Event>-<Year>][_<TeamA>-vs-<TeamB>]_[<date>-]<id>`, for example
  `Clubhouse/Clubhouse_Bomb_Ranked_2026-04-01-203727.3dheat`. Sorted by name, the matches that belong together
  stand together, so a group is picked and loaded in one go. `_` stands only between the fields; what a file does not say is
  `unknown-mode` or `unknown-type`, never a guess; event and teams are there only when the file names them.
- Matches converted by 0.15.1 stay up to date in the 3DHeat Library: they hold the same, only their names are older.

## 0.15.1

- A hatch somebody dropped through has fallen: the `level` member says so (`fall`: the part, and the last hit before),
  since the replay tells the shots at a hatch and not its fall. Found for 76 of the 81 hatches used so in 10 matches.

## 0.15.0

- The barricades a round begins with are read: on every window and door to the outside, 14 to 20 a round, with the
  hits on them. They were created before the first tick, where nothing was looked for, so buildings stood open
  and all shots at them were lost. In the `level` member they are `fit`s with `standing`, no slot and no player.
- A barricade is `down` once it has taken what fells one: the 3rd blow, the 20th bullet. Measured on 1,732 barricades
  of 11 matches: 313 of the 314 that somebody later went through had fallen by this count when the first did.
  Before, one that nobody went through stood to the end of the round.
- A hole names the gadget that made it by its kind of damage: Ram's breachers were called stun or smoke grenades
  about 1 time in 9, Flores' charges `Drone`.

## 0.14.3

- Smaller levels: a shape's corners are in the file once, however many ways it is turned, without those only its
  coarser levels of detail use, and with 16-bit indices where they fit. Border: 119 -> 42 MB, Bank: 72 -> 46 MB, the same triangles.

## 0.14.2

- More of what the levels had and the maps have not is left out, by class (`removed` in the level's `.json`):
  - `template`: weapon parts and gadgets the engine lays out round the world's origin in every map, under the same
    ids (145 of them in all 26 maps);
  - `site object`: the bombs and containers of all four sites at once (a round has one site's; the match says which);
  - `volume`: also the light shafts under lamps (cones a room high, Theme Park 15, Skyscraper 2);
  - `engine helper`: also where a breakable object names one (bars 400-500 m long through Oregon and Chalet);
  - `rock in the building`: the faces of the surroundings' rocks that reach into the building (Fortress: 12 rocks up
    to 150 m high). They are hollow and only their backs are inside, which the game never draws.
- Measured with 200,000 steps of players a map, a surface through the body: Fortress 7.8 -> 1.2 %, Oregon 3.7 -> 1.0 %,
  Skyscraper 9.8 -> 2.5 %, Chalet 5.0 -> 1.4 % (0.13.0 -> now). What is left is mostly railings, window frames and
  ledges players climb over.

## 0.14.1

- A breakable object is built once: the game's record names the whole object and every piece it breaks into, and
  all of them were in the level on top of each other (on Bank 7,239 of 28,731 breakable pieces: broken edges
  showing inside tables, doors and panels, faces flickering against their own copies). The pieces are left out
  (`removed`: `fragment`), as are props two entities place in one spot (`placed twice`) and the second copy of a
  face written from both sides. Bank: 6.81 -> 5.73 million triangles, nothing visible less.

## 0.14.0

- The levels are true to the maps. Phantom walls and floors are gone at the source: a mesh's coarser levels of
  detail were drawn over the finest one (flat sheets across doorways, boxes round furniture), and the engine's own
  helper shapes and invisible volumes (one sheet a storey, across stairwells) were built as geometry. Measured on
  Bank with 200,000 steps of players: a surface through the body 37.8 % -> 1.9 %, steps through a wall
  1.53 % -> 0.74 %. The level's `.json` counts what was left out, by class (`removed`).
- New in the levels: the faces of soft walls, soft floors and ceilings and some panes (`sheet`), which hold their
  shape themselves; walls that had only studs are walls now. Detailed props use the game's own lighter shape.
- What happens to the level is read from the replay (`damage.py`), by the level's own ids: which wall or hatch was
  reinforced, which opening barricaded, from when to when and by whom (exact against the team's own count in 13
  of 14 rounds; before, who was guessed and where was not known), and every hole with its place, size and maker.
  In the container as `level` (`<match>.level.json`); `reinforce` rows have the place and the slot, `barricade`
  rows are new. 2024 recordings do not hold it.
- `effect_start` rows: a smoke, gas canister, fire, stun, EMP, frag or breach going off, where it lay. No
  `effect_end`: the recording does not say when a cloud ends.

## 0.13.0

- `heat3d-r6-maps models`: the operators' looks as a 3DHeat model pack (`model-pack.json`, one glb per operator
  with lod0..lod2), read from your own installation: each operator's default body, head and headgear, in the
  game's bind pose (an A-pose), with the rig's joints from the body's own bones. Measured on a 2026 installation:
  76 operators (Skopos left out), all with 16 joints.

## 0.12.0

- Marks on the level say what they are: `markClass` is `bullet hole` where a player fired within 0.7 s before
  the mark appeared, else `other`. Measured on a 2026 match: 98-100 % of the marks of every frequent kind follow
  a shot that closely (the kinds are the materials' bullet holes); `markKind` keeps the game's type id.

## 0.11.0

- Drones, cameras and pests as units: every drone's and gadget's rows say what it is (`unitKind`: drone, camera,
  pest, gadget; `unitType`: drone, shock-drone, yokai, rce-ratero, kludge-drone, black-eye, evil-eye,
  bulletproof-camera, argus, pest, or the gadget's name), whose it is (`unitOwner`) and when it left the game
  (`unitRemoved`, match seconds; empty while it stayed to the end), all from the object's own packets: its first
  full update has a mask and size of its type's own, a `63 73 85 fe` packet removes it.
- The preparation phase's drones were in the table already (`event` drone, `phase` prep); drones with few samples
  (one driven only briefly) were taken for gadgets and are drones now; Twitch's shock drones, Echo's Yokai,
  Flores' RCE-Ratero and Maestro's Evil Eye are named as such (`gadgetType` too), not "Drone" or a grenade.
- A gadget object that the use matching named after an ability its packets do not show (a Black Eye that was
  Valkyrie's impact grenade) is named after its owner's secondary gadget.

## 0.10.0

- Positions are read only where a packet carries one: the first field of a component that holds a position.
  Before, a rotation (a quaternion such as (0.5, -0.5, -0.5)), an object's id ((8.6e-41, 0, 0)) and offsets
  relative to what a gadget hangs on were written as positions too: 3DHeat drew placed gadgets flying to the
  map's corner and back and drones sliding across the map.
- Every position is checked (`validate.py`): inside the map (the bodies' extent, 25 m around, 12 m up and down)
  and on the object's own track (a sample or a short run that leaves faster than the kind of thing moves and
  comes back is dropped). Measured on 2024, 2025 and 2026 matches: jumps over 10 m of gadgets 428 -> 1, drones
  56 -> 2, bodies 38 -> 0; the ones left are gadgets picked up and drones coming back after seconds.
- An object none of whose positions is a place is no longer one of a player's things.
- The `entities` sidecar holds the checked positions of the objects no player owns (debris, the observer's
  camera, doors' moving parts), no longer ids and rotations read as positions.

## 0.9.0

- Every row says which side of the map its team plays in its round (`mapSide` 1 defence / 2 attack,
  `mapSideFrom`): laid over each other the defenders always have the same number while the teams swap roles, the
  same team assignment in Excel, Python or 3DHeat.
- The match document's `selfCheck.mapSide`: rows per side, and per round which team index is side 1 and 2.

## 0.8.1

- A player dies once a round: a death the kill feed says twice (the same line again in the stream, seen 0.8 s
  apart for a gadget death), or as well as the kill that names the killer, is one `death` row now (the kill's).
  A match counted one death too many where this happened.

## 0.8.0

Maps and replays in one program (was 3DHeat-Ext-R6-Maps).

- The maps of your own installation as 3D levels, until now the separate tool 3DHeat-Ext-R6-Maps
  (`heat3d-r6-maps` 0.3.0), are part of this program: one standalone program `heat3d-r6` converts the
  Match Replays and builds the maps. Its window has both; `heat3d-r6 status --json`, `extract`
  (`--new` / `--changed` / `--outdated` / `--all` / `<map>...`, `--progress-json`), `convert` and
  `info` all run through it.
- Both commands keep their names and work as before: `heat3d-r6-replay` and `heat3d-r6-maps` (installed
  by pip, and as `heat3d-r6 heat3d-r6-replay ...` / `heat3d-r6 heat3d-r6-maps ...`).
- Maps built by heat3d-r6-maps stay up to date: the same levels folder (`<levels>/r6siege`), the same file
  names and the same output version. The game folder chosen in heat3d-r6-maps' window is read when this
  program has none yet. Converted matches stay valid (the converter name and output are unchanged).
- The Oodle library and the larger free-space need are asked for only of a folder that holds the map
  archives; a folder with replays only needs neither.
- `plugin.json`: the manifest 3DHeat's plugin manager reads (one program, `heat3d-r6`, for maps and
  replays), packed beside the program with its icon.
- Docs: one site and README for both (before you start, replays, maps, terms, command reference);
  `LICENSES.md` with the maps' notes (Oodle, the game's archives, the levels).
- The shared tool kit (window, command line, updates) synced to the newest version.

## 0.7.0

- Its own icon: the 3DHeat cube with a text badge for its game (letters in 3DHeat's colours), as the
  program, window, taskbar and docs icon.
- A new window: the 3DHeat look in dark and light (follows the system, switchable), the logo and
  icon, sharp at any display scaling. Four steps: find the game (each requirement with its fix),
  choose (maps ticked when there is something to do, filters, search; jobs with their fields
  inline), work (progress, time left, cancel), done (open in 3DHeat, open the output folder, and
  for a failure what went wrong and what to do, copy details, report a problem).
- No console window on Windows: the program is a window program. From a terminal it still prints
  as before; `heat3d-r6-cli.cmd` beside it waits for it in a terminal and passes its exit code.
- The update offer in the same look: Update now / Later / Skip this version, and "Update
  automatically" from the dialog.
- CI draws every page and dialog of the window (on Linux under a virtual display) and checks the
  Windows build is a window program.
- `heat3d-r6 convert <replay>... -o <out> [--progress-json]` and `heat3d-r6 info <replay> --json` (what the
  replay says about its match, read from its header without converting it), the same verbs in every
  3DHeat replay reader; the old command lines work as before.

## 0.6.0

- A standalone program for Windows (no Python needed), built by CI with a `SHA256SUMS` file. Without
  arguments it opens a window: the game folder you choose (nothing is searched for), what is missing, and the
  conversion of its `MatchReplay` folder (or any folder) into `.3dheat` matches.
- `status --json` and `--check --json` for the 3DHeat app's Extractors panel; a replay reader has no maps, so
  `extract` has nothing to do.
- Updates ask first (update now / later / skip this version) unless automatic updates were chosen
  (`--auto-update`, the window's checkbox, or `HEAT3D_AUTO_UPDATE=1`).
- The version is written in the package (`__version__`), so the built program knows it too.
- Docs: no example install paths; you give your own folder.

## 0.5.0

- `layouts <levels folder>`: each map's bomb sites as `<level>.layouts.json` beside the levels the R6 maps tool
  wrote, every site also a stage of its own. Docs: [Replays](docs/replays.md#bomb-sites-on-the-maps).

## 0.4.1

- `info --help` prints its usage instead of trying to open a file named `--help`.
- A zip inside a bundle's zip is read too (some 2025 league bundles hold their match as one): those bundles gave no match before.
- One round the reader cannot follow is skipped with its reason, whatever the error; the match keeps its other rounds. An item tree that cannot be followed costs only that round's use rows (`items.py`), never the round.
- Installs with one pip line from the release zip, no Git needed; a pip install knows its version and updates itself with pip when a newer release is out.
- The version comes from the package's metadata when there is no VERSION file (a pip install).
- README: a quick start for new users.

## 0.4.0

- Shots, reloads, ability and gadget uses (`items.py`): `shot` (rounds fired in that tick, `count`; rounds left in all, `left`), `reload`, `ability_use` (charges used and left), `gadget_deploy` (thrown, placed, a drone going out), `gadget_destroyed`, `gadget_pickup`, each at the player's position with the item (`item`, `itemClass`). They come from each carried item's own objects (ammunition, charges left, one object per charge of a deployable), tied to the player through the inventory under the player's record.
- Where a thrown or placed gadget came to rest: `placedX`, `placedY`, `placedZ` and its track in `detail`; a gadget object that appears as its owner uses a gadget or ability is named after it (`gadgetType`, `inferred` 0.9).
- The match document's players list each player's uses (`uses`).
- The maps as 3D levels moved to their own tool and repository, [3DHeat-Ext-R6-Maps](https://github.com/Holdi601/3DHeat-Ext-R6-Maps) (`heat3d-r6-maps`), with their history; this reader keeps the replays.
- With no replays named, the game's `MatchReplay` folder is found and read.
- World ids of the current map versions (read from the game's map archives).
- The updater lives in this tool's package (`heat3d_ext_r6.update`), checking Holdi601/3DHeat-Ext-R6.
- Docs: a documentation site (`docs/`: before you start, replays, terms, command reference), `LICENSES.md`.

## 0.3.0

- Room callouts (`callouts.py`): `callout` on every body sample, on the events at a player's position and, the one said most nearby, on the marks.
- Plant and defuse attempts from the defuser timer's runs: `plant_start`, `plant`, `plant_interrupted`, `defuse_start`, `defuse`, `defuse_interrupted`, with the timer as it started and stopped in `detail`. Y11 files did not name the player in these packets, so 0.2.0 found no plants there at all (and called those rounds' ends wrong); the player is now the one of the side who stood still through the attempt (`inferred` = 1).
- Reinforcements: a `reinforce` row each time the defending team's count of reinforcements left drops, at the defender who stood still through the next seconds (`inferred` = 1 / the number who did).
- Bomb sites as the match document's `objectives` (`sites.py`): each played site's rooms as floor outlines from where players stood in them, the map's other sites from `sites.json` (derived from the converted esports matches by `tools/sites_build.py`; 20 map versions, 79 sites), with the rounds and times each site was played.
- Marks: who most likely made each one (`byPlayer`, `byOperator`, `inferred` the confidence; `byItem`, `byItemClass` where that player's kill names the weapon), from the player facing the mark as it appeared. Marks no longer carry a direction: the rotation the 0.2.0 docs called the surface's normal is in the surface object's own frame.
- `track` (each body, drone and gadget its own track) and `gadgetType` (a drone; a gadget named from its owner's two deployables by whether it flew or stayed) columns.
- Positions: updates holding the object's own frame (0, 0, height) are no longer read as places (they put players at the map's origin for a tick).
- Catalogue: 205 item ids, 181 sure, 14 named by a stated fact (`RESOLVE` in `tools/catalog_build.py`), 5 weapon ids still open; a rebuild keeps the names the previous catalogue gave.
- Map names for two world ids (Fortress, Villa), told by their sites' callouts.
## 0.2.0

- Operators as picked: the operator and loadout each player has as the action phase starts, followed through the preparation phase (`loadout.py`). Before, an attacker who picked again in the preparation phase kept the operator of the recording's start.
- The catalogue (`catalog.json`, `catalog.py`): 199 item ids named from the replays (weapons, secondary gadgets, abilities, the drone), each operator's loadout (Ubisoft's operator pages), weapon classes, operator, gadget and ability roles; `tools/catalog_survey.py` and `tools/catalog_build.py` rebuild it.
- Columns: `operatorRole`, `primary`, `primaryClass`, `secondary`, `secondaryClass`, `gadget`, `gadgetRole`, `ability`, `abilityRole`, `loadout` on every row of a player; `weapon`, `weaponClass`, `weaponSlot`, `otherOperator` on kill and death rows (the kill feed's item id); `roundEndReason` and `matchWon` on every row.
- Marks on the level (`impacts.py`): bullet holes and the like as `impact` rows with their exact position, the surface's normal, the level object (`surface`) and the mark's kind (`markKind`).
- Solid Snake's operator id; Rauora and Solid Snake counted as attackers.

## 0.1.0

- First reader: header, players, operators, positions of bodies, drones and gadgets, kill feed, defuser, round clock, site, result; `.3dheat` output.
