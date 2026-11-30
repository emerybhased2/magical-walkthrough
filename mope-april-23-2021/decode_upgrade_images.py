#!/usr/bin/env python3
"""
decode_upgrade_images.py -- which pictures the archived client's upgrade menu loads, per animal.

Each choice button of the upgrade menu (S->C 24, class _0x1db906 L1713) draws a real animal object of
that type (drawnAniObj). Its pictures come from the animal class's own getSkinName / getUpgradeImagePath
(L9736, L10542) and getSkinImagePath (L10714): ./assets/s/<season>/skins/<skin>.png plus any parts the
class draws (heads, wings, tails ...). Many classes override getSkinName, so instead of re-deriving the
paths, this script asks the real client: in Chromium it opens the menu once for every animal of the
animal table (one choice per menu, so every request belongs to one animal) and records each picture the
page requests and the gateway's answer.

Output: phase7/data/upgrade_images.json  {animal id: {name, requests: [{path, status, source}]}}
        phase7/UPGRADE_IMAGES.md          the same as a table
        working/phase7/upgrade_menu_<n>.png  screenshots of a few menus

    python localstack.py up && python decode_upgrade_images.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))

from services import common, game_protocol as gp  # noqa: E402
from phase3_verify import sync_playwright  # noqa: E402
from phase7_verify import Game, OUT_DIR  # noqa: E402

DATA = PROJECT / "phase7" / "data" / "upgrade_images.json"
REPORT = PROJECT / "phase7" / "UPGRADE_IMAGES.md"
BIOME_OF = {"land": 0, "ocean": 1, "arctic": 2, "volcano": 3, "desert": 4}


def animal_table() -> list[dict]:
    ledger = json.loads((PROJECT / "phase5" / "data" / "gameplay_evidence.json").read_text(encoding="utf-8"))
    return ledger["animals"]


def biome_guess(skin: str) -> int:
    for name, num in BIOME_OF.items():
        if skin.startswith(name + "/"):
            return num
    return 0


def main(argv=None) -> int:
    config = common.load_stack_config(None)
    if common.http_json("GET", f"http://127.0.0.1:{config['web']['port']}/__local/health")[0] != 200:
        print("error: the stack is not running (python localstack.py up)", file=sys.stderr)
        return 2
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    animals = animal_table()
    results: dict[str, dict] = {}
    with sync_playwright() as p:
        game = Game(p, config, nick="Decoder")
        requests: list[tuple[str, int, str]] = []

        def on_response(resp):
            path = urlsplit(resp.url).path
            # the menu draws animals only: keep skin pictures (assets/s/<season>/skins, themes assets/t/...);
            # the game world keeps loading food and terrain pictures in the background meanwhile
            if path.endswith((".png", ".svg", ".webp", ".jpg")) and ("/skins/" in path or path.startswith("/assets/t/")):
                requests.append((path, resp.status, resp.headers.get("x-local-source", "")))
        game.page.on("response", on_response)
        if not game.start():
            print("error: the client did not get in game", file=sys.stderr)
            return 1
        game.pump(1.5)
        preloaded = {}                  # pictures the game loaded before the menus (the player's own animal)
        for path, status, source in requests:
            preloaded.setdefault(path, (status, source))
        for index, animal in enumerate(animals):
            requests.clear()
            menu = gp.msg_upgrade_menu([{"animal": animal["id"], "biome": biome_guess(animal.get("skin", "")),
                                         "season": 1}], timeout=30, level=2)
            game.deliver(menu)
            game.pump(0.6)
            if index in (0, 20, 40):
                game.page.screenshot(path=str(OUT_DIR / f"upgrade_menu_{animal['id']}.png"))
            seen = {}
            for path, status, source in requests:
                seen.setdefault(path, (status, source))
            skin_dir = (animal.get("skin") or "").split("/")[-1]
            if not seen and skin_dir:   # the browser does not ask twice for a picture it already holds
                for path, answer in preloaded.items():
                    if f"/skins/" in path and f"/{skin_dir}/" in path:
                        seen[path] = (answer[0], (answer[1] + " " if answer[1] else "") + "(loaded earlier)")
            results[str(animal["id"])] = {
                "name": animal["name"], "skin": animal.get("skin"),
                "requests": [{"path": path, "status": status, "source": source}
                             for path, (status, source) in sorted(seen.items())]}
        # a four-way menu, as players see it
        four = [a for a in animals if a["id"] in (5, 18, 37, 44)]
        game.deliver(gp.msg_upgrade_menu([{"animal": a["id"], "biome": biome_guess(a.get("skin", "")), "season": 1}
                                          for a in four], timeout=30, level=5))
        game.pump(1.0)
        game.page.screenshot(path=str(OUT_DIR / "upgrade_menu_four.png"))
        game.close()

    found = sum(1 for r in results.values() for q in r["requests"] if q["status"] == 200)
    total = sum(len(r["requests"]) for r in results.values())
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "client": "2025-12-10", "animals": results,
                                "summary": {"animals": len(results), "requests": total, "served": found}},
                               indent=1) + "\n", encoding="utf-8")
    lines = ["# Upgrade-menu pictures (decoded in the archived client)", "",
             "Each row: the pictures the real client requested while drawing that animal's upgrade button, "
             "and the gateway's answer (200 = served from the snapshot / archive fallbacks, 404 = no archive "
             "holds it, so the client draws its plain coloured circle with eyes). Generated by "
             "`decode_upgrade_images.py`.", "",
             f"{len(results)} animals, {total} distinct picture requests, {found} served.", "",
             "| Id | Animal | Pictures requested |", "|---|---|---|"]
    for aid, row in results.items():
        cells = "<br>".join(f"`{q['path']}` {q['status']}" for q in row["requests"]) or "(none: drawn by code)"
        lines.append(f"| {aid} | {row['name']} | {cells} |")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(results)} animals, {total} picture requests, {found} served -> {DATA.relative_to(PROJECT)}, "
          f"{REPORT.relative_to(PROJECT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
