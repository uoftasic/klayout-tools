"""Wiring repaired after devices are drawn again with other contacts (RTE-4, ``route.refit``), on a routed 5T OTA of
both PDKs: which devices are found, what is left alone, and signoff of the result.

    python3 -m unittest tests.route.test_refit
"""

import copy
import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

HAVE_NETGEN = shutil.which("netgen") is not None
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "gf180mcuD", "libs.tech",
                                                    "magic"))
PLACES = {"3": (-7, 10), "4": (7, 10), "1": (-7, 0), "2": (7, 0), "5": (0, -10)}      # by the last digit of the name


class _Refit:
    PDK, NAME, SPICE = None, None, None         # NAME: "XM%d" or "M%d"; SPICE: a device line's W, L and nf

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        kmp.register(cls.PDK)
        cls.T = pdk_rules.get(cls.PDK)
        cls.netlist = os.path.join(REPO, "designs", "ota5t", cls.PDK, "ota5t.spice")
        cls.routed = cls.build()

    @classmethod
    def build(cls, wide=None):
        """(layout, cell, sidecar) of the OTA, spaced so that devices can grow, routed and labelled. ``wide``: (net,
        width in um) routed first."""
        import klayout.db as db
        from klayout_tools.route import maze
        from klayout_tools.schematic import importer
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("ota5t")
        _, sc = importer.import_file(ly, top, cls.netlist, cls.PDK)
        for name, inst in importer.instances_by_name(top).items():
            to = db.DPoint(*PLACES[name[-1]]) - inst.dbbox().center()
            inst.transform(db.DTrans(round(to.x / 0.005) * 0.005, round(to.y / 0.005) * 0.005))
        if wide:
            _, failed = maze.route_opens(ly, top, sc, cls.T, nets={wide[0]}, width=wide[1])
            assert not failed, failed
        _, failed = maze.route_opens(ly, top, sc, cls.T)
        assert not failed, failed
        router = maze.Router(ly, top, cls.T)
        maze.fix_min_area(router)
        maze.label_ports(router, maze.net_terminals(ly, top, sc, cls.T), sc["ports"])
        return ly, top, sc

    def setUp(self):
        import klayout.db as db
        ly, top, sc = self.routed
        self.ly = db.Layout()
        self.ly.assign(ly)
        self.top, self.sc = self.ly.cell(top.name), copy.deepcopy(sc)

    def name(self, number):
        return self.NAME % number

    def change(self, number, **params):
        """The device drawn again with ``params``, which the link expects too (as after an update)."""
        from klayout_tools.schematic import importer
        name = self.name(number)
        importer.instances_by_name(self.top)[name].change_pcell_parameters(params)
        have = self.sc["instances"][name]["params"]
        have.update({k: v for k, v in params.items() if k in have})
        return name

    def check(self):
        from klayout_tools.schematic import check
        return check.check(self.ly, self.top, self.sc, self.T)

    def assertConnected(self):
        r = self.check()
        self.assertTrue(r.clean and not r.floating, r.summary())

    def wires(self):
        """{layer: [shape text]} of the cell's own shapes."""
        return {str(self.ly.get_info(li)): sorted(s.to_s() for s in self.top.shapes(li).each())
                for li in self.ly.layer_indexes() if not self.top.shapes(li).is_empty()}

    def changed(self):
        from klayout_tools.route import refit
        return refit.changed(self.ly, self.top, self.sc, self.T)

    def refit(self, *numbers, **kw):
        from klayout_tools.route import refit
        if not numbers:
            return refit.refit_changed(self.ly, self.top, self.sc, self.T, **kw)
        return refit.refit(self.ly, self.top, self.sc, self.T, [self.name(n) for n in numbers], **kw)

    def test_a_device_as_it_was(self):
        """Nothing is found, and a device named all the same keeps every wire."""
        from klayout_tools.route import branches
        branches.adopt(self.ly, self.top, self.T)
        before = self.wires()
        self.assertEqual(self.changed(), [])
        self.assertEqual(self.refit().devices, [])
        rep = self.refit(1, 3, 5)
        self.assertEqual((rep.cut, rep.routes, rep.stubs, rep.failed, rep.manual), (0, [], 0, [], []))
        self.assertEqual(self.wires(), before)

    def test_changed_devices(self):
        """Found by their wires alone, and connected again: wider, narrower, other fingers, longer, several at once."""
        for changes in ({1: {"w": 3.0}}, {1: {"w": 1.0}}, {5: {"nf": 4}}, {2: {"nf": 1}}, {3: {"l": 2.0}},
                        {1: {"w": 3.0}, 2: {"w": 3.0}}, {3: {"w": 0.5, "l": 2.0, "nf": 3}, 5: {"w": 1.5, "nf": 3}}):
            with self.subTest(changes=changes):
                self.setUp()
                names = {self.change(n, **params) for n, params in changes.items()}
                self.assertFalse(self.check().clean)
                self.assertLessEqual(names, set(self.changed()))
                every = sum(self.top.shapes(li).size() for li in self.ly.layer_indexes())
                rep = self.refit()
                self.assertEqual((rep.failed, rep.manual), ([], []))
                self.assertGreater(len(rep.routes), 0)
                self.assertLess(rep.cut, every / 2)
                self.assertConnected()

    def update(self, *swaps):
        """The layout updated from its schematic with ``swaps`` ((old, new) texts), as Update from schematic does."""
        from klayout_tools.schematic.session import Session
        work = tempfile.mkdtemp(prefix="kt_refit_")
        self.addCleanup(shutil.rmtree, work, True)
        spice = os.path.join(work, "ota5t.spice")
        shutil.copy(self.netlist, spice)
        session = Session()
        session._store(self.ly, self.top.name, self.sc, os.path.join(work, "ota5t.gds"), self.PDK)
        with open(spice) as f:
            text = f.read()
        for old, new in swaps:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        with open(spice, "w") as f:
            f.write(text)
        report = session.update(self.ly, self.top, spice, os.path.join(work, "ota5t.gds"))
        self.sc = session.link(self.ly, os.path.join(work, "ota5t.gds"), self.top)["sidecar"]
        return report

    def test_updated_from_the_schematic(self):
        """Terminals on other nets: the input pair's gates crossed over, then its drains."""
        m1, m2 = self.name(1), self.name(2)
        for swaps, names in (([("%s N1 VINP" % m1, "%s N1 VINN" % m1), ("%s VOUT VINN" % m2, "%s VOUT VINP" % m2)],
                              {m1, m2}),
                             ([("%s N1 VINP" % m1, "%s VOUT VINP" % m1), ("%s VOUT VINN" % m2, "%s N1 VINN" % m2)],
                              {m1, m2})):
            with self.subTest(swaps=swaps):
                self.setUp()
                self.update(*swaps)
                self.assertFalse(self.check().clean)
                rep = self.refit()
                self.assertEqual((rep.failed, rep.manual), ([], []))
                self.assertLessEqual(names, set(rep.devices))
                self.assertConnected()

    def test_folded(self):
        from klayout_tools.schematic import fold
        rep = fold.fold(self.ly, self.top, self.sc, self.T, [self.name(1), self.name(2)], 3.2)
        self.assertEqual(len(rep["folded"]), 2, rep)
        self.assertFalse(self.check().clean)
        done = self.refit()
        self.assertEqual((done.failed, done.manual), ([], []))
        self.assertConnected()

    def test_changed_again_and_again(self):
        """Each shape keeps a tag of its own when the same wires are cut several times."""
        from klayout_tools.route import branches
        for params in ({"nf": 4}, {"nf": 1}, {"nf": 3, "w": 1.5}, {"nf": 2, "w": 2.0}):
            self.change(5, **params)
            self.assertEqual(self.refit().failed, [])
            self.assertConnected()
            tags = [branches.ownership(s) for li in self.ly.layer_indexes() for s in self.top.shapes(li).each()]
            tags = [t for t in tags if t is not None]
            self.assertEqual(len(tags), len(set(tags)))

    def test_moved_device(self):
        """A device moved without its wires (KLayout's own Move)."""
        import klayout.db as db
        from klayout_tools.schematic import importer
        importer.instances_by_name(self.top)[self.name(5)].transform(db.DTrans(3.0, -2.0))
        self.assertFalse(self.check().clean)
        self.assertEqual(self.refit(5).failed, [])
        self.assertConnected()

    def test_net_without_wires_stays_open(self):
        from klayout_tools.route import nets
        nets.unroute_nets(self.ly, self.top, self.sc, self.T, {"VOUT"})
        before = len(self.check().opens["VOUT"])
        self.change(2, w=3.0)
        rep = self.refit()
        self.assertNotIn("VOUT", {r.net for r in rep.routes})
        r = self.check()
        self.assertEqual((sorted(r.opens), r.shorts), (["VOUT"], []))
        self.assertEqual(len(r.opens["VOUT"]), before)

    def test_width_of_the_net_is_kept(self):
        from klayout_tools.route import branches
        self.ly, self.top, sc = self.build(wide=("TAIL", 0.6))
        self.sc = copy.deepcopy(sc)
        self.change(5, nf=4)
        rep = self.refit()
        self.assertEqual(rep.failed, [])
        self.assertConnected()
        new = {r.branch: r.net for r in rep.routes}
        widths = {}
        for li in self.ly.layer_indexes():
            for shape in self.top.shapes(li).each():
                tag = branches.ownership(shape)
                if tag is not None and tag[0] in new:
                    widths.setdefault(new[tag[0]], set()).add(branches.width_of(shape))
        self.assertEqual({w for w in widths["TAIL"] if w}, {0.6})
        self.assertFalse({w for net, found in widths.items() if net != "TAIL" for w in found if w}, widths)

    def test_no_room(self):
        """A device grown into its neighbour needs room: it is named, and its wiring is left as it is."""
        from klayout_tools.route import branches
        branches.adopt(self.ly, self.top, self.T)
        before = self.wires()
        for length in (12.0, 13.0):                 # guard ring against guard ring, then onto the other's terminals
            with self.subTest(length=length):
                self.change(1, l=length)
                rep = self.refit(1)
                self.assertEqual([name for name, _ in rep.manual], [self.name(1)])
                self.assertIn("too close to %s: make room" % self.name(2), rep.manual[0][1])
                self.assertEqual((rep.cut, rep.routes), (0, []))
                self.assertEqual(self.wires(), before)

    def test_wiring_a_parent_lands_on(self):
        """A wire that no longer fits, but that wiring in a cell above lands on, is kept and named."""
        import klayout.db as db
        from klayout_tools.route import branches
        branches.adopt(self.ly, self.top, self.T)
        self.change(5, nf=4)
        name = self.T.stack[1][0]
        li = self.ly.layer(*self.T.layer(name))
        over = db.Region(self.top.shapes(li)) & db.Box(-3000, -12500, 3000, -8000)
        parent = self.ly.create_cell("parent")
        parent.insert(db.CellInstArray(self.top.cell_index(), db.Trans()))
        parent.shapes(li).insert(over)
        rep = self.refit(5)
        self.assertTrue(rep.manual)
        self.assertEqual({name for name, _ in rep.manual}, {self.name(5)})
        self.assertTrue((over - db.Region(self.top.begin_shapes_rec(li))).is_empty())

    def test_wire_drawn_by_hand(self):
        """Wiring without branch tags is repaired like the router's."""
        import klayout.db as db
        for li in self.ly.layer_indexes():
            shapes = [s.polygon for s in self.top.shapes(li).each() if not s.is_text()]
            for shape in [s for s in self.top.shapes(li).each() if not s.is_text()]:
                shape.delete()
            for polygon in shapes:
                self.top.shapes(li).insert(db.Polygon(polygon))
        self.change(1, w=1.0)
        rep = self.refit()
        self.assertEqual((rep.failed, rep.manual), ([], []))
        self.assertConnected()

    def test_short_of_two_ports_is_no_device(self):
        """A wire with two port labels on it is shorted by its labels, not by a device: nothing is found, and Reconnect
        changed devices leaves it to the check instead of failing."""
        import klayout.db as db
        from klayout_tools.route import branches
        from klayout_tools.schematic import importer
        from klayout_tools.schematic.terminals import inside_point
        box = importer.instances_by_name(self.top)[self.name(1)].bbox()
        shape = next((name, s) for name in self.T.label if name in self.T.layers
                     for s in self.top.shapes(self.ly.find_layer(*self.T.layer(name))).each_touching(box)
                     if branches.ownership(s) is not None)
        at = inside_point(shape[1].polygon, self.ly.dbu)
        for port in self.sc["ports"][:2]:
            self.top.shapes(self.ly.layer(*self.T.label[shape[0]])).insert(db.DText(port, at.x, at.y))
        self.assertEqual(self.changed(), [])
        self.assertEqual(self.refit().devices, [])

    def test_failure_of_an_earlier_round_is_told(self):
        from unittest.mock import patch
        from klayout_tools.route import refit
        from klayout_tools.route import nets
        nets.unroute_nets(self.ly, self.top, self.sc, self.T, {"VOUT"})
        rounds = iter([refit.Report(["A"], failed=[("VOUT", "no path"), ("TAIL", "no path")]), refit.Report(["B"])])
        with patch.object(refit, "changed", side_effect=[["A"], ["B"], []]), \
                patch.object(refit, "refit", side_effect=lambda *a: next(rounds)):
            rep = self.refit()
        self.assertEqual((rep.devices, rep.failed), (["A", "B"], [("VOUT", "no path")]))   # TAIL is closed by now
        self.assertIn("not routed: VOUT (no path)", refit.describe(rep))

    def test_highest_metal_is_kept(self):
        from klayout_tools.core import limits
        limits.set(self.ly, self.T, top_metal=self.T.stack[1][0])
        self.change(5, nf=4)
        above = {str(self.ly.get_info(self.ly.layer(*self.T.layer(m)))) for m, _, _, _ in self.T.stack[2:]}
        before = {layer: len(shapes) for layer, shapes in self.wires().items() if layer in above}
        self.refit()
        for layer, shapes in self.wires().items():
            if layer in above:
                self.assertLessEqual(len(shapes), before.get(layer, 0), layer)

    @unittest.skipUnless(HAVE_NETGEN, "needs netgen")
    def test_signoff(self):
        """Three devices changed: clean in both DRC decks, matching in both LVS engines (the ports' labels too)."""
        from klayout_tools.verify import signoff
        work = tempfile.mkdtemp(prefix="kt_refit_")
        self.addCleanup(shutil.rmtree, work, True)
        changes = {1: (3.0, 0.5, 4), 3: (0.5, 2.0, 3), 5: (1.5, 2.0, 1)}
        with open(self.netlist) as f:
            lines = f.read().splitlines()
        for number, (w, l, nf) in changes.items():
            name = self.change(number, w=w, l=l, nf=nf)
            k = next(k for k, line in enumerate(lines) if line.startswith(name + " "))
            lines[k] = " ".join(lines[k].split()[:6] + [self.SPICE % (l, w * nf, nf)])
        rep = self.refit()
        self.assertEqual((rep.failed, rep.manual), ([], []))
        self.assertConnected()
        gds, spice = os.path.join(work, "ota5t.gds"), os.path.join(work, "ota5t.spice")
        self.ly.write(gds)
        with open(spice, "w") as f:
            f.write("\n".join(lines) + "\n")
        for engine in (signoff.klayout_drc, signoff.magic_drc):
            run = os.path.join(work, engine.__name__)
            os.makedirs(run)
            self.assertEqual(engine(gds, "ota5t", run, self.PDK), {}, engine.__name__)
        for engine in (signoff.klayout_lvs, signoff.netgen_compare):
            run = os.path.join(work, engine.__name__)
            os.makedirs(run)
            self.assertTrue(engine(gds, "ota5t", spice, run, self.PDK)[0], engine.__name__)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestRefitSky130(_Refit, unittest.TestCase):
    PDK, NAME, SPICE = "sky130A", "XM%d", "L=%g W=%g nf=%d"

    def test_reference_designs_need_nothing(self):
        """No false alarm on finished layouts, standard cells in a row (twophase) and resistors (ldo) among them."""
        import klayout.db as db
        from klayout_tools.core import sidecar
        from klayout_tools.route import refit
        from klayout_tools.schematic import importer
        for design in ("ota5t", "ldo", "twophase"):
            with self.subTest(design):
                gds = os.path.join(REPO, "designs", design, self.PDK, design + ".gds")
                ly = db.Layout()
                ly.read(gds)
                link = importer.read_sidecar(sidecar.path(gds))
                self.assertEqual(refit.changed(ly, ly.cell(design), link, self.T), [])


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestRefitGf180(_Refit, unittest.TestCase):
    PDK, NAME, SPICE = "gf180mcuD", "M%d", "L=%gu W=%gu nf=%d"

    def test_wires_in_the_way(self):
        """Four short fingers, where the wires that still fit close in a drain: they are routed again around the
        device, and what is farther away than that stays."""
        from klayout_tools.route import branches, refit
        from klayout_tools.schematic import importer
        branches.adopt(self.ly, self.top, self.T)
        self.change(4, w=0.5, l=1.0, nf=4)
        reach = refit.REACH + 1.0                                           # and the spacing around the device's box
        around = importer.instances_by_name(self.top)["M4"].dbbox().enlarged(reach, reach)

        def far():
            return sorted("%s %s" % (self.ly.get_info(li), s.dbbox()) for li in self.ly.layer_indexes()
                          for s in self.top.shapes(li).each() if not s.is_text() and not s.dbbox().touches(around))
        before = far()
        self.assertGreater(len(before), 20)
        rep = self.refit(4)
        self.assertEqual((rep.failed, rep.manual), ([], []))
        self.assertConnected()
        self.assertLessEqual(set(before), set(far()))


if __name__ == "__main__":
    unittest.main()
