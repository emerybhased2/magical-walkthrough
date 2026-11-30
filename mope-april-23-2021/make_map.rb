#!/usr/bin/env ruby
# frozen_string_literal: true

# make_map.rb -- generate an original map for the local server (Phase 7 maps).
#
# The map is our own design, built only from terrain the archived 2025-12-10 client can draw
# (phase7/README.md, "Maps"). The same seed and settings always give the same file, so a map can
# be generated, hand-edited and committed.
#
#   ruby make_map.rb                                  # config/maps/balanced.json (seed 2021)
#   ruby make_map.rb --seed 7 --name islands --ocean 0.22 --lakes 22 --out config/maps/islands.json
#   ruby make_map.rb --help
#
# Layout ("balanced"): ocean bands west and east with beaches on the shore, arctic across the top,
# desert across the bottom, land in the middle around a volcano, two rivers (one flowing south,
# one flowing east into the sea), lakes, hills, mud, hiding holes, berry bushes and fruit trees on
# land, lakes / ice / holes in the arctic, oases and hills in the desert, lava pools by the volcano.
#
# File format (read by services/game_world.py):
#   { "name", "seed", "width", "height",
#     "biomes":  [ {"biome": "land|ocean|arctic|desert", "x", "y", "w", "h"} ]   rectangles, later wins
#     "areas":   [ {"biome": "volcano", "x", "y", "r"} ]                         circular biome zones
#     "objects": [ {"kind": "lake|hill|mud|hole|bush|tree|ice|oasis|lava|volcano|dune|sand|cave|anthill|
#                   beehive|igloo|arcticano|fire|snowball|web|flytrap",
#                   "x", "y", "r", ...},
#                  {"kind": "river|beach", "x", "y", "w", "h", "flow": "up|down|left|right"} ]
#     "food":    {"total": n} }

require "json"
require "optparse"

opts = {
  seed: 2021, name: "balanced", width: 6400, height: 4800, ocean: 0.16, arctic: 0.27, desert: 0.27,
  lakes: 16, hills: 14, mud: 8, holes: 18, bushes: 22, trees: 10, ice: 8, oases: 5, lava: 5, food: 900,
  dunes: 9, sand: 12, caves: 5, anthills: 6, palms: 5, beehives: 6, igloos: 5, arcticanos: 2,
  flytraps: 6, webs: 8, fires: 4, snowballs: 8,
  out: nil
}
OptionParser.new do |o|
  o.banner = "usage: ruby make_map.rb [options]"
  o.on("--seed N", Integer, "random seed (default 2021)") { |v| opts[:seed] = v }
  o.on("--name NAME", "map name (default balanced)") { |v| opts[:name] = v }
  o.on("--width N", Integer, "world width (default 6400)") { |v| opts[:width] = v }
  o.on("--height N", Integer, "world height (default 4800)") { |v| opts[:height] = v }
  o.on("--ocean F", Float, "width of each ocean band, fraction of the width (0.16)") { |v| opts[:ocean] = v }
  o.on("--arctic F", Float, "arctic band, fraction of the height (0.27)") { |v| opts[:arctic] = v }
  o.on("--desert F", Float, "desert band, fraction of the height (0.27)") { |v| opts[:desert] = v }
  %i[lakes hills mud holes bushes trees ice oases lava food dunes sand caves anthills palms beehives igloos
     arcticanos flytraps webs fires snowballs].each do |key|
    o.on("--#{key} N", Integer, "how many #{key}") { |v| opts[key] = v }
  end
  o.on("--out PATH", "output file (default config/maps/<name>.json)") { |v| opts[:out] = v }
end.parse!

W = opts[:width]
H = opts[:height]
RNG = Random.new(opts[:seed])
abort "error: width and height must be 2000..12000" unless (2000..12_000).cover?(W) && (2000..12_000).cover?(H)

ocean_w = (W * opts[:ocean]).round
arctic_h = (H * opts[:arctic]).round
desert_h = (H * opts[:desert]).round
land_x0 = ocean_w
land_x1 = W - ocean_w
land_y0 = arctic_h
land_y1 = H - desert_h
center = [(land_x0 + land_x1) / 2, (land_y0 + land_y1) / 2]
volcano_r = [(land_y1 - land_y0) * 0.22, 420].min.round

biomes = [
  { biome: "land", x: land_x0, y: land_y0, w: land_x1 - land_x0, h: land_y1 - land_y0 },
  { biome: "arctic", x: land_x0, y: 0, w: land_x1 - land_x0, h: arctic_h },
  { biome: "desert", x: land_x0, y: land_y1, w: land_x1 - land_x0, h: desert_h },
  { biome: "ocean", x: 0, y: 0, w: ocean_w, h: H },
  { biome: "ocean", x: land_x1, y: 0, w: ocean_w, h: H }
]
areas = [{ biome: "volcano", x: center[0], y: center[1], r: volcano_r + 260 }]

objects = []
# beaches along both shores, on the land side
beach_w = 110
objects << { kind: "beach", x: land_x0, y: 0, w: beach_w, h: H }
objects << { kind: "beach", x: land_x1 - beach_w, y: 0, w: beach_w, h: H }
# rivers: one from the arctic down through the west of the land, one east into the sea
river_w = 150
rx = (land_x0 + (center[0] - land_x0) * 0.45).round
objects << { kind: "river", x: rx, y: land_y0 - 120, w: river_w, h: land_y1 - land_y0 + 240, flow: "down" }
ry = (center[1] + (land_y1 - center[1]) * 0.45).round
rx0 = center[0] + volcano_r + 300
objects << { kind: "river", x: rx0, y: ry, w: land_x1 - rx0, h: river_w, flow: "right" }
objects << { kind: "volcano", x: center[0], y: center[1], r: volcano_r }

