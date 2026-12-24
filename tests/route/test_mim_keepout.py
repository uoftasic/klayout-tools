"""Wiring keeps away from MIM capacitors (RTE-16): another net's metal from the bottom plate, and cuts from the
capacitor on every net. Hand-drawn capacitors for the router, the Route tool and the moves; Magic's own cells against
both DRC decks.

    python3 -m unittest tests.route.test_mim_keepout
"""

import os
import shutil
import tempfile
import unittest

import klayout.db as db
from tests.power._util import HAVE_MAGIC
from tests.route.test_maze import T, _box, _cell, _term

from klayout_tools import pdk as pdk_rules
from klayout_tools.route import maze, move
from klayout_tools.route.interactive import Wiring

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


def _capacitor(ly, cell, x=0.0, y=0.0):
    """cap_mim_m3_1 in outline: a 10 um capm on a met3 plate 0.14 um larger."""
    _box(ly, cell, "met3", x - 0.14, y - 0.14, x + 10.14, y + 10.14)
    _box(ly, cell, "capm", x, y, x + 10, y + 10)


def _gap(ly, cell, route, layer):
    """The distance (um) from the route's shapes on ``layer`` to the capacitor."""
    cap = db.Region(cell.begin_shapes_rec(ly.layer(*T.layer("capm")))).merged()
    for d in range(0, 3000, 5):
        if not route.shapes[layer].separation_check(cap, d + 1, False, db.Metrics.Euclidian).is_empty():
            return d * ly.dbu
    return 3.0


class TestTable(unittest.TestCase):
    def test_rules_and_layers_exist(self):
        for table in pdk_rules.tables().values():
            self.assertTrue(table.mim_keepout)
            for cap, (metal, rule, cuts, grow, joined) in table.mim_keepout.items():
                self.assertIn(cap, table.layers)
                self.assertIn(metal, [m for m, *_ in table.stack])
                self.assertGreater(table.um(rule), 0)
                self.assertLess(table.um(grow), table.um(rule))
                if joined:
                    self.assertAlmostEqual(table.um(grow) + table.um(joined), table.um(rule))
                for cut, key in cuts.items():
                    self.assertIn(cut, table.layers)
                    self.assertGreater(table.um(key), 0)


class TestRouter(unittest.TestCase):
    def test_another_net_keeps_off_the_plate(self):
        ly, cell = _cell()
        _capacitor(ly, cell)
        _box(ly, cell, "met3", -8, 10.3, -6, 12.3)
        _box(ly, cell, "met3", 16, 10.3, 18, 12.3)
        a, b = _term("met3", -7, 11.3), _term("met3", 17, 11.3)
        route = maze.Router(ly, cell, T, layers=["met3"]).route(a, b, "F")
        self.assertEqual(route.violations, [])
        self.assertGreaterEqual(_gap(ly, cell, route, "met3"), 1.335)

    def test_a_via_to_the_plate_lands_outside_the_capacitor(self):
        ly, cell = _cell()
        _capacitor(ly, cell)
        _box(ly, cell, "met2", 4, 4, 6, 6)                    # right under the capacitor
        route = maze.Router(ly, cell, T, layers=["met2", "met3"]).route(_term("met2", 5, 5), _term("met3", 5, 5), "C")
        self.assertEqual(route.violations, [])
        self.assertGreaterEqual(_gap(ly, cell, route, "via2"), 0.135)

    def test_a_route_that_does_not_join_its_own_plate_keeps_off_it(self):
        """The plate's net on met3 beside the plate, landing on a met4 strip: the met3 is unrelated to the decks."""
        ly, cell = _cell()
        _capacitor(ly, cell)
        _box(ly, cell, "met4", 16, 10.3, 18, 12.3)            # the net's other end, joined to the plate by met4
        _box(ly, cell, "met4", 10.3, 4, 18, 5)
        _box(ly, cell, "met4", 16, 4, 18, 12.3)
        _box(ly, cell, "met3", 10, 4, 12, 5)
        _box(ly, cell, "via3", 11, 4.4, 11.2, 4.6)
        _box(ly, cell, "met3", -8, 10.3, -6, 12.3)
        r = maze.Router(ly, cell, T, layers=["met3", "met4"])
        route = r.route(_term("met3", -7, 11.3), _term("met4", 17, 11.3), "C")
        self.assertEqual(route.violations, [])

    def test_minimum_area_metal_keeps_off(self):
        ly, cell = _cell()
        _capacitor(ly, cell)
        _box(ly, cell, "met3", 4, 11.4, 4.4, 11.8)            # 0.16 um2 of met3, 1.4 um above the capacitor
        fixed, left = maze.fix_min_area(maze.Router(ly, cell, T, layers=["met3"]))
        self.assertEqual((len(fixed), left), (1, []))
        self.assertGreaterEqual(fixed[0][1].bottom, 11.335)

    def test_violations_are_reported(self):
        ly, cell = _cell()
        _capacitor(ly, cell)
        r = maze.Router(ly, cell, T)

        def rules(name, *xy):
            region = db.Region(db.DBox(*xy).to_itype(ly.dbu))
            return [v[0] for v in r._new_violations({name: region}) if "MIM" in v[0]]
        self.assertEqual(rules("met3", 0, 11, 10, 11.4), ["met3 to a MIM capacitor < 1.34"])
        self.assertEqual(rules("met3", 0, 11.34, 10, 11.74), [])
        self.assertEqual(rules("met3", 4, 10, 4.4, 14), [])                    # a wire that joins the plate
        self.assertEqual(rules("via2", 5, 5, 5.2, 5.2), ["via2 to a MIM capacitor < 0.14"])
        self.assertEqual(rules("via3", 10.1, 5, 10.3, 5.2), ["via3 to a MIM capacitor < 0.14"])
        self.assertEqual(rules("via2", 10.2, 5, 10.4, 5.2), [])


