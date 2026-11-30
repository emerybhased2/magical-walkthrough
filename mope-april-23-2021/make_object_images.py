#!/usr/bin/env python3
"""
make_object_images.py -- original stand-in pictures for objects whose images no archive holds.

The archived 2025-12-10 client draws these objects only from image files, and neither Arquivo.pt nor
Common Crawl captured them (images/data/coverage.json lists every one as "archived": false). Without
the files the objects are invisible in normal graphics, which matters once the map uses them.
This script draws simple, original pictures (flat shapes, nothing taken from the game) at the exact
paths the client asks for, into custom_assets/generated/assets/s/1/, which the web gateway serves as
its last asset fallback (config/local_stack.json -> web.asset_fallbacks). Archived files always win.

  food       img/<name>.png and img/<name>_e.png (the "_e" picture is used when the food is in your
             edible list, isEdibleOutlined L8236; drawn here with a bright edible ring), eggs (63, L7414)
             and img/healingStone[_ocean|_arctic].png (46, L7472)
  trees      gameobj/101/<banana|coco|fir|default>/trunk.png, canopy.png / canopy<biome>.png (L23619)
  anthill    img/desert/anthill/anthill.png (object 98, L7431)
  caves      gameobj/140/<biome>/cave_bottom.png and cave_top.png (object 140, L25896),
             gameobj/138/138.png (object 138, L25838)

    python make_object_images.py        # needs Pillow
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
OUT = PROJECT / "custom_assets" / "generated" / "assets" / "s" / "1"
SIZE = 256
EDIBLE_RING = (120, 255, 120, 255)


def canvas(size=SIZE):
    from PIL import Image
    return Image.new("RGBA", (size, size), (0, 0, 0, 0))


def draw(img):
    from PIL import ImageDraw
    return ImageDraw.Draw(img)


def disc(d, cx, cy, r, fill, outline=None, width=0):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=outline, width=width)


def edible(img):
    """The _e variant: the same picture inside a bright ring."""
    out = img.copy()
    d = draw(out)
    d.ellipse([6, 6, SIZE - 6, SIZE - 6], outline=EDIBLE_RING, width=10)
    return out


# -- food ---------------------------------------------------------------------------------------
def round_fruit(body, shine, leaf=None, stem=(110, 75, 35, 255), scale=0.34):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    disc(d, c, c + 8, SIZE * scale, body, (0, 0, 0, 90), 4)
    disc(d, c - SIZE * scale * 0.35, c - SIZE * scale * 0.25 + 8, SIZE * scale * 0.28, shine)
    d.line([c, c - SIZE * scale + 8, c + 6, c - SIZE * scale - 22], fill=stem, width=8)
    if leaf:
        d.ellipse([c + 6, c - SIZE * scale - 30, c + 48, c - SIZE * scale - 6], fill=leaf)
    return img


def berry_cluster(color, shine, n=6):
    img = canvas()
    d = draw(img)
    rng = random.Random(len(color) * 7 + n)
    c = SIZE / 2
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = c + math.cos(a) * SIZE * 0.17, c + math.sin(a) * SIZE * 0.17
        disc(d, x, y, SIZE * 0.13, color, (0, 0, 0, 80), 3)
        disc(d, x - 8, y - 8, SIZE * 0.04, shine)
    disc(d, c, c, SIZE * 0.13, color, (0, 0, 0, 80), 3)
    rng.random()
    return img


def star(color, inner=(255, 220, 160, 255), points=5):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    pts = []
    for i in range(points * 2):
        r = SIZE * (0.4 if i % 2 == 0 else 0.17)
        a = math.pi * i / points - math.pi / 2
        pts.append((c + math.cos(a) * r, c + math.sin(a) * r))
    d.polygon(pts, fill=color, outline=(0, 0, 0, 90))
    disc(d, c, c, SIZE * 0.06, inner)
    return img


def shell(color, ridge, spiral=False):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    if spiral:
        for i in range(5):
            disc(d, c + i * 6, c - i * 4, SIZE * (0.36 - i * 0.06), color if i % 2 == 0 else ridge, (0, 0, 0, 80), 3)
    else:
        d.pieslice([c - SIZE * 0.38, c - SIZE * 0.3, c + SIZE * 0.38, c + SIZE * 0.46], 180, 360, fill=color,
                   outline=(0, 0, 0, 90), width=4)
        for i in range(-3, 4):
            d.line([c, c + SIZE * 0.08, c + i * SIZE * 0.1, c - SIZE * 0.25], fill=ridge, width=5)
    return img


def weed(color, tip):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    for i in range(-2, 3):
        x0 = c + i * 26
        pts = [(x0 + 14 * math.sin(t / 3) + i * t * 0.8, c + 90 - t * 8) for t in range(22)]
        d.line(pts, fill=color, width=16, joint="curve")
        disc(d, *pts[-1], 10, tip)
    return img


def carrot():
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    d.polygon([(c - 34, c - 40), (c + 34, c - 40), (c, c + 100)], fill=(240, 130, 30, 255), outline=(0, 0, 0, 90))
    for i in range(3):
        d.line([c - 24, c - 10 + i * 30, c - 6, c - 6 + i * 30], fill=(200, 100, 20, 255), width=5)
    for dx in (-22, 0, 22):
        d.ellipse([c + dx - 12, c - 100, c + dx + 12, c - 36], fill=(70, 170, 50, 255))
    return img


def watermelon(slice_=False):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    if slice_:
        d.pieslice([c - 100, c - 60, c + 100, c + 140], 180, 360, fill=(60, 150, 50, 255))
        d.pieslice([c - 88, c - 48, c + 88, c + 128], 180, 360, fill=(240, 80, 90, 255))
        for i in range(6):
            disc(d, c - 60 + i * 24, c + 10 - (i % 2) * 18, 5, (40, 30, 30, 255))
    else:
        d.ellipse([c - 96, c - 74, c + 96, c + 74], fill=(60, 150, 50, 255), outline=(30, 90, 30, 255), width=5)
        for i in range(-3, 4):
            d.arc([c - 96 + abs(i) * 8, c - 74, c + 96 - abs(i) * 8, c + 74], 250 + i * 5, 290 - i * 5,
                  fill=(30, 100, 30, 255), width=6)
    return img


def banana():
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    d.arc([c - 90, c - 120, c + 90, c + 60], 20, 160, fill=(250, 215, 50, 255), width=40)
    d.arc([c - 70, c - 100, c + 70, c + 40], 30, 150, fill=(255, 235, 110, 255), width=12)
    return img


def meat():
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    d.ellipse([c - 80, c - 60, c + 60, c + 60], fill=(200, 70, 60, 255), outline=(120, 40, 30, 255), width=6)
    d.ellipse([c - 50, c - 34, c + 20, c + 26], fill=(235, 130, 120, 255))
    d.line([c + 40, c, c + 100, c - 40], fill=(245, 240, 225, 255), width=18)
    disc(d, c + 104, c - 46, 14, (245, 240, 225, 255))
    return img


def stone(base, glint):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    d.polygon([(c - 90, c + 20), (c - 50, c - 80), (c + 40, c - 95), (c + 95, c - 10), (c + 60, c + 85), (c - 40, c + 90)],
              fill=base, outline=(0, 0, 0, 90))
    d.polygon([(c - 40, c - 50), (c + 10, c - 70), (c + 30, c - 30), (c - 10, c - 10)], fill=glint)
    d.line([c - 12, c + 20, c + 32, c + 20], fill=(255, 255, 255, 230), width=10)    # a white cross: it heals
    d.line([c + 10, c - 2, c + 10, c + 42], fill=(255, 255, 255, 230), width=10)
    return img


def egg(shell, spots):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    d.ellipse([c - 70, c - 95, c + 70, c + 90], fill=shell, outline=(0, 0, 0, 80), width=4)
    for x, y, r in ((-25, -30, 12), (20, 10, 9), (-10, 40, 7), (30, -50, 6)):
        disc(d, c + x, c + y, r, spots)
    d.ellipse([c - 40, c - 70, c - 15, c - 35], fill=(255, 255, 255, 160))
    return img


FOOD = {
    "egg": lambda: egg((245, 240, 225, 255), (200, 185, 150, 255)),
    "goldenegg": lambda: egg((245, 200, 60, 255), (255, 235, 140, 255)),
    "seaweed": lambda: weed((40, 140, 60, 255), (80, 190, 90, 255)),
    "kelp": lambda: weed((90, 110, 30, 255), (140, 150, 50, 255)),
    "starfish": lambda: star((240, 120, 60, 255)),
    "clam": lambda: shell((220, 200, 230, 255), (170, 140, 190, 255)),
    "conch": lambda: shell((240, 190, 150, 255), (220, 150, 120, 255), spiral=True),
    "arcticNut": lambda: round_fruit((150, 100, 60, 255), (190, 150, 110, 255), scale=0.3),
    "cloudberry": lambda: berry_cluster((245, 170, 60, 255), (255, 220, 150, 255)),
    "rasp": lambda: berry_cluster((220, 40, 80, 255), (255, 150, 170, 255)),
    "carrot": carrot,
    "watermelon": watermelon,
    "watermelonSlice": lambda: watermelon(slice_=True),
    "banana": banana,
    "coconut": lambda: round_fruit((120, 80, 40, 255), (160, 120, 80, 255), scale=0.33),
    "pear": lambda: round_fruit((180, 210, 70, 255), (220, 240, 140, 255), leaf=(60, 150, 50, 255)),
    "meat": meat,
    "lillypad": lambda: round_fruit((50, 160, 70, 255), (90, 200, 100, 255), stem=(0, 0, 0, 0), scale=0.4),
    "honeycomb": lambda: star((240, 180, 40, 255), (255, 220, 120, 255), points=6),
}


# -- trees (object 101) -------------------------------------------------------------------------
def trunk(color=(120, 80, 40, 255), ring=(90, 58, 28, 255)):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    disc(d, c, c, SIZE * 0.36, color, ring, 6)
    for r in (0.24, 0.13):
        d.ellipse([c - SIZE * r, c - SIZE * r, c + SIZE * r, c + SIZE * r], outline=ring, width=4)
    return img


def leafy(dark, light, lobes=7, spread=0.27, lobe_r=0.2, centre_r=0.3):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    for i in range(lobes):
        a = 2 * math.pi * i / lobes
        disc(d, c + math.cos(a) * SIZE * spread, c + math.sin(a) * SIZE * spread, SIZE * lobe_r, dark)
    disc(d, c, c, SIZE * centre_r, dark)
    for i in range(lobes):
        a = 2 * math.pi * (i + 0.5) / lobes
        disc(d, c + math.cos(a) * SIZE * spread * 0.75, c + math.sin(a) * SIZE * spread * 0.75,
             SIZE * lobe_r * 0.7, light)
    disc(d, c, c, SIZE * centre_r * 0.6, light)
    return img


def fronds(dark, light, count=7):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    for i in range(count):
        a = 2 * math.pi * i / count
        for t in range(14):
            r = SIZE * (0.05 + 0.032 * t)
            w = SIZE * (0.075 - 0.004 * t)
            disc(d, c + math.cos(a) * r, c + math.sin(a) * r, w, dark if t % 3 else light)
    disc(d, c, c, SIZE * 0.08, (110, 75, 35, 255))
    return img


def trees() -> dict:
    biome_colours = {0: ((9, 153, 47, 255), (50, 205, 50, 255)), 1: ((26, 174, 49, 255), (50, 205, 50, 255)),
                     2: ((128, 128, 128, 255), (247, 247, 247, 255)), 3: ((165, 146, 21, 255), (230, 220, 150, 255)),
                     4: ((165, 146, 21, 255), (230, 220, 150, 255))}
    out = {
        "gameobj/101/banana/trunk.png": trunk(),
        "gameobj/101/banana/canopy.png": fronds((60, 170, 40, 255), (150, 210, 60, 255), count=8),
        "gameobj/101/coco/trunk.png": trunk((140, 100, 55, 255), (100, 70, 35, 255)),
        "gameobj/101/coco/canopy.png": fronds((20, 140, 50, 255), (70, 190, 70, 255), count=6),
        "gameobj/101/fir/trunk.png": trunk((100, 70, 40, 255), (70, 48, 25, 255)),
        "gameobj/101/fir/canopy.png": leafy((20, 90, 50, 255), (40, 130, 70, 255), lobes=9, spread=0.3, lobe_r=0.17),
        "gameobj/101/default/trunk.png": trunk(),
    }
    for biome, (dark, light) in biome_colours.items():
        out[f"gameobj/101/default/canopy{biome}.png"] = leafy(dark, light)
    return out


# -- desert: anthill and caves ----------------------------------------------------------------------
def anthill():
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    for i, col in enumerate([(170, 120, 60, 255), (190, 140, 75, 255), (205, 160, 90, 255)]):
        disc(d, c, c, SIZE * (0.42 - i * 0.1), col)
    disc(d, c, c, SIZE * 0.08, (60, 40, 25, 255))
    rng = random.Random(98)
    for _ in range(14):
        a, r = rng.uniform(0, 2 * math.pi), rng.uniform(SIZE * 0.12, SIZE * 0.38)
        disc(d, c + math.cos(a) * r, c + math.sin(a) * r, 4, (50, 30, 20, 255))
    return img


def cave(top: bool, rock, dark):
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    if top:      # the rock arch, drawn over animals
        d.pieslice([c - 120, c - 120, c + 120, c + 120], 200, 340, fill=rock)
        for i in range(5):
            disc(d, c - 80 + i * 40, c - 90 + abs(i - 2) * 10, 22, rock)
    else:        # the opening on the ground
        disc(d, c, c, 118, rock)
        disc(d, c, c + 10, 86, dark)
    return img


def caves() -> dict:
    colours = {0: ((140, 130, 110, 255), (50, 45, 40, 255)), 1: ((90, 110, 140, 255), (30, 40, 60, 255)),
               2: ((200, 205, 215, 255), (70, 80, 95, 255)), 3: ((110, 80, 60, 255), (40, 25, 20, 255)),
               4: ((185, 150, 90, 255), (70, 50, 30, 255))}
    out = {}
    for biome, (rock, dark) in colours.items():
        out[f"gameobj/140/{biome}/cave_bottom.png"] = cave(False, rock, dark)
        out[f"gameobj/140/{biome}/cave_top.png"] = cave(True, rock, dark)
    out["gameobj/138/138.png"] = igloo()
    return out


def igloo():
    """Object 138 (class _0x32fdd9, L25830 names it 'igloo'): a snow dome seen from above, entrance below."""
    img = canvas()
    d = draw(img)
    c = SIZE / 2
    disc(d, c, c, 110, (240, 246, 250, 255), (170, 190, 205, 255), 5)
    for r in (80, 50, 22):
        d.ellipse([c - r, c - r, c + r, c + r], outline=(185, 205, 220, 255), width=4)
    for i in range(12):
        a = 2 * math.pi * i / 12
        d.line([c + math.cos(a) * 22, c + math.sin(a) * 22, c + math.cos(a) * 110, c + math.sin(a) * 110],
               fill=(185, 205, 220, 255), width=3)
    d.rectangle([c - 26, c + 88, c + 26, c + 124], fill=(240, 246, 250, 255), outline=(170, 190, 205, 255), width=4)
    d.rectangle([c - 14, c + 100, c + 14, c + 124], fill=(60, 75, 95, 255))
    return img


def main() -> int:
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("error: pip install pillow", file=sys.stderr)
        return 2
    images = {}
    for name, make in FOOD.items():
        img = make()
        images[f"img/{name}.png"] = img
        images[f"img/{name}_e.png"] = edible(img)
    for suffix, base, glint in (("", (120, 160, 110, 255), (170, 210, 160, 255)),
                                ("_ocean", (90, 130, 170, 255), (150, 190, 220, 255)),
                                ("_arctic", (170, 190, 205, 255), (225, 235, 245, 255))):
        images[f"img/healingStone{suffix}.png"] = stone(base, glint)     # object 46, L7472
    images.update(trees())
    images["img/desert/anthill/anthill.png"] = anthill()
    images.update(caves())
    for rel, img in images.items():
        path = OUT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
    print(f"wrote {len(images)} images under {OUT.relative_to(PROJECT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
