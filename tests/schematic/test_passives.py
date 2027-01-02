"""Poly resistors and MIM capacitors in sdl: device maps (units, node order,
copies), geometric terminals (checked against Magic's own labels on
sky130A), and extraction that keeps a resistor's ends and a capacitor's
plates apart (``Table.cut_out``) while still seeing a real short.

    python3 -m unittest tests.schematic.test_passives
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import check, importer, netlist, terminals  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))

# as xschem writes them (designs/build.py kinds r and c): resistors M P B, capacitors top bottom
NETLIST = {
    "sky130A": "XR1 B A S sky130_fd_pr__res_xhigh_po_0p35 L=10 mult=2 m=2\n"
               "XC1 A C sky130_fd_pr__cap_mim_m3_1 W=10 L=10\n"
               "XC2 C S sky130_fd_pr__cap_mim_m3_2 W=8 L=8\n",
    "gf180mcuD": "XR1 B A S ppolyf_u_1k r_width=1e-6 r_length=10e-6 m=2\n"
                 "XC1 A C cap_mim_2f0fF c_width=10e-6 c_length=10e-6\n",
}


def _text(pdk):
    return ".subckt ptest A B C S\n" + NETLIST[pdk] + ".ends\n"


class TestMaps(unittest.TestCase):
    def test_plan(self):
        for pdk, want in (("sky130A", {"XR1#1": {"l": 10.0}, "XC1": {"w": 10.0, "l": 10.0}, "XC2": {"w": 8.0, "l": 8.0}}),
                          ("gf180mcuD", {"XR1#1": {"w": 1.0, "l": 10.0}, "XC1": {"w": 10.0, "l": 10.0}})):
            with self.subTest(pdk):
                inst, unmapped = importer.plan(netlist.read(_text(pdk)), pdk)
                self.assertEqual(unmapped, [])
                self.assertEqual(sorted(inst), sorted(list(want) + ["XR1#2"]))       # m=2: two copies
                for name, params in want.items():
                    self.assertEqual(inst[name]["params"], params)
                self.assertEqual(inst["XR1#1"]["terminals"], {"M": "B", "P": "A", "B": "S"})
                self.assertEqual(inst["XC1"]["terminals"], {"P": "A", "M": "C"})
                self.assertEqual(inst["XC1"]["kind"], "cap")
        self.assertEqual(importer.plan(netlist.read(_text("gf180mcuD")), "gf180mcuD")[0]["XC1"]["cell"],
                         "cap_mim_2p0fF")


class TestReference(unittest.TestCase):
    def test_gf180_mim_sizes(self):
        """The deck's MIM element from either way to write a size."""
        from klayout_tools.verify.signoff import _for_deck
        for w, l in (("17.6u", "5u"), ("17.6e-6", "5e-06")):
            got = _for_deck("XC1 P M cap_mim_2f0fF c_width=%s c_length=%s m=6\n" % (w, l), "gf180mcuD")
            self.assertEqual(got.split()[:4] + got.split()[-1:], ["CC1", "P", "M", "cap_mim_2f0fF", "M=6"])
            self.assertAlmostEqual(float(got.split("W=")[1].split()[0]), 17.6e-6, 12)
            self.assertAlmostEqual(float(got.split("L=")[1].split()[0]), 5e-6, 12)


