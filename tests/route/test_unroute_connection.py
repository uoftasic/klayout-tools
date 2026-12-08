"""Unroute a connection (roadmap RTE-12): the stretch between the two nearest junctions, on hand-drawn routing
(sky130A rules). Pads not drawn by the router stand for pins.

    python3 -m unittest tests.route.test_unroute_connection
"""

import unittest

from tests.power._util import needs_klayout

from klayout_tools import pdk as pdk_rules

T = pdk_rules.get("sky130A")


@needs_klayout
class TestUnrouteConnection(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools.route.branches import Branch
        self.db, self.Branch = db, Branch
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("top")

    def pad(self, layer, x, y, half=0.5):                 # a pin: metal the router doesn't own
        self.top.shapes(self.ly.layer(*T.layer(layer))).insert(self.db.DBox(x - half, y - half, x + half, y + half))

    def wire(self, layer, *xy, w=0.3):
        """A branch along the points (x0, y0, x1, y1, ...), one box per leg."""
        db = self.db
        pts = list(zip(xy[0::2], xy[1::2]))
        region = db.Region()
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            region.insert(db.DBox(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)).enlarged(w / 2, w / 2)
                          .to_itype(self.ly.dbu))
        self.Branch(self.ly, self.top, T).insert({layer: region.merged()})

    def via(self, x, y):                                    # met1 to met2, with its pads, as the router draws one
        db = self.db
        r = lambda h: db.Region(db.DBox(x - h, y - h, x + h, y + h).to_itype(self.ly.dbu))
        self.Branch(self.ly, self.top, T).insert({"via": r(0.075), "met1": r(0.16), "met2": r(0.16)})

    def metal(self, layer):
        db = self.db
        return db.Region(self.top.shapes(self.ly.layer(*T.layer(layer)))).merged()

    def covered(self, layer, x, y):
        p = self.db.DPoint(x, y).to_itype(self.ly.dbu)
        return any(poly.inside(p) for poly in self.metal(layer).each())

    def unroute(self, x, y, layer=None):
        from klayout_tools.route import unroute
        return unroute.connection(self.ly, self.top, T, self.db.DPoint(x, y), layer=layer, grow=False)

    def test_a_plain_connection_goes_and_the_pins_stay(self):
        self.pad("met1", 0, 0)
        self.pad("met1", 10, 0)
        self.wire("met1", 0, 0, 10, 0)
        got = self.unroute(5, 0)
        self.assertIn("met1", got)
        self.assertFalse(self.covered("met1", 5, 0))
        self.assertFalse(self.covered("met1", 2, 0))
        self.assertTrue(self.covered("met1", 0, 0) and self.covered("met1", 10, 0))   # the pins

    def test_a_branch_off_a_trunk(self):
        for x in (0, 20):
            self.pad("met1", x, 0)
        self.pad("met1", 10, 10)
        self.wire("met1", 0, 0, 20, 0)                       # the trunk
        self.wire("met1", 10, 10, 10, 0)                     # a branch landing on its middle
        self.unroute(10, 6)
        self.assertFalse(self.covered("met1", 10, 6))
        self.assertFalse(self.covered("met1", 10, 1))         # down to the tee
        for x in (1, 9.8, 10, 10.2, 19):
            self.assertTrue(self.covered("met1", x, 0), x)    # the trunk stays whole

    def test_the_stretch_of_a_trunk_on_one_side_of_a_tee(self):
        for x in (0, 20):
            self.pad("met1", x, 0)
        self.pad("met1", 10, 10)
        self.wire("met1", 10, 10, 10, 0)                     # drawn first
        self.wire("met1", 0, 0, 20, 0)                       # the later branch runs through its end
        self.unroute(4, 0)
        self.assertFalse(self.covered("met1", 4, 0))
        self.assertFalse(self.covered("met1", 1, 0))
        for x, y in ((10, 0), (15, 0), (19, 0), (10, 5)):
            self.assertTrue(self.covered("met1", x, y), (x, y))

    def test_a_layer_change_along_the_way(self):
        self.pad("met1", 0, 0)
        self.pad("met2", 10, 10)
        self.wire("met1", 0, 0, 10, 0)
        self.via(10, 0)
        self.wire("met2", 10, 0, 10, 10)
        got = self.unroute(10, 6)                            # click the met2 part
        self.assertEqual(set(got), {"met1", "met2"})
        self.assertFalse(self.covered("met1", 5, 0))
        self.assertTrue(self.metal("via").is_empty())
        self.assertTrue(self.covered("met1", 0, 0) and self.covered("met2", 10, 10))

    def test_a_via_onto_a_trunk_is_a_junction(self):
        for x in (0, 20):
            self.pad("met1", x, 0)
        self.pad("met2", 10, 10)
        self.wire("met1", 0, 0, 20, 0)
        self.via(10, 0)
        self.wire("met2", 10, 0, 10, 10)
        self.unroute(10, 6, layer="met2")
        self.assertFalse(self.covered("met2", 10, 6))
        self.assertTrue(self.metal("via").is_empty())        # the via went with the branch
        for x in (1, 10, 19):
            self.assertTrue(self.covered("met1", x, 0), x)

    def test_branch_tags_and_widths_kept_on_what_stays(self):
        from klayout_tools.core import props
        for x in (0, 20):
            self.pad("met1", x, 0)
        self.pad("met1", 10, 10)
        self.wire("met1", 0, 0, 20, 0)
        self.wire("met1", 10, 10, 10, 0)
        before = {s.property(props.ROUTE_BRANCH).rsplit(":", 1)[0]
                  for s in self.top.shapes(self.ly.layer(*T.layer("met1"))).each() if s.property(props.ROUTE_BRANCH)}
        self.unroute(4, 0)
        after = {s.property(props.ROUTE_BRANCH).rsplit(":", 1)[0]
                 for s in self.top.shapes(self.ly.layer(*T.layer("met1"))).each() if s.property(props.ROUTE_BRANCH)}
        self.assertEqual(after, before)                      # both branches keep what is left of them

    def test_refusals(self):
        from klayout_tools.route import unroute
        self.pad("met1", 0, 0)
        self.pad("met1", 10, 0)
        self.wire("met1", 0, 0, 10, 0)
        with self.assertRaises(unroute.NoConnection):
            self.unroute(5, 5)                               # nothing there
        with self.assertRaisesRegex(unroute.NoConnection, "lands on a pin"):
            self.unroute(0.1, 0)                             # on the pin

    def test_growth_only_where_the_wire_was(self):
        """With grow on (as the GUI calls it), only the pieces the removal left are grown: an under-area pad drawn in
        a device cell, or one in the top cell away from the wire, stays as it is."""
        from klayout_tools.route import unroute
        db = self.db
        m1 = self.ly.layer(*T.layer("met1"))
        dev = self.ly.create_cell("dev")
        dev.shapes(m1).insert(db.DBox(-0.1, -0.1, 0.1, 0.1))           # 0.04 um2, under met1's minimum area
        self.top.insert(db.DCellInstArray(dev.cell_index(), db.DTrans(db.DVector(50, 50))))
        self.pad("met1", 30, 0, half=0.1)                               # a small top-cell pad, not on the wire
        self.pad("met1", 0, 0)
        self.pad("met1", 10, 0)
        self.wire("met1", 0, 0, 10, 0)
        self.via(5, 0)                                                   # leaves a met1 pad on the trunk
        self.wire("met2", 5, 0, 5, 10)
        self.pad("met2", 5, 10)
        before = sorted(str(s.dbbox()) for s in self.top.shapes(m1).each())
        unroute.connection(self.ly, self.top, T, db.DPoint(5, 6), layer="met2")
        after = [s.dbbox() for s in self.top.shapes(m1).each()]
        for box in after:
            if str(box) not in before:
                self.assertFalse(box.overlaps(db.DBox(49, 49, 51, 51)), box)    # nothing on the device pad
                self.assertFalse(box.overlaps(db.DBox(29, -1, 31, 1)), box)     # nor on the far pad
        self.assertEqual(db.Region(dev.shapes(m1)).area(), 40000)


