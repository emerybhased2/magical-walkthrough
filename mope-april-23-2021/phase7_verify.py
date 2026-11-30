#!/usr/bin/env python3
"""
phase7_verify.py -- Phase 7 checks: full gameplay reconstruction against the REAL archived client.

The served client.js is patched in the browser only (never on disk): the world-update reader
_0x7394b3 records each packet reader it parses, and window.__mope() reports the client's object
table, its own object id and whether it is alive. Frames are then delivered on the client's own
game socket, so the client's own reader code is the judge.

  R1  every object type and every registered sub-type class parses its appear layout exactly:
      the reader ends on the last byte and a sentinel object after it keeps its id and position
  R2  every animal class (all 114 registered animal types) parses the same way
  R3  one of every object type and every animal of the table are drawn together for 2 s with no
      page errors (screenshots working/phase7/objects.png, animals.png)
  R4  every object of the configured map (gameplay.map) and one of each food, with the field values the
      world really sends (conditional fields such as the oasis radius switch on), parses exactly
  (survival, abilities, biomes and social checks: see the S/A/B/C checks below)

  --measure  for each layout, also find by experiment how many zero bytes the class consumes
             (a zero tail makes every conditional read false), and print disagreements.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))

from services import common, game_protocol as gp  # noqa: E402
from phase3_verify import Checks, sync_playwright, launch_chromium  # noqa: E402

VERSION = "1.0.0"
AUDIO_ERRORS = ("no supported source", "The element has no supported sources", "play() request", "NotAllowedError")
OUT_DIR = PROJECT / "working" / "phase7"
PROBE_ANCHOR = "function _0x7394b3(_0x43db06){"
PROBE_JS = ("window.__mopeReaders=window.__mopeReaders||[];window.__mopeReaders.push(_0x43db06);"
            "if(window.__mopeReaders.length>40)window.__mopeReaders.shift();"
            "window.__mope=window.__mope||(()=>({objs:_0x1117a2,me:_0x1dc4d5,alive:_0x3e5556}));")
SENTINEL_TYPE = 3


class Obj:
    """A minimal object for gp.encode_new_object."""

    def __init__(self, oid, otype, x, y, rad=20.0, subtype=0, **extra):
        self.id, self.otype, self.x, self.y, self.rad, self.subtype = oid, otype, x, y, rad, subtype
        self.angle, self.biome, self.season, self.nick, self.species, self.sub_species = 0, 0, 1, "", 0, 0
        self.hurt, self.fields, self.flags = False, {}, set()
        for key, value in extra.items():
            setattr(self, key, value)


def patched_client(route):
    response = route.fetch()
    body = response.text()
    if PROBE_ANCHOR in body:
        body = body.replace(PROBE_ANCHOR, PROBE_ANCHOR + PROBE_JS, 1)
    route.fulfill(response=response, body=body, headers={**response.headers, "content-length": str(len(body.encode()))})


class Game:
    """The archived client in Chromium, in game on a real region, with frame injection."""

    def __init__(self, p, config: dict, nick: str = "Probe", login: dict | None = None):
        from phase4_verify import ClientPage
        self.config = config
        self.browser = launch_chromium(p, args=[f"--host-resolver-rules=MAP {config['public_host']} 127.0.0.1"])
        self.client = ClientPage(self.browser, config)
        self.page = self.client.page
        self.page.route("**/client.js*", patched_client)
        if login:   # the client keeps its login here and checks it with /auth/@me (phase4_verify.py B2)
            self.client.context.add_init_script(
                "try { localStorage.setItem('login_userId', %s); localStorage.setItem('login_passwordToken', %s);"
                " localStorage.setItem('login_name', %s); } catch (e) {}"
                % (json.dumps(login["userId"]), json.dumps(login["token"]), json.dumps(login["name"])))
        self.errors: list[tuple[float, str]] = []
        self.logs: list[str] = []
        self.view = gp.ClientView()
        self.game_sid = None
        self.sent: list[bytes] = []
        put = self.client.bridge.events.put

        def tap(item):
            if item[1] == "message":
                data = bytes.fromhex(item[2])
                if data[:1] and data[0] in (gp.OP_WORLD_UPDATE, gp.OP_YOUR_ANIMAL, gp.OP_GAME_SIZE):
                    self.game_sid = item[0]
                try:
                    self.view.feed(data)
                except ValueError:
                    pass
            put(item)
        self.client.bridge.events.put = tap
        self.page.on("pageerror", lambda e: self.errors.append((time.time(), str(e)[:300])))
        self.page.on("console", lambda m: self.logs.append(m.text[:200]))
        self.nick = nick

    def start(self) -> bool:
        self.client.goto("/")
        self.client.pump(8, lambda: self.client.ev(
            "getComputedStyle(document.getElementById('connecting')).display") == "none")
        self.page.fill("#nickInput", self.nick)
        self.page.click("#startButton")
        return self.client.pump(8, lambda: self.view.me is not None and self.game_sid is not None
                                and bool(self.client.ev("window.__mope && window.__mope().alive")))

    def pump(self, seconds: float, until=None):
        return self.client.pump(seconds, until)

    def deliver(self, frame: bytes) -> None:
        self.client.cdp.send("Runtime.evaluate", {"expression": f"__bridgeDeliver({self.game_sid}, 'message', "
                                                                f"{json.dumps(frame.hex())})"})

    def parsed(self, frame: bytes) -> dict | None:
        """The client's reader for this exact frame: where it stopped, and the byte length."""
        expr = ("(() => { const want = %s; for (const r of (window.__mopeReaders || [])) {"
                " const b = new Uint8Array(r.data.buffer, r.data.byteOffset, r.data.byteLength);"
                " if (b.length !== want.length / 2) continue; let hex = '';"
                " for (const x of b) hex += x.toString(16).padStart(2, '0');"
                " if (hex === want) return {offset: r.offset, length: b.length}; } return null; })()"
                % json.dumps(frame.hex()))
        return self.client.ev(expr)

    def objects(self, ids: list[int]) -> dict:
        expr = ("(() => { const o = window.__mope().objs; const out = {}; for (const id of %s) { const v = o[id];"
                " if (v) out[id] = {oType: v.oType, x: v.nx, y: v.ny, animalType: v.animalType, dead: !!v.dead}; }"
                " return out; })()" % json.dumps(ids))
        return self.client.ev(expr) or {}

    def me(self) -> dict | None:
        return self.view.me

    def close(self):
        self.browser.close()


