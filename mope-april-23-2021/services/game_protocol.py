"""
Gameplay messages of the archived 2025-12-10 client (Phase 5, tasks 29 and 31).

Every layout here was read from the client's own reader code; line numbers refer to the
readable rebuild (working/client-js/20251210042757_arquivo/client.js). See
phase5/README.md for the full derivation.

  S->C 17  world size + camera   (_0x276a1c.handle, L2956)
  S->C 18  "your animal changed" (dispatcher case 18, L3981)  -> sets MY object id
  S->C 6   alive in game         (case 6, L3892)               -> hides the menu
  S->C 4   world update          (_0x7394b3, L4542):
             header  UInt8 n + n x (UInt8 field, data)          (_0x51aed3, L4423)
                     + if alive: BitGroup, UInt8 0, UInt8 0     (_0x2f5263, _0x33daed, _0xa095b)
             UInt16 n x newly-visible object                     (worldUpd_readMsgNewlyVisible, L8276)
             UInt16 n x (UInt32 id + object update)              (worldUpd_readMsgUpdate, L8316)
             UInt16 n x (UInt32 id + UInt8 hasKiller [+ UInt32 killer])   (L8364)
  C->S 5   cursor world position (Int16 x, Int16 y)          (_0x443ad0, L29035)

Encodings: positions are UInt16 world*4, radii UInt32 world*4 on creation and UInt16 world*10
in updates, creation angles UInt8 degrees/2, update angles UInt16 degrees*182.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from services.common import PacketReader, PacketWriter

OP_ALIVE = 6
OP_WORLD_UPDATE = 4
OP_GAME_SIZE = 17
OP_YOUR_ANIMAL = 18
OP_INPUT_POS = 5
OP_RESIZE = 17          # C->S window resize (_0x48481b, L28874): UInt16 w, UInt16 h, UInt16 (S->C 17 is game size)

OTYPE_ANIMAL = 2
OTYPE_PUMPKIN = 131     # setCustomClassForGameObjType(_0x20f7aa, 131), L24964
# Object types that read an extra UInt16 sub-type right after the type (_0x174e3c, L690).
CUSTOM_SUBTYPE_OTYPES = {2, 14, 117, 128}
INNER_RAD_OTYPES = {5, 9, 13}          # base readCustomData_onNewlyVisible (L8267)

# World-update header fields (_0x51aed3, L4423)
HDR_ZOOM = 1        # UInt16 zoom*1000
HDR_CAMERA = 3      # UInt16 x*4, UInt16 y*4
HDR_XP = 11         # UInt32 current xp (bar text + "+xp" popup)
HDR_WATER = 16      # UInt8 water percent (<= 25 shows LOW WATER)
HDR_ABIL_W = 4      # UInt8 bits (L4436): 1 possible, 2 S possible, 3 swap slots, 4 usable, 5 recharging, 6 active
HDR_ABIL_S = 5      # UInt8 bits (L4448): 0 S possible, 1 swap, 2 S active, 3 S usable, 4 S recharging
HDR_ABIL_W_TYPE = 10    # UInt16 W ability type (ability table, EVIDENCE.md)
HDR_ABIL_S_TYPE = 19    # UInt16 S ability type
HDR_HIDING_HOLE = 17    # UInt32 id of the hiding hole I am in (L4492; holes compare it with their id, L25833)
HDR_MY_TEAM = 18        # UInt8 my team (L4493; drawn on the UI animal, L1760)

OP_LEADERBOARD = 8      # S->C (L3919): UInt16 my rank, String my name, UInt32 my score, UInt8 n x (rank, name, score)
OP_PLAYER_COUNT = 10    # S->C (L3943): UInt16 players on server, UInt16 x10 (client answers with a 255 ping)
OP_DEATH = 14           # S->C (L4053): UInt8 reason, UInt32 respawn XP, String coins text, UInt16 rank,
                        #   String killed by, UInt32 seconds alive, UInt16 kills, UInt32 max XP, UInt8 1v1 wins
OP_CHAT = 19            # C->S String (L28842); S->C UInt32 object id + String (L4093)
OP_ABIL_W_KEY = 20      # C->S UInt8 pressed (W / right click)
OP_BOOST_KEY = 21       # C->S UInt8 pressed (space / left click)
OP_ABIL_RECHARGE = 25   # S->C (L4231): UInt8 slot (0 W, 1 S), UInt32 seconds x10
OP_ABIL_S_KEY = 28      # C->S UInt8 pressed (S)
OP_UPGRADE_MENU = 24    # S->C (class _0x44b67f.readUpgradeMenu, L2990): UInt8 isSpectator, UInt8 gameSession,
                        #   UInt8 timeout s, UInt8 upgrade level, UInt8 n x (UInt8 season, UInt8 animal type,
                        #   UInt8 biome, UInt8 species, UInt16 sub-species, UInt8 premium skin, UInt8 skin theme,
                        #   UInt8 isBought, String shop item id or "null"); C->S 24: UInt8 choice index

# Object update property ids (readUpdatedPropertyItem, L8325)
PROP_POS = 1        # UInt16 x*4, UInt16 y*4
PROP_RAD = 2        # UInt16 rad*10
PROP_ANGLE = 3      # UInt16 degrees*182
PROP_HP = 4         # UInt8 percent
PROP_BIOME = 66     # UInt8

ANIMAL_FLAG_BITS = 52   # base (hurt, flying) + 50 animal flags; +1 only when isDevMode (L10594)
BASE_FLAG_BITS = 2
# _0x3447b6.readUpdatedFlags (L10601): after the base pair (hurt, flying) the animal reads these 49
# flags in this order, then flag_eff_electroStun (and flag_hideDevPrint before it in dev mode only).
ANIMAL_FLAGS = [
    "lowWat", "underWater", "usingDiveAbility", "eff_invincible", "usingAbility", "tailBitten", "eff_stunned",
    "iceSliding", "eff_frozen", "eff_onFire", "eff_healing", "eff_poison", "constricted", "webStuck", "stealth",
    "eff_bleeding", "flying", "isGrabbed", "eff_aniInClaws", "eff_stunk", "cold", "inWater", "inLava",
    "canClimbHill", "isClimbingHill", "isDevMode", "eff_slimed", "eff_wobbling", "eff_hot", "eff_sweatPoisoned",
    "eff_shivering", "inHidingHole", "eff_grabbedByFlytrap", "eff_aloeveraHealing", "eff_tossedInAir",
    "eff_isOnSpiderWeb", "fliesLikeDragon", "eff_isInMud", "eff_statue", "eff_isOnTree", "eff_isUnderTree",
    "speared", "eff_dirty", "eff_virusInfection", "eff_wearingMask", "eff_sanitized", "viewing1v1Invite",
    "can1v1", "isInArena", "eff_electroStun"]
# Flags that make the client read extra properties on appear (webStuck, isInArena, isDevMode): never sent.
UNSAFE_APPEAR_FLAGS = {"webStuck", "isInArena", "isDevMode"}


def animal_flags(obj) -> list[bool]:
    """BitGroup for an animal: [hurt, flying(base)] + ANIMAL_FLAGS, from obj.flags (a set of names)."""
    flags = set(getattr(obj, "flags", None) or ()) - UNSAFE_APPEAR_FLAGS
    return [bool(getattr(obj, "hurt", False)), False] + [name in flags for name in ANIMAL_FLAGS]


def bit_group(bools: list[bool]) -> bytes:
    """Client BitGroup (_0x3fa214, L1606): 7 data bits per byte in bits 1..7, bit 0 = 'more follows'.

    Bits the client reads past the end are false, so trailing false values are dropped."""
    bools = list(bools)
    while bools and not bools[-1]:
        bools.pop()
    chunks = [bools[i:i + 7] for i in range(0, len(bools), 7)] or [[]]
    out = bytearray()
    for index, chunk in enumerate(chunks):
        byte = 1 if index < len(chunks) - 1 else 0
        for bit, value in enumerate(chunk):
            if value:
                byte |= 1 << (bit + 1)
        out.append(byte)
    return bytes(out)


def _u16(value: float) -> int:
    return max(0, min(0xFFFF, int(round(value))))


def angle_u8(degrees: float) -> int:
    return int(round((degrees % 360) / 2)) % 180


def angle_u16(degrees: float) -> int:
    return _u16((degrees % 360) * 182)


def facing_degrees(dx: float, dy: float) -> float:
    """Wire angle for an animal moving along (dx, dy): the animal class draws at (deg - 90)."""
    import math
    return (math.degrees(math.atan2(dy, dx)) + 90) % 360


# -- S->C messages --------------------------------------------------------------------

def msg_game_size(width: int, height: int, cam_x: float, cam_y: float, zoom: float) -> bytes:
    return (PacketWriter(OP_GAME_SIZE).u16(width).u16(height).u16(_u16(cam_x * 4)).u16(_u16(cam_y * 4))
            .u16(_u16(zoom * 1000)).bytes())


def msg_your_animal(animal_type: int, my_id: int, species: int = 0, sub_species: int = 0, change_kind: int = 2,
                    value: int = 0, ability_w: int = 0, ability_s: int = 0, dangerous_animals=(),
                    edible_animals=(), third_list=(), edible_objects=()) -> bytes:
    """Dispatcher case 18. change_kind: 0 downgrade text, 1 upgrade text, 2 no text."""
    w = (PacketWriter(OP_YOUR_ANIMAL).u8(animal_type).u8(species).u16(sub_species).u8(change_kind).u8(0)
         .u32(my_id).u32(value).u16(ability_w).u16(ability_s))
    for values in (dangerous_animals, edible_animals, third_list, edible_objects):
        values = list(values)
        w.u8(len(values))
        for value_type in values:
            w.u8(value_type)
    return w.bytes()


def msg_alive() -> bytes:
    return bytes([OP_ALIVE])


OP_MINIMAP = 107


def msg_minimap(game_width: int, game_height: int, season: int = 1, groups: list | None = None) -> bytes:
    """Case 107 -> _0xfe88af.create (L2708): UInt8 season (1|2) + loadMiniMap (L2725).

    The client's HUD dereferences the minimap every frame, so it must exist before playing.
    groups: list of lists of shapes {"type", "biome", "x", "y", "r"} (circles only here)."""
    groups = groups or []
    w = (PacketWriter(OP_MINIMAP).u8(season).u16(1).u16(1).u16(game_width).u16(game_height)
         .u16(game_width).u16(game_height).u16(len(groups)))
    for group in groups:
        w.u16(len(group))
        for shape in group:
            rect = shape.get("rect")
            w.u16(shape["type"]).u16(shape.get("biome", 0)).u8(1 if rect else 0)
            if rect:                                   # L2761: x, y, w, h
                w.u16(_u16(rect[0])).u16(_u16(rect[1])).u16(_u16(rect[2])).u16(_u16(rect[3]))
            else:
                w.u16(_u16(shape["r"])).u16(_u16(shape["x"])).u16(_u16(shape["y"]))
    return w.bytes()


def msg_death(reason: int, respawn_xp: int, coins_text: str, rank: int, killed_by: str, seconds_alive: int,
              kills: int, max_xp: int, wins_1v1: int = 0) -> bytes:
    return (PacketWriter(OP_DEATH).u8(reason).u32(max(0, int(respawn_xp))).string_s2c(coins_text).u16(rank)
            .string_s2c(killed_by).u32(max(0, int(seconds_alive))).u16(kills).u32(max(0, int(max_xp)))
            .u8(wins_1v1).bytes())


def msg_leaderboard(me: tuple[int, str, int], rows: list[tuple[int, str, int]]) -> bytes:
    w = PacketWriter(OP_LEADERBOARD).u16(me[0]).string_s2c(me[1]).u32(max(0, int(me[2]))).u8(len(rows))
    for rank, name, score in rows:
        w.u16(rank).string_s2c(name).u32(max(0, int(score)))
    return w.bytes()


def msg_player_count(players: int, tick_rate: float = 10.0) -> bytes:
    return PacketWriter(OP_PLAYER_COUNT).u16(players).u16(_u16(tick_rate * 10)).bytes()


def msg_chat(object_id: int, text: str) -> bytes:
    return PacketWriter(OP_CHAT).u32(object_id).string_s2c(text).bytes()


def msg_ability_recharge(slot: int, seconds: float) -> bytes:
    return PacketWriter(OP_ABIL_RECHARGE).u8(slot).u32(int(round(seconds * 10))).bytes()


def msg_upgrade_menu(choices: list[dict], timeout: int, level: int, spectator: bool = False,
                     session: int = 0) -> bytes:
    """S->C 24. Every choice is sent as bought with no shop item, so a click is answered at once
    (the client opens the shop for unbought items, L1890)."""
    w = PacketWriter(OP_UPGRADE_MENU).u8(1 if spectator else 0).u8(session).u8(max(0, min(255, timeout)))
    w.u8(level & 0xFF).u8(len(choices))
    for c in choices:
        w.u8(c.get("season", 1)).u8(c["animal"]).u8(c.get("biome", 0)).u8(c.get("species", 0))
        w.u16(c.get("sub_species", 0)).u8(c.get("premium", 0)).u8(c.get("theme", 0)).u8(1)
        w.string_s2c(c.get("item", "null"))
    return w.bytes()


def decode_upgrade_menu(data: bytes) -> dict:
    r = PacketReader(data)
    if r.u8() != OP_UPGRADE_MENU:
        raise ValueError("not message 24")
    out = {"spectator": r.u8() == 1, "session": r.u8(), "timeout": r.u8(), "level": r.u8(), "choices": []}
    for _ in range(r.u8()):
        out["choices"].append({"season": r.u8(), "animal": r.u8(), "biome": r.u8(), "species": r.u8(),
                               "sub_species": r.u16(), "premium": r.u8(), "theme": r.u8(), "bought": r.u8() == 1,
                               "item": r.string_s2c()})
    if r.remaining:
        raise ValueError("trailing bytes in message 24")
    return out


def parse_upgrade_choice(data: bytes) -> int:
    if len(data) < 2 or data[0] != OP_UPGRADE_MENU:
        raise ValueError("not an upgrade choice")
    return data[1]


def parse_chat(data: bytes) -> str:
    reader = PacketReader(data)
    if reader.u8() != OP_CHAT:
        raise ValueError("not a chat packet")
    return reader.string_c2s()


def parse_key(data: bytes) -> bool:
    """C->S 20 / 21 / 28: UInt8 1 pressed, 0 released."""
    return len(data) > 1 and data[1] == 1


def ability_bits(abilities: dict) -> tuple[int, int]:
    w, s = abilities["w"], abilities["s"]
    w_bits = (w["possible"] << 1) | (bool(w.get("s_possible")) << 2) | (w["usable"] << 4) | \
        (w["recharging"] << 5) | (w["active"] << 6)
    s_bits = s["possible"] | (s["active"] << 2) | (s["usable"] << 3) | (s["recharging"] << 4)
    return int(w_bits), int(s_bits)


# -- world update ----------------------------------------------------------------------

# -- appear layouts (Phase 7, task 30A) ------------------------------------------------------
# services/data/object_layouts.json is written by extract_object_layouts.py from the evidence
# ledger; phase7_verify.py proves every layout against the real client.
LAYOUTS_PATH = Path(__file__).resolve().parent / "data" / "object_layouts.json"


@lru_cache(maxsize=1)
def layouts() -> dict:
    try:
        return json.loads(LAYOUTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"objects": {}, "animals": {}}


def object_layout(otype: int, subtype: int = 0) -> list:
    slot = layouts()["objects"].get(str(otype))
    if not slot:
        return []
    if otype in CUSTOM_SUBTYPE_OTYPES and str(subtype) in slot.get("subtypes", {}):
        return slot["subtypes"][str(subtype)]
    return slot.get("default", [])


def replaces_appear(otype: int, subtype: int = 0) -> bool:
    """True when the class reads the whole appear message itself (river current 40, target 14:59)."""
    slot = layouts()["objects"].get(str(otype)) or {}
    replace = slot.get("replace", {})
    if otype in CUSTOM_SUBTYPE_OTYPES and str(subtype) in slot.get("subtypes", {}):
        return bool(replace.get(str(subtype)))
    return bool(replace.get("default"))


def animal_layout(animal_type: int) -> list:
    return layouts()["animals"].get(str(animal_type), [])


def write_fields(w: PacketWriter, layout: list, values: dict) -> None:
    """Write one layout: [op, client property, default(, condition)] per field (op 'Pad' = default zero bytes).
    A field with a condition is only present when that earlier field is non-zero (e.g. the oasis radius)."""
    for field in layout:
        op, name, default = field[:3]
        if len(field) > 3 and not values.get(field[3], next((f[2] for f in layout if f[1] == field[3]), 0)):
            continue
        value = values.get(name, default)
        if op == "UInt8":
            w.u8(int(value) & 0xFF)
        elif op == "UInt16":
            w.u16(int(value) & 0xFFFF)
        elif op == "Int16":
            w.i16(int(value))
        elif op == "UInt32":
            w.u32(int(value) & 0xFFFFFFFF)
        elif op == "String":
            w.string_s2c(str(value or ""))
        elif op == "BitGroup":
            w.buf += bit_group(list(value) if isinstance(value, (list, tuple)) else [])
        elif op == "Pad":
            w.buf += bytes(int(default))
        else:
            raise ValueError(f"unknown layout op {op}")


def read_fields(r: PacketReader, layout: list) -> dict:
    out = {}
    for field in layout:
        op, name, default = field[:3]
        if len(field) > 3 and not out.get(field[3]):
            continue
        if op == "UInt8":
            out[name] = r.u8()
        elif op == "UInt16":
            out[name] = r.u16()
        elif op == "Int16":
            out[name] = r.i16()
        elif op == "UInt32":
            out[name] = r.u32()
        elif op == "String":
            out[name] = r.string_s2c()
        elif op == "BitGroup":
            out[name] = read_bit_group(r)
        elif op == "Pad":
            for _ in range(int(default)):
                r.u8()
    return out


def _fields(obj) -> dict:
    values = dict(getattr(obj, "fields", None) or {})
    if obj.otype == OTYPE_PUMPKIN:
        values.setdefault("this.isRolling", 1 if getattr(obj, "rolling", False) else 0)
        values.setdefault("this.pumpkinType", int(getattr(obj, "pumpkin_type", 0) or 0))
    return values


def encode_new_object(obj) -> bytes:
    """worldUpd_readMsgNewlyVisible (L8276) + the class's readCustomData_onNewlyVisible."""
    w = PacketWriter().u16(obj.otype)
    if obj.otype in CUSTOM_SUBTYPE_OTYPES:
        w.u16(obj.subtype)
    if replaces_appear(obj.otype, obj.subtype):
        values = _fields(obj)
        values.update({"$id": obj.id, "$x4": _u16(obj.x * 4), "$y4": _u16(obj.y * 4), "$rad4": _u16(obj.rad * 4),
                       "$biome": obj.biome})
        write_fields(w, object_layout(obj.otype, obj.subtype), values)
        return w.bytes()
    w.u32(obj.id).u32(int(round(obj.rad * 4))).u16(_u16(obj.x * 4)).u16(_u16(obj.y * 4)).u8(obj.biome)
    season = getattr(obj, "season", 1)
    if obj.otype != OTYPE_ANIMAL:
        w.u8(season).u16(0).u16(0).u16(0)      # mopeSeasonID (L8287), animalType, speciesType, speciesSubType
    gets_angle = obj.otype == OTYPE_ANIMAL or bool(getattr(obj, "gets_angle", False))
    rect = getattr(obj, "rect", None)
    w.buf += bit_group([False, bool(rect), gets_angle, False])   # spawnedBy, isRect, getsAngleUpdate, batchDraw
    if rect:
        w.u16(_u16(rect[0])).u16(_u16(rect[1]))
    else:
        w.u8(angle_u8(obj.angle))
    w.u8(getattr(obj, "spec_type", 0)).u8(getattr(obj, "spec_type2", 0))   # properties 6 and 7
    if obj.otype in INNER_RAD_OTYPES:
        w.u16(_u16(getattr(obj, "inner_rad", obj.rad) * 4))
    if obj.otype == OTYPE_ANIMAL:
        w.string_s2c(obj.nick or "")
        # premium skin, skinThemeID, mopeSeasonID, isVip (L10577): the season picks ./assets/s/<season>/
        w.u16(obj.species).u16(obj.sub_species).u8(0).u8(0).u8(season).u8(0)
        w.buf += bit_group(animal_flags(obj))
        w.u16(0)                               # property 63: wins1v1
        w.u8(getattr(obj, "team", 0))          # property 108: teamID
        write_fields(w, animal_layout(obj.subtype), _fields(obj))
    else:
        write_fields(w, object_layout(obj.otype, obj.subtype), _fields(obj))
    return w.bytes()


