"""Hierarchical schematics flattened (SDL_HIERARCHY_PLAN.md step 2).

* ``netlist.flatten`` on hand-written netlists: names by instance path,
  nets (ports joined, insides by path, globals kept), parameters per instance
  (defaults, overrides, expressions, values passed down two levels), ``m`` on
  an instance, and the errors (a block instantiating itself, a port count
  that doesn't match, a block missing from the file);
* the importer: parking grouped by block instance, the sidecar's
  ``hierarchy``, an instance renamed in the schematic keeping its placement;
* end to end, per PDK: a two-level xschem schematic (an inverter block used
  twice, the second with its own width) imported from its .sch, routed
  (``route.route_opens``), ports labelled, and matched against xschem's
  hierarchical netlist in the KLayout LVS deck and netgen.

    python3 -m unittest tests.schematic.test_hierarchy      (about a minute)
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools.schematic import importer, netlist  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
HAVE_TOOLS = shutil.which("xschem") is not None and shutil.which("netgen") is not None

NESTED = """.subckt top A Y Z VDD VSS
x1 A MID VDD VSS inv WN=1
x2 MID Y VDD VSS inv WN=3
x3 Y Z VDD VSS buf2 WP=2 m=2
.ends
.subckt inv in out vdd vss  WN=1
XM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=WN nf=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W={WN*2} nf=1
XM3 n1 in gnd! gnd! sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1
.ends
.subckt buf2 a z vdd vss WP=1
x1 a mid vdd vss inv WN='WP/2'
x2 mid z vdd vss inv WN=WP
.ends
.GLOBAL gnd!
"""


class TestFlatten(unittest.TestCase):
    def setUp(self):
        self.c = netlist.read(NESTED)
        self.dev = {d.name: d for d in self.c.devices}

    def test_names_and_blocks(self):
        self.assertEqual(self.c.name, "top")
        self.assertEqual(len(self.c.devices), 3 * 2 + 3 * 2 * 2)
        self.assertIn("x3#2/x1/XM1", self.dev)
        self.assertEqual(self.c.hierarchy["x2"], "inv")
        self.assertEqual(self.c.hierarchy["x3#1"], "buf2")
        self.assertEqual(self.c.hierarchy["x3#1/x2"], "inv")

    def test_nets(self):
        self.assertEqual(self.dev["x1/XM1"].nodes, ["MID", "A", "VSS", "VSS"])     # ports: the parent's nets
        self.assertEqual(self.dev["x1/XM3"].nodes[0], "x1/n1")                    # insides: by path
        self.assertEqual(self.dev["x2/XM3"].nodes[0], "x2/n1")                    # ... never shorted across
        self.assertEqual(self.dev["x3#1/x1/XM1"].nodes[0], "x3#1/mid")
        self.assertEqual(self.dev["x3#2/x2/XM1"].nodes[1], "x3#2/mid")
        self.assertEqual(self.dev["x3#2/x1/XM3"].nodes[2], "gnd!")                # .GLOBAL

    def test_parameters(self):
        want, unmapped = importer.plan(self.c, "sky130A")
        self.assertEqual(unmapped, [])
        w = {n: s["params"]["w"] for n, s in want.items()}
        self.assertEqual((w["x1/XM1"], w["x1/XM2"]), (1.0, 2.0))                  # default, {WN*2}
        self.assertEqual((w["x2/XM1"], w["x2/XM2"]), (3.0, 6.0))                  # the instance's WN=3
        self.assertEqual((w["x3#1/x1/XM1"], w["x3#1/x2/XM1"]), (1.0, 2.0))        # 'WP/2' and WP, WP=2 passed down

    def test_units_kept(self):
        """gf180-style values with units stay SI through the substitution."""
        c = netlist.read(".subckt t a b\nx1 a b r W=2u\n.ends\n.subckt r p m W=1u\n"
                         "XM1 p m p p nfet_03v3 L=0.28u W='W*2' nf=1\n.ends\n")
        self.assertAlmostEqual(netlist.to_um(c.devices[0].params["w"]), 4.0)

    def test_errors(self):
        with self.assertRaises(netlist.HierarchyError):
            netlist.read(".subckt t a\nx1 a t\n.ends\n", "t")                     # instantiates itself
        with self.assertRaises(netlist.HierarchyError):
            netlist.read(".subckt t a b\nx1 a b inv\n.ends\n.subckt inv i o v g\n.ends\n")   # 2 nodes, 4 ports
        c = netlist.read(".subckt t a b\nx1 a b my_opamp\n.ends\n")               # not in the file: a device
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(unmapped, ["x1 (my_opamp)"])

    def test_param_lines(self):
        """.param at file level is global, inside a subcircuit local (xschem's parameter symbol writes it there);
        both reach device values, flat or not, and instance values still win over a block's defaults."""
        c = netlist.read(".param WG=2 LG='0.15*1'\n"
                         ".subckt top a b\n.param WT='WG*2'\n"
                         "XM1 a b a a sky130_fd_pr__nfet_01v8 L=LG W=WT nf=1\n"
                         "x1 a b blk\nx2 a b blk W=5\n.ends\n"
                         ".subckt blk p m W=WG\n.param WI='W+1'\n"
                         "XM1 p m p p sky130_fd_pr__nfet_01v8 L=LG W=WI nf=1\n.ends\n")
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(unmapped, [])
        w = {n: s["params"]["w"] for n, s in want.items()}
        self.assertEqual((w["XM1"], w["x1/XM1"], w["x2/XM1"]), (4.0, 3.0, 6.0))
        self.assertAlmostEqual(want["XM1"]["params"]["l"], 0.15)
        alone = netlist.read(".param WG=2\n.subckt t a b\n.param WT='WG*3'\n"
                             "XM1 a b a a sky130_fd_pr__nfet_01v8 L=0.15 W=WT nf=1\n.ends\n")
        self.assertAlmostEqual(netlist.si(alone.devices[0].params["w"]), 6.0)

    def test_cdl(self):
        """CDL as Virtuoso writes it: "/" before the block, $[model] and $SUB= on a resistor, $X/$Y positions,
        *.PININFO; it imports like the SPICE netlist (SCH-6)."""
        c = netlist.read("*.SCALE METER\n"
                         ".SUBCKT inv A Y VDD VSS\n*.PININFO A:I Y:O VDD:B VSS:B\n"
                         "XM1 Y A VSS VSS sky130_fd_pr__nfet_01v8 W=1 L=0.15 nf=1 $X=0 $Y=0 $T=0 0 0 0\n"
                         "XM2 Y A VDD VDD sky130_fd_pr__pfet_01v8 W=2 L=0.15 nf=1\n"
                         "RR1 A n1 $[sky130_fd_pr__res_high_po_0p35] L=3.5 $SUB=VSS\n.ENDS\n"
                         ".SUBCKT top IN OUT VDD VSS\nX1 IN OUT VDD VSS / inv $X=10 $Y=0\n.ENDS\n")
        self.assertEqual(c.name, "top")
        dev = {d.name: d for d in c.devices}
        self.assertEqual(sorted(dev), ["X1/RR1", "X1/XM1", "X1/XM2"])
        self.assertEqual((dev["X1/RR1"].model, dev["X1/RR1"].nodes),
                         ("sky130_fd_pr__res_high_po_0p35", ["IN", "X1/n1", "VSS"]))
        self.assertNotIn("x", dev["X1/XM1"].params)
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(unmapped, [])
        self.assertEqual(want["X1/XM2"]["params"]["w"], 2.0)
        # the 5T OTA's netlist with CDL's decorations plans exactly like the plain SPICE
        spice = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice")
        with open(spice) as f:
            text = f.read()
        cdl = "\n".join(line + " $X=1.5 $Y=-2 $T=0 0 0 0" if line.startswith("XM") else line
                         for line in text.splitlines())
        cdl = cdl.replace(".subckt ota5t", "*.SCALE METER\n.subckt ota5t")
        self.assertEqual(importer.plan(netlist.read(cdl), "sky130A"), importer.plan(netlist.read(text), "sky130A"))

    def test_include(self):
        """.include files are read, relative to the including file; their subcircuits never become the top."""
        work = tempfile.mkdtemp(prefix="sdl_include_")
        self.addCleanup(shutil.rmtree, work, True)
        os.makedirs(os.path.join(work, "lib"))
        with open(os.path.join(work, "lib", "blk.spice"), "w") as f:
            f.write(".subckt blk p m\nXM1 p m p p sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1\n.ends\n"
                    ".subckt unused q\n.ends\n")
        top = os.path.join(work, "top.spice")
        with open(top, "w") as f:
            f.write(".include lib/blk.spice\n.subckt top a b\nx1 a b blk\n.ends\n")
        c = netlist.read_file(top)
        self.assertEqual(c.name, "top")
        self.assertEqual([d.name for d in c.devices], ["x1/XM1"])
        with open(os.path.join(work, "lib", "blk.spice"), "a") as f:
            f.write(".include ../top.spice\n")
        with self.assertRaises(ValueError):
            netlist.read_file(top)                                                # an include loop
        with open(top, "w") as f:
            f.write(".inc 'missing.spice'\n.subckt top a\n.ends\n")
        with self.assertRaises(ValueError):
            netlist.read_file(top)

    def test_flat_option(self):
        self.assertEqual([d.name for d in netlist.read(NESTED, flat=False).devices], ["x1", "x2", "x3"])


class TestRenames(unittest.TestCase):
    def test_instance_renamed(self):
        old = importer.plan(netlist.read(NESTED), "sky130A")[0]
        new = importer.plan(netlist.read(NESTED.replace("x2 MID Y", "x7 MID Y")), "sky130A")[0]
        self.assertEqual(importer.instance_renames(old, new), {"x2": "x7"})
        # a different width under the new name: not the same instance
        new = importer.plan(netlist.read(NESTED.replace("x2 MID Y VDD VSS inv WN=3",
                                                        "x7 MID Y VDD VSS inv WN=4")), "sky130A")[0]
        self.assertEqual(importer.instance_renames(old, new), {})


class _EndToEnd:
    PDK = None
    ROUTE = True       # route and run LVS

    @classmethod
    def setUpClass(cls):
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        from klayout_tools import route
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        kmp.register(cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="sdl_hier_")
        sch = os.path.join(REPO, "designs", "hier_inv", cls.PDK, "top.sch")
        cls.ly = ly = db.Layout()
        ly.dbu = 0.001
        cls.top = top = ly.create_cell("top")
        cls.report, cls.sc = importer.import_file(ly, top, sch, cls.PDK, work=os.path.join(cls.work, "net"))
        cls.spice = os.path.join(cls.work, "net", "top.spice")
        if not cls.ROUTE:
            return
        T = pdk_rules.get(cls.PDK)
        cls.routes, cls.failed = route.route_opens(ly, top, cls.sc, T)
        route.label_ports(route.Router(ly, top, T), route.net_terminals(ly, top, cls.sc, T), cls.sc["ports"])
        cls.grown, cls.small = route.fix_min_area(route.Router(ly, top, T))     # gate pads no route landed on
        cls.gds = os.path.join(cls.work, "top.gds")
        ly.write(cls.gds)
        importer.write_sidecar(cls.sc, sidecar.path(cls.gds))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def test_imported_by_block(self):
        self.assertEqual(self.report["unmapped"], [])
        m = "XM" if self.PDK == "sky130A" else "M"              # xschem: XM1 on sky130A, M1 on gf180mcuD
        self.assertEqual(sorted(self.report["added"]), ["x1/%s1" % m, "x1/%s2" % m, "x2/%s1" % m, "x2/%s2" % m])
        self.assertEqual(self.sc["hierarchy"], {"x1": "inv", "x2": "inv"})
        p = self.sc["instances"]
        self.assertAlmostEqual(p["x2/%s1" % m]["params"]["w"], 3 * p["x1/%s1" % m]["params"]["w"])
        self.assertEqual(p["x2/%s1" % m]["terminals"]["G"], "MID")
        # parked by block: all of x1's devices left of all of x2's
        insts = importer.instances_by_name(self.top)
        self.assertLess(max(insts[n].dbbox().right for n in insts if n.startswith("x1/")),
                        min(insts[n].dbbox().left for n in insts if n.startswith("x2/")))

    def need_routing(self):
        if not self.ROUTE:
            self.skipTest("not routed on %s" % self.PDK)

    def test_routed_clean(self):
        self.need_routing()
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.schematic import check
        self.assertEqual(self.failed, [])
        self.assertEqual([r.violations for r in self.routes if r.violations], [])
        self.assertEqual(self.small, [])
        r = check.check(self.ly, self.top, self.sc, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())

    def test_drc(self):
        self.need_routing()
        from klayout_tools.verify import signoff as verify
        if self.PDK == "sky130A":
            kl = verify.klayout_drc(self.gds, "top", self.dir("drc"))
        else:
            from tests.kmp import helper
            w = self.dir("drc")
            kl = helper("tests/parity/drc.py").run_klayout_drc(self.gds, "top", os.path.join(w, "kl.lyrdb"),
                                                               os.path.join(w, "kl.log"), pdk=self.PDK)
        self.assertFalse(kl, kl)
        self.assertEqual(verify.magic_drc(self.gds, "top", self.dir("mdrc"), pdk=self.PDK), {})

    def test_lvs_klayout(self):
        """The flat layout against xschem's hierarchical netlist."""
        self.need_routing()
        from klayout_tools.verify import signoff as verify
        with open(self.spice) as f:
            self.assertIn(".subckt inv", f.read())
        ok, info = verify.klayout_lvs(self.gds, "top", self.spice, self.dir("lvs"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    def test_lvs_netgen(self):
        self.need_routing()
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, "top", w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s top" % spice, "%s top" % self.spice,
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=600)
        with open(out) as f:
            text = f.read()
        self.assertIn("Circuits match uniquely", text)


@unittest.skipUnless(HAVE_MAGIC and HAVE_TOOLS, "needs klayout, Magic, sky130A, xschem and netgen")
class TestEndToEndSky130(_EndToEnd, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF and HAVE_TOOLS, "needs klayout, Magic, gf180mcuD, xschem and netgen")
class TestEndToEndGf180(_EndToEnd, unittest.TestCase):
    """L 0.5: at gf180mcuD's minimum (0.28) Magic's own gate contact pad is 0.21 um from the source and drain
    metal (M1.2a 0.23), in the device cell itself (docs/reference/upstream-findings.md)."""
    PDK = "gf180mcuD"


if __name__ == "__main__":
    unittest.main()
