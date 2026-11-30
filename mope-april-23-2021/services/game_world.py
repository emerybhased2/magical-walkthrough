"""
Authoritative gameplay simulation for one region (Phase 5 task 30, Phase 7 tasks 30A/30B and on).

What is simulated:
  * spawning on Play as the first animal of the evolution chain, movement toward the cursor (C->S 5)
  * biomes (land 0, ocean 1, arctic 2, volcano 3, desert 4) as rectangle terrain objects, plus lakes,
    hills, mud, hiding holes and berry bushes; every object carries the biome it lies in
  * food per biome; eaten food is removed with the eater as "killer" and respawns
  * XP and evolution: each tier names an animal per biome, and you evolve into the animal of the
    biome you stand in (S->C 18 with upgrade text, danger and edible lists)
  * water (header field 16): drains over time and faster while boosting, refills in lakes and in
    the ocean for ocean animals; at 0 the animal loses HP and dies of thirst
  * HP (object property 4) with the hurt flag; regeneration; predation: an animal eats another
    eat_tier_gap tiers below it whole, and bites one bite_tier_gap below it for damage
  * death: S->C 14 with the client's own death reasons and end-screen stats, the body is removed
    with the killer as "killer"; Play again respawns with part of the XP
  * hiding holes protect small animals; mud slows; hills are drawn above everything
  * boost (C->S 21), W ability (C->S 20) and S ability (C->S 28): header fields 4, 5, 10 and 19,
    recharge timers (S->C 25) and the usingAbility / underWater flags
  * leaderboard (S->C 8), player count (S->C 10) and chat (C->S 19 -> S->C 19)

Every number the original server decided (speeds, XP, drain rates, damage, cooldowns, which
ability each animal has) is configuration in config/local_stack.json -> gameplay, marked there as
an approximation: no archive holds the original server (phase5/README.md, phase7/README.md).
"""

from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass, field

from services import common, game_protocol as gp

BIOMES = {"land": 0, "ocean": 1, "arctic": 2, "volcano": 3, "desert": 4}
BIOME_TERRAIN = {"land": 1, "ocean": 12, "arctic": 16, "desert": 79}   # rectangle object types (draw code L7833-8007)
OT_LAKE, OT_HILL, OT_MUD, OT_HOLE, OT_BUSH = 4, 15, 7, 8, 27
OT_ICE, OT_BEACH, OT_RIVER, OT_LAVA, OT_VOLCANO, OT_OASIS, OT_TREE = 17, 33, 40, 44, 47, 100, 101
# desert objects of the archived client: sand patches 11 (L8019), anthill 98 (L7431), dune 99 (class
# _0x3865d9, L20387), cave 140 (class _0x2dcb47, L25881; header 17 shows the one you are in)
OT_SAND, OT_ANTHILL, OT_DUNE, OT_CAVE = 11, 98, 99, 140
# arctic: arctic volcano 42 (draw code L7891), igloo 138 (class _0x32fdd9, L25830, hiding spot like caves);
# land: beehive 68 (L7419) dropping honeycomb 69; special food: lilypad 23 (lakes), healing stone 46
# (img/healingStone[_ocean|_arctic], L7472), egg 63 (specType 1 = golden egg, L7414)
OT_ARCTICANO, OT_IGLOO, OT_BEEHIVE = 42, 138, 68
# decoded props (decode_object_images.py): fire 18, snowball 19, spider web 57, Venus flytrap 87
OT_FIRE, OT_SNOWBALL, OT_WEB, OT_FLYTRAP = 18, 19, 57, 87
OT_LILYPAD, OT_HEALING_STONE, OT_EGG, OT_HONEYCOMB = 23, 46, 63, 69
# map file kinds -> the client object types that draw them (draw code L7221-8007, classes 40/100/101)
KIND_OTYPE = {"lake": OT_LAKE, "hill": OT_HILL, "mud": OT_MUD, "hole": OT_HOLE, "bush": OT_BUSH, "ice": OT_ICE,
              "beach": OT_BEACH, "river": OT_RIVER, "lava": OT_LAVA, "volcano": OT_VOLCANO, "oasis": OT_OASIS,
              "tree": OT_TREE, "sand": OT_SAND, "anthill": OT_ANTHILL, "dune": OT_DUNE, "cave": OT_CAVE,
              "arcticano": OT_ARCTICANO, "igloo": OT_IGLOO, "beehive": OT_BEEHIVE, "fire": OT_FIRE,
              "snowball": OT_SNOWBALL, "web": OT_WEB, "flytrap": OT_FLYTRAP}
# river current 40: specType picks the flow (L24016: 1 -> speedX -1, 3 -> speedY -1, 2/3 vertical)
RIVER_FLOW = {"right": (0, (1, 0)), "left": (1, (-1, 0)), "down": (2, (0, 1)), "up": (3, (0, -1))}
DEATH_BURNING = 13

# Death reasons the client has texts for (S->C 14, L4053)
DEATH_EATEN, DEATH_TAILBITE, DEATH_THIRST, DEATH_HEALTH = 1, 2, 4, 0


@dataclass
class Entity:
    id: int
    otype: int
    x: float
    y: float
    rad: float
    subtype: int = 0
    angle: float = 0.0
    biome: int = 0
    nick: str = ""
    species: int = 0
    sub_species: int = 0
    hurt: bool = False
    season: int = 1            # mopeSeasonID: the client loads this object's images from ./assets/s/<season>/
    pumpkin_type: int | None = None   # pumpkins (object type 131): image folder img/pumpkin/<type>/
    rolling: bool = False             # the client cycles frames 0-4 while rolling
    rect: tuple | None = None         # (w, h) for rectangle objects (biomes)
    fields: dict = field(default_factory=dict)   # class-specific appear fields (object_layouts.json)
    flags: set = field(default_factory=set)      # animal flags by name (game_protocol.ANIMAL_FLAGS)
    hp: int = 100                     # percent, sent as property 4
    xp_value: int = 0                 # XP for eating this food


@dataclass
class Player:
    entity: Entity
    conn_key: object
    animal_type: int
    target: tuple[float, float]
    speed: float
    xp: int = 0
    eaten: int = 0
    tier: int = 0
    announce_animal: bool = True     # send S->C 18 before the next world update
    change_kind: int = 1
    hp: float = 100.0
    water: float = 100.0
    kills: int = 0
    max_xp: int = 0
    spawned_at: float = 0.0
    boosting: bool = False
    hurt_until: float = 0.0
    bite_ready_at: float = 0.0
    last_attacker: int | None = None
    w_ready_at: float = 0.0
    w_active_until: float = 0.0
    s_ready_at: float = 0.0
    s_active_until: float = 0.0
    stunned_until: float = 0.0
    biome: str = "land"
    chat_ready_at: float = 0.0
    team: int = 0
    hole_id: int = 0
    pending_choice: dict | None = None    # open upgrade menu: tier, offered animals, deadline
    trap_free_at: float = 0.0             # a flytrap cannot grab the player again before this


