"""Spacing halos in the Route tool (RTE-1): the shaded area is where the router refuses the wire's metal, on both PDKs,
for thin and wide wires, next to wide metal and MIM capacitors; and the gap a stopped wire leaves.

    python3 -m unittest tests.route.test_halo
"""

import os
import unittest

import klayout.db as db
import numpy as np
from tests.power._util import REPO

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import sidecar
from klayout_tools.route import maze
from klayout_tools.route.interactive import Wiring
from klayout_tools.schematic import importer

DESIGNS = os.path.join(REPO, "designs")


def _layout(table, shapes):
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("top")
    for layer, *box in shapes:
        top.shapes(ly.layer(*table.layer(layer))).insert(db.DBox(*box))
    return ly, top


def _differences(w, z, sample=250):
    """Nodes of layer ``z`` where the halo and the router's grid disagree about the wire's square: on a random sample of
    the nodes at the edge of the refused area. A square within 2 nm of the shading's edge counts for either (the round
    corners are drawn with 32 points a circle)."""
    w.z = z
    halo, mask = w.halo(), w.wire[z]
    inner, outer = halo.sized(-2), halo.sized(2)
    edge = np.zeros_like(mask)
    for axis in (0, 1):
        step = np.diff(mask.astype(np.int8), axis=axis) != 0
        low = np.s_[:-1, :] if axis == 0 else np.s_[:, :-1]
        high = np.s_[1:, :] if axis == 0 else np.s_[:, 1:]
        edge[low] |= step
        edge[high] |= step
    margin = w.r.layers[z].w // 2 // w.r.p + 2              # the halo ends at the window, squares reach past it
    edge[:margin], edge[-margin:], edge[:, :margin], edge[:, -margin:] = False, False, False, False
    nodes = np.argwhere(edge)
    if len(nodes) > sample:
        nodes = nodes[np.random.default_rng(1).choice(len(nodes), sample, replace=False)]
    half = w.r.layers[z].w // 2
    wrong = [0, 0]                                          # refused but not shaded, free but shaded
    for y, x in nodes:
        p = w._point(int(y), int(x))
        square = db.Region(db.Box(p, p).enlarged(half, half))
        if mask[y, x]:
            wrong[0] += (square & outer).is_empty()
        else:
            wrong[1] += not (square & inner).is_empty()
    return len(nodes), tuple(wrong)


class TestHalo(unittest.TestCase):
    def wiring(self, pdk, shapes, at, width=None, layers=None):
        table = pdk_rules.get(pdk)
        ly, top = _layout(table, shapes)
        return Wiring(maze.Router(ly, top, table, width=width, layers=layers), db.DPoint(*at))

    def test_same_as_the_router(self):
        """Other nets' metal, narrow, wide and at an angle to each other, for minimum and wide wires."""
        for pdk, metal in (("sky130A", "met%d"), ("gf180mcuD", "metal%d")):
            shapes = [(metal % n, *box) for n in (1, 2, 3) for box in
                      ((0, 0, 1, 1), (3, 0, 3.5, 6), (-4, 2, 1, 2.4), (4.5, 6.5, 18, 20), (-3, -3, -2.6, -2.6))]
            for width in (None, 1.0, 4.0, 11.0):
                w = self.wiring(pdk, shapes + [(metal % 1, -30, -30, -10, -10)], (-20, -20), width)
                for z, layer in enumerate(w.r.layers):
                    with self.subTest(pdk=pdk, width=width, layer=layer.name):
                        n, wrong = _differences(w, z)
                        self.assertEqual(wrong, (0, 0), "of %d nodes" % n)
                        self.assertTrue(n or layer.name == "li")

    def test_same_as_the_router_on_designs(self):
        for name, pdk in (("ota_miller", "sky130A"), ("ldo", "gf180mcuD")):
            path = os.path.join(DESIGNS, name, pdk, name + ".gds")
            ly = db.Layout()
            ly.read(path)
            top, table = ly.cell(name), pdk_rules.get(pdk)
            router = maze.Router(ly, top, table)
            terms = maze.net_terminals(ly, top, importer.read_sidecar(sidecar.path(path), name), table)
            net, at = next((n, t.at) for n in sorted(terms) for t in terms[n]
                           if t.layer in ("met1", "metal1") and len(terms[n]) > 2)
            w = Wiring(router, at, terms)
            self.assertEqual(w.net, net)
            checked = 0
            for z, layer in enumerate(router.layers):
                with self.subTest(design=name, layer=layer.name):
                    n, wrong = _differences(w, z)
                    self.assertEqual(wrong, (0, 0), "of %d nodes" % n)
                    checked += n
            self.assertGreater(checked, 500)

    def test_mim_capacitors(self):
        """Another net's capacitor is kept off by its own distance, further than its bottom plate; the wire's own is
        not."""
        for pdk, table in pdk_rules.tables().items():
            cap, (metal, rule, _, grow, _) = next(iter(table.mim_keepout.items()))
            if pdk not in ("sky130A", "gf180mcuD") or metal not in pdk_rules.ROUTING_LAYERS[pdk]:
                continue
            shapes = [(metal, -0.5, -0.5, 10.5, 10.5), (cap, 0, 0, 10, 10), (metal, -8, 4, -6, 6)]
            with self.subTest(pdk=pdk, net="another"):
                w = self.wiring(pdk, shapes, (-7, 5))
                n, wrong = _differences(w, w.z)
                self.assertEqual(wrong, (0, 0), "of %d nodes" % n)
                self.assertGreater(n, 0)
                left = w.halo().bbox().left * 0.001
                self.assertAlmostEqual(left, min(-table.um(rule), -0.5 - table.width_space(metal)[1]), delta=0.002)
                leg = w.preview(db.DPoint(-0.8, 5))
                gap = w.gap(leg)
                self.assertIn("a MIM ", gap.text)
                self.assertGreaterEqual(gap.value, gap.least - 1e-9)
            with self.subTest(pdk=pdk, net="its own"):
                w = self.wiring(pdk, shapes, (-0.3, 5))
                near = w.halo() & db.Region(db.Box(-3000, -3000, 13000, 13000))
                self.assertTrue(near.is_empty())

    def test_own_net_has_none(self):
        w = self.wiring("sky130A", [("met1", 0, 0, 1, 1), ("met1", 3, 0, 4, 1)], (0.5, 0.5))
        self.assertEqual(w.halo().bbox(), db.Box(2860, -140, 4140, 1140))
        corner = w.halo() & db.Region(db.Box(2860, -140, 3000, 0))               # round: a quarter of a circle
        self.assertAlmostEqual(corner.area() / (140 * 140), 0.785, delta=0.01)
        w.r.square_metals = {"met1"}
        w._walls = {}
        self.assertEqual(w.halo().area(), 1280 * 1280)

    def test_wide_metal(self):
        """sky130A met1: 0.14, and 0.28 next to metal from 3.5 um; a wide wire keeps 0.28 from everything."""
        shapes = [("met1", 0, 0, 1, 1), ("met1", 3, 0, 4, 1), ("met1", 10, 0, 14, 4)]
        w = self.wiring("sky130A", shapes, (0.5, 0.5))
        self.assertEqual(sorted(p.bbox().left for p in w.halo().each()), [2860, 9720])
        w.set_width(3.5)
        self.assertEqual(sorted(p.bbox().left for p in w.halo().each()), [2720, 9720])

    def test_when_it_changes(self):
        """The grid it belongs to is the same while the cursor moves in the window; layer, width and window change
        it."""
        shapes = [("met1", 0, 0, 1, 1), ("met1", 3, 0, 4, 1), ("met2", 6, 0, 7, 1)]
        w = self.wiring("sky130A", shapes, (0.5, 0.5))
        first = w.builds
        for x in range(1, 20):
            w.preview(db.DPoint(0.5, x))
        self.assertEqual(w.builds, first)
        self.assertEqual(w.halo().count(), 1)
        self.assertTrue(w.layer(1))
        self.assertEqual([p.bbox().left for p in w.halo().each()], [5860])         # met2's shape now
        w.set_width(1.0)
        self.assertEqual(w.builds, first + 1)
        w.commit(db.DPoint(0.5, 30))
        w.preview(db.DPoint(0.5, 50))                                             # out of the window
        self.assertEqual(w.builds, first + 2)