def frame_for(game: Game, new=(), updates=(), removals=()) -> bytes:
    me = game.me() or {"x": 1000, "y": 1000}
    return gp.msg_world_update((me["x"], me["y"]), 1.4, True, list(new), list(updates), list(removals))


def conformance(game: Game, cases: list[tuple[str, Obj]], next_id) -> list[str]:
    """Deliver [object, sentinel] per case; return the failures."""
    failures = []
    me = game.me()
    for label, obj in cases:
        sentinel = Obj(next_id(), SENTINEL_TYPE, me["x"] + 37.25, me["y"] + 11.5, 9)
        frame = frame_for(game, new=[obj, sentinel])
        before = len(game.errors)
        game.deliver(frame)
        game.pump(0.03)
        reader = game.parsed(frame)
        seen = game.objects([obj.id, sentinel.id])
        s = seen.get(str(sentinel.id)) or {}
        o = seen.get(str(obj.id)) or {}
        problems = []
        if reader is None:
            problems.append("frame not parsed")
        elif reader["offset"] != reader["length"]:
            problems.append(f"reader stopped at {reader['offset']}/{reader['length']}")
        if o.get("oType") != obj.otype:
            problems.append(f"object type {o.get('oType')}")
        if s.get("oType") != SENTINEL_TYPE or abs((s.get("x") or 0) - sentinel.x) > 0.01:
            problems.append("sentinel misread")
        fresh = [e for _, e in game.errors[before:] if not any(a in e for a in AUDIO_ERRORS)
                 and "drawImage" not in e]       # drawing (and missing images) is R3's job; R1 judges parsing
        if fresh:
            problems.append("page error: " + fresh[-1][:120])
        if problems:
            failures.append(f"{label}: {', '.join(problems)}")
        game.deliver(frame_for(game, removals=[(obj.id, None), (sentinel.id, None)]))
        game.pump(0.01)
    return failures


