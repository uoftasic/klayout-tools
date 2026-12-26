"""Wire width per route (roadmap RTE-11), on small hand-drawn cells.

The engine (sky130A rules, no PDK files): the width snapped to the grid and never under a layer's minimum, wide
wires drawn at their width, a layer change as a via array sized to the wire, the wide-metal spacing kept by a
wide wire, and the width kept on the branch for later edits. Hand wiring steps the width with ``wider`` /
``narrower``. With the PDK installed, wide routes on both PDKs are clean in the PDK's KLayout deck and in Magic.

    python3 -m unittest tests.route.test_width
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, needs_klayout

from klayout_tools import pdk as pdk_rules  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


def _cell():
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = 0.001
    return ly, ly.create_cell("top")


def _box(ly, cell, T, layer, *xy):
    import klayout.db as db
    cell.shapes(ly.layer(*T.layer(layer))).insert(db.DBox(*xy))


def _term(layer, x, y):
    import klayout.db as db
    from klayout_tools.schematic.terminals import Terminal
    p = db.DPoint(x, y)
    return Terminal("t", "T", layer, p, db.DBox(p, p))


def _layer_change(T, metals, width, insert=True):
    """A pad on the lowest metal and one on the highest, 12 um apart along x and 6 along y, with a wall of
    another net in between on the lowest: the route has to change layer. Returns (layout, cell, Route)."""
    from klayout_tools import route
    ly, top = _cell()
    lo, hi = metals[0], metals[-1]
    _box(ly, top, T, lo, 0, 0, 5, 5)
    _box(ly, top, T, hi, 17, 6, 22, 11)
    _box(ly, top, T, lo, 8, -6, 9, 16)                     # the wall, on the lowest metal only
    r = route.Router(ly, top, T, layers=metals, width=width)
    out = r.route(_term(lo, 2.5, 2.5), _term(hi, 19.5, 8.5), "PWR", insert=insert)
    return ly, top, out


@needs_klayout
class TestEngine(unittest.TestCase):
    T = pdk_rules.get("sky130A")

    def test_width_snapped_and_never_under_the_minimum(self):
        from klayout_tools import route
        ly, top = _cell()
        r = route.Router(ly, top, self.T)
        self.assertIsNone(r.width)
        self.assertEqual([(l_.name, l_.w) for l_ in r.layers], [(l_.name, l_.w_min) for l_ in r.layers])
        self.assertAlmostEqual(r.set_width(0.201), 0.21)           # up to twice the 5 nm grid: edges on it
        self.assertEqual({l_.w for l_ in r.layers if l_.w_min <= 210}, {210})
        self.assertEqual(r.layers[-1].w, 300)                       # met3's minimum is 0.3: kept
        self.assertAlmostEqual(r.set_width(1.0), 1.0)
        self.assertEqual({l_.w for l_ in r.layers}, {1000})
        self.assertIsNone(r.set_width(None))
        self.assertEqual(r.vias[0].n, 1)

    def test_wide_wire_is_drawn_at_its_width(self):
        import klayout.db as db
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, self.T, "met1", 0, 0, 3, 3)
        _box(ly, top, self.T, "met1", 12, 0, 15, 3)
        r = route.Router(ly, top, self.T, layers=["met1"], width=1.2)
        out = r.route(_term("met1", 1.5, 1.5), _term("met1", 13.5, 1.5), "PWR", insert=True)
        self.assertEqual(out.violations, [])
        self.assertAlmostEqual(out.width, 1.2)
        wire = out.shapes["met1"].merged() - db.Region(db.Box(0, 0, 3000, 3000)) - db.Region(db.Box(12000, 0, 15000, 3000))
        self.assertEqual(wire.width_check(1200, False, db.Metrics.Projection).count(), 0)
        self.assertEqual(min(p.bbox().height() for p in wire.each()), 1200)

    def test_layer_change_is_a_via_array(self):
        import klayout.db as db
        ly, top, out = _layer_change(self.T, ["met1", "met2"], 1.0)
        self.assertEqual(out.violations, [])
        cuts = out.shapes["via"].merged()
        n = cuts.count()
        self.assertEqual(n % out.vias, 0)
        per = n // out.vias
        self.assertGreaterEqual(per, 9)                    # 1.0 um wire: (1.0 - 2 x 0.085 + 0.17) / 0.32 -> 3 x 3
        self.assertEqual(cuts.space_check(170, False, db.Metrics.Euclidian).count(), 0)
        for metal in ("met1", "met2"):                     # every cut enclosed by both metals (via.4a / m2.4)
            m = out.shapes[metal].merged()
            self.assertTrue((cuts - m).is_empty())
            self.assertEqual(m.enclosing_check(cuts, 55).count(), 0, metal)

    def test_minimum_width_keeps_one_cut(self):
        ly, top, out = _layer_change(self.T, ["met1", "met2"], None)
        self.assertEqual(out.violations, [])
        self.assertEqual(out.shapes["via"].merged().count(), out.vias)

    def test_wide_wire_keeps_the_wide_spacing(self):
        """A 4 um wire is wide metal (sky130A: 3.5 um and up), so it keeps 0.28 um from a minimum-width wire of
        another net, where a narrow wire may pass at 0.14."""
        import klayout.db as db
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, self.T, "met1", 0, 0, 5, 5)
        _box(ly, top, self.T, "met1", 25, 0, 30, 5)
        _box(ly, top, self.T, "met1", -5, 5.5, 35, 5.64)          # another net's thin wire just above
        r = route.Router(ly, top, self.T, layers=["met1"], width=4.0)
        out = r.route(_term("met1", 2.5, 2.5), _term("met1", 27.5, 2.5), "PWR")
        self.assertEqual(out.violations, [])
        other = db.Region(db.Box(-5000, 5500, 35000, 5640))
        self.assertEqual(out.shapes["met1"].separation_check(other, 280, False, db.Metrics.Euclidian).count(), 0)

    def test_width_kept_on_the_branch(self):
        from klayout_tools.core import props
        from klayout_tools.route import branches
        ly, top, out = _layer_change(self.T, ["met1", "met2"], 1.0)
        tagged = [s for li in ly.layer_indexes() for s in top.shapes(li).each() if branches.ownership(s)]
        self.assertTrue(tagged)
        self.assertEqual({s.property(props.ROUTE_WIDTH) for s in tagged}, {"1"})
        self.assertEqual(list(branches.widths(ly, top).values()), [1.0])
        ly2, top2, _ = _layer_change(self.T, ["met1", "met2"], None)
        self.assertEqual(branches.widths(ly2, top2), {})

    def test_width_for_one_route(self):
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, self.T, "met1", 0, 0, 3, 3)
        _box(ly, top, self.T, "met1", 12, 0, 15, 3)
        r = route.Router(ly, top, self.T, layers=["met1"])
        out = r.route(_term("met1", 1.5, 1.5), _term("met1", 13.5, 1.5), "PWR", width=0.8)
        self.assertAlmostEqual(out.width, 0.8)
        self.assertIsNone(r.width)                         # the router's own width is back


@needs_klayout
class TestWiring(unittest.TestCase):
    T = pdk_rules.get("sky130A")

    def setUp(self):
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route.interactive import Wiring
        self.ly, self.top = _cell()
        _box(self.ly, self.top, self.T, "met1", 0, 0, 3, 3)
        _box(self.ly, self.top, self.T, "met1", 20, 0, 23, 3)
        self.w = Wiring(route.Router(self.ly, self.top, self.T), db.DPoint(1.5, 1.5))
        self.db = db

    def test_ladder(self):
        self.assertAlmostEqual(self.w.width(), 0.14)
        self.assertAlmostEqual(self.w.wider(), 0.3)
        self.assertAlmostEqual(self.w.wider(), 0.4)
        self.assertAlmostEqual(self.w.narrower(), 0.3)
        self.assertIsNone(self.w.narrower())               # below 0.3 comes the minimum
        self.assertAlmostEqual(self.w.width(), 0.14)

    def test_leg_at_the_width(self):
        from klayout_tools.core import props
        self.w.set_width(1.0)
        leg = self.w.commit(self.db.DPoint(12, 1.5))      # into free space (no terminals: the other pad is a wall)
        self.assertTrue(leg.ok)
        self.assertEqual(self.w.violations, [])
        widths = {sh.property(props.ROUTE_WIDTH) for _, handles in self.w.legs for _, sh in handles}
        self.assertEqual(widths, {"1"})
        met1 = self.db.Region(self.top.begin_shapes_rec(self.ly.layer(*self.T.layer("met1")))).merged()
        self.assertEqual(met1.count(), 2)                  # the start pad with its wire, and the other pad
        self.assertEqual(met1.width_check(1000, False, self.db.Metrics.Projection).count(), 0)
        self.assertGreaterEqual(max(p.bbox().right for p in met1.each() if p.bbox().left < 1), 11500)


class _Decks:
    """Wide routes with layer changes, written to a GDS and run through the PDK's KLayout deck and Magic."""
    PDK = METALS = None
    WIDTHS = (0.6, 1.0, 2.5)

    def test_clean_in_both_decks(self):
        from klayout_tools.verify import signoff
        T = pdk_rules.get(self.PDK)
        work = tempfile.mkdtemp(prefix="route_width_")
        self.addCleanup(shutil.rmtree, work, True)
        for width in self.WIDTHS:
            with self.subTest(width=width):
                ly, top, out = _layer_change(T, self.METALS, width)
                self.assertEqual(out.violations, [])
                self.assertGreater(out.vias, 0)
                gds = os.path.join(work, "w%g.gds" % width)
                ly.write(gds)
                d = os.path.join(work, "w%g" % width)
                os.makedirs(d)
                self.assertEqual(signoff.klayout_drc(gds, "top", d, pdk=self.PDK), {})
                self.assertEqual(signoff.magic_drc(gds, "top", d, pdk=self.PDK), {})


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestDecksSky130(_Decks, unittest.TestCase):
    PDK, METALS = "sky130A", ["met1", "met2", "met3"]


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestDecksGf180(_Decks, unittest.TestCase):
    PDK, METALS = "gf180mcuD", ["metal1", "metal2", "metal3"]


