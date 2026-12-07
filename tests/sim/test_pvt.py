"""The PVT grid for sweeps (roadmap SIM-7)."""

import os
import unittest

from tests.power._util import REPO

from klayout_tools.sim import pvt

DESIGNS = os.path.join(REPO, "designs")


class TestGrid(unittest.TestCase):
    def test_tags(self):
        self.assertEqual(pvt.Condition("ss", 1.62, -40).tag, "ss_v1620_t-40")
        self.assertEqual(pvt.Condition("tt", 3.3, 27).tag, "tt_v3300_t27")
        self.assertEqual(pvt.Condition("ff", 1.98, 27.5).tag, "ff_v1980_t27p5")

    def test_full_grid_extremes_first(self):
        g = pvt.grid("sky130A")
        self.assertEqual(len(g), 45)
        self.assertEqual(len({c.tag for c in g}), 45)
        self.assertEqual(g[0], pvt.Condition("ss", 1.62, 125))
        self.assertEqual(g[1], pvt.Condition("ff", 1.98, -40))
        self.assertEqual(g[-1], pvt.nominal("sky130A"))
        away = [(c.corner != "tt") + (c.vdd != 1.8) + (c.temp != 27) for c in g[2:]]
        self.assertEqual(away, sorted(away, reverse=True))
        self.assertEqual(sorted(g, key=lambda c: c.tag), sorted(pvt.grid("sky130A", order="grid"),
                                                                key=lambda c: c.tag))

    def test_subsets_and_errors(self):
        g = pvt.grid("gf180mcuD", corners=("tt", "ss"), temps=(27,))
        self.assertEqual([c.tag for c in g], ["ss_v2970_t27", "ss_v3630_t27", "tt_v2970_t27", "tt_v3630_t27",
                                              "ss_v3300_t27", "tt_v3300_t27"])
        with self.assertRaisesRegex(ValueError, "corner 'xx'"):
            pvt.grid("sky130A", corners=("xx",))
        with self.assertRaises(ValueError):
            pvt.grid("sky130A", order="random")

    def test_model_lines_per_pdk(self):
        self.assertEqual(pvt.Condition("tt", 1.8, 27).model_lines("sky130A", root="/p"),
                         [".lib /p/sky130A/libs.tech/ngspice/sky130.lib.spice tt"])
        lib = ".lib /p/gf180mcuD/libs.tech/ngspice/sm141064.ngspice "
        self.assertEqual(pvt.Condition("ss", 3.3, 27).model_lines("gf180mcuD", root="/p"),
                         [".include /p/gf180mcuD/libs.tech/ngspice/design.ngspice"]
                         + [lib + s for s in ("ss", "bjt_ss", "diode_ss", "res_typical", "mimcap_typical",
                                              "moscap_typical")])
        self.assertEqual(pvt.Condition("sf", 3.3, 27).model_lines("gf180mcuD", root="/p")[2:4],
                         [lib + "bjt_typical", lib + "diode_typical"])
        ihp = pvt.Condition("ff", 1.2, 27).model_lines("ihp-sg13g2", root="/p")
        self.assertEqual(ihp[0], ".control")
        self.assertEqual(ihp[1], "pre_osdi /p/ihp-sg13g2/libs.tech/ngspice/osdi/psp103.osdi")
        self.assertEqual(ihp[7], ".endc")
        self.assertIn(".lib /p/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib mos_ff", ihp)
        self.assertIn(".lib /p/ihp-sg13g2/libs.tech/ngspice/models/cornerDIO.lib dio_ff", ihp)
        self.assertIn(".lib /p/ihp-sg13g2/libs.tech/ngspice/models/cornerRES.lib res_typ", ihp)
        self.assertEqual(pvt.Condition("ss", 1.62, -40).spice("sky130A", root="/p")[1:],
                         [".temp -40", ".param vdd=1.62"])