def encode_update(obj, props: dict) -> bytes:
    """worldUpd_readMsgUpdate: flags BitGroup + UInt8 n x (UInt16 property, value)."""
    w = PacketWriter()
    if obj.otype == OTYPE_ANIMAL:
        w.buf += bit_group(animal_flags(obj))
    else:
        w.buf += bit_group([bool(getattr(obj, "hurt", False))])
    w.u8(len(props))
    for prop, value in props.items():
        w.u16(prop)
        if prop == PROP_POS:
            w.u16(_u16(value[0] * 4)).u16(_u16(value[1] * 4))
        elif prop == PROP_RAD:
            w.u16(_u16(value * 10))
        elif prop == PROP_ANGLE:
            w.u16(angle_u16(value))
        elif prop in (PROP_HP, PROP_BIOME):
            w.u8(int(value))
        else:
            raise ValueError(f"unsupported property {prop}")
    return w.bytes()


def msg_world_update(camera: tuple[float, float], zoom: float, alive: bool, new_objects: list,
                     updates: list[tuple[object, dict]], removals: list[tuple[int, int | None]],
                     xp: int | None = None, water: int | None = None, abilities: dict | None = None,
                     hiding_hole: int | None = None, team: int | None = None) -> bytes:
    w = PacketWriter(OP_WORLD_UPDATE)
    fields = [(HDR_ZOOM, lambda: w.u16(_u16(zoom * 1000))),
              (HDR_CAMERA, lambda: w.u16(_u16(camera[0] * 4)).u16(_u16(camera[1] * 4)))]
    if xp is not None:
        fields.append((HDR_XP, lambda: w.u32(max(0, int(xp)))))
    if water is not None:
        fields.append((HDR_WATER, lambda: w.u8(max(0, min(100, int(water))))))
    if hiding_hole is not None:
        fields.append((HDR_HIDING_HOLE, lambda: w.u32(hiding_hole)))
    if team is not None:
        fields.append((HDR_MY_TEAM, lambda: w.u8(team)))
    if abilities is not None:
        w_bits, s_bits = ability_bits(abilities)
        fields += [(HDR_ABIL_W_TYPE, lambda: w.u16(abilities["w_type"])),
                   (HDR_ABIL_S_TYPE, lambda: w.u16(abilities["s_type"])),
                   (HDR_ABIL_W, lambda: w.u8(w_bits)), (HDR_ABIL_S, lambda: w.u8(s_bits))]
    w.u8(len(fields))
    for field_id, write in fields:
        w.u8(field_id)
        write()
    if alive:
        w.buf += bit_group([])                 # developer flags (_0x2f5263): none
        w.u8(0).u8(0)                          # no tree list (_0x33daed), no id list (_0xa095b)
    w.u16(len(new_objects))
    for obj in new_objects:
        w.buf += encode_new_object(obj)
    w.u16(len(updates))
    for obj, props in updates:
        w.u32(obj.id)
        w.buf += encode_update(obj, props)
    w.u16(len(removals))
    for object_id, killer in removals:
        w.u32(object_id)
        if killer:
            w.u8(1).u32(killer)
        else:
            w.u8(0)
    return w.bytes()