class TestWiring(unittest.TestCase):
    def test_a_leg_beside_the_nets_own_plate(self):
        """By hand, a net may run close to its own plate before it joins it; another net may not."""
        for name, legal in (("C", True), ("F", False)):
            ly, cell = _cell()
            _capacitor(ly, cell)
            _box(ly, cell, "met3", -4, 11, -2, 13)
            start = _term("met3", -3, 11.4)
            terms = {name: [start]}
            if name == "C":
                terms[name].append(_term("met3", 5, 5))
            else:
                terms["C"] = [_term("met3", 5, 5)]
            w = Wiring(maze.Router(ly, cell, T, layers=["met3"]), db.DPoint(-3, 11.4), terms)
            y, x = w._index(db.DPoint(5, 11.0))
            self.assertEqual(bool(w.wire_free[0][y, x]), legal, name)
            leg = db.Region(db.DBox(-2, 10.85, 5, 11.15).to_itype(ly.dbu))
            w._use()
            found = [v for v in w.r._new_violations({"met3": leg}) if "MIM" in v[0]]
            self.assertEqual(found == [], legal, name)


class TestMove(unittest.TestCase):
    def test_a_capacitor_moved_next_to_a_wire(self):
        def router(dx):
            ly, cell = _cell()
            _capacitor(ly, cell, x=dx)
            _box(ly, cell, "met3", 14, 0, 14.3, 10)           # 4 um from the capacitor
            return maze.Router(ly, cell, T)
        old = db.Box(-140, -140, 10140, 10140)
        move._check_spacing(router(0), router(2), old, old.enlarged(2000, 0), db.Vector(2000, 0))
        with self.assertRaisesRegex(maze.NoRoute, "met3 to a MIM capacitor"):
            move._check_spacing(router(0), router(3), old, old.enlarged(3000, 0), db.Vector(3000, 0))


class _Decks(unittest.TestCase):
    """A route of another net past each of the PDK's MIM capacitors and one from below to its bottom plate."""

    def _run(self, pdk, line, cap, below, plate, above):
        import klayout_magic_pcells as kmp
        from klayout_tools.schematic import importer
        from klayout_tools.verify import signoff
        kmp.register(pdk)
        table = pdk_rules.get(pdk)
        work = tempfile.mkdtemp(prefix="mim_keepout_")
        try:
            spice = os.path.join(work, "c.spice")
            with open(spice, "w") as f:
                f.write(".subckt c A C\n%s\n.ends\n" % line)
            ly = db.Layout()
            top = ly.create_cell("c")
            _, sc = importer.import_file(ly, top, spice, pdk)

            def bbox(name):
                return db.Region(top.begin_shapes_rec(ly.layer(*table.layer(name)))).bbox().to_dtype(ly.dbu)

            def pad(name, x, y):
                top.shapes(ly.layer(*table.layer(name))).insert(db.DBox(x - 1, y - 1, x + 1, y + 1))
                return _term(name, x, y)
            c, p = bbox(cap).center(), bbox(plate)
            a, b = pad(plate, p.left - 5, p.top + 1.4), pad(plate, p.right + 5, p.top + 1.4)
            under = pad(below, c.x, p.bottom - 5)
            bottom = maze.net_terminals(ly, top, sc, table)["C"][0]
            for layers, start, end in (([plate], a, b), ([below, plate, above], under, bottom)):
                route = maze.Router(ly, top, table, layers=layers).route(start, end, "N", insert=True)
                self.assertEqual(route.violations, [])
            gds = os.path.join(work, "c.gds")
            ly.write(gds)
            for name, drc in (("KLayout", signoff.klayout_drc), ("Magic", signoff.magic_drc)):
                folder = os.path.join(work, name)
                os.makedirs(folder)
                self.assertEqual(drc(gds, "c", folder, pdk), {}, name)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    @unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
    def test_sky130(self):
        for n, cap, layers in ((1, "capm", ("met2", "met3", "met4")), (2, "cap2m", ("met3", "met4", "met5"))):
            with self.subTest(cap=cap):
                self._run("sky130A", "XC1 A C sky130_fd_pr__cap_mim_m3_%d W=10 L=10" % n, cap, *layers)

    @unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
    def test_gf180(self):
        self._run("gf180mcuD", "XC1 A C cap_mim_2f0fF c_width=10e-6 c_length=10e-6", "fusetop",
                  "metal3", "metal4", "metal5")


if __name__ == "__main__":
    unittest.main()
