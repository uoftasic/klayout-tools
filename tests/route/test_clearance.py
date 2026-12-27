"""The spacing feedback in KLayout's own tools (route.clearance, RTE-21), without the GUI.

    python3 -m unittest tests.route.test_clearance
"""

import os
import random
import unittest

import klayout.db as db

from klayout_tools import pdk
from klayout_tools.route.clearance import Clearance, device_layers, solid, spaced

DESIGNS = os.environ.get("KT_DESIGNS") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "designs")
OTA = (("sky130A", ("poly", "li", "met1", "met2", "met3")), ("gf180mcuD", ("poly2", "metal1", "metal2", "metal3")))


def ota(name):
    layout = db.Layout()
    layout.read(os.path.join(DESIGNS, "ota5t", name, "ota5t.gds"))
    return layout, layout.top_cell(), pdk.get(name)


class TestClearance(unittest.TestCase):
    def setUp(self):
        self.layout = db.Layout()
        self.layout.dbu = 0.001
        self.cell = self.layout.create_cell("t")
        self.window = db.Box(-10000, -10000, 10000, 10000)
        self.use("sky130A")

    def use(self, name):
        self.table = pdk.get(name)

    def draw(self, layer, *box):
        shapes = self.cell.shapes(self.layout.layer(*self.table.layer(layer)))
        return shapes.insert(db.Box(*box))

    def at(self, layer, *box, leave=None):
        """(texts of the gaps of a box on ``layer``, its shading)."""
        shape = db.Region(db.Box(*box))
        clear = Clearance(self.layout, self.cell, self.table, layer, self.window, leave)
        return [gap.text for gap in clear.gaps(shape)], clear.shade(shape)[1]

    def test_too_close(self):
        self.draw("met1", 0, 0, 1000, 1000)
        texts, shade = self.at("met1", 1100, 0, 2000, 1000)
        self.assertEqual(texts, ["met1 space 0.10 (min 0.14)"])
        self.assertEqual(shade.bbox(), db.Box(-140, -140, 1140, 1140))
        self.assertEqual(self.at("met1", 1140, 0, 2000, 1000)[0], [])
        self.assertEqual(self.at("met1", 1070, 1070, 2000, 2000)[0], ["met1 space 0.099 (min 0.14)"])     # its corner
        self.assertEqual(self.at("met2", 1100, 0, 2000, 1000)[0], [])                       # each layer by itself

    def test_worst_on_each_side(self):
        for x in (0, 2300):
            self.draw("met1", x, 0, x + 1000, 1000)
            self.draw("met1", x, 1200, x + 1000, 2000)
        texts, _ = self.at("met1", 1100, 0, 2200, 2000)
        self.assertEqual(texts, ["met1 space 0.10 (min 0.14)"] * 2)

    def test_what_it_touches_is_no_wall(self):
        self.draw("met1", 0, 0, 1000, 1000)
        self.draw("met1", 3000, 0, 4000, 1000)
        texts, shade = self.at("met1", 900, 0, 2000, 1000)
        self.assertEqual((texts, shade.bbox()), ([], db.Box(2860, -140, 4140, 1140)))

    def test_what_moves_is_no_wall(self):
        moving = self.draw("met1", 0, 0, 1000, 1000)
        self.draw("met1", 0, 0, 1000, 1000)                      # another one on top of it stays
        leave = {"met1": db.Region(moving.polygon)}
        self.assertEqual(self.at("met1", 1100, 0, 2100, 1000, leave=leave)[0], ["met1 space 0.10 (min 0.14)"])
        self.cell.shapes(self.layout.layer(*self.table.layer("met1"))).erase(moving)
        moving = next(self.cell.shapes(self.layout.layer(*self.table.layer("met1"))).each())
        texts, shade = self.at("met1", 1100, 0, 2100, 1000, leave=leave)
        self.assertEqual((texts, shade.is_empty()), ([], True))

    def test_wide_metal(self):
        """The wide-metal spacing next to a wide shape, and where the shape itself is wide."""
        rule = self.table.rules["met1_s_wide"]
        space, wide = round(rule.value * 1000), round(rule.wide * 1000)
        self.draw("met1", 0, 0, wide, wide)
        said = ["met1 space %.2f (min %.2f)" % (space / 1000 - 0.01, rule.value)]
        self.assertEqual(self.at("met1", wide + space - 10, 0, wide + space + 500, 500)[0], said)
        self.assertEqual(self.at("met1", wide + space, 0, wide + space + 500, 500)[0], [])
        self.draw("met1", 0, -9000, 500, -8000)
        self.assertEqual(self.at("met1", 500 + space - 10, -9000, 500 + space + 10, -8000)[0], [])
        self.assertEqual(self.at("met1", 500 + space - 10, -9000, 500 + space + wide, -9000 + wide)[0], said)

    def test_capacitor(self):
        self.draw("met3", 0, 0, 4000, 4000)
        self.draw("capm", 500, 500, 3500, 3500)
        need = self.table.um(self.table.mim_keepout["capm"][1])
        texts, _ = self.at("met3", 4400, 1000, 5000, 3000)
        self.assertEqual(texts, [t for t in texts if "MIM capacitor" in t and "(min %.2f)" % need in t], need)
        self.assertEqual(self.at("met3", 3900, 1000, 5000, 3000)[0], [])                    # joined to the plate

    def test_a_capacitor_that_moves_is_no_wall(self):
        """A MIM capacitor moved with its plate (its device moves) is no wall for the plate where it was."""
        for name, metal, cap in (("sky130A", "met3", "capm"), ("gf180mcuD", "metal4", "fusetop")):
            with self.subTest(name):
                self.setUp()
                self.use(name)
                plate, mim = self.draw(metal, 0, 0, 4000, 4000), self.draw(cap, 500, 500, 3500, 3500)
                leave = {metal: db.Region(plate.polygon), cap: db.Region(mim.polygon)}
                texts, shade = self.at(metal, 3700, 0, 7700, 4000, leave=leave)
                self.assertEqual((texts, shade.is_empty()), ([], True))

    def test_diffusion_and_tap(self):
        self.draw("tap", 0, 0, 1000, 1000)
        self.assertEqual(self.at("diff", 1200, 0, 2000, 1000)[0], ["diff space 0.20 (min 0.27)"])
        leave = {"tap": db.Region(db.Box(0, 0, 1000, 1000))}                # both of one device that moves
        self.assertEqual(self.at("diff", 1200, 0, 2000, 1000, leave=leave)[0], [])

    def test_first_click(self):
        """A shape without an area yet: on metal it touches that."""
        drawn = db.Region()
        drawn.insert(db.Polygon(db.Box(500, 500, 500, 500)))        # as KLayout's Box tool hands it over
        point = solid(drawn)
        self.assertEqual((point.bbox(), point.area()), (db.Box(499, 499, 501, 501), 4))
        self.draw("met1", 0, 0, 1000, 1000)
        self.assertTrue(Clearance(self.layout, self.cell, self.table, "met1", self.window).shade(point)[1].is_empty())

    def test_shaded_once(self):
        for x in (0, 3000):
            self.draw("met1", x, 0, x + 1000, 1000)
        clear = Clearance(self.layout, self.cell, self.table, "met1", self.window)
        away, on = (clear.shade(db.Region(db.Box(x, 0, x + 100, 1000))) for x in (2000, 950))
        self.assertNotEqual(away[0], on[0])
        self.assertIs(clear.shade(db.Region(db.Box(960, 0, 1200, 900)))[1], on[1])

    def test_layers(self):
        self.assertEqual(device_layers(self.table)[:5], ["nwell", "diff", "tap", "poly", "li"])
        self.assertIn("mcon", spaced(self.table))
        self.use("gf180mcuD")
        self.assertEqual(device_layers(self.table)[:4], ["nwell", "comp", "poly2", "metal1"])


