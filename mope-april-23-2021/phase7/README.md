# Phase 7 — full gameplay reconstruction

Phase 5 made the archived 2025-12-10 client playable: you could spawn, eat and grow along a 3-animal chain, but
nothing could hurt you. Phase 7 turns it into a full game loop, with biomes, water, predators, death and
respawn, abilities, the upgrade menu, a leaderboard and chat, on an original map of our own design. It also
proves every object and animal layout against the real client.

```bash
python localstack.py up                 # or: python localstack.py restart regions web
python phase7_verify.py                 # R1-R4 (layouts) + G1-G10 (a full life and a map tour in the real client)
python phase7_verify.py --only readers --measure   # also measure byte counts of classes that disagree
python -m unittest discover -s tests    # includes tests/test_layouts.py, test_survival.py, test_maps.py
ruby make_map.rb                        # (re)generate config/maps/balanced.json (ruby make_map.rb --help)
python make_sounds.py                   # (re)write the six replacement sounds
python make_object_images.py            # (re)draw every generated object picture
python decode_object_images.py          # which pictures each object needs (run with the stack up)
python decode_upgrade_images.py         # which skins each upgrade-menu animal needs
# http://localhost:8080/__local/admin   # region / player status page (this computer only)
```

Set `CHROMIUM_EXECUTABLE=/path/to/chrome` to make the verifiers use a browser Playwright did not install.

**Verification: 14/14 checks** (`working/phase7/verify_report.json`) and 46 offline tests across
`tests/test_layouts.py`, `tests/test_survival.py` and `tests/test_maps.py` (165 in the whole suite). Phase 5 (8/8)
and Phase 6 (12/12) still pass.

## What is exact and what is approximation

The same line as in Phase 5 holds. **Exact:** every byte layout, every client-side rule, every text the client
shows, the object types each terrain uses, the animal and ability tables. **Approximation:** every number the
original server decided. That covers the world size and biome layout, the evolution order and XP, radii and
speeds, water drain, damage and regeneration, cooldowns, and which ability each animal gets. All of these live in
`config/local_stack.json` under `gameplay` (`map`, `biome_food`, `evolution`, `survival`, `abilities`,
`upgrade_menu`, `teams`, `aim_*`), each with a `_comment`. The map itself is our own design (see Maps).

## Task 30A — every object and animal class (done)

`extract_object_layouts.py` turns the evidence ledger into `services/data/object_layouts.json`. For each of
the 156 object types, every sub-type class, and every one of the 114 animal classes, it gives the exact fields
read after the base appear fields. Each field is `[op, client property, default]`. `game_protocol.encode_new_object`
writes objects from those layouts, and the decoder reads them back the same way.

Where the syntax tree could not follow a reader, the layout is hand-read from the client, or measured. The
measuring mode feeds each class an all-zero tail in the real client and finds the length it consumes. Hand-read
and measured layouts:

| Class | Layout source |
|---|---|
| 40 river current, 14:59 target marker | replace the **whole** appear message (`worldUpd_readMsgNewlyVisible`, L24011 / L27549) |
| 114 / 115 spider webs | `startRad` + `readInfo` (L26189), 12 bytes |
| 128:2 / 128:5 | `readBaseData`: 4 × UInt32 / 1 × UInt32 |
| 129 option button | UInt32 + a JSON string the client parses |
| 130 | two strings, UInt8, BitGroup, then a UInt8 when the fifth bool is false |
| 78, 106, 152, 154 | properties read through `readUpdatedProperty`, measured |
| animals 11, 29, 32, 55, 69, 72 | Croc camouflage, Octopus disguise flag, Yeti transform, Giraffe / Baby Ostrich `mommyID`, Ice Monster crystal count |
| animals 76, 89, 98, 103 (outside the table) | measured |

`phase7_verify.py` patches the served client.js **in the browser only**. The world-update reader records each
packet reader, and `window.__mope()` reports the client's object table. Each class is then delivered on the
client's own game socket, followed by a sentinel object:

- **R1**: all 175 object classes (types and sub-types) parse to the last byte, and the sentinel keeps its id and position.
- **R2**: the same for all 114 animal classes.
- **R3**: one of every object type, and every animal of the table, drawn together for 2 s with no page errors
  (`working/phase7/objects.png`, `animals.png`).

