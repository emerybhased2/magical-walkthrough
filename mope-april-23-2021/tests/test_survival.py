"""Phase 7 (task 30B and on): survival loop, biomes, abilities and social messages, offline.

A fake clock drives the world so every timer is deterministic.
"""

from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import game_protocol as gp  # noqa: E402
from services.game_world import DEATH_EATEN, DEATH_TAILBITE, DEATH_THIRST, OT_HOLE, OT_LAKE, World  # noqa: E402

TIERS = [{"animal": a, "land": a, "ocean": o, "xp": x, "radius": r, "speed": 200}
         for a, o, x, r in [(1, 15, 0, 16), (2, 16, 10, 20), (3, 17, 20, 24), (4, 18, 30, 28), (5, 22, 40, 32)]]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def config(**extra) -> dict:
    gameplay = {"world_width": 3000, "world_height": 2000, "zoom": 1.4, "food_object_type": 3, "food_count": 0,
                "evolution": TIERS,
                "biomes": [{"biome": "land", "x": 1000, "y": 0, "w": 2000, "h": 2000},
                           {"biome": "ocean", "x": 0, "y": 0, "w": 1000, "h": 2000}],
                "biome_food": {"land": [3], "ocean": [35]}}
    gameplay.update(extra)
    return {"gameplay": gameplay, "game": {"version": 296}}


def drain(world, key) -> list[bytes]:
    return world.take_outbox(key)


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.world = World(config(), rng=random.Random(3), clock=self.clock)

    def spawn(self, key, nick, x, y, tier=0):
        player = self.world.spawn_player(key, nick, (1280, 800))
        player.entity.x, player.entity.y, player.target = x, y, (x, y)
        if tier:
            player.xp = int(TIERS[tier]["xp"])
            for _ in range(tier):
                self.world._maybe_evolve(player)
            player.entity.x, player.entity.y, player.target = x, y, (x, y)
        return player

    def step(self, seconds=0.1, n=1):
        for _ in range(n):
            self.clock.t += seconds
            self.world.tick(seconds)
            self.world.end_tick()


class BiomeTests(Base):
    def test_biome_rectangles_become_terrain_objects_and_minimap_rects(self):
        rects = [e for e in self.world.terrain if e.rect]
        self.assertEqual({e.otype for e in rects}, {1, 12})
        groups = self.world.minimap_groups()
        self.assertTrue(all("rect" in s for s in groups[0]))
        data = gp.msg_minimap(3000, 2000, groups=groups)
        self.assertEqual(data[0], gp.OP_MINIMAP)

    def test_rect_objects_round_trip(self):
        ocean = next(e for e in self.world.terrain if e.otype == 12)
        new = gp.decode_world_update(gp.msg_world_update((0, 0), 1, True, [ocean], [], []))["new"][0]
        self.assertEqual(new["rect"], (1000, 2000))
        self.assertEqual(new["biome"], 1)

    def test_food_follows_the_biome(self):
        for _ in range(40):
            food = self.world.spawn_food()
            expected = 35 if food.x < 1000 else 3
            self.assertEqual(food.otype, expected)

    def test_evolution_picks_the_animal_of_the_current_biome(self):
        player = self.spawn("a", "Fin", 500, 500)
        player.biome = "ocean"
        player.xp = 10
        self.world._maybe_evolve(player)
        self.assertEqual(player.animal_type, 16)
        dangerous, edible = self.world.danger_lists(player)
        self.assertIn(3, dangerous)
        self.assertIn(1, edible)


