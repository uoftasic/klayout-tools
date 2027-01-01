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
from contextlib import contextmanager
from unittest.mock import Mock, patch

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
        # PLT-2: one top-level klayout-tools menu, built from the action IDs (workbench.menu)
        def items(path):
            return [[menu.action(i).title, items(i)] if menu.is_menu(i) else menu.action(i).title
                    for i in menu.items(path) if menu.action(i).visible]

        notes["menu"] = items("klayout_tools") if menu.is_valid("klayout_tools") else []
        notes["old_menus"] = [p for p in ("tools_menu.sdl", "tools_menu.live_verify", "tools_menu.layout_sidebar",
                                          "tools_menu.insert_cc_array", "klayout_tools.generators") if menu.is_valid(p)]
        # only the Route tool has a toolbar button of ours
        from klayout_tools.route import ui as rui_modes, move_ui, drag_ui
        from klayout_tools.rtl import ui as rtl_modes
        ours = {rui_modes.TOOL: "Route", rui_modes.UNROUTE_TOOL: "Unroute", move_ui.TOOL: "Move Routed",
                drag_ui.TOOL: "Drag Segment",
                rtl_modes.MODE: "RTL Pins", rtl_modes.RESIZE_MODE: "Resize RTL Room"}
        notes["toolbar"] = sorted(ours[m] for m in ours if menu.is_valid("@toolbar." + m)
                                  and menu.action("@toolbar." + m).visible)
        from klayout_tools.schematic import ui
        u = ui._instance
        from klayout_tools.workbench import sidebar
        from klayout_tools.core import actions
        panel = sidebar._instance
        notes["installed"] = u is not None
        notes["actions"] = actions.ids()
        from klayout_tools.workbench import menu as workbench_menu
        before = menu.items(workbench_menu.ROOT)
        manual = actions.get(workbench_menu.MANUAL_MODE)
        assert not manual.is_checked()
        manual.trigger()
        assert manual.is_checked()
        assert app.get_config(workbench_menu.MANUAL_CONFIG) == "true"
        assert list(panel.tool_items) == workbench_menu.MANUAL_TOOLS + [
            "verify.rust_drc", "verify.drc_live_rust", "verify.rust_lvs"]
        assert not menu.is_valid("klayout_tools.schematic_import")
        assert items(workbench_menu.ROOT)[1:1 + len(workbench_menu.MANUAL_TOOLS)] == [
            actions.get(action_id).title for action_id in workbench_menu.MANUAL_TOOLS]
        manual.trigger()
        assert not manual.is_checked()
        assert app.get_config(workbench_menu.MANUAL_CONFIG) == "false"
        assert menu.items(workbench_menu.ROOT) == before
        assert "schematic" in panel.folders and "manual" not in panel.folders
        for action_id in workbench_menu.MANUAL_ONLY:
            assert not actions.get(action_id).visible
        mw.load_layout(GDS, 0)
        v = mw.current_view()
        cv = v.active_cellview()
        res = u.check()
        notes["clean"] = {"clean": res.clean, "summary": res.summary(), "markers": len(u.markers)}
        # VER-4: on-demand LVS in the background, against the linked schematic
        from klayout_tools.workbench import lvs as lvs_run
        assert lvs_run.run(v) is not None
        deadline = time.monotonic() + 300
        while lvs_run.result(v, cv)["status"] == "running" and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.05)
        got = lvs_run.result(v, cv)
        notes["lvs"] = {"status": got["status"], "matched": got.get("matched"), "message": got["message"],
                        "browser": v.num_l2ndbs() > 0}
        # Verify > Sign off: Magic DRC and netgen LVS in the background, the result in a message and the Issues tab
        from klayout_tools.workbench import signoff as signoff_run
        with patch.object(pya.MessageBox, "info") as shown:
            assert signoff_run.run(v) is not None
            deadline = time.monotonic() + 600
            while signoff_run.result(v, cv)["status"] == "running" and time.monotonic() < deadline:
                pya.QApplication.processEvents()
                time.sleep(0.05)
        got = signoff_run.result(v, cv)
        notes["signoff"] = {"status": got["status"], "message": got["message"], "issues": got["issues"],
                            "shown": shown.call_count}
        # SCH-9, SCH-10: xschem-tools' messages, answered by the listener on KLayout's GUI thread
        import socket
        import threading
        from klayout_tools.schematic.listener import ProbeError
        src = u.session.schematic(cv.layout(), GDS, cv.cell)
        server = u.listener or u.start_listener(0)
        got_reply = {}

        def _client():
            try:
                with socket.create_connection(("127.0.0.1", server.port), timeout=3) as s:
                    s.sendall(json.dumps({"version": "0.6.0", "type": "select_instances", "id": "g1",
                                          "schematic": src, "instances": ["M1", "M404"]}).encode() + b"\n")
                    got_reply.update(json.loads(s.makefile().readline()))
            except Exception as e:     # noqa: BLE001
                got_reply["exception"] = repr(e)
        client = threading.Thread(target=_client)
        client.start()
        deadline = time.monotonic() + 5
        while client.is_alive() and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.01)
        notes["xschem_select"] = {"reply": got_reply, "selected": len(list(v.each_object_selected()))}
        # a layout imported from ota5t.spice answers for the ota5t.sch next to it (what xschem-tools names)
        sibling = os.path.splitext(src)[0] + ".sch"
        try:
            u._layout_for(sibling)
            notes["xschem_sibling"] = "matched without a .sch"
        except ProbeError as e:
            notes["xschem_sibling"] = e.code
        import shutil
        import klayout_tools
        shutil.copy(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(klayout_tools.__file__)))),
                                 "designs", "ota5t", "sky130A", "ota5t.sch"), sibling)
        notes["xschem_sibling"] = (notes["xschem_sibling"], u._layout_for(sibling)[2])
        with patch.object(pya.MessageBox, "info") as report:
            ack = u.push_to_layout(src)
            try:
                u.push_to_layout(src)
                busy = None
            except ProbeError as e:
                busy = e.code
            u._run_push()
        notes["xschem_push"] = {"cell": ack["layout"]["cell"], "busy": busy, "reports": report.call_count,
                                "pending": u.push_pending}
        try:
            u.push_to_layout("/nowhere/other.sch")
        except ProbeError as e:
            notes["xschem_push"]["unlinked"] = e.code
        v.object_selection = []
        v.zoom_fit()
        # PWR-5: the power ERC on the routed OTA finds nothing
        from klayout_tools.workbench import erc as erc_run
        notes["erc"] = erc_run.run(v)
        # PLT-6: density here, Magic's antenna check in the background, both in the marker browser
        from klayout_tools.workbench import tapeout_checks
        assert tapeout_checks.run(v) is not None
        deadline = time.monotonic() + 300
        while tapeout_checks._state["proc"] is not None and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.05)
        last = tapeout_checks.last() or {}
        notes["tapeout_checks"] = {"error": last.get("error"),
                                   "antenna_ok": last["antenna"].ok if last.get("antenna") else None,
                                   "windows": last["density"].checked_windows if last.get("density") else None,
                                   "rdbs": sorted(v.rdb(i).description for i in range(v.num_rdbs()))}
        # PLT-6: Save tapeout GDS with fill: the fill engine in the background, the fill cell placed in the copy
        filled = os.path.join(os.path.dirname(OUT), "ota_filled.gds")
        assert tapeout_checks.save_filled(v, filled) is not None
        deadline = time.monotonic() + 600
        while tapeout_checks._state["fill_proc"] is not None and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.05)
        got = tapeout_checks._state["last_fill"] or {"error": "no result"}
        check = pya.Layout()
        if os.path.isfile(filled):
            check.read(filled)
        notes["save_filled"] = {"error": got.get("error"), "written": os.path.isfile(filled),
                                "shapes": sum(got["fill"].shapes.values()) if got.get("fill") else 0,
                                "has_fill_cell": check.cell(cv.cell.name + "_FILL") is not None}
        # PLT-6: Draw fill keepout adds 255/40 to the overlay group, selects it and starts the box tool; one undo
        # takes the layer back
        ki = tapeout_checks.draw_keepout(v)
        cur = v.current_layer.current()
        from klayout_tools.workbench import layer_panel
        grouped = any(o.key == "fill_keepout" for _, o in layer_panel.present(v))
        notes["keepout"] = {"layer": [cur.source_layer, cur.source_datatype], "mode": v.mode_name(),
                            "grouped": grouped}
        mw.cm_undo()
        notes["keepout"]["undone"] = cv.layout().find_layer(255, 40) is None
        v.switch_mode("select")
        assert ki == cv.index()
        # VER-5: kpex in the background, against the linked schematic (C mode: the quick one)
        from klayout_tools.workbench import pex as pex_run
        job = pex_run.run(v, mode="C")
        assert job is not None and "--schematic" in job["cmd"]
        deadline = time.monotonic() + 600
        while pex_run.result(v, cv)["status"] == "running" and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.05)
        got = pex_run.result(v, cv)
        notes["pex"] = {"status": got["status"], "message": got["message"],
                        "netlist": os.path.basename(got.get("netlist") or ""),
                        "nets": "C " in (got.get("report") or "")}
        actions.trigger("workbench.sidebar")
        assert panel.dock.isVisible()
        assert [panel.tabs.tabText(i) for i in range(3)] == ["Rooms", "Opens", "Issues"]
        notes["sidebar_tools"] = {panel.folders[name].text(0): [panel.tools.topLevelItem(i).child(j).data(0, sidebar.ROLE)
                                  for j in range(panel.tools.topLevelItem(i).childCount())]
                                  for i, name in enumerate(panel.folders)}
        rust_folder = panel.tool_items["verify.rust_drc"].parent()
        notes["rust_sidebar"] = [rust_folder.parent().text(0), rust_folder.text(0),
                                 [rust_folder.child(i).data(0, sidebar.ROLE) for i in range(rust_folder.childCount())]]
        notes["rtl_folder_hidden"] = panel.folders["rtl"].isHidden()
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
        actions.trigger("schematic.live")
        rdbs = [v.rdb(i).description for i in range(v.num_rdbs())]
        notes["cut"] = {"clean": res.clean, "opens": sorted(res.opens), "markers": len(u.markers), "rdbs": rdbs}
        # Show connectivity off: no flight lines, though the check still runs; on again: the last result drawn
        shown_before = len(u.markers)
        actions.trigger("schematic.show")
        hidden = (len(u.markers), len(u.check(show_browser=False).opens) > 0, len(u.markers))
        actions.trigger("schematic.show")
        notes["show_conn"] = {"hidden": hidden == (0, True, 0), "back": len(u.markers) == shown_before}
        # SCH-7: each flight line carries its net's name, the same size on screen at any zoom
        size = u.label_size
        box = v.box()
        v.zoom_box(box.enlarged(-box.width() / 4, -box.height() / 4))
        notes["labels"] = {"nets": sorted({n for _, n, _ in u.net_labels}),
                           "lines": sum(len(x) for x in res.opens.values()), "count": len(u.net_labels),
                           "zoom_ratio": size / u.label_size}
        v.zoom_box(box)
        pieces = u.locate_open(sorted(res.opens)[0])           # VER-3: each piece of the open net outlined
        notes["locate_open"] = [len(pieces), len(u.short_markers) > 0]
        # click-and-route: a click on the middle of one flight line routes it (one undo step); undo brings the
        # open back; "Route all flight lines" routes the rest
        from klayout_tools.route import ui as rui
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
        from klayout_tools import pdk as pdk_rules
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
        actions.trigger("route.unroute_branch")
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
        actions.trigger("route.unroute_branch")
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
        # Shift+click: the whole net of that wire (RTE-5), one undo step
        actions.trigger("route.unroute_branch")
        unroute.mouse_click_event(shown.landings[0], pya.ButtonState.LeftButton | pya.ButtonState.ShiftKey, True)
        assert sum(len(lines) for lines in u.last.opens.values()) >= n0
        menu.action("edit_menu.cancel").trigger()
        mw.cm_undo()
        assert sum(len(lines) for lines in u.check(show_browser=False).opens.values()) == n1
        mw.cm_undo()
        n2 = sum(len(x) for x in u.check(show_browser=False).opens.values())
        # the tool's keys are free in KLayout's own shortcut table while the Route tool is active (KLayout's
        # defaults bind 0 and 1 to hierarchy depths: the tool borrows them), and given back afterwards
        def shortcuts():
            bound = {}

            def walk(path):
                for it in menu.items(path):
                    a = menu.action(it)
                    if a.effective_shortcut():
                        bound[a.effective_shortcut()] = it
                    if menu.is_menu(it):
                        walk(it)
            walk("")
            return bound
        outside = shortcuts()
        v.switch_mode(rui.TOOL)
        bound = shortcuts()
        v.switch_mode("select")
        notes["key_clashes"] = {k: bound[k] for k in rui.KEYS_USED if k in bound}
        assert shortcuts() == outside
        # wiring by hand with the plugin KLayout made for the Route mode: on one half of a cut track, move over the
        # gap (the wire follows), click the other half
        v.switch_mode(rui.TOOL)
        pl = rui.plugin_of(v)
        c, y = gaps[0]
        left, right = pya.DPoint(c - 0.8, y), pya.DPoint(c + 0.8, y)
        lines0 = sum(len(x) for x in u.check(show_browser=False).opens.values())
        waypoint = pya.DPoint(c, y)
        pl.mouse_click_event(left, pya.ButtonState.LeftButton, True)
        actions.trigger("route.maze_destination")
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
        panel._tool_clicked(panel.tool_items["route.all"])
        with patch.object(panel, "_trigger", wraps=panel._trigger) as trigger:
            panel._tool_clicked(panel.tool_items["route.label_ports"])
            trigger.assert_called_once_with(actions.get("route.label_ports"))
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import maze
        small = maze.fix_min_area(maze.Router(cv.layout(), cv.cell, pdk_rules.get("sky130A")), insert=False)
        notes["route"] = {"lines": [n0, n1, n2], "clicked": n0 - n1, "net": net,
                          "after_all": u.last.summary(), "clean": u.last.clean,
                          "small_left": [len(small[0]), len(small[1])]}
        # Move a small routed device with arrow nudging and a drag, then undo both.
        from klayout_tools.route import Router, net_terminals
        from klayout_tools.route.move_ui import TOOL as MOVE_TOOL
        from klayout_tools.core import props
        from klayout_tools.schematic import importer
        mw.create_layout(1)
        mv = mw.current_view()
        mcv = mv.active_cellview()
        mly = mcv.layout()
        mly.dbu = 0.001
        mt = mly.create_cell("move_top")
        mcv.cell = mt
        # an open cell with no schematic link: the sidebar offers what needs only a cell, and says why the rest is off
        panel.refresh()
        notes["unlinked_tools"] = {aid: [not panel.tool_items[aid].isDisabled(), panel.tool_items[aid].toolTip(0)]
                                   for aid in ("gen.place_cell", "gen.metal_mesh", "gen.via_wall", "verify.pex",
                                               "route.all")}
        # Generators > Place cell: the libraries' cells are offered; picking one arms the Instance tool with it
        from klayout_tools.workbench import generators as gen_ui
        offered = gen_ui.placeable(mv)
        placed = gen_ui.place_cell(mv, "sky130_tools: CC_ARRAY")
        notes["place_cell"] = {"offered": "sky130_tools: CC_ARRAY" in offered and "sky130_tools: GUARD_RING" in offered,
                               "placed": list(placed), "mode": mv.mode_name(),
                               "lib": mw.get_config("edit-inst-lib-name"), "cell": mw.get_config("edit-inst-cell-name")}
        mv.switch_mode("select")
        pad = mly.create_cell("contact")
        met = mly.layer(*table.layer("met1"))
        pad.shapes(met).insert(pya.DBox(0, 0, 0.5, 0.5))
        pad.shapes(mly.layer(*table.label["met1"])).insert(pya.DText("P", 0.25, 0.25))
        sc = {"instances": {}, "ports": []}
        for name, x in (("a", 0), ("b", 5000)):
            inst = mt.insert(pya.CellInstArray(pad.cell_index(), pya.Trans(x, 0)))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            sc["instances"][name] = {"kind": "block", "terminals": {"P": "N"}}
        u.session._store(mly, mt.name, sc, None, "sky130A")
        a, b = net_terminals(mly, mt, sc, table)["N"]
        Router(mly, mt, table).route(a, b, "N", insert=True)
        def moved_y():
            return importer.instances_by_name(mt)["a"].cplx_trans.disp.y

        mv.zoom_box(pya.DBox(-1, -1, 7, 4))
        actions.trigger("route.move_routed")
        move = rui.plugin_of(mv, MOVE_TOOL)
        assert mv.mode_name() == MOVE_TOOL
        move.mouse_click_event(a.at, pya.ButtonState.LeftButton, True)
        mv.send_key_press_event(0x01000013, 0)
        assert moved_y() == 0 and move.body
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
        assert moved_y() == 0 and move.body and move.markers
        mv.send_mouse_release_event(pixel(end), pya.ButtonState.LeftButton)
        assert abs(moved_y() - 1800) <= 35 and u.last.clean, moved_y()
        mw.cm_undo()
        assert moved_y() == 0 and u.check(show_browser=False).clean
        # RTE-10: a second wire from a to b, drawn click by click; its run at y = 2 dragged up 0.5 um, then undone
        from klayout_tools.core import props as kprops
        from klayout_tools.route.drag_ui import TOOL as DRAG_TOOL
        from klayout_tools.route.interactive import Wiring
        wiring = Wiring(Router(mly, mt, table), a.at, {"N": [a, b]})
        mv.transaction("Route")
        for x, y in ((a.at.x, 2.0), (2.5, 2.0), (2.5, 3.0), (b.at.x, 3.0), (b.at.x, b.at.y)):
            wiring.commit(pya.DPoint(x, y))
        mv.commit()
        assert wiring.done

        def records():
            return sorted(s.property(kprops.ROUTE_PATH) for li in mly.layer_indexes() for s in mt.shapes(li).each()
                          if s.property(kprops.ROUTE_PATH))

        before = records()
        actions.trigger("route.drag_segment")
        assert mv.mode_name() == DRAG_TOOL
        dragger = rui.plugin_of(mv, DRAG_TOOL)
        start, stop = pya.DPoint(1.5, 2.0), pya.DPoint(1.6, 2.5)
        mv.send_mouse_move_event(pixel(start), 0)
        assert dragger.hover, "hovering a run outlines it"
        mv.send_mouse_press_event(pixel(start), pya.ButtonState.LeftButton)
        mv.send_mouse_move_event(pixel(stop), pya.ButtonState.LeftButton)
        dragger.preview()
        assert records() == before and len(dragger.markers) > 1
        mv.send_mouse_release_event(pixel(stop), pya.ButtonState.LeftButton)
        after = records()
        assert after != before and any(",2500;" in r for r in after), after
        assert u.check(show_browser=False).clean
        mw.cm_undo()
        assert records() == before, records()
        mv.switch_mode("select")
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
        from klayout_tools.schematic import importer, rooms
        have = rooms.read(cv2.layout(), cell)
        panel.toggle()
        assert panel.tabs.currentIndex == 1 and panel.room_list.count == 2 and panel.open_list.count == 0
        panel.tabs.setCurrentIndex(0)
        panel.room_list.setCurrentRow(0)
        assert u._room_of_selection(v2, cv2) == "x1"
        panel.toggle()
        notes["sidebar"] = True
        room_action = actions.get("rooms.outlines")
        panel._tool_clicked(panel.tool_items["rooms.outlines"])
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
        # Fit room to devices: x1's room grows round the moved device; undo gives the old room back
        fit = u.fit_rooms("x1")
        grown = rooms.read(cv2.layout(), cell)["x1"]["box"]
        notes["fit_room"] = fit["fitted"] == ["x1"] and grown.contains(device.dbbox().p2) and \
            grown != have["x1"]["box"]
        mw.cm_undo()
        notes["fit_room"] = notes["fit_room"] and rooms.read(cv2.layout(), cell)["x1"]["box"] == have["x1"]["box"]
        device.dcplx_trans = transform
        u._tick()
        assert u.room_overlay[-1] == initial
        from klayout_tools.workbench import overlay_view
        overlay_view.tick()                         # the view's overlay layout (PLT-5), as its timer would
        assert v2.active_cellview().layout() == cv2.layout()          # the design stays the active layout
        have = rooms.read(cv2.layout(), cell)       # the rooms now live in the view's overlay layout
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
        assert panel.tool_items["rooms.outlines"].checkState(0) == pya.Qt.Unchecked
        assert not u.show_rooms and not u.room_markers
        notes["room_overlay"] = True
        notes["block"] = {"cell": made["cell"] if made else None, "replaced": made["replaced"] if made else [],
                          "instances": sorted([n, s["kind"]] for n, s in
                                              u.session.link(cv2.layout(), None, cell)["sidecar"]["instances"].items())}
        from klayout_tools.verify import deck, ui as drc_ui
        drc = drc_ui._instance

        def wait_for_deck():
            deadline = time.monotonic() + 180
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
        panel.run("schematic.check")
        check_window = pya.DBox(x - 1, -1, x + 4, 2)
        v2.zoom_box(check_window)
        pya.QApplication.processEvents()
        panel.run("verify.drc_visible")
        wait_for_deck()
        all_rows = panel.entries["issues"]
        drc_rows = [row for row in all_rows if row[0].startswith(("Quick DRC", "PDK deck"))]
        connectivity_rows = [row for row in all_rows if row not in drc_rows]
        assert connectivity_rows
        assert any(title.startswith("Quick DRC") and "met1 space" in title for title, _ in drc_rows)
        for name, expected in (("Connectivity", connectivity_rows), ("DRC", drc_rows)):
            panel.issue_filter.setCurrentIndex(panel.issue_filter.findText(name))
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
                panel.run("verify.drc_visible")
                wait_for_deck()
            assert panel.status.text == "PDK deck failed to start"
            assert drc.known[key][1] == original_markers
            with patch.object(deck, "command", return_value=["/bin/true"]):
                panel.run("verify.drc_visible")
                wait_for_deck()
            assert panel.status.text == "PDK deck produced no report"
            panel.run("verify.drc_visible")
            assert panel.status.text == "PDK deck running in a fresh process"
            wait_for_deck()
        assert key not in drc.deck_notice and "results" in panel.status.text
        # Rechecking edited geometry preserves the old deck rows and the
        # selected violation through the quick-check and final refreshes.
        panel.issue_filter.setCurrentIndex(panel.issue_filter.findText("DRC"))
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
        from klayout_tools.rtl import blocks as rtl, ui as rtl_ui
        from pathlib import Path
        demo = Path(rtl.__file__).resolve().parents[3] / "designs/rtl_box/sky130A/rtl_box.sch"
        mw.create_layout(1)
        rv = mw.current_view()
        rcv = rv.active_cellview()
        rly = rcv.layout()
        rtop = rly.create_cell("rtl_top")
        rcv.cell = rtop
        u.session.import_netlist(rly, rtop, str(demo), pdk="sky130A")
        rsc = u.session.link(rly, cell=rtop)["sidecar"]
        overlay_view.tick()                         # rooms and pin plans move into the view's overlay layout
        assert rv.cellviews() == 2 and rv.active_cellview().layout() == rly
        # the rooms on 255/20 (in the overlay layout) are in the Overlays group, not loose in the layer list (A2)
        from klayout_tools.workbench import layer_panel
        layer_panel.refresh()
        tops, it = [], rv.begin_layers()
        while not it.at_end():
            node = it.current()
            tops.append((node.name or node.source, layer_panel.child_names(it) if node.has_children() else None))
            it.next_sibling(1)
        notes["overlay_panel"] = {"group": [c for n, c in tops if n == layer_panel.GROUP],
                                  "loose": [n for n, c in tops if c is None and n.startswith("255/")]}
        box, inst, _ = rtl.room_instance(rly, rtop, rsc, "x1")
        # as in a real session, the overlay tick has run before the first edit (making the overlay layout
        # ends the undo history)
        from klayout_tools.core import overlay_store as ostore
        deadline = time.monotonic() + 10
        while ostore.cellview_index(rv, rly) is None and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.05)
        assert ostore.cellview_index(rv, rly) is not None
        if not panel.dock.isVisible():
            panel.toggle()
        panel.tabs.setCurrentIndex(0)
        panel.refresh()
        assert panel.folders["rtl"].isHidden()
        panel.room_list.setCurrentRow(0)
        assert not panel.folders["rtl"].isHidden()
        panel._tool_clicked(panel.tool_items["rtl.resize"])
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
        assert settings["input_delay"] == 2 and "load" not in settings and "port_timing" not in settings, settings
        # Exercise the comparison action, including a failed estimate and an unavailable library.
        hvl, hdll, hs = ("sky130_fd_sc_hvl", "sky130_fd_sc_hdll", "sky130_fd_sc_hs")
        installed = {rtl.SCL: [], hdll: ["libs.ref/sky130_fd_sc_hdll/techlef/sky130_fd_sc_hdll__nom.tlef", "lef/*.lef"],
                     hs: [], hvl: []}
        estimate = {"area": 120, "core_area": 240, "config": {"PLACE_SITE": "unithd"}}
        panel.room_list.setCurrentRow(0)
        with patch.object(rtl, "libraries", return_value=installed), \
                patch.object(rtl, "launch", side_effect=[Mock(**{"poll.return_value": 0}),
                                                        Mock(**{"poll.return_value": 1}),
                                                        Mock(**{"poll.return_value": 0})]) as launch, \
                patch.object(rtl, "read_estimate", return_value=estimate), \
                patch.object(u.rtl, "_show_text") as comparison:
            panel._tool_clicked(panel.tool_items["rtl.compare_libraries"])
            for _ in range(3):
                u.rtl.poll()
            assert [args.args[1:] for args in launch.call_args_list] == [
                (name, "OpenROAD.Floorplan") for name in (rtl.SCL, hs, hvl)]
            comparison.assert_called_once()
            report = comparison.call_args.args[1]
            assert report.count("50.0%") == 2 and "Failed:" in report, report
            assert "hdll__nom.tlef\nlef/*.lef" in report and "['" not in report, report
            assert not u.rtl.jobs and rsc["instances"]["x1"]["rtl"]["settings"] == settings
        notes["rtl_library_comparison"] = True
        u.rtl.status()
        assert u.rtl.panel.isVisible()
        u.rtl.panel.hide()
        with patch.object(u.rtl, "_show_text") as shown:            # RTL-8: the run history opens for the room
            u.rtl.run_history("x1")
        assert shown.call_args[0][0] == "RTL run history: x1", shown.call_args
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
            panel._tool_clicked(panel.tool_items["rtl.check_pins"])
            assert choose_pin.call_count == 1
        assert rv.mode_name() == rtl_ui.MODE and u.rtl.arm[4] == ["code[3]"]

        def settle():
            for _ in range(5):
                pya.QApplication.processEvents()
        # placing the pin the check asked for brings the check back (other code bits are still unplaced)
        with patch.object(pya.InputDialog, "ask_item", return_value=None) as again, \
                patch.object(pya.MessageBox, "info") as ready:
            assert tool.mouse_click_event(pya.DPoint(box.left + 28.75, box.top), pya.ButtonState.LeftButton, True)
            settle()
            assert again.call_count == 1 and "need attention" in again.call_args[0][1], (again.call_count, again.call_args_list)
            assert ready.call_count == 0 and u.rtl.resume is None
        taller = pya.DBox(box.left, box.bottom, box.right, box.top + 2)
        rv.transaction("Resize RTL preflight test")
        rtl.resize(rly, rtop, rsc, "x1", taller, table.grid)
        rv.commit()
        with patch.object(pya.InputDialog, "ask_item", return_value="code[3] · Off the edge"), \
                patch.object(rtl, "launch") as launch:
            assert u.rtl.harden("x1", settings) is None
            launch.assert_not_called()
        assert rv.mode_name() == rtl_ui.MODE and u.rtl.arm[4] == ["code[3]"]
        # placed from Harden's check: back to the check (other bits still unplaced), no run started
        with patch.object(pya.InputDialog, "ask_item", return_value=None) as again, \
                patch.object(rtl, "launch") as launch:
            assert tool.mouse_click_event(pya.DPoint(box.left + 28.75, taller.top), pya.ButtonState.LeftButton, True)
            settle()
            assert again.call_count == 1 and "need attention" in again.call_args[0][1], again.call_args
            launch.assert_not_called()
        assert dict((name, status) for name, status, _ in
                    rtl.pin_preflight(rly, rtop, rsc, "x1", rtl.io_tracks()))["code[3]"] == "Ready"
        assert rtl.planned_pins(rly, inst)["clk"][1] == clk_pin
        for _ in range(3):
            mw.cm_undo()
        rv.transaction("Place RTL output bus")
        rtl.place_pins(rly, rtop, rsc, table, "x1", rtl.expand_ports("code[3:0]"),
                       pya.DPoint(box.left + 28.75, box.top), 4)
        rv.commit()
        def code_rects():
            return {n: rect.moved(inst.dtrans.disp) for n, (_, rect, _) in rtl.planned_pins(rly, inst).items()
                    if n.startswith("code[")}
        before_flip = code_rects()
        def pick_flip(title, prompt, choices, index):
            action = "Flip code to opposite edge"
            assert action in choices
            return action
        with patch.object(pya.InputDialog, "ask_item", side_effect=pick_flip):
            u.rtl.place("x1")
        after_flip = code_rects()
        assert len(after_flip) == 4
        for name, rect in after_flip.items():
            assert abs(rect.bottom - box.bottom) < 1e-6 and rect.center().x == before_flip[name].center().x
        assert rtl.planned_pins(rly, inst)["clk"][1] == clk_pin
        mw.cm_undo()
        assert code_rects() == before_flip
        rv.transaction("Resize RTL output bus edge")
        rtl.resize(rly, rtop, rsc, "x1", taller, table.grid)
        rv.commit()
        group = "Move the top edge's pins onto its tracks (4)"
        assert u.select_room("x1") >= 3
        # a cancelled repair goes back to the list; closing the list ends the check
        with patch.object(pya.InputDialog, "ask_item", side_effect=[group, "Cancel", None]) as steps:
            actions.trigger("rtl.check_pins")
            assert steps.call_count == 3
        tracks = rtl.io_tracks()
        assert len(rtl.edge_repairs(rly, rtop, rsc, "x1", tracks)["top"]) == 4
        assert u.select_room("x1") >= 3
        # from Harden: the repair goes straight back to the check, every pin is ready, so it offers to harden
        with patch.object(pya.InputDialog, "ask_item", side_effect=[group, "Apply", "Not now"]) as steps, \
                patch.object(rtl, "launch") as launch:
            assert u.rtl.harden("x1", settings) is None
            assert steps.call_args[0][2] == ["Harden now", "Not now"], steps.call_args
            launch.assert_not_called()
        audit = rtl.pin_preflight(rly, rtop, rsc, "x1", tracks)
        assert all(status == "Ready" for _, status, _ in audit), audit
        assert rtl.planned_pins(rly, inst)["clk"][1] == clk_pin
        mw.cm_undo()
        assert len(rtl.edge_repairs(rly, rtop, rsc, "x1", tracks)["top"]) == 4
        counts = []
        for _ in range(3):
            mw.cm_undo()
            counts.append(len(rtl.planned_pins(rly, inst)))
        assert not rtl.planned_pins(rly, inst), counts
        notes["rtl_pin_tool"] = True
        # a failed run: the error dialog says what went wrong in plain words (rtl.explain_failure)
        import pathlib
        import tempfile
        import types
        failed = pathlib.Path(tempfile.mkdtemp(prefix="rtl_fail_"))
        with open(os.path.join(os.environ["SDL_GUI_REPO"], "rtl", "logs", "utilization.log")) as f:
            (failed / "run.log").write_text(f.read())
        shown = {}
        original_exec = pya.QMessageBox.exec_
        pya.QMessageBox.exec_ = lambda box: shown.update(text=box.text, info=box.informativeText,
                                                         details=box.detailedText) or 0
        try:
            u.rtl._show_failure(types.SimpleNamespace(work=failed, path="x1"), 2)
        finally:
            pya.QMessageBox.exec_ = original_exec
        assert shown["text"] == "The logic does not fit: it needs 122.188% of the room's core area.", shown
        assert "bigger" in shown["info"] and "GPL-0301" in shown["details"], shown
        assert u.rtl.reason(failed) == "The logic does not fit: it needs 122.188% of the room's core area"
        notes["rtl_failure_dialog"] = True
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
                patch.object(pya.InputDialog, "ask_item", return_value="Park in rows"), \
                patch.object(pya.MessageBox, "info"):
            panel.run("schematic.import")
        panel.refresh()
        assert "bandgap.sch" in panel.header.text
        assert [path for _, path in panel.entries["rooms"]] == expected
        notes["bandgap_sidebar"] = True

        from klayout_tools.schematic import well_groups
        group_cv = mw.create_layout("sky130A", 1)
        group_layout = group_cv.layout()
        group_top = group_layout.create_cell("WELL_GROUP_TEST")
        group_cv.cell = group_top
        source = demo.parents[2] / "ota5t/sky130A/ota5t.spice"
        u.session.import_netlist(group_layout, group_top, source, pdk="sky130A")
        group_link = u.session.link(group_layout, cell=group_top)["sidecar"]
        with patch.object(u, "selected_names", return_value=["XM3", "XM4"]), patch.object(u, "_error") as error:
            panel.run("rooms.well_group")
            assert not error.called, error.call_args
        current, stale = well_groups.state(group_top, group_link)
        assert not stale and len(current) == 1 and set(current[0][1]) == {"XM3", "XM4"}
        mw.cm_undo()
        assert well_groups.state(group_top, group_link) == ([], [])
        notes["well_group_undo"] = True

        from klayout_tools.schematic import importer as sdl_importer
        before = {n: i.trans for n, i in sdl_importer.instances_by_name(group_top).items()}
        with patch.object(u, "selected_names", return_value=["XM1", "XM2", "XM5"]), \
                patch.object(pya.InputDialog, "ask_item", return_value="Place by connectivity"), \
                patch.object(u, "_error") as error:
            panel.run("rooms.place_again")
            assert not error.called, error.call_args
        after = {n: i.trans for n, i in sdl_importer.instances_by_name(group_top).items()}
        assert after != before and {n for n in after if after[n] != before[n]} <= {"XM1", "XM2", "XM5"}, after
        mw.cm_undo()
        assert {n: i.trans for n, i in sdl_importer.instances_by_name(group_top).items()} == before
        notes["place_again_undo"] = True

        # Device setup: detected groups to the constraint file next to the (copied) schematic, a kind changed
        import shutil
        import tempfile
        setup_dir = tempfile.mkdtemp(prefix="setup_gui_")
        setup_src = os.path.join(setup_dir, "ota5t.spice")
        shutil.copy(str(source), setup_src)
        setup_cv = mw.create_layout("sky130A", 1)
        setup_top = setup_cv.layout().create_cell("SETUP_TEST")
        setup_cv.cell = setup_top
        u.session.import_netlist(setup_cv.layout(), setup_top, setup_src, pdk="sky130A")
        with patch.object(u, "_error") as error:
            u.device_setup(exec_dialog=False)
            assert not error.called, error.call_args
            w = u.setup_widgets
            w["detect"]()
            detected = w["groups"].rowCount >= 2
            kinds = w["kinds"].rowCount == len(w["combos"]) > 0
            combo = w["combos"]["XM5"]
            combo.setCurrentIndex(combo.findText("finger"))
            at = [r["name"] for r in w["setup"].rows].index("XM5")
            one_row = w["kinds"].item(at, 7).text
            w["kinds"].item(at, 4).setText("2")           # typed by the user: two rows, and the size follows
            shaped = w["setup"].shapes["XM5"]["rows"] == 2 and w["kinds"].item(at, 7).text != one_row
            w["kinds"].item(at, 4).setText("two")
            shaped = shaped and w["kinds"].item(at, 7).text.startswith("cannot")
            w["kinds"].setCurrentCell(at, 0)
            w["suggest"]()
            shaped = shaped and w["kinds"].item(at, 7).text.startswith("finger")
            rows = w["groups"].rowCount
            w["groups"].setCurrentCell(rows - 1, 1)
            w["remove"]()
            removed = w["groups"].rowCount == rows - 1
            out = w["accept"]()
            assert not error.called, error.call_args
        # a decap's row: suggested as one block, its shape columns read, redrawn in place
        decap_src = os.path.join(setup_dir, "decaps.spice")
        with open(decap_src, "w") as f:
            f.write(".subckt decaps VDD VSS\nXMD VSS VDD VSS VSS sky130_fd_pr__nfet_01v8 W=5 L=4 nf=1 m=12\n"
                    "XCD VDD VSS sky130_fd_pr__cap_mim_m3_1 W=10 L=10 MF=1 m=4\n.ends\n")
        decap_cv = mw.create_layout("sky130A", 1)
        decap_cv.cell = decap_cv.layout().create_cell("decaps")
        u.session.import_netlist(decap_cv.layout(), decap_cv.cell, decap_src, pdk="sky130A")
        with patch.object(u, "_error") as error:
            u.device_setup(exec_dialog=False)
            assert not error.called, error.call_args
            w = u.setup_widgets
            order = [r["name"] for r in w["setup"].rows]
            for name in order:
                w["kinds"].setCurrentCell(order.index(name), 0)
                w["suggest"]()
            texts = [w["kinds"].item(r, 7).text for r in range(len(order))]
            at = order.index("XMD")
            w["kinds"].item(at, 6).setText("4")           # four times as wide as high
            decaps = {"blocks": all(t.startswith("decap, ") and " pF" in t for t in texts),
                      "shaped": w["kinds"].item(at, 7).text != texts[at]}
            w["kinds"].item(at, 4).setText("1000")          # 120 um in 1000 rows: no such fingers
            decaps["refused"] = w["kinds"].item(at, 7).text.startswith("cannot")
            w["kinds"].item(at, 4).setText("")
            w["accept"]()
            assert not error.called, error.call_args
        drawn = sdl_importer.instances_by_name(decap_cv.cell)
        decaps["drawn"] = sorted((n, i.cell.basic_name()) for n, i in drawn.items())
        box = drawn["XMD"].dbbox()
        decaps["wide"] = box.width() > 2 * box.height()
        mw.current_view().close()
        # Routing order: two nets made priority 1, one more priority 2 below, then moved up; stored in the link
        from klayout_tools.route import ui as order_ui
        order_ui.routing_order(mw.current_view(), exec_dialog=False)
        ow = order_ui._order_widgets
        for i in range(2):
            ow["pool"].item(i).setSelected(True)
        ow["new_group"](0)
        ow["pool"].clearSelection()
        ow["pool"].item(0).setSelected(True)
        ow["new_group"](-1)
        ow["tree"].topLevelItem(1).setSelected(True)
        ow["move"](-1)
        saved = ow["accept"]()
        setup_link = u.session.link(setup_cv.layout(), cell=setup_top)["sidecar"]
        notes["routing_order"] = bool(saved) and len(saved) == 2 and [len(g) for g in saved] == [1, 2] \
            and setup_link.get("route_priority") == saved
        # Show device names: one label per linked instance, redrawn when one moves; Show in layout selects devices
        u.a_names.checked = True
        u.toggle_names()
        u._tick()
        count = len(u.name_markers)
        names_ok = count == len(sdl_importer.instances_by_name(setup_top))
        first = sdl_importer.instances_by_name(setup_top)["XM1"]
        first.dtrans = pya.DTrans(first.dtrans.disp + pya.DVector(50, 0))
        before_key = u.name_overlay
        u._tick()
        follow = u.name_overlay != before_key and len(u.name_markers) == count
        shown = u._show_devices(mw.current_view(), setup_cv, ["XM1", "xm2"])
        u.a_names.checked = False
        u.toggle_names()
        notes["names"] = {"labels": names_ok, "follow": follow, "shown": shown, "off": u.name_markers == []}
        mw.current_view().clear_object_selection()

        # Metal mesh over a selected box on the OTA: kept clear of the devices' met1, one undo step
        from klayout_tools.workbench import generators
        mesh_view = mw.current_view()
        mesh_cv = mesh_view.active_cellview()
        mesh_ly, mesh_top = mesh_cv.layout(), mesh_cv.cell
        box = mesh_top.dbbox()
        m1 = mesh_ly.layer(68, 20)
        before_m1 = pya.Region(mesh_top.begin_shapes_rec(m1)).merged()      # a copy: the region reads live
        mcell, mrep = generators.mesh_over(mesh_view, "VSS", generators.parse_layers(generators.DEFAULT_LAYERS),
                                           outline=box)
        mine = pya.Region(mcell.shapes(m1))
        notes["metal_mesh"] = {"made": not mrep["cuts"] and not mine.holes().is_empty(),
                               "kept_away": (mine.sized(130) & before_m1).is_empty()}
        # edit it: select the instance, the form comes filled in, a fixed, fine pitch draws more openings
        minst = next(i for i in mesh_top.each_inst() if i.cell.name == mcell.name)
        sel = pya.ObjectInstPath()
        sel.cv_index, sel.top = mesh_cv.index(), mesh_top.cell_index()
        sel.append_path(pya.InstElement.new(minst))
        mesh_view.object_selection = [sel]
        found = generators.selected_mesh(mesh_view)
        dlg, read, widgets = generators.mesh_dialog(generators.params_of(mcell), exec_dialog=False)
        widgets["layers"].text = "met1 plane 0.4 1.2"
        values = read()
        dlg._destroy()
        holes = mine.holes().count()
        ecell, _ = generators.edit_mesh(mesh_view, found, **values)
        mine = pya.Region(ecell.shapes(m1))
        notes["metal_mesh"]["edited"] = {
            "found": found is not None and found.cell.name == mcell.name,
            "prefilled": values["net"] == "VSS" and values["avoid"] is True,
            "more": mine.holes().count() > holes,
            "kept_away": (mine.sized(130) & before_m1).is_empty(),
            "stored": generators.params_of(ecell)["layers"][0] == ("met1", "plane", 0.4, 1.2)}
        mesh_view.clear_object_selection()
        mw.cm_undo()
        notes["metal_mesh"]["edit_undone"] = generators.params_of(mcell)["layers"] == generators.parse_layers(
            generators.DEFAULT_LAYERS)
        mw.cm_undo()
        notes["metal_mesh"]["undone"] = not any(c.name.startswith("MESH_") for c in mesh_ly.each_cell())
        # Via wall around the selected instances: a VIA_WALL PCell outside their outline
        devices = pya.DBox()
        for inst in mesh_top.each_inst():
            devices += inst.dbbox()
        winst, wrep = generators.wall_around(mesh_view, "VSS", outline=devices)
        notes["via_wall"] = {"made": winst.cell.basic_name() == "VIA_WALL" and wrep["cuts"].get("via3", 0) > 0,
                             "outside": not winst.dbbox().empty() and
                             not pya.Region(winst.cell.begin_shapes_rec(m1)).merged().is_empty() and
                             (pya.Region(winst.cell.begin_shapes_rec(m1)).merged() &
                              pya.Region(devices.to_itype(mesh_ly.dbu))).is_empty()}
        mw.cm_undo()
        notes["via_wall"]["undone"] = not any(c.basic_name() == "VIA_WALL" for c in mesh_ly.each_cell()
                                               if c.is_proxy() and c.parent_cells() > 0)
        notes["device_setup"] = {
            "detected": detected and removed, "file": os.path.isfile(os.path.join(setup_dir, "ota5t.constraints.yaml")),
            "kinds": kinds, "shaped": shaped, "decaps": decaps,
            "redrawn": out is not None and sdl_importer.instances_by_name(setup_top)["XM5"].cell.basic_name()
            == "PWR_FINGER"}

        ccview = mw.create_layout("sky130A", 1)
        ccview.cell = ccview.layout().create_cell("CC_PLACEMENT")
        cc_layout_view = mw.current_view()
        cc_layout_view.zoom_box(pya.DBox(-10, -10, 10, 10))
        # what a drag from the library browser does: CC_ARRAY with the library's default parameters
        variant = ccview.layout().create_cell("CC_ARRAY", "sky130_tools", {})
        array = ccview.cell.insert(pya.DCellInstArray(variant.cell_index(), pya.DTrans()))
        assert array.cell.is_pcell_variant() and array.cell.child_instances() == 24
        assert array.pcell_parameters_by_name()["unit"].startswith("sky130_magic/")
        mismatch = "area=1 avt=3 abeta=1"
        array.change_pcell_parameter("variation", mismatch)
        assert array.pcell_parameters_by_name()["variation"] == mismatch
        assert array.cell.child_instances() == 24
        notes["cc_array_placement"] = True
        from klayout_tools.core import busy

        original_working = busy.working
        mesh_popups = []

        @contextmanager
        def checked_mesh_popup(*args, **kwargs):
            view = mw.current_view()
            assert not view.is_transacting(), "mesh progress opened during a layout transaction"
            assert not view.active_cellview().layout().under_construction()
            mesh_popups.append(args[0])
            with original_working(*args, **kwargs) as dialog:
                yield dialog
                assert not view.is_transacting(), "mesh progress closed during a layout transaction"

        # Save a plane over the original routed OTA and reopen it in a fresh view.
        mw.load_layout(GDS, "sky130A", 1)
        saved_view = mw.current_view()
        saved_cv = saved_view.active_cellview()
        saved_top = saved_cv.cell
        saved_mesh, _ = generators.mesh_over(
            saved_view, "VSS", generators.parse_layers(generators.DEFAULT_LAYERS), outline=saved_top.dbbox())
        mesh_name = saved_mesh.name
        saved_path = os.path.join(os.path.dirname(OUT), "ota_with_mesh.gds")
        saved_cv.layout().write(saved_path)
        notes["mesh_drc_top"] = saved_top.name
        mw.load_layout(saved_path, "sky130A", 1)
        reopened_view = mw.current_view()
        reopened_cv = reopened_view.active_cellview()
        reopened_inst = next(inst for inst in reopened_cv.cell.each_inst() if inst.cell.name == mesh_name)
        saved_params = generators.params_of(reopened_inst.cell)
        assert saved_params["layers"] == generators.parse_layers(generators.DEFAULT_LAYERS)
        assert saved_params["net"] == "VSS" and saved_params["avoid"]
        with patch.object(busy, "working", checked_mesh_popup):
            edited, _ = generators.edit_mesh(reopened_view, reopened_inst, layers=[("met1", "plane", 1.0, 5.0)])
        assert generators.params_of(edited)["layers"] == [("met1", "plane", 1.0, 5.0)]
        mw.cm_undo()
        assert generators.params_of(edited)["layers"] == saved_params["layers"]
        notes["mesh_reopened"] = True
        # Slit a real metal polygon and preserve an edge connection, a via and an existing aperture.
        polygon_cv = mw.create_layout("sky130A", 1)
        polygon_view = mw.current_view()
        polygon_layout = polygon_cv.layout()
        polygon_cv.cell = polygon_layout.create_cell("SLIT_POLYGON")
        polygon_top = polygon_cv.cell
        m2 = polygon_layout.layer(69, 20)
        plate = pya.DPolygon(pya.DBox(0, 0, 20, 40))
        hole = pya.DBox(10, 6, 11, 7)
        plate.insert_hole(list(pya.DPolygon(hole).each_point_hull()))
        source = polygon_top.shapes(m2).insert(plate)
        contact_y = 1.8
        polygon_top.shapes(polygon_layout.layer(68, 44)).insert(pya.DBox(4.925, contact_y - 0.075, 5.075,
                                                                       contact_y + 0.075))
        polygon_top.shapes(polygon_layout.layer(68, 20)).insert(pya.DBox(4.8, contact_y - 0.2, 5.2,
                                                                       contact_y + 0.2))
        polygon_top.shapes(m2).insert(pya.DBox(20, 5, 23, 6))
        polygon_top.shapes(polygon_layout.layer(69, 5)).insert(pya.DText("PLATE", 16, 3))
        selected = pya.ObjectInstPath()
        selected.cv_index, selected.top, selected.layer, selected.shape = (
            polygon_cv.index(), polygon_top.cell_index(), m2, source)
        polygon_view.object_selection = [selected]
        defaults = generators._mesh_defaults(polygon_view)
        assert defaults["layers"][0][:2] == ("met2", "plane")
        assert defaults["net"] == "" and not defaults["avoid"]
        def press_mesh_button(label):
            modal_exec = pya.QDialog.exec_

            def click_in_dialog(dialog):
                errors = []

                def press():
                    try:
                        buttons = [child for child in dialog.children() if isinstance(child, pya.QPushButton)]
                        # A pending refresh can clear the selection while the options are open.
                        polygon_view.clear_object_selection()
                        next(button for button in buttons if button.text == label).click()
                        assert not dialog.visible, "%s left the mesh dialog open" % label
                    except Exception:
                        errors.append(traceback.format_exc())
                        dialog.reject()

                timer = pya.QTimer(dialog)
                timer.singleShot, timer.interval, timer.timeout = True, 50, press
                timer.start()
                result = modal_exec(dialog)
                assert not errors, errors
                return result

            with patch.object(pya.QDialog, "exec_", click_in_dialog), patch.object(
                    pya.MessageBox, "warning", side_effect=AssertionError("Unexpected mesh warning")):
                return generators.ask_mesh(polygon_view)

        cancelled = press_mesh_button("Cancel")
        assert cancelled is None and source.is_valid()
        polygon_view.object_selection = [selected]
        with patch.object(busy, "working", checked_mesh_popup):
            slit_mesh = press_mesh_button("OK")
        assert slit_mesh is not None
        assert len(mesh_popups) == 2, mesh_popups
        assert not polygon_view.is_transacting()
        dbu = polygon_layout.dbu
        metal = pya.Region(polygon_top.begin_shapes_rec(m2)).merged()
        assert metal.count() == 1
        assert metal.holes().count() > 1
        assert (metal & pya.Region(hole.to_itype(dbu))).is_empty()
        enc = pya.DBox(4.84, contact_y - 0.16, 5.16, contact_y + 0.16).to_itype(dbu)
        assert (pya.Region(enc) - metal).is_empty()
        label = pya.DBox(15.99, 2.99, 16.01, 3.01).to_itype(dbu)
        assert (pya.Region(label) - metal).is_empty()
        polygon_layout.write(os.path.join(os.path.dirname(OUT), "slit_polygon.gds"))
        notes["mesh_slit_polygon"] = True

        finish(0)
    except Exception:
        notes["error"] = traceback.format_exc()
        finish(1)


# The "working" popups let queued events run while they paint, so another plugin's question (the image's
# LayerShortcutsPlugin asks about shortcut conflicts) can come up mid-test with nobody to answer: say No.
_no = patch.object(pya.QMessageBox, "question", side_effect=lambda *a, **k: pya.QMessageBox.No)
_no.start()

t = pya.QTimer(app.main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
