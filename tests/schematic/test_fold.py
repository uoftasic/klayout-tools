"""Fold (roadmap PLC-3, ``schematic.fold``): linked transistors redrawn with the fingers that fit a height, on sky130A
and gf180mcuD.

* A two-stage buffer with 20, 10 and 1.26 um wide devices folded to 6 um: even finger counts, an odd one only where no
  even count is on the grid, total widths kept. Placed again and routed, it is clean in both DRC decks and matches in
  KLayout LVS and netgen against the schematic's one-finger devices.
* The check compares with the folded parameters; an update from the schematic keeps the fold with the new width, and
  drops it when that width can't be drawn so; a larger height unfolds.
* Too low a height and drain-extended cells are reported, and left as they were.
* A room copied, or made a block, keeps its folds.

    python3 -m unittest tests.schematic.test_fold      (about two minutes)
"""

import os
import shutil
import tempfile
import unittest

from tests.schematic.test_devices import HAVE_GF, HAVE_MAGIC, HAVE_NETGEN

BUFFER = """.subckt t A Y VDD VSS
{x}MP1 B A VDD VDD {p} L={l} W=5{u} nf=1
{x}MN1 B A VSS VSS {n} L={l} W=1.26{u} nf=1
{x}MP2 Y B VDD VDD {p} L={l} W={wide}{u} nf=1
{x}MN2 Y B VSS VSS {n} L={l} W=10{u} nf=1
.ends
"""
ROOMS = """.subckt inv A Y VDD VSS
{x}MP Y A VDD VDD {p} L={l} W=10{u} nf=1
{x}MN Y A VSS VSS {n} L={l} W=5{u} nf=1
.ends
.subckt t A B Y VDD VSS
x1 A B VDD VSS inv
x2 B Y VDD VSS inv
.ends
"""
KINDS = {"sky130A": {"n": "sky130_fd_pr__nfet_01v8", "p": "sky130_fd_pr__pfet_01v8", "l": "0.15", "u": "", "x": "X"},
         "gf180mcuD": {"n": "nfet_03v3", "p": "pfet_03v3", "l": "0.35u", "u": "u", "x": ""}}
EXTENDED = {"sky130A": "sky130_fd_pr__nfet_g5v0d16v0", "gf180mcuD": "nfet_10v0_asym"}