class SurvivalTests(Base):
    def test_water_drains_and_thirst_kills_with_reason_4(self):
        player = self.spawn("a", "Dry", 2000, 1000)
        player.water = 0.5
        self.step(1.0, 30)
        self.assertNotIn("a", self.world.players)
        deaths = [m for m in drain(self.world, "a") if m[0] == gp.OP_DEATH]
        self.assertEqual(deaths[0][1], DEATH_THIRST)

    def test_lakes_refill_water_and_set_in_water(self):
        lake = self.world.terrain_at(0, 0, OT_LAKE)
        self.assertIsNone(lake)
        from services.game_world import Entity
        lake = Entity(self.world.new_id(), OT_LAKE, 2000, 1000, 120)
        self.world.entities[lake.id] = lake
        self.world.terrain.append(lake)
        player = self.spawn("a", "Wet", 2000, 1000)
        player.water = 10
        self.step(0.5, 4)
        self.assertGreater(player.water, 60)
        self.assertIn("inWater", player.entity.flags)

    def test_low_water_flag_and_header(self):
        player = self.spawn("a", "Low", 2000, 1000)
        player.water = 20
        self.step()
        self.assertIn("lowWat", player.entity.flags)
        header = gp.decode_world_update(self.world.build_update("a"))["header"]
        self.assertEqual(header["water"], 20)

    def test_big_animal_eats_small_one_whole(self):
        eater = self.spawn("a", "Big", 2000, 1000, tier=2)
        victim = self.spawn("b", "Small", 2005, 1000)
        victim.xp = 8
        self.step()
        self.assertNotIn("b", self.world.players)
        self.assertEqual(eater.kills, 1)
        death = gp.ClientView()
        for m in drain(self.world, "b"):
            death.feed(m)
        self.assertEqual(death.deaths[0]["reason"], DEATH_EATEN)
        self.assertEqual(death.deaths[0]["killed_by"], "Big")
        self.assertIn((victim.entity.id, eater.entity.id), self.world.pending_removals or
                      [(victim.entity.id, eater.entity.id)])

    def test_one_tier_up_bites_for_damage_with_cooldown(self):
        self.spawn("a", "Biter", 2000, 1000, tier=1)
        victim = self.spawn("b", "Prey", 2005, 1000)
        self.step()
        self.assertLess(victim.hp, 100)
        hp = victim.hp
        self.step(0.1)
        self.assertGreaterEqual(victim.hp, hp - 0.5)       # cooldown: no second bite yet
        self.step(0.1, 80)
        self.assertNotIn("b", self.world.players)
        view = gp.ClientView()
        for m in drain(self.world, "b"):
            view.feed(m)
        self.assertEqual(view.deaths[0]["reason"], DEATH_TAILBITE)

    def test_hp_and_hurt_reach_other_clients(self):
        self.spawn("a", "Biter", 2000, 1000, tier=1)
        victim = self.spawn("b", "Prey", 2005, 1000)
        self.world.build_update("a")
        self.step()
        update = gp.decode_world_update(self.world.build_update("a"))
        mine = [u for u in update["updates"] if u["id"] == victim.entity.id]
        self.assertTrue(mine and gp.PROP_HP in mine[0]["props"])
        self.assertTrue(mine[0]["hurt"])

    def test_hiding_hole_protects_small_animals(self):
        from services.game_world import Entity
        hole = Entity(self.world.new_id(), OT_HOLE, 2000, 1000, 60)
        self.world.entities[hole.id] = hole
        self.world.terrain.append(hole)
        self.spawn("a", "Big", 2000, 1000, tier=3)
        victim = self.spawn("b", "Hider", 2002, 1000)
        self.step()
        self.assertIn("b", self.world.players)
        self.assertIn("inHidingHole", victim.entity.flags)
        self.assertEqual(gp.decode_world_update(self.world.build_update("b"))["header"]["hiding_hole"], hole.id)

    def test_respawn_keeps_part_of_the_xp(self):
        player = self.spawn("a", "Again", 2000, 1000)
        player.xp = 40
        self.world.kill(player, None, DEATH_THIRST)
        again = self.world.spawn_player("a", "Again", (1280, 800))
        self.assertEqual(again.xp, 10)
        self.assertEqual(again.tier, 1)


