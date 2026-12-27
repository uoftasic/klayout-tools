"""A room copied, as is or mirrored, or made a block, keeps its abutted transistors (PLC-3): the swapped source and
drain, the record, and gf180mcuD's implant fill. Then routed: the connectivity check is clean, both DRC decks show
nothing beyond what the unabutted cells do, and both LVS engines match, on sky130A and gf180mcuD.

    python3 -m unittest tests.schematic.test_room_abut      (about two minutes)
"""

import os
import shutil
import tempfile
import unittest

from tests.schematic.test_abut import ROUTED
from tests.schematic.test_devices import HAVE_GF, HAVE_MAGIC, HAVE_NETGEN

NETLIST = """.subckt pair A B O M VSS SUB
{x}M1 O A M SUB {model} L=0.5{u} W=4{u} nf=2
{x}M2 M B VSS SUB {model} L=0.5{u} W=4{u} nf=2
.ends
.subckt t A1 B1 O1 M1 A2 B2 O2 M2 VSS
x1 A1 B1 O1 M1 VSS SUB pair
x2 A2 B2 O2 M2 VSS SUB pair
.ends
"""
KINDS = {"sky130A": {"model": "sky130_fd_pr__nfet_01v8", "u": "", "x": "X"},
         "gf180mcuD": {"model": "nfet_03v3", "u": "u", "x": ""}}      # the gf180mcuD deck reads M device lines


class _RoomAbut:
    PDK = None

    def setUp(self):
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk
        from klayout_tools.schematic import abut, importer, rooms
        kmp.register(self.PDK)
        self.work = tempfile.mkdtemp(prefix="kt_room_abut_")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.spice = os.path.join(self.work, "t.spice")
        with open(self.spice, "w") as f:
            f.write(NETLIST.format(**KINDS[self.PDK]))
        self.table = pdk.get(self.PDK)
        self.m1, self.m2 = [KINDS[self.PDK]["x"] + n for n in ("M1", "M2")]
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("t")
        _, self.sc = importer.import_file(self.ly, self.top, self.spice, self.PDK, subckt="t")
        for inst in importer.instances_by_name(self.top).values():
            inst.change_pcell_parameters({"guard": 0})
        self.before = self.drc("before")
        rep = abut.abut(self.ly, self.top, self.sc, self.table, "x1/" + self.m1, "x1/" + self.m2)
        self.assertEqual((rep["net"], len(rep["swapped"])), ("M1", 1))     # both have drains at the ends until swapped
        self.filled = rep["filled"]
        rooms.fit(self.ly, self.top, self.sc)
        self.route()

    def route(self):
        from klayout_tools import route
        _, failed = route.route_opens(self.ly, self.top, self.sc, self.table)
        self.assertEqual(failed, [])
        res = self.check()
        self.assertTrue(res.clean, res.summary())

    def check(self):
        from klayout_tools.schematic import check
        return check.check(self.ly, self.top, self.sc, self.table)

    def drc(self, name):
        from klayout_tools.verify import signoff
        gds, w = os.path.join(self.work, name + ".gds"), os.path.join(self.work, name)
        os.makedirs(w, exist_ok=True)
        self.ly.write(gds)
        return {"klayout": set(signoff.klayout_drc(gds, "t", w, self.PDK)),
                "magic": set(signoff.magic_drc(gds, "t", w, self.PDK))}

    def signoff(self, name):
        from klayout_tools import route
        from klayout_tools.verify import signoff
        router = route.Router(self.ly, self.top, self.table)
        route.label_ports(router, route.net_terminals(self.ly, self.top, self.sc, self.table), self.sc["ports"])
        route.fix_min_area(route.Router(self.ly, self.top, self.table))
        for deck, errors in self.drc(name).items():
            self.assertLessEqual(errors, self.before[deck] | ROUTED[self.PDK], (name, deck))
        gds, w = os.path.join(self.work, name + ".gds"), os.path.join(self.work, name)
        ok, info = signoff.klayout_lvs(gds, "t", self.spice, os.path.join(w, "kl"), self.PDK, substrate="SUB")
        self.assertTrue(ok, info["circuits"])
        if HAVE_NETGEN:
            os.makedirs(os.path.join(w, "ng"), exist_ok=True)
            ok, report = signoff.netgen_compare(gds, "t", self.spice, os.path.join(w, "ng"), self.PDK)
            with open(report) as f:
                self.assertTrue(ok, f.read()[-1500:])

    def abutted(self, cell, names):
        """Whether ``names`` are recorded as abutted in ``cell``, one of them swapped, with an implant fill if the PDK
        needs one."""
        from klayout_tools.core import props
        from klayout_tools.schematic import abut, importer
        found = [{r[0], r[2]} for r in abut.records(cell, {})]
        self.assertEqual(found.count(set(names)), 1, found)
        have = importer.instances_by_name(cell)
        self.assertEqual(sorted(str(have[n].property(props.MOS_SWAP)) for n in names), ["1", "None"])
        self.assertEqual(abut._fill(self.ly, cell, *names) is not None or
                         abut._fill(self.ly, cell, *names[::-1]) is not None, bool(self.filled))

    def test_copy(self):
        from klayout_tools.schematic import abut, rooms
        for mirror in (False, True, True):                  # the last one onto a room that has an abutment already
            with self.subTest(mirror=mirror):
                rep = rooms.copy(self.ly, self.top, self.sc, self.table, "x1", "x2", mirror=mirror)
                self.assertEqual((len(rep["placed"]), rep["overlaps"]), (2, []))
                self.assertEqual(self.check().shorts, [])
                for room in ("x1/", "x2/"):
                    self.abutted(self.top, [room + self.m1, room + self.m2])
                self.assertEqual(abut.broken(self.ly, self.top, self.sc, self.table), [])
                fills = [c.name for c in self.ly.each_cell() if c.name.startswith("ABUT_FILL")]
                self.assertEqual(len(fills), 2 if self.filled else 0, fills)
                self.route()
        self.signoff("copy")

    def test_make_block(self):
        import klayout.db as db
        from klayout_tools.schematic import extensions, importer, rooms
        rooms.copy(self.ly, self.top, self.sc, self.table, "x1", "x2")
        self.route()
        scratch = db.Layout()
        scratch.dbu = 0.001
        _, block = importer.import_file(scratch, scratch.create_cell("pair"), self.spice, self.PDK, subckt="pair")
        rep = rooms.make_block(self.ly, self.top, self.sc, self.table, "x1", block)
        self.assertEqual((sorted(rep["replaced"]), rep["kept"]), (["x1", "x2"], {}))
        extensions.get("label_ports")(self.ly, self.ly.cell("pair"), block, self.table)      # as Session.make_block
        self.abutted(self.ly.cell("pair"), [self.m1, self.m2])
        self.assertFalse([c for c in self.top.each_child_cell() if self.ly.cell(c).name.startswith("ABUT_FILL")])
        self.route()
        self.signoff("block")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestRoomAbutSky130(_RoomAbut, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestRoomAbutGf180(_RoomAbut, unittest.TestCase):
    PDK = "gf180mcuD"


if __name__ == "__main__":
    unittest.main()
