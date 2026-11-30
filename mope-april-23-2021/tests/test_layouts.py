"""Phase 7 task 30A: every object and animal layout encodes and decodes with no bytes left over.

The real-client proof is phase7_verify.py (R1, R2); these offline tests keep the encoder and the
Python decoder in step with services/data/object_layouts.json.
"""

import unittest

from services import game_protocol as gp
from services.common import PacketReader


class Obj:
    def __init__(self, oid, otype, subtype=0, **extra):
        self.id, self.otype, self.subtype = oid, otype, subtype
        self.x, self.y, self.rad, self.angle, self.biome, self.season = 120.5, 340.25, 22, 90, 0, 1
        self.nick, self.species, self.sub_species, self.hurt, self.fields, self.flags = "n", 0, 0, False, {}, set()
        for key, value in extra.items():
            setattr(self, key, value)


def cases():
    data = gp.layouts()
    oid = 100
    for key, slot in data["objects"].items():
        otype = int(key)
        if otype == gp.OTYPE_ANIMAL:
            continue
        oid += 1
        yield Obj(oid, otype)
        for sub in slot.get("subtypes", {}):
            oid += 1
            yield Obj(oid, otype, int(sub))
    for key in data["animals"]:
        oid += 1
        yield Obj(oid, gp.OTYPE_ANIMAL, int(key))


class LayoutTests(unittest.TestCase):
    def test_layout_file_covers_every_object_type_and_animal_class(self):
        data = gp.layouts()
        self.assertEqual(len(data["objects"]), 156)
        self.assertEqual(len(data["animals"]), 114)

    def test_every_class_round_trips_with_no_trailing_bytes(self):
        count = 0
        for obj in cases():
            with self.subTest(otype=obj.otype, subtype=obj.subtype):
                frame = gp.msg_world_update((100, 100), 1.4, True, [obj], [], [])
                decoded = gp.decode_world_update(frame)
                new = decoded["new"][0]
                self.assertEqual((new["otype"], new["id"]), (obj.otype, obj.id))
                self.assertAlmostEqual(new["x"], obj.x)
                count += 1
        self.assertGreater(count, 280)

    def test_whole_message_classes(self):
        self.assertTrue(gp.replaces_appear(40))
        self.assertTrue(gp.replaces_appear(14, 59))
        self.assertFalse(gp.replaces_appear(14, 62))

    def test_fields_are_written_by_name(self):
        lake = Obj(5, 10, fields={"this.n_LakeSize": 300, "this.isDeathLake": 1})
        new = gp.decode_world_update(gp.msg_world_update((0, 0), 1, True, [lake], [], []))["new"][0]
        self.assertEqual(new["fields"]["this.n_LakeSize"], 300)
        self.assertEqual(new["fields"]["this.isDeathLake"], 1)

    def test_animal_flags_by_name_and_unsafe_flags_dropped(self):
        ani = Obj(9, gp.OTYPE_ANIMAL, 4, flags={"lowWat", "inWater", "webStuck"})
        new = gp.decode_world_update(gp.msg_world_update((0, 0), 1, True, [ani], [], []))["new"][0]
        self.assertEqual(new["flags"], {"lowWat", "inWater"})

    def test_reader_mirrors_option_json_default(self):
        w = gp.PacketWriter()
        gp.write_fields(w, gp.object_layout(129), {})
        fields = gp.read_fields(PacketReader(w.bytes()), gp.object_layout(129))
        self.assertIn('"label"', fields["_0x9ab38d"])


if __name__ == "__main__":
    unittest.main()
