"""DECAP (roadmap GEN-3): a schematic decoupling capacitor, m transistors or MIM capacitors, as one block with its
straps. Sheets of blocks of many shapes DRC-clean in the KLayout deck and Magic on sky130A and gf180mcuD, blocks
matching the schematic's device in both LVS engines, a MIM block over a transistor block, the typical capacitance
against ngspice, and an import with overrides: terminals, an update from the schematic, LVS of the layout.

    python3 -m unittest tests.power.test_decap
"""

import os
import re
import shutil
import tempfile
import unittest

from tests.gen.test_metal_mesh import HAVE_GF
from tests.power._util import HAVE_MAGIC

# device, w, l, m, options: one of everything that is drawn differently
SHEETS = {
    "sky130A": [("nfet_01v8", 5, 4, 12, {}), ("nfet_01v8", 1, 0.15, 9, {}), ("nfet_01v8", 5, 5, 1, {}),
                ("nfet_01v8", 0.42, 0.35, 20, {"bus_w": 4.0, "aspect": 0.2}),
                ("nfet_01v8_lvt", 10, 1, 13, {"strap_w": 0.4}),
                ("pfet_01v8", 20, 2, 4, {"finger_w": 20.0}), ("pfet_01v8_lvt", 3, 1, 16, {"rows": 2}),
                ("pfet_01v8_hvt", 7, 0.5, 6, {}), ("nfet_g5v0d10v5", 20, 8, 8, {"strap_w": 4.0, "bus_w": 4.0}),
                ("pfet_g5v0d10v5", 10, 2, 20, {"rows": 4}),
                ("cap_mim_m3_1", 2, 2, 1, {}), ("cap_mim_m3_1", 10, 10, 7, {}),
                ("cap_mim_m3_1", 30, 30, 3, {"bus_w": 3.5}),
                ("cap_mim_m3_2", 8, 12, 6, {"rows": 3}), ("cap_mim_m3_2", 2, 17.5, 5, {})],
    "gf180mcuD": [("nfet_03v3", 5, 4, 12, {}), ("nfet_03v3", 1, 0.28, 9, {}), ("nfet_03v3", 10, 0.5, 20, {"rows": 1}),
                  ("pfet_03v3", 1, 1, 1, {}), ("pfet_03v3", 7, 4, 4, {"rows": 2, "bus_w": 4.0}),
                  ("nfet_06v0", 10, 5, 12, {"strap_w": 3.2}), ("pfet_06v0", 10, 2, 20, {}),
                  ("cap_mim_2p0fF", 5, 5, 1, {}), ("cap_mim_2p0fF", 10, 17.5, 7, {"bus_w": 3.5}),
                  ("cap_mim_2p0fF", 40, 40, 14, {})],     # more than one bottom plate, and empty places over 30 um wide
}
CHIP_RULES = {"DCF.1a"}                                   # gf180mcuD: dummy active fill, checked on a whole chip


def _register(pdk):
    import klayout_magic_pcells as kmp
    from klayout_tools import libraries
    kmp.register(pdk)
    libraries.register([pdk])


def _line(pdk, device, w, l, m, name="1"):
    """The device as xschem writes it, on nets G S (a transistor) or P M."""
    if device.startswith("cap"):
        if pdk == "sky130A":
            return "XC%s P M sky130_fd_pr__%s W=%g L=%g MF=1 m=%d" % (name, device, w, l, m)
        return "XC%s P M cap_mim_2f0fF c_width=%ge-6 c_length=%ge-6 m=%d" % (name, w, l, m)
    if pdk == "sky130A":
        return "XM%s S G S S sky130_fd_pr__%s W=%g L=%g nf=1 m=%d" % (name, device, w, l, m)
    return "M%s S G S S %s W=%gu L=%gu nf=1 m=%d" % (name, device, w, l, m)


class _Case(unittest.TestCase):
    PDK = None

    @classmethod
    def setUpClass(cls):
        if cls.PDK is None:
            raise unittest.SkipTest("the cases of each PDK")
        _register(cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="decap_")

    @classmethod
    def tearDownClass(cls):
        if cls.PDK is not None:
            shutil.rmtree(cls.work, ignore_errors=True)

    def _write(self, ly, name):
        folder = os.path.join(self.work, name)
        os.makedirs(folder, exist_ok=True)
        gds = os.path.join(folder, name + ".gds")
        ly.write(gds)
        return gds, folder

    def _match(self, ly, top, lines, pins, name):
        """``top`` against a subcircuit of ``lines``, in both engines."""
        from klayout_tools.verify import signoff
        gds, folder = self._write(ly, name)
        ref = os.path.join(folder, "ref.spice")
        with open(ref, "w") as f:
            f.write(".subckt %s %s\n%s\n.ends\n" % (top, " ".join(pins), "\n".join(lines)))
        ok, info = signoff.klayout_lvs(gds, top, ref, os.path.join(folder, "kl"), pdk=self.PDK)
        self.assertTrue(ok, (name, info["circuits"]))
        ok, log = signoff.netgen_compare(gds, top, ref, os.path.join(folder, "ng"), pdk=self.PDK)[:2]
        self.assertTrue(ok, (name, log))


