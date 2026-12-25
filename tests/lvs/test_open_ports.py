"""A port the layout does not connect is not an LVS match (``verify.lvs.open_ports``): KLayout's comparison passes it.

    python3 -m unittest tests.lvs.test_open_ports
"""

import os
import tempfile
import unittest

import klayout.db as db

from klayout_tools.verify import lvs as lv
from klayout_tools.verify import signoff
from klayout_tools.verify.pex import SUBSTRATE


def _netlist(layout_ports, schematic_only=(), names=("A", "B")):
    """(LayoutVsSchematic) of a resistor between A and B: the layout's circuit has ``layout_ports`` as pins, the
    schematic's A, B and, on no device, ``schematic_only``. ``names``: what the layout calls A and B."""
    ly = db.Layout()
    ly.create_cell("TOP")
    lvs = db.LayoutVsSchematic(db.RecursiveShapeIterator(ly, ly.cell("TOP"), []))
    lvs.extract_netlist()

    def fill(netlist, ports, extra=(), ends=("A", "B")):
        cls = db.DeviceClassResistor()
        cls.name = "RES"
        netlist.add(cls)
        circuit = netlist.circuit_by_name("TOP")
        if circuit is None:
            circuit = db.Circuit()
            circuit.name = "TOP"
            netlist.add(circuit)
            circuit = netlist.circuit_by_name("TOP")
        dev = circuit.create_device(cls, "R1")
        dev.set_parameter("R", 10)
        for t, name in enumerate(ends):
            net = circuit.create_net(name if name in ports else "")
            dev.connect_terminal(t, net)
            if name in ports:
                circuit.connect_pin(circuit.create_pin(name), net)
        for name in extra:
            circuit.connect_pin(circuit.create_pin(name), circuit.create_net(name))

    fill(lvs.netlist(), layout_ports, ends=names)
    ref = db.Netlist()
    fill(ref, ("A", "B"), schematic_only)
    lvs.reference = ref
    lvs.compare(db.NetlistComparer())
    return lvs


class TestOpenPorts(unittest.TestCase):
    def read(self, lvs):
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "r.lvsdb")
            lvs.write(path)
            return signoff.klayout_lvs_read(path, "TOP")

    def test_all_there(self):
        matched, circuits, lvs = self.read(_netlist(("A", "B")))
        self.assertTrue(matched, circuits)
        self.assertEqual(lv.mismatches(lvs, "TOP"), [])

    def test_a_port_only_in_the_schematic(self):
        matched, circuits, lvs = self.read(_netlist(("A",)))
        self.assertEqual(list(circuits.values()), ["Match"])            # what KLayout says
        self.assertFalse(matched)
        self.assertEqual(lv.open_ports(lvs, "TOP"), [("B", "")])
        self.assertEqual([m.text() for m in lv.mismatches(lvs, "TOP")],
                         ["pin B only in the schematic: the port is not connected or not labelled"])

    def test_a_port_under_another_name(self):
        matched, circuits, lvs = self.read(_netlist(("A", "X$1.G"), names=("A", "X$1.G")))
        self.assertEqual(list(circuits.values()), ["Match"])
        self.assertFalse(matched)
        self.assertEqual(lv.open_ports(lvs, "TOP"), [("B", "X$1.G")])
        self.assertEqual([m.text() for m in lv.mismatches(lvs, "TOP")],
                         ["pin X$1.G (schematic B): the port is not connected or not labelled"])

    def test_names_that_do_agree(self):
        for name in ("b", "VSUB,B", SUBSTRATE["sky130A"]):
            matched, _, lvs = self.read(_netlist(("A", name), names=("A", name)))
            self.assertTrue(matched, (name, lv.open_ports(lvs, "TOP")))

    def test_a_port_the_schematic_leaves_open(self):
        matched, circuits, lvs = self.read(_netlist(("A", "B"), ("NC",)))
        self.assertTrue(matched, circuits)


if __name__ == "__main__":
    unittest.main()