if __name__ == "__main__":
    unittest.main()


@needs_klayout
class TestOnTheRoutedOta(unittest.TestCase):
    """On the routed 5T OTA (its wiring adopted as router branches): unrouting a connection opens only that
    connection's net, shorts nothing, and Route all closes it again."""

    def test_wires_of_the_ota(self):
        import os
        import time
        import klayout.db as db
        from tests.power._util import REPO
        from klayout_tools import route
        from klayout_tools.route import unroute
        from klayout_tools.route.branches import ownership
        from klayout_tools.schematic import check, importer
        from klayout_tools.schematic.terminals import inside_point
        gds = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")
        sc = importer.read_sidecar(gds + ".kt.json")
        ly0 = db.Layout()
        ly0.read(gds)
        base = check.check(ly0, ly0.cell("ota5t"), sc, T)
        self.assertTrue(base.clean, base.summary())
        picks = []
        for name in ("met3", "met2"):
            li = ly0.find_layer(*T.layer(name))
            for s in ly0.cell("ota5t").shapes(li).each():
                if ownership(s) is not None and s.polygon.area() * ly0.dbu ** 2 > 2:
                    picks.append((name, inside_point(s.polygon, ly0.dbu)))
        self.assertGreater(len(picks), 3)
        done = 0
        for name, at in picks[:6]:
            ly = db.Layout()
            ly.read(gds)
            top = ly.cell("ota5t")
            try:
                t0 = time.monotonic()
                unroute.connection(ly, top, T, at, sc, layer=name)
                spent = time.monotonic() - t0
            except unroute.NoConnection:
                continue
            with self.subTest(layer=name, at=str(at)):
                after = check.check(ly, top, sc, T)
                self.assertEqual(after.shorts, base.shorts)
                self.assertEqual(len(after.opens), 1, after.summary())            # one net opened
                self.assertLess(spent, 5.0)
                routes, failed = route.route_opens(ly, top, sc, T)
                self.assertEqual(failed, [])
                self.assertTrue(check.check(ly, top, sc, T).clean)
                done += 1
        self.assertGreaterEqual(done, 3)
