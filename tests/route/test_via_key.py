"""V in the Route tool (RTE-18, route.interactive.Wiring.via_leg): the leg to the cursor with a via at its end, up or
down, as one leg; refused with the reason where there is no such layer or the via would break a rule. Both PDKs, and the
drawn vias against each PDK's KLayout deck.

    python3 -m unittest tests.route.test_via_key
"""

import unittest

import klayout.db as db

from klayout_tools import pdk as pdk_rules
from klayout_tools.route import maze
from klayout_tools.route.interactive import Wiring
from klayout_tools.verify import engine
from klayout_tools.verify import pdk as verify_pdk

METALS = {"sky130A": ("met1", "met2", "met3"), "gf180mcuD": ("metal1", "metal2", "metal3")}


class TestViaLeg(unittest.TestCase):
    def layout(self, pdk, *shapes):
        """A 1 um pad on metal 1 at the origin to start from, and ``shapes``: (metal number, x0, y0, x1, y1)."""
        self.pdk, self.table, self.metals = pdk, pdk_rules.get(pdk), METALS[pdk]
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("top")
        for n, *box in ((1, 0, 0, 1, 1),) + shapes:
            self.top.shapes(self.ly.layer(*self.table.layer(self.metals[n - 1]))).insert(db.DBox(*box))

    def wiring(self, width=None, at=(0.5, 0.5)):
        return Wiring(maze.Router(self.ly, self.top, self.table, width=width), db.DPoint(*at))

    def count(self, layer):
        li = self.ly.find_layer(*self.table.layer(layer))
        return 0 if li is None else self.top.shapes(li).size()

    def snapshot(self):
        return {str(self.ly.get_info(li)): sorted(str(s) for s in self.top.shapes(li).each())
                for li in self.ly.layer_indexes()}

    def refused(self, w, x, y, dz, reason):
        before, point, layer = self.snapshot(), w.point, w.z
        with self.assertRaisesRegex(maze.NoRoute, reason):
            w.via_leg(db.DPoint(x, y), dz)
        self.assertEqual((self.snapshot(), w.point, w.z), (before, point, layer))

    def test_up_and_down(self):
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk)
                w = self.wiring()
                empty = self.snapshot()
                leg = w.commit_leg(w.via_leg(db.DPoint(5, 0.5), 1))
                self.assertEqual((w.layer_name(), w.violations, w.done), (self.metals[1], [], False))
                self.assertEqual(w.point[1].to_dtype(0.001), db.DPoint(5, 0.5))
                self.assertEqual([n[0] for n in leg.path[-2:]], [w.z - 1, w.z])
                w.commit_leg(w.via_leg(db.DPoint(5, 6), 1))
                self.assertEqual((w.layer_name(), w.violations), (self.metals[2], []))
                w.commit_leg(w.via_leg(db.DPoint(9, 6), -1))
                w.commit_leg(w.via_leg(db.DPoint(9, 10), -1))
                self.assertEqual((w.layer_name(), w.violations), (self.metals[0], []))
                w.commit(db.DPoint(14, 10))
                cuts = [w.r.vias[k].cut for k, layer in enumerate(w.r.layers[:-1])
                        if layer.name in self.metals[:2]]
                self.assertEqual([self.count(c) for c in cuts], [2, 2])
                self.assertEqual(len(w.legs), 5)                           # a leg and its via are one
                self.assertEqual(maze.Router(self.ly, self.top, self.table)._net(_term(self.metals[0], 0.5, 0.5))
                                 .cluster_id, maze.Router(self.ly, self.top, self.table)
                                 ._net(_term(self.metals[0], 14, 10)).cluster_id)
                if verify_pdk.deck(pdk):
                    self.assertEqual(self.deck_errors(), set())
                for _ in range(5):
                    w.back()
                self.assertEqual({k: v for k, v in self.snapshot().items() if v}, {k: v for k, v in empty.items() if v})
                self.assertEqual(w.layer_name(), self.metals[0])

    def deck_errors(self):
        """The deck's findings, but for areas under the minimum: a wire in progress ends in a bare pad."""
        found = engine.check_area(self.ly, self.top, self.top.dbbox().enlarged(1, 1), self.pdk)
        return {r for tier in (0, 1) for r, _ in found[tier] if "area" not in r}

    def test_at_the_last_corner(self):
        """Without moving: only a via there. After a layer key, up or down from the corner's own layer."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk)
                w = self.wiring()
                self.assertTrue(w.layer(1))                                # as the key 2 does: nothing drawn yet
                w.commit_leg(w.via_leg(db.DPoint(0.5, 0.5), -1))           # and back
                self.assertEqual((w.layer_name(), w.legs), (self.metals[0], []))
                w.commit_leg(w.via_leg(db.DPoint(0.5, 0.5), 1))
                self.assertEqual((w.layer_name(), len(w.legs)), (self.metals[1], 1))
                self.refused(w, 0.5, 0.5, -1, "there is a via1? here already")

    def test_no_such_layer(self):
        self.layout("sky130A")
        w = self.wiring()
        self.assertTrue(w.layer(-1))
        self.refused(w, 5, 0.5, -1, "no routing layer below li")
        while w.layer(1):
            pass
        self.refused(w, 5, 0.5, 1, "no routing layer above " + w.layer_name())
        self.layout("gf180mcuD")
        self.refused(self.wiring(), 5, 0.5, -1, "no routing layer below metal1")

    def test_other_nets_metal_above(self):
        """The via's pad too close to metal 2 of another net, by the rule table's spacing; next to it, it is placed."""
        for pdk, table in ((p, pdk_rules.get(p)) for p in METALS):
            self.layout(pdk, (2, 4, 0, 6, 1))
            w = self.wiring()
            half, space = w.r.vias[w.z].pad[1] * 0.001, table.width_space(self.metals[1])[1]
            with self.subTest(pdk=pdk):
                self.refused(w, 5, 0.5, 1, "a via1? here: it would touch %s of another net" % self.metals[1])
                at = (int((4 - half - space + 1e-6) / 0.05) + 1) * 0.05        # the first node too close to it
                self.refused(w, at, 0.5, 1, r"via1? here: %s space \S+ \(min %g" % (self.metals[1], space))
                near = 4 - half - space - 0.05
                w.commit_leg(w.via_leg(db.DPoint(near, 0.5), 1))
                self.assertEqual(w.violations, [])
                if verify_pdk.deck(pdk):
                    self.assertEqual(self.deck_errors(), set())

    def test_two_cuts_of_one_leg(self):
        """Down through the via a layer key asked for, and up again too close to it."""
        self.layout("sky130A")
        w = self.wiring()
        self.assertTrue(w.layer(1))
        self.refused(w, 0.6, 0.5, -1, "no room for a via here: too close to another via")
        w.commit_leg(w.via_leg(db.DPoint(2.0, 0.5), -1))
        self.assertEqual((w.layer_name(), w.violations, self.count("via")), ("met1", [], 2))

    def test_over_its_own_metal(self):
        """Over metal of the wire's own net the wire doesn't end, as a click would: it goes on above."""
        self.layout("sky130A", (1, 5, 0, 6, 1))
        term = {"N": [_term("met1", 0.5, 0.5), _term("met1", 5.5, 0.5)]}
        w = Wiring(maze.Router(self.ly, self.top, self.table), db.DPoint(0.5, 0.5), term)
        self.assertTrue(w.preview(db.DPoint(5.5, 0.5)).finish)
        w.commit_leg(w.via_leg(db.DPoint(5.5, 0.5), 1))
        self.assertEqual((w.done, w.layer_name()), (False, "met2"))
        self.assertEqual(w.point[1].to_dtype(0.001), db.DPoint(5.5, 0.5))

    def test_stacked_vias(self):
        """Up twice at one place: refused where the pad between the two vias is under the metal's minimum area."""
        self.layout("sky130A")
        w = self.wiring()
        w.commit_leg(w.via_leg(db.DPoint(5, 0.5), 1))
        w.commit_leg(w.via_leg(db.DPoint(5, 0.5), 1))
        self.assertEqual((w.layer_name(), len(w.legs)), ("met3", 2))        # met2's pad is large enough
        w = Wiring(maze.Router(self.ly, self.top, self.table, layers=("met1", "met2", "met3", "met4")),
                   db.DPoint(5, 0.5))
        self.refused(w, 5, 0.5, 1, "met3 area < 0.24")
        w.commit_leg(w.via_leg(db.DPoint(6, 0.5), 1))                       # with a stretch of met3 it is
        self.assertEqual(w.layer_name(), "met4")

    def test_cursor_deep_in_a_wall(self):
        self.layout("sky130A", (1, 5, -20, 15, 20))
        self.refused(self.wiring(), 10, 0.5, 1, "no way to the cursor on met1")

    def test_wide_wire(self):
        """A 2 um wire's via is an array, clean in the deck."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk, (1, -1, -1, 2, 2))
                w = self.wiring(2.0)
                w.commit_leg(w.via_leg(db.DPoint(8, 0.5), 1))
                self.assertEqual(w.violations, [])
                self.assertGreater(self.count(w.r.vias[w.z - 1].cut), 3)
                if verify_pdk.deck(pdk):
                    self.assertEqual(self.deck_errors(), set())


def _term(layer, x, y):
    from klayout_tools.schematic.terminals import Terminal
    p = db.DPoint(x, y)
    return Terminal("t", "T", layer, p, db.DBox(p, p))


if __name__ == "__main__":
    unittest.main()
