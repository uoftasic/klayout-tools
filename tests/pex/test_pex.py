"""kpex parasitic extraction (roadmap VER-5): the netlist reader and solver on a hand-written netlist, then kpex
on a PWR_FINGER, an HW_FET and a routed CC array, checked against the metal-resistance estimates
(``power.finger.ron_metal``, ``power.analysis.ron.ron_metal``) and for symmetry.

    python3 -m unittest tests.pex.test_pex
"""

import os
import shutil
import sys
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, PY  # noqa: F401  (paths, KMP_PDKS and a temp cache)

if PY not in sys.path:
    sys.path.insert(0, PY)

NETLIST = r"""
* a hand-written extracted netlist
.SUBCKT T S D G sky130_gnd
X$1 S.P0.nsdm G.P0.poly D.P0.nsdm sky130_gnd sky130_fd_pr__nfet_01v8 l=0.15
+ w=1
X$2 D.P0.nsdm G.P1.poly S.P1.nsdm S sky130_fd_pr__nfet_01v8 l=0.15 w=1
Rext_1 S S.P0.nsdm 1
Rext_2 S.P0.nsdm S.P1.nsdm 1
Rext_3 D D.P0.nsdm 2
Rext_4 G G.$1.li1 1k
Rext_5 G.$1.li1 G.P0.poly 1k
Rext_6 G.$1.li1 G.P1.poly 1k
Cext_1 \$1 D.P0.nsdm 1f
Cext_2 G.P0.poly sky130_gnd 2f
Cext_3 G.$1.li1 D 0.5f
Cext_4 S S.P0.nsdm 9f
.ENDS T
"""


class TestNetlist(unittest.TestCase):
    def setUp(self):
        from klayout_tools.verify import pex
        self.pex = pex
        self.net = pex.Netlist(text=NETLIST)

    def test_read(self):
        n = self.net
        self.assertEqual((n.name, n.ports), ("T", ["S", "D", "G", "sky130_gnd"]))
        self.assertEqual(len(n.devices), 2)
        self.assertEqual(n.devices[0][3], {"l": 0.15, "w": 1.0})
        self.assertEqual(n.resistors[3][2], 1000.0)
        self.assertAlmostEqual(n.capacitors[0][2], 1e-15)
        self.assertEqual(self.pex.net_of("\\$1"), "$1")
        self.assertEqual(self.pex.net_of("G.$1.li1"), "G")
        self.assertAlmostEqual(self.pex.value("2.5meg"), 2.5e6)

    def test_capacitance(self):
        caps = self.net.net_capacitance()
        self.assertAlmostEqual(caps["G"]["ground"], 2.0)
        self.assertAlmostEqual(caps["G"]["coupling"]["D"], 0.5)
        self.assertAlmostEqual(caps["D"]["total"], 1.5)
        self.assertNotIn("S", caps, "a capacitor within one net is left out")
        self.assertNotIn("sky130_gnd", caps)

    def test_port_resistance(self):
        # S: 1 A in, 0.5 A at each source terminal (S.P0 once, S.P1 once; the bulk on S does not count):
        # V(P0) = 1, V(P1) = 1.5, R = (0.5 * 1 + 0.5 * 1.5) / 1 = 1.25
        self.assertEqual(sorted(self.net.terminals("S")), ["S.P0.nsdm", "S.P1.nsdm"])
        self.assertEqual(len(self.net.terminals("S", bulk=True)), 3)
        self.assertAlmostEqual(self.net.port_resistance("S"), 1.25)
        self.assertAlmostEqual(self.net.port_resistance("D"), 2.0)           # both devices on one node
        self.assertAlmostEqual(self.net.port_resistance("G"), 1500.0)        # 1k shared, then 1k each in parallel
        with self.assertRaisesRegex(ValueError, "not a node"):
            self.net.port_resistance("nope")

    def test_disconnected_terminal(self):
        net = self.pex.Netlist(text=NETLIST.replace("Rext_2 S.P0.nsdm S.P1.nsdm 1\n", ""))
        with self.assertRaisesRegex(ValueError, "not connected"):
            net.port_resistance("S")

    def test_mismatch_and_report(self):
        m = self.pex.mismatch(self.net, "S", "D")
        self.assertEqual(m["R"][:2], (1.25, 2.0))
        self.assertAlmostEqual(m["R"][2], 0.75 / 1.625)
        text = self.pex.report(self.net, pairs=[("S", "D")])
        self.assertIn("R G", text)
        self.assertIn("S / D:", text)

    def test_job(self):
        work = tempfile.mkdtemp(prefix="pex_job_")
        self.addCleanup(shutil.rmtree, work, True)
        j = self.pex.job("x.gds", "TOP", work, "sky130A", schematic="x.spice", mode="C", reduce="floating")
        self.assertEqual(j["cmd"][:2], ["kpex", "extract"])
        for flag, val in (("--mode", "C"), ("--cell", "TOP"), ("--reduce", "floating"), ("--pdk", "sky130A")):
            self.assertEqual(j["cmd"][j["cmd"].index(flag) + 1], val)
        self.assertEqual(j["env"]["PDK"], "sky130A")
        with self.assertRaisesRegex(ValueError, "mode"):
            self.pex.job("x.gds", "TOP", work, mode="LC")
        self.assertFalse(self.pex.read(os.path.join(work, "none.json"))["ok"])
        here = os.getcwd()
        os.chdir(work)
        try:
            rel = self.pex.job("x.gds", "TOP", "sub")             # kpex runs in the work folder
        finally:
            os.chdir(here)
        self.assertTrue(os.path.isabs(rel["result"]) and os.path.isabs(rel["netlist"]) and os.path.isabs(rel["cwd"]))