@unittest.skipUnless(os.path.isdir(os.path.join(DESIGNS, "ota5t")), "needs the reference designs")
class TestAgainstCheck(unittest.TestCase):
    def test_random_shapes(self):
        """Boxes, and wires with a bend, at random places on the 5T OTA: a gap is told, and the shape is on shaded
        ground, exactly where a check of the layer finds the shape too close to what it doesn't touch."""
        random.seed(21)
        for name, layers in OTA:
            layout, cell, table = ota(name)
            window = cell.bbox()
            for layer in layers:
                clear = Clearance(layout, cell, table, layer, window)
                space = clear.layer.s
                hits = 0
                for k in range(150):
                    x, y = (random.randrange(a, b, 5) for a, b in ((window.left, window.right),
                                                                   (window.bottom, window.top)))
                    w, h = random.randrange(200, 1500, 10), random.randrange(200, 1500, 10)
                    shape = db.Region(db.Box(x, y, x + w, y + h) if k % 2 else db.Path(
                        [db.Point(x, y), db.Point(x + w, y), db.Point(x + w, y + h)], 160).polygon())
                    others = clear.staying.not_interacting(shape)
                    wrong = not shape.separation_check(others, space, False, db.Metrics.Euclidian).is_empty()
                    hits += wrong
                    said = clear.gaps(shape)
                    with self.subTest(name, layer=layer, shape=str(shape)):
                        self.assertEqual(bool(said), wrong, [g.text for g in said])
                        # the round corners of the shading are polygons: a few nm inside the circle
                        shaded = (shape & clear.shade(shape)[1]).sized(-2)
                        self.assertTrue(wrong or shaded.is_empty())
                self.assertGreater(hits, 5, (name, layer))


if __name__ == "__main__":
    unittest.main()
