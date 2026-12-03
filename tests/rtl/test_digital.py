"""Check the RTL block export without a PDK install or LibreLane."""

import json
from pathlib import Path
import tempfile
import unittest

from tests.power._util import REPO, needs_klayout


@needs_klayout
class TestDigital(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.rtl import digital
        from klayout_tools.schematic import rooms

        self.db = db
        self.digital = digital
        self.technology = pdk_rules.get("sky130A")
        self.layout = db.Layout()
        self.layout.dbu = 0.001
        self.top = self.layout.create_cell("analog")
        self.box = db.DBox(-10.0, 20.0, 30.0, 60.0)
        rooms._draw(self.layout, self.top, "x1", "thermometer", self.box)
        self.clock = digital.Pin("clk", "met3", db.DBox(-10.0, 21.0, -9.0, 21.3), "INPUT")
        self.output = digital.Pin("code[2]", "met2", db.DBox(10.0, 59.0, 10.2, 60.0), "OUTPUT")
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name) / "block"

    def export(self, box, pins, pnr_sdc=None, signoff_sdc=None, port_timing="", **extra):
        return self.digital.write_inputs(
            self.directory, "thermometer", box, pins, [Path(REPO) / "designs/rtl_box/sky130A/thermometer.v"],
            grid=self.technology.grid, clock="clk", period=20, input_delay=2, output_delay=3,
            vdd="VPWR", gnd="VGND", extra=extra, pnr_sdc=pnr_sdc, signoff_sdc=signoff_sdc, port_timing=port_timing,
        )

    def test_export_room_after_gds_round_trip(self):
        for pin in [self.clock, self.output]:
            self.top.shapes(self.layout.layer(*self.technology.pin[pin.layer])).insert(pin.box)
            center = pin.box.center()
            label = self.db.DText(pin.name, self.db.DTrans(center.x, center.y))
            self.top.shapes(self.layout.layer(*self.technology.label[pin.layer])).insert(label)
        gds = self.directory.with_suffix(".gds")
        self.layout.write(str(gds))
        restored = self.db.Layout()
        restored.read(str(gds))
        from klayout_tools.core import overlay_store, overlays
        self.assertIsNone(restored.find_layer(*overlays.ROOM))          # PLT-5: the room is not in the GDS
        overlay_store.load(restored, overlay_store.dump(self.layout))   # it comes back from the sidecar
        box, pins = self.digital.room_geometry(restored, restored.top_cell(), self.technology, "x1",
                                               {"clk": "INPUT", "code[2]": "OUTPUT"})
        config = json.loads(self.export(box, pins, RT_MAX_LAYER="met4").read_text())
        self.assertEqual(config["DIE_AREA"], [0, 0, 40, 40])
        self.assertEqual(config["FP_DEF_TEMPLATE"], "dir::thermometer.def")
        self.assertEqual(config["FP_TEMPLATE_MATCH_MODE"], "strict")
        self.assertEqual(config["RT_MAX_LAYER"], "met4")
        template = (self.directory / "thermometer.def").read_text()
        self.assertIn("DIEAREA ( 0 0 ) ( 40000 40000 )", template)
        self.assertIn("+ LAYER met3 ( 0 0 ) ( 1000 300 )\n    + FIXED ( 0 1000 ) N", template)
        self.assertIn("+ LAYER met2 ( 0 0 ) ( 200 1000 )\n    + FIXED ( 20000 39000 ) N", template)
        sdc = (self.directory / "constraints.sdc").read_text()
        self.assertIn("create_clock -name block_clock -period 20 [get_ports {clk}]", sdc)
        self.assertIn("set_output_delay -clock [get_clocks block_clock] 3 [get_ports {code[2]}]", sdc)
        self.assertNotIn("set_input_delay", sdc)

    def test_edge_supply_pins_keep_strict_matching(self):
        """RTL-1: drawn supply pins go into the template as USE SIGNAL with FP_TEMPLATE_COPY_POWER_PINS, so
        LibreLane's strict matching passes (upstream finding 36) and places them where they are drawn."""
        vpwr = self.digital.Pin("VPWR", "met4", self.db.DBox(0.0, 20.0, 1.6, 23.0), "INOUT", "POWER")
        vgnd = self.digital.Pin("VGND", "met4", self.db.DBox(4.0, 20.0, 5.6, 23.0), "INOUT", "GROUND")
        config = json.loads(self.export(self.box, [self.clock, self.output, vpwr, vgnd]).read_text())
        self.assertEqual(config["FP_TEMPLATE_MATCH_MODE"], "strict")
        self.assertTrue(config["FP_TEMPLATE_COPY_POWER_PINS"])
        template = (self.directory / "thermometer.def").read_text()
        self.assertIn("- VPWR + NET VPWR + DIRECTION INOUT + USE SIGNAL", template)
        self.assertIn("- VGND + NET VGND + DIRECTION INOUT + USE SIGNAL", template)
        self.assertNotIn("USE POWER", template)

    def test_port_timing_overrides_and_expert_sdc(self):
        """RTL-3: min/max delays, load and slew, per-port and per-bus overrides, expert SDC files."""
        d = self.digital
        pins = {n: d.Pin(n, "", self.db.DBox(), direction) for n, direction in
                [("clk", "INPUT"), ("a[1]", "INPUT"), ("a[0]", "INPUT"), ("q[1]", "OUTPUT"), ("q[0]", "OUTPUT")]}
        sdc = d._constraints(pins, "clk", d._number(10), "1:2", 3, load=0.01, slew=0.1,
                             port_timing="q[1] output_delay=0.5 load=0.05  # the slow pad\na slew=0.3\nclk slew=0.05")
        lines = sdc.splitlines()
        self.assertIn("set_input_delay -clock [get_clocks block_clock] -min 1 [get_ports {a[0]}]", lines)
        self.assertIn("set_input_delay -clock [get_clocks block_clock] -max 2 [get_ports {a[0]}]", lines)
        self.assertIn("set_output_delay -clock [get_clocks block_clock] 0.5 [get_ports {q[1]}]", lines)
        self.assertIn("set_output_delay -clock [get_clocks block_clock] 3 [get_ports {q[0]}]", lines)
        self.assertIn("set_load 0.05 [get_ports {q[1]}]", lines)
        self.assertIn("set_load 0.01 [get_ports {q[0]}]", lines)
        self.assertIn("set_input_transition 0.3 [get_ports {a[1]}]", lines)
        self.assertIn("set_input_transition 0.05 [get_ports {clk}]", lines)
        self.assertNotIn("[get_ports {clk}]", " ".join(l for l in lines if "delay" in l))
        self.assertIn("-min 0 [get_ports {q[0]}]",
                      d._constraints(pins, "clk", d._number(10), 1, 3, port_timing="q[1:0] output_delay=0:3"))
        for bad, message in [("a load=1", "load does not apply"), ("clk input_delay=1", "clock clk takes no"),
                             ("z slew=1", "no port matches z"), ("a[3:0] slew=1", "no port matches"),
                             ("a slew", "key=value"), ("q output_delay=3:1", "exceeds max")]:
            with self.assertRaisesRegex(ValueError, message):
                d._constraints(pins, "clk", d._number(10), 1, 3, port_timing=bad)
        expert = self.directory.parent / "expert.sdc"
        expert.write_text("create_clock -name c -period 5 [get_ports {clk}]\n")
        config = json.loads(self.export(self.box, [self.clock, self.output], pnr_sdc=str(expert),
                                        port_timing="code output_delay=1:4").read_text())
        self.assertEqual(config["PNR_SDC_FILE"], "dir::pnr.sdc")
        self.assertEqual(config["SIGNOFF_SDC_FILE"], "dir::constraints.sdc")
        self.assertEqual((self.directory / "pnr.sdc").read_text(), expert.read_text())
        self.assertIn("-max 4 [get_ports {code[2]}]", (self.directory / "constraints.sdc").read_text())
        expert.write_text("set_load 1 [all_outputs]\n")
        with self.assertRaisesRegex(ValueError, "must create the clock on clk"):
            self.export(self.box, [self.clock, self.output], signoff_sdc=str(expert))

    def test_invalid_geometry_is_rejected_before_writing(self):
        for coordinates, message in [
            ((-10, 21.001, -9, 22), "off the manufacturing grid"),
            ((-11, 21, -9, 22), "outside the box"),
            ((-9, 21, -8, 22), "must touch the box edge"),
            ((-10, 21.3, -9, 22), r"pins .* touch"),
        ]:
            with self.subTest(coordinates=coordinates), self.assertRaisesRegex(ValueError, message):
                pin = self.digital.Pin("other", "met3", self.db.DBox(*coordinates), "INPUT")
                self.export(self.box, [self.clock, pin])
            self.assertFalse(self.directory.exists())

    def test_missing_room_pin_fails(self):
        with self.assertRaisesRegex(ValueError, "no labelled pin for clk"):
            self.digital.room_geometry(self.layout, self.top, self.technology, "x1", {"clk": "INPUT"})

    def test_initial_utilization_uses_synthesis_and_floorplan_metrics(self):
        synthesis = self.directory.with_name("synthesis.json")
        floorplan = self.directory.with_name("floorplan.json")
        synthesis.write_text(json.dumps({"metrics": {"design__instance__area": 40}}))
        floorplan.write_text(json.dumps({"metrics": {"design__instance__area": 100, "design__core__area": 200}}))
        self.assertAlmostEqual(float(self.digital.initial_utilization(synthesis, floorplan)), 0.2)
