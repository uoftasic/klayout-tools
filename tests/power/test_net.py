"""Resistance of any net, pad to devices (roadmap PWR-3), on the reference layouts: the buck's VIN bus against
the formula for a bus fed uniformly along its length, linearity of the IR drop, gate delays and capacitance.

    python3 -m unittest tests.power.test_net
"""

import os
import unittest

from tests.power._util import HAVE_MAGIC, REPO


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestNet(unittest.TestCase):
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
        cls.designs = {}
        for name in ("ota5t", "buck"):
            gds = os.path.join(REPO, "designs", name, "sky130A", name + ".gds")
            ly = db.Layout()
            ly.read(gds)
            cls.designs[name] = (ly, ly.cell(name), importer.read_sidecar(sidecar.path(gds)))

    def run_net(self, design, net, **kw):
        from klayout_tools.power.analysis import net as netmod
        ly, top, sc = self.designs[design]
        return netmod.net_resistance(ly, top, sc, self.T, net, **kw)

    def test_bus_fed_along_its_length(self):
        """The buck's VIN port is at one end of the high side's source bus, 2 um of met2 and met3 over the
        switch's 194 um: fed uniformly by the fingers, R = R_sq L / 3W."""
        r = self.run_net("buck", "VIN", currents={("XMPH", "S"): 1.0})
        rsq = 1 / (1 / 0.125 + 1 / 0.047)
        want = rsq * 194.4 / (3 * 2.0)
        self.assertLess(abs(r["R"] - want) / want, 0.15, (r["R"], want))

    def test_ir_drop_is_linear(self):
        one = self.run_net("ota5t", "VOUT")
        mA = self.run_net("ota5t", "VOUT", currents={("XM2", "D"): 1e-3, ("XM4", "D"): 1e-3})
        # the same equal share (each device's current split over its strips): 2 mA in all
        for (_, _, v1), (_, _, v2) in zip(one["terminals"], mA["terminals"]):
            self.assertAlmostEqual(v2, v1 * 2e-3, places=9)
        self.assertEqual(one["cut_off"], [])
        self.assertNotIn("B", [t for _, t, _ in one["terminals"]])
        self.assertIn("B", [t for _, t, _ in self.run_net("ota5t", "VDD", bulk=True)["terminals"]])

    def test_gate_delays(self):
        from klayout_tools.power.analysis import net as netmod
        from klayout_tools.schematic import terminals
        ly, top, sc = self.designs["buck"]
        drv = [t for t in terminals.terminals(ly, top, sc, self.T) if t.instance == "XMHP3" and t.name == "D"][0]
        r = netmod.gate_delays(ly, top, sc, self.T, "PGH", pad=drv.at)
        self.assertAlmostEqual(r["C_total"], 8.4e-15 * 2000 * 0.15, delta=1e-15)
        self.assertEqual([i for i, _, _ in r["delays"]], ["XMPH"])
        self.assertGreater(r["worst"][2], 1e-12)
        self.assertLess(r["worst"][2], 1e-9)

    def test_needs_a_pad(self):
        from klayout_tools.power.analysis import ron
        with self.assertRaisesRegex(ron.RonError, "no port label"):
            self.run_net("buck", "NGL")


if __name__ == "__main__":
    unittest.main()
