"""SDL RTL instance import, pin editing and safe hardening acceptance."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.power._util import REPO, needs_klayout

from klayout_tools.core import props


@needs_klayout
@unittest.skipUnless(shutil.which("yosys"), "RTL ports require Yosys")
class TestRtl(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.rtl import blocks as rtl
        from klayout_tools.schematic import importer, rooms, session, terminals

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
            ".subckt top\nx1 CLK A1 A0 Q VDDD VSSD demo verilog=demo.v rtl_ports=clk,a[1:0],q,VPWR,VGND\n.ends\n")

    def build(self, source=None):
        session = self.session_type()
        path = str(self.work / "analog.gds")
        report = session.import_netlist(self.layout, self.top, str(source or self.netlist), path, pdk="sky130A")
        return session, session.link(self.layout, path, self.top)["sidecar"], report


    def test_supply_pins_required(self):
        """RTL-1: the supplies are explicit pins on the RTL symbol; a symbol without them is refused."""
        self.netlist.write_text(".subckt top\nx1 CLK A1 A0 Q demo verilog=demo.v rtl_ports=clk,a[1:0],q\n.ends\n")
        with self.assertRaisesRegex(ValueError, "add the supply pins VPWR and VGND"):
            self.build()

    def test_shared_supply_is_reported(self):
        """RTL-1: a digital supply that also feeds an analog device is reported (a shared ground is not)."""
        from klayout_tools.schematic.session import report_text
        rtl_spec = {"rtl": {}, "terminals": {"clk": "CLK", "VPWR": "VDD", "VGND": "VSS"}}
        want = {"x1": rtl_spec, "XM1": {"terminals": {"D": "Q", "S": "VDD"}}, "XM2": {"terminals": {"S": "VSS"}}}
        self.assertEqual(self.rtl.shared_supplies(want), {"x1": ["XM1"]})
        self.assertIn("RTL supply shared with analog devices", report_text({"rtl_supply_shared": {"x1": ["XM1"]}}))
        want["x1"] = dict(rtl_spec, terminals=dict(rtl_spec["terminals"], VPWR="VDDD"))
        self.assertEqual(self.rtl.shared_supplies(want), {})
    def place(self, sidecar, names, x, y, pitch=1):
        return self.rtl.place_pins(self.layout, self.top, sidecar, self.table,
                                   "x1", names, self.db.DPoint(x, y), pitch, self.tracks)

    def place_all(self, sidecar):
        die = self.rooms.read(self.layout, self.top)["x1"]["box"]
        self.place(sidecar, ["clk", "a[1]", "a[0]"], die.left, die.bottom + 15)
        self.place(sidecar, ["q"], die.left + 20, die.top)

    def test_place_pins_uses_selected_library_tracks(self):
        _, sc, _ = self.build()
        box, inst, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        library = "sky130_fd_sc_hs"
        spec["rtl"]["settings"] = {"library": library}
        with patch.object(self.rtl, "io_tracks", return_value=self.tracks) as tracks:
            self.rtl.place_pins(self.layout, self.top, sc, self.table, "x1", ["clk"],
                                self.db.DPoint(box.left, box.bottom + 15))
        tracks.assert_called_once_with(library)
        self.assertIn("clk", self.rtl.planned_pins(self.layout, inst))

    def test_libraries_check_corner_views_and_keep_uninstalled_candidates(self):
        pdk = self.work / "sky130A"
        library = "sky130_fd_sc_hdll"
        base = pdk / "libs.tech/librelane"
        base.mkdir(parents=True)
        (base / "config.tcl").write_text('    $::env(PDK_ROOT)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/'
                                        '$::env(STD_CELL_LIBRARY)__tt_025C_1v80.lib.gz\\\n')
        reference = pdk / "libs.ref" / library
        (reference / "lib").mkdir(parents=True)
        (reference / "lib" / f"{library}__tt_025C_1v80.lib").touch()
        with patch.object(self.rtl, "pdk_root", return_value=self.work):
            missing = self.rtl.libraries()
            self.assertTrue(set(self.rtl.SKY130_LIBRARIES) <= missing.keys())
            self.assertIn(f"{library}__tt_025C_1v80.lib.gz", missing[library])
            self.assertIn(f"{library}__min.tlef", missing[library])
            (reference / "lib" / f"{library}__tt_025C_1v80.lib.gz").touch()
            self.assertNotIn(f"{library}__tt_025C_1v80.lib.gz", self.rtl.libraries()[library])

    def test_keepout_flags_analog_inside_the_box(self):
        """RTL-5: analog metal inside an RTL box is flagged on live DRC, except on a planned pin."""
        from klayout_tools.rtl import edge
        from klayout_tools.verify import engine
        _, sc, _ = self.build()
        self.place_all(sc)
        box = self.rooms.read(self.layout, self.top)["x1"]["box"]
        self.assertEqual(edge.keepout(self.layout, self.top, "sky130A"), [])
        met2 = self.layout.layer(*self.table.layer("met2"))
        pin = self.rtl.planned_pins(self.layout, next(i for i in self.top.each_inst()
                                                      if i.property(props.RTL_INSTANCE) == "sdl:rtl"))["q"]
        self.assertEqual(pin[0], "met2")
        anchor = next(i for i in self.top.each_inst() if i.property(props.RTL_INSTANCE) == "sdl:rtl")
        on_pin = anchor.dcplx_trans * pin[1]
        self.top.shapes(met2).insert(on_pin)                          # a wire landing on the pin is fine
        self.assertEqual(edge.keepout(self.layout, self.top, "sky130A"), [])
        self.top.shapes(met2).insert(self.db.DBox(on_pin.left, on_pin.bottom - 3, on_pin.right, on_pin.top))
        self.assertEqual(edge.keepout(self.layout, self.top, "sky130A"), [], "a wire into the pin is a connection")
        intruder = self.db.DBox(box.left - 2, box.center().y, box.left + 5, box.center().y + 0.5)
        self.top.shapes(met2).insert(intruder)
        hits = edge.keepout(self.layout, self.top, "sky130A")
        self.assertEqual([r for r, _ in hits], ["RTL box keep-out: met2"])
        self.assertEqual(hits[0][1].bbox(), self.db.DBox(box.left, box.center().y, box.left + 5, box.center().y + 0.5))
        window = self.db.DBox(box.left - 10, box.center().y - 10, box.left + 10, box.center().y + 10)
        engine.EXTRA_CHECKS.append(edge.live_check)
        self.addCleanup(engine.EXTRA_CHECKS.remove, edge.live_check)
        res = engine.check_area(self.layout, self.top, window, "sky130A", tiers=(0,))
        self.assertIn("RTL box keep-out: met2", [r for r, _ in res[0]])

    def test_keepout_flags_wire_left_at_a_moved_pin(self):
        """A wire touching the hardened block's own routing but none of its pins (the pin moved) is flagged."""
        from klayout_tools.rtl import edge
        _, sc, _ = self.build()
        self.place_all(sc)
        anchor = next(i for i in self.top.each_inst() if i.property(props.RTL_INSTANCE) == "sdl:rtl")
        box = self.rooms.read(self.layout, self.top)["x1"]["box"]
        hardened = self.layout.create_cell("demo_hardened")
        anchor.cell.insert(self.db.DCellInstArray(hardened.cell_index(), self.db.DTrans()))
        met2 = self.layout.layer(*self.table.layer("met2"))
        local = self.db.DBox(10, 10, 10.3, 20)                      # the block's own routing, in anchor coordinates
        hardened.shapes(met2).insert(local)
        stub = anchor.dcplx_trans * local
        self.top.shapes(met2).insert(self.db.DBox(stub.left, stub.top - 2, stub.right, stub.top + 1))
        hits = edge.keepout(self.layout, self.top, "sky130A")
        self.assertEqual([r for r, _ in hits], ["RTL box keep-out: met2"])
        self.assertIn("1 piece of layout inside x1", edge.left_behind(self.layout, self.top, "sky130A", "x1"))
        self.assertEqual(edge.left_behind(self.layout, self.top, "sky130A", "nope"), "")
        self.assertTrue(box.contains(hits[0][1].bbox().center()))
        pin_marker = self.layout.layer(*self.table.pin["met2"])   # a port marker alone, no drawn metal
        self.top.shapes(pin_marker).insert(self.db.DBox(stub.left + 3, stub.top - 2, stub.right + 3, stub.top + 1))
        hardened.shapes(met2).insert(local.moved(3, 0))
        self.assertEqual(len(edge.keepout(self.layout, self.top, "sky130A")), 2)

    def test_geometry_and_link_survive_gds(self):
        session, sc, report = self.build()
        self.assertEqual(report["unmapped"], [])
        self.assertEqual(sc["instances"]["x1"]["terminals"], {"clk": "CLK", "a[1]": "A1", "a[0]": "A0", "q": "Q",
                                                             "VPWR": "VDDD", "VGND": "VSSD"})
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
        self.assertEqual(self.rtl.planned_pins(restored, inst)["q"][2].property(props.RTL_PIN_EDGE), "top")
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

    def test_flip_pin_group(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        names = ["a[0]", "a[1]"]
        self.place(sc, names, box.left, box.bottom + 15, pitch=3)
        self.place(sc, ["clk"], box.right, box.bottom + 15)
        self.place(sc, ["q"], box.left + 12, box.top)
        def rects():
            return {n: r for n, (_, r, _) in self.rtl.planned_pins(self.layout, inst).items()}

        def flip(group):
            return self.rtl.flip_pins(self.layout, self.top, sc, self.table, "x1", group, self.tracks)

        before = rects()
        with self.assertRaisesRegex(ValueError, "same room edge"):
            flip(["a[0]", "q"])
        with self.assertRaisesRegex(ValueError, "too close"):
            flip(names)
        self.assertEqual(before, rects())
        self.place(sc, ["clk"], box.right, box.bottom + 20)
        before = rects()
        self.assertEqual(flip(names), "right")
        after = rects()
        for name in names:
            self.assertAlmostEqual(after[name].right + inst.dtrans.disp.x, box.right)
            self.assertEqual(after[name].center().y, before[name].center().y)
        self.assertEqual(after["q"], before["q"])
        self.assertEqual(after["clk"], before["clk"])
        self.assertEqual(flip(names), "left")
        self.assertEqual(rects(), before)

    def test_move_resized_edge_preserves_order_spacing_and_other_pins(self):
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["clk"], box.left, box.bottom + 15)
        names = ["q", "a[1]", "a[0]"]
        self.place(sc, names, box.left + 20, box.top, pitch=2)
        before = self.rtl.planned_pins(self.layout, inst)
        # Simulate a pin placed by older SDL before side metadata was available.
        before["a[1]"][2].delete_property(props.RTL_PIN_EDGE)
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

    def test_edge_repair_after_a_library_change(self):
        # another cell library: the same edge, a track grid of another pitch. One step puts every pin of the edge
        # on the new grid, in order and on distinct tracks (placing them one at a time depended on the order)
        _, sc, _ = self.build()
        box, inst, _ = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place(sc, ["clk"], box.left, box.bottom + 15)
        names = ["q", "a[1]", "a[0]"]
        self.place(sc, names, box.left + 20, box.top, pitch=1)
        clk = self.rtl.planned_pins(self.layout, inst)["clk"][1]
        hd = {("met3", "Y"): (0.34, 0.68), ("met2", "X"): (0.17, 0.34)}
        rows = {n: st for n, st, _ in self.rtl.pin_preflight(self.layout, self.top, sc, "x1", hd)}
        self.assertTrue(any(rows[n] == "Off the track grid" for n in names), rows)
        self.assertEqual(list(self.rtl.edge_repairs(self.layout, self.top, sc, "x1", hd)), ["top"])
        preview = self.rtl.preview_edge_repair(self.layout, self.top, sc, self.table, "x1", "top", hd)
        self.assertEqual([n for n, _, _ in preview], names)                 # left to right, as placed
        xs = [rect.center().x for _, _, rect in preview]
        self.assertEqual(xs, sorted(xs))
        self.assertTrue(all(b - a > 0.33 for a, b in zip(xs, xs[1:])), xs)
        self.rtl.move_edge_pins(self.layout, self.top, sc, self.table, "x1", "top", hd, preview)
        rows = {n: st for n, st, _ in self.rtl.pin_preflight(self.layout, self.top, sc, "x1", hd)}
        self.assertTrue(all(rows[n] == "Ready" for n in names), rows)
        self.assertEqual(self.rtl.planned_pins(self.layout, inst)["clk"][1], clk)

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
        _, gf180 = self.rtl.prepare_estimate(box, spec, self.work, self.settings, pdk="gf180mcuD")
        absolute = json.loads(absolute.read_text())
        relative = json.loads(relative.read_text())
        gf180 = json.loads(gf180.read_text())
        self.assertEqual(absolute["DIE_AREA"], [0, 0, 77, 75])
        self.assertEqual((absolute["VDD_NETS"], absolute["GND_NETS"]), (["VPWR"], ["VGND"]))
        self.assertEqual((gf180["VDD_NETS"], gf180["GND_NETS"]), (["VDD"], ["VSS"]))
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
        from klayout_tools import route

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
        self.netlist.write_text(self.netlist.read_text().replace(",q,", ",r,"))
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

    def test_accepted_block_is_its_own_file(self):
        """With a saved layout, the accepted block is kept in <layout>.blocks/<module>.gds and placed as a
        library cell; the link stores the block and the run relative to the layout."""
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
        core.shapes(macro.layer(*self.rtl.BOUNDARY)).insert(die)
        for pin in pins:
            core.shapes(macro.layer(*self.table.pin[pin.layer])).insert(pin.box)
            core.shapes(macro.layer(*self.table.layer(pin.layer))).insert(pin.box)
            at = pin.box.center()
            core.shapes(macro.layer(*self.table.label[pin.layer])).insert(self.db.DText(pin.name, at.x, at.y))
        for x, name in enumerate(self.rtl.SUPPLIES, 5):
            core.shapes(macro.layer(*self.table.layer("met4"))).insert(self.db.DBox(x, 5, x + 0.4, 10))
            core.shapes(macro.layer(*self.table.label["met4"])).insert(self.db.DText(name, x + 0.2, 7))
        macro.write(str(gds))
        layout_path = self.work / "analog.gds"
        self.rtl.accept_run(self.layout, self.top, sc, self.table, "x1", work, signature, str(layout_path))
        rtl = sc["instances"]["x1"]["rtl"]
        self.assertEqual(rtl["block"], "analog.blocks/demo.gds")
        self.assertTrue((self.work / "analog.blocks" / "demo.gds").is_file())
        self.assertFalse(Path(rtl["run"]).is_absolute())
        self.assertEqual(self.rtl.resolve(str(layout_path), rtl["run"]), work.resolve())
        [block] = list(inst.cell.each_inst())
        self.assertTrue(block.cell.is_proxy() and block.cell.library().name().startswith("kt_rtl_demo_"))
        self.assertEqual(block.cell.name, "demo")
        self.assertEqual(len(self.terminals(self.layout, self.top, sc, self.table)), 6)
        # saved, the GDS carries the block's shapes: readable without the library
        self.layout.write(str(layout_path))
        again = self.db.Layout()
        again.read(str(layout_path))
        self.assertFalse(again.cell("demo").dbbox().empty())
        # registering from the link binds the cell to the block file's library
        self.assertEqual(self.rtl.register_blocks({"analog": sc}, str(layout_path), again),
                         [block.cell.library().name()])

    @unittest.skipUnless(shutil.which("xschem"), "xschem not installed")
    def test_named_xschem_pins(self):
        from klayout_tools.schematic import xschem
        if not Path(xschem.xschemrc("sky130A")).is_file():
            self.skipTest("needs sky130A xschemrc")
        schematic = Path(REPO) / "designs/rtl_box/sky130A/rtl_box.sch"
        _, sc, _ = self.build(schematic)
        spec = sc["instances"]["x1"]
        self.assertEqual(spec["terminals"]["thermometer_in[14]"], "IN[14]")
        self.assertEqual(spec["terminals"]["code[0]"], "OUT[0]")
        _, netlist_sidecar, _ = self.build(schematic.with_suffix(".spice"))
        self.assertEqual(netlist_sidecar["instances"]["x1"], spec)
