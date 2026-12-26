"""The centreline read from a wire's shapes when it has no record of one (RTE-10, ``route.centreline``), on hand-drawn
shapes: which wires are read, how wide, and what is refused.

    python3 -m unittest tests.route.test_centreline
"""

import unittest

from tests.power._util import needs_klayout

from klayout_tools import pdk as pdk_rules  # noqa: E402

T = pdk_rules.get("sky130A")


@needs_klayout
class TestRecover(unittest.TestCase):
    def read(self, *boxes, table=T):
        """(nodes as (layer, x, y) from the lower left end, width) of the wire of ``boxes`` (layer, x0, y0, x1, y1), in
        dbu; or why it isn't one."""
        import klayout.db as db
        from klayout_tools.route import centreline
        layout = db.Layout()
        layout.dbu = 0.001
        top = layout.create_cell("top")
        shapes = []
        for name, *box in boxes:
            li = layout.layer(*table.layer(name))
            shapes.append((li, top.shapes(li).insert(db.Box(*box))))
        try:
            nodes, width = centreline.recover(layout, table, shapes)
        except centreline.NotAWire as error:
            return str(error)
        out = [(name, p.x, p.y) for name, p in nodes]
        return min(out, out[::-1], key=lambda n: n[0][1:]), width

    def test_straight_and_bent(self):
        self.assertEqual(self.read(("met1", 0, 0, 5000, 140)), ([("met1", 70, 70), ("met1", 4930, 70)], None))
        self.assertEqual(self.read(("met1", 0, 0, 5000, 140), ("met1", 4860, 0, 5000, 3000)),
                         ([("met1", 70, 70), ("met1", 4930, 70), ("met1", 4930, 2930)], None))

    def test_wide(self):
        self.assertEqual(self.read(("met1", 0, 0, 5000, 600), ("met1", 4400, 0, 5000, 3000)),
                         ([("met1", 300, 300), ("met1", 4700, 300), ("met1", 4700, 2700)], 0.6))

    def test_through_vias(self):
        """met1, up to met2 and down onto metal that isn't the wire's own, with pads wider than the wire."""
        self.assertEqual(self.read(("met1", -70, -70, 3070, 70), ("met1", 2840, -160, 3160, 160),
                                   ("via", 2925, -75, 3075, 75),
                                   ("met2", 2840, -160, 3160, 160), ("met2", 2930, -70, 3070, 4070),
                                   ("met2", 2840, 3840, 3160, 4160), ("via2", 2900, 3900, 3100, 4100)),
                         ([("met1", 0, 0), ("met1", 3000, 0), ("met2", 3000, 0), ("met2", 3000, 4000),
                           ("met3", 3000, 4000)], None))

    def test_a_via_array_and_two_vias(self):
        """Cuts side by side are one via; cuts at both ends, both onto metal that isn't the wire's own, are two."""
        def cuts(*xs):
            return [("via", x, y, x + 150, y + 150) for x in xs for y in (140, 460)]
        strip = ("met2", 0, 0, 9000, 750)
        self.assertEqual(self.read(strip, *cuts(140, 460)),
                         ([("met1", 375, 375), ("met2", 375, 375), ("met2", 8625, 375)], 0.75))
        self.assertEqual(self.read(strip, *cuts(140, 460, 8390, 8710)),
                         ([("met1", 375, 375), ("met2", 375, 375), ("met2", 8625, 375), ("met1", 8625, 375)], 0.75))

    def test_an_area_patch_is_not_a_branch(self):
        """A patch beside the wire, as the router adds for the minimum area."""
        self.assertEqual(self.read(("met1", 0, 0, 1000, 140), ("met1", 300, 0, 600, 300)),
                         ([("met1", 70, 70), ("met1", 930, 70)], None))

    def test_pads_beside_the_line(self):
        """Pads at the ends, 45 nm off the wire: gf180mcuD's finger ties."""
        nodes, width = self.read(("metal1", -415, -8865, 415, -8635), ("metal1", -460, -8910, -225, -8680),
                                 ("metal1", 225, -8910, 460, -8680), table=pdk_rules.get("gf180mcuD"))
        self.assertEqual((nodes, width), ([("metal1", -300, -8750), ("metal1", 300, -8750)], None))

    def test_what_is_no_wire(self):
        strip = ("met1", 0, 0, 5000, 140)
        self.assertRegex(self.read(strip, ("met1", 2000, 0, 2140, 2000)), "branches")
        self.assertRegex(self.read(strip, ("met1", 4000, -200, 9000, 340)), "changes its width")
        self.assertRegex(self.read(strip, ("met1", 0, 0, 140, 3000), ("met1", 4860, 0, 5000, 3000),
                                   ("met1", 0, 2860, 5000, 3000)), "ring")
        self.assertRegex(self.read(strip, ("met1", 0, 3000, 5000, 3140)), "several parts")
        self.assertRegex(self.read(("met2", 0, 0, 9000, 320),
                                   *(("via", x, 85, x + 150, 235) for x in (100, 4000, 8000))), "more than two vias")

    def test_45_degrees(self):
        import klayout.db as db
        from klayout_tools.route import centreline
        layout = db.Layout()
        top = layout.create_cell("top")
        li = layout.layer(*T.layer("met1"))
        shape = top.shapes(li).insert(db.Path([db.Point(0, 0), db.Point(3000, 3000)], 200).polygon())
        with self.assertRaisesRegex(centreline.NotAWire, "right angles"):
            centreline.recover(layout, T, [(li, shape)])


if __name__ == "__main__":
    unittest.main()
