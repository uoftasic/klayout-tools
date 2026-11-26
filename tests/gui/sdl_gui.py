# KLayout macro (klayout -e -rm tests/gui/sdl_gui.py, under Xvfb) for tests/gui/test_sdl_gui.py:
# Tools > Schematic-driven layout is installed; on the routed 5T OTA "Check connectivity" is clean;
# after cutting a metal3 track it reports the open, draws flight lines and fills the marker database;
# a click routes one flight line, undo takes it back, a wire drawn by hand closes a cut, "Route all flight
# lines" closes every open.
# Writes $SDL_GUI_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import traceback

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
        notes["installed"] = u is not None
        mw.load_layout(GDS, 0)
        v = mw.current_view()
        cv = v.active_cellview()
        res = u.check()
        notes["clean"] = {"clean": res.clean, "summary": res.summary(), "markers": len(u.markers)}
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
        res = u.check()
        rdbs = [v.rdb(i).description for i in range(v.num_rdbs())]
        notes["cut"] = {"clean": res.clean, "opens": sorted(res.opens), "markers": len(u.markers), "rdbs": rdbs}
        # click-and-route: a click on the middle of one flight line routes it (one undo step); undo brings the
        # open back; "Route all flight lines" routes the rest
        from route import ui as rui
        v.switch_mode(rui.TOOL)                     # the toolbar's Route mode
        notes["route_tool"] = rui._factory is not None and v.mode_name() == rui.TOOL
        notes["route_plugin"] = type(rui.plugin_of(v)).__name__
        v.switch_mode("select")
        net, lines = sorted(res.opens.items())[0]
        p, q = lines[0]
        n0 = sum(len(x) for x in res.opens.values())
        got = rui.click(v, pya.DPoint((p.x + q.x) / 2, (p.y + q.y) / 2), pick=0.5)
        n1 = sum(len(x) for x in u.last.opens.values())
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
        pl.mouse_click_event(left, pya.ButtonState.LeftButton, True)
        started = pl.wiring is not None
        pl.mouse_moved_event(right, 0, True)
        shown = len(pl.markers)
        layer0 = pl.wiring.layer_name()
        pl.key_event(0x32, 0)                         # 2: down to met2 (a via at the start)
        layer1 = pl.wiring.layer_name()
        pl.key_event(0x33, 0)                         # 3: back up
        pl.mouse_click_event(right, pya.ButtonState.LeftButton, True)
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
        rui.route_all(v)
        notes["route"] = {"lines": [n0, n1, n2], "clicked": len(got[0]) if got else 0, "net": net,
                          "after_all": u.last.summary(), "clean": u.last.clean}
        if os.environ.get("SDL_GUI_SHOT"):            # optional: a picture of the flight lines
            v.zoom_fit()
            v.save_image(os.environ["SDL_GUI_SHOT"], 1200, 800)
        finish(0)
    except Exception:
        notes["error"] = traceback.format_exc()
        finish(1)


t = pya.QTimer(app.main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