# -- C->S -------------------------------------------------------------------------------

def parse_resize(data: bytes) -> tuple[int, int, int]:
    reader = PacketReader(data)
    if reader.u8() != OP_RESIZE:
        raise ValueError("not a resize packet")
    return reader.u16(), reader.u16(), reader.u16()


def parse_input_pos(data: bytes) -> tuple[int, int]:
    reader = PacketReader(data)
    if reader.u8() != OP_INPUT_POS:
        raise ValueError("not an input position packet")
    return reader.i16(), reader.i16()


# -- decoders (mirror the client's readers; used by tests, phase5_verify.py and probes) ---

def read_bit_group(reader: PacketReader) -> list[bool]:
    bits: list[bool] = []
    while True:
        byte = reader.u8()
        bits.extend(bool(byte & (1 << (bit + 1))) for bit in range(7))
        if not byte & 1:
            return bits


def decode_your_animal(data: bytes) -> dict:
    r = PacketReader(data)
    if r.u8() != OP_YOUR_ANIMAL:
        raise ValueError("not message 18")
    out = {"animal_type": r.u8(), "species": r.u8(), "sub_species": r.u16(), "change_kind": r.u8()}
    r.u8()
    out.update(my_id=r.u32(), value=r.u32(), ability_w=r.u16(), ability_s=r.u16())
    out["lists"] = [[r.u8() for _ in range(r.u8())] for _ in range(4)]
    return out


