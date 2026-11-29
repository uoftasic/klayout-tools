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
        import pdk_rules
        from sdl import digital, rooms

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

    def export(self, box, pins, **extra):
        return self.digital.write_inputs(
            self.directory, "thermometer", box, pins, [Path(REPO) / "designs/rtl_box/sky130A/thermometer.v"],
            grid=self.technology.grid, clock="clk", period=20, input_delay=2, output_delay=3,
            vdd="VPWR", gnd="VGND", extra=extra,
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
