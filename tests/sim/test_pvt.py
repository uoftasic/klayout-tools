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
        self.assertEqual(pvt.Condition("tt", 3.3, 27).model_lines("gf180mcuD", root="/p"),
                         [".include /p/gf180mcuD/libs.tech/ngspice/design.ngspice",
                          ".lib /p/gf180mcuD/libs.tech/ngspice/sm141064.ngspice typical"])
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

    def test_errors(self):
        c = pvt.Condition("tt", 1.8, 27)
        with self.assertRaisesRegex(ValueError, "no .lib line"):
            pvt.apply("VDD a 0 1.8\n.end\n", c, "sky130A")
        with self.assertRaisesRegex(ValueError, "no voltage source VX"):
            pvt.apply(self.read("ota5t", "sky130A"), c, "sky130A", supply="VX")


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
