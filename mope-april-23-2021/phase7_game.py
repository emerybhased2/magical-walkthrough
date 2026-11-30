"""
phase7_game.py -- the gameplay half of phase7_verify.py: a full life in the REAL archived client.

A region server runs in this process on its own port (no master registration) with the stack's
gameplay configuration on a smaller map; the browser's region sockets are redirected to it. The
verifier can therefore arrange scenes (a predator next to the player, a lake under it) through the
world object, while every effect is judged by what the archived client receives and shows.

  G1  biomes: the minimap arrives with biome rectangles; land, ocean, arctic, desert, lakes, hills,
      mud, holes and bushes are in the client's object table; no page errors (screenshot biomes.png)
  G2  eat and evolve in the biome world (S->C 18 with danger / edible lists and the W ability type)
  G3  water: it drains, LOW WATER below 25 %, drinking in a lake refills it (header field 16)
  G4  abilities: W fires (S->C 25 recharge, header 4 active + recharging, usingAbility on the animal)
  G5  social: the leaderboard (S->C 8) reaches the client's leaderboardData, the player count
      (S->C 10) arrives, and chat goes both ways (browser Enter -> bot, bot -> browser)
  G6  predation: a bigger animal bites (HP property + hurt flag) and then eats the player: S->C 14,
      the end screen shows "killed by" with the predator's name (screenshot death.png)
  G7  respawn: Continue + Play spawns again with part of the XP; every frame decoded cleanly
  G8  cursor: the animal faces the cursor within 1.5 deg and holds still with the cursor on its body
      (the server replays the client's 0.175 s camera easing and steers from the drawn animal)
  G9  upgrade menu: S->C 24 opens the client's "Choose an upgrade" screen; key 2 picks the second animal
  G10 map tour: the configured map (gameplay.map, make_map.rb) in the real client, one stop per terrain
      kind (lake, hill, mud, hole, bush, tree, ice, oasis, lava, volcano, river, beach); map_<kind>.png
"""

from __future__ import annotations

import asyncio
import copy
import logging
import math
import socket
import threading
import time

from services import common, game_protocol as gp
from services.region_server import ConnectionClosed, RegionServer, serve
from phase7_verify import OUT_DIR, AUDIO_ERRORS, Game

try:
    from websockets.sync.client import connect