Animal flags are sent by name. `game_protocol.ANIMAL_FLAGS` lists them in the order the client's
`readUpdatedFlags` reads them (L10601). Three flags make the client read extra properties when an animal appears
(`webStuck`, `isInArena`, `isDevMode`), so they are never set.

## Task 30B — survival loop, biomes, abilities, social (done)

| Feature | Messages and client evidence |
|---|---|
| Biomes | rectangle objects with `isRect`: land 1, ocean 12, arctic 16, desert 79 (draw code L7833–8007; biome ids 0 land, 1 ocean, 2 arctic, 3 volcano, 4 desert, L2187). Every object carries its biome; animals get property 66 when they cross into another biome |
| Terrain | lakes 4 (drawn darker in the arctic), hills 15, mud 7, hiding holes 8, berry bushes 27 |
| Minimap | S→C 107 with biome rectangles (by centre, L26972) and circles, in pixels of the client's 250 px map (`_0x50d1b4`) |
| Food | per biome: berries 3 (land), seaweed 35 / starfish 36 / clam 38 (ocean), arctic nut 48 / cloudberry 60 (arctic), carrot 49 / watermelon 50 (desert) |
| Evolution | each tier names an animal per biome; you evolve into the animal of the biome you stand in (Mouse → Rabbit on land, Shrimp → Trout in the ocean, Chipmunk → Arctic Hare in the arctic …). S→C 18 carries the danger and edible lists the client uses for red and edible outlines (L8229, L8237) |
| Water | header 16 drains, faster while boosting and for ocean animals on land. It refills in lakes, in mud, and in the ocean for ocean animals. At ≤ 25 % the client shows LOW WATER; the animal gets the `lowWat` flag. At 0 the animal loses HP |
| HP | property 4 plus the hurt flag on each bite; regeneration |
| Predation | two tiers up eats whole (body removed with the eater as killer); one tier up bites for damage. Hiding holes protect the small tiers (`inHidingHole` flag, header 17 = the hole's id) |
| Death | S→C 14: reason (1 eaten, 2 tail-bite, 4 thirst, 0 health), respawn XP, rank, killed by, seconds alive, kills, max XP. The client's own end screen shows them |
| Respawn | Continue → Play spawns again with 25 % of the XP (the tier that XP reaches) |
| Boost | C→S 21 (space / left click) while held: faster, costs water |
| W ability | C→S 20. Header 10 = ability type, header 4 = possible / usable / recharging / active bits (L4436), S→C 25 = recharge time. The `usingAbility` flag is set while it runs. Effects by type: dash, strike, stun, hide, dive |
| S ability | C→S 28. Ocean animals get type 101 Dive (header 19 and 5): invisible and safe underwater |
| Leaderboard | S→C 8 every second (L3919): my rank, name and score, then the top 10 |
| Player count | S→C 10 every 5 s, shown as "N players on server" |
| Chat | C→S 19 → S→C 19 (object id + text) to every client that has the speaker on screen; one message a second, 80 characters. The client lets **only logged-in players** chat: the message that would allow guests (`MOPE_SETTINGS_INFO`, L4391) is never called in this build |
| Teams | `gameplay.teams = n` deals players into n teams that cannot bite or eat each other. Property 108 and header 18 carry the team. The client only colours teams in its Team game mode (mode 3), whose room protocol is not reconstructed |

### The real-client checks (`phase7_game.py`)

The gameplay checks run their own region server in-process, with the stack's gameplay settings on a smaller
map, and redirect the browser's region sockets to it. The verifier can then arrange scenes (a predator next to
the player, the player in a lake) through the world object. Every result is judged from what the archived
client receives and shows.

