"""Trunks (RTE-7, ``route.trunk``): a line for a net and every pin tapped onto it, on the OTA of both PDKs, and the
wide-metal rule that two taps side by side brought up.

    python3 -m unittest tests.route.test_trunk
"""

import copy
import os
import shutil
import tempfile
import unittest

from klayout_tools import pdk as pdk_rules
from tests.route import test_refit
from tests.route.test_width import HAVE_GF, HAVE_MAGIC


class TestNearWide(unittest.TestCase):
    """sky130A's met2.3a: metal within 0.28 um of metal over 3 um wide keeps 0.28 um from other such metal."""

    @staticmethod
    def build(gap, below=0.0):
        """A 4 um plate with two fingers ``gap`` apart, ``below`` under it on an arm of their own."""
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("near")
        met2 = top.shapes(ly.layer(69, 20))
        met2.insert(db.DBox(0, 0, 4, 4))
        met2.insert(db.DBox(0.1, -2, 0.4, 0))
        if below:
            met2.insert(db.DBox(0.4, -below - 1, 0.4 + gap + 1, -below - 0.7))       # away from the plate
            met2.insert(db.DBox(0.4 + gap, -2, 0.4 + gap + 0.3, -below))
        else:
            met2.insert(db.DBox(0.4 + gap, -2, 0.4 + gap + 0.3, 0))
        return ly, top

    def errors(self, ly, top):
        from klayout_tools.route import maze
        router = maze.Router(ly, top, pdk_rules.get("sky130A"))
        layer = next(layer for layer in router.layers if layer.name == "met2")
        metal = router._region("met2")
        return router._near_wide(layer, metal, metal)

    def test_found(self):
        self.assertTrue(self.errors(*self.build(0.26)))
        self.assertEqual(self.errors(*self.build(0.28)), [])
        self.assertEqual(self.errors(*self.build(0.2, below=0.5)), [])

    @unittest.skipUnless(HAVE_MAGIC, "needs Magic and sky130A")
    def test_as_magic(self):
        from klayout_tools.verify import signoff
        for gap, below in ((0.26, 0.0), (0.28, 0.0), (0.2, 0.5)):
            with self.subTest(gap=gap, below=below):
                ly, top = self.build(gap, below)
                work = tempfile.mkdtemp(prefix="route_near_")
                self.addCleanup(shutil.rmtree, work, True)
                gds = os.path.join(work, "near.gds")
                ly.write(gds)
                found = signoff.magic_drc(gds, "near", work, pdk="sky130A")
                self.assertEqual("met2.3a" in found, bool(self.errors(ly, top)), found)


