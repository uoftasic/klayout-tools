"""Pin editing (roadmap RTL-2): rotating placed pins to an adjacent edge, spreading ports over an edge, and named
pin groups kept with the room. On TestRtl's 77 x 75 um room with its track grid.

    python3 -m unittest tests.rtl.test_pin_editing
"""

import unittest

from tests.rtl import test_rtl as _base


class TestPinEditing(_base.TestRtl):
    def rects(self, inst):
        return {n: (layer, r) for n, (layer, r, _) in self.rtl.planned_pins(self.layout, inst).items()}

    def ready(self, sc):
        return {n: s for n, s, _ in self.rtl.pin_preflight(self.layout, self.top, sc, "x1", self.tracks)
                if s != "Ready"}

    def rotate(self, sc, names, clockwise=True):
        return self.rtl.rotate_pins(self.layout, self.top, sc, self.table, "x1", names, self.tracks, clockwise)

    def test_rotate_keeps_the_order_round_the_room(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["a[0]", "a[1]"], box.left, box.bottom + 15, pitch=3)       # a[0] below a[1]
        before = self.rects(inst)
        self.assertEqual(self.rotate(sc, ["a[1]", "a[0]"]), "top")
        r = self.rects(inst)
        off = inst.dtrans.disp
        for n in ("a[0]", "a[1]"):
            self.assertEqual(r[n][0], "met2")
            self.assertAlmostEqual(r[n][1].top + off.y, box.top)
        # clockwise up the left edge, then left to right along the top: a[0] stays first
        self.assertLess(r["a[0]"][1].center().x, r["a[1]"][1].center().x)
        self.assertAlmostEqual(r["a[1]"][1].center().x - r["a[0]"][1].center().x, 3 * 0.46)
        self.assertAlmostEqual((r["a[0]"][1].center().x + off.x - box.left) / box.width(), 15 / 75, delta=0.01)
        self.assertEqual(self.ready(sc), {"clk": "Unplaced", "q": "Unplaced"})
        self.assertEqual(self.rotate(sc, ["a[0]", "a[1]"], clockwise=False), "left")
        self.assertEqual(self.rects(inst), before)

    def test_rotate_all_the_way_round(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["a[0]", "a[1]", "clk"], box.left, box.bottom + 30)
        edges = [self.rotate(sc, ["a[0]", "a[1]", "clk"]) for _ in range(4)]
        self.assertEqual(edges, ["top", "right", "bottom", "left"])
        r = self.rects(inst)
        self.assertLess(r["a[0]"][1].center().y, r["a[1]"][1].center().y)
        self.assertLess(r["a[1]"][1].center().y, r["clk"][1].center().y)
        self.assertEqual(self.ready(sc), {"q": "Unplaced"})

    def test_rotate_moves_in_from_the_corner_and_checks_clearance(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["a[0]", "a[1]"], box.left, box.top - 1.6)                  # near the top of the left edge
        self.assertEqual(self.rotate(sc, ["a[0]", "a[1]"]), "top")             # -> near the right end of the top
        r = self.rects(inst)
        self.assertLessEqual(max(r[n][1].right for n in ("a[0]", "a[1]")) + inst.dtrans.disp.x, box.right)
        self.assertEqual(self.ready(sc), {"clk": "Unplaced", "q": "Unplaced"})
        self.place(sc, ["clk"], box.left, box.bottom + 20)
        with self.assertRaisesRegex(ValueError, "same room edge"):
            self.rotate(sc, ["a[0]", "clk"])                                   # a[0] on top, clk on the left

    def test_spread_over_free_tracks(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["q"], box.left + 38.5, box.bottom)                         # in the middle of the bottom
        names = ["a[1]", "a[0]", "clk"]
        self.assertEqual(self.rtl.spread_pins(self.layout, self.top, sc, self.table, "x1", names, "bottom",
                                              self.tracks), names)
        r = self.rects(inst)
        xs = [r[n][1].center().x + inst.dtrans.disp.x - box.left for n in names]
        self.assertEqual(xs, sorted(xs))
        for x, want in zip(xs, (77 / 6, 77 / 2, 5 * 77 / 6)):                  # thirds of the edge's tracks
            self.assertAlmostEqual(x, want, delta=1.0)
        self.assertEqual(self.ready(sc), {})
        with self.assertRaisesRegex(ValueError, "left, right, top or bottom"):
            self.rtl.spread_pins(self.layout, self.top, sc, self.table, "x1", names, "nowhere", self.tracks)

    def test_named_groups(self):
        _, sc, _ = self.build()
        _, _, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.assertEqual(self.rtl.pin_groups(spec), {})
        self.rtl.save_group(spec, "inputs", ["clk", "a[1]", "a[0]"])
        self.assertEqual(self.rtl.pin_groups(spec), {"inputs": ["clk", "a[1]", "a[0]"]})
        self.assertEqual(sc["instances"]["x1"]["rtl"]["groups"]["inputs"], ["clk", "a[1]", "a[0]"])   # in the sidecar
        with self.assertRaises(ValueError):
            self.rtl.save_group(spec, "bad name", ["clk"])
        with self.assertRaises(ValueError):
            self.rtl.save_group(spec, "x", ["nope"])
        spec["rtl"]["directions"].pop("a[1]")                                    # an ECO took a port away
        self.assertEqual(self.rtl.stale_groups(spec), {"inputs": ["a[1]"]})
        self.rtl.save_group(spec, "inputs", [])
        self.assertEqual(self.rtl.pin_groups(spec), {})


for _name in [n for n in vars(_base.TestRtl) if n.startswith("test_")]:
    if _name not in vars(TestPinEditing):
        setattr(TestPinEditing, _name, None)


if __name__ == "__main__":
    unittest.main()
