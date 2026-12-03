"""EM and IR from simulated currents (roadmap PWR-4): the current probes, the density on the buck's VIN bus
against its split between met2 and met3, the limits, and the currents of a simulated buck point.

    python3 -m unittest tests.power.test_em
"""

import json
import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

BUCK = os.path.join(REPO, "designs", "buck", "sky130A")


class TestProbes(unittest.TestCase):
    def test_probes_and_currents(self):
        from klayout_tools.sim import config, currents
        subckts = config.read_subckts(os.path.join(BUCK, "buck.spice"))
        lines, names = currents.probes(subckts, "buck", "X1", 1e-6, 2e-6)
        self.assertIn("let id_xmph = @m.x1.xmph.msky130_fd_pr__pfet_01v8[id]", lines)
        self.assertIn("meas tran i_xmph_avg avg id_xmph from=1e-06 to=2e-06", lines)
        self.assertEqual(len(names), 4 * 12)
        got = currents.terminal_currents({"i_xmph_avg": 0.1, "i_xmph_rms": 0.14, "i_xmph_max": 0.05,
                                          "i_xmph_min": -0.25}, names)
        self.assertEqual(got[("XMPH", "D")], {"avg": 0.1, "rms": 0.14, "peak": 0.25})
        self.assertEqual(got[("XMPH", "S")], got[("XMPH", "D")])


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestEm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.core import sidecar
        from klayout_tools.power import pcell
        from klayout_tools.schematic import importer
        kmp.register("sky130A")
        pcell.register()
        cls.T = pdk_rules.get("sky130A")
        gds = os.path.join(BUCK, "buck.gds")
        cls.ly = db.Layout()
        cls.ly.read(gds)
        cls.sc = importer.read_sidecar(sidecar.path(gds))
        cls.work = tempfile.mkdtemp(prefix="em_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def check(self, limits):
        from klayout_tools.power.analysis import em
        cur = {("XMPH", "S"): {"avg": 0.1, "rms": 0.14, "peak": 0.24}}
        return em.check(self.ly, self.ly.cell("buck"), self.sc, self.T, "VIN", cur, limits)

    def test_bus_density(self):
        """100 mA along the high side's 2 um source bus: met3 (0.047 ohm/sq) and met2 (0.125) share it by
        their conductance, 37 and 14 mA/um."""
        from klayout_tools.power.analysis import em
        r = self.check(None)
        g3, g2 = 1 / 0.047, 1 / 0.125
        want = {"met3": 100 * g3 / (g3 + g2) / 2.0, "met2": 100 * g2 / (g3 + g2) / 2.0}
        for layer, j in want.items():
            got = r["density"]["avg"][layer][0]
            self.assertLess(abs(got - j) / j, 0.3, (layer, got, j))
        self.assertEqual(r["violations"], [])
        self.assertTrue(r["unverified"])
        self.assertIn("UNVERIFIED", em.report(r))
        # the IR drop for the peak scales from the resistance of the bus
        self.assertAlmostEqual(r["ir"]["worst"][2], 0.24 * r["ir"]["R"], delta=1e-6)

    def test_limits_and_markers(self):
        from klayout_tools.power.analysis import em
        path = os.path.join(self.work, "limits.json")
        with open(path, "w") as f:
            json.dump({"source": "a test", "avg_mA_per_um": {"met3": 20.0}}, f)
        r = self.check(em.load_limits(path))
        self.assertTrue(r["violations"])
        self.assertTrue(all(v[0] == "avg" and v[1] == "met3" and v[2] > 20.0 for v in r["violations"]))
        out = em.to_rdb([r], os.path.join(self.work, "em.lyrdb"), "buck")
        import klayout.rdb as rdb
        db_ = rdb.ReportDatabase("")
        db_.load(out)
        self.assertEqual(db_.num_items(), len(r["violations"]))
        with open(path, "w") as f:
            json.dump({"avg_ma_per_um": {}}, f)
        with self.assertRaisesRegex(ValueError, "unknown keys"):
            em.load_limits(path)


@unittest.skipUnless(shutil.which("ngspice") and os.path.isdir("/foss/pdks/sky130A"), "needs ngspice and sky130A")
class TestSimulatedCurrents(unittest.TestCase):
    def test_high_side_carries_the_input_current(self):
        from klayout_tools.sim import power_stage as ps
        work = tempfile.mkdtemp(prefix="em_sim_")
        self.addCleanup(shutil.rmtree, work, True)
        stage = ps.PowerStage("buck", os.path.join(BUCK, "buck.spice"), vin="VIN", gnd="PGND", sw="SW", hs="HSON",
                              ls="LSON")
        p = ps.sweep(stage, [9], work, ps.Point(periods=8, settle=12, currents=True))[0][0]
        i_in = p["pin"] / 1.8
        hs = p["currents"][("XMPH", "S")]["avg"]
        drivers = sum(v["avg"] for (i, t), v in p["currents"].items() if t == "S" and i.startswith("XMHP")
                      or i.startswith("XMLP") and t == "S")
        self.assertLess(abs(hs + drivers - i_in) / i_in, 0.05, (hs, drivers, i_in))


if __name__ == "__main__":
    unittest.main()