| Check | What it proves |
|---|---|
| G1 | the minimap arrives; land, ocean and arctic terrain are in the client's object table; no page errors (`biomes.png`) |
| G2 | eating evolves the animal; S→C 18 carries the W type and the danger / edible lists |
| G3 | water falls to LOW WATER (`lowWat`) and refills in a lake |
| G4 | W fires: S→C 25, header 4 active + recharging, `usingAbility` on the animal |
| G5 | `leaderboardData` in the client lists both players; the player count arrives; chat works both ways (signed in) |
| G6 | a top-tier bot eats the player: S→C 14 and the end screen with "Killed by: Chatty" (`death.png`) |
| G7 | Continue + Play respawns with the promised XP; no page errors; every frame decoded |
| G8 | the animal faces the cursor within 1.5° and holds still with the cursor on its body |
| G9 | S→C 24 opens the client's "Choose an upgrade" screen; key 2 picks the second animal (`upgrade_menu.png`) |
| G10 | map tour: all 16 terrain kinds of the configured map reach the client and draw (`map_<kind>.png`) |

R4 (reader checks) feeds every object of the configured map, with the field values the world really sends, to
the client. Defaults alone hid a bug: the oasis reads an extra radius field when `isOasisWater` is 1 (L20427),
and one wrong object shifts every later byte of the frame. Layout fields can therefore carry a condition.

## Cursor alignment

The client eases its camera and every object over 0.175 s (`_0x3d12fe`, `_0x3ffebd`) and turns the cursor into a
world point measured from the **drawn** animal (`_0x3f2406`, sent as C→S 5 every 10 ms while it changes). The
server's animal is up to 0.175 s ahead of that, so near the cursor it used to steer the wrong way (up to 9°) and
crawl after a cursor resting on it (6–19 units in 0.5 s). The world now replays the client's easing per player
(`DrawnModel`), steers by the on-screen offset from the real position, and holds still when the cursor is on the
animal's body (`aim_dead_zone`, half the radius). Measured in the client: under 1° facing error, zero drift. The
remaining ±1–2° very close to the animal is the protocol's resolution: the cursor is sent in whole world units.
`aim_latency_s` shifts the replay back by a round trip for a remote backend.

## Upgrade menu (S→C 24 / C→S 24)

Decoded from `readUpgradeMenu` (class `_0x44b67f`, L2990): spectator flag, session, timeout (s), upgrade level,
then per choice season, animal type, biome, species, sub-species (UInt16), premium skin, skin theme, bought flag
and a shop item id. Reaching a tier opens the client's own "Choose an upgrade" screen with that tier's animal in
each biome (Mole / Squid / Seal …). A click or the hotkey (1, 2, 3 …) comes back as C→S 24 + index. The client
only counts down ("auto in Ns") and never answers a timeout itself, so the server picks the animal of the biome
the player stands in. Choices go out as bought with item `null`, or the client would open the shop instead.
`gameplay.upgrade_menu` sets the timeout or turns the menu off.

## Maps

`gameplay.map` names a map file; `make_map.rb` (Ruby) writes them. The layout is our own. The live game's
map is not in any archive (it travels over the game socket, which web archives do not record), and we do not
copy it. A map file lists biome rectangles, circular biome areas (the volcano) and objects. The same seed and
settings always give the same file, so it can be generated, hand-edited and committed.

`config/maps/balanced.json` (seed 2021, 6400 × 4800, 187 objects):

- **Biomes and water:** ocean bands west and east with beaches, arctic across the top, desert across the bottom,
  land in the middle around a volcano. Two rivers: one flowing south from the arctic, one east into the sea.
- **Land:** lakes, hills, mud, hiding holes, berry bushes, banana and pear trees, beehives by the trees, and
  spider webs.