if __name__ == "__main__":
    unittest.main()


@needs_klayout
class TestHoverOverNoWay(unittest.TestCase):
    """RTE-13: a hover over a spot no wire can reach fails at once (the free areas are labelled), and a detour
    round an open wall is still found."""

    def setUp(self):
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route.interactive import Wiring
        self.db = db
        T = pdk_rules.get("sky130A")
        ly, top = _cell()
        _box(ly, top, T, "met1", -0.5, -0.5, 0.5, 0.5)                 # where the wire starts
        for xy in ((6, -3, 12, -2.5), (6, 2.5, 12, 3), (6, -3, 6.5, 3), (11.5, -3, 12, 3)):   # a closed ring
            _box(ly, top, T, "met1", *xy)
        _box(ly, top, T, "met1", -2.5, 4, 6, 4.5)                      # a wall whose end is within DETOUR
        self.w = Wiring(route.Router(ly, top, T, layers=["met1"]), db.DPoint(0, 0))

    def test_inside_a_closed_ring(self):
        import time
        t0 = time.monotonic()
        leg = self.w.preview(self.db.DPoint(9, 0))
        self.assertFalse(leg.ok)
        self.assertLess(time.monotonic() - t0, 0.5)

    def test_round_the_end_of_a_wall(self):
        leg = self.w.preview(self.db.DPoint(-1, 6))
        self.assertTrue(leg.ok)


