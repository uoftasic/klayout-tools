"""Schematic-driven layout (python/sdl) on the 5T OTA reference design.

    python3 -m unittest discover -s tests/sdl -t .
"""

import os
import shutil
import sys
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, PY, REPO  # noqa: F401  (paths, temp cache)

if PY not in sys.path:
    sys.path.insert(0, PY)

import pdk_rules  # noqa: E402
from sdl import check, devmap, importer, netlist, terminals  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
OTA = {pdk: os.path.join(REPO, "designs", "ota5t", pdk, "ota5t.spice") for pdk in ("sky130A", "gf180mcuD")}
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
needs_magic = unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")


class TestNetlistAndMap(unittest.TestCase):
    def test_units(self):
        self.assertAlmostEqual(netlist.to_um("4u"), 4.0)
        self.assertAlmostEqual(netlist.to_um("4", 1e-6), 4.0)
        self.assertAlmostEqual(netlist.to_um("0.5e-6", 1.0), 0.5)
        self.assertAlmostEqual(netlist.si("2.2k"), 2200.0)
        self.assertAlmostEqual(netlist.si("1meg"), 1e6)

    def test_ota_both_pdks(self):
        # xschem writes W total and the PDK's own units; Magic's w is per finger, in um
        for pdk, model in (("sky130A", "sky130_fd_pr__nfet_01v8"), ("gf180mcuD", "nfet_03v3")):
            with self.subTest(pdk):
                c = netlist.read_file(OTA[pdk])
                self.assertEqual(c.ports, ["VINP", "VINN", "VBIAS", "VOUT", "VDD", "VSS"])
                want, unmapped = importer.plan(c, pdk)
                self.assertEqual(unmapped, [])
                m1 = next(v for k, v in want.items() if k.endswith("M1"))
                self.assertEqual(m1["cell"], model)
                self.assertEqual(m1["params"], {"w": 2.0, "l": 0.5, "nf": 2})
                self.assertEqual(m1["terminals"], {"D": "N1", "G": "VINP", "S": "TAIL", "B": "VSS"})

    def test_multiplier_and_expressions(self):
        c = netlist.read(".subckt t a b\nXM1 a b a 0 sky130_fd_pr__nfet_01v8 L=0.15 W=3 nf=3 m=2\n.ends\n")
        want, _ = importer.plan(c, "sky130A")
        self.assertEqual(sorted(want), ["XM1#1", "XM1#2"])
        self.assertEqual(want["XM1#1"]["params"], {"w": 1.0, "l": 0.15, "nf": 3})
        with self.assertRaises(ValueError):
            devmap._eval("__import__('os')", {})

    def test_unmapped(self):
        c = netlist.read(".subckt t a b\nXD1 a b sky130_fd_pr__photodiode m=1\n.ends\n")    # photodiodes: not mapped
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(want, {})
        self.assertEqual(len(unmapped), 1)

    def test_missing_parameter(self):
        """A mapped device without a parameter its map needs is reported, not a crash."""
        c = netlist.read(".subckt t a b\nXD1 a b sky130_fd_pr__diode_pw2nd_05v5 area=1e12\n.ends\n")
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(want, {})
        self.assertEqual(unmapped, ["XD1 (sky130_fd_pr__diode_pw2nd_05v5: no perim)"])