- **Arctic:** lakes, ice, hiding holes, igloos, two arctic volcanoes and snowball piles.
- **Volcano:** lava pools and fires around it.
- **Desert** (the archived client's desert objects): oases, dunes, sinking sand, caves, anthills, coconut palms,
  Venus flytraps, hills and holes.

| Kind | Object | Behaviour |
|---|---|---|
| river | 40, whole-message layout, specType = flow | carries animals along (`river_push`), water |
| lava | 44 | burns (`eff_onFire`, `inLava`); death reason 13, "You died from burning!" |
| ice | 17 | `iceSliding`, faster (`ice_speed`) |
| oasis | 100 with `isOasisWater` + radius | water in the desert |
| tree | 101 (`foodType` picks banana / coco / default pictures) | drops its fruit every few seconds, up to 3 |
| cave | 140 | desert hiding spot for bigger tiers (`cave_max_tier`); header 17 makes the client draw it see-through |
| sand | 11 | sinking sand: slower (`sand_speed`) |
| anthill | 98 | XP when touched, every 6 s (`anthill_xp`) |
| igloo | 138 | arctic hiding spot like a cave (header 17) |
| fire | 18 | burns like lava, more gently (`fire_damage_per_s`) |
| web | 57 | sticky: slower (`web_speed`, `eff_isOnSpiderWeb`) |
| flytrap | 87 | snaps small tiers (`flytrap_max_tier`): held 1.5 s (`eff_grabbedByFlytrap`), then free for 4 s |
| snowball | 19 | scenery |
| beehive | 68 | drops honeycomb (69), up to 2 |
| arcticano, dune, volcano, beach | 42, 99, 47, 33 | scenery and biome |
| lake, hill, mud, hole, bush | 4, 15, 7, 8, 27 | as before |

### Food in every biome

`gameplay.biome_food` lists the object types each biome grows; listing a type twice makes it twice as common.
All of them are types the archived client draws as food:

| Biome | Food (object types) |
|---|---|
| land | berries 3, green plants 6 and 25, seeds 22 and 24, raspberries 31; bananas 29 and pears 32 from trees |
| ocean | seaweed 35, starfish 36, kelp 37, clams 38, conches 39 |
| arctic | arctic nuts 48, cloudberries 60 |
| desert | carrots 49, watermelons 50, watermelon slices 51, cactus pears 93; coconuts 30 from palms |
| volcano | seeds 22 and 24, chillies 75 |

`gameplay.special_food` adds food that belongs to a place:

- **Lilypads (23)** float on every lake.
- **Honeycomb (69)** lies by every beehive.
- **Eggs (63)** turn up on land. About one in ten is a golden egg (specType 1), worth four times the XP.
- **Healing stones (46)** turn up on land, in the ocean and in the arctic. The client draws each biome's version
  (`img/healingStone[_ocean|_arctic]`), and eating one restores 30 % health.

All of them are kept topped up.

## Upgrade-menu pictures (decoded)

Each upgrade choice is drawn as a real animal of that type (`drawnAniObj`, class `_0x1db906` L1713), using the
class's own skin path (`getUpgradeImagePath` L9736, `getSkinName`, `getSkinImagePath` L10714). Many classes override
`getSkinName`, so `decode_upgrade_images.py` asks the real client instead of re-deriving them. It opens the menu
once per animal of the table and records every skin picture the page requests, with the gateway's answer.
Results are in [`UPGRADE_IMAGES.md`](UPGRADE_IMAGES.md) and `data/upgrade_images.json`.

The 73 animals request 123 skin pictures:

- Most animals need one: `skins/<biome>/<animal>/<species>/<animal>.png`, with an extra `<sub>/` level for some
  (bear, croc, dragon, trout).
- Some draw parts: squid cape, shark and stingray tails, stingray wings, swordfish, and 38 phoenix frames.
- Only the mouse's picture is archived. For every other animal the client falls back to its built-in look: a
  circle in the animal's own colour (`aniCol`) with eyes, as in `upgrade_menu.png`.
- Pictures dropped at those exact paths in the snapshot (or in `custom_assets/generated/`) are picked up with no
  code change.

## Object pictures (decoded)

`decode_object_images.py` does for objects what the upgrade decode does for animals. It places one of every
object type and registered sub-type (175) next to the player in the real client, in each of the five biomes,
and records every picture the page requests, skipping animal skins. Pictures load asynchronously and only
once per page, so each run sees a subset. The script keeps the union of all runs, rechecks every path against
the gateway, and credits `gameobj/<n>/` pictures to object n. Results are in
[`OBJECT_IMAGES.md`](OBJECT_IMAGES.md) and `data/object_images.json`. With the generated pictures in place, every
recorded path is served.

## Generated pictures

Many objects draw only from image files that no archive holds (images/data/coverage.json lists them as
`"archived": false`). Without the files they are invisible in normal graphics: the biome food (seaweed, starfish,
clam, arctic nut, cloudberry, carrot, watermelon …), fruit trees, anthills and caves. `make_object_images.py`
draws simple original stand-ins with Pillow (flat shapes, nothing taken from the game) at the exact paths the
client requests. That covers `img/<food>.png`, the `_e` "edible" versions with a bright ring,
`gameobj/101/<tree>/trunk.png` + canopies, `img/desert/anthill/anthill.png`,
`gameobj/140/<biome>/cave_top.png` / `cave_bottom.png`, the igloo `gameobj/138/138.png`, eggs and golden eggs,
and the three healing stones.

Everything the object decode found missing is drawn in the same flat style: soft dark outline, one
highlight, and an edible ring for `_e` versions. That covers fire frames (`gameobj/18/0/0-4`), object 70's
frames, the remains wisp (74), the chilli (75), stones (78), the crate (84), the cactus pear (93), the arctic
volcano top, the Venus flytrap's base, stem and jaws, the disaster icons (cold wave, dust wave, heat wave,
tsunami), the quill, snowball, target, spider web and sleigh. Any other decoded path without a specific drawing
gets the shared-style token, with a colour derived from its path (`token`). Animal skins are not drawn: those are
the game's characters. They go into `custom_assets/generated/`, served after the
archive like the sounds.