@needs_klayout
class TestNeighbouringViaArrays(unittest.TestCase):
    """Two layer changes of one wide route close together (met2 up to met3 and down again 1.9 um on, at 2 um, as
    on the Miller OTA's VOUT): the second array leaves out the cuts that would crowd the first (via2.2)."""

    def _space_errors(self, region, T, cut, dbu):
        return region.space_check(int(round(T.um(cut + "_s") / dbu))).count()

    def test_drawn_arrays_keep_the_cut_spacing(self):
        from klayout_tools.route import Router
        T = pdk_rules.get("sky130A")
        ly, top = _cell()
        r = Router(ly, top, T, width=2.0)
        z2, z3 = [l_.name for l_ in r.layers].index("met2"), [l_.name for l_ in r.layers].index("met3")
        r.x0 = r.y0 = 0
        path = [(z2, 0, x) for x in range(0, 11)] + [(z3, 0, 10)] + [(z3, 0, x) for x in range(11, 49)] + \
            [(z2, 0, 48)]
        shapes, out = r._draw(r.corners(path))
        self.assertEqual(out.vias, 2)
        self.assertGreater(shapes["via2"].count(), 1)
        self.assertEqual(self._space_errors(shapes["via2"], T, "via2", ly.dbu), 0)

    def test_route_reports_crowded_cuts(self):
        import klayout.db as db
        from klayout_tools.route import Router
        T = pdk_rules.get("sky130A")
        ly, top = _cell()
        r = Router(ly, top, T, width=2.0)
        found = r._new_violations({"via2": db.Region([db.Box(0, 0, 200, 200), db.Box(300, 0, 500, 200)])})
        self.assertTrue(any(rule.startswith("via2 space") for rule, _ in found), found)

    def test_miller_vout_at_2um(self):
        import klayout.db as db
        from klayout_tools.core import sidecar
        from klayout_tools.route import maze
        from klayout_tools.route.branches import ownership, removable_shapes
        from klayout_tools.schematic import check
        from klayout_tools.schematic.terminals import inside_point
        from tests.power._util import REPO
        T = pdk_rules.get("sky130A")
        gds = os.path.join(REPO, "designs", "ota_miller", "sky130A", "ota_miller.gds")
        sc = sidecar.read(sidecar.path(gds))["cells"]["ota_miller"]
        ly = db.Layout()
        ly.read(gds)
        top = ly.cell("ota_miller")
        r = maze.Router(ly, top, T)
        vout = {r.l2n.probe_net(r.regions[t.layer], t.at).cluster_id
                for t in maze.net_terminals(ly, top, sc, T)["VOUT"]}
        keys = set()                         # the branches of VOUT's top-level wiring, as Unroute takes them
        for name in {n for c in T.connect for n in (c[0], c[2])} & set(r.regions):
            li = ly.find_layer(*T.layer(name))
            for shape in list(top.shapes(li).each()) if li is not None else ():
                net = r.l2n.probe_net(r.regions[name], inside_point(shape.polygon, ly.dbu))
                if ownership(shape) is not None and net is not None and net.cluster_id in vout:
                    keys.add(ownership(shape)[0])
        for key in keys:
            for shape in removable_shapes(ly, top, key):
                shape.delete()
        done, failed = maze.route_opens(ly, top, sc, T, nets=["VOUT"], width=2.0)
        self.assertEqual(failed, [])
        self.assertEqual([d.violations for d in done], [[]])
        self.assertTrue(check.check(ly, top, sc, T).clean)
        cuts = db.Region(top.begin_shapes_rec(ly.find_layer(*T.layer("via2"))))
        self.assertEqual(self._space_errors(cuts, T, "via2", ly.dbu), 0)
