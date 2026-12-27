"""Route all routes the nets around a connection that failed again, in other orders (RTE-17, ``maze.route_opens``).

* A two-finger sky130A transistor at L 0.15 um has its gates' contacts at opposite ends. The drain's wire, routed first,
  closes one of them in: the gate stayed open. Now every net is routed, on single transistors and an inverter with a
  four-finger pfet, clean in both DRC decks and matching in KLayout LVS and netgen.
* What does not help is undone: the wires are as they were.
* A net of an earlier priority group is not taken out for a later one.

    python3 -m unittest tests.route.test_rip_up      (about a minute)
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.power._util import HAVE_MAGIC

PFET = ".subckt t G D VDD\nXM1 D G VDD VDD sky130_fd_pr__pfet_01v8 L=0.15 W=5 nf=2\n.ends\n"
NFET = ".subckt t G D VSS\nXM1 D G VSS VSS sky130_fd_pr__nfet_01v8 L=0.18 W=10 nf=4\n.ends\n"
INVERTER = """.subckt t A Y VDD VSS
XMP Y A VDD VDD sky130_fd_pr__pfet_01v8 L=0.15 W=10 nf=4
XMN Y A VSS VSS sky130_fd_pr__nfet_01v8 L=0.15 W=5 nf=2
.ends
"""


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestRipUp(unittest.TestCase):
    def setUp(self):
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk
        kmp.register("sky130A")
        self.table = pdk.get("sky130A")
        self.work = tempfile.mkdtemp(prefix="kt_rip_up_")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)

    def build(self, text):
        import klayout.db as db
        from klayout_tools.schematic import importer
        self.spice = os.path.join(self.work, "t.spice")
        with open(self.spice, "w") as f:
            f.write(text)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("t")
        _, sc = importer.import_file(ly, top, self.spice, "sky130A", subckt="t")
        return ly, top, sc

    def route(self, built, rip=True, **kw):
        """The nets still open after Route all, with or without the second try."""
        from klayout_tools.route import maze
        ly, top, sc = built
        with mock.patch.object(maze, "RIP_FAILURES", maze.RIP_FAILURES if rip else 0), \
                mock.patch.object(maze, "RETRY_FACTOR", 1):
            _, failed = maze.route_opens(ly, top, sc, self.table, limit=60000, **kw)
        return sorted({net for net, _ in failed})

    def drawn(self, built):
        """The cell's own shapes: {layer: Region}."""
        import klayout.db as db
        ly, top, _ = built
        return {li: db.Region(top.shapes(li)) for li in ly.layer_indexes()}

    def assertSameShapes(self, a, b):
        import klayout.db as db
        for li in a.keys() | b.keys():
            self.assertTrue((a.get(li, db.Region()) ^ b.get(li, db.Region())).is_empty(), li)

    def test_every_net_is_routed(self):
        from klayout_tools.route import maze
        from klayout_tools.schematic import check
        from klayout_tools.verify import signoff
        for name, text, was_open in (("pfet", PFET, "G"), ("nfet", NFET, "G"), ("inverter", INVERTER, "A")):
            with self.subTest(name):
                self.assertEqual(self.route(self.build(text), rip=False), [was_open])
                built = ly, top, sc = self.build(text)
                self.assertEqual(self.route(built), [])
                self.assertTrue(check.check(ly, top, sc, self.table).clean)
                terms = maze.net_terminals(ly, top, sc, self.table)
                maze.label_ports(maze.Router(ly, top, self.table), terms, sc["ports"])
                _, small = maze.fix_min_area(maze.Router(ly, top, self.table))
                gds, w = os.path.join(self.work, name + ".gds"), os.path.join(self.work, name)
                os.makedirs(w)
                ly.write(gds)
                # a gate pad with no room to grow to the minimum area is reported by Route all
                self.assertLessEqual(set(signoff.klayout_drc(gds, "t", w, "sky130A")), {"m1.6"} if small else set())
                self.assertLessEqual(set(signoff.magic_drc(gds, "t", w, "sky130A")), {"met1.6"} if small else set())
                ok, info = signoff.klayout_lvs(gds, "t", self.spice, w, "sky130A")
                self.assertTrue(ok, info["circuits"])
                if shutil.which("netgen"):
                    ok, report = signoff.netgen_compare(gds, "t", self.spice, w, "sky130A")
                    self.assertTrue(ok, report)

    def test_undone_when_it_does_not_help(self):
        from klayout_tools.route import maze
        first = self.build(PFET)
        self.assertEqual(self.route(first, rip=False), ["G"])
        built = self.build(PFET)
        plain, taken = maze.Router.route, []

        def route(router, a, b, net, *args, **kw):
            if net == "G":
                taken.append(net)
                raise maze.NoRoute("no path")
            return plain(router, a, b, net, *args, **kw)

        with mock.patch.object(maze.Router, "route", route):
            self.assertEqual(self.route(built), ["G"])
        self.assertGreater(len(taken), 1)                  # tried again with the other wires out
        self.assertSameShapes(self.drawn(first), self.drawn(built))

    def test_priority_is_kept(self):
        # the drain's group comes before the gate's: its wire stays, and the gate stays open
        first, built = self.build(PFET), self.build(PFET)
        order = [["D"], ["VDD"]]
        self.assertEqual(self.route(first, rip=False, priority=order), ["G"])
        self.assertEqual(self.route(built, priority=order), ["G"])
        self.assertSameShapes(self.drawn(first), self.drawn(built))


if __name__ == "__main__":
    unittest.main()
