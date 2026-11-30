# Phase 7 — full gameplay reconstruction

Phase 5 made the archived 2025-12-10 client playable: you could spawn, eat and grow along a 3-animal chain, but
nothing could hurt you. Phase 7 turns it into a full game loop, with biomes, water, predators, death and
respawn, abilities, a leaderboard and chat. It also proves every object and animal layout against the real
client.

```bash
python localstack.py up                 # or: python localstack.py restart regions web
python phase7_verify.py                 # R1-R3 (layouts) + G1-G7 (a full life in the real client)
python phase7_verify.py --only readers --measure   # also measure byte counts of classes that disagree
python -m unittest discover -s tests    # includes tests/test_layouts.py and tests/test_survival.py
python make_sounds.py                   # (re)write the six replacement sounds
# http://localhost:8080/__local/admin   # region / player status page (this computer only)
```

Set `CHROMIUM_EXECUTABLE=/path/to/chrome` to make the verifiers use a browser Playwright did not install.

**Verification: 10/10 checks** (`working/phase7/verify_report.json`) and 28 offline tests across
`tests/test_layouts.py` and `tests/test_survival.py` (147 in the whole suite). Phase 5 (8/8) and Phase 6 (12/12) still pass.

## What is exact and what is approximation

The same line as in Phase 5 holds. **Exact:** every byte layout, every client-side rule, every text the client
shows, the object types each terrain uses, the animal and ability tables. **Approximation:** every number the
original server decided. That covers the world size and biome layout, the evolution order and XP, radii and
speeds, water drain, damage and regeneration, cooldowns, and which ability each animal gets. All of these live in
`config/local_stack.json` under `gameplay` (`biomes`, `terrain`, `biome_food`, `evolution`, `survival`,
`abilities`, `teams`), each with a `_comment`.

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
- The original server's numbers, as above.
