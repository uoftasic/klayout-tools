"""Power-stage testbench templates (roadmap SIM-3): the generated testbench, the loss split on known losses, and
the buck reference swept over load from its schematic.

    python3 -m unittest tests.sim.test_power_stage
"""

import os
import shutil
import sys
import tempfile
import unittest

from tests.power._util import PY

if PY not in sys.path:
    sys.path.insert(0, PY)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUCK = os.path.join(REPO, "designs", "buck", "sky130A", "buck.spice")


class TestTemplate(unittest.TestCase):
    def setUp(self):
        from klayout_tools.sim import power_stage as ps
        self.ps = ps
        self.stage = ps.PowerStage("buck", BUCK, vin="VIN", gnd="PGND", sw="SW", hs="HSON", ls="LSON")

    def test_testbench(self):
        ps = self.ps
        text = ps.testbench(self.stage, ps.Point(freq=5e6, duty=0.5, dead=5e-9, edge=1e-9, load=9, periods=10,
                                                 settle=20))
        self.assertIn("X1 hs ls sw vin 0 buck", text)            # ports by role, in the subcircuit's order
        self.assertIn("VHS hs 0 PULSE(0 1.8 0 1e-09 1e-09 9.9e-08 2e-07)", text)
        self.assertIn("VLS ls 0 PULSE(0 1.8 1.05e-07 1e-09 1e-09 8.9e-08 2e-07)", text)
        self.assertIn("LF sw vout 1e-06 ic=0.1", text)
        self.assertIn("meas tran pin avg p_in from=4e-06 to=6e-06", text)
        self.assertIn("let t_diode = diode_time / 10", text)
        self.assertNotIn("VDRV", text)

    def test_driver_supply_and_errors(self):
        ps = self.ps
        work = tempfile.mkdtemp(prefix="ps_")
        self.addCleanup(shutil.rmtree, work, True)
        cell = os.path.join(work, "stage.spice")
        with open(cell, "w") as f:
            f.write(".subckt stage VIN GND SW HI LO VD\n.ends\n")
        st = ps.PowerStage("stage", cell, vin="VIN", gnd="GND", sw="SW", hs="HI", ls="LO", drv="VD")
        text = ps.testbench(st, ps.Point(vdrv=3.3))
        self.assertIn("VDRV vdrv 0 3.3", text)
        self.assertIn("X1 vin 0 sw hs ls vdrv stage", text)
        self.assertIn("meas tran p_drv avg p_d", text)
        with self.assertRaisesRegex(ValueError, "no port XX"):
            ps.testbench(ps.PowerStage("stage", cell, "VIN", "GND", "SW", "XX", "LO"), ps.Point())
        with self.assertRaisesRegex(ValueError, "no on time"):
            ps.testbench(st, ps.Point(duty=0.98, dead=5e-9))

    def test_loss_split(self):
        a, b, c = 2e-3, 0.05, 0.8
        points = [{"iout": i, "pin": 1.0 + a + b * i + c * i * i, "pout": 1.0, "freq": 5e6} for i in
                  (0.02, 0.05, 0.1, 0.2)]
        fit = self.ps.loss_split(points)
        self.assertAlmostEqual(fit["a_W"], a)
        self.assertAlmostEqual(fit["b_V"], b)
        self.assertAlmostEqual(fit["c_ohm"], c)
        self.assertAlmostEqual(fit["e_fixed_J"], a / 5e6)
        with self.assertRaises(ValueError):
            self.ps.loss_split(points[:2])
        self.assertIn("iout mA", self.ps.table(points))


@unittest.skipUnless(shutil.which("ngspice") and os.path.isdir("/foss/pdks/sky130A"), "needs ngspice and sky130A")
class TestBuck(unittest.TestCase):
    """The buck reference from its schematic over three loads: efficiency falls with the load current, the loss
    fits a + b I + c I², and more dead time keeps the switch node longer on a body diode."""

    def test_load_and_dead_time(self):
        from klayout_tools.sim import power_stage as ps
        work = tempfile.mkdtemp(prefix="ps_buck_")
        self.addCleanup(shutil.rmtree, work, True)
        stage = ps.PowerStage("buck", BUCK, vin="VIN", gnd="PGND", sw="SW", hs="HSON", ls="LSON")
        point = ps.Point(periods=8, settle=12)
        points, _ = ps.sweep(stage, [18, 9, 4.5], work, point)
        effs = [p["eff"] for p in points]
        self.assertTrue(0.6 < min(effs) and max(effs) < 0.95, ps.table(points))
        fit = ps.loss_split(points)
        self.assertGreater(fit["c_ohm"], 0, fit)
        # SIM-6: every point has a run record, and the same sweep again resumes from them
        from klayout_tools.sim import record
        for p in points:
            r = record.read(p["deck"])
            self.assertEqual((r["status"], r["views"]), ("ok", {"X1": "schematic"}), p["deck"])
            self.assertTrue(any(i["path"].endswith("sky130.lib.spice") for i in r["inputs"]), r["inputs"])
        again, _ = ps.sweep(stage, [18, 9, 4.5], work, point)
        self.assertEqual([p["eff"] for p in again], effs)
        self.assertTrue(all(record.current(p["deck"]) for p in again))
        dead, _ = ps.dead_sweep(stage, [2e-9, 10e-9], work, ps.Point(periods=8, settle=12))
        self.assertGreater(dead[1]["t_diode"], dead[0]["t_diode"], ps.table(dead))


if __name__ == "__main__":
    unittest.main()
