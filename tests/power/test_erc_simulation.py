"""SOA over a simulation's waveforms (roadmap PWR-5): the ngspice raw reader, a cell's nets in the testbench's names,
and the ERC's check of every device at every time point. The last class simulates (ngspice and sky130A).

    python3 -m unittest tests.power.test_erc_simulation
"""

import os
import shutil
import struct
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC

HAVE_NGSPICE = shutil.which("ngspice") is not None
CHAIN = """.subckt inv A Y VP VN
XMP Y A MID VP sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
XMQ MID VN VP VP sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
XMN Y A VN VN sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1
.ends
.subckt chain IN OUT VDD VSS
X1 IN n1 VDD VSS inv
X2 n1 OUT VDD VSS inv m=2
.ends
"""
BENCH = """* the chain inside a board
.lib %s tt
.include chain.spice
.subckt board a b vcc
Xdut a b vcc 0 chain
.ends
VCC vcc 0 %g
VI in 0 PULSE(0 %g 1n 0.1n 0.1n 5n 10n)
Xb in out vcc board
CL out 0 50f
.control
%s
op
write tb.raw
set appendwrite
dc VI 0 %g 0.1
write tb.raw
tran 10p 20n
write tb.raw
meas tran worst max v(out)
ac dec 2 1k 1meg
write tb.raw
.endc
.end
"""


def write_raw(path, name, vectors, scale="time", ascii_values=False):
    """A real raw file of one analysis, as ngspice writes it. ``vectors``: [(name, [values])], the scale first."""
    points = len(vectors[0][1])
    head = "Title: * t\nDate: today\nPlotname: %s\nFlags: real\nNo. Variables: %d\nNo. Points: %d\nVariables:\n" % (
        name, len(vectors), points)
    head += "".join("\t%d\t%s\t%s\n" % (k, n, "time" if n == scale else "voltage") for k, (n, _) in enumerate(vectors))
    with open(path, "wb") as f:
        if ascii_values:
            body = "".join(" %d%s\n" % (p, "".join("\t%.15e\n" % v[p] for _, v in vectors)) for p in range(points))
            f.write((head + "Values:\n" + body).encode())
        else:
            f.write((head + "Binary:\n").encode())
            for p in range(points):
                f.write(struct.pack("<%dd" % len(vectors), *(v[p] for _, v in vectors)))


@unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
class TestWaves(unittest.TestCase):
    NET = """.subckt sw G VIN SW GND
XM1 SW MID VIN VIN sky130_fd_pr__pfet_01v8 W=1 L=0.15
XM2 MID G GND GND sky130_fd_pr__nfet_01v8 W=1 L=0.15
XM3 SW G GND GND nfet_03v3 W=1 L=0.3
.ends
"""
    WAVES = [("time", [0, 1e-9, 2e-9, 3e-9, 4e-9]), ("v(g)", [0, 0, 1.8, 1.8, 1.8]), ("v(vin)", [1.8] * 5),
             ("v(node)", [0, 0, -0.9, -0.9, 0]), ("v(x1.mid)", [1.8, 1.8, 1.8, 0, 0])]

    def setUp(self):
        from klayout_tools.schematic import netlist
        self.work = tempfile.mkdtemp(prefix="kt_soa_")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.circuit = netlist.read(self.NET, "sw")
        self.raw = os.path.join(self.work, "tb.raw")

    def bench(self, name="tb.spice"):
        with open(os.path.join(self.work, name), "w") as f:
            f.write("* t\n%s\nX1 g vin node 0 sw\n.control\ntran 1n 4n\nwrite tb.raw\n.endc\n.end\n" % self.NET)

    def checks(self):
        from klayout_tools.power import erc
        found, covered = erc.wave_checks(self.circuit, self.raw)
        return [m for c, m, _ in found if c == "SOA (simulation)"], covered

    def test_ports_through_the_testbench(self):
        """The switch node is the testbench's ``node``; it swings below ground and only |Vds| and |Vgd| go over."""
        for ascii_values in (False, True):
            write_raw(self.raw, "Transient Analysis", self.WAVES, ascii_values=ascii_values)
            self.bench()
            found, covered = self.checks()
            over = "XM1 (pfet_01v8): |%s| reaches 2.7 V at 2 ns, over its 1.95 V, for %d ns of 4 ns (%s; x1 of tb.raw)"
            self.assertEqual(found, [over % ("Vds", 2, "SW -0.9 V, VIN 1.8 V"),
                                     over % ("Vgd", 1, "MID 1.8 V, SW -0.9 V")])
            self.assertEqual(covered, {"XM1", "XM2"})           # XM3 has no rating

    def test_without_a_testbench(self):
        """The instance is found by its inner nets, the ports by their names; what is missing is said."""
        write_raw(self.raw, "Transient Analysis", self.WAVES)
        found, covered = self.checks()
        self.assertEqual(found, ["tb.raw has no voltage for these nets, their devices are not fully checked: SW"])
        self.assertEqual(covered, {"XM2"})
        write_raw(self.raw, "Transient Analysis", self.WAVES[:2])
        self.assertIn("no instance of sw", self.checks()[0][0])

    def test_two_testbenches_are_not_guessed_between(self):
        from klayout_tools.sim import raw
        write_raw(self.raw, "Transient Analysis", self.WAVES)
        self.bench()
        self.assertEqual(raw.bench_of(self.raw), os.path.join(self.work, "tb.spice"))
        self.bench("other.spice")
        self.assertIsNone(raw.bench_of(self.raw))

    def test_simulated_devices_need_no_worst_case(self):
        from klayout_tools.power import erc
        from klayout_tools.schematic import constraints
        c = constraints.from_dict({"net_classes": {"s": {"nets": ["VIN"], "voltage": 3.3}}})
        for done, left in (((), {"XM1", "XM2"}), ({"XM1"}, {"XM2"})):
            found = erc.netlist_checks(self.circuit, c, done)
            self.assertEqual({m.split()[0] for k, m, _ in found if k == "SOA (worst case)"}, left)

    def test_bad_files(self):
        from klayout_tools.sim import raw
        write_raw(self.raw, "Transient Analysis", self.WAVES)
        with open(self.raw, "rb") as f:
            data = f.read()
        for cut, says in ((data[:-8], "cut short"), (b"hello\n", "not an ngspice raw"), (b"", "not an ngspice raw")):
            with open(self.raw, "wb") as f:
                f.write(cut)
            with self.assertRaisesRegex(ValueError, says):
                raw.read(self.raw)


@unittest.skipUnless(HAVE_MAGIC and HAVE_NGSPICE, "needs klayout, sky130A and ngspice")
class TestSimulated(unittest.TestCase):
    def test_hierarchy(self):
        """Two inverters inside a chain inside a board: within the ratings at 1.8 V and over them at 2.5 V, with
        the peak ngspice measures; an operating point, a sweep and an AC analysis in the same file."""
        from klayout_tools.power import erc
        from klayout_tools.schematic import netlist
        from klayout_tools.sim import raw
        models = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "ngspice",
                              "sky130.lib.spice")
        work = tempfile.mkdtemp(prefix="kt_soa_sim_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        circuit = netlist.read(CHAIN, "chain")
        with open(os.path.join(work, "chain.spice"), "w") as f:
            f.write(CHAIN)
        path = os.path.join(work, "tb.raw")
        for volts, options in ((1.8, ""), (2.5, "set filetype=ascii")):
            if os.path.exists(path):
                os.remove(path)
            with open(os.path.join(work, "tb.spice"), "w") as f:
                f.write(BENCH % (models, volts, volts, options, volts))
            p = subprocess.run(["ngspice", "-b", "tb.spice"], cwd=work, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(path), (p.stdout + p.stderr)[-2000:])
            self.assertEqual([(x.name, x.scale) for x in raw.read(path)],
                             [("Operating Point", ""), ("DC transfer characteristic", "v-sweep"),
                              ("Transient Analysis", "time")])
            found, covered = erc.wave_checks(circuit, path)
            self.assertEqual(covered, {d.name for d in circuit.devices})
            if volts == 1.8:
                self.assertEqual(found, [])
                continue
            worst = float(next(line for line in p.stdout.splitlines() if line.startswith("worst ")).split()[2])
            message = next(m for _, m, _ in found if m.startswith("X2/XMN (nfet_01v8): |Vds|"))
            self.assertIn("reaches %.3g V at" % worst, message)
            self.assertIn("xb.xdut of tb.raw", message)


if __name__ == "__main__":
    unittest.main()