# The client eases its camera and every object from where it is drawn now to the newest server value over
# 0.175 s (_0x3d12fe L4647 for the camera, _0x3ffebd L2124 for objects; both restart on each world update).
CLIENT_EASE_SECONDS = 0.175


@dataclass
class DrawnModel:
    """Where the client draws (and centres its camera on) the player's own animal, replayed server side.

    The client turns the cursor into a world point relative to that drawn position (_0x3f2406, L28981),
    so steering must start from it, not from the server position that is up to 0.175 s ahead."""
    start: tuple = (0.0, 0.0)
    target: tuple = (0.0, 0.0)
    t0: float = 0.0

    def at(self, t: float) -> tuple[float, float]:
        f = min(1.0, max(0.0, (t - self.t0) / CLIENT_EASE_SECONDS))
        return (self.start[0] + f * (self.target[0] - self.start[0]),
                self.start[1] + f * (self.target[1] - self.start[1]))

    def sent(self, t: float, camera: tuple[float, float]) -> None:
        self.start, self.target, self.t0 = self.at(t), camera, t

    def reset(self, t: float, camera: tuple[float, float]) -> None:
        self.start = self.target = camera
        self.t0 = t


@dataclass
class View:
    """What one client currently has on screen: id -> state last sent."""
    known: dict = field(default_factory=dict)
    width: float = 1280
    height: float = 800
    drawn: DrawnModel = field(default_factory=DrawnModel)


DEFAULT_SURVIVAL = {
    "water_drain_per_s": 0.9, "boost_water_per_s": 6.0, "drink_per_s": 30.0, "thirst_damage_per_s": 6.0,
    "hp_regen_per_s": 1.5, "eat_tier_gap": 2, "bite_tier_gap": 1, "bite_damage": 22, "bite_cooldown_s": 0.9,
    "respawn_xp_fraction": 0.25, "boost_speed": 1.55, "mud_speed": 0.6, "wrong_biome_speed": 0.8,
    "wrong_biome_water_per_s": 2.5, "hide_max_tier": 3, "meat_xp_fraction": 0.5,
}
DEFAULT_SPECIAL_FOOD = {
    "lilypads_per_lake": 2, "lilypad_xp": 10, "eggs": 10, "egg_xp": 30, "golden_egg_chance": 0.1,
    "golden_egg_xp": 120, "healing_stones": 9, "healing_xp": 5, "healing_hp": 30, "honeycomb_per_hive": 2,
    "honeycomb_xp": 20, "every_s": 5.0,
}
DEFAULT_ABILITIES = {
    "w_default": 15, "w_cooldown_s": 6.0, "w_seconds": 0.6, "w_speed": 2.3, "w_reach": 1.6, "w_damage": 18,
    "w_stun_s": 1.2, "s_ocean": 101, "s_cooldown_s": 5.0, "s_seconds": 2.5,
    # ability type (header field 10) -> effect; names from the client's ability table (EVIDENCE.md)
    "effects": {"15": "dash", "9": "dash", "73": "dash", "14": "strike", "31": "strike", "32": "strike",
                "37": "strike", "42": "strike", "46": "strike", "51": "strike", "82": "strike", "3": "stun",
                "12": "stun", "18": "stun", "69": "stun", "4": "stun", "1": "hide", "22": "hide", "101": "dive"},
    "animals": {},
}


