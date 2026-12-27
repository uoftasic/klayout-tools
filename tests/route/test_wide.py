"""Wires beside wide metal, and small holes (RTE-24), on both PDKs: from which width a layer's wide-metal spacing
counts, in the rule table and in the PDK's deck; that spacing kept from other nets' plates however far they reach, and
in the net's own metal, where gaps under it and holes under the minimum area are filled, or reported.

    python3 -m unittest tests.route.test_wide
"""

import os
import tempfile
import unittest

from tests.power._util import needs_klayout

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.verify import signoff  # noqa: E402

LAYERS = {"sky130A": "met3", "gf180mcuD": "metal1"}          # one with a wide-metal rule


def rules(pdk):
    """(table, layer, width, spacing, spacing beside wide metal, width that is wide), dbu."""
    table = pdk_rules.get(pdk)
    name = LAYERS[pdk]
    wide = table.rules[name + "_s_wide"]
    w, s = table.width_space(name)
    return (table, name) + tuple(int(round(v * 1000)) for v in (w, s, wide.value, wide.wide))


@needs_klayout
class TestWide(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        self.db = db

    def layout(self, table, name, *boxes):
        """A layout with ``boxes`` (dbu) on ``name``, and its router on that layer alone."""
        from klayout_tools import route
        ly = self.db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("top")
        for box in boxes:
            top.shapes(ly.layer(*table.layer(name))).insert(box)
        return ly, top, route.Router(ly, top, table, layers=[name])

    def distance(self, a, b):
        """The least distance (dbu, in steps of 5) between two Regions."""
        return next(d for d in range(5, 5000, 5) if a.separation_check(b, d + 1).count())

    def past(self, pdk, plate, solid):
        """The distance a wire keeps from the part ``solid`` (Box) of ``plate`` (Region) of another net on the way past
        its top edge, with metal of a third net above that leaves no more room than the spacing asks for."""
        from klayout_tools.schematic.terminals import Terminal
        table, name, w, s, s_wide, wide = rules(pdk)
        db, right, top = self.db, plate.bbox().right, plate.bbox().top
        up = 50                                                 # a grid step and what the grid is off by
        roof = db.Box(-300, top + s_wide + w + s + up, right + 300, top + s_wide + w + s + up + 300)
        y = top + s_wide + w // 2 + up // 2
        ends = [db.Box(x - 200, y - 200, x + 200, y + 200) for x in (-1500, right + 1500)]
        ly, cell, router = self.layout(table, name, *(p.bbox() for p in plate.decompose_trapezoids_to_region().each()),
                                       roof, *ends)
        terms = [Terminal("X", "A", name, b.center().to_dtype(0.001), b.to_dtype(0.001)) for b in ends]
        got = router.route(*terms, "A", insert=True)
        self.assertEqual(got.violations, [])
        return self.distance(got.shapes[name], db.Region(solid))

    def test_another_net_s_plate(self):
        """A plate counts as wide from the table's width on, by its whole size (the search window shows only a strip of
        it) and by its solid part (one with slots is cut into thin boxes)."""
        for pdk in LAYERS:
            _, _, _, s, s_wide, wide = rules(pdk)
            db, size = self.db, 2 * wide
            slots = db.Region([db.Box(0, y - 200, size - wide, y + 200) for y in range(1000, size - 500, 1000)])
            for what, box, cut, solid, least in (
                    ("solid", db.Box(0, 0, size, size), db.Region(), db.Box(0, 0, size, size), s_wide),
                    ("slotted", db.Box(0, 0, size, size), slots, db.Box(size - wide, 0, size, size), s_wide),
                    ("just wide", db.Box(0, 0, wide, wide), db.Region(), db.Box(0, 0, wide, wide), s_wide),
                    ("not wide", db.Box(0, 0, wide - 5, wide - 5), db.Region(), db.Box(0, 0, wide - 5, wide - 5), s)):
                with self.subTest(pdk=pdk, what=what):
                    self.assertGreaterEqual(self.past(pdk, db.Region(box) - cut, solid), least)

    def test_the_walls(self):
        """The distance the search itself keeps, from a plate that reaches out of the window."""
        for pdk in LAYERS:
            table, name, _, s, s_wide, wide = rules(pdk)
            for size, space in ((wide, s_wide), (wide - 5, s)):
                with self.subTest(pdk=pdk, size=size):
                    _, _, router = self.layout(table, name, self.db.Box(0, 0, size, size))
                    strip = self.db.Region(self.db.Box(0, size - 500, size, size))
                    walls = list(router._metal_walls(router.layers[0], strip))
                    self.assertEqual({wall.space for wall in walls}, {space})

    def test_the_net_s_own_plate(self):
        """A wire along the edge of its own plate closer than the wide spacing: the gap is filled, unless that brings
        the plate too close to another net; then it is reported. One far enough stays as it is."""
        for pdk in LAYERS:
            table, name, w, s, s_wide, wide = rules(pdk)
            db, plate = self.db, self.db.Box(0, 0, wide + 1000, wide + 1000)
            top, gap = plate.top, (s + s_wide) // 2 // 5 * 5
            for by, near, holes in ((gap, False, "filled"), (gap, True, "reported"), (s_wide, False, "kept")):
                with self.subTest(pdk=pdk, what=holes):
                    wire = db.Box(500, top + by, 2500, top + by + w)
                    other = db.Box(2500 + s, top + s_wide, 2500 + s + 300, top + s_wide + 1000)
                    _, _, router = self.layout(table, name, plate, *([other] if near else []))
                    others = db.Region(other) if near else db.Region()
                    shapes = {name: db.Region(wire)}
                    # as a search window cuts it off
                    router._clean(shapes, [db.Region(db.Box(0, top - 500, plate.right, top))], [others])
                    between = db.Region(db.Box(500, top, 2500, top + by))
                    self.assertEqual((between - shapes[name]).is_empty(), holes == "filled")
                    self.assertEqual([text for text, _ in router._new_violations(shapes)][:1],
                                     ["%s space < %g beside wide metal" % (name, s_wide / 1000)]
                                     if holes == "reported" else [])

    def test_a_via_beside_its_own_plate(self):
        """A pad under the edge of a met4 plate, joined to it from met3: the gap between the via and the plate is
        filled. A capacitor's bottom plate and its contact strip."""
        from klayout_tools import route
        from klayout_tools.schematic.terminals import Terminal
        db, table = self.db, pdk_rules.get("sky130A")
        for gap in (340, 380):
            with self.subTest(gap=gap):
                ly, top, _ = self.layout(table, "met4", db.Box(0, 0, 12000, 12000))
                pad, strip = db.Box(5200, -gap - 400, 6000, -gap), db.Box(11560, 0, 12000, 12000)
                top.shapes(ly.layer(*table.layer("met3"))).insert(pad)
                ends = [Terminal("X", "C", name, b.center().to_dtype(0.001), b.to_dtype(0.001))
                        for name, b in (("met3", pad), ("met4", strip))]
                got = route.Router(ly, top, table, layers=["met3", "met4"]).route(*ends, "C", insert=True)
                self.assertEqual((got.violations, got.vias), ([], 1))
                metal = db.Region(top.begin_shapes_rec(ly.layer(*table.layer("met4")))).merged()
                least = int(round(table.um("met4_s_wide") * 1000))
                self.assertEqual(metal.space_check(least, False, db.Metrics.Euclidian).count(), 0)

    def test_small_holes(self):
        """A wire that closes a U of its own net: sky130A's hole rule. Filled under the minimum area, else left."""
        db = self.db
        table = pdk_rules.get("sky130A")
        least = table.um("met3_hole_area") * 1e6
        for area, holes in ((least - 1500, 0), (least + 1500, 1)):
            with self.subTest(area=area):
                width = 400
                height = int(area / width)
                legs = [db.Box(0, 0, 300, 300 + height), db.Box(300 + width, 0, 600 + width, 300 + height),
                        db.Box(0, 0, 600 + width, 300)]
                _, _, router = self.layout(table, "met3", *legs)
                wire = db.Region(db.Box(0, 300 + height, 600 + width, 600 + height))
                self.assertEqual([text for text, _ in router._new_violations({"met3": wire})],
                                 [] if holes else ["met3 hole < 0.2 um2"])
                shapes = {"met3": wire}
                router._clean(shapes, [db.Region(legs)], [db.Region()])
                self.assertEqual((shapes["met3"] + db.Region(legs)).merged().holes().count(), holes)
                self.assertEqual(router._new_violations(shapes), [])

    def test_the_width_in_the_decks(self):
        """The PDK's own KLayout deck finds the spacing beside metal of the table's width, and not one step under it."""
        import klayout.rdb as rdb
        db = self.db
        for pdk in LAYERS:
            if not os.path.isdir(os.path.join(signoff.PDK_ROOT, pdk)):
                continue
            table, name, w, s, s_wide, wide = rules(pdk)
            ly = db.Layout()
            ly.dbu = 0.001
            top = ly.create_cell("wide")
            for k, (cell, size) in enumerate((("narrow", wide - 5), ("wide_enough", wide))):
                c = ly.create_cell(cell)
                for box in (db.Box(0, 0, size, wide), db.Box(size + s_wide - 5, 0, size + s_wide + 995, wide)):
                    c.shapes(ly.layer(*table.layer(name))).insert(box)
                top.insert(db.CellInstArray(c.cell_index(), db.Trans(db.Vector(k * 30000, 0))))
            with self.subTest(pdk=pdk), tempfile.TemporaryDirectory() as work:
                gds = os.path.join(work, "wide.gds")
                ly.write(gds)
                signoff.klayout_drc(gds, "wide", work, pdk)
                report = rdb.ReportDatabase("")
                report.load(os.path.join(work, "klayout.lyrdb"))
                rule = table.rules[name + "_s_wide"].rule
                self.assertEqual({report.cell_by_id(i.cell_id()).name() for i in report.each_item()
                                  if report.category_by_id(i.category_id()).name() == rule}, {"wide_enough"})


if __name__ == "__main__":
    unittest.main()
