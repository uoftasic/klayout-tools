"""Each device's average power in a simulation, on the layout (roadmap PWR-6): the instrumented testbench, powers known
by hand, and the map on the reference layouts.

    python3 -m unittest tests.power.test_loss
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HAVE_NGSPICE = shutil.which("ngspice") is not None
# a 1 kohm and two 2 kohm in parallel from A to B through blocks, and a capacitor that must cost nothing on average
CELL = """.subckt half P N
R1 P N 2k
.ends
.subckt net A B
RTOP A MID 1k
X1 MID B half m=1
X2 MID B half
C1 MID B 1p
.ends
"""
BENCH = """* a 2 V square wave, half the time on
.include net.spice
V1 in 0 PULSE(0 2 0 1p 1p 50n 100n)
.subckt board p
Xdut p 0 net
.ends
Xb in board
%s
.end
"""


@unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
class TestPrepare(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_loss_")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        with open(os.path.join(self.work, "net.spice"), "w") as f:
            f.write(CELL)

    def bench(self, analysis):
        path = os.path.join(self.work, "tb.spice")
        with open(path, "w") as f:
            f.write(BENCH % analysis)
        return path

    def test_deck(self):
        from klayout_tools.sim import device_power
        deck, raw_path, devices = device_power.prepare(self.bench(".control\ntran 1n 1u\n.endc"), "net",
                                                       os.path.join(self.work, "w"))
        with open(deck) as f:
            text = f.read()
        self.assertIn("RTOP kt0_0 kt0_1 1k\nVkt0_0 A kt0_0 0\nVkt0_1 MID kt0_1 0\n", text)
        self.assertIn("X1 MID B half__power m=1", text)
        self.assertIn("Xdut p 0 net__power", text)
        self.assertIn("save all\ntran 1n 1u\nwrite %s\n" % raw_path, text)
        self.assertEqual([n for n, _ in devices], ["RTOP", "X1/R1", "X2/R1", "C1"])
        self.assertEqual(devices[1][1][0], ("x1.kt0_0", "i(v.%sx1.vkt0_0)"))

    def test_problems_are_named(self):
        from klayout_tools.sim import device_power
        for analysis, cell, says in ((".op", "net", "no transient"), (".tran 1n 1u", "nett", "no subcircuit nett"),
                                     (".tran 1n 1u", "half", "does not instantiate half itself")):
            with self.assertRaisesRegex(ValueError, says):
                device_power.prepare(self.bench(analysis), cell, self.work)

    @unittest.skipUnless(HAVE_NGSPICE, "needs ngspice")
    def test_powers_known_by_hand(self):
        """1 kohm + 1 kohm on 2 V, half the time: 0.5 mW each. Charging 1 pF to 1 V and back through them, ten million
        times a second, adds C·V²·f = 10 uW in all: +15 uW in the upper one, -5 uW in the lower ones (tau 0.5 ns).
        Nothing is left in the capacitor."""
        from klayout_tools.sim import device_power
        for analysis in (".tran 0.1n 1u", ".control\ntran 0.1n 1u\n.endc"):
            r = device_power.run(self.bench(analysis), "net", os.path.join(self.work, "w"), 200e-9, 1e-6)
            power = r.power["xb.xdut"]
            for device, milliwatt in (("RTOP", 0.515), ("X1/R1", 0.2475), ("X2/R1", 0.2475), ("C1", 0.0)):
                self.assertAlmostEqual(power[device] * 1e3, milliwatt, delta=0.0015, msg=device)
            self.assertAlmostEqual(r.halves["xb.xdut"][0], r.halves["xb.xdut"][1], delta=2e-5)
        with self.assertRaisesRegex(ValueError, "not inside the simulation"):
            device_power.run(self.bench(analysis), "net", os.path.join(self.work, "w"), 0, 5e-6)


@unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
class TestLayout(unittest.TestCase):
    def load(self, name, pdk):
        from klayout_tools.power.__main__ import _linked
        return _linked(os.path.join(REPO, "designs", name, pdk, name + ".gds"))

    def test_arrays_and_copies(self):
        """A matched array gets the power of its devices; what the layout has not is said; densities use the box around
        the diffusion."""
        from klayout_tools.power.analysis import loss
        ly, top, sc, table = self.load("ota5t_cc", "sky130A")
        power = {"XM1": 1e-6, "XM2": 2e-6, "XM3": 3e-6, "XM4": 4e-6, "XM5": 5e-6, "XMX": 6e-6}
        spots, left = loss.on_layout(ly, top, sc, table, power)
        self.assertEqual({s.name: round(s.power * 1e6, 6) for s in spots}, {"XM3+XM4": 7, "XM5": 5, "XM1+XM2": 3})
        self.assertEqual(left, {"XMX": 6e-6})
        xm5 = next(s for s in spots if s.name == "XM5")
        self.assertAlmostEqual(xm5.box.height(), 2.0, places=3)                 # W 4 in two fingers
        self.assertAlmostEqual(xm5.density, 5e-6 / (xm5.box.area() * 1e-6))

    @unittest.skipUnless(HAVE_MAGIC and HAVE_NGSPICE, "needs sky130A and ngspice")
    def test_twophase(self):
        """Standard cells and output drivers. Each output drives 200 fF at 10 MHz: C·V²·f is 6.48 uW, half of it in each
        of the two transistors, and their own capacitance adds to it."""
        from klayout_tools.power.analysis import loss
        ly, top, sc, table = self.load("twophase", "sky130A")
        work = tempfile.mkdtemp(prefix="kt_loss_two_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        bench = os.path.join(REPO, "designs", "twophase", "sky130A", "tb_twophase.spice")
        r = loss.run(ly, top, sc, table, bench, work, 100e-9, 300e-9)
        self.assertEqual((r.instance, r.unplaced, len(r.spots)), ("x1", {}, 11))
        self.assertAlmostEqual(sum(s.power for s in r.spots), r.total, delta=1e-12)
        for s in r.spots[:4]:
            self.assertIn(s.name, ("XM1", "XM2", "XM3", "XM4"))
            self.assertGreater(s.power, 3.24e-6)
            self.assertLess(s.power, 3.24e-6 * 1.15)
        text = loss.report(r, most=4)
        self.assertIn("7 more,", text)
        self.assertNotIn("not settled", text)
        import klayout.rdb as rdb
        path = loss.to_rdb(r, os.path.join(work, "p.lyrdb"), top.name)
        found = rdb.ReportDatabase("")
        found.load(path)
        self.assertEqual(found.num_items(), 11)
        self.assertIn("in twophase", found.description)


if __name__ == "__main__":
    unittest.main()
