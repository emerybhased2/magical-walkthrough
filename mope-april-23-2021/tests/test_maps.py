"""Phase 7 maps: make_map.rb output, map loading and the terrain effects it brings."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from services import game_protocol as gp  # noqa: E402
from services.game_world import (DEATH_BURNING, OT_ANTHILL, OT_CAVE, OT_ICE, OT_LAVA, OT_OASIS,  # noqa: E402
                                 OT_RIVER, OT_SAND, OT_TREE, World)

MAP = PROJECT / "config" / "maps" / "balanced.json"
TIERS = [{"animal": 1, "land": 1, "ocean": 15, "xp": 0, "radius": 16, "speed": 200},
         {"animal": 2, "land": 2, "ocean": 16, "xp": 50, "radius": 20, "speed": 200}]


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def world(clock=None) -> World:
    return World({"gameplay": {"map": "config/maps/balanced.json", "evolution": TIERS,
                               "upgrade_menu": {"enabled": False}}},
                 rng=random.Random(9), clock=clock or Clock())


class MapFileTests(unittest.TestCase):
    def test_balanced_map_layout(self):
        data = json.loads(MAP.read_text())
        self.assertEqual((data["width"], data["height"]), (6400, 4800))
        self.assertEqual(sorted(b["biome"] for b in data["biomes"]), ["arctic", "desert", "land", "ocean", "ocean"])
        kinds = Counter(o["kind"] for o in data["objects"])
        for kind in ("lake", "hill", "mud", "hole", "bush", "tree", "ice", "oasis", "lava", "volcano", "river",
                     "beach", "dune", "sand", "cave", "anthill", "beehive", "igloo", "arcticano", "fire", "web",
                     "flytrap", "snowball"):
            self.assertGreater(kinds[kind], 0, kind)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_generator_is_deterministic_and_matches_the_committed_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "m.json"
            subprocess.run(["ruby", str(PROJECT / "make_map.rb"), "--out", str(out)], check=True,
                           capture_output=True)
            self.assertEqual(json.loads(out.read_text()), json.loads(MAP.read_text()))
            other = Path(tmp) / "o.json"
            subprocess.run(["ruby", str(PROJECT / "make_map.rb"), "--seed", "5", "--out", str(other)], check=True,
                           capture_output=True)
            self.assertNotEqual(json.loads(other.read_text())["objects"], json.loads(out.read_text())["objects"])


class MapWorldTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.world = world(self.clock)

    def put(self, x, y):
        player = self.world.spawn_player("a", "Map", (1280, 800))
        player.entity.x, player.entity.y, player.target = x, y, (x, y)
        self.world.views["a"].drawn.reset(self.clock.t, (x, y))
        return player

    def step(self, dt=0.1, n=1):
        for _ in range(n):
            self.clock.t += dt
            self.world.tick(dt)
            self.world.end_tick()

    def first(self, otype):
        return next(e for e in self.world.terrain if e.otype == otype)

    def test_map_sets_world_size_biomes_and_every_object_encodes(self):
        self.assertEqual((self.world.width, self.world.height), (6400, 4800))
        self.assertEqual(self.world.biome_at(3200, 2400), "volcano")
        self.assertEqual(self.world.biome_at(200, 2400), "ocean")
        frame = gp.msg_world_update((0, 0), 1, True, list(self.world.terrain), [], [])
        decoded = gp.decode_world_update(frame)["new"]
        self.assertEqual(len(decoded), len(self.world.terrain))
        river = next(o for o in decoded if o["otype"] == OT_RIVER)
        self.assertGreater(river["fields"]["this.rectW"], 0)
        groups = self.world.minimap_groups()
        self.assertTrue(any(s["type"] == OT_RIVER for s in groups[0]))

    def test_river_carries_the_animal_along_its_flow(self):
        river = next(e for e in self.world.terrain if e.otype == OT_RIVER and e.fields["_flow"] == (0, 1))
        player = self.put(river.x, river.y)
        for _ in range(5):              # the cursor rests on the animal: the client keeps sending its position
            player.target = (player.entity.x, player.entity.y)
            self.step(0.1)
        self.assertGreater(player.entity.y, river.y + 60)
        self.assertIn("inWater", player.entity.flags)

    def test_lava_burns_and_kills_with_the_burning_reason(self):
        lava = self.first(OT_LAVA)
        player = self.put(lava.x, lava.y)
        self.step(0.1)
        self.assertIn("eff_onFire", player.entity.flags)
        self.step(0.5, 12)
        self.assertNotIn("a", self.world.players)
        deaths = [m for m in self.world.take_outbox("a") if m[0] == gp.OP_DEATH]
        self.assertEqual(deaths[0][1], DEATH_BURNING)

    def test_oasis_gives_water_and_ice_slides(self):
        oasis = self.first(OT_OASIS)
        player = self.put(oasis.x, oasis.y)
        player.water = 10
        self.step(0.5, 2)
        self.assertGreater(player.water, 30)
        ice = self.first(OT_ICE)
        player.entity.x, player.entity.y, player.target = ice.x, ice.y, (ice.x, ice.y)
        self.step()
        self.assertIn("iceSliding", player.entity.flags)

    def test_fruit_trees_drop_their_fruit_and_it_is_edible(self):
        tree = self.first(OT_TREE)
        self.step(1.0, 20)
        fruit = [e for e in self.world.entities.values() if e.fields.get("_tree") == tree.id]
        self.assertEqual(len(fruit), 3)
        self.assertTrue(all(f.otype == tree.fields["this.foodType"] for f in fruit))
        self.assertIn(fruit[0].otype, self.world.edible_object_types())
        player = self.put(fruit[0].x, fruit[0].y)
        self.step()
        self.assertGreater(player.xp, 0)

    def test_desert_objects_lie_in_the_desert(self):
        for otype in (OT_CAVE, OT_SAND, OT_ANTHILL, 99):
            for ent in (e for e in self.world.terrain if e.otype == otype):
                self.assertEqual(self.world.biome_at(ent.x, ent.y), "desert", otype)
        palms = [e for e in self.world.terrain if e.otype == OT_TREE and e.fields["this.foodType"] == 30]
        self.assertTrue(palms and all(self.world.biome_at(p.x, p.y) == "desert" for p in palms))

    def test_desert_cave_shelters_and_sets_header_17(self):
        cave = self.first(OT_CAVE)
        player = self.put(cave.x, cave.y)
        self.step()
        self.assertIn("inHidingHole", player.entity.flags)
        header = gp.decode_world_update(self.world.build_update("a"))["header"]
        self.assertEqual(header["hiding_hole"], cave.id)

    def test_sinking_sand_slows_and_anthills_give_xp(self):
        sand = self.first(OT_SAND)
        player = self.put(sand.x, sand.y)
        self.step()
        self.assertIn("eff_dirty", player.entity.flags)
        self.assertAlmostEqual(self.world._speed(player, self.clock.t), 200 * 0.8)
        hill = self.first(OT_ANTHILL)
        player.entity.x, player.entity.y, player.target = hill.x, hill.y, (hill.x, hill.y)
        xp = player.xp
        self.step()
        self.assertEqual(player.xp - xp, 20)

    def test_every_biome_gets_its_own_food(self):
        w = World({"gameplay": {"map": "config/maps/balanced.json", "evolution": TIERS,
                                "upgrade_menu": {"enabled": False},
                                "biome_food": {"land": [3, 6, 25, 22, 24, 31], "ocean": [35, 36, 37, 38, 39],
                                               "arctic": [48, 60], "desert": [49, 50, 51]}}},
                  rng=random.Random(3), clock=self.clock)
        by_biome: dict = {}
        for e in w.entities.values():
            if e not in w.terrain:
                by_biome.setdefault(w.biome_at(e.x, e.y), set()).add(e.otype)
        self.assertEqual(by_biome["ocean"], {35, 36, 37, 38, 39})
        self.assertEqual(by_biome["arctic"], {48, 60})
        self.assertEqual(by_biome["desert"], {49, 50, 51})
        self.assertEqual(by_biome["land"], {3, 6, 25, 22, 24, 31})

    def test_special_food_lilypads_honeycomb_eggs_and_healing_stones(self):
        self.step(1.0, 40)
        specials = [e for e in self.world.entities.values() if e.fields.get("_special")]
        kinds = {e.otype for e in specials}
        self.assertTrue({23, 69, 63, 46} <= kinds, kinds)
        lake_ids = {t.id for t in self.world.terrain if t.otype == 4}
        pads = [e for e in specials if e.otype == 23]
        self.assertTrue(all(e.fields["_special"] in lake_ids for e in pads))
        self.assertTrue(all(self.world.biome_at(e.x, e.y) == "land" for e in specials if e.otype == 63))
        stone = next(e for e in specials if e.otype == 46)
        player = self.put(stone.x, stone.y)
        player.hp = 40.0
        self.step()
        self.assertGreaterEqual(player.hp, 69)

    def test_webs_slow_fires_burn_and_flytraps_hold_small_animals(self):
        web = self.first(57)
        player = self.put(web.x, web.y)
        self.step()
        self.assertIn("eff_isOnSpiderWeb", player.entity.flags)
        self.assertAlmostEqual(self.world._speed(player, self.clock.t), 200 * 0.6)
        fire = self.first(18)
        player.entity.x, player.entity.y, player.target = fire.x, fire.y, (fire.x, fire.y)
        self.step(0.5)
        self.assertLess(player.hp, 100)
        self.assertIn("eff_onFire", player.entity.flags)
        trap = self.first(87)
        player.entity.x, player.entity.y, player.target = trap.x, trap.y, (trap.x, trap.y)
        self.step()
        self.assertIn("eff_grabbedByFlytrap", player.entity.flags)
        self.assertEqual(self.world._speed(player, self.clock.t), 0.0)
        self.assertEqual(self.world.biome_at(trap.x, trap.y), "desert")

    def test_snowballs_in_the_arctic_and_fires_by_the_volcano(self):
        self.assertTrue(all(self.world.biome_at(e.x, e.y) == "arctic" for e in self.world.terrain if e.otype == 19))
        self.assertTrue(all(self.world.biome_at(e.x, e.y) in ("volcano", "land") for e in self.world.terrain
                            if e.otype == 18))

    def test_igloo_shelters_like_a_cave(self):
        igloo = self.first(138)
        player = self.put(igloo.x, igloo.y)
        self.step()
        self.assertIn("inHidingHole", player.entity.flags)
        self.assertEqual(self.world.biome_at(igloo.x, igloo.y), "arctic")

    def test_spawn_lands_on_land_away_from_lava_and_rivers(self):
        for key in range(20):
            player = self.world.spawn_player(key, "s", (1280, 800))
            self.assertEqual(self.world.biome_at(player.entity.x, player.entity.y), "land")
            self.assertIsNone(self.world.terrain_at(player.entity.x, player.entity.y, OT_LAVA, 60))


if __name__ == "__main__":
    unittest.main()
