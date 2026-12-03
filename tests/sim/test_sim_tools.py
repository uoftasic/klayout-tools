"""The helpers behind SIM-2's datasheets (tools/sim): the gate-level netlist writer, the reduced rcx datasheet and the port reordering.
No simulator needed.

    python3 -m unittest tests.sim.test_sim_tools
"""

import importlib.util
import os
import unittest

from tests.power._util import REPO


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, "tools", "sim", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


YOSYS = """
module t(a, y);
  wire _0_;
  // a comment
  sky130_fd_sc_hd__inv_1 _1_ (
    .A(a),
    .Y(_0_)
  );
  sky130_fd_sc_hd__buf_1 _2_ (
    .A(_0_),
    .X(y)
  );
  assign q = y;
endmodule
"""


class TestVerilogGates(unittest.TestCase):
    def test_expand(self):
        vg = _tool("verilog_gates")
        self.assertEqual(vg.expand("clk,d[2:0],VPWR"), ["clk", "d[2]", "d[1]", "d[0]", "VPWR"])
        self.assertEqual(vg.expand("c[0:1]"), ["c[0]", "c[1]"])

    def test_subckt(self):
        vg = _tool("verilog_gates")
        cells, aliases = vg.parse(YOSYS)
        self.assertEqual([c[0] for c in cells], ["sky130_fd_sc_hd__inv_1", "sky130_fd_sc_hd__buf_1"])
        self.assertEqual(aliases, {"q": "y"})
        pins = {"sky130_fd_sc_hd__inv_1": ["A", "VGND", "VNB", "VPB", "VPWR", "Y"],
                "sky130_fd_sc_hd__buf_1": ["A", "VGND", "VNB", "VPB", "VPWR", "X"]}
        text = vg.to_spice("t", ["a", "y", "VPWR", "VGND"], cells, aliases, pins)
        self.assertIn(".subckt t a y VPWR VGND", text)
        self.assertIn("X_1_ a VGND VGND VPWR VPWR _0_ sky130_fd_sc_hd__inv_1", text)
        self.assertIn("X_2_ _0_ VGND VGND VPWR VPWR y sky130_fd_sc_hd__buf_1", text)
        with self.assertRaises(ValueError):
            vg.to_spice("t", [], cells, aliases, {})

    def test_assigned_ports(self):
        # a port driven through ``assign`` is the net the cells drive; two ports assigned together are tied
        vg = _tool("verilog_gates")
        cells, aliases = vg.parse(YOSYS.replace("assign q = y;", "assign z = _0_;\n  assign w = a;"))
        pins = {"sky130_fd_sc_hd__inv_1": ["A", "VGND", "VNB", "VPB", "VPWR", "Y"],
                "sky130_fd_sc_hd__buf_1": ["A", "VGND", "VNB", "VPB", "VPWR", "X"]}
        text = vg.to_spice("t", ["a", "y", "z", "w", "VPWR", "VGND"], cells, aliases, pins)
        self.assertIn("X_1_ a VGND VGND VPWR VPWR z sky130_fd_sc_hd__inv_1", text)
        self.assertIn("X_2_ z VGND VGND VPWR VPWR y sky130_fd_sc_hd__buf_1", text)
        self.assertRegex(text, r"\nVtie\d+ w a 0\n")


class TestSubcktOrder(unittest.TestCase):
    def test_reorder(self):
        so = _tool("subckt_order")
        text = "* x\n.subckt top CLK B[1]\n+ B[0] AIN VSS\nX0 a b c d inv\n.ends\n.subckt other A\n.ends\n"
        out = so.reorder(text, "top", ["AIN", "CLK", "B[1]", "B[0]", "VSS"])
        self.assertIn(".subckt top AIN CLK B[1] B[0] VSS\nX0 a b c d inv\n", out)
        self.assertIn(".subckt other A\n", out)
        with self.assertRaises(ValueError):
            so.reorder(text, "top", ["AIN"])
        with self.assertRaises(ValueError):
            so.reorder(text, "nope", [])


class TestReducedDatasheet(unittest.TestCase):
    def test_reduced(self):
        red = _tool("cace_reduced")
        sheet = {"parameters": {"p": {"conditions": {
            "corner": {"enumerate": ["ss", "tt", "ff"]},
            "vdd": {"minimum": 1.62, "typical": 1.8, "maximum": 1.98},
            "temperature": {"minimum": -40, "typical": 27, "maximum": 125},
            "iterations": {"minimum": 1, "maximum": 20, "step": "linear", "stepsize": 1}}}}}
        cond = red.reduced(sheet)["parameters"]["p"]["conditions"]
        self.assertEqual(cond["corner"]["enumerate"], ["tt"])
        self.assertEqual(cond["vdd"], {"minimum": 1.62, "typical": 1.8, "maximum": 1.98})      # the supplies stay
        self.assertEqual(cond["temperature"], {"typical": 27})
        self.assertEqual(cond["iterations"]["maximum"], 5)


if __name__ == "__main__":
    unittest.main()