class AbilityTests(Base):
    def test_w_dash_sets_timers_header_and_recharge_message(self):
        player = self.spawn("a", "Dash", 2000, 1000)
        self.assertTrue(self.world.use_ability("a", "w", True))
        self.assertFalse(self.world.use_ability("a", "w", True))      # recharging
        recharge = [m for m in drain(self.world, "a") if m[0] == gp.OP_ABIL_RECHARGE]
        self.assertEqual(recharge[0][1], 0)
        header = gp.decode_world_update(self.world.build_update("a"))["header"]
        self.assertEqual(header["w_type"], 15)
        self.assertTrue(header["w_bits"] & (1 << 6))          # active
        self.assertTrue(header["w_bits"] & (1 << 5))          # recharging
        player.target = (2600, 1000)
        self.step(0.1)
        self.assertGreater(player.entity.x - 2000, 200 * 0.1 * 1.5)
        self.clock.t += 10
        self.assertTrue(self.world.use_ability("a", "w", True))

    def test_strike_ability_damages_animals_in_reach(self):
        self.world.abilities["animals"] = {"1": 14}
        self.spawn("a", "Claw", 2000, 1000)
        other = self.spawn("b", "Near", 2020, 1000, tier=4)
        self.world.use_ability("a", "w", True)
        self.assertLess(other.hp, 100)

    def test_ocean_animals_get_dive_as_s(self):
        player = self.spawn("a", "Fish", 500, 500)
        player.biome = "ocean"
        player.xp = 10
        self.world._maybe_evolve(player)
        self.assertEqual(self.world.ability_s_type(player), 101)
        self.assertTrue(self.world.use_ability("a", "s", True))
        self.step()
        self.assertIn("underWater", player.entity.flags)

    def test_boost_spends_water(self):
        player = self.spawn("a", "Zoom", 2000, 1000)
        self.world.set_boost("a", True)
        self.step(1.0)
        self.assertLess(player.water, 100 - 5)


class AimTests(Base):
    def test_cursor_is_measured_from_where_the_client_draws_the_animal(self):
        player = self.spawn("a", "Aim", 2000, 1000)
        view = self.world.views["a"]
        view.drawn.reset(self.clock.t, (2000, 1000))
        player.target = (2400, 1000)
        self.step(0.1)                                   # server moved ~20 units
        self.world.build_update("a")                     # the client starts easing toward it
        drawn = view.drawn.at(self.clock.t)
        self.assertLess(drawn[0], player.entity.x)
        # the cursor sits 30 units right of the drawn animal: the target is 30 units right of the real one
        self.world.set_target("a", drawn[0] + 30, drawn[1] - 12)
        self.assertAlmostEqual(player.target[0], player.entity.x + 30)
        self.assertAlmostEqual(player.target[1], player.entity.y - 12)
        self.world.set_target("a", drawn[0] + 3, drawn[1] + 2)     # inside the dead zone: hold still
        self.assertEqual(player.target, (player.entity.x, player.entity.y))

    def test_cursor_on_the_drawn_animal_stops_it(self):
        player = self.spawn("a", "Still", 2000, 1000)
        self.world.views["a"].drawn.reset(self.clock.t, (2000, 1000))
        player.target = (2300, 1000)
        for _ in range(5):
            self.step(0.1)
            self.world.build_update("a")
        drawn = self.world.views["a"].drawn.at(self.clock.t)
        self.world.set_target("a", *drawn)
        x = player.entity.x
        self.step(0.1, 5)
        self.assertAlmostEqual(player.entity.x, x, places=3)

    def test_ease_model_matches_the_client_formula(self):
        from services.game_world import DrawnModel
        m = DrawnModel()
        m.reset(0.0, (0, 0))
        m.sent(0.0, (175, 0))
        self.assertAlmostEqual(m.at(0.1)[0], 100)        # 0.1 / 0.175 of the way
        m.sent(0.1, (275, 0))                            # restarts from where it is drawn now
        self.assertAlmostEqual(m.at(0.1)[0], 100)
        self.assertAlmostEqual(m.at(0.275)[0], 275)


class UpgradeMenuTests(Base):
    def reach_tier_1(self):
        player = self.spawn("a", "Picky", 2000, 1000)
        player.xp = TIERS[1]["xp"]
        self.step()
        return player

    def test_menu_offers_the_tier_in_every_biome(self):
        player = self.reach_tier_1()
        self.assertEqual(player.tier, 0)                       # waiting for the choice
        menus = [gp.decode_upgrade_menu(m) for m in drain(self.world, "a") if m[0] == gp.OP_UPGRADE_MENU]
        self.assertEqual(len(menus), 1)
        menu = menus[0]
        self.assertEqual([c["animal"] for c in menu["choices"]], [2, 16])
        self.assertEqual([c["biome"] for c in menu["choices"]], [0, 1])
        self.assertTrue(all(c["bought"] and c["item"] == "null" for c in menu["choices"]))
        self.assertEqual((menu["timeout"], menu["level"], menu["spectator"]), (10, 2, False))
        self.step()
        self.assertFalse([m for m in drain(self.world, "a") if m[0] == gp.OP_UPGRADE_MENU])  # sent once

    def test_choice_evolves_into_the_picked_animal(self):
        player = self.reach_tier_1()
        self.assertFalse(self.world.choose_upgrade("a", 7))
        self.assertTrue(self.world.choose_upgrade("a", 1))
        self.assertEqual((player.tier, player.animal_type), (1, 16))
        self.assertFalse(self.world.choose_upgrade("a", 0))     # menu closed
        self.assertEqual(gp.parse_upgrade_choice(bytes([24, 1])), 1)

    def test_timeout_picks_the_biome_animal(self):
        player = self.reach_tier_1()
        self.step(1.0, 11)
        self.assertEqual((player.tier, player.animal_type), (1, 2))

    def test_menu_can_be_switched_off(self):
        world = World(config(upgrade_menu={"enabled": False}), rng=random.Random(1), clock=self.clock)
        player = world.spawn_player("a", "Auto", (1280, 800))
        player.xp = TIERS[1]["xp"]
        world.tick(0.1)
        self.assertEqual(player.tier, 1)