## World-update header fields

Fields used by the server now: 1 zoom, 3 camera, 4 / 5 ability bits, 10 / 19 ability types, 11 XP, 16 water,
17 hiding hole, 18 my team. The others, from the reader at L4423 and the places their variables are used:

| Field | Data | Meaning (client evidence) |
|---|---|---|
| 2 | UInt32 / 100 × 2 | two camera / scale values, default 400 and 0 (no client use found outside the reader) |
| 6 | UInt8 bits | 1v1: show invite button, spectating, can invite, can be invited, button disabled (L4459, L5537) |
| 7 | UInt32 | id of the object being spectated |
| 8 | UInt8 bool | draw the spectated object's canvas highlight (L17013) |
| 9 | UInt16 / 10 | 1v1 invite cooldown in seconds (L5560) |
| 12 | UInt8 | percent of a second bar, eased into its display value (L5059) |
| 13 | UInt32 | coin timer of a game room ("N COINS", L5078) |
| 14 | String | game-room state text (`PAUSED`, `BEGIN…`) |
| 15 | UInt8 | which bar is shown under XP: 2 = lava colour (L5143) |
| 20 | UInt8 bits | four flags read and not used |
| 21 | UInt8 bool | draw-visibility override (L7159) |

## Sounds

The client plays six sounds no archive captured: `audio/bite.mp3`, `bloop.mp3`, `click.mp3`, `nom.mp3`, `tap.mp3`
and the music loop `music_game.mp3`. `make_sounds.py` synthesizes original stand-ins (tones and noise bursts made
with numpy, nothing taken from the game) and encodes them with ffmpeg into `custom_assets/generated/audio/`. The
gateway serves that folder as its last asset fallback (`web.asset_fallbacks`), so archived files always win. With
them in place, the client's "no supported source" errors are gone.

## Admin page

`http://localhost:8080/__local/admin` shows every region with its status, connected and playing counts,
heartbeat age, and top 5 players (name, animal, XP), refreshed every 3 s. Regions send `alive` and a top-10 list
in their heartbeats; the master keeps a sanitised copy (`sanitize_top`). The gateway answers only loopback
clients. The hosted edge never forwards `/__local` paths, so a public backend does not expose it.

## Not reconstructed

- Emotes: the 2025-12-10 client has no emote code.
- Team, 1v1 and other game-room modes (game modes 2–5): their room messages (`MSG_GAMEROOM_PROPERTY_UPDATE`,
  pie leaderboard, apocalypse events) are not reconstructed. Free-for-all only.
- Ability effects beyond the five kinds above. Each animal's original power (kicks that knock back, croc drag,
  octopus disguise visuals, …) would need behaviour the client only hints at.
- Objects whose role the client does not reveal, or that belong to modes and abilities not reconstructed, are
  drawable but not placed on the map: team stones (78), the remains wisp (74), the crate (84), object 70, foods
  82, 89–92 and 95–97, ability effects (14:…), disasters, quills, the target marker and the sleigh.
- The original server's numbers, as above.