class World:
    def __init__(self, config: dict, rng: random.Random | None = None, clock=time.monotonic):
        game = config.get("gameplay", {})
        self.config = config
        self.clock = clock
        self.map = self._load_map(config, game.get("map"))
        self.width = int(self.map["width"] if self.map else game.get("world_width", 3000))
        self.height = int(self.map["height"] if self.map else game.get("world_height", 3000))
        self.zoom = float(game.get("zoom", 1.4))
        self.food_type = int(game.get("food_object_type", 3))
        self.food_count = int((self.map or {}).get("food", {}).get("total") or game.get("food_count", 220))
        self.food_rad = float(game.get("food_radius", 9))
        self.food_xp = int(game.get("food_xp", 5))
        self.biome_food = {k: [int(t) for t in v] for k, v in (game.get("biome_food") or {}).items()
                           if not k.startswith("_")}
        self.food_xp_by_type = {int(k): int(v) for k, v in (game.get("food_xp_by_type") or {}).items()
                                if not str(k).startswith("_")}
        # Evolution chain: the original order and thresholds were server-side and are not in the
        # client, so this is a configurable approximation (phase5/README.md).
        self.evolution = game.get("evolution") or [
            {"animal": 1, "xp": 0, "radius": 16, "speed": 220},
            {"animal": 2, "xp": 30, "radius": 20, "speed": 215},
            {"animal": 3, "xp": 90, "radius": 25, "speed": 205},
        ]
        self.survival = {**DEFAULT_SURVIVAL, **(game.get("survival") or {})}
        abilities = game.get("abilities") or {}
        self.abilities = {**DEFAULT_ABILITIES, **abilities,
                          "effects": {**DEFAULT_ABILITIES["effects"], **(abilities.get("effects") or {})}}
        self.regions = [dict(r) for r in (self.map["biomes"] if self.map else game.get("biomes", []))]
        self.areas = [dict(a) for a in (self.map.get("areas", []) if self.map else game.get("areas", []))]
        # teams: 0 = free for all; n > 1 = players are dealt into n teams that cannot bite or eat each other.
        # The client only colours teams in its Team game mode (mode 3, not reconstructed); teamID still
        # goes out on every animal (property 108).
        self.teams = int(game.get("teams", 0))
        self.aim_compensation = bool(game.get("aim_compensation", True))
        special = game.get("special_food")
        self.special_food = None if special is False else {**DEFAULT_SPECIAL_FOOD, **(special or {})} \
            if special is not None or self.map else None
        menu = game.get("upgrade_menu", {"enabled": True, "timeout_s": 10})
        self.upgrade_menu = menu if menu and menu.get("enabled", True) else None
        self.aim_latency = float(game.get("aim_latency_s", 0.0))
        self.aim_dead_zone = float(game.get("aim_dead_zone", 0.5))   # fraction of the animal's radius
        self.terrain_config = game.get("terrain") or {}
        pumpkins = game.get("pumpkins", {})
        self.pumpkin_count = int(pumpkins.get("count", 0))
        self.pumpkin_rad = float(pumpkins.get("radius", 30))
        self.pumpkin_rolling = bool(pumpkins.get("rolling", True))
        self.pumpkin_types = self._pumpkin_types(config, pumpkins)
        self.rng = rng or random.Random()
        self.entities: dict[int, Entity] = {}
        self.players: dict[object, Player] = {}
        self.views: dict[object, View] = {}
        self.dead: dict[object, dict] = {}            # conn_key -> stats kept for the next Play
        self.outbox: dict[object, list[bytes]] = {}   # messages for one client, sent before its next update
        self.pending_removals: list[tuple[int, int | None]] = []
        self.terrain: list[Entity] = []
        self._next_id = 1
        self._build_terrain()
        for _ in range(self.food_count):
            self.spawn_food()
        for index in range(self.pumpkin_count if self.pumpkin_types else 0):
            self.spawn_pumpkin(self.pumpkin_types[index % len(self.pumpkin_types)])

    @staticmethod
    def _pumpkin_types(config: dict, pumpkins: dict) -> list[int]:
        """Pumpkin types whose images are installed (pumpkins.json written by fetch_pumpkins.rb)."""
        if "types" in pumpkins:
            return [int(t) for t in pumpkins["types"]]
        if "client_root" not in config:
            return []
        season = int(config.get("game", {}).get("season", 1))
        manifest = common.project_path(config, config["client_root"]) / "assets" / "s" / str(season) / "img" / \
            "pumpkin" / "pumpkins.json"
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [int(t["type"]) for t in data.get("types", []) if all(f.get("file") for f in t.get("frames", []))]

    @staticmethod
    def _load_map(config: dict, spec) -> dict | None:
        """gameplay.map: a map file written by make_map.rb (path relative to the project), or the map itself."""
        if not spec:
            return None
        if isinstance(spec, dict):
            return spec
        from pathlib import Path
        path = Path(spec)
        if not path.is_absolute():
            path = common.project_path(config, spec) if "_root" in config else Path(__file__).resolve().parents[1] / spec
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"gameplay.map {spec!r} could not be read: {exc}") from exc

    # -- geography ----------------------------------------------------------------------
    def biome_at(self, x: float, y: float) -> str:
        name = "land"
        for region in self.regions:
            if region["x"] <= x < region["x"] + region["w"] and region["y"] <= y < region["y"] + region["h"]:
                name = region["biome"]
        for area in self.areas:
            if (x - area["x"]) ** 2 + (y - area["y"]) ** 2 <= area["r"] ** 2:
                name = area["biome"]
        return name

    def _add_terrain(self, ent: Entity) -> Entity:
        self.entities[ent.id] = ent
        self.terrain.append(ent)
        return ent

    def _build_terrain(self) -> None:
        for region in self.regions:
            otype = BIOME_TERRAIN.get(region["biome"])
            if otype is None:
                continue
            self._add_terrain(Entity(self.new_id(), otype, region["x"] + region["w"] / 2,
                                     region["y"] + region["h"] / 2, max(region["w"], region["h"]) / 2,
                                     biome=BIOMES[region["biome"]], rect=(int(region["w"]), int(region["h"]))))
        if self.map:
            for item in self.map.get("objects", []):
                self._map_object(item)
            return
        kinds = [("lakes", OT_LAKE, ("land", "arctic", "desert")), ("hills", OT_HILL, ("land", "desert")),
                 ("mud", OT_MUD, ("land",)), ("holes", OT_HOLE, ("land", "desert", "arctic")),
                 ("bushes", OT_BUSH, ("land",))]
        for key, otype, biomes in kinds:
            spec = self.terrain_config.get(key) or {}
            for _ in range(int(spec.get("count", 0))):
                for _attempt in range(30):
                    x, y = self.random_point(150)
                    biome = self.biome_at(x, y)
                    if biome in biomes:
                        break
                else:
                    continue
                rad = self.rng.uniform(float(spec.get("min_radius", 60)), float(spec.get("max_radius", 110)))
                ent = Entity(self.new_id(), otype, x, y, rad, biome=BIOMES[biome], angle=self.rng.uniform(0, 360))
                if otype == OT_BUSH:
                    ent.xp_value = int(spec.get("xp", 12))
                self._add_terrain(ent)

    def _map_object(self, item: dict) -> Entity | None:
        otype = KIND_OTYPE.get(item.get("kind"))
        if otype is None:
            return None
        if "w" in item:                                   # rectangles: rivers and beaches (x, y = top left)
            w, h = int(item["w"]), int(item["h"])
            cx, cy = item["x"] + w / 2, item["y"] + h / 2
            ent = Entity(self.new_id(), otype, cx, cy, max(w, h) / 2, biome=BIOMES[self.biome_at(cx, cy)],
                         rect=(w, h))
            if otype == OT_RIVER:
                code, vector = RIVER_FLOW.get(item.get("flow", "down"), RIVER_FLOW["down"])
                ent.fields.update({"this.rectW": w, "this.rectH": h, "this.specType": code,
                                   "this.clientBatchDrawID": OT_RIVER, "this.riverSize": 1000,
                                   "_flow": vector})
                ent.biome = BIOMES["land"]
            return self._add_terrain(ent)
        x, y, r = float(item["x"]), float(item["y"]), float(item.get("r", 80))
        ent = Entity(self.new_id(), otype, x, y, r, biome=BIOMES[self.biome_at(x, y)],
                     angle=self.rng.uniform(0, 360))
        if otype == OT_BUSH:
            ent.xp_value = int(item.get("xp", (self.terrain_config.get("bushes") or {}).get("xp", 12)))
        elif otype == OT_ANTHILL:
            ent.xp_value = int(item.get("xp", self.survival.get("anthill_xp", 20)))
        elif otype == OT_TREE:                            # fruit tree (class 101): food type, canopy, event
            ent.fields.update({"this.foodType": int(item.get("food", 29)), "this.canopy": 1})
        elif otype == OT_OASIS:
            ent.fields.update({"this.isOasisWater": 1, "this.oasisRad10": int(r * 10)})
        return self._add_terrain(ent)

    def terrain_rect_at(self, x: float, y: float, otype: int) -> Entity | None:
        for ent in self.terrain:
            if ent.otype == otype and ent.rect and abs(ent.x - x) <= ent.rect[0] / 2 and abs(ent.y - y) <= ent.rect[1] / 2:
                return ent
        return None

    def terrain_at(self, x: float, y: float, otype: int, margin: float = 0.0) -> Entity | None:
        for ent in self.terrain:
            if ent.otype == otype and (ent.x - x) ** 2 + (ent.y - y) ** 2 <= (ent.rad + margin) ** 2:
                return ent
        return None

    MINIMAP_HEIGHT = 250     # the client's minimap canvas height in pixels (_0x50d1b4, L28849); scale fields are 1

    MINIMAP_CIRCLES = (OT_LAKE, OT_HILL, OT_MUD, OT_LAVA, OT_VOLCANO, OT_ICE, OT_OASIS, OT_DUNE, OT_SAND,
                       OT_ARCTICANO, OT_FIRE)

    def minimap_groups(self) -> list:
        """S->C 107 shape groups in minimap pixels: biome rectangles and rivers (by centre, L26972; the client
        skips beach rectangles), then lakes, hills, mud, lava, volcanoes, ice and oases as circles."""
        k = self.MINIMAP_HEIGHT / self.height
        rects, circles = [], []
        for ent in self.terrain:
            if ent.rect and ent.otype != OT_BEACH:
                rects.append({"type": ent.otype, "biome": ent.biome,
                              "rect": (ent.x * k, ent.y * k, ent.rect[0] * k, ent.rect[1] * k)})
            elif not ent.rect and ent.otype in self.MINIMAP_CIRCLES:
                circles.append({"type": ent.otype, "biome": ent.biome, "x": ent.x * k, "y": ent.y * k,
                                "r": max(1.0, ent.rad * k)})
        return [group for group in (rects, circles) if group]

    # -- entities -----------------------------------------------------------------------
    def new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def random_point(self, margin: float = 40) -> tuple[float, float]:
        return (self.rng.uniform(margin, self.width - margin), self.rng.uniform(margin, self.height - margin))

    def food_types_for(self, biome: str) -> list[int]:
        return self.biome_food.get(biome) or [self.food_type]

    def spawn_food(self) -> Entity:
        x, y = self.random_point()
        biome = self.biome_at(x, y)
        otype = self.rng.choice(self.food_types_for(biome))
        food = Entity(self.new_id(), otype, x, y, self.food_rad, angle=self.rng.uniform(0, 360), biome=BIOMES[biome],
                      xp_value=self.food_xp_by_type.get(otype, self.food_xp))
        self.entities[food.id] = food
        return food

    def spawn_pumpkin(self, pumpkin_type: int) -> Entity:
        x, y = self.random_point(80)
        pumpkin = Entity(self.new_id(), gp.OTYPE_PUMPKIN, x, y, self.pumpkin_rad, angle=self.rng.uniform(0, 360),
                         pumpkin_type=pumpkin_type, rolling=self.pumpkin_rolling)
        self.entities[pumpkin.id] = pumpkin
        return pumpkin

    def remove(self, entity_id: int, killer: int | None = None) -> None:
        if self.entities.pop(entity_id, None) is not None:
            self.pending_removals.append((entity_id, killer))

    def send(self, conn_key, data: bytes) -> None:
        self.outbox.setdefault(conn_key, []).append(data)

    def take_outbox(self, conn_key) -> list[bytes]:
        return self.outbox.pop(conn_key, [])

    # -- evolution tiers -------------------------------------------------------------------
    def tier_animal(self, tier: int, biome: str) -> int:
        entry = self.evolution[tier]
        return int(entry.get(biome) or entry["animal"])

    def animal_tier(self, animal_type: int) -> int:
        for index, entry in enumerate(self.evolution):
            if animal_type in {int(v) for k, v in entry.items() if k in ("animal",) + tuple(BIOMES)}:
                return index
        return 0

    def animal_home(self, animal_type: int) -> str:
        for entry in self.evolution:
            for biome in BIOMES:
                if biome in entry and int(entry[biome]) == animal_type:
                    return biome
        return "land"

    def _tier_radius(self, tier: int) -> float:
        return float(self.evolution[tier]["radius"])

    # -- players --------------------------------------------------------------------------
    def spawn_player(self, conn_key, nick: str, canvas: tuple[int, int]) -> Player:
        if conn_key in self.players:
            return self.players[conn_key]
        start_xp = int(self.dead.pop(conn_key, {}).get("respawn_xp", 0))
        tier = 0
        while tier + 1 < len(self.evolution) and start_xp >= int(self.evolution[tier + 1]["xp"]):
            tier += 1
        for _ in range(60):
            x, y = self.random_point(200)
            if self.biome_at(x, y) == "land" and self.terrain_at(x, y, OT_LAVA, 60) is None and \
                    self.terrain_rect_at(x, y, OT_RIVER) is None:
                break
        animal = self.tier_animal(tier, "land")
        entry = self.evolution[tier]
        ent = Entity(self.new_id(), gp.OTYPE_ANIMAL, x, y, float(entry["radius"]), subtype=animal,
                     angle=90, nick=(nick or "")[:15], biome=BIOMES[self.biome_at(x, y)])
        self.entities[ent.id] = ent
        player = Player(ent, conn_key, animal, (x, y), float(entry["speed"]), xp=start_xp, tier=tier,
                        spawned_at=self.clock(), max_xp=start_xp, change_kind=2)
        if self.teams > 1:
            counts = [sum(1 for p in self.players.values() if p.team == t) for t in range(1, self.teams + 1)]
            player.team = 1 + counts.index(min(counts))
            ent.team = player.team
        self.players[conn_key] = player
        self.views[conn_key] = View(width=canvas[0] or 1280, height=canvas[1] or 800)
        self.views[conn_key].drawn.reset(self.clock(), (x, y))      # S->C 17 sets the camera without easing
        return player

    def remove_player(self, conn_key) -> None:
        player = self.players.pop(conn_key, None)
        self.views.pop(conn_key, None)
        self.dead.pop(conn_key, None)
        self.outbox.pop(conn_key, None)
        if player is not None:
            self.remove(player.entity.id)

    def resize(self, conn_key, width: int, height: int) -> None:
        """C->S 17: the client's canvas changed size, so its view rectangle does too."""
        view = self.views.get(conn_key)
        if view is not None and width > 0 and height > 0:
            view.width, view.height = min(width, 8192), min(height, 8192)

    def set_target(self, conn_key, x: float, y: float) -> None:
        """C->S 5: the cursor's world point, measured by the client from its drawn animal. The server keeps
        the same on-screen offset from the animal's real position, so it heads exactly where the cursor is
        on screen and stops under it (aim_latency_s shifts the replay back for a remote backend's round trip)."""
        player = self.players.get(conn_key)
        view = self.views.get(conn_key)
        if player is None:
            return
        if view is not None and self.aim_compensation:
            drawn = view.drawn.at(self.clock() - self.aim_latency)
            ox, oy = x - drawn[0], y - drawn[1]
            if math.hypot(ox, oy) < self.aim_dead_zone * player.entity.rad:
                ox = oy = 0.0       # cursor on the animal's own body: hold still (and keep facing)
            x, y = player.entity.x + ox, player.entity.y + oy
        player.target = (min(max(x, 0), self.width), min(max(y, 0), self.height))

    def edible_object_types(self) -> list[int]:
        types = {self.food_type, OT_BUSH} | {t for v in self.biome_food.values() for t in v} | \
            {int(t.fields.get("this.foodType", 29)) for t in self.terrain if t.otype == OT_TREE}
        if self.special_food:
            types |= {OT_LILYPAD, OT_HEALING_STONE, OT_EGG, OT_HONEYCOMB}
        return sorted(types)

    def danger_lists(self, player: Player) -> tuple[list[int], list[int]]:
        """Animal types that can hurt this player, and animal types it can eat or bite (S->C 18 lists)."""
        gap = int(self.survival["bite_tier_gap"])
        dangerous, edible = set(), set()
        for index, entry in enumerate(self.evolution):
            animals = {int(v) for k, v in entry.items() if k in ("animal",) + tuple(BIOMES)}
            if index >= player.tier + gap:
                dangerous |= animals
            elif index <= player.tier - gap:
                edible |= animals
        return sorted(dangerous), sorted(edible)

    # -- inputs ----------------------------------------------------------------------------------
    def set_boost(self, conn_key, on: bool) -> None:
        player = self.players.get(conn_key)
        if player is not None:
            player.boosting = bool(on) and player.water > 0

    def ability_w_type(self, player: Player) -> int:
        per_animal = self.abilities.get("animals") or {}
        return int(per_animal.get(str(player.animal_type), self.abilities["w_default"]))

    def ability_s_type(self, player: Player) -> int:
        return int(self.abilities["s_ocean"]) if self.animal_home(player.animal_type) == "ocean" else 0

    def use_ability(self, conn_key, slot: str, pressed: bool) -> bool:
        """C->S 20 (W) / 28 (S). Returns True when the ability fired."""
        player = self.players.get(conn_key)
        if player is None or not pressed:
            return False
        now = self.clock()
        if slot == "w":
            if now < player.w_ready_at:
                return False
            kind = self.abilities["effects"].get(str(self.ability_w_type(player)), "dash")
            player.w_active_until = now + float(self.abilities["w_seconds"])
            player.w_ready_at = now + float(self.abilities["w_cooldown_s"])
            self._ability_effect(player, kind, now)
            self.send(conn_key, gp.msg_ability_recharge(0, float(self.abilities["w_cooldown_s"])))
            return True
        if slot == "s" and self.ability_s_type(player):
            if now < player.s_ready_at:
                return False
            player.s_active_until = now + float(self.abilities["s_seconds"])
            player.s_ready_at = now + float(self.abilities["s_cooldown_s"])
            self.send(conn_key, gp.msg_ability_recharge(1, float(self.abilities["s_cooldown_s"])))
            return True
        return False

    def _ability_effect(self, player: Player, kind: str, now: float) -> None:
        me = player.entity
        reach = me.rad * float(self.abilities["w_reach"])
        if kind in ("strike", "stun"):
            for other in self.players.values():
                if other is player or other.hp <= 0 or (self.teams > 1 and other.team == player.team):
                    continue
                ent = other.entity
                if (ent.x - me.x) ** 2 + (ent.y - me.y) ** 2 > (reach + ent.rad) ** 2:
                    continue
                if kind == "strike":
                    self.damage(other, float(self.abilities["w_damage"]), player, DEATH_HEALTH)
                else:
                    other.stunned_until = now + float(self.abilities["w_stun_s"])
                    ent.flags.add("eff_stunned")

    def chat(self, conn_key, text: str) -> bool:
        """C->S 19: relay to every client that has the speaker on screen (S->C 19)."""
        player = self.players.get(conn_key)
        text = " ".join(str(text).split())[:80]
        if player is None or not text:
            return False
        now = self.clock()
        if now < player.chat_ready_at:
            return False
        player.chat_ready_at = now + 1.0
        message = gp.msg_chat(player.entity.id, text)
        for key, view in self.views.items():
            if player.entity.id in view.known or key == conn_key:
                self.send(key, message)
        return True

    # -- simulation ------------------------------------------------------------------------
    def tick(self, dt: float) -> None:
        now = self.clock()
        for player in list(self.players.values()):
            if player.conn_key in self.players:
                self._move(player, dt, now)
                self._environment(player, dt, now)
        for player in list(self.players.values()):
            if player.conn_key in self.players:
                self._eat(player)
                self._predation(player, now)
        for player in list(self.players.values()):
            if player.conn_key in self.players:
                self._upgrade(player, now)
        self._fruit_trees(now)
        self._special_spawns(now)

    def _special(self, otype: int, x: float, y: float, rad: float, xp: int, source: int = 0, spec: int = 0) -> Entity:
        food = Entity(self.new_id(), otype, x, y, rad, angle=self.rng.uniform(0, 360),
                      biome=BIOMES[self.biome_at(x, y)], xp_value=xp)
        food.fields["_special"] = source or otype
        food.spec_type = spec
        self.entities[food.id] = food
        return food

    def _special_spawns(self, now: float) -> None:
        """Lilypads on lakes, honeycomb by beehives, rare eggs (some golden) and healing stones, kept topped up."""
        cfg = self.special_food
        if not cfg or now < getattr(self, "_next_special", 0):
            return
        self._next_special = now + float(cfg["every_s"])
        counts: dict = {}
        for e in self.entities.values():
            key = e.fields.get("_special")
            if key:
                counts[key] = counts.get(key, 0) + 1
        for lake in (t for t in self.terrain if t.otype == OT_LAKE):
            if counts.get(lake.id, 0) < int(cfg["lilypads_per_lake"]):
                a, r = self.rng.uniform(0, 2 * math.pi), self.rng.uniform(0, lake.rad * 0.6)
                self._special(OT_LILYPAD, lake.x + math.cos(a) * r, lake.y + math.sin(a) * r, 14,
                              int(cfg["lilypad_xp"]), source=lake.id)
        for hive in (t for t in self.terrain if t.otype == OT_BEEHIVE):
            if counts.get(hive.id, 0) < int(cfg["honeycomb_per_hive"]):
                a = self.rng.uniform(0, 2 * math.pi)
                d = hive.rad + self.rng.uniform(15, 40)
                self._special(OT_HONEYCOMB, hive.x + math.cos(a) * d, hive.y + math.sin(a) * d, 12,
                              int(cfg["honeycomb_xp"]), source=hive.id)
        if counts.get(OT_EGG, 0) < int(cfg["eggs"]):
            x, y = self._point_in("land")
            golden = self.rng.random() < float(cfg["golden_egg_chance"])
            self._special(OT_EGG, x, y, 14, int(cfg["golden_egg_xp" if golden else "egg_xp"]), spec=1 if golden else 0)
        if counts.get(OT_HEALING_STONE, 0) < int(cfg["healing_stones"]):
            x, y = self._point_in(self.rng.choice(["land", "ocean", "arctic"]))
            self._special(OT_HEALING_STONE, x, y, 16, int(cfg["healing_xp"]))

    def _point_in(self, biome: str) -> tuple[float, float]:
        for _ in range(60):
            x, y = self.random_point(60)
            if self.biome_at(x, y) == biome and self.terrain_at(x, y, OT_LAKE) is None and \
                    self.terrain_at(x, y, OT_LAVA, 40) is None:
                return x, y
        return self.random_point(60)

    def _fruit_trees(self, now: float) -> None:
        """Fruit trees (101) drop their fruit (the tree's foodType) around them, a few at a time."""
        every = float(self.survival.get("fruit_every_s", 6.0))
        cap = int(self.survival.get("fruit_per_tree", 3))
        for tree in self.terrain:
            if tree.otype != OT_TREE or now < tree.fields.get("_next_fruit", 0):
                continue
            tree.fields["_next_fruit"] = now + every
            fruit = [e for e in self.entities.values() if e.fields.get("_tree") == tree.id]
            if len(fruit) >= cap:
                continue
            angle = self.rng.uniform(0, 2 * math.pi)
            dist = tree.rad + self.rng.uniform(10, 45)
            otype = int(tree.fields.get("this.foodType", 29))
            food = Entity(self.new_id(), otype, tree.x + math.cos(angle) * dist, tree.y + math.sin(angle) * dist,
                          12, angle=self.rng.uniform(0, 360), biome=tree.biome,
                          xp_value=self.food_xp_by_type.get(otype, int(self.survival.get("fruit_xp", 15))))
            food.fields["_tree"] = tree.id
            self.entities[food.id] = food

    def _speed(self, player: Player, now: float) -> float:
        speed = player.speed
        if now < player.stunned_until:
            return 0.0
        player.entity.flags.discard("eff_stunned")
        if player.boosting and player.water > 0:
            speed *= float(self.survival["boost_speed"])
        if now < player.w_active_until and self.abilities["effects"].get(str(self.ability_w_type(player)),
                                                                          "dash") == "dash":
            speed *= float(self.abilities["w_speed"])
        if "eff_isInMud" in player.entity.flags:
            speed *= float(self.survival["mud_speed"])
        if "iceSliding" in player.entity.flags:
            speed *= float(self.survival.get("ice_speed", 1.3))
        if "eff_dirty" in player.entity.flags:               # sinking sand
            speed *= float(self.survival.get("sand_speed", 0.8))
        if "eff_isOnSpiderWeb" in player.entity.flags:       # sticky web
            speed *= float(self.survival.get("web_speed", 0.6))
        if player.biome != self.animal_home(player.animal_type) and \
                not (player.biome in ("land", "desert", "arctic") and self.animal_home(player.animal_type) != "ocean"):
            speed *= float(self.survival["wrong_biome_speed"])
        return speed

    def _move(self, player: Player, dt: float, now: float) -> None:
        ent = player.entity
        dx, dy = player.target[0] - ent.x, player.target[1] - ent.y
        distance = math.hypot(dx, dy)
        if distance > 1.0:
            step = min(distance, self._speed(player, now) * dt)
            ent.x = min(max(ent.x + dx / distance * step, ent.rad), self.width - ent.rad)
            ent.y = min(max(ent.y + dy / distance * step, ent.rad), self.height - ent.rad)
            if step > 0:
                ent.angle = gp.facing_degrees(dx, dy)
        river = self.terrain_rect_at(ent.x, ent.y, OT_RIVER)
        if river is not None:                       # the current carries the animal along
            push = float(self.survival.get("river_push", 130)) * dt
            fx, fy = river.fields.get("_flow", (0, 1))
            ent.x = min(max(ent.x + fx * push, ent.rad), self.width - ent.rad)
            ent.y = min(max(ent.y + fy * push, ent.rad), self.height - ent.rad)

    def _environment(self, player: Player, dt: float, now: float) -> None:
        s = self.survival
        ent = player.entity
        player.biome = self.biome_at(ent.x, ent.y)
        ent.biome = BIOMES[player.biome]
        home = self.animal_home(player.animal_type)
        in_lake = self.terrain_at(ent.x, ent.y, OT_LAKE) is not None or \
            self.terrain_at(ent.x, ent.y, OT_OASIS) is not None or self.terrain_rect_at(ent.x, ent.y, OT_RIVER) is not None
        in_ocean = player.biome == "ocean"
        in_lava = self.terrain_at(ent.x, ent.y, OT_LAVA, margin=-ent.rad * 0.3) is not None
        on_ice = self.terrain_at(ent.x, ent.y, OT_ICE) is not None
        in_mud = self.terrain_at(ent.x, ent.y, OT_MUD) is not None
        hole = None                     # hiding holes shelter small tiers, desert caves somewhat bigger ones
        for otype, max_tier in ((OT_HOLE, int(s["hide_max_tier"])), (OT_CAVE, int(s.get("cave_max_tier", 6))),
                                (OT_IGLOO, int(s.get("cave_max_tier", 6)))):
            spot = self.terrain_at(ent.x, ent.y, otype, margin=-ent.rad * 0.3)
            if spot is not None and player.tier <= max_tier:
                hole = spot
                break
        player.hole_id = hole.id if hole is not None else 0
        on_sand = self.terrain_at(ent.x, ent.y, OT_SAND) is not None
        in_web = self.terrain_at(ent.x, ent.y, OT_WEB) is not None
        in_fire = self.terrain_at(ent.x, ent.y, OT_FIRE, margin=-ent.rad * 0.3) is not None
        trap = self.terrain_at(ent.x, ent.y, OT_FLYTRAP, margin=-ent.rad * 0.2)
        if trap is not None and player.tier <= int(s.get("flytrap_max_tier", 2)) and now >= player.trap_free_at:
            # a Venus flytrap snaps small animals: held for a moment, then free for a while
            player.stunned_until = now + float(s.get("flytrap_hold_s", 1.5))
            player.trap_free_at = now + float(s.get("flytrap_hold_s", 1.5)) + 4.0
        grabbed = now < player.stunned_until and trap is not None
        flags = ent.flags
        for name, on in (("inWater", in_lake or in_ocean), ("eff_isInMud", in_mud),
                         ("inHidingHole", hole is not None), ("eff_dirty", on_sand),
                         ("usingAbility", now < player.w_active_until),
                         ("underWater", now < player.s_active_until and in_ocean),
                         ("inLava", in_lava), ("eff_onFire", in_lava or in_fire), ("iceSliding", on_ice),
                         ("eff_isOnSpiderWeb", in_web), ("eff_grabbedByFlytrap", grabbed)):
            (flags.add if on else flags.discard)(name)
        # water
        drain = float(s["water_drain_per_s"])
        if player.boosting:
            drain += float(s["boost_water_per_s"])
        if home == "ocean" and not in_ocean:
            drain += float(s["wrong_biome_water_per_s"])
        if in_lake or (in_ocean and home == "ocean") or in_mud:
            player.water = min(100.0, player.water + float(s["drink_per_s"]) * dt * (0.4 if in_mud else 1.0))
        else:
            player.water = max(0.0, player.water - drain * dt)
        if player.water <= 0:
            player.boosting = False
        (flags.add if player.water <= 25 else flags.discard)("lowWat")
        # health
        if in_lava or in_fire:
            rate = float(s.get("lava_damage_per_s", 25)) if in_lava else float(s.get("fire_damage_per_s", 12))
            self.damage(player, rate * dt, None, DEATH_BURNING)
            if player.conn_key not in self.players:
                return
        if player.water <= 0:
            self.damage(player, float(s["thirst_damage_per_s"]) * dt, None, DEATH_THIRST)
        elif player.hp < 100 and not in_lava and not in_fire:
            player.hp = min(100.0, player.hp + float(s["hp_regen_per_s"]) * dt)
        ent.hp = int(round(player.hp))
        ent.hurt = now < player.hurt_until

    def damage(self, player: Player, amount: float, attacker: Player | None, reason: int) -> None:
        if player.conn_key not in self.players or amount <= 0:
            return
        player.hp -= amount
        if attacker is not None:
            player.last_attacker = attacker.entity.id
            player.hurt_until = self.clock() + 0.3
            player.entity.hurt = True
        player.entity.hp = max(0, int(round(player.hp)))
        if player.hp <= 0:
            self.kill(player, attacker, reason)

    def _eat(self, player: Player) -> None:
        ent = player.entity
        edible = set(self.edible_object_types())
        for food in [e for e in self.entities.values() if e.otype in edible and e.otype != OT_BUSH]:
            if (food.x - ent.x) ** 2 + (food.y - ent.y) ** 2 <= (ent.rad + food.rad * 0.4) ** 2:
                self.remove(food.id, killer=ent.id)
                player.xp += food.xp_value or self.food_xp
                player.eaten += 1
                if food.otype == OT_HEALING_STONE:          # healing stones restore health
                    player.hp = min(100.0, player.hp + float(self.special_food.get("healing_hp", 30)))
                    ent.hp = int(round(player.hp))
                if not food.fields.get("meat") and not food.fields.get("_tree") and not food.fields.get("_special"):
                    self.spawn_food()
        now = self.clock()
        for source_type in (OT_BUSH, OT_ANTHILL):
            source = self.terrain_at(ent.x, ent.y, source_type, margin=ent.rad * 0.5)
            if source is not None and now >= source.fields.get("_ready_at", 0):
                source.fields["_ready_at"] = now + (4.0 if source_type == OT_BUSH else 6.0)
                player.xp += source.xp_value
        player.max_xp = max(player.max_xp, player.xp)

    def _predation(self, player: Player, now: float) -> None:
        if player.conn_key not in self.players:
            return
        s = self.survival
        me = player.entity
        for other in list(self.players.values()):
            if other is player or other.conn_key not in self.players:
                continue
            ent = other.entity
            if (ent.x - me.x) ** 2 + (ent.y - me.y) ** 2 > (me.rad + ent.rad * 0.6) ** 2:
                continue
            if "inHidingHole" in ent.flags or "underWater" in ent.flags:
                continue
            if self.teams > 1 and other.team == player.team:
                continue
            gap = player.tier - other.tier
            if gap >= int(s["eat_tier_gap"]):
                gain = int(other.xp * float(s["meat_xp_fraction"])) + 10
                player.xp += gain
                player.kills += 1
                self.kill(other, player, DEATH_EATEN)
            elif gap >= int(s["bite_tier_gap"]) and now >= player.bite_ready_at:
                player.bite_ready_at = now + float(s["bite_cooldown_s"])
                self.damage(other, float(s["bite_damage"]), player, DEATH_TAILBITE)
                if other.conn_key not in self.players:
                    player.kills += 1
                    player.xp += int(other.xp * float(s["meat_xp_fraction"]))

    def kill(self, player: Player, killer: Player | None, reason: int) -> None:
        """Death: S->C 14 to the victim, the body removed with the killer as 'killer'."""
        if player.conn_key not in self.players:
            return
        self.players.pop(player.conn_key)
        killer_id = killer.entity.id if killer is not None else None
        self.remove(player.entity.id, killer=killer_id)
        respawn_xp = int(player.xp * float(self.survival["respawn_xp_fraction"]))
        rank = 1 + sum(1 for p in self.players.values() if p.xp > player.xp)
        play_seconds = int(self.clock() - player.spawned_at)
        if killer is not None:
            killed_by = killer.entity.nick or "mope.io"
        else:
            killed_by = {DEATH_THIRST: "Thirst", DEATH_BURNING: "Lava"}.get(reason, "Health")
        self.dead[player.conn_key] = {"respawn_xp": respawn_xp, "reason": reason}
        self.views[player.conn_key] = View(width=self.views[player.conn_key].width,
                                           height=self.views[player.conn_key].height) \
            if player.conn_key in self.views else View()
        self.send(player.conn_key, gp.msg_death(reason, respawn_xp, "", rank, killed_by, play_seconds,
                                                player.kills, max(player.max_xp, player.xp), 0))

    def next_xp(self, player: Player) -> int:
        nxt = player.tier + 1
        return int(self.evolution[nxt]["xp"]) if nxt < len(self.evolution) else 0

    def upgrade_choices(self, tier: int) -> list[int]:
        """The animals a player may pick at a tier: the tier's animal in each biome, without repeats."""
        entry = self.evolution[tier]
        out = []
        for key in ("land", "ocean", "arctic", "desert", "animal"):
            if key in entry and int(entry[key]) not in out:
                out.append(int(entry[key]))
        return out

    def _upgrade(self, player: Player, now: float) -> None:
        """Reaching the next tier's XP: open the client's upgrade menu (S->C 24) when the tier offers more
        than one animal, otherwise evolve at once. The menu times out into the animal of the current biome."""
        pending = player.pending_choice
        if pending is not None:
            if now >= pending["deadline"]:
                player.pending_choice = None
                self._maybe_evolve(player)
            return
        nxt = player.tier + 1
        if nxt >= len(self.evolution) or player.xp < int(self.evolution[nxt]["xp"]):
            return
        choices = self.upgrade_choices(nxt)
        if not self.upgrade_menu or len(choices) < 2:
            self._maybe_evolve(player)
            return
        timeout = float(self.upgrade_menu.get("timeout_s", 10))
        player.pending_choice = {"tier": nxt, "choices": choices, "deadline": now + timeout}
        rows = [{"animal": a, "biome": BIOMES[self.animal_home(a)], "season": player.entity.season}
                for a in choices]
        self.send(player.conn_key, gp.msg_upgrade_menu(rows, timeout=int(timeout), level=nxt + 1))

    def choose_upgrade(self, conn_key, index: int) -> bool:
        """C->S 24: the player clicked (or pressed the hotkey of) one of the offered animals."""
        player = self.players.get(conn_key)
        if player is None or player.pending_choice is None:
            return False
        choices = player.pending_choice["choices"]
        if not 0 <= index < len(choices):
            return False
        player.pending_choice = None
        self._maybe_evolve(player, animal=choices[index])
        return True

    def _maybe_evolve(self, player: Player, animal: int | None = None) -> None:
        nxt = player.tier + 1
        if nxt >= len(self.evolution) or player.xp < int(self.evolution[nxt]["xp"]):
            return
        tier = self.evolution[nxt]
        old = player.entity
        self.remove(old.id)
        animal = animal or self.tier_animal(nxt, player.biome)
        new = Entity(self.new_id(), gp.OTYPE_ANIMAL, old.x, old.y, float(tier["radius"]),
                     subtype=animal, angle=old.angle, nick=old.nick, biome=old.biome, flags=set(old.flags),
                     hp=old.hp)
        new.team = getattr(old, "team", 0)
        self.entities[new.id] = new
        player.entity, player.tier = new, nxt
        player.animal_type, player.speed = animal, float(tier["speed"])
        player.announce_animal, player.change_kind = True, 1
        player.w_ready_at = player.s_ready_at = 0.0
        player.pending_choice = None

    # -- per-client updates ---------------------------------------------------------------------
    def animal_message(self, player: Player) -> bytes:
        dangerous, edible = self.danger_lists(player)
        message = gp.msg_your_animal(player.animal_type, player.entity.id, change_kind=player.change_kind,
                                     value=self.next_xp(player), ability_w=self.ability_w_type(player),
                                     ability_s=self.ability_s_type(player), dangerous_animals=dangerous,
                                     edible_animals=edible, edible_objects=self.edible_object_types())
        player.announce_animal = False
        return message

    def ability_header(self, player: Player) -> dict:
        now = self.clock()
        w_type, s_type = self.ability_w_type(player), self.ability_s_type(player)
        return {"w": {"possible": True, "usable": now >= player.w_ready_at, "recharging": now < player.w_ready_at,
                      "active": now < player.w_active_until, "s_possible": bool(s_type)},
                "s": {"possible": bool(s_type), "usable": now >= player.s_ready_at,
                      "recharging": now < player.s_ready_at, "active": now < player.s_active_until},
                "w_type": w_type, "s_type": s_type}

    def build_update(self, conn_key) -> bytes | None:
        player = self.players.get(conn_key)
        view = self.views.get(conn_key)
        if player is None or view is None:
            return None
        cx, cy = player.entity.x, player.entity.y
        half_w = view.width / 2 / self.zoom + 120
        half_h = view.height / 2 / self.zoom + 120
        visible = {eid: e for eid, e in self.entities.items()
                   if abs(e.x - cx) <= half_w + (e.rect[0] / 2 if e.rect else e.rad)
                   and abs(e.y - cy) <= half_h + (e.rect[1] / 2 if e.rect else e.rad)}
        new_objects, updates, removals = [], [], []
        for eid, ent in visible.items():
            state = (round(ent.x, 2), round(ent.y, 2), ent.rad, round(ent.angle, 1), ent.hp, ent.biome,
                     frozenset(ent.flags), ent.hurt)
            if eid not in view.known:
                new_objects.append(ent)
            elif view.known[eid] != state:
                before = view.known[eid]
                props = {}
                if before[:2] != state[:2]:
                    props[gp.PROP_POS] = (ent.x, ent.y)
                if before[2] != state[2]:
                    props[gp.PROP_RAD] = ent.rad
                if before[3] != state[3] and ent.otype == gp.OTYPE_ANIMAL:
                    props[gp.PROP_ANGLE] = ent.angle
                if before[4] != state[4] and ent.otype == gp.OTYPE_ANIMAL:
                    props[gp.PROP_HP] = ent.hp
                if before[5] != state[5]:
                    props[gp.PROP_BIOME] = ent.biome
                if props or before[6:] != state[6:]:
                    updates.append((ent, props))
            view.known[eid] = state
        killers = dict(self.pending_removals)
        for eid in [k for k in view.known if k not in visible]:
            del view.known[eid]
            removals.append((eid, killers.get(eid)))
        view.drawn.sent(self.clock(), (cx, cy))
        return gp.msg_world_update((cx, cy), self.zoom, True, new_objects, updates, removals,
                                   xp=player.xp, water=int(round(player.water)),
                                   abilities=self.ability_header(player), hiding_hole=player.hole_id,
                                   team=player.team if self.teams > 1 else None)

    def leaderboard_for(self, conn_key, size: int = 10) -> bytes | None:
        player = self.players.get(conn_key)
        if player is None:
            return None
        ranked = sorted(self.players.values(), key=lambda p: (-p.xp, p.entity.id))
        rows = [(index + 1, p.entity.nick or "mope.io", p.xp) for index, p in enumerate(ranked[:size])]
        rank = next(index + 1 for index, p in enumerate(ranked) if p is player)
        return gp.msg_leaderboard((rank, player.entity.nick or "mope.io", player.xp), rows)

    def end_tick(self) -> None:
        self.pending_removals.clear()