class _Fold:
    PDK = None
    MIN_AREA = None        # the minimum-area rule of the lowest routed metal in the KLayout and the Magic deck

    def setUp(self):
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk
        kmp.register(self.PDK)
        self.table = pdk.get(self.PDK)
        self.x = KINDS[self.PDK]["x"]
        self.work = tempfile.mkdtemp(prefix="kt_fold_")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)

    def netlist(self, text, name="t", **more):
        path = os.path.join(self.work, name + ".spice")
        with open(path, "w") as f:
            f.write(text.format(**dict(KINDS[self.PDK], **more)))
        return path

    def build(self, spice):
        import klayout.db as db
        from klayout_tools.schematic import importer
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("t")
        _, self.sc = importer.import_file(self.ly, self.top, spice, self.PDK, subckt="t")

    def fold(self, limit, names=None):
        from klayout_tools.schematic import fold
        return fold.fold(self.ly, self.top, self.sc, self.table, names, limit)

    def drawn(self, cell=None):
        """{device: (fingers, total width)} as drawn."""
        from klayout_tools.schematic import importer
        out = {}
        for name, inst in importer.instances_by_name(cell or self.top).items():
            if inst.is_pcell():
                p = inst.pcell_parameters_by_name()
                out[name] = (int(p["nf"]), round(p["w"] * p["nf"], 4))
        return out

    def check(self):
        from klayout_tools.schematic import check
        return check.check(self.ly, self.top, self.sc, self.table)

    def signoff(self, spice, name):
        from klayout_tools import route
        from klayout_tools.verify import signoff
        _, failed = route.route_opens(self.ly, self.top, self.sc, self.table)
        self.assertEqual(failed, [])
        route.label_ports(route.Router(self.ly, self.top, self.table),
                          route.net_terminals(self.ly, self.top, self.sc, self.table), self.sc["ports"])
        _, small = route.fix_min_area(route.Router(self.ly, self.top, self.table))
        self.assertTrue(self.check().clean, self.check().summary())
        gds, w = os.path.join(self.work, name + ".gds"), os.path.join(self.work, name)
        os.makedirs(os.path.join(w, "ng"), exist_ok=True)
        self.ly.write(gds)
        # a gate pad with no room to grow to the minimum area is reported by Route all
        self.assertLessEqual(set(signoff.klayout_drc(gds, "t", w, self.PDK)), {self.MIN_AREA[0]} if small else set())
        self.assertLessEqual(set(signoff.magic_drc(gds, "t", w, self.PDK)), {self.MIN_AREA[1]} if small else set())
        ok, info = signoff.klayout_lvs(gds, "t", spice, os.path.join(w, "kl"), self.PDK)
        self.assertTrue(ok, info["circuits"])
        if HAVE_NETGEN:
            ok, report = signoff.netgen_compare(gds, "t", spice, os.path.join(w, "ng"), self.PDK)
            with open(report) as f:
                text = f.read()
            self.assertTrue(ok, text[-1500:])
            self.assertNotIn("property errors", text)

    def test_buffer(self):
        from klayout_tools.schematic import fold, importer, placement
        spice = self.netlist(BUFFER, wide=20)
        self.build(spice)
        mp1, mn1, mp2, mn2 = [self.x + n for n in ("MP1", "MN1", "MP2", "MN2")]
        params = {n: dict(s["params"]) for n, s in self.sc["instances"].items()}
        flat = {n: fold.height(i) - i.pcell_parameters_by_name()["w"]
                for n, i in importer.instances_by_name(self.top).items()}
        limit = max(flat[mn1] + 0.6, 5.5)
        rep = self.fold(limit)
        self.assertEqual((rep["too_tall"], rep["skipped"]), ({}, {}))
        self.assertEqual(rep["kept"], [mn1])
        self.assertEqual({n: w for n, (_, w) in self.drawn().items()}, {mp1: 5.0, mn1: 1.26, mp2: 20.0, mn2: 10.0})
        for name, inst in importer.instances_by_name(self.top).items():
            self.assertLessEqual(fold.height(inst), limit + 1e-6, name)
            if name != mn1:
                self.assertEqual(rep["folded"][name][1] % 2, 0, name)
        self.assertEqual({n: s["params"] for n, s in self.sc["instances"].items()}, params)   # the schematic's stay
        self.assertEqual(self.check().parameters, [])
        placement.place_again(self.ly, self.top, self.sc, self.table, list(self.drawn()))
        self.signoff(spice, "buffer")

        # the schematic's width changes: still folded, to the new width; then to one that is off the grid so
        folded = self.drawn()[mp2][0]
        for wide, want in ((24, (folded, 24.0)), (20.005, (1, 20.005))):
            changed = self.netlist(BUFFER, wide=wide)
            rep, self.sc = importer.eco(self.ly, self.top, self.sc, changed, self.PDK, subckt="t")
            self.assertEqual((rep["updated"], self.drawn()[mp2]), ([mp2], want))
            self.assertEqual(rep["unfolded"], [mp2] if want[0] == 1 else [])
            self.assertEqual(self.check().parameters, [])
        # a height every device fits: as in the schematic
        self.fold(40.0)
        self.assertEqual({n for n, _ in self.drawn().values()}, {1})
        self.assertFalse([n for n, i in importer.instances_by_name(self.top).items() if fold.fingers(i)])

    def test_odd_and_too_low(self):
        from klayout_tools.schematic import fold, importer
        # 4.53 um: no even number of fingers gives a multiple of 0.01 um; Magic would draw 2 x 2.265 as 2 x 2.27
        self.build(self.netlist(BUFFER.replace("W=1.26", "W=4.53"), wide=20))
        mn1, mn2 = self.x + "MN1", self.x + "MN2"
        frame = fold.height(importer.instances_by_name(self.top)[mn1]) - 4.53
        rep = self.fold(frame + 1.6, [mn1])
        self.assertEqual((rep["folded"], self.drawn()[mn1]), ({mn1: (1, 3)}, (3, 4.53)))
        before = self.drawn()
        rep = self.fold(1.0, [mn1, mn2, "nothing"])
        self.assertEqual((rep["folded"], sorted(rep["too_tall"]), list(rep["skipped"])), ({}, [mn1, mn2], ["nothing"]))
        self.assertGreater(rep["too_tall"][mn2], 1.0)
        self.assertEqual(self.drawn(), before)

    def test_drain_extended_is_left_out(self):
        spice = self.netlist(".subckt t D G S B\n{x}M1 D G S B {cell} L={ll} W=12{u} nf=1\n.ends\n",
                             cell=EXTENDED[self.PDK], ll={"sky130A": "0.7", "gf180mcuD": "0.6u"}[self.PDK])
        self.build(spice)
        rep = self.fold(8.0)
        self.assertEqual((rep["folded"], list(rep["skipped"])), ({}, [self.x + "M1"]))
        self.assertIn("fingers", rep["skipped"][self.x + "M1"])
        self.assertEqual(self.drawn(), {self.x + "M1": (1, 12.0)})

    def test_rooms(self):
        import klayout.db as db
        from klayout_tools.schematic import extensions, importer, placement, rooms
        spice = self.netlist(ROOMS)
        self.build(spice)
        rep = self.fold(6.5, ["x1/" + self.x + "MP", "x1/" + self.x + "MN"])
        self.assertEqual(len(rep["folded"]), 2)
        placement.place_again(self.ly, self.top, self.sc, self.table, rooms.members(self.sc, "x1"), room="x1")
        rooms.fit(self.ly, self.top, self.sc)
        rooms.copy(self.ly, self.top, self.sc, self.table, "x1", "x2")
        drawn = self.drawn()
        for dev in ("MP", "MN"):
            self.assertEqual(drawn["x2/" + self.x + dev], drawn["x1/" + self.x + dev])
            self.assertGreater(drawn["x2/" + self.x + dev][0], 1)
        self.assertEqual(self.check().parameters, [])
        scratch = db.Layout()
        scratch.dbu = 0.001
        _, block = importer.import_file(scratch, scratch.create_cell("inv"), spice, self.PDK, subckt="inv")
        rooms.make_block(self.ly, self.top, self.sc, self.table, "x1", block)
        inv = self.ly.cell("inv")
        self.assertEqual(self.drawn(inv), {n[3:]: v for n, v in drawn.items() if n.startswith("x1/")})
        from klayout_tools.schematic import check
        self.assertEqual(check.check(self.ly, inv, block, self.table).parameters, [])
        from klayout_tools import route
        _, failed = route.route_opens(self.ly, inv, block, self.table)
        self.assertEqual(failed, [])
        extensions.get("label_ports")(self.ly, inv, block, self.table)
        route.fix_min_area(route.Router(self.ly, inv, self.table))
        self.signoff(spice, "rooms")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestFoldSky130(_Fold, unittest.TestCase):
    PDK, MIN_AREA = "sky130A", ("m1.6", "met1.6")


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestFoldGf180(_Fold, unittest.TestCase):
    PDK, MIN_AREA = "gf180mcuD", ("M1.3", "M1.3")


if __name__ == "__main__":
    unittest.main()