HAVE_KPEX = shutil.which("kpex") is not None


@unittest.skipUnless(HAVE_MAGIC and HAVE_KPEX, "needs kpex, Magic and sky130A")
class TestKpex(unittest.TestCase):
    """kpex's S and D resistance agrees with our estimates within 15% (measured Nov 30, 2026: PWR_FINGER +5%,
    HW_FET +9%), and a routed CC differential pair has matching R on its A and B nets."""

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import matching
        kmp.register("sky130A")
        matching.register()
        cls.work = tempfile.mkdtemp(prefix="pex_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def extract(self, name, layout, spice):
        from klayout_tools.verify import pex
        gds = os.path.join(self.work, name + ".gds")
        layout.write(gds)
        sch = os.path.join(self.work, name + ".spice")
        with open(sch, "w") as f:
            f.write(spice)
        res = pex.run(gds, layout.top_cell().name, os.path.join(self.work, name), "sky130A", schematic=sch,
                      timeout=1800)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["problems"], [])
        return pex.Netlist(res["netlist"])

    def assert_close(self, got, want, tol, what):
        self.assertLess(abs(got - want) / want, tol, "%s: kpex %.4g, estimate %.4g" % (what, got, want))

    def test_finger(self):
        from klayout_tools.power import finger
        f = finger.build(W=40)
        net = self.extract("finger", f.layout, ".subckt FINGER S D G B\nXM1 D G S B sky130_fd_pr__nfet_01v8 "
                                               "W=40 L=0.15\n.ends\n")
        self.assertEqual(len(net.devices), f.nf)
        est = finger.ron_metal(f)
        self.assert_close(net.port_resistance("S") + net.port_resistance("D"),
                          est["R_metal"] + est["R_contacts"], 0.15, "PWR_FINGER S+D")

    def test_hw_fet(self):
        from klayout_tools.power.analysis import ron
        from klayout_tools.power.waffle import WaffleParams, build
        import klayout.db as db
        params = WaffleParams(nx=3, ny=3)
        w = build(params)
        ly = db.Layout()
        ly.dbu = 0.001
        w.write(ly, ly.create_cell("HW_FET"))
        net = self.extract("hw_fet", ly, ".subckt HW_FET S D G\nXM1 D G S S sky130_fd_pr__nfet_01v8 "
                                               "W=%g L=0.15\n.ends\n" % w.report["W_total_um"])
        self.assertEqual(len(net.devices), w.report["n_gates"])
        est = ron.ron_metal(params)
        self.assert_close(net.port_resistance("S") + net.port_resistance("D"),
                          est["R_metal"] + est["R_contacts"], 0.15, "HW_FET S+D")

    def test_gate_wiring(self):
        # PWR-13: the gate net's extracted capacitance, per um of W. Measured Dec 3, 2026: PWR_FINGER 0.09 fF/um,
        # HW_FET 4x4 0.66 fF/um (its poly grid runs under the S/D metal); the model's own gate capacitance is
        # 1.24 fF/um, which kpex must not count again
        import klayout.db as db
        from klayout_tools.power import finger
        from klayout_tools.power.analysis.qg import add_wiring, gate_wiring
        from klayout_tools.power.waffle import WaffleParams, build
        f = finger.build(W=40)
        g = gate_wiring(f.layout, work=os.path.join(self.work, "qg_finger"))
        self.assertAlmostEqual(g["C_G_fF"], g["ground_fF"] + sum(g["coupling_fF"].values()), places=9)
        self.assertTrue({"S", "D"} <= set(g["coupling_fF"]), g)
        self.assertTrue(0.03 < g["C_G_fF"] / 40 < 0.3, g)
        w = build(WaffleParams(nx=4, ny=4))
        ly = db.Layout()
        ly.dbu = 0.001
        w.write(ly, ly.create_cell("HW_FET"))
        h = gate_wiring(ly, work=os.path.join(self.work, "qg_hw"))
        self.assertTrue(0.3 < h["C_G_fF"] / w.report["W_total_um"] < 1.2, h)
        row = add_wiring({"W_um": 40.0, "Ron": 10.0, "Qg_nC": 1e-4}, f.layout, vgs=1.8)
        self.assertAlmostEqual(row["Qg_nC"], 1e-4 + row["C_G_fF"] * 1.8e-6, places=12)
        self.assertAlmostEqual(row["Ron_Qg_mohm_nC"], 10.0 * 1e3 * row["Qg_nC"], places=9)

    def test_cc_array(self):
        import klayout.db as db
        from klayout_tools.matching import pcell, router
        from klayout_tools.verify import pex
        v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
        v.update({"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=1.3 l=0.5 nf=2 guard=0",
                  "route": "tracks"})
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("cc_dp")
        info = pcell.draw(ly, top, v)
        net = self.extract("cc_dp", ly, router.reference_spice("cc_dp", info["route"],
                                                                pcell.split_unit(v["unit"])[1], 1.3, 0.5, 2))
        for a, b in (("A_D", "B_D"), ("A_G", "B_G")):
            m = pex.mismatch(net, a, b)
            self.assertLess(abs(m["R"][2]), 0.05, (a, b, m))
            self.assertGreater(min(m["C"][:2]), 1.0, (a, b, m))


if __name__ == "__main__":
    unittest.main()
