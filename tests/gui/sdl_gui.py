# KLayout macro (klayout -e -rm tests/gui/sdl_gui.py, under Xvfb) for tests/gui/test_sdl_gui.py:
# Tools > Schematic-driven layout is installed; on the routed 5T OTA "Check connectivity" is clean;
# after cutting a metal3 track it reports the open, draws flight lines and fills the marker database;
# a click routes one flight line, undo takes it back, a wire drawn by hand closes a cut, "Route all flight
# lines" closes every open.
# Writes $SDL_GUI_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import traceback
import time
from unittest.mock import patch

import pya

OUT = os.environ["SDL_GUI_OUT"]
GDS = os.environ["SDL_GUI_GDS"]
app = pya.Application.instance()
app.set_config("tip-window-hidden", "only-top-level-shown-by-default=3,editor-mode=4")
notes = {"steps": []}


def finish(code=0):
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(code)


def run():
    try:
        mw = app.main_window()
        menu = mw.menu()
        notes["menu"] = [mw.menu().action(i).title for i in menu.items("tools_menu.sdl")] \
            if menu.is_valid("tools_menu.sdl") else []
        from sdl import ui
        u = ui._instance
        notes["rtl_menu"] = [menu.action(item).title for item in menu.items(ui.RTL_MENU)]
        from sdl import sidebar
        panel = sidebar._instance
        notes["installed"] = u is not None
        mw.load_layout(GDS, 0)
        v = mw.current_view()
        cv = v.active_cellview()
        res = u.check()
        notes["clean"] = {"clean": res.clean, "summary": res.summary(), "markers": len(u.markers)}
        menu.action("tools_menu.layout_sidebar").trigger()
        assert panel.dock.isVisible()
        assert [panel.tabs.tabText(i) for i in range(3)] == ["Schematic", "Route", "Verify"]
        assert "ota5t.spice" in panel.header.text and "Up to date" in panel.header.text
        source = u.session.schematic(cv.layout(), GDS, cv.cell)
        with open(source, "a") as f:
            f.write("\n* sidebar freshness test\n")
        panel.refresh()
        assert "Schematic changed" in panel.header.text
        u.session.update(cv.layout(), cv.cell, path=GDS)
        panel.refresh()
        assert "Up to date" in panel.header.text and "Schematic changed" not in panel.header.text
        os.rename(source, source + ".moved")
        try:
            panel.refresh()
            assert "Source unavailable" in panel.header.text
        finally:
            os.rename(source + ".moved", source)
        panel.refresh()
        assert "Up to date" in panel.header.text
        panel.toggles[0][0].click()
        assert panel.toggles[0][0].isChecked()
        panel.toggle()
        assert u.live and u.last.clean
        baseline = u.last
        def settle():   # an edit is checked on the first quiet tick after it
            u._tick()
            u._tick()

        u._tick()
        assert u.last is baseline
        labels = cv.cell.shapes(cv.layout().find_layer(70, 5))
        port = next(shape for shape in labels.each() if shape.is_text())
        original = port.text
        port.text = pya.Text("not_a_schematic_port", original.trans)
        settle()
        assert u.last.terminals == baseline.terminals - 1
        port.text = original
        settle()
        assert u.last.clean and u.last.terminals == baseline.terminals
        # A distant annotation makes the cell physically large while keeping it sparse.
        annotations = cv.cell.shapes(cv.layout().layer(255, 42))
        far = annotations.insert(pya.DBox(3000, 0, 3001, 1))
        settle()
        assert u.last is not None and u.last.clean and u.paused_context is None
        child = cv.layout().create_cell("dense_annotation")
        child.shapes(cv.layout().layer(255, 42)).insert(pya.Box(0, 0, 1, 1))
        array = cv.cell.insert(pya.CellInstArray(child.cell_index(), pya.Trans(),
                                                pya.Vector(10, 0), pya.Vector(0, 10), 50, 50))
        u._tick()
        assert u.paused_context is not None and u.last is None
        panel.refresh()
        assert "Live connectivity paused" in panel.status.text
        array.delete()
        child.delete()
        far.delete()
        settle()
        # cut every metal3 shape of the top cell in half at its centre: tracks open
        ly = cv.layout()
        li = ly.find_layer(70, 20)
        shapes = cv.cell.shapes(li)
        cut = [s for s in shapes.each()]
        gaps = []
        for s in cut:
            b = s.dbox
            if b.width() > b.height():
                c = b.center().x
                gaps.append((c, b.center().y))
                shapes.insert(pya.DBox(b.left, b.bottom, c - 0.5, b.top))
                shapes.insert(pya.DBox(c + 0.5, b.bottom, b.right, b.top))
                shapes.erase(s)
        settle()
        res = u.last
        assert res.opens
        panel.toggle()
        panel.tabs.setCurrentIndex(1)
        assert panel.open_list.count == sum(len(lines) for lines in res.opens.values())
        before_zoom = v.box()
        panel.open_list.setCurrentRow(0)
        assert v.box() != before_zoom
        panel.toggle()
        v.zoom_box(before_zoom)
        notes["live_first_poll"] = True
        menu.action("tools_menu.sdl.sdl_live").trigger()
        rdbs = [v.rdb(i).description for i in range(v.num_rdbs())]
        notes["cut"] = {"clean": res.clean, "opens": sorted(res.opens), "markers": len(u.markers), "rdbs": rdbs}
        # click-and-route: a click on the middle of one flight line routes it (one undo step); undo brings the
        # open back; "Route all flight lines" routes the rest
        from route import ui as rui
        # every tool stays active once picked: KLayout calls drag_cancel on all plugins when the
        # mode changes, so a plugin that switches mode there makes Instance, Polygon, ... unusable
        notes["modes_bounced"] = {}
        for mode in ("polygon", "box", "text", "path", "instance", "partial", "move", "select"):
            v.switch_mode(mode)
            if v.mode_name() != mode:
                notes["modes_bounced"][mode] = v.mode_name()
        v.switch_mode(rui.TOOL)                     # the toolbar's Route mode
        notes["route_tool"] = rui._factory is not None and v.mode_name() == rui.TOOL
        notes["route_plugin"] = type(rui.plugin_of(v)).__name__
        net, lines = sorted(res.opens.items())[0]
        p, q = lines[0]
        n0 = sum(len(x) for x in res.opens.values())
        import pdk_rules
        plugin = rui.plugin_of(v)
        at = pya.DPoint((p.x + q.x) / 2, (p.y + q.y) / 2)
        plugin.mouse_moved_event(at, pya.ButtonState.ControlKey, True)
        assert plugin.ghost and plugin.markers
        shown = plugin.ghost[2]
        table = pdk_rules.get("sky130A")
        before = {n: pya.Region(cv.cell.shapes(ly.layer(*table.layer(n)))).merged()
                  for n in shown.shapes}
        plugin.mouse_click_event(at, pya.ButtonState.ControlKey | pya.ButtonState.LeftButton, True)
        assert plugin.ghost is None
        for n, reg in shown.shapes.items():
            after = pya.Region(cv.cell.shapes(ly.layer(*table.layer(n))))
            assert (after ^ (before[n] + reg)).is_empty()
        v.switch_mode("select")
        n1 = sum(len(x) for x in u.last.opens.values())
        v.object_selection = []
        menu.action("tools_menu.sdl.unroute_branch").trigger()
        assert v.mode_name() == rui.UNROUTE_TOOL
        unroute = rui.plugin_of(v, rui.UNROUTE_TOOL)
        assert sum(len(lines) for lines in u.last.opens.values()) == n1
        unroute.mouse_click_event(pya.DPoint(-100, -100), pya.ButtonState.LeftButton, True)
        assert sum(len(lines) for lines in u.last.opens.values()) == n1
        route_layers = {ly.find_layer(*table.layer(name)) for name in shown.shapes}
        visible = [node for node in v.each_layer() if node.visible and node.layer_index() in route_layers]
        assert visible
        v.transaction("Hide route layers")
        try:
            for node in visible:
                node.visible = False
        finally:
            v.commit()
        unroute.mouse_click_event(shown.landings[0], pya.ButtonState.LeftButton, True)
        assert sum(len(lines) for lines in u.last.opens.values()) == n1
        mw.cm_undo()
        assert any(node.visible and node.layer_index() in route_layers for node in v.each_layer())
        menu.action("tools_menu.sdl.unroute_branch").trigger()
        unroute.mouse_click_event(shown.landings[0], pya.ButtonState.LeftButton, True)
        assert sum(len(lines) for lines in u.last.opens.values()) == n0
        assert v.mode_name() == rui.UNROUTE_TOOL
        menu.action("edit_menu.cancel").trigger()
        assert v.mode_name() == "select"
        mw.cm_undo()
        assert sum(len(lines) for lines in u.check(show_browser=False).opens.values()) == n1
        for name, reg in shown.shapes.items():
            restored = pya.Region(cv.cell.shapes(ly.layer(*table.layer(name))))
            assert (restored ^ (before[name] + reg)).is_empty()
        mw.cm_undo()
        n2 = sum(len(x) for x in u.check(show_browser=False).opens.values())
        # the tool's keys are free in KLayout's own shortcut table
        bound = {}

        def walk(path):
            for it in menu.items(path):
                a = menu.action(it)
                if a.effective_shortcut():
                    bound[a.effective_shortcut()] = it
                if menu.is_menu(it):
                    walk(it)
        walk("")
        notes["key_clashes"] = {k: bound[k] for k in rui.KEYS_USED if k in bound}
        # wiring by hand with the plugin KLayout made for the Route mode: on one half of a cut track, move over the
        # gap (the wire follows), click the other half
        v.switch_mode(rui.TOOL)
        pl = rui.plugin_of(v)
        c, y = gaps[0]
        left, right = pya.DPoint(c - 0.8, y), pya.DPoint(c + 0.8, y)
        lines0 = sum(len(x) for x in u.check(show_browser=False).opens.values())
        waypoint = pya.DPoint(c, y)
        pl.mouse_click_event(left, pya.ButtonState.LeftButton, True)
        menu.action("tools_menu.sdl.maze_destination").trigger()
        pl.mouse_click_event(right, pya.ButtonState.LeftButton, True)
        pl.mouse_moved_event(waypoint, 0, True)
        draft = pl.destination_preview[1]
        assert draft.first and draft.continuation, draft.message
        pl.mouse_click_event(waypoint, pya.ButtonState.LeftButton, True)
        assert pl.destination[0] == right and len(pl.wiring.legs) == 1
        assert sum(len(lines) for lines in u.last.opens.values()) == lines0
        landing = pya.DPoint(right.x - 0.1, right.y)
        pl.mouse_moved_event(landing, 0, True)
        pl.mouse_click_event(landing, pya.ButtonState.LeftButton, True)
        assert pl.wiring is None and pl.destination is None and not pl.markers
        assert sum(len(lines) for lines in u.last.opens.values()) == lines0 - 1
        mw.cm_undo()
        assert sum(len(lines) for lines in u.check(show_browser=False).opens.values()) == lines0
        mw.cm_undo()
        v.switch_mode(rui.TOOL)
        pl.mouse_click_event(left, pya.ButtonState.LeftButton, True)
        started = pl.wiring is not None
        pl.mouse_moved_event(right, 0, True)
        shown = len(pl.markers)
        layer0 = pl.wiring.layer_name()
        pl.key_event(0x32, 0)                         # 2: down to met2 (a via at the start)
        layer1 = pl.wiring.layer_name()
        pl.key_event(0x33, 0)                         # 3: back up
        pl.mouse_moved_event(right, pya.ButtonState.ControlKey, True)
        assert pl.maze_cursor and pl.markers
        pl.mouse_click_event(right, pya.ButtonState.LeftButton | pya.ButtonState.ControlKey, True)
        lines1 = sum(len(x) for x in u.last.opens.values())
        done = pl.wiring is None
        # right click ends a wire and keeps the tool; Esc (KLayout's Edit > Cancel) ends one and returns to Select
        pl.mouse_click_event(left, pya.ButtonState.LeftButton, True)
        pl.mouse_click_event(left, pya.ButtonState.RightButton, True)
        right_click = [pl.wiring is None, v.mode_name() == rui.TOOL]
        pl.mouse_click_event(left, pya.ButtonState.LeftButton, True)
        began = pl.wiring is not None
        menu.action("edit_menu.cancel").trigger()
        notes["wire"] = {"started": started, "markers": shown, "layers": [layer0, layer1],
                         "done": done, "lines": [lines0, lines1], "right": right_click,
                         "esc": [began, pl.wiring is None, v.mode_name() != rui.TOOL]}
        panel.refresh()
        panel.route_all_button.click()
        with patch.object(panel, "_trigger", wraps=panel._trigger) as trigger:
            panel.ports_button.click()
            trigger.assert_called_once_with(rui.actions["route_ports"])
        notes["route"] = {"lines": [n0, n1, n2], "clicked": n0 - n1, "net": net,
                          "after_all": u.last.summary(), "clean": u.last.clean}
        # Move a small routed device with arrow nudging and a drag, then undo both.
        from route import Router, net_terminals
        from route.move_ui import TOOL as MOVE_TOOL
        from sdl import importer
        mw.create_layout(1)
        mv = mw.current_view()
        mcv = mv.active_cellview()
        mly = mcv.layout()
        mly.dbu = 0.001
        mt = mly.create_cell("move_top")
        mcv.cell = mt
        pad = mly.create_cell("contact")
        met = mly.layer(*table.layer("met1"))
        pad.shapes(met).insert(pya.DBox(0, 0, 0.5, 0.5))
        pad.shapes(mly.layer(*table.label["met1"])).insert(pya.DText("P", 0.25, 0.25))
        sc = {"instances": {}, "ports": []}
        for name, x in (("a", 0), ("b", 5000)):
            inst = mt.insert(pya.CellInstArray(pad.cell_index(), pya.Trans(x, 0)))
            inst.set_property(importer.PROP, importer.PREFIX + name)
            sc["instances"][name] = {"kind": "block", "terminals": {"P": "N"}}
        u.session._store(mly, mt.name, sc, None, "sky130A")
        a, b = net_terminals(mly, mt, sc, table)["N"]
        Router(mly, mt, table).route(a, b, "N", insert=True)
        def moved_y():
            return importer.instances_by_name(mt)["a"].cplx_trans.disp.y

        mv.zoom_box(pya.DBox(-1, -1, 7, 4))
        menu.action("tools_menu.sdl.move_routed").trigger()
        move = rui.plugin_of(mv, MOVE_TOOL)
        assert mv.mode_name() == MOVE_TOOL
        move.mouse_click_event(a.at, pya.ButtonState.LeftButton, True)
        mv.send_key_press_event(0x01000013, 0)
        assert moved_y() == 0 and move.markers
        mv.send_key_press_event(0x01000004, 0)
        assert moved_y() == 5 and u.last.clean
        mw.cm_undo()
        assert moved_y() == 0
        mv.switch_mode(MOVE_TOOL)
        end = pya.DPoint(a.at.x, a.at.y + 1.8)
        def pixel(point):
            pos = mv.viewport_trans() * point
            return pya.DPoint(pos.x, mv.viewport_height() - 1 - pos.y)

        mv.send_mouse_move_event(pixel(a.at), 0)
        mv.send_mouse_press_event(pixel(a.at), pya.ButtonState.LeftButton)
        mv.send_mouse_move_event(pixel(end), pya.ButtonState.LeftButton)
        move.preview()
        assert moved_y() == 0 and len(move.markers) > 1
        mv.send_mouse_release_event(pixel(end), pya.ButtonState.LeftButton)
        assert abs(moved_y() - 1800) <= 35 and u.last.clean, moved_y()
        mw.cm_undo()
        assert moved_y() == 0 and u.check(show_browser=False).clean
        # rooms: a two-channel inverter chain imported into a new layout; select x1's room, copy it onto x2
        import tempfile
        chain = os.path.join(tempfile.mkdtemp(prefix="sdl_gui_rooms_"), "chain.spice")
        with open(chain, "w") as f:
            f.write(".subckt top A Y VDD VSS\nx1 A M VDD VSS inv\nx2 M Y VDD VSS inv\n.ends\n"
                    ".subckt inv in out vdd vss\nXM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1\n"
                    "XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1\n.ends\n")
        mw.create_layout(1)
        v2 = mw.current_view()
        cv2 = v2.active_cellview()
        cell = cv2.layout().create_cell("top")
        cv2.cell = cell
        u.session.import_netlist(cv2.layout(), cell, chain, pdk="sky130A")
        from sdl import importer, rooms
        have = rooms.read(cv2.layout(), cell)
        panel.toggle()
        assert panel.tabs.currentIndex == 1 and panel.room_list.count == 2 and panel.open_list.count == 0
        panel.tabs.setCurrentIndex(0)
        panel.room_list.setCurrentRow(0)
        assert u._room_of_selection(v2, cv2) == "x1"
        panel.toggle()
        notes["sidebar"] = True
        room_action = menu.action("tools_menu.sdl.sdl_room_outlines")
        panel.toggles[2][0].click()
        assert room_action.is_checked()
        assert u.show_rooms and not u.live and len(u.room_markers) == 10
        initial = u.room_overlay[-1]
        device = importer.instances_by_name(cell)["x1/XM2"]
        transform = device.dcplx_trans
        v2.transaction("Move room member")
        device.dcplx_trans = pya.DCplxTrans(0, 10) * transform
        v2.commit()
        deadline = time.monotonic() + 3
        while u.room_overlay[-1] == initial and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.01)
        moved = u.room_overlay[-1]
        assert moved[0][2].contains(device.dbbox().p2) and moved[0][3] == "outside"
        assert moved[1] == initial[1]
        assert rooms.read(cv2.layout(), cell)["x1"]["box"] == have["x1"]["box"]
        device.dcplx_trans = transform
        u._tick()
        assert u.room_overlay[-1] == initial
        n_sel = u.select_room("x1")
        annotation = [obj.shape for obj in v2.each_object_selected() if not obj.is_cell_inst()]
        assert have["x1"]["shape"] in annotation and have["x1"]["text"] in annotation
        assert u._room_of_selection(v2, cv2) == "x1"
        insts = importer.instances_by_name(cell)
        insts["x1/XM2"].dcplx_trans = pya.DCplxTrans(0, 0.7) * insts["x1/XM2"].dcplx_trans    # x1's own arrangement
        reports, _ = u.copy_room("x1", ["x2"], False)
        have = rooms.read(cv2.layout(), cell)
        insts = importer.instances_by_name(cell)
        rel = lambda path, n: (insts[path + "/" + n].dbbox().left - have[path]["box"].left,     # noqa: E731
                               insts[path + "/" + n].dbbox().bottom - have[path]["box"].bottom)
        notes["rooms"] = {"rooms": sorted(have), "selected": n_sel, "placed": reports["x2"]["placed"],
                          "same": all(abs(a - b) < 1e-6 for n in ("XM1", "XM2")
                                      for a, b in zip(rel("x1", n), rel("x2", n)))}
        made = u.make_block("x1")
        u._tick()
        assert not u.room_markers
        room_action.trigger()
        panel.refresh()
        assert not panel.toggles[2][0].isChecked()
        assert not u.show_rooms and not u.room_markers
        notes["room_overlay"] = True
        notes["block"] = {"cell": made["cell"] if made else None, "replaced": made["replaced"] if made else [],
                          "instances": sorted([n, s["kind"]] for n, s in
                                              u.session.link(cv2.layout(), None, cell)["sidecar"]["instances"].items())}
        from live_verify import deck, ui as drc_ui
        drc = drc_ui._instance

        def wait_for_deck():
            deadline = time.monotonic() + 30
            while drc.proc is not None and time.monotonic() < deadline:
                pya.QApplication.processEvents()
                time.sleep(0.01)
            assert drc.proc is None and drc.job is None
            panel.refresh()

        panel.toggle()
        panel.tabs.setCurrentIndex(2)
        shapes = cell.shapes(cv2.layout().layer(68, 20))
        x = cell.dbbox().right + 3
        v2.transaction("Add a DRC spacing error")
        shapes.insert(pya.DBox(x, 0, x + 1, 1))
        shapes.insert(pya.DBox(x + 1.1, 0, x + 2, 1))
        v2.commit()
        panel.check_button.click()
        check_window = pya.DBox(x - 1, -1, x + 4, 2)
        v2.zoom_box(check_window)
        pya.QApplication.processEvents()
        panel.drc_button.click()
        wait_for_deck()
        all_rows = panel.entries["issues"]
        drc_rows = [row for row in all_rows if row[0].startswith(("Quick DRC", "PDK deck"))]
        connectivity_rows = [row for row in all_rows if row not in drc_rows]
        assert connectivity_rows
        assert any(title.startswith("Quick DRC") and "met1 space" in title for title, _ in drc_rows)
        for index, expected in ((1, connectivity_rows), (2, drc_rows)):
            panel.issue_filter.setCurrentIndex(index)
            assert panel.entries["issues"] == expected and panel.issue_list.count == len(expected)
            before_zoom = v2.box()
            panel.issue_list.setCurrentRow(0)
            assert v2.box() != before_zoom and v2.box().contains(expected[0][1].center())
        panel.issue_filter.setCurrentIndex(0)
        assert panel.entries["issues"] == all_rows

        key = drc._key(v2, cv2)
        original_markers = drc.known[key][1][:]
        assert original_markers
        worker = drc.workers["sky130A"]
        v2.zoom_box(check_window)
        with patch.object(worker, "failed", True):
            missing_executable = os.path.join(os.path.dirname(OUT), "missing-klayout")
            with patch.object(deck, "command", return_value=[missing_executable]):
                panel.drc_button.click()
                wait_for_deck()
            assert panel.status.text == "PDK deck failed to start"
            assert drc.known[key][1] == original_markers
            with patch.object(deck, "command", return_value=["/bin/true"]):
                panel.drc_button.click()
                wait_for_deck()
            assert panel.status.text == "PDK deck produced no report"
            panel.drc_button.click()
            assert panel.status.text == "PDK deck running in a fresh process"
            wait_for_deck()
        assert key not in drc.deck_notice and "results" in panel.status.text
        # Rechecking edited geometry preserves the old deck rows and the
        # selected violation through the quick-check and final refreshes.
        panel.issue_filter.setCurrentIndex(2)
        deck_row = next(row for row in panel.entries["issues"] if row[0].startswith("PDK deck"))
        panel.issue_list.setCurrentRow(panel.entries["issues"].index(deck_row))
        v2.transaction("Add another DRC spacing error")
        shapes.insert(pya.DBox(x + 5, 0, x + 6, 1))
        shapes.insert(pya.DBox(x + 6.1, 0, x + 7, 1))
        v2.commit()
        window = check_window + pya.DBox(x + 4, -1, x + 8, 2)
        before = panel.entries["issues"][:]
        viewport = v2.box()
        drc._check_fast(v2, cv2, window)
        panel.refresh()
        assert len(panel.entries["issues"]) > len(before)
        assert panel.entries["issues"][panel.issue_list.currentRow] == deck_row
        assert v2.box() == viewport
        drc.run(v2, cv2, window)
        panel.refresh()
        assert deck_row in panel.entries["issues"]
        wait_for_deck()
        assert panel.entries["issues"][panel.issue_list.currentRow] == deck_row
        assert v2.box() == viewport
        panel.toggle()
        from sdl import rtl, rtl_ui
        from pathlib import Path
        demo = Path(rtl.__file__).resolve().parents[2] / "designs/rtl_box/sky130A/rtl_box.sch"
        mw.create_layout(1)
        rv = mw.current_view()
        rcv = rv.active_cellview()
        rly = rcv.layout()
        rtop = rly.create_cell("rtl_top")
        rcv.cell = rtop
        u.session.import_netlist(rly, rtop, str(demo), pdk="sky130A")
        rsc = u.session.link(rly, cell=rtop)["sidecar"]
        box, inst, _ = rtl.room_instance(rly, rtop, rsc, "x1")
        if not panel.dock.isVisible():
            panel.toggle()
        panel.tabs.setCurrentIndex(0)
        panel.refresh()
        assert not panel.rtl_controls.isVisible()
        panel.room_list.setCurrentRow(0)
        assert panel.rtl_controls.isVisible()
        panel.rtl_buttons["sdl_rtl_resize"].click()
        assert rv.mode_name() == rtl_ui.RESIZE_MODE
        resize = rtl_ui.ResizeTool(u.rtl, rv)
        corner = pya.DPoint(box.left, box.bottom)
        target = pya.DPoint(box.left + 4, box.bottom + 3)
        assert resize.mouse_button_pressed_event(corner, pya.ButtonState.LeftButton, True)
        assert resize.mouse_moved_event(target, pya.ButtonState.LeftButton, True) and resize.marker
        assert resize.mouse_button_released_event(target, 0, True)
        edited, _, _ = rtl.room_instance(rly, rtop, rsc, "x1")
        assert edited.left == target.x and edited.bottom == target.y
        assert inst.dtrans.disp == pya.DVector(box.left, box.bottom)
        mw.cm_undo()
        assert rtl.room_instance(rly, rtop, rsc, "x1")[0] == box
        rv.switch_mode("select")
        assert hasattr(pya.QDialog, "exec_")
        with patch.object(pya.QDialog, "exec_", return_value=1):
            settings = u.rtl.settings_dialog("x1")
        assert settings and settings["clock"] == "clk" and settings["library"] == rtl.SCL
        u.rtl.status()
        assert u.rtl.panel.isVisible()
        u.rtl.panel.hide()
        assert hasattr(pya.InputDialog, "ask_string")
        with patch.object(pya.InputDialog, "ask_item", return_value="Bus or ordered group…"), \
                patch.object(pya.InputDialog, "ask_string", side_effect=["thermometer_in[14:0],clk", "3"]):
            u.rtl.place("x1")
        assert rv.mode_name() == rtl_ui.MODE and u.rtl.arm is not None
        tool = rtl_ui.PinTool(u.rtl, rv)
        point = pya.DPoint(box.left, box.bottom + 16.66)
        assert tool.mouse_moved_event(point, 0, True)
        assert len(tool.markers) == 16
        assert tool.mouse_click_event(point, pya.ButtonState.LeftButton, True)
        assert rv.mode_name() == "select" and len(rtl.planned_pins(rly, inst)) == 16
        assert u.select_room("x1") >= 3
        clk_pin = rtl.planned_pins(rly, inst)["clk"][1]
        with patch.object(pya.InputDialog, "ask_item", return_value="code[3] · Unplaced") as choose_pin:
            panel.rtl_buttons["sdl_rtl_preflight"].click()
            assert choose_pin.call_count == 1
        assert rv.mode_name() == rtl_ui.MODE and u.rtl.arm[4] == ["code[3]"]
        assert tool.mouse_click_event(pya.DPoint(box.left + 28.75, box.top), pya.ButtonState.LeftButton, True)
        taller = pya.DBox(box.left, box.bottom, box.right, box.top + 2)
        rv.transaction("Resize RTL preflight test")
        rtl.resize(rly, rtop, rsc, "x1", taller, table.grid)
        rv.commit()
        with patch.object(pya.InputDialog, "ask_item", return_value="code[3] · Off the edge"), \
                patch.object(rtl, "launch") as launch:
            assert u.rtl.harden("x1", settings) is None
            launch.assert_not_called()
        assert rv.mode_name() == rtl_ui.MODE and u.rtl.arm[4] == ["code[3]"]
        assert tool.mouse_click_event(pya.DPoint(box.left + 28.75, taller.top), pya.ButtonState.LeftButton, True)
        assert dict((name, status) for name, status, _ in
                    rtl.pin_preflight(rly, rtop, rsc, "x1", rtl.io_tracks()))["code[3]"] == "Ready"
        assert rtl.planned_pins(rly, inst)["clk"][1] == clk_pin
        for _ in range(3):
            mw.cm_undo()
        rv.transaction("Place RTL output bus")
        rtl.place_pins(rly, rtop, rsc, table, "x1", rtl.expand_ports("code[3:0]"),
                       pya.DPoint(box.left + 28.75, box.top), 4)
        rv.commit()
        rv.transaction("Resize RTL output bus edge")
        rtl.resize(rly, rtop, rsc, "x1", taller, table.grid)
        rv.commit()
        group = "Move pins to resized top edge (4)"
        assert u.select_room("x1") >= 3
        with patch.object(pya.InputDialog, "ask_item", side_effect=[group, "Cancel"]):
            menu.action(ui.RTL_MENU + ".sdl_rtl_preflight").trigger()
        tracks = rtl.io_tracks()
        assert len(rtl.edge_repairs(rly, rtop, rsc, "x1", tracks)["top"]) == 4
        assert u.select_room("x1") >= 3
        with patch.object(pya.InputDialog, "ask_item", side_effect=[group, "Apply"]):
            menu.action(ui.RTL_MENU + ".sdl_rtl_preflight").trigger()
        audit = rtl.pin_preflight(rly, rtop, rsc, "x1", tracks)
        assert all(status == "Ready" for _, status, _ in audit), audit
        assert rtl.planned_pins(rly, inst)["clk"][1] == clk_pin
        mw.cm_undo()
        assert len(rtl.edge_repairs(rly, rtop, rsc, "x1", tracks)["top"]) == 4
        mw.cm_undo()
        mw.cm_undo()
        mw.cm_undo()
        assert not rtl.planned_pins(rly, inst)
        notes["rtl_pin_tool"] = True
        if os.environ.get("SDL_GUI_RTL_HARDEN") or os.environ.get("SDL_GUI_RTL_ESTIMATE"):
            estimate = u.rtl._start("x1", settings, "estimate")
            assert estimate is not None
            deadline = time.monotonic() + 45
            while u.rtl.jobs and time.monotonic() < deadline:
                pya.QApplication.processEvents()
                time.sleep(0.05)
            assert not u.rtl.jobs and "mapped" in u.rtl.last and u.rtl.markers, (u.rtl.last, str(estimate))
            u.rtl.resize_room("x1")
            resize = rtl_ui.ResizeTool(u.rtl, rv)
            assert resize.mouse_button_pressed_event(corner, pya.ButtonState.LeftButton, True)
            assert resize.mouse_button_released_event(target, 0, True)
            u.rtl.poll()
            assert u.rtl.markers and "mapped" in u.rtl.last, u.rtl.last
            mw.cm_undo()
            rv.switch_mode("select")
            u.rtl.clear_preview()
        if os.environ.get("SDL_GUI_RTL_HARDEN"):
            for ports, at, pitch in [
                ("thermometer_in[14:0],clk", point, 3),
                ("code[3:0]", pya.DPoint(box.left + 28.75, box.top), 4),
            ]:
                rtl.place_pins(rly, rtop, rsc, table, "x1", rtl.expand_ports(ports), at, pitch)
            work = u.rtl.harden("x1", dict(clock="clk", period=20, input_delay=2, output_delay=2,
                                          extra={"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]}))
            assert work is not None
            deadline = time.monotonic() + 210
            while u.rtl.jobs and time.monotonic() < deadline:
                pya.QApplication.processEvents()
                time.sleep(0.05)
            assert not u.rtl.jobs and rsc["instances"]["x1"]["kind"] == "block", (u.rtl.last, str(work))
            assert "Routing, DRC and LVS passed" in u.rtl.last
            notes["rtl_harden"] = u.rtl.last
        if os.environ.get("SDL_GUI_SHOT"):            # optional: a picture of the flight lines
            v.zoom_fit()
            v.save_image(os.environ["SDL_GUI_SHOT"], 1200, 800)
        bandgap = demo.parents[2] / "bandgap/sky130A/bandgap.gds"
        mw.load_layout(str(bandgap), 1)
        bv = mw.current_view()
        bcv = bv.active_cellview()
        panel.refresh()
        expected = ["XCC", "xbandgap_core", "xota5t"]
        assert [path for _, path in panel.entries["rooms"]] == expected
        for path in expected:
            panel.room_list.setCurrentRow(expected.index(path))
            [selected] = bv.object_selection
            assert importer.instance_name(selected.inst()) == path
        bcv.cell = bcv.layout().cell("ota5t")
        panel.refresh()
        assert [path for _, path in panel.entries["rooms"]] == ["XM1", "XM2", "XM3", "XM4", "XM5"]

        mw.create_layout(1)
        fresh = mw.current_view().active_cellview()
        fresh.cell = fresh.layout().create_cell("bandgap")
        with patch.object(pya.FileDialog, "ask_open_file_name", return_value=str(bandgap.with_suffix(".sch"))), \
                patch.object(pya.MessageBox, "info"):
            panel.import_button.click()
        panel.refresh()
        assert "bandgap.sch" in panel.header.text
        assert [path for _, path in panel.entries["rooms"]] == expected
        notes["bandgap_sidebar"] = True

        ccview = mw.create_layout("sky130A", 1)
        ccview.cell = ccview.layout().create_cell("CC_PLACEMENT")
        cc_layout_view = mw.current_view()
        cc_layout_view.zoom_box(pya.DBox(-10, -10, 10, 10))
        from klayout_centroid import ui as centroid_ui
        menu.action(centroid_ui.MENU).trigger()
        [array] = list(ccview.cell.each_inst())
        assert array.cell.is_pcell_variant() and array.cell.child_instances() == 24
        assert array.pcell_parameters_by_name()["unit"].startswith("sky130_magic/")
        [selected] = cc_layout_view.object_selection
        assert selected.inst() == array
        mismatch = "area=1 avt=3 abeta=1"
        array.change_pcell_parameter("variation", mismatch)
        assert array.pcell_parameters_by_name()["variation"] == mismatch
        assert array.cell.child_instances() == 24
        notes["cc_array_placement"] = True
        finish(0)
    except Exception:
        notes["error"] = traceback.format_exc()
        finish(1)


t = pya.QTimer(app.main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