class TestApply(unittest.TestCase):
    def read(self, design, pdk):
        with open(os.path.join(DESIGNS, design, pdk, "tb_%s.spice" % design)) as f:
            return f.read()

    def test_reference_testbenches(self):
        for pdk, section, vdd in (("sky130A", "ss", 1.62), ("gf180mcuD", "ss", 2.97)):
            text = self.read("ota5t", pdk)
            out = pvt.apply(text, pvt.Condition("ss", vdd, 125), pdk, supply="VDD")
            lines = out.splitlines()
            lib = [ln for ln in lines if ln.lower().startswith(".lib")]
            self.assertEqual(len(lib), 1)
            self.assertTrue(lib[0].endswith(" " + section), lib)
            self.assertIn("VDD VDD 0 %g" % vdd, lines)
            self.assertEqual(lines.index(".temp 125") + 1, lines.index(".control"))
            self.assertEqual(len(lines), len(text.splitlines()) + 1)

    def test_temp_replaced_and_source_forms(self):
        text = (".lib /x/sky130A/libs.tech/ngspice/sky130.lib.spice tt\n.temp 27\n"
                "VDD vdd 0 DC 1.8 AC 1\nVA a 0 1.8\nVP p 0 PULSE(0 1.8 0 1n 1n 5n 10n)\n.end\n")
        c = pvt.Condition("ff", 1.98, -40)
        out = pvt.apply(text, c, "sky130A", supply="VDD")
        self.assertIn(".temp -40\n", out)
        self.assertEqual(out.count(".temp"), 1)
        self.assertIn("VDD vdd 0 DC 1.98 AC 1\n", out)
        self.assertIn("VA a 0 1.8\n", out)                    # other sources untouched
        self.assertIn("VA a 0 1.98", pvt.apply(text, c, "sky130A", supply="VA"))
        self.assertIn("VP p 0 DC 1.98 PULSE(", pvt.apply(text, c, "sky130A", supply="VP"))

    def test_every_family_line_follows_the_corner(self):
        """A gf180mcuD deck with several of its model libraries: each line gets its family's section; families
        the deck doesn't load are not added, and other lines of the same file are left alone."""
        lib = ".lib /x/gf180mcuD/libs.tech/ngspice/sm141064.ngspice "
        text = "\n".join([lib + "typical", lib + "diode_typical", lib + "res_typical", lib + "res_statistical",
                          "VDD vdd 0 3.3", ".end"]) + "\n"
        out = pvt.apply(text, pvt.Condition("ff", 3.63, 27), "gf180mcuD").splitlines()
        self.assertEqual(out[:4], [lib + "ff", lib + "diode_ff", lib + "res_typical", lib + "res_statistical"])
        self.assertEqual(sum(ln.startswith(".lib") for ln in out), 4)

    def test_no_grid_without_a_rule_table(self):
        self.assertTrue(pvt.Condition("ss", 1.2, 27).model_lines("ihp-sg13g2"))
        with self.assertRaises((ValueError, KeyError, ImportError)):
            pvt.grid("ihp-sg13g2")
        with self.assertRaisesRegex(ValueError, "no model lines for xx"):
            pvt.Condition("tt", 1, 27).model_lines("xx")

    def test_errors(self):
        c = pvt.Condition("tt", 1.8, 27)
        with self.assertRaisesRegex(ValueError, "no .lib line"):
            pvt.apply("VDD a 0 1.8\n.end\n", c, "sky130A")
        with self.assertRaisesRegex(ValueError, "no voltage source VX"):
            pvt.apply(self.read("ota5t", "sky130A"), c, "sky130A", supply="VX")


