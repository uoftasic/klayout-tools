# KLayout macro (klayout -e -rm tests/gui/width_supply_gui.py, under Xvfb) for tests/gui/test_width_supply_gui.py:
# RTE-11's [ and ] in the Route tool, idle and while wiring; RTL-6's supply-pin tool, its preview, its click and
# undo. Writes $OUT (JSON), ends with os._exit.
import os, json, traceback, time, pya
OUT = os.environ["OUT"]; notes = {}


def settle(n=20):
    for _ in range(n):
        pya.QApplication.processEvents(); time.sleep(0.02)


def run():
    try:
        mw = pya.Application.instance().main_window()
        from klayout_tools.route import ui as rui, maze, interactive
        from klayout_tools.schematic import ui
        from klayout_tools import pdk as pdk_rules
        # -- RTE-11 on the routed 5T OTA
        mw.load_layout(os.environ["OTA"], 0); settle()
        v = mw.current_view()
        v.switch_mode(rui.TOOL); settle(5)
        pl = rui.plugin_of(v)
        steps = []
        for key in (rui.KEY_WIDER, rui.KEY_WIDER, rui.KEY_NARROWER, rui.KEY_NARROWER):
            pl.key_event(key, 0)
            steps.append(rui.route_width())
        notes["idle_steps"] = steps
        cv = v.active_cellview(); ly, top = cv.layout(), cv.cell
        ui._instance.check(show_browser=False)
        ctx = rui._context(v)
        router = maze.Router(ly, top, pdk_rules.get("sky130A"))
        terms = maze.net_terminals(*ctx)
        start = next(interactive.landing(router, t) for t in terms["VOUT"] if interactive.landing(router, t))
        pl.mouse_click_event(start, pya.ButtonState.LeftButton, True)
        notes["wiring"] = pl.wiring is not None
        before = pl.wiring.width()
        pl.key_event(rui.KEY_WIDER, 0)
        notes["wiring_width"] = [round(before, 3), round(pl.wiring.width(), 3), rui.route_width()]
        pl.mouse_moved_event(pya.DPoint(start.x + 2, start.y), 0, True)
        notes["preview_markers"] = len(pl.markers)
        pl.mouse_click_event(start, pya.ButtonState.RightButton, True)
        notes["ended"] = pl.wiring is None
        rui.set_route_width(None)
        v.switch_mode("select")
        # -- RTL-6 on the buck controller's RTL room
        mw.load_layout(os.environ["BUCK"], 0); settle()
        r = ui._instance.rtl
        ctx = r.choose("x", "x1")
        from klayout_tools.rtl import blocks as rtl, ui as rtl_ui
        view, cv, layout, scd, table, path = ctx
        box, inst, spec = rtl.room_instance(layout, cv.cell, scd, path)
        r._arm_pins(ctx, list(rtl.SUPPLIES), rtl_ui.SUPPLY_MODE, None, box)
        tool = rtl_ui.PinTool(r, view)
        at = pya.DPoint(box.center().x, box.bottom + 1)
        tool.mouse_moved_event(at, 0, True)
        notes["supply_markers"] = len(tool.markers)
        tool.mouse_click_event(at, pya.ButtonState.LeftButton, True)
        plan = rtl.planned_pins(layout, inst)
        notes["placed"] = sorted((n, plan[n][0]) for n in rtl.SUPPLIES if n in plan)
        notes["preflight"] = {n: s for n, s, _ in rtl.pin_preflight(layout, cv.cell, scd, path, rtl.io_tracks())
                              if n in rtl.SUPPLIES}
        mw.cm_undo(); settle(5)
        notes["after_undo"] = sorted(n for n in rtl.planned_pins(layout, inst) if n in rtl.SUPPLIES)
    except Exception:
        notes["error"] = traceback.format_exc()
    json.dump(notes, open(OUT, "w"), indent=1); os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window()); t.singleShot = True; t.interval = 1500; t.timeout = run
t.start()