class _Placed(unittest.TestCase):
    PDK = None

    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        kmp.register(cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="passives_")
        path = os.path.join(cls.work, "ptest.spice")
        with open(path, "w") as f:
            f.write(_text(cls.PDK))
        cls.T = pdk_rules.get(cls.PDK)
        cls.ly = db.Layout()
        cls.ly.dbu = 0.001
        cls.top = cls.ly.create_cell("ptest")
        _, cls.sc = importer.import_file(cls.ly, cls.top, path, cls.PDK)
        cls.terms = terminals.terminals(cls.ly, cls.top, cls.sc, cls.T)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_terminals(self):
        got = sorted((t.instance, t.name) for t in self.terms)
        want = sorted([(r, n) for r in ("XR1#1", "XR1#2") for n in "PMB"] +
                      [(c, n) for c in self.sc["instances"] if c.startswith("XC") for n in "PM"])
        self.assertEqual(got, want)

    def test_no_false_shorts(self):
        # unrouted: every net open, but the resistor ends and capacitor plates stay apart
        r = check.check(self.ly, self.top, self.sc, self.T)
        self.assertEqual(r.shorts, [], r.summary())
        self.assertEqual(r.floating, [])

    def test_bridge_is_a_short(self):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        ly.read(self._save())
        top = ly.cell("ptest")
        t = {(x.instance, x.name): x for x in terminals.terminals(ly, top, self.sc, self.T)}
        p, m = t[("XR1#1", "P")], t[("XR1#1", "M")]
        layer = ly.layer(*self.T.layer(p.layer))
        top.shapes(layer).insert(db.DBox(p.box.left, m.box.bottom, p.box.right, p.box.top))   # head to head
        r = check.check(ly, top, self.sc, self.T)
        self.assertIn(["A", "B"], r.shorts)

    def _save(self):
        path = os.path.join(self.work, "ptest.gds")
        self.ly.write(path)
        return path


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestSky130(_Placed):
    PDK = "sky130A"

    def test_matches_magic_labels(self):
        # Magic labels the resistor heads R1 (far end) / R2 and the capacitor plates C1 (top) / C2
        names = {"P": ("R1", "C1"), "M": ("R2", "C2")}
        insts = importer.instances_by_name(self.top)
        for t in self.terms:
            if t.name == "B":
                continue
            labels = {}
            for metal in ("li", "met4", "met5"):
                labels.update(terminals.label_terminals(self.ly, insts[t.instance], t.instance, self.T.label[metal]))
            label = next(n for n in names[t.name] if n in labels)
            self.assertTrue(t.box.contains(labels[label]), "%s %s: %s not on %s" % (t.instance, t.name, t.box, label))


MORE = (".subckt more A B S C D E F\n"
        "XC1 A B S sky130_fd_pr__cap_var_lvt W=1 L=0.5 m=1\n"
        "XR1 C D sky130_fd_pr__res_generic_m1 W=0.5 L=4 m=1\n"
        "XR2 E F sky130_fd_pr__res_generic_l1 W=0.5 L=4 m=1\n"
        ".ends\n")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestVaractorsAndMetalResistors(unittest.TestCase):
    """SCH-3: sky130's varactors (terminals from their pieces: the gate, the n-tap, the p-tap ring) and li and
    metal resistors (Magic's R1 / R2 labels) are mapped, placed, found and match in the KLayout LVS deck."""

    def test_import_terminals_lvs(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools.route import maze
        from klayout_tools.verify import signoff
        kmp.register("sky130A")
        T = pdk_rules.get("sky130A")
        work = tempfile.mkdtemp(prefix="more_devices_")
        try:
            spice = os.path.join(work, "more.spice")
            with open(spice, "w") as f:
                f.write(MORE)
            ly = db.Layout()
            top = ly.create_cell("more")
            rep, sc = importer.import_file(ly, top, spice, "sky130A")
            self.assertEqual(rep["unmapped"], [])
            self.assertEqual(sc["instances"]["XC1"]["params"], {"w": 1.0, "l": 0.5})
            got = sorted((t.instance, t.name) for t in terminals.terminals(ly, top, sc, T))
            self.assertEqual(got, [("XC1", "B"), ("XC1", "C0"), ("XC1", "C1"), ("XR1", "M"), ("XR1", "P"),
                                   ("XR2", "M"), ("XR2", "P")])
            r = check.check(ly, top, sc, T)
            self.assertEqual((r.opens, r.shorts, r.floating), ({}, [], []), r.summary())
            maze.label_ports(maze.Router(ly, top, T), maze.net_terminals(ly, top, sc, T), sc["ports"])
            gds = os.path.join(work, "more.gds")
            ly.write(gds)
            matched, info = signoff.klayout_lvs(gds, "more", spice, os.path.join(work, "lvs"))
            self.assertTrue(matched, info["circuits"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180(_Placed):
    PDK = "gf180mcuD"


del _Placed


if __name__ == "__main__":
    unittest.main()