def measure(game: Game, otype: int, subtype: int, animal: bool, next_id, limit: int = 48) -> int | None:
    """Smallest zero tail the class consumes exactly (None if no length up to `limit` fits)."""
    me = game.me()
    for k in range(limit + 1):
        if animal:
            obj = Obj(next_id(), gp.OTYPE_ANIMAL, me["x"] + 60, me["y"], 20, subtype=subtype, nick="m")
        else:
            obj = Obj(next_id(), otype, me["x"] + 60, me["y"], 20, subtype=subtype)
        sentinel = Obj(next_id(), SENTINEL_TYPE, me["x"] + 37.25, me["y"] + 11.5, 9)
        body = gp.encode_new_object(obj)
        layout = gp.animal_layout(subtype) if animal else gp.object_layout(otype, subtype)
        # strip the layout's own bytes and append k zero bytes instead
        w = gp.PacketWriter()
        gp.write_fields(w, layout, {})
        base = body[:len(body) - len(w.bytes())] + bytes(k)
        frame = bytearray(frame_for(game))
        # frame_for() with no objects ends in three UInt16 zero counts; rebuild it with ours
        header = bytes(frame[:-6])
        frame = header + (2).to_bytes(2, "big") + base + gp.encode_new_object(sentinel) + bytes(4)
        game.deliver(frame)
        game.pump(0.02)
        reader = game.parsed(frame)
        seen = game.objects([sentinel.id])
        ok = reader and reader["offset"] == reader["length"] and \
            (seen.get(str(sentinel.id)) or {}).get("oType") == SENTINEL_TYPE
        game.deliver(frame_for(game, removals=[(obj.id, None), (sentinel.id, None)]))
        if ok:
            return k
    return None


def layout_cases(next_id, me) -> tuple[list, list]:
    data = gp.layouts()
    objects, animals = [], []
    for key, slot in data["objects"].items():
        otype = int(key)
        if otype == gp.OTYPE_ANIMAL:
            continue
        objects.append((f"object {otype}", Obj(next_id(), otype, me["x"] + 50, me["y"] + 50, 20)))
        for sub in slot.get("subtypes", {}):
            objects.append((f"object {otype}:{sub}", Obj(next_id(), otype, me["x"] + 50, me["y"] + 50, 20,
                                                         subtype=int(sub))))
    for key in data["animals"]:
        animals.append((f"animal {key}", Obj(next_id(), gp.OTYPE_ANIMAL, me["x"] + 50, me["y"] + 50, 20,
                                             subtype=int(key), nick=f"a{key}", angle=90)))
    return objects, animals