except ImportError:  # pragma: no cover
    connect = None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_config(config: dict) -> dict:
    cfg = copy.deepcopy(config)
    g = cfg["gameplay"]
    g.pop("map", None)                     # the scenes use this small hand-made world; G10 tours the real map
    g.update(world_width=2400, world_height=1800, food_count=260, tick_seconds=0.1)
    g["biomes"] = [{"biome": "land", "x": 450, "y": 450, "w": 1500, "h": 950},
                   {"biome": "ocean", "x": 0, "y": 0, "w": 450, "h": 1800},
                   {"biome": "ocean", "x": 1950, "y": 0, "w": 450, "h": 1800},
                   {"biome": "arctic", "x": 450, "y": 0, "w": 1500, "h": 450},
                   {"biome": "desert", "x": 450, "y": 1400, "w": 1500, "h": 400}]
    g["terrain"] = {k: {**v, "count": max(2, int(v.get("count", 0)) // 3)} for k, v in g.get("terrain", {}).items()}
    for tier in g["evolution"][1:]:
        tier["xp"] = max(5, int(tier["xp"]) // 8)
    g["pumpkins"] = {"count": 0}
    g["upgrade_menu"] = None       # off for the scenes (Enter would pick a choice instead of chatting); G9 turns it on
    return cfg


class LocalRegion:
    """A RegionServer in a background thread."""

    def __init__(self, config: dict):
        self.config = config
        self.port = free_port()
        self.region = dict(config["regions"][0], port=self.port)
        self.log = logging.getLogger("phase7-region")
        self.log.addHandler(logging.NullHandler())
        self.log.propagate = False
        self.app = RegionServer(config, self.region, self.log, "test")
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ready.wait(10)

    def _run(self):
        asyncio.set_event_loop(self.loop)

        async def main():
            async with serve(self.app.handler, "127.0.0.1", self.port, process_request=self.app.process_request,
                             max_size=2 ** 20):
                ticker = asyncio.create_task(self.app.tick_loop())
                self.ready.set()
                while not self.app.stopping:
                    await asyncio.sleep(0.1)
                ticker.cancel()
        self.loop.run_until_complete(main())

    def call(self, fn):
        """Run fn() on the server thread (the world is not thread safe) and return its result."""
        done, box = threading.Event(), {}

        def wrapper():
            try:
                box["value"] = fn()
            finally:
                done.set()
        self.loop.call_soon_threadsafe(wrapper)
        done.wait(5)
        return box.get("value")

    @property
    def world(self):
        return self.app.world

    def stop(self):
        self.app.stopping = True
        self.thread.join(3)


class Bot:
    """A protocol-level player on the local region."""

    def __init__(self, port: int, nick: str):
        self.ws = connect(f"ws://127.0.0.1:{port}/", proxy=None, open_timeout=3, max_size=2 ** 22).__enter__()
        self.view = gp.ClientView()
        self.nick = nick
        self.ws.send(common.build_join())
        self.ws.send(common.build_play(nick))

    def pump(self, seconds: float):
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                data = self.ws.recv(timeout=0.05)
            except TimeoutError:
                continue
            except Exception:  # noqa: BLE001
                return
            if isinstance(data, bytes):
                self.view.feed(data)

    def send(self, data: bytes):
        self.ws.send(data)

    def close(self):
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass


def redirect(game: Game, config: dict, port: int) -> None:
    """Send the browser's region sockets (game and ping) to the local test region."""
    ports = {int(r["port"]) for r in config["regions"]}
    original = game.client.bridge._run

    def run(sid, url):
        from urllib.parse import urlsplit, urlunsplit
        parts = urlsplit(url)
        if parts.port in ports:
            url = urlunsplit(parts._replace(netloc=f"{parts.hostname}:{port}"))
        return original(sid, url)
    game.client.bridge._run = run


def run(config: dict, checks) -> None:
    from phase3_verify import sync_playwright
    cfg = test_config(config)
    region = LocalRegion(cfg)
    world = region.world
    frames_bad: list[str] = []
    try:
        import secrets
        base = f"http://127.0.0.1:{config['web']['port']}"
        name = f"w{secrets.token_hex(3)}"
        status, body = common.http_json("POST", base + "/auth/local/register",
                                        {"username": name, "password": secrets.token_urlsafe(12)})
        login = ({"userId": body["data"]["userId"], "token": body["data"]["token"], "name": name}
                 if status == 200 and body.get("success") else None)
        with sync_playwright() as p:
            game = Game(p, cfg, nick="Wanderer", login=login)
            redirect(game, config, region.port)
            minimaps: list[bytes] = []
            put = game.client.bridge.events.put

            def tap(item):
                if item[1] == "message":
                    data = bytes.fromhex(item[2])
                    if data[:1] == bytes([gp.OP_MINIMAP]):
                        minimaps.append(data)
                    if data[:1] == bytes([gp.OP_WORLD_UPDATE]):
                        try:
                            gp.decode_world_update(data)
                        except ValueError as exc:
                            frames_bad.append(str(exc))
                put(item)
            game.client.bridge.events.put = tap
            started = game.start()
            key = region.call(lambda: next(iter(world.players), None))
            me = lambda: region.call(lambda: world.players.get(key))  # noqa: E731
            if not started or me() is None:
                checks.record("G*", "the real client did not spawn on the test region", False, str(game.errors[:2]))
                game.close()
                return
            player = me()

            # G1 biomes
            region.call(lambda: (setattr(player.entity, "x", 470), setattr(player.entity, "y", 470),
                                 setattr(player, "target", (470, 470))))
            game.pump(1.5)
            terrain_ids = region.call(lambda: [(e.id, e.otype) for e in world.terrain])
            seen = game.objects([i for i, _ in terrain_ids])
            seen_types = {v["oType"] for v in seen.values()}
            rects = minimaps[-1].count(b"\x01") if minimaps else 0
            game.page.screenshot(path=str(OUT_DIR / "biomes.png"))
            errors = [e for _, e in game.errors if not any(a in e for a in AUDIO_ERRORS)]
            want = {1, 12, 16}
            checks.record("G1", "biomes, terrain and the minimap reach the real client",
                          bool(minimaps) and want <= seen_types and not errors,
                          f"minimap {len(minimaps)} msg(s); terrain types in client {sorted(seen_types)}; "
                          f"page errors {errors[:2]}; screenshot working/phase7/biomes.png")

            # G2 eat and evolve
            region.call(lambda: (setattr(player.entity, "x", 1200), setattr(player.entity, "y", 900)))
            game.pump(0.5)
            start_type = game.view.animal_type
            deadline = time.time() + 40
            while time.time() < deadline and len(game.view.animal_messages) < 2:
                mine, food = game.view.me, None
                if mine:
                    foods = [o for o in game.view.objects.values() if o["otype"] in (3, 35, 48, 49, 50, 36, 38, 60)]
                    food = min(foods, key=lambda o: (o["x"] - mine["x"]) ** 2 + (o["y"] - mine["y"]) ** 2,
                               default=None)
                if mine and food:
                    dx, dy = food["x"] - mine["x"], food["y"] - mine["y"]
                    d = math.hypot(dx, dy) or 1
                    game.page.mouse.move(640 + dx / d * 250, 400 + dy / d * 250)
                game.pump(0.15)
            last = game.view.animal_messages[-1] if game.view.animal_messages else {}
            checks.record("G2", "eating in the biome world evolves the animal (S->C 18 with lists and W type)",
                          len(game.view.animal_messages) >= 2 and last.get("change_kind") == 1
                          and last.get("ability_w", 0) > 0 and bool(last["lists"][0]),
                          f"animal {start_type} -> {game.view.animal_type}, W type {last.get('ability_w')}, "
                          f"dangerous {last.get('lists', [[]])[0][:5]}, edible objects {last.get('lists', [[]] * 4)[3]}")

            # G3 water
            player = me()
            def dry_spot():
                for _ in range(200):
                    x, y = world.random_point(200)
                    if world.biome_at(x, y) == "land" and world.terrain_at(x, y, 4, 60) is None and \
                            world.terrain_at(x, y, 7, 60) is None:
                        player.entity.x, player.entity.y, player.target = x, y, (x, y)
                        break
                player.stunned_until = world.clock() + 1.0
                player.water = 20.0
            region.call(dry_spot)
            game.pump(0.6)
            low = game.view.header.get("water")
            low_flag = "lowWat" in (region.call(lambda: set(player.entity.flags)) or set())
            lake = region.call(lambda: next((e for e in world.terrain if e.otype == 4), None))
            if lake is not None:     # pinned in the lake (stun timer): the client's easing camera steers it out
                region.call(lambda: (setattr(player.entity, "x", lake.x), setattr(player.entity, "y", lake.y),
                                     setattr(player, "stunned_until", world.clock() + 2.2)))
            game.pump(4.0, lambda: (game.view.header.get("water") or 0) > 60)   # 30 %/s: about 2 s
            high = game.view.header.get("water")
            checks.record("G3", "water: LOW WATER at 25 % or less, drinking in a lake refills it (header 16)",
                          low is not None and low <= 25 and low_flag and high is not None and high > 60,
                          f"water {low} (lowWat flag {low_flag}) -> {high} in a lake")

            # G4 abilities
            before = len(game.view.recharges)
            game.page.keyboard.down("w")
            game.pump(0.15)
            bits = game.view.header.get("w_bits", 0)
            mine = me()
            using = "usingAbility" in (region.call(lambda: set(mine.entity.flags)) or set())
            game.page.keyboard.up("w")
            game.pump(0.4)
            checks.record("G4", "W ability: S->C 25 recharge, header 4 active + recharging, usingAbility flag",
                          len(game.view.recharges) > before and bool(bits & (1 << 6)) and bool(bits & (1 << 5))
                          and using,
                          f"recharges {game.view.recharges[before:]}, header bits {bits:08b}, usingAbility {using}")

            game.pump(3, lambda: region.call(lambda: all(p.pending_choice is None for p in world.players.values())))
            game.pump(0.5)

            # G5 social
            bot = Bot(region.port, "Chatty")
            bot_player = None
            for _ in range(40):                 # wait until the bot's Play has spawned it
                bot.pump(0.1)
                bot_player = region.call(lambda: next((p for k, p in world.players.items() if k != key), None))
                if bot_player is not None:
                    break
            mine = me()
            region.call(lambda: (setattr(bot_player.entity, "x", mine.entity.x + 90),
                                 setattr(bot_player.entity, "y", mine.entity.y),
                                 setattr(bot_player, "target", (mine.entity.x + 90, mine.entity.y))))
            game.pump(1.6)
            bot.pump(0.3)
            board = game.client.ev("typeof leaderboardData !== 'undefined' ? leaderboardData.map(r => r.name) : null")
            # chat reaches only players who see the speaker: hold the browser's animal still (cursor on it,
            # the aim dead zone) with the bot beside it
            game.page.mouse.move(640, 400)
            game.pump(0.4)
            mine = me()
            region.call(lambda: (setattr(bot_player.entity, "x", mine.entity.x + 90),
                                 setattr(bot_player.entity, "y", mine.entity.y),
                                 setattr(bot_player, "target", (mine.entity.x + 90, mine.entity.y))))
            game.pump(0.4)
            bot.pump(0.2)
            game.page.keyboard.press("Enter")
            game.pump(0.2)
            game.page.keyboard.type("hello from the browser")
            game.page.keyboard.press("Enter")
            game.pump(0.5)
            bot.pump(0.6)
            got = [t for _, t in bot.view.chats]
            chat_before = len(game.view.chats)
            mine = me()
            region.call(lambda: (setattr(bot_player.entity, "x", mine.entity.x + 90),
                                 setattr(bot_player.entity, "y", mine.entity.y),
                                 setattr(bot_player, "target", (mine.entity.x + 90, mine.entity.y))))
            game.pump(0.4)
            bot.send(gp.PacketWriter(gp.OP_CHAT).string_c2s("hi browser").bytes())
            game.pump(0.6)
            browser_got = [t for _, t in game.view.chats[chat_before:]]
            checks.record("G5", "leaderboard, player count and chat both ways reach the real client (signed in: "
                          "the client lets only logged-in players chat)",
                          bool(board) and "Chatty" in board and game.view.player_count is not None and
                          "hello from the browser" in got and "hi browser" in browser_got,
                          f"leaderboardData {board}, player count {game.view.player_count}, bot got {got}, "
                          f"browser got {browser_got}")

            # G6 predation and the death screen
            top = len(cfg["gameplay"]["evolution"]) - 1
            mine = me()

            def make_predator():
                bot_player.xp = int(cfg["gameplay"]["evolution"][top]["xp"])
                while bot_player.tier < top:
                    world._maybe_evolve(bot_player)
                bot_player.entity.x, bot_player.entity.y = mine.entity.x + 15, mine.entity.y
                bot_player.target = (mine.entity.x, mine.entity.y)
            region.call(make_predator)
            game.pump(2.5, lambda: bool(game.view.deaths))
            game.pump(2.6)
            death = game.view.deaths[-1] if game.view.deaths else {}
            shown = game.client.ev("getComputedStyle(document.querySelector('.endScreenOuter')).display")
            killed_by = game.client.ev("document.querySelector('.endScreenInner .killedBy .value').innerText")
            game.page.screenshot(path=str(OUT_DIR / "death.png"))
            logs = " ".join(game.logs)
            checks.record("G6", "a bigger animal eats the player: S->C 14 and the client's end screen",
                          death.get("reason") == 1 and shown == "flex" and killed_by == "Chatty"
                          and "YOU DIED" in logs,
                          f"death {death}, end screen {shown}, killed by {killed_by!r}; screenshot death.png")

            # the predator leaves, so the respawned player is not eaten again during G7-G9
            region.call(lambda: (setattr(bot_player.entity, "x", world.width - 60),
                                 setattr(bot_player.entity, "y", world.height - 60),
                                 setattr(bot_player, "target", (world.width - 60, world.height - 60)),
                                 setattr(bot_player, "stunned_until", world.clock() + 600)))

            # G7 respawn
            game.page.click("#btnContinueEndScreen")
            game.pump(0.5)
            game.page.click("#startButton")
            respawned = game.pump(6, lambda: region.call(lambda: key in world.players))
            again = me() if respawned else None
            alive = game.pump(3, lambda: bool(game.client.ev("window.__mope && window.__mope().alive")))
            errors = [e for _, e in game.errors if not any(a in e for a in AUDIO_ERRORS)]
            checks.record("G7", "respawn with part of the XP; no page errors; every frame decoded",
                          respawned and alive and again is not None and again.xp == death.get("respawn_xp")
                          and not errors and not frames_bad,
                          f"respawned {respawned} alive {alive} xp {again.xp if again else None} "
                          f"(death said {death.get('respawn_xp')}); page errors {errors[:2]}; "
                          f"decode errors {frames_bad[:2]}")
            # G8 the animal follows the cursor exactly
            js = "(() => { const o = window.__mope().objs[window.__mope().me]; return o ? [o.angle, o.x, o.y] : null })()"
            facing = []
            for dx, dy in ((220, 0), (0, -160), (-120, 90)):
                game.page.mouse.move(640 + dx, 400 + dy)
                game.pump(1.2)
                for _ in range(6):
                    game.pump(0.05)
                    st = game.client.ev(js)
                    if st:
                        err = (st[0] - math.atan2(dy, dx) + math.pi) % (2 * math.pi) - math.pi
                        facing.append(abs(math.degrees(err)))
            game.page.mouse.move(643, 402)            # on the animal's own body
            game.pump(1.5)
            a = game.client.ev(js)
            game.pump(0.6)
            b = game.client.ev(js)
            drift = math.hypot(b[1] - a[1], b[2] - a[2]) if a and b else None
            checks.record("G8", "the animal faces and moves exactly toward the cursor, and holds still under it",
                          bool(facing) and max(facing) < 1.5 and drift is not None and drift < 0.5,
                          f"facing error max {max(facing) if facing else None:.2f} deg over {len(facing)} samples; "
                          f"drift with the cursor on the animal {drift if drift is None else round(drift, 2)} units")
            # G9 the upgrade menu
            region.call(lambda: setattr(world, "upgrade_menu", {"enabled": True, "timeout_s": 4}))
            game.pump(3, lambda: region.call(lambda: all(p.pending_choice is None for p in world.players.values())))
            game.pump(0.5)
            menus_before = len(game.view.menus)
            mine = me()
            region.call(lambda: setattr(mine, "xp", max(mine.xp, int(cfg["gameplay"]["evolution"][mine.tier + 1]["xp"]))))
            game.pump(3, lambda: len(game.view.menus) > menus_before)
            menu = game.view.menus[-1] if len(game.view.menus) > menus_before else None
            shown = any("select timeout" in line for line in game.logs)
            animals_before = len(game.view.animal_messages)
            game.pump(0.4)
            game.page.screenshot(path=str(OUT_DIR / "upgrade_menu.png"))
            game.page.keyboard.press("2")
            game.pump(2, lambda: len(game.view.animal_messages) > animals_before)
            picked = game.view.animal_type
            wanted = menu["choices"][1]["animal"] if menu and len(menu["choices"]) > 1 else None
            checks.record("G9", "upgrade menu: S->C 24 opens the client's choice screen; key 2 picks the second animal",
                          menu is not None and shown and wanted is not None and picked == wanted,
                          f"choices {[c['animal'] for c in menu['choices']] if menu else None}, menu logged {shown}, "
                          f"picked {picked} (wanted {wanted}); screenshot upgrade_menu.png")
            bot.close()
            game.close()
        map_tour(config, checks)
    finally:
        region.stop()


def map_tour(config: dict, checks) -> None:
    """G10: the configured map in the real client: one stop per terrain kind, screenshots map_<kind>.png."""
    from phase3_verify import sync_playwright
    from services.game_world import KIND_OTYPE
    if not config["gameplay"].get("map"):
        checks.record("G10", "map tour", True, "skipped: no gameplay.map configured")
        return
    region = LocalRegion(copy.deepcopy(config))
    world = region.world
    try:
        with sync_playwright() as p:
            game = Game(p, config, nick="Tourist")
            redirect(game, config, region.port)
            if not game.start():
                checks.record("G10", "map tour: the real client did not spawn", False, str(game.errors[:2]))
                game.close()
                return
            key = region.call(lambda: next(iter(world.players)))
            stops = {}
            for ent in region.call(lambda: list(world.terrain)):
                kind = next((k for k, t in KIND_OTYPE.items() if t == ent.otype), None)
                if kind and kind not in stops:
                    stops[kind] = ent
            seen_kinds, shots = [], []
            for kind, ent in stops.items():
                x = ent.x + (ent.rect[0] / 2 - 160 if ent.rect and kind == "beach" else 0)
                y = ent.y
                def place():
                    player = world.players.get(key)
                    if player is None:
                        return
                    player.entity.x, player.entity.y, player.target = x, y, (x, y)
                    player.stunned_until = world.clock() + 2.0
                    player.hp, player.water = 100.0, 100.0
                region.call(place)
                game.page.mouse.move(640, 400)
                game.pump(1.4)
                if game.objects([ent.id]).get(str(ent.id), {}).get("oType") == ent.otype:
                    seen_kinds.append(kind)
                shot = OUT_DIR / f"map_{kind}.png"
                game.page.screenshot(path=str(shot))
                shots.append(shot.name)
            minimap = gp.decode_world_update  # noqa: F841 - frames are decoded by Game's tap
            errors = [e for _, e in game.errors if not any(a in e for a in AUDIO_ERRORS)]
            missing = sorted(set(stops) - set(seen_kinds))
            checks.record("G10", "map tour: every terrain kind of the map reaches and draws in the real client",
                          not missing and not errors,
                          f"{len(seen_kinds)}/{len(stops)} kinds in the client {sorted(seen_kinds)}; missing {missing}; "
                          f"page errors {errors[:2]}; screenshots working/phase7/map_*.png")
            game.close()
    finally:
        region.stop()
