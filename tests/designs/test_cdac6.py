"""The 6-bit capacitor DAC (REF-3, designs/cdac6) on its extracted layout: Magic's extraction with the wiring's
capacitance, simulated with the schematic's testbench (all 64 codes). TOP's capacitance to substrate lowers the
gain; the coupling of each bit's wiring to TOP is the same per unit (the common-top-plate routing), so DNL and INL
stay a few hundredths of an LSB. kpex (CC mode) on the same layout gives the same within a tenth of a percent of
gain and a few thousandths of an LSB, and each bit's capacitance to TOP per unit within 0.5 %.

    python3 -m unittest tests.designs.test_cdac6      (under a minute)
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

FOLDER = os.path.join(REPO, "designs", "cdac6", "sky130A")
# measured Dec 3, 2026: gain 0.9933, dnl 0.025, inl 0.016
EXPECT = {"gain": (0.990, 0.997), "dnl": (0, 0.05), "inl": (0, 0.05)}


# kpex CC, measured Dec 3, 2026: gain 0.9924, dnl 0.024, inl 0.015; TOP to ground 26.8 fF (Magic 24.1 fF)
EXPECT_KPEX = {"gain": (0.989, 0.996), "dnl": (0, 0.05), "inl": (0, 0.05)}


def simulate(test, spice, work, ports, expect):
    """The schematic's testbench on an extracted netlist with ports ``ports`` (the substrate port tied to 0)."""
    with open(os.path.join(FOLDER, "tb_cdac6.spice")) as f:
        tb = f.read()
    tb = tb.replace(".include cdac6.spice", ".include %s" % spice)
    tb = tb.replace("X1 B0 B1 B2 B3 B4 B5 TOP cdac6", "X1 %s cdac6" % " ".join(ports))
    path = os.path.join(work, "tb.spice")
    with open(path, "w") as f:
        f.write(tb)
    out = subprocess.run(["ngspice", "-b", path], capture_output=True, text=True, cwd=work, timeout=900).stdout
    got = {k.lower(): float(v) for k, v in re.findall(r"^(\w+)\s*=\s*([-+\d.eE]+)", out, re.M)}
    for name, (lo, hi) in expect.items():
        test.assertIn(name, got, out[-1500:])
        test.assertGreaterEqual(got[name], lo, (name, got))
        test.assertLessEqual(got[name], hi, (name, got))
    return got


@unittest.skipUnless(HAVE_MAGIC and shutil.which("ngspice"), "needs Magic, ngspice and sky130A")
class TestCdac6Extracted(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="cdac6_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_linearity(self):
        from klayout_tools.verify import signoff
        spice = signoff.extract_c(os.path.join(FOLDER, "cdac6.gds"), "cdac6", self.work)
        simulate(self, spice, self.work, "B0 B1 B2 B3 B4 B5 TOP 0".split(), EXPECT)

    def test_kpex(self):
        """kpex CC lumps each MIM capacitor into the coupling between its plates' nets: TOP to bit k is 2**k
        units' worth, the same per unit."""
        from klayout_tools.verify import pex
        if not pex.available():
            self.skipTest("needs kpex")
        res = pex.run(os.path.join(FOLDER, "cdac6.gds"), "cdac6", os.path.join(self.work, "kpex"), "sky130A",
                      schematic=os.path.join(FOLDER, "cdac6.spice"), mode="CC")
        net = pex.Netlist(res["netlist"])
        top = net.net_capacitance()["TOP"]["coupling"]
        per_unit = [top["B%d" % k] / 2 ** k for k in range(6)]
        self.assertGreater(min(per_unit), 50.0)                      # fF: a 5 x 5 um unit is about 50 fF
        self.assertLess(max(per_unit) / min(per_unit) - 1, 0.005, per_unit)
        sim = os.path.join(self.work, "sim")
        os.makedirs(sim)
        simulate(self, res["netlist"], sim, ["0" if p.endswith("_gnd") else p for p in net.ports], EXPECT_KPEX)


if __name__ == "__main__":
    unittest.main()