class _Sheet(_Case):
    def sheet(self):
        """Every case of the PDK side by side in one cell."""
        import klayout.db as db
        from klayout_tools.power import decap
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("SHEET")
        x = 0.0
        for k, (device, w, l, m, kw) in enumerate(SHEETS[self.PDK]):
            c = ly.create_cell("D%d" % k)
            decap.draw(ly, c, device, w, l, m, self.PDK, **kw)
            b = c.dbbox()
            top.insert(db.DCellInstArray(c.cell_index(), db.DTrans(round(x - b.left, 2), round(-b.bottom, 2))))
            x += b.width() + 6
        return ly

    def test_klayout_drc(self):
        from klayout_tools.verify import signoff
        gds, folder = self._write(self.sheet(), "sheet_kl")
        found = signoff.klayout_drc(gds, "SHEET", folder, pdk=self.PDK)
        self.assertEqual({k: v for k, v in found.items() if k not in CHIP_RULES}, {})

    def test_magic_drc(self):
        from klayout_tools.verify import signoff
        gds, folder = self._write(self.sheet(), "sheet_mg")
        self.assertEqual(signoff.magic_drc(gds, "SHEET", folder, pdk=self.PDK), {})

    def test_lvs(self):
        from klayout_tools.power import decap
        for name, k in self.LVS.items():
            device, w, l, m, kw = SHEETS[self.PDK][k]
            with self.subTest(name):
                ly, top, f = decap.build(device, w, l, m, self.PDK, **kw)
                self._match(ly, top.name, [_line(self.PDK, device, w, l, m)], f.pins, name)

    def test_mim_over_transistors(self):
        """The transistor block ends at the second metal: a MIM block right over it is clean and both match."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import decap
        from klayout_tools.verify import signoff
        mos, mim = self.STACK
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("STACK")
        for name, device, w, l, m in (("MOSCAP", mos, 10, 4, 12), ("MIMCAP", mim, 8, 8, 4)):
            c = ly.create_cell(name)
            at = decap.draw(ly, c, device, w, l, m, self.PDK).bbox.center()
            move = db.DTrans(-round(at.x, 2), -round(at.y, 2))
            top.insert(db.DCellInstArray(c.cell_index(), move))
            for ld in pdk_rules.get(self.PDK).label.values():
                for sh in c.shapes(ly.layer(*ld)).each():
                    top.shapes(ly.layer(*ld)).insert(sh.dtext.transformed(move))
        gds, folder = self._write(ly, "stack")
        self.assertEqual(signoff.klayout_drc(gds, "STACK", folder, pdk=self.PDK), {})
        self.assertEqual(signoff.magic_drc(gds, "STACK", folder, pdk=self.PDK), {})
        self._match(ly, "STACK", [_line(self.PDK, mos, 10, 4, 12), _line(self.PDK, mim, 8, 8, 4)], "GSPM", "stack_lvs")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestSky130(_Sheet):
    PDK = "sky130A"
    LVS = {"n18": 0, "short": 1, "p5": 9, "m3_1": 11, "m3_2": 13}
    STACK = ("nfet_01v8", "cap_mim_m3_1")


@unittest.skipUnless(HAVE_MAGIC and HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180(_Sheet):
    PDK = "gf180mcuD"
    LVS = {"n33": 0, "p33": 4, "p6": 6, "mim": 8}
    STACK = ("nfet_06v0", "cap_mim_2p0fF")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestShape(unittest.TestCase):
    """Sizes, refusals and figures, without the decks."""

    @classmethod
    def setUpClass(cls):
        _register("sky130A")

    def _gates(self, ly, top):
        import klayout.db as db
        regs = [db.Region(top.begin_shapes_rec(ly.layer(*ld))) for ld in ((65, 20), (66, 20))]
        return [g.bbox() for g in (regs[0] & regs[1]).merged().each()]

    def test_total_width_is_kept(self):
        """The fingers are cut anew, the sum of their W is the schematic's, L as it is."""
        from klayout_tools.power import decap
        for w, l, m, kw in ((5, 4, 12, {}), (3.35, 2, 7, {}), (0.42, 1, 100, {}), (100, 4, 3, {}),
                            (7, 1, 9, {"rows": 3}),
                            (5, 1, 24, {"finger_w": 3.0}), (5, 1, 24, {"aspect": 6.0})):
            with self.subTest(w=w, l=l, m=m, **kw):
                ly, top, f = decap.build("nfet_01v8", w, l, m, **kw)
                gates = self._gates(ly, top)
                self.assertEqual(len(gates), f.rows * f.cols)
                self.assertEqual({g.width() for g in gates}, {round(l * 1000)})
                self.assertEqual(sum(g.height() for g in gates), round(w * m * 1000))
                if "rows" in kw:
                    self.assertEqual(f.rows, kw["rows"])
        wide, tall = (decap.build("nfet_01v8", 5, 1, 48, aspect=a)[2].bbox for a in (4.0, 0.25))
        self.assertGreater(wide.width() / wide.height(), 2)
        self.assertLess(tall.width() / tall.height(), 0.5)

    def test_mim_units_stay(self):
        from klayout_tools.power import decap
        ly, top, f = decap.build("cap_mim_m3_1", 10, 8, 7, rows=2)
        import klayout.db as db
        caps = db.Region(top.begin_shapes_rec(ly.layer(89, 44))).merged()
        self.assertEqual([(c.bbox().width(), c.bbox().height()) for c in caps.each()], [(10000, 8000)] * 7)
        self.assertEqual((f.rows, f.cols, f.empty), (2, 4, 1))
        plates = db.Region(top.begin_shapes_rec(ly.layer(70, 20))).merged()
        self.assertEqual(plates.count(), 1)                                 # one shared bottom plate

    def test_refusals(self):
        """Each with the parameter to blame and the reason."""
        from klayout_tools.power import decap
        for args, kw, param, text in (
                (("res_high_po", 1, 1, 1), {}, "device", "no decap of this device"),
                (("nfet_g5v0d10v5", 5, 0.15, 4), {}, "l", "at L 0.5 um"),
                (("nfet_01v8", 5, 1, 4), {"finger_w": 40.0}, "finger_w", "a tap must be near"),
                (("nfet_01v8", 1, 1, 2), {"rows": 9}, "rows", "in 9 rows"),
                (("nfet_01v8", 5, 1, 0), {}, "m", "at least 1"),
                (("nfet_01v8", 5, 1, 4), {"strap_w": 9.0}, "strap_w", "0.4 to 4"),
                (("cap_mim_m3_1", 40, 10, 2), {}, "w", "30 x 10"),
                (("cap_mim_m3_1", 10, 10, 5), {"rows": 4}, "rows", "3 rows of 2"),
                (("cap_mim_m3_2", 10, 10, 5), {"bus_w": 1.0}, "bus_w", "on met5"),
                (("cap_mim_m3_1", 30, 30, 9999), {}, "m", "a side")):
            with self.subTest(args=args, **kw):
                with self.assertRaises(decap.DecapError) as e:
                    decap.build(*args, **kw)
                self.assertEqual(e.exception.param, param)
                self.assertIn(text, str(e.exception))

    def _form(self, **given):
        """The Result line KLayout's parameter form shows for these values."""
        import klayout.db as db
        decl = db.Library.library_by_name("sky130_tools").layout().pcell_declaration("DECAP")
        params = decl.get_parameters()
        names = [p.name for p in params]
        ly = db.Layout()
        ly.dbu = 0.001
        out = decl.coerce_parameters(ly, [given.get(p.name, p.default) for p in params])
        return out[names.index("info")]

    def test_pcell(self):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        cell = ly.create_cell("DECAP", "sky130_tools", {"device": "nfet_01v8", "w": 5.0, "l": 4.0, "m": 12})
        self.assertTrue(self._form(device="nfet_01v8", w=5.0, l=4.0, m=12).startswith(
            "2 rows of 4 fingers, 7.5 x 4 um each"))
        texts = {s.text.string for s in cell.shapes(ly.layer(69, 5)).each() if s.is_text()}
        self.assertEqual(texts, {"G", "S"})
        bad = ly.create_cell("DECAP", "sky130_tools", {"device": "nfet_g5v0d10v5", "w": 5.0, "l": 0.15, "m": 4})
        self.assertIn("not drawn: L 0.15 um", self._form(device="nfet_g5v0d10v5", w=5.0, l=0.15, m=4))
        self.assertTrue(any("GEN_ERROR DECAP" in s.text.string for s in bad.shapes(ly.layer(255, 0)).each()
                            if s.is_text()))

    def test_override(self):
        """Which schematic devices can be one, and why not."""
        from klayout_tools.power import decap
        from klayout_tools.schematic.devmap import DeviceMap
        entry = DeviceMap.load("sky130A").entry
        mos, mim = entry("sky130_fd_pr__nfet_01v8"), entry("sky130_fd_pr__cap_mim_m3_1")
        self.assertEqual(decap.refusal(mos, ["VSS", "VDD", "VSS", "VSS"], "sky130A"), "")
        self.assertIn("not one net", decap.refusal(mos, ["OUT", "VDD", "VSS", "VSS"], "sky130A"))
        self.assertIn("its gate is on", decap.refusal(mos, ["VSS", "VSS", "VSS", "VSS"], "sky130A"))
        self.assertIn("no decap of", decap.refusal(entry("sky130_fd_pr__nfet_g5v0d16v0"), list("DGSB"), "sky130A"))
        self.assertEqual(decap.override(mim, ["A", "B"], "sky130A")["terminals"], ["P", "M"])