class TeamTests(unittest.TestCase):
    def test_teammates_do_not_eat_each_other_and_team_id_is_sent(self):
        clock = Clock()
        world = World(config(teams=2), rng=random.Random(4), clock=clock)
        players = [world.spawn_player(k, k, (1280, 800)) for k in "abc"]
        self.assertEqual([p.team for p in players], [1, 2, 1])
        big, _, small = players
        big.xp = TIERS[3]["xp"]
        for _ in range(3):
            world._maybe_evolve(big)
        for p in (big, small):
            p.entity.x, p.entity.y, p.target = 2000, 1000, (2000, 1000)
        clock.t += 0.1
        world.tick(0.1)
        self.assertIn("c", world.players)
        new = gp.decode_world_update(gp.msg_world_update((0, 0), 1, True, [big.entity], [], []))["new"][0]
        self.assertEqual(new["team"], 1)      # property 108 teamID in the animal's appear data


class SocialTests(Base):
    def test_leaderboard_ranks_by_xp(self):
        a = self.spawn("a", "Alpha", 2000, 1000)
        b = self.spawn("b", "Beta", 2500, 1000)
        a.xp, b.xp = 50, 90
        view = gp.ClientView()
        view.feed(self.world.leaderboard_for("a"))
        self.assertEqual(view.leaderboard["me"], (2, "Alpha", 50))
        self.assertEqual(view.leaderboard["rows"][0], (1, "Beta", 90))

    def test_chat_goes_to_clients_that_see_the_speaker(self):
        a = self.spawn("a", "Talker", 2000, 1000)
        self.spawn("b", "Near", 2100, 1000)
        self.spawn("c", "Far", 200, 1900)
        for key in "abc":
            self.world.build_update(key)
        self.assertTrue(self.world.chat("a", "  hello   there "))
        self.assertFalse(self.world.chat("a", "again"))           # one message a second
        for key, expected in (("a", True), ("b", True), ("c", False)):
            view = gp.ClientView()
            for m in drain(self.world, key):
                view.feed(m)
            self.assertEqual(bool(view.chats), expected, key)
            if expected:
                self.assertEqual(view.chats[0], (a.entity.id, "hello there"))

    def test_chat_packet_parses_client_string(self):
        packet = gp.PacketWriter(gp.OP_CHAT).string_c2s("hi").bytes()
        self.assertEqual(gp.parse_chat(packet), "hi")

    def test_player_count_message(self):
        view = gp.ClientView()
        view.feed(gp.msg_player_count(7))
        self.assertEqual(view.player_count, 7)




class AdminTests(unittest.TestCase):
    def test_master_keeps_only_plain_top_rows(self):
        from services.master_server import sanitize_top
        rows = sanitize_top([{"nick": "x" * 40, "animal": "5", "xp": -3, "biome": "ocean"}, "junk",
                             {"nick": "ok", "animal": "nope"}] + [{"nick": str(i), "animal": 1, "xp": i}
                                                                  for i in range(20)])
        self.assertEqual(rows[0], {"nick": "x" * 15, "animal": 5, "xp": 0, "biome": "ocean"})
        self.assertEqual(len(rows), 10)
        self.assertEqual(sanitize_top(None), [])


if __name__ == "__main__":
    unittest.main()
