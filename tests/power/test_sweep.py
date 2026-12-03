"""Design-space sweep (sweep.py): ngspice channel values and one point.

    KMP_PDKS=sky130A python3 -m unittest tests.power.test_sweep
"""

import os
import shutil
import sys
import unittest

from tests.power._util import HAVE_KLAYOUT, PY  # noqa: F401

if PY not in sys.path:
    sys.path.insert(0, PY)

needs = unittest.skipUnless(HAVE_KLAYOUT and shutil.which("ngspice"), "needs klayout and ngspice")


@needs
class TestSweep(unittest.TestCase):
    def test_channel(self):
        from klayout_tools.power.analysis.sweep import channel
        r, q = channel("nfet_01v8", 0.15)
        self.assertTrue(300 < r < 2000, r)                  # ohm um, linear region at 1.8 V
        # gate charge close to C_ox W L Vgs with C_ox ~ 8.4 fF/um2
        self.assertAlmostEqual(q, 8.4 * 0.15 * 1.8, delta=0.25 * 8.4 * 0.15 * 1.8)
        r_long, _ = channel("nfet_01v8", 0.5)
        self.assertGreater(r_long, r)

    def test_point(self):
        from klayout_tools.power.analysis.sweep import point
        from klayout_tools.power.waffle import WaffleParams
        p = point(WaffleParams(nx=2, ny=2, P=4.0))
        self.assertAlmostEqual(p["Ron"], p["R_ch"] + p["R_metal"] + p["R_contacts"], places=9)
        self.assertGreater(p["core_W_per_area"], p["W_per_area"])     # periphery costs area
        self.assertGreater(p["Ron_area_mohm_mm2"], 0)


HAVE_GF180 = os.path.isdir(os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "gf180mcuD", "libs.tech",
                                        "ngspice"))


@unittest.skipUnless(HAVE_KLAYOUT and shutil.which("ngspice") and HAVE_GF180, "needs klayout, ngspice and gf180mcuD")
class TestChannelGf180(unittest.TestCase):
    """channel() on gf180mcuD: models, element and gate drive from the rule table."""

    def test_gate_charge_follows_the_oxide(self):
        from klayout_tools.power.analysis.sweep import channel, gate_drive
        # the electrical spec's C_ox (5.3): 4.4 fF/um2 for the 3.3 V oxide, 2.3 for the 5/6 V one; the model's
        # charge adds the overlaps, so it reads 10-20 % above C_ox L Vgs
        for dev, L, cox, vgs in (("nfet_03v3", 0.28, 4.4, 3.3), ("pfet_03v3", 0.28, 4.4, 3.3),
                                 ("nfet_05v0", 0.6, 2.3, 5.0), ("pfet_05v0", 0.5, 2.3, 5.0)):
            with self.subTest(dev):
                self.assertEqual(gate_drive(dev, "gf180mcuD"), vgs)
                r, q = channel(dev, L, pdk="gf180mcuD")
                self.assertTrue(500 < r < 10000, r)                      # ohm um
                self.assertAlmostEqual(q, cox * L * vgs, delta=0.35 * cox * L * vgs)
        r_n, _ = channel("nfet_03v3", 0.28, pdk="gf180mcuD")
        r_p, _ = channel("pfet_03v3", 0.28, pdk="gf180mcuD")
        self.assertGreater(r_p, 2 * r_n)                                 # holes


if __name__ == "__main__":
    unittest.main()