def _decode_new_object(r: PacketReader) -> dict:
    obj = {"otype": r.u16()}
    obj["subtype"] = r.u16() if obj["otype"] in CUSTOM_SUBTYPE_OTYPES else 0
    if replaces_appear(obj["otype"], obj["subtype"]):
        fields = read_fields(r, object_layout(obj["otype"], obj["subtype"]))
        obj.update(id=fields.pop("$id"), x=fields.pop("$x4", 0) / 4, y=fields.pop("$y4", 0) / 4,
                   rad=fields.pop("$rad4", 0) / 4, biome=fields.pop("$biome", 0), fields=fields)
        return obj
    obj.update(id=r.u32(), rad=r.u32() / 4, x=r.u16() / 4, y=r.u16() / 4, biome=r.u8())
    if obj["otype"] != OTYPE_ANIMAL:
        obj["season"] = r.u8()
        r.u16(), r.u16(), r.u16()
    bits = read_bit_group(r) + [False] * 4
    if bits[3]:
        r.u16()                                # clientBatchDrawID
    if bits[0]:
        obj["spawned_by"] = r.u32()
    if bits[1]:
        obj["rect"] = (r.u16(), r.u16())
    else:
        obj["angle"] = r.u8() * 2
    obj["spec_type"], obj["spec_type2"] = r.u8(), r.u8()
    if obj["otype"] in INNER_RAD_OTYPES:
        obj["inner_rad"] = r.u16() / 4
    if obj["otype"] == OTYPE_ANIMAL:
        obj["nick"] = r.string_s2c()
        obj["species"], obj["sub_species"] = r.u16(), r.u16()
        r.u8(), r.u8()
        obj["season"] = r.u8()
        r.u8()
        flags = read_bit_group(r) + [False] * ANIMAL_FLAG_BITS
        obj["flags"] = {name for name, on in zip(ANIMAL_FLAGS, flags[2:]) if on}
        obj["wins1v1"], obj["team"] = r.u16(), r.u8()
        obj["fields"] = read_fields(r, animal_layout(obj["subtype"]))
    else:
        obj["fields"] = read_fields(r, object_layout(obj["otype"], obj["subtype"]))
        if obj["otype"] == OTYPE_PUMPKIN:
            obj["rolling"] = obj["fields"].get("this.isRolling") == 1
            obj["pumpkin_type"] = obj["fields"].get("this.pumpkinType")
    return obj