def render_pass(game: Game, cases: list[tuple[str, Obj]], shot: Path) -> tuple[list[str], list[str]]:
    me = game.me()
    cols = max(1, int(math.sqrt(len(cases))) + 1)
    objs = []
    for index, (_, obj) in enumerate(cases):
        obj.x = me["x"] - 400 + (index % cols) * (800 / cols)
        obj.y = me["y"] - 250 + (index // cols) * (500 / cols)
        objs.append(obj)
    before = len(game.errors)
    game.deliver(frame_for(game, new=objs))
    game.pump(2.0)
    game.page.screenshot(path=str(shot))
    errors = [e for _, e in game.errors[before:] if not any(a in e for a in AUDIO_ERRORS)]
    seen = game.objects([o.id for o in objs])
    missing = [label for label, o in cases if (seen.get(str(o.id)) or {}).get("oType") != o.otype]
    game.deliver(frame_for(game, removals=[(o.id, None) for o in objs]))
    game.pump(0.2)
    return errors, missing


def reader_checks(config: dict, checks: Checks, do_measure: bool) -> None:
    counter = iter(range(4_000_000_000, 4_100_000_000))
    next_id = lambda: next(counter)  # noqa: E731
    with sync_playwright() as p:
        game = Game(p, config)
        if not game.start():
            checks.record("R*", "the real client did not get in game", False, f"errors {game.errors[:2]}")
            game.close()
            return
        me = game.me()
        objects, animals = layout_cases(next_id, me)
        failures = conformance(game, objects, next_id)
        object_failures = failures
        checks.record("R1", f"every object class parses its appear layout ({len(objects)} classes)", not failures,
                      "all exact" if not failures else f"{len(failures)} failed: {failures[:6]}")
        failures = conformance(game, animals, next_id)
        checks.record("R2", f"every animal class parses its appear layout ({len(animals)} classes)", not failures,
                      "all exact" if not failures else f"{len(failures)} failed: {failures[:6]}")
        # R4: the configured map's own objects, with the field values the world really sends
        import copy as _copy
        from services.game_world import World
        clock = [1000.0]
        world = World(config, clock=lambda: clock[0])
        for _ in range(40):                 # let lilypads, honeycomb, eggs, healing stones and fruit appear
            clock[0] += 5.0
            world.tick(0.1)
        egg = next((e for e in world.entities.values() if e.otype == 63), None)
        if egg is not None:                 # one golden egg (specType 1) for sure
            golden = _copy.copy(egg)
            golden.fields, golden.spec_type, golden.id = dict(egg.fields), 1, world.new_id()
            world.entities[golden.id] = golden
        here = game.me()
        samples, seen_food = [], set()
        for ent in list(world.terrain) + list(world.entities.values()):
            kind = (ent.otype, getattr(ent, "spec_type", 0))
            if ent in world.terrain or kind not in seen_food:
                seen_food.add(kind)
                obj = _copy.copy(ent)
                obj.fields = dict(ent.fields)
                obj.id, obj.x, obj.y = next_id(), here["x"] + 40, here["y"] + 40
                samples.append((f"map object {ent.otype}" + (f":{ent.subtype}" if ent.subtype else ""), obj))
        map_failures = conformance(game, samples, next_id)
        checks.record("R4", f"the map's own objects, with their real field values, parse exactly ({len(samples)} objects)",
                      not map_failures, "all exact" if not map_failures
                      else f"{len(map_failures)} failed: {map_failures[:6]}")
        failures += map_failures
        for line in object_failures + failures:
            print("   ", line)
        if do_measure:
            print("measuring the failed classes (zero tail the client consumes exactly):")
            failed = {line.split(":")[0] if line.count(":") < 2 or not line.split(":")[1].isdigit()
                      else ":".join(line.split(":")[:2]) for line in object_failures + failures}
            for label, obj in objects + animals:
                if label not in failed:
                    continue
                animal = obj.otype == gp.OTYPE_ANIMAL
                layout = gp.animal_layout(obj.subtype) if animal else gp.object_layout(obj.otype, obj.subtype)
                w = gp.PacketWriter()
                gp.write_fields(w, layout, {})
                print(f"    {label}: layout {len(w.bytes())} bytes, client consumes "
                      f"{measure(game, obj.otype, obj.subtype, animal, next_id)}")
        game.close()
        # R3 in a fresh page: the 175-class pass leaves UI objects (option buttons, arena state) behind
        game = Game(p, config, nick="Painter")
        if not game.start():
            checks.record("R3", "the real client did not get in game", False, f"errors {game.errors[:2]}")
            game.close()
            return
        objects, animals = layout_cases(next_id, game.me())
        table = {a["id"] for a in json.loads((PROJECT / "phase5" / "data" / "gameplay_evidence.json")
                                             .read_text(encoding="utf-8"))["animals"]}
        errors, missing = render_pass(game, [c for c in animals if c[1].subtype in table], OUT_DIR / "animals.png")
        more, gone = render_pass(game, [c for c in objects if ":" not in c[0]], OUT_DIR / "objects.png")
        errors, missing = errors + more, missing + gone
        checks.record("R3", "every object type and every table animal draws for 2 s without page errors",
                      not errors and not missing,
                      "all present, no page errors; screenshots working/phase7/objects.png, animals.png"
                      if not errors and not missing else f"{len(errors)} errors: {errors[:3]}; missing {missing[:6]}")
        game.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify Phase 7 (full gameplay) against the real client.")
    parser.add_argument("--config", default=str(common.DEFAULT_CONFIG))
    parser.add_argument("--measure", action="store_true", help="measure zero-tail lengths of every class")
    parser.add_argument("--only", choices=["readers", "game"], help="run one group of checks")
    parser.add_argument("--report", help="report path (default working/phase7/verify_report.json)")
    args = parser.parse_args(argv)
    config = common.load_stack_config(args.config)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if common.http_json("GET", f"http://127.0.0.1:{config['web']['port']}/__local/health")[0] != 200:
        print("error: the stack is not running (python localstack.py up)", file=sys.stderr)
        return 2
    checks = Checks()
    started = time.time()
    if args.only in (None, "readers"):
        print("Reader conformance (archived client)")
        try:
            reader_checks(config, checks, args.measure)
        except Exception as exc:  # noqa: BLE001
            checks.record("R*", "reader checks aborted", False, repr(exc)[:300])
    if args.only in (None, "game"):
        import phase7_game
        print("Gameplay (archived client and protocol clients)")
        try:
            phase7_game.run(config, checks)
        except Exception as exc:  # noqa: BLE001
            checks.record("G*", "gameplay checks aborted", False, repr(exc)[:300])
    passed = sum(1 for r in checks.results if r["ok"])
    report = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "verifier_version": VERSION,
              "seconds": round(time.time() - started, 1), "passed": passed,
              "failed": len(checks.results) - passed, "checks": checks.results}
    path = Path(args.report) if args.report else OUT_DIR / "verify_report.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(checks.results)} checks passed in {report['seconds']}s; report: {path}")
    return 0 if passed == len(checks.results) else 1


if __name__ == "__main__":
    sys.exit(main())