class _Layout(unittest.TestCase):
    PDK = "sky130A"

    def setUp(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        self.assertIsNotNone(kmp.register(self.PDK))
        self.db = db
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("ota5t")
        self.report, self.sc = importer.import_file(self.ly, self.top, OTA[self.PDK], self.PDK)
        self.table = pdk_rules.get(self.PDK)


@needs_magic
class TestSky130(_Layout):
    def test_import_and_gds_round_trip(self):
        self.assertEqual(self.report["added"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
        work = tempfile.mkdtemp(prefix="sdl_")
        try:
            gds = os.path.join(work, "ota5t.gds")
            self.ly.write(gds)
            importer.write_sidecar(self.sc, importer.sidecar_path(gds))
            ly2 = self.db.Layout()
            ly2.read(gds)
            names = importer.instances_by_name(ly2.cell("ota5t"))
            self.assertEqual(sorted(names), ["XM1", "XM2", "XM3", "XM4", "XM5"])
            sc2 = importer.read_sidecar(importer.sidecar_path(gds))
            self.assertEqual(sc2["instances"]["XM3"]["terminals"]["G"], "N1")
            self.assertEqual(len(sc2["source"]["sha256"]), 64)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_update_keeps_placement(self):
        inst = importer.instances_by_name(self.top)["XM1"]
        inst.transform(self.db.DTrans(30.0, 40.0))
        where = inst.dcplx_trans.disp
        text = open(OTA["sky130A"]).read().replace("XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=4 nf=2",
                                                   "XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=6 nf=2")
        text = "\n".join(l for l in text.splitlines() if not l.startswith("XM5 ")) + "\n"
        text = text.replace(".ends", "XM6 VOUT VBIAS VSS VSS sky130_fd_pr__nfet_01v8 L=1 W=1 nf=1\n.ends")
        rep, _ = importer.apply(self.ly, self.top, netlist.read(text), "sky130A")
        self.assertEqual(rep["updated"], ["XM1"])
        self.assertEqual(rep["added"], ["XM6"])
        self.assertEqual(rep["removed"], ["XM5"])
        inst = importer.instances_by_name(self.top)["XM1"]
        self.assertEqual(inst.dcplx_trans.disp, where)
        self.assertAlmostEqual(inst.pcell_parameters_by_name()["w"], 3.0)
        self.assertIn("XM5", importer.instances_by_name(self.top))      # reported, never deleted

    def test_geometric_terminals_match_magic_labels(self):
        # sky130A cells label their terminals (D0, S1, G0 ...): each label must sit on a terminal of that name
        for name, inst in importer.instances_by_name(self.top).items():
            terms = terminals.mos_terminals(self.ly, inst, name, self.table)
            labels = terminals.label_terminals(self.ly, inst, name, self.table.label["li"])
            for text, p in labels.items():
                kind = text.rstrip("0123456789")
                if kind not in "DSG":
                    continue
                with self.subTest(instance=name, label=text):
                    hits = [t.name for t in terms if t.box.enlarged(0.2, 0.2).contains(p)]
                    self.assertIn(kind, hits, (p, [(t.name, t.box) for t in terms]))

    def test_unrouted(self):
        r = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(r.nets, 8)
        self.assertEqual(sorted(r.opens), ["N1", "TAIL", "VBIAS", "VDD", "VINN", "VINP", "VOUT", "VSS"])
        self.assertEqual(r.shorts, [])
        self.assertEqual(r.floating, [])

    def _pad(self, t):
        """mcon on the terminal's li, a met1 pad and a via up to met2 (the cells draw no met2)."""
        L = {n: self.ly.layer(*self.table.layer(n)) for n in ("mcon", "met1", "via", "met2")}
        for layer, h in (("mcon", 0.085), ("met1", 0.15), ("via", 0.075), ("met2", 0.15)):
            self.top.shapes(L[layer]).insert(self.db.DBox(t.at.x - h, t.at.y - h, t.at.x + h, t.at.y + h))
        return L["met2"]

    def _bridge(self, a, b):
        """Join two S/D terminals on met2 (an L-shaped route)."""
        m2 = self._pad(a)
        self._pad(b)
        y = a.at.y
        self.top.shapes(m2).insert(self.db.DBox(min(a.at.x, b.at.x) - 0.15, y - 0.15,
                                                max(a.at.x, b.at.x) + 0.15, y + 0.15))
        self.top.shapes(m2).insert(self.db.DBox(b.at.x - 0.15, min(y, b.at.y) - 0.15,
                                                b.at.x + 0.15, max(y, b.at.y) + 0.15))

    def test_connection_and_short(self):
        insts = importer.instances_by_name(self.top)
        m1 = terminals.mos_terminals(self.ly, insts["XM1"], "XM1", self.table)
        d = [t for t in m1 if t.name == "D"]
        s = [t for t in m1 if t.name == "S"]
        before = check.check(self.ly, self.top, self.sc, self.table)
        self._bridge(d[0], d[1])                    # XM1's two drain strips: one N1 cluster fewer
        after = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(len(after.opens["N1"]), len(before.opens["N1"]) - 1)
        self.assertEqual(after.shorts, [])
        self._bridge(d[0], s[0])                    # drain to source: N1 / TAIL short
        shorted = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(shorted.shorts, [["N1", "TAIL"]])
        db_ = check.to_rdb(shorted, "ota5t")
        cats = [c.name() for c in db_.each_category()]
        self.assertIn("short N1 / TAIL", cats)
        self.assertIn("open VDD", cats)

    def test_port_label(self):
        # a top-level met1 text naming a port is a terminal of that net: on a pad over XM5's
        # source it joins that cluster, so VSS gets a terminal more and no flight line more
        insts = importer.instances_by_name(self.top)
        s = next(t for t in terminals.mos_terminals(self.ly, insts["XM5"], "XM5", self.table) if t.name == "S")
        before = check.check(self.ly, self.top, self.sc, self.table)
        self._pad(s)
        self.top.shapes(self.ly.layer(*self.table.label["met1"])).insert(self.db.DText("VSS", s.at.x, s.at.y))
        after = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(after.terminals, before.terminals + 1)
        self.assertEqual(len(after.opens["VSS"]), len(before.opens["VSS"]))


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180(_Layout):
    PDK = "gf180mcuD"

    def test_terminals_and_check(self):
        insts = importer.instances_by_name(self.top)
        self.assertEqual(sorted(insts), ["M1", "M2", "M3", "M4", "M5"])
        for name, inst in insts.items():
            with self.subTest(name):
                names = [t.name for t in terminals.mos_terminals(self.ly, inst, name, self.table)]
                # nf = 2: strips D S D, two gates, and the guard ring (diffusion touching no gate) as B
                self.assertEqual(sorted(names), ["B", "D", "D", "G", "G", "S"])
        r = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(r.shorts, [])
        self.assertEqual(r.floating, [])
        self.assertEqual(len(r.opens), 8)          # every net open, the bodies on VSS/VDD included


if __name__ == "__main__":
    unittest.main()