class TestGap(unittest.TestCase):
    wiring = TestHalo.wiring

    def test_side(self):
        """The cursor over another net's metal: the wire stops at the last place that is legal, and says how near."""
        w = self.wiring("sky130A", [("met1", 0, 0, 1, 1), ("met1", 3.02, -10, 4, 10)], (0.5, 0.5))
        leg = w.preview(db.DPoint(3.3, 0.5))
        gap = w.gap(leg)
        self.assertEqual((gap.edge.p1.y, gap.edge.p2.x), (gap.edge.p2.y, 3.02))
        self.assertAlmostEqual(gap.value, gap.edge.length())
        self.assertTrue(0.14 <= gap.value < 0.19, gap.value)                       # the next node would be under 0.14
        self.assertEqual(gap.text, "met1 space %.2f (min 0.14)" % gap.value)
        self.assertIsNone(w.gap(w.preview(db.DPoint(2.0, 0.5))))                   # in the open
        self.assertIsNone(w.gap(w.preview(db.DPoint(0.5, 0.7))))                   # on its own metal

    def test_corner(self):
        w = self.wiring("gf180mcuD", [("metal1", 0, 0, 1, 1), ("metal1", 3, 3, 9, 9)], (0.5, 0.5))
        gap = w.gap(w.preview(db.DPoint(2.85, 2.85)))
        self.assertGreater(gap.edge.p2.x - gap.edge.p1.x, 0)
        self.assertGreater(gap.edge.p2.y - gap.edge.p1.y, 0)
        self.assertTrue(0.23 <= gap.value < 0.3, gap.value)
        self.assertIn("(min 0.23)", gap.text)

    def test_wall_all_round(self):
        """No way past: the legal part of the wire ends at the wall, red, with the gap."""
        ring = [("met1", 4, -4, 5, 5), ("met1", -5, -4, -4, 5), ("met1", -5, 4, 5, 5), ("met1", -5, -5, 5, -4)]
        w = self.wiring("sky130A", [("met1", 0, 0, 1, 1)] + ring, (0.5, 0.5))
        leg = w.preview(db.DPoint(12, 0.5))
        self.assertFalse(leg.ok)
        gap = w.gap(leg)
        self.assertEqual(gap.edge.p2.x, 4)
        self.assertTrue(0.14 <= gap.value < 0.19, gap.value)

    def test_wide_spacing(self):
        w = self.wiring("sky130A", [("met1", 0, 0, 1, 1), ("met1", 3, -10, 8, 10)], (0.5, 0.5))
        self.assertIn("(min 0.28)", w.gap(w.preview(db.DPoint(3.1, 0.5))).text)


if __name__ == "__main__":
    unittest.main()
