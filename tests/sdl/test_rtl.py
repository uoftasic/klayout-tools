"""SDL RTL instance import, pin editing and safe hardening acceptance."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tests.power._util import REPO, needs_klayout


@needs_klayout
@unittest.skipUnless(shutil.which("yosys"), "RTL ports require Yosys")
class TestRtl(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        import pdk_rules
        from sdl import importer, rooms, rtl, session, terminals

        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.db, self.rtl, self.importer = db, rtl, importer
        self.rooms, self.session_type, self.terminals = rooms, session.Session, terminals.terminals
        self.table = pdk_rules.get("sky130A")
        self.layout = db.Layout()
        self.layout.dbu = 0.001
        self.top = self.layout.create_cell("analog")
        self.settings = dict(clock="clk", period=20, input_delay=2, output_delay=3)
        self.tracks = {("met3", "Y"): (0.34, 0.68), ("met2", "X"): (0.23, 0.46)}
        self.rtl_source = self.work / "demo.v"
        self.rtl_source.write_text(
            "module demo(input clk, input [1:0] a, output reg q); always @(posedge clk) q <= ^a; endmodule\n")
        self.netlist = self.work / "top.spice"
        self.netlist.write_text(
            ".subckt top\nx1 CLK A1 A0 Q demo verilog=demo.v rtl_ports=clk,a[1:0],q\n.ends\n")

    def build(self, source=None):
        session = self.session_type()
        path = str(self.work / "analog.gds")
        report = session.import_netlist(self.layout, self.top, str(source or self.netlist), path, pdk="sky130A")
        return session, session.link(self.layout, path, self.top)["sidecar"], report

    def place(self, sidecar, names, x, y, pitch=1):
        return self.rtl.place_pins(self.layout, self.top, sidecar, self.table,
                                   "x1", names, self.db.DPoint(x, y), pitch, self.tracks)

    def place_all(self, sidecar):
        die = self.rooms.read(self.layout, self.top)["x1"]["box"]
        self.place(sidecar, ["clk", "a[1]", "a[0]"], die.left, die.bottom + 15)
        self.place(sidecar, ["q"], die.left + 20, die.top)

    def test_geometry_and_link_survive_gds(self):
        session, sc, report = self.build()
        self.assertEqual(report["unmapped"], [])
        self.assertEqual(sc["instances"]["x1"]["terminals"], {"clk": "CLK", "a[1]": "A1", "a[0]": "A0", "q": "Q"})
        self.place_all(sc)
        before = self.terminals(self.layout, self.top, sc, self.table)
        self.assertEqual(len(before), 4)
        path = str(self.work / "analog.gds")
        self.layout.write(path)
        session.save(self.layout, path)
        restored = self.db.Layout()
        restored.read(path)
        top = restored.cell("analog")
        sc = self.session_type().link(restored, path, top)["sidecar"]
        inst = self.importer.instances_by_name(top)["x1"]
        self.assertEqual(len(self.rtl.planned_pins(restored, inst)), 4)
        self.assertEqual(self.rtl.planned_pins(restored, inst)["q"][2].property(self.rtl.PIN_EDGE_PROPERTY), "top")
        self.assertEqual({t.name: t.at for t in self.terminals(restored, top, sc, self.table)},
                         {t.name: t.at for t in before})

    def test_bad_pin_match_fails_before_import(self):
        self.netlist.write_text(self.netlist.read_text().replace("a[1:0]", "v[1:0]"))
        with self.assertRaisesRegex(ValueError, "rtl_ports differs"):
            self.build()
        self.assertEqual(self.top.child_instances(), 0)

    def test_resize_left_and_bottom_before_placing_pins(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        edited = self.db.DBox(box.left + 1, box.bottom + 5, box.right, box.top)
        self.rtl.resize(self.layout, self.top, sc, "x1", edited, self.table.grid)
        self.place_all(sc)
        _, _, _, die, pins = self.rtl._snapshot(self.layout, self.top, sc, "x1")
        self.assertAlmostEqual(die.width(), box.width() - 1)
        clk = next(pin for pin in pins if pin.name == "clk")
        self.assertAlmostEqual(clk.box.left, 0)
        self.assertNotAlmostEqual(inst.dtrans.disp.x, edited.left)

    def test_pin_preflight_after_resize(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        preflight = lambda: {n: s for n, s, _ in
                             self.rtl.pin_preflight(self.layout, self.top, sc, "x1", self.tracks)}
        self.assertEqual(set(preflight().values()), {"Unplaced"})
        self.place_all(sc)
        ready = self.rtl.planned_pins(self.layout, inst)["clk"][1]
        edited = self.db.DBox(box.left, box.bottom, box.right, box.top + 2)
        self.rtl.resize(self.layout, self.top, sc, "x1", edited, self.table.grid)
        self.assertEqual({n: s for n, s in preflight().items() if s != "Ready"}, {"q": "Off the edge"})
        self.place(sc, ["q"], box.left + 20, edited.top)
        self.assertEqual(set(preflight().values()), {"Ready"})
        self.assertEqual(self.rtl.planned_pins(self.layout, inst)["clk"][1], ready)
        shifted = self.db.DBox(edited.left, edited.bottom + 0.01, edited.right, edited.top)
        self.rtl.resize(self.layout, self.top, sc, "x1", shifted, self.table.grid)
        self.assertEqual(preflight(), {"clk": "Off the track grid", "a[0]": "Off the track grid",
                                       "a[1]": "Off the track grid", "q": "Ready"})

    def test_move_resized_edge_preserves_order_spacing_and_other_pins(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["clk"], box.left, box.bottom + 15)
        names = ["q", "a[1]", "a[0]"]
        self.place(sc, names, box.left + 20, box.top, pitch=2)
        before = self.rtl.planned_pins(self.layout, inst)
        # Simulate a pin placed by older SDL before side metadata was available.
        before["a[1]"][2].delete_property(self.rtl.PIN_EDGE_PROPERTY)
        wider = self.db.DBox(box.left - 0.01, box.bottom, box.right, box.top + 2)
        self.rtl.resize(self.layout, self.top, sc, "x1", wider, self.table.grid)
        preview = self.rtl.preview_edge_repair(self.layout, self.top, sc, self.table, "x1", "top", self.tracks)
        self.assertEqual([n for n, _, _ in preview], names)
        self.assertEqual(self.rtl.planned_pins(self.layout, inst)["q"][1], before["q"][1])
        shift = preview[0][2].center().x - (before["q"][1].center().x + inst.dtrans.disp.x)
        for name, _, rect in preview:
            expected = before[name][1].center().x + inst.dtrans.disp.x + shift
            self.assertAlmostEqual(rect.center().x, expected)
            self.assertAlmostEqual(rect.top, wider.top)
        self.rtl.move_edge_pins(self.layout, self.top, sc, self.table, "x1", "top", self.tracks, preview)
        rows = {name: status for name, status, _ in self.rtl.pin_preflight(self.layout, self.top, sc, "x1", self.tracks)}
        self.assertTrue(all(rows[name] == "Ready" for name in names))
        self.assertEqual(self.rtl.planned_pins(self.layout, inst)["clk"][1], before["clk"][1])

    def test_edge_repair_refuses_pins_that_no_longer_fit(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place_all(sc)
        before = self.rtl.planned_pins(self.layout, inst)["q"][1]
        smaller = self.db.DBox(box.left, box.bottom, box.left + 15, box.top + 1)
        self.rtl.resize(self.layout, self.top, sc, "x1", smaller, self.table.grid)
        with self.assertRaisesRegex(ValueError, "off the edge"):
            self.rtl.preview_edge_repair(self.layout, self.top, sc, self.table, "x1", "top", self.tracks)
        self.assertEqual(self.rtl.planned_pins(self.layout, inst)["q"][1], before)

    def test_edge_repair_checks_clearance_to_a_stationary_pin(self):
        _, sc, _ = self.build()
        box, _, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["q"], box.left + 20, box.top)
        self.place(sc, ["a[0]"], box.left + 20, box.bottom)
        smaller = self.db.DBox(box.left, box.bottom, box.right, box.bottom + 0.75)
        self.rtl.resize(self.layout, self.top, sc, "x1", smaller, self.table.grid)
        with self.assertRaisesRegex(ValueError, "q is too close"):
            self.rtl.preview_edge_repair(self.layout, self.top, sc, self.table, "x1", "top", self.tracks)

    def test_template_free_estimate_and_sizing_configs(self):
        _, sc, _ = self.build()
        box, _, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        _, absolute = self.rtl.prepare_estimate(box, spec, self.work, self.settings)
        _, relative = self.rtl.prepare_estimate(box, spec, self.work, self.settings, target=45)
        absolute = json.loads(absolute.read_text())
        relative = json.loads(relative.read_text())
        self.assertEqual(absolute["DIE_AREA"], [0, 0, 77, 75])
        self.assertEqual(relative["FP_CORE_UTIL"], 45)
        self.assertNotIn("FP_DEF_TEMPLATE", relative)
        self.assertNotIn("DIE_AREA", relative)

    def test_size_candidate_moves_top_pins_without_editing_layout(self):
        _, sc, _ = self.build()
        self.place_all(sc)
        _, _, initial, die, pins = self.rtl._snapshot(self.layout, self.top, sc, "x1")
        smaller, adjusted = self.rtl.candidate_outline(die, pins, 0.9, self.table.grid)
        q = next(pin for pin in adjusted if pin.name == "q")
        self.assertAlmostEqual(q.box.top, smaller.top)
        self.assertEqual(self.rtl._snapshot(self.layout, self.top, sc, "x1")[2], initial)

    def test_placeholder_pin_can_route_to_an_analog_landing(self):
        import route

        session, sc, _ = self.build()
        self.place_all(sc)
        sc["ports"].append("A1")
        pin = next(t for t in self.terminals(self.layout, self.top, sc, self.table) if t.name == "a[1]")
        landing = self.db.DBox(pin.box.left - 5, pin.box.bottom, pin.box.left - 3, pin.box.top)
        self.top.shapes(self.layout.layer(*self.table.layer(pin.layer))).insert(landing)
        at = landing.center()
        self.top.shapes(self.layout.layer(*self.table.label[pin.layer])).insert(self.db.DText("A1", at.x, at.y))
        self.assertIn("A1", session.check(self.layout, self.top).opens)
        routes, failed = route.route_opens(self.layout, self.top, sc, self.table, nets=["A1"])
        self.assertEqual(failed, [])
        self.assertEqual(len(routes), 1)
        self.assertNotIn("A1", session.check(self.layout, self.top).opens)

    def test_eco_keeps_unchanged_pins(self):
        session, sc, _ = self.build()
        self.place_all(sc)
        inst = self.importer.instances_by_name(self.top)["x1"]
        original = self.rtl.planned_pins(self.layout, inst)["q"][1]
        self.rtl_source.write_text(self.rtl_source.read_text().replace("q);", "r);").replace("q <=", "r <="))
        self.netlist.write_text(self.netlist.read_text().replace(",q\n", ",r\n"))
        report = session.update(self.layout, self.top, str(self.netlist))
        self.assertEqual(report["rtl_ports_changed"], {"x1": (["r"], ["q"], [])})
        planned = self.rtl.planned_pins(self.layout, inst)
        self.assertIn("a[0]", planned)
        self.assertNotIn("q", planned)
        self.assertTrue(original.area() > 0)

    def test_acceptance_checks_geometry_before_replacement(self):
        _, sc, _ = self.build()
        self.place_all(sc)
        work, _, signature = self.rtl.prepare_run(self.layout, self.top, sc, self.table, "x1", self.work, self.settings)
        inst, _, _, die, pins = self.rtl._snapshot(self.layout, self.top, sc, "x1")
        final = work / "runs" / "harden" / "final"
        gds = final / "gds" / "demo.gds"
        gds.parent.mkdir(parents=True)
        metrics = dict.fromkeys(["route__drc_errors", "magic__drc_error__count", "klayout__drc_error__count",
                                 "design__lvs_error__count", "design__power_grid_violation__count"], 0)
        (final / "metrics.json").write_text(json.dumps(metrics))
        macro = self.db.Layout()
        macro.dbu = 0.001
        core = macro.create_cell("demo")
        boundary = macro.layer(*self.rtl.BOUNDARY)
        core.shapes(boundary).insert(die.enlarged(1, 0))
        macro.write(str(gds))
        accept = lambda: self.rtl.accept_run(self.layout, self.top, sc, self.table, "x1", work, signature)
        with self.assertRaisesRegex(ValueError, "boundary differs"):
            accept()
        self.assertEqual(inst.cell.child_instances(), 0)
        core.shapes(boundary).clear()
        core.shapes(boundary).insert(die)
        for pin in pins:
            core.shapes(macro.layer(*self.table.pin[pin.layer])).insert(pin.box)
            core.shapes(macro.layer(*self.table.layer(pin.layer))).insert(pin.box)
            at = pin.box.center()
            core.shapes(macro.layer(*self.table.label[pin.layer])).insert(self.db.DText(pin.name, at.x, at.y))
        for x, name in enumerate(self.rtl.SUPPLIES, 5):
            core.shapes(macro.layer(*self.table.layer("met4"))).insert(self.db.DBox(x, 5, x + 0.4, 10))
            core.shapes(macro.layer(*self.table.label["met4"])).insert(self.db.DText(name, x + 0.2, 7))
        macro.write(str(gds))
        self.assertEqual(accept(), metrics)
        first = next(inst.cell.each_inst()).cell_index
        self.assertEqual(sc["instances"]["x1"]["kind"], "block")
        self.assertEqual(sc["instances"]["x1"]["rtl"]["settings"], self.settings)
        self.assertEqual(len(self.terminals(self.layout, self.top, sc, self.table)), 6)
        accept()
        self.assertFalse(self.layout.is_valid_cell_index(first))
        self.assertEqual(inst.cell.child_instances(), 1)
        room = self.rooms.read(self.layout, self.top)["x1"]["box"]
        self.place(sc, ["q"], room.left + 30, room.top)
        with self.assertRaisesRegex(ValueError, "changed during hardening"):
            accept()

    @unittest.skipUnless(shutil.which("xschem"), "xschem not installed")
    def test_named_xschem_pins(self):
        from sdl import xschem
        if not Path(xschem.xschemrc("sky130A")).is_file():
            self.skipTest("needs sky130A xschemrc")
        schematic = Path(REPO) / "designs/rtl_box/sky130A/rtl_box.sch"
        _, sc, _ = self.build(schematic)
        spec = sc["instances"]["x1"]
        self.assertEqual(spec["terminals"]["thermometer_in[14]"], "IN[14]")
        self.assertEqual(spec["terminals"]["code[0]"], "OUT[0]")
        _, netlist_sidecar, _ = self.build(schematic.with_suffix(".spice"))
        self.assertEqual(netlist_sidecar["instances"]["x1"], spec)
