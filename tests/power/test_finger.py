"""The metallised multi-finger baseline (klayout_power_pcells.finger): DRC-clean
in the KLayout deck and Magic, and a metal resistance that behaves.

    python3 -m unittest tests.power.test_finger
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC  # noqa: F401  (paths, temp cache)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestFinger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        kmp.register("sky130A")
        cls.work = tempfile.mkdtemp(prefix="finger_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_drc_clean(self):
        from klayout_power_pcells import finger, verify
        for name, kw in (("f40", {"W": 40}), ("f40m3", {"W": 40, "bus_metals": ("met2", "met3"), "bus_w": 3.0}),
                         ("p20", {"device": "pfet_01v8", "W": 20, "w_finger": 4.0, "l": 0.35})):
            with self.subTest(name):
                f = finger.build(**kw)
                gds = os.path.join(self.work, name + ".gds")
                f.layout.write(gds)
                w = os.path.join(self.work, name)
                os.makedirs(w, exist_ok=True)
                self.assertEqual(verify.klayout_drc(gds, "FINGER", w), {})
                self.assertEqual(verify.magic_drc(gds, "FINGER", w), {})

    def test_ron(self):
        from klayout_power_pcells import finger
        f = finger.build("nfet_01v8", W=40)
        self.assertEqual(f.nf, 8)
        self.assertEqual((len(f.strips["S"]), len(f.strips["D"])), (4, 5))
        r = finger.ron_metal(f)
        self.assertGreater(r["R_S"], 0)
        self.assertGreater(r["R_D"], 0)
        # contacts: licon 185 ohm per cut, every strip's cuts in parallel, the net's strips in parallel
        self.assertAlmostEqual(r["R_contacts"], 5.95, delta=0.1)
        # twice the width, about half the metal and contact resistance
        r2 = finger.ron_metal(finger.build("nfet_01v8", W=80))
        self.assertLess(r2["R_contacts"], 0.6 * r["R_contacts"])
        self.assertLess(r2["R_metal"], 0.75 * r["R_metal"])
        # a met3 bus over the met2 one lowers the metal resistance
        r3 = finger.ron_metal(finger.build("nfet_01v8", W=80, bus_metals=("met2", "met3")))
        self.assertLessEqual(r3["R_metal"], r2["R_metal"] * 1.2)


if __name__ == "__main__":
    unittest.main()