def rect_hit?(obj, x, y, margin)
  x > obj[:x] - margin && x < obj[:x] + obj[:w] + margin && y > obj[:y] - margin && y < obj[:y] + obj[:h] + margin
end

def free?(objects, x, y, r)
  objects.none? do |o|
    if o[:w]
      next false if o[:kind] == "beach"
      rect_hit?(o, x, y, r + 40)
    else
      (o[:x] - x)**2 + (o[:y] - y)**2 < (o[:r] + r + 60)**2
    end
  end
end

# place `count` circles of radius rmin..rmax inside box, away from everything else
def scatter(objects, kind, count, box, rmin, rmax, extra = {})
  placed = 0
  tries = 0
  while placed < count && tries < count * 400
    tries += 1
    r = RNG.rand(rmin..rmax).round
    x = RNG.rand((box[0] + r + 30)..(box[2] - r - 30)).round
    y = RNG.rand((box[1] + r + 30)..(box[3] - r - 30)).round
    next unless free?(objects, x, y, r)
    next if box[4] && box[4].call(x, y, r) == false

    objects << { kind: kind, x: x, y: y, r: r }.merge(extra.respond_to?(:call) ? extra.call : extra)
    placed += 1
  end
  warn "  note: placed #{placed}/#{count} #{kind}" if placed < count
end

land = [land_x0 + beach_w, land_y0, land_x1 - beach_w, land_y1]
near_volcano = ->(x, y, r) { Math.hypot(x - center[0], y - center[1]) < volcano_r + 220 + r }
away_from_volcano = ->(x, y, r) { !near_volcano.call(x, y, r) }
around_volcano = [center[0] - volcano_r - 260, center[1] - volcano_r - 260,
                  center[0] + volcano_r + 260, center[1] + volcano_r + 260,
                  ->(x, y, r) { near_volcano.call(x, y, r) }]

scatter(objects, "lava", opts[:lava], around_volcano, 45, 75)
scatter(objects, "fire", opts[:fires], around_volcano, 30, 45)
land_box = land + [away_from_volcano]
scatter(objects, "lake", (opts[:lakes] * 0.6).round, land_box, 80, 140)
scatter(objects, "hill", (opts[:hills] * 0.65).round, land_box, 80, 130)
scatter(objects, "mud", opts[:mud], land_box, 60, 100)
scatter(objects, "hole", (opts[:holes] * 0.6).round, land_box, 34, 44)
scatter(objects, "bush", opts[:bushes], land_box, 38, 50)
fruits = [29, 32] # banana, pear on land; coconut palms grow in the desert (client object types)
scatter(objects, "tree", opts[:trees], land_box, 60, 80, -> { { food: fruits[RNG.rand(fruits.size)] } })
scatter(objects, "web", opts[:webs], land_box, 45, 65)

# beehives hang by the land trees (they drop honeycomb)
objects.select { |o| o[:kind] == "tree" }.first(opts[:beehives]).each do |tree|
  angle = RNG.rand * 2 * Math::PI
  objects << { kind: "beehive", x: (tree[:x] + Math.cos(angle) * (tree[:r] + 45)).round,
               y: (tree[:y] + Math.sin(angle) * (tree[:r] + 45)).round, r: 26 }
end

arctic = [land_x0, 0, land_x1, arctic_h - 40]
scatter(objects, "arcticano", opts[:arcticanos], arctic, 110, 150)
scatter(objects, "igloo", opts[:igloos], arctic, 60, 80)
scatter(objects, "snowball", opts[:snowballs], arctic, 25, 40)
scatter(objects, "lake", opts[:lakes] - (opts[:lakes] * 0.6).round, arctic, 80, 130)
scatter(objects, "ice", opts[:ice], arctic, 90, 150)
scatter(objects, "hole", (opts[:holes] * 0.25).round, arctic, 34, 44)

desert = [land_x0, land_y1 + 40, land_x1, H]
scatter(objects, "oasis", opts[:oases], desert, 90, 140)
scatter(objects, "cave", opts[:caves], desert, 70, 95)
scatter(objects, "dune", opts[:dunes], desert, 90, 150)
scatter(objects, "tree", opts[:palms], desert, 60, 80, { food: 30 })
scatter(objects, "anthill", opts[:anthills], desert, 40, 55)
scatter(objects, "sand", opts[:sand], desert, 55, 95)
scatter(objects, "flytrap", opts[:flytraps], desert, 40, 55)
scatter(objects, "hill", opts[:hills] - (opts[:hills] * 0.65).round, desert, 80, 130)
scatter(objects, "hole", opts[:holes] - (opts[:holes] * 0.6).round - (opts[:holes] * 0.25).round, desert, 34, 44)

map = {
  name: opts[:name], seed: opts[:seed], width: W, height: H,
  _comment: "Generated by make_map.rb (original layout, terrain types from the archived client). " \
            "Edit freely; services/game_world.py loads it via gameplay.map.",
  biomes: biomes, areas: areas, objects: objects, food: { total: opts[:food] }
}
out = opts[:out] || File.join(__dir__, "config", "maps", "#{opts[:name]}.json")
Dir.mkdir(File.dirname(out)) unless Dir.exist?(File.dirname(out))
File.write(out, JSON.pretty_generate(map) + "\n")
counts = objects.group_by { |o| o[:kind] }.transform_values(&:size)
puts "wrote #{out}: #{W}x#{H}, #{biomes.size} biome rectangles, #{objects.size} objects #{counts}"