def decode_world_update(data: bytes, alive: bool = True) -> dict:
    """Decode a message 4 built by msg_world_update (only the fields this server sends)."""
    r = PacketReader(data)
    if r.u8() != OP_WORLD_UPDATE:
        raise ValueError("not message 4")
    header = {}
    for _ in range(r.u8()):
        field_id = r.u8()
        if field_id == HDR_ZOOM:
            header["zoom"] = r.u16() / 1000
        elif field_id == HDR_CAMERA:
            header["camera"] = (r.u16() / 4, r.u16() / 4)
        elif field_id == HDR_XP:
            header["xp"] = r.u32()
        elif field_id == HDR_WATER:
            header["water"] = r.u8()
        elif field_id in (HDR_ABIL_W_TYPE, HDR_ABIL_S_TYPE):
            header["w_type" if field_id == HDR_ABIL_W_TYPE else "s_type"] = r.u16()
        elif field_id == HDR_HIDING_HOLE:
            header["hiding_hole"] = r.u32()
        elif field_id == HDR_MY_TEAM:
            header["team"] = r.u8()
        elif field_id in (HDR_ABIL_W, HDR_ABIL_S):
            header["w_bits" if field_id == HDR_ABIL_W else "s_bits"] = r.u8()
        else:
            raise ValueError(f"decoder does not know header field {field_id}")
    if alive:
        read_bit_group(r)
        if r.u8() or r.u8():
            raise ValueError("decoder does not read tree/id lists")
    new_objects = [_decode_new_object(r) for _ in range(r.u16())]
    updates = []
    for _ in range(r.u16()):
        object_id = r.u32()
        flags = read_bit_group(r)
        props = {}
        for _ in range(r.u8()):
            prop = r.u16()
            if prop == PROP_POS:
                props[prop] = (r.u16() / 4, r.u16() / 4)
            elif prop == PROP_RAD:
                props[prop] = r.u16() / 10
            elif prop == PROP_ANGLE:
                props[prop] = r.u16() / 182
            elif prop in (PROP_HP, PROP_BIOME):
                props[prop] = r.u8()
            else:
                raise ValueError(f"decoder does not know property {prop}")
        updates.append({"id": object_id, "hurt": bool(flags and flags[0]), "props": props})
    removals = []
    for _ in range(r.u16()):
        object_id = r.u32()
        removals.append((object_id, r.u32() if r.u8() else None))
    if r.remaining:
        raise ValueError(f"{r.remaining} trailing bytes")
    return {"header": header, "new": new_objects, "updates": updates, "removals": removals}