# One FET, resistor, capacitor and diode (and ihp-sg13g2's HV FET and HBT) per PDK, as its xschem symbols netlist
# them: a corner whose model lines miss a device family fails in ngspice.
DEVICES = {
    "sky130A": ["XM1 d g 0 0 sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1 m=1",
                "XR1 d r 0 sky130_fd_pr__res_xhigh_po_0p35 L=10 mult=1 m=1",
                "XC1 r 0 sky130_fd_pr__cap_mim_m3_1 W=10 L=10 MF=1 m=1",
                "D1 0 r sky130_fd_pr__diode_pw2nd_05v5 area=1e12 perim=4e6"],
    "gf180mcuD": ["XM1 d g 0 0 nfet_03v3 L=0.28u W=1u nf=1 m=1",
                  "XR1 d r 0 ppolyf_u_1k r_width=1e-6 r_length=10e-6 m=1",
                  "XC1 r 0 cap_mim_2f0_m2m3_noshield c_width=10e-6 c_length=10e-6 m=1",
                  "D1 0 r diode_nd2ps_03v3 area=1e-12 pj=4e-6 m=1"],
    "ihp-sg13g2": ["XM1 d g 0 0 sg13_lv_nmos w=1u l=0.13u ng=1 m=1",
                   "XM2 d g 0 0 sg13_hv_nmos w=1u l=0.45u ng=1 m=1",
                   "XR1 d r 0 rppd w=0.5e-6 l=5e-6 m=1 b=0",
                   "XC1 r 0 cap_cmim w=5e-6 l=5e-6 m=1",
                   "XD1 0 r dantenna l=780n w=780n",
                   "XQ1 d g 0 0 npn13G2 Nx=1"],
}


class TestModelsInNgspice(unittest.TestCase):
    """Every PDK at every corner: the model lines load every device family, and the FET current orders
    ss < tt < ff."""

    def run_deck(self, pdk, corner, folder):
        import subprocess
        deck = ["* %s %s" % (pdk, corner)] + pvt.Condition(corner, 1.0, 27).model_lines(pdk) + [
            "V1 d 0 1", "V2 g 0 0.8"] + DEVICES[pdk] + [".control", "op", "print i(V1)", ".endc", ".end"]
        with open(os.path.join(folder, "t.spice"), "w") as f:
            f.write("\n".join(deck) + "\n")
        # HOME is the folder: no ~/.spiceinit, so the deck has to load everything itself
        r = subprocess.run(["ngspice", "-b", "t.spice"], cwd=folder, capture_output=True, text=True, timeout=600,
                           env={**os.environ, "HOME": folder, "SPICE_USERINIT_DIR": folder})
        out = r.stdout + r.stderr
        errors = [ln for ln in out.splitlines() if "rror" in ln]
        self.assertFalse(errors, "%s %s: %s" % (pdk, corner, errors[:3]))
        current = [ln for ln in out.splitlines() if ln.startswith("i(v1)")]
        self.assertTrue(current, "%s %s: no result\n%s" % (pdk, corner, out[-800:]))
        return -float(current[0].split("=")[1])

    def test_every_pdk_and_corner(self):
        import shutil
        import tempfile
        if not shutil.which("ngspice"):
            self.skipTest("ngspice not installed")
        for pdk in pvt.MODELS:
            if not os.path.isdir(os.path.join(pvt._pdk_root(), pdk)):
                self.skipTest("%s not installed" % pdk)
            i = {}
            for corner in pvt.CORNERS:
                with tempfile.TemporaryDirectory() as d:
                    i[corner] = self.run_deck(pdk, corner, d)
            self.assertLess(i["ss"], i["tt"], pdk)
            self.assertLess(i["tt"], i["ff"], pdk)


class TestPowerStage(unittest.TestCase):
    def test_corner_and_temperature_on_both_pdks(self):
        try:
            from klayout_tools.sim import power_stage as ps
        except ImportError as e:
            self.skipTest("power_stage needs %s" % e.name)
        buck = os.path.join(DESIGNS, "buck", "sky130A", "buck.spice")
        st = ps.PowerStage("buck", buck, vin="VIN", gnd="PGND", sw="SW", hs="HSON", ls="LSON")
        text = ps.testbench(st, ps.Point(corner="ss", temp=125))
        self.assertIn("sky130.lib.spice ss\n", text)
        self.assertIn(".temp 125\n", text)
        self.assertNotIn(".temp", ps.testbench(st, ps.Point()))
        st.pdk = "gf180mcuD"
        text = ps.testbench(st, ps.Point(vin=3.3))
        self.assertIn("design.ngspice\n", text)
        self.assertIn("sm141064.ngspice typical\n", text)


if __name__ == "__main__":
    unittest.main()