class _Trunk:
    """Supply trunks above and below the placed OTA."""
    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        from klayout_tools.route.rules import Rule
        from klayout_tools.schematic import importer
        test_refit._Refit.setUpClass.__func__(cls)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("ota5t")
        _, sc = importer.import_file(ly, top, cls.netlist, cls.PDK)
        for name, inst in importer.instances_by_name(top).items():
            to = db.DPoint(*test_refit.PLACES[name[-1]]) - inst.dbbox().center()
            inst.transform(db.DTrans(round(to.x / 0.005) * 0.005, round(to.y / 0.005) * 0.005))
        cls.placed = ly, top, sc
        cls.rules = {"VDD": Rule(2.0, None, 4), "VSS": Rule(2.0, None, 4)}

    @classmethod
    def build(cls):                                 # the routed OTA of ``_Refit``, not needed here
        return None

    def setUp(self):
        import klayout.db as db
        ly, top, sc = self.placed
        self.ly = db.Layout()
        self.ly.assign(ly)
        self.top, self.sc = self.ly.cell(top.name), copy.deepcopy(sc)
        self.box = self.top.dbbox()

    def trunk(self, net, **kw):
        from klayout_tools.route import trunk
        return trunk.Trunk(self.ly, self.top, self.sc, self.T, net, rules=self.rules, **kw)

    def line(self, t, y, **kw):
        import klayout.db as db
        a, b = db.DPoint(self.box.left, y), db.DPoint(self.box.right, y + 1.0)       # a little off: drawn straight
        return t.line(t.layer_for(a, b), a, b, **kw)

    @staticmethod
    def at(x, y):
        import klayout.db as db
        return db.DPoint(x, y)

    def shapes(self):
        return sum(self.top.shapes(li).size() for li in self.ly.layer_indexes())

    def test_supplies(self):
        """Every pin has a tap of its own onto the trunk; with the rest routed, clean in both decks."""
        from klayout_tools.route import maze
        from klayout_tools.schematic import check
        from klayout_tools.verify import signoff
        for net, y in (("VDD", self.box.top + 3), ("VSS", self.box.bottom - 3)):
            t = self.trunk(net)
            pieces = len(t.pieces())
            line = self.line(t, y)
            self.assertEqual((line.width, line.blocked, line.a.y == line.b.y), (2.0, [], True))
            out = t.draw(line)
            self.assertEqual((len(out.taps), out.others, out.failed), (pieces, [], []))
            self.assertEqual(len(t.pieces()), 1)
            for tap in out.taps:
                self.assertTrue(line.box.contains(tap.landings[1]), (net, tap.landings))
                self.assertEqual(tap.violations, [])
                self.assertEqual(tap.width, 2.0)
            self.assertLess(sum(r.narrow for r in out.taps), 0.2 * sum(r.length for r in out.taps))
        _, failed = maze.route_opens(self.ly, self.top, self.sc, self.T, rules=self.rules, taper=True)
        self.assertEqual(failed, [])
        result = check.check(self.ly, self.top, self.sc, self.T)
        self.assertFalse(result.shorts or result.opens, result.summary())
        work = tempfile.mkdtemp(prefix="route_trunk_")
        self.addCleanup(shutil.rmtree, work, True)
        gds = os.path.join(work, "ota5t.gds")
        self.ly.write(gds)
        for run in (signoff.klayout_drc, signoff.magic_drc):
            d = os.path.join(work, run.__name__)
            os.makedirs(d)
            self.assertEqual(run(gds, "ota5t", d, pdk=self.PDK), {})

    def test_across_other_nets(self):
        """A line that would touch or crowd another net is refused by that net's name, and nothing is drawn."""
        import klayout.db as db
        from klayout_tools.route import maze
        metal = self.trunk("VDD").router.layers[-2].name
        y = self.box.top + 3
        self.trunk("VSS").draw(self.trunk("VSS").line(metal, db.DPoint(self.box.left, y), db.DPoint(self.box.right, y)))
        before = self.shapes()
        t = self.trunk("VDD")
        for at, why in ((y + 1.0, "%s of VSS is in the way" % metal), (y + 2.1, "closer than .* to %s of VSS" % metal)):
            line = t.line(metal, db.DPoint(self.box.left, at), db.DPoint(self.box.right, at))
            self.assertTrue(line.blocked)
            with self.assertRaisesRegex(maze.NoRoute, why):
                t.draw(line)
        clear = t.line(metal, db.DPoint(self.box.left, y + 3), db.DPoint(self.box.right, y + 3))
        self.assertEqual(clear.blocked, [])
        with self.assertRaisesRegex(maze.NoRoute, "no length"):
            t.draw(t.line(metal, db.DPoint(0, y + 9), db.DPoint(0, y + 9)))
        with self.assertRaises(KeyError):
            self.trunk("NOPE")
        self.assertEqual(self.shapes(), before)

    def test_a_pin_walled_in(self):
        """The other pins are joined, the walled-in one is named; with all of them walled in, no trunk is left."""
        import klayout.db as db
        from klayout_tools.route import maze
        from klayout_tools.schematic import importer
        names = sorted(importer.instances_by_name(self.top))

        def wall(name):
            box = importer.instances_by_name(self.top)[name].dbbox().enlarged(1.5, 1.5)
            ring = db.Region(box.enlarged(0.5, 0.5).to_itype(0.001)) - db.Region(box.to_itype(0.001))
            for layer in self.trunk("VDD").router.layers:
                self.top.shapes(self.ly.layer(*self.T.layer(layer.name))).insert(ring)
        loads = [n for n in names if n[-1] in "34"]
        wall(loads[0])
        t = self.trunk("VDD")
        out = t.draw(self.line(t, self.box.top + 6))
        self.assertTrue(out.taps)
        self.assertEqual({pin.split(".")[0] for pin, _ in out.failed}, {loads[0]})
        self.setUp()
        for name in loads:
            wall(name)
        before = self.shapes()
        t = self.trunk("VDD")
        with self.assertRaisesRegex(maze.NoRoute, "no pin of VDD can be joined"):
            t.draw(self.line(t, self.box.top + 6))
        self.assertEqual(self.shapes(), before)

    def test_a_wire_that_is_there(self):
        """The pins joined to a wire drawn earlier; joined once, there is nothing left to do."""
        from klayout_tools.route import trunk
        from klayout_tools.route.branches import ownership
        t = self.trunk("VDD")
        line = self.line(t, self.box.top + 3)
        t._route_of(line).insert(self.ly, self.top, self.T)
        branch = next(tag[0] for li in self.ly.layer_indexes() for s in self.top.shapes(li).each()
                      if (tag := ownership(s)) is not None)
        metal = trunk.branch_metal(self.ly, self.top, self.T, branch)
        self.assertEqual(list(metal), [line.layer])
        out = self.trunk("VDD").tap(metal)
        self.assertTrue(out.taps)
        self.assertEqual((out.trunk, out.others, out.failed), (None, [], []))
        again = self.trunk("VDD").tap(metal)
        self.assertEqual((again.routes, again.failed), ([], []))

    def test_dragged(self):
        """Drag Segment moves the trunk, and its taps stay on it."""
        import klayout.db as db
        from klayout_tools.route import drag
        t = self.trunk("VDD")
        line = self.line(t, self.box.top + 3)
        taps = len(t.draw(line).taps)
        for by in (0.8, -1.2):
            chain, run = drag.pick(self.ly, self.top, self.T, self.at(self.box.left + 0.2, line.a.y * 0.001))
            plan = drag.plan_drag(self.ly, self.top, self.T, chain, run, db.Vector(0, int(by * 1000)))
            self.assertEqual((plan.violations, len(plan.others)), ([], taps))
            drag.commit(self.ly, self.top, self.T, plan)
            line.a = line.a + db.Vector(0, int(by * 1000))
            self.assertEqual(len(self.trunk("VDD").pieces()), 1)

    def test_upper_metals(self):
        """On each metal above those the router uses by itself, up to the top one, taps and all clean in both decks."""
        from klayout_tools.core import limits
        from klayout_tools.route import maze, trunk
        from klayout_tools.schematic import check
        from klayout_tools.verify import signoff
        names = limits.metals(self.T)
        usual = list(maze.DEFAULT_LAYERS[self.PDK])
        above = [n for n in names if n not in usual]
        self.assertEqual(len(above), 2)
        for k, (net, name) in enumerate(zip(("VDD", "VSS"), above)):
            layers = trunk.metals_to(self.ly, self.T, usual, int(name[-1]))
            self.assertEqual(layers[-1], name)
            t = self.trunk(net, layers=layers)
            y = self.box.bottom - 4 if k else self.box.top + 4
            line = t.line(name, self.at(self.box.left, y), self.at(self.box.right, y))
            out = t.draw(line)
            self.assertTrue(out.taps)
            self.assertEqual((out.others, out.failed, [r.violations for r in out.routes if r.violations]), ([], [], []))
            self.assertLess(sum(r.narrow for r in out.taps), 0.3 * sum(r.length for r in out.taps))
        self.assertFalse({"VDD", "VSS"} & set(check.check(self.ly, self.top, self.sc, self.T).opens))
        _, failed = maze.route_opens(self.ly, self.top, self.sc, self.T)
        self.assertEqual(failed, [])
        work = tempfile.mkdtemp(prefix="route_trunk_")
        self.addCleanup(shutil.rmtree, work, True)
        gds = os.path.join(work, "ota5t.gds")
        self.ly.write(gds)
        for run in (signoff.klayout_drc, signoff.magic_drc):
            d = os.path.join(work, run.__name__)
            os.makedirs(d)
            self.assertEqual(run(gds, "ota5t", d, pdk=self.PDK), {})
        limits.set(self.ly, self.T, top_metal=usual[-1])
        with self.assertRaisesRegex(ValueError, "highest metal"):
            trunk.metals_to(self.ly, self.T, usual, int(above[0][-1]))
        with self.assertRaisesRegex(ValueError, "no metal 9"):
            trunk.metals_to(self.ly, self.T, usual, 9)

    def test_wider_than_the_taps(self):
        t = self.trunk("VDD")
        t.width = 4.0
        line = self.line(t, self.box.top + 4)
        self.assertEqual(line.width, 4.0)
        out = t.draw(line)
        self.assertEqual((out.trunk.width, {r.width for r in out.taps}, out.failed), (4.0, {2.0}, []))


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestTrunkSky130(_Trunk, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestTrunkGf180(_Trunk, unittest.TestCase):
    PDK = "gf180mcuD"


if __name__ == "__main__":
    unittest.main()