class ClientView:
    """What a client knows after applying S->C 18 and 4: used by tests and the verifier."""

    def __init__(self):
        self.my_id = None
        self.animal_type = None
        self.next_xp = None
        self.animal_messages: list[dict] = []
        self.objects: dict[int, dict] = {}
        self.header: dict = {}
        self.eaten_by: list[tuple[int, int]] = []
        self.deaths: list[dict] = []
        self.leaderboard: dict | None = None
        self.player_count: int | None = None
        self.chats: list[tuple[int, str]] = []
        self.recharges: list[tuple[int, float]] = []
        self.menus: list[dict] = []

    def feed(self, data: bytes) -> None:
        if not data:
            return
        if data[0] == OP_YOUR_ANIMAL:
            message = decode_your_animal(data)
            self.animal_messages.append(message)
            self.my_id, self.animal_type, self.next_xp = message["my_id"], message["animal_type"], message["value"]
        elif data[0] == OP_DEATH:
            r = PacketReader(data)
            r.u8()
            self.deaths.append({"reason": r.u8(), "respawn_xp": r.u32(), "coins": r.string_s2c(), "rank": r.u16(),
                                "killed_by": r.string_s2c(), "seconds": r.u32(), "kills": r.u16(),
                                "max_xp": r.u32(), "wins": r.u8()})
            self.my_id = None
            self.objects.clear()
        elif data[0] == OP_LEADERBOARD:
            r = PacketReader(data)
            r.u8()
            me = (r.u16(), r.string_s2c(), r.u32())
            self.leaderboard = {"me": me, "rows": [(r.u16(), r.string_s2c(), r.u32()) for _ in range(r.u8())]}
        elif data[0] == OP_PLAYER_COUNT:
            self.player_count = PacketReader(data[1:]).u16()
        elif data[0] == OP_CHAT:
            r = PacketReader(data)
            r.u8()
            self.chats.append((r.u32(), r.string_s2c()))
        elif data[0] == OP_UPGRADE_MENU:
            self.menus.append(decode_upgrade_menu(data))
        elif data[0] == OP_ABIL_RECHARGE:
            r = PacketReader(data)
            r.u8()
            self.recharges.append((r.u8(), r.u32() / 10))
        elif data[0] == OP_WORLD_UPDATE:
            update = decode_world_update(data)
            self.header.update(update["header"])
            for obj in update["new"]:
                self.objects[obj["id"]] = obj
            for item in update["updates"]:
                obj = self.objects.get(item["id"])
                if obj is None:
                    raise ValueError(f"update for unknown object {item['id']}")
                if PROP_POS in item["props"]:
                    obj["x"], obj["y"] = item["props"][PROP_POS]
                if PROP_RAD in item["props"]:
                    obj["rad"] = item["props"][PROP_RAD]
                if PROP_ANGLE in item["props"]:
                    obj["angle"] = item["props"][PROP_ANGLE]
                if PROP_HP in item["props"]:
                    obj["hp"] = item["props"][PROP_HP]
                if PROP_BIOME in item["props"]:
                    obj["biome"] = item["props"][PROP_BIOME]
                obj["hurt"] = item["hurt"]
            for object_id, killer in update["removals"]:
                if self.objects.pop(object_id, None) is None:
                    raise ValueError(f"removal of unknown object {object_id}")
                if killer is not None:
                    self.eaten_by.append((object_id, killer))

    @property
    def me(self) -> dict | None:
        return self.objects.get(self.my_id) if self.my_id is not None else None

    def nearest(self, otype: int) -> dict | None:
        me = self.me
        if me is None:
            return None
        candidates = [o for o in self.objects.values() if o["otype"] == otype]
        return min(candidates, key=lambda o: (o["x"] - me["x"]) ** 2 + (o["y"] - me["y"]) ** 2, default=None)
