#!/usr/bin/env python3
"""
extract_object_layouts.py -- Phase 7 (task 30A): the appear layout of every object class.

Reads the gameplay evidence ledger (phase5/data/gameplay_evidence.json, written by
extract_gameplay_evidence.py) and writes services/data/object_layouts.json: for every object
type (and every sub-type the client registers a class for) the exact list of fields its class
reads in readCustomData_onNewlyVisible after the base fields, and the same for every animal type.

Rules:
  * the base reader (innerRad for object types 5, 9 and 13) is written by game_protocol itself;
  * a class that calls its super reader gets the super class's fields first, recursively;
  * a conditional read is left out: the server sends the value that makes the condition false
    (every such condition in this client tests a value read just before it for > 0 or == 1);
  * nested reads the syntax tree cannot follow (readInfo, readBaseData, readUpdatedProperty,
    readCrystalsInfo) come from OVERRIDES below, each checked by hand against the client and
    then proven by phase7_verify.py, which feeds every layout to the real client.

Each field is [op, name, default] or [op, name, default, condition]: op is UInt8 / UInt16 / UInt32 /
Int16 / String / BitGroup, name is the property the client stores it in (game_world sets some of
them), default is the value sent when the world does not set it, and condition names an earlier
field that must be non-zero for this one to be present.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
LEDGER = PROJECT / "phase5" / "data" / "gameplay_evidence.json"
OUTPUT = PROJECT / "services" / "data" / "object_layouts.json"
BASE_CLASS = "_0x16a69f"
ANIMAL_BASE = "_0x3447b6"
NESTED_OK = ("superClass.prototype.readCustomData_onNewlyVisi",)

# Hand-checked layouts for classes whose readers call helpers the ledger does not follow.
# Line numbers refer to the readable rebuild of the 2025-12-10 client.js.
OPTION_JSON = ('{"label":"","value":0,"color":"#FFFFFF","opacity":100,"hoverStroke":"","btnStroke":"",'
               '"enabled":1,"hotkey":""}')
OVERRIDES: dict[str, list] = {
    # Ice Monster (animal 72): readCrystalsInfo (L17560) = UInt8 crystal count, then per crystal Int16s
    "animal:72": [["UInt8", "crystalCount", 0]],
    # Spider webs 114 / 115: UInt16 startRad x100, then readInfo (L26189: UInt16 curRad x100, UInt16 x4,
    # UInt16 y x4, ...); 12 bytes in all, measured by phase7_verify.py --measure
    "object:114": [["UInt16", "this.startRad", 0], ["UInt16", "this.curRad", 0], ["Pad", "", 8]],
    "object:115": [["UInt16", "this.startRad", 0], ["UInt16", "this.curRad", 0], ["Pad", "", 8]],
    # 78 (L27624): UInt8 stoneIncentive + properties teamID, lastHurtByTeamID, ?, isDefended (UInt8 each),
    # 6 bytes measured
    "object:78": [["UInt8", "this.stoneIncentive", 0], ["UInt8", "this.teamID", 0], ["Pad", "", 4]],
    # 106 (L28112): three properties, 6 bytes measured
    "object:106": [["Pad", "", 6]],
    # 128:2 (L24408): readBaseData = 4 x UInt32 /100 (16 bytes); 128:5 (L24472): UInt32 stretch /100
    "object:128:2": [["UInt32", "base1_nx", 0], ["UInt32", "base1_ny", 0], ["UInt32", "base2_nx", 0],
                     ["UInt32", "base2_ny", 0]],
    "object:128:5": [["UInt32", "n_strech", 0]],
    # oasis water 100 (L20427): UInt8 isOasisWater, then UInt16 radius x10 only when it is 1
    "object:100": [["UInt8", "this.isOasisWater", 0], ["UInt16", "this.oasisRad10", 0, "this.isOasisWater"]],
    # 129 (L24249): UInt32 optionID, String JSON button description (JSON.parse runs on it)
    "object:129": [["UInt32", "this.optionID", 0], ["String", "_0x9ab38d", OPTION_JSON]],
    # 130 (L24309): String, String, UInt8, BitGroup (5 bools), UInt8 when the fifth bool is false
    "object:130": [["String", "_0x1e7ad3", ""], ["String", "_0x36c12d", ""], ["UInt8", "_0x974095", 0],
                   ["BitGroup", "_0x3e3292", []], ["UInt8", "_0x440332", 0]],
    # 152 (L27494): UInt32 playerID (nick String only when > 0), then two properties: 6 bytes measured
    "object:152": [["UInt32", "this.playerID", 0], ["Pad", "", 2]],
    # 154 (L27670): property hasImpact UInt8, property shadowDistance UInt16 x10
    "object:154": [["UInt8", "this.hasImpact", 0], ["UInt16", "this.shadowDistance", 0]],
    # animals outside the table (76, 89, 98: one UInt8 property; 103 sleigh: 26 bytes measured)
    "animal:76": [["Pad", "", 1]],
    "animal:89": [["Pad", "", 1]],
    "animal:98": [["Pad", "", 1]],
    "animal:103": [["UInt32", "this.santaID", 0], ["UInt8", "this.rowNumber", 0], ["UInt8", "this.isRudolph", 0],
                   ["UInt16", "this.startRad", 0], ["UInt16", "this.curRad", 0], ["Pad", "", 16]],
}

# Classes that replace worldUpd_readMsgNewlyVisible itself: after the type (and sub-type) the whole
# appear message is theirs. $id / $x4 / $y4 / $rad4 / $biome are filled from the object.
REPLACE: dict[str, list] = {
    # river current 40 (L24011)
    "object:40": [["UInt32", "$id", 0], ["UInt16", "$x4", 0], ["UInt16", "$y4", 0], ["UInt16", "this.rectW", 200],
                  ["UInt16", "this.rectH", 200], ["UInt8", "$biome", 0], ["UInt16", "this.clientBatchDrawID", 40],
                  ["UInt8", "this.specType", 0], ["UInt16", "this.riverStreamHeight", 0],
                  ["UInt8", "this.isFloatingRiver", 0], ["UInt16", "this.riverSize", 1000]],
    # 14:59 target marker (L27549): id, rad x4, x x4, y x4, hasTimer, isGreenTarget, targetText
    "object:14:59": [["UInt32", "$id", 0], ["UInt16", "$rad4", 0], ["UInt16", "$x4", 0], ["UInt16", "$y4", 0],
                     ["UInt8", "this.hasTimer", 0], ["UInt8", "this.isGreenTarget", 0],
                     ["String", "this.targetText", ""]],
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def field(read: dict) -> list:
    op = read["op"]
    default = "" if op == "String" else 0
    return [op, read.get("into") or "", default]


def effective(classes: dict, name: str, chain: list[str], stop: set[str]) -> tuple[list, list[str]]:
    """Fields a class reads after the base fields, and the nested calls nobody resolved."""
    record = classes.get(name, {}).get("readCustomData_onNewlyVisible")
    if not record or record["defined_in"] in stop:
        return [], []
    defined = record["defined_in"]
    unresolved = [c for c in record.get("nested_calls", []) if not any(ok in c for ok in NESTED_OK)]
    own = [field(r) for r in record.get("reads", []) if "conditional" not in r.get("flags", [])]
    fields: list = []
    if record.get("calls_super"):
        index = chain.index(defined) if defined in chain else -1
        parent = chain[index + 1] if 0 <= index < len(chain) - 1 else None
        if parent and parent not in stop:
            parent_fields, parent_unresolved = effective(classes, parent, chain, stop)
            fields += parent_fields
            unresolved += parent_unresolved
    return fields + own, unresolved


def build(ledger: dict) -> dict:
    classes = ledger["classes"]
    objects: dict[str, dict] = {}
    animals: dict[str, list] = {}
    review: list[str] = []
    for entry in ledger["registry"]:
        otype, subtype, name = entry["object_type"], entry["subtype"], entry["class"]
        chain = entry.get("chain") or classes.get(name, {}).get("chain", [name])
        if otype == 2:
            if subtype is None:
                continue
            key = f"animal:{subtype}"
            fields, unresolved = effective(classes, name, chain, {BASE_CLASS, ANIMAL_BASE})
            if key in OVERRIDES:
                fields, unresolved = OVERRIDES[key], []
            animals[str(subtype)] = fields
            if unresolved:
                review.append(f"{key} {name}: {unresolved}")
            continue
        key = f"object:{otype}" if subtype is None else f"object:{otype}:{subtype}"
        fields, unresolved = effective(classes, name, chain, {BASE_CLASS})
        if key in OVERRIDES:
            fields, unresolved = OVERRIDES[key], []
        slot = objects.setdefault(str(otype), {"default": [], "subtypes": {}})
        if key in REPLACE:
            fields, unresolved = REPLACE[key], []
            slot.setdefault("replace", {})["default" if subtype is None else str(subtype)] = True
        if subtype is None:
            slot["default"] = fields
        else:
            slot["subtypes"][str(subtype)] = fields
        if unresolved:
            review.append(f"{key} {name}: {unresolved}")
    for item in ledger["catalogue"]:
        objects.setdefault(str(item["object_type"]), {"default": [], "subtypes": {}})
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": str(LEDGER.relative_to(PROJECT)),
        "objects": dict(sorted(objects.items(), key=lambda kv: int(kv[0]))),
        "animals": dict(sorted(animals.items(), key=lambda kv: int(kv[0]))),
        "unresolved": review,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write services/data/object_layouts.json from the ledger.")
    parser.add_argument("--ledger", default=str(LEDGER))
    parser.add_argument("--output", default=str(OUTPUT))
    args = parser.parse_args(argv)
    data = build(load(Path(args.ledger)))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len(data['objects'])} object types, {len(data['animals'])} animal classes -> {out}")
    for line in data["unresolved"]:
        print("  review:", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