@unittest.skipUnless(HAVE_MAGIC and shutil.which("ngspice"), "needs klayout, Magic, ngspice and sky130A")
class TestFigures(unittest.TestCase):
    def _spice(self, pdk):
        """{device: (C reported, C of ngspice)} at the full supply, fF."""
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import decap
        from klayout_tools.power.analysis.sweep import PDK_ROOT, _ngspice
        from klayout_tools.sim import pvt
        T = pdk_rules.get(pdk)
        sky = pdk == "sky130A"
        u = "" if sky else "u"
        lines, names = [], decap.devices(pdk, "mos") + (decap.devices(pdk, "mim") if sky else [])
        for k, d in enumerate(names):
            v = 1.0 if d.startswith("cap") else 5.0 if "g5v0" in d or "06v0" in d else 1.8 if sky else 3.3
            nets = "g%d 0" % k if d.startswith("cap") else "0 g%d 0 0" % k
            lines.append("X%d %s %s%s w=8%s l=5%s" % (k, nets, T.model_prefix, d, u, u))
            lines.append("V%d g%d 0 dc %g ac 1" % (k, k, -v if d.startswith("pfet") else v))
        out = _ngspice("* decap\n%s\n%s\n.control\nset num_threads=1\nac lin 1 1k 1k\n%s\n.endc\n.end\n" % (
            "\n".join(pvt.Condition("tt", 0.0, 27.0).model_lines(pdk, PDK_ROOT)), "\n".join(lines),
            "\n".join("print imag(i(v%d))" % k for k in range(len(names)))))
        got = dict(re.findall(r"imag\(i\(v(\d+)\)\)\s*=\s*([-+0-9.eE]+)", out))
        self.assertEqual(len(got), len(names), out[-600:])
        return {d: (decap.capacitance(d, 8, 5, 1, pdk), abs(float(got[str(k)])) / (2 * 3.14159265 * 1e3) * 1e15)
                for k, d in enumerate(names)}

    def _close(self, pdk):
        for d, (ours, spice) in self._spice(pdk).items():
            with self.subTest(d):
                self.assertAlmostEqual(ours / spice, 1.0, delta=0.02)

    def test_capacitance_sky130(self):
        self._close("sky130A")

    @unittest.skipUnless(HAVE_GF, "needs gf180mcuD")
    def test_capacitance_gf180(self):
        self._close("gf180mcuD")

    @unittest.skipUnless(HAVE_GF, "needs gf180mcuD")
    def test_esr(self):
        """The channel sets a transistor decap's series resistance: the same gate area with a quarter
        of the L has less than a tenth of it. A MIM block has its plates and straps only."""
        from klayout_tools.power import decap
        _register("gf180mcuD")
        _register("sky130A")
        long_, short = (decap.esr(*decap.build("nfet_03v3", *a, "gf180mcuD"), "gf180mcuD")
                        for a in ((5, 4, 12), (20, 1, 12)))
        self.assertGreater(long_["R_channel"], 0.5 * long_["ESR"])
        self.assertGreater(long_["R_channel"] / short["R_channel"], 10)        # 13.5: L / W is a sixteenth
        self.assertLess(long_["R_metal"], 2.0)
        mim = decap.esr(*decap.build("cap_mim_m3_1", 10, 10, 4))
        self.assertEqual(mim["ESR"], mim["R_metal"])
        self.assertTrue(0.05 < mim["ESR"] < 1.0, mim)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestImport(_Case):
    """Decaps of a schematic drawn as blocks through the link's overrides."""
    PDK = "sky130A"
    NETS = ("VDD", "VSS", "VREF")
    LINES = ("XMD1 VSS VDD VSS VSS sky130_fd_pr__nfet_01v8 W=5 L=4 nf=1 m=%d",
             "XMD2 VDD VSS VDD VDD sky130_fd_pr__pfet_g5v0d10v5 W=10 L=2 nf=2 m=6",
             "XCD VREF VSS sky130_fd_pr__cap_mim_m3_1 W=10 L=10 MF=1 m=%d")

    def _source(self, name, *m):
        path = os.path.join(self.work, name + ".spice")
        with open(path, "w") as f:
            f.write(".subckt decaps %s\n%s\n.ends\n" % (" ".join(self.NETS), "\n".join(self.LINES) % m))
        return path

    def test_import_update_lvs(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import decap
        from klayout_tools.schematic import check, importer, netlist, terminals
        from klayout_tools.schematic.devmap import DeviceMap
        from klayout_tools.verify import signoff
        T = pdk_rules.get(self.PDK)
        source = self._source("decaps", 12, 4)
        dm = DeviceMap.load(self.PDK)
        overrides = {d.name: decap.override(dm.entry(d.model), d.nodes, self.PDK)
                     for d in netlist.read_file(source).devices}
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("decaps")
        rep, sc = importer.import_file(ly, top, source, self.PDK, overrides=overrides)
        self.assertEqual(sorted(rep["added"]), ["XCD", "XMD1", "XMD2"])        # one block each, not 22 devices
        self.assertEqual(rep["unmapped"], [])
        got = {(t.instance, t.name): t.layer for t in terminals.terminals(ly, top, sc, T)}
        self.assertEqual(got, {("XMD1", "G"): "met2", ("XMD1", "S"): "met2", ("XMD2", "G"): "met2",
                               ("XMD2", "S"): "met2", ("XCD", "P"): "met4", ("XCD", "M"): "met4"})
        self.assertIn("met4", check.routing_layers(sc, T))                     # the router reaches the MIM's pins
        res = check.check(ly, top, sc, T)
        self.assertEqual((res.shorts, res.floating), ([], []))

        # the schematic changes: the blocks are drawn again in place, a shape set by hand stays
        inst = importer.instances_by_name(top)["XMD1"]
        inst.change_pcell_parameter("rows", 3)
        source = self._source("decaps2", 18, 7)
        rep, sc = importer.eco(ly, top, sc, source, self.PDK)
        self.assertEqual(rep["changed_params"], {"XMD1": {"m": (12, 18)}, "XCD": {"m": (4, 7)}})
        now = importer.instances_by_name(top)["XMD1"].pcell_parameters_by_name()
        self.assertEqual((now["m"], now["rows"]), (18, 3))

        # the layout against that schematic: each net's pins joined by name, as wires would
        for t in terminals.terminals(ly, top, sc, T):
            net = sc["instances"][t.instance]["terminals"][t.name]
            top.shapes(ly.layer(*T.label[t.layer])).insert(db.DText(net, db.DTrans(t.at.x, t.at.y)))
        gds, folder = self._write(ly, "decaps")
        ok, info = signoff.klayout_lvs(gds, "decaps", source, os.path.join(folder, "kl"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    def test_too_large_unit(self):
        """A MIM unit the PDK's cell can't draw is refused at import as without the block, with the units to use."""
        from klayout_tools.power import decap
        from klayout_tools.schematic import importer, netlist
        from klayout_tools.schematic.devmap import DeviceMap
        path = os.path.join(self.work, "big.spice")
        with open(path, "w") as f:
            f.write(".subckt big A B\nXC1 A B sky130_fd_pr__cap_mim_m3_1 W=50 L=20 MF=1 m=3\n.ends\n")
        c = netlist.read_file(path)
        entry = DeviceMap.load(self.PDK).entry(c.devices[0].model)
        plain, block = (importer.plan(c, self.PDK, overrides=o) for o in (
            None, {"XC1": decap.override(entry, c.devices[0].nodes, self.PDK)}))
        self.assertEqual(block[1], plain[1])
        self.assertIn("use 6 units of 25 x 20 um", block[1][0])


del _Case, _Sheet


if __name__ == "__main__":
    unittest.main()
