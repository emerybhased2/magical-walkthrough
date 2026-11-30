#!/usr/bin/env python3
"""
decode_object_images.py -- every picture the archived client loads to draw each game object.

For every object type of the catalogue (and every sub-type the client registers a class for), in each of
the five biomes (some classes pick pictures by biome: caves, healing stones ...), this script places one
object next to the player in the real client (Chromium, frames delivered on the client's own game socket,
as in phase7_verify.py) and records the pictures the page requests while drawing it, with the gateway's
answer. Animal skins (skins/<biome>/<animal>/...) are left out: those are the game's characters and are
covered by decode_upgrade_images.py.

Output: phase7/data/object_images.json  {path: {status, object_types, biomes}} plus per-type rows
        phase7/OBJECT_IMAGES.md          the same as tables

    python localstack.py up && python decode_object_images.py
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))

from services import common, game_protocol as gp  # noqa: E402
from phase3_verify import sync_playwright  # noqa: E402
from phase7_verify import Game, Obj  # noqa: E402

DATA = PROJECT / "phase7" / "data" / "object_images.json"
REPORT = PROJECT / "phase7" / "OBJECT_IMAGES.md"
ANIMAL_SKIN = re.compile(r"^/assets/[st]/\d+/skins/(land|ocean|arctic|desert|volcano|forest)/")
BIOMES = {0: "land", 1: "ocean", 2: "arctic", 3: "volcano", 4: "desert"}


def cases() -> list[tuple[int, int, str]]:
    ledger = json.loads((PROJECT / "phase5" / "data" / "gameplay_evidence.json").read_text(encoding="utf-8"))
    out = []
    for item in ledger["catalogue"]:
        otype = item["object_type"]
        if otype == gp.OTYPE_ANIMAL:
            continue
        out.append((otype, 0, item["category"]))
        for sub in item.get("subtypes", []):
            out.append((otype, int(sub), item["category"]))
    return out


def main(argv=None) -> int:
    config = common.load_stack_config(None)
    if common.http_json("GET", f"http://127.0.0.1:{config['web']['port']}/__local/health")[0] != 200:
        print("error: the stack is not running (python localstack.py up)", file=sys.stderr)
        return 2
    todo = cases()
    paths: dict[str, dict] = {}
    per_type: dict[str, dict] = {}
    ids = iter(range(3_900_000_000, 3_999_000_000))
    with sync_playwright() as p:
        game = Game(p, config, nick="Catalogue")
        requests: list[tuple[str, int]] = []

        def on_response(resp):
            path = urlsplit(resp.url).path
            if path.endswith((".png", ".svg", ".webp", ".jpg", ".gif")) and not ANIMAL_SKIN.match(path):
                requests.append((path, resp.status))
        game.page.on("response", on_response)
        if not game.start():
            print("error: the client did not get in game", file=sys.stderr)
            return 1
        game.pump(2.0)
        background = {path for path, _ in requests}        # pictures the game had loaded already
        for otype, sub, category in todo:
            key = f"{otype}:{sub}" if sub else str(otype)
            row = per_type.setdefault(key, {"object_type": otype, "subtype": sub, "category": category,
                                            "pictures": {}})
            for biome in BIOMES:
                requests.clear()
                me = game.me() or {"x": 1000, "y": 1000}
                obj = Obj(next(ids), otype, me["x"] + 30, me["y"] + 20, 40, subtype=sub, biome=biome)
                game.deliver(gp.msg_world_update((me["x"], me["y"]), 1.4, True, [obj], [], []))
                game.pump(0.5)          # pictures load asynchronously; a short window misses some
                game.deliver(gp.msg_world_update((me["x"], me["y"]), 1.4, True, [], [], [(obj.id, None)]))
                for path, status in requests:
                    # a picture loads once per page, so the type that asked first gets it; pictures under
                    # gameobj/<n>/ belong to object n whoever asked first
                    m = re.search(r"/gameobj/(\d+)/", path)
                    owner = m.group(1) if m and m.group(1) in per_type else key
                    entry = paths.setdefault(path, {"status": status, "object_types": [], "biomes": []})
                    if owner not in entry["object_types"]:
                        entry["object_types"].append(owner)
                    per_type[owner]["pictures"].setdefault(path, status)
                    if owner != key:
                        continue
                    if key not in entry["object_types"]:
                        entry["object_types"].append(key)
                    if BIOMES[biome] not in entry["biomes"]:
                        entry["biomes"].append(BIOMES[biome])
                    row["pictures"].setdefault(path, status)
        # pictures that were already loaded by the game before the run belong to the types that use them
        for path in background:
            paths.setdefault(path, {"status": 200, "object_types": [], "biomes": [], "loaded_by_game": True})
        game.close()
    # runs see different subsets (pictures load asynchronously, once per page): keep the union of all runs,
    # with the newest status for each picture (re-checked against the gateway now)
    try:
        before = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {}
    for path, entry in before.get("pictures", {}).items():
        if path not in paths:
            paths[path] = entry
    for key, row in before.get("object_types", {}).items():
        for path, status in row.get("pictures", {}).items():
            per_type.setdefault(key, row)["pictures"].setdefault(path, status)
    origin = f"http://127.0.0.1:{config['web']['port']}"
    for path, entry in paths.items():
        try:
            entry["status"] = common.http_raw("HEAD", origin + path)[0]
        except OSError:
            pass
    for row in per_type.values():
        for path in row["pictures"]:
            row["pictures"][path] = paths.get(path, {}).get("status", row["pictures"][path])
    # only pictures some object asked for count (page pictures loaded before the run, such as the menu's
    # how-to-play image, are listed but are not object pictures)
    missing = sorted(p for p, e in paths.items() if e["status"] != 200 and e.get("object_types"))
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "client": "2025-12-10", "pictures": dict(sorted(paths.items())),
                                "object_types": per_type,
                                "summary": {"object_types": len(per_type), "pictures": len(paths),
                                            "missing": len(missing)}}, indent=1) + "\n", encoding="utf-8")
    lines = ["# Object pictures (decoded in the archived client)", "",
             "Every picture the real client requested while drawing each object type (one object per biome), "
             "with the gateway's answer at the time of the run. Animal skins are listed in UPGRADE_IMAGES.md. "
             "Generated by `decode_object_images.py`; `make_object_images.py` draws the missing ones.", "",
             f"{len(per_type)} object types / sub-types, {len(paths)} distinct pictures, {len(missing)} not served "
             "at the time of the run.", "", "| Object | Category | Pictures |", "|---|---|---|"]
    for key, row in per_type.items():
        cells = "<br>".join(f"`{path}` {status}" for path, status in sorted(row["pictures"].items()))
        lines.append(f"| {key} | {row['category']} | {cells or '(drawn by code)'} |")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(per_type)} object types, {len(paths)} pictures, {len(missing)} missing -> "
          f"{DATA.relative_to(PROJECT)}, {REPORT.relative_to(PROJECT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
