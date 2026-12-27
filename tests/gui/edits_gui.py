# KLayout macro (klayout -e -rm tests/gui/edits_gui.py, under Xvfb) for tests/gui/test_edits_gui.py (VER-1): Live DRC
# and Live connectivity look at an edit when it is made. Their polling is slowed to once a minute, so what they show
# here comes from KLayout's editor hooks, its Edit menu and the tools. Writes $EDITS_OUT (JSON) and ends KLayout with
# os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["EDITS_OUT"]
LEFT = pya.ButtonState.LeftButton
notes = {}


def events(n=10):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def run():
    try:
        from klayout_tools.route import ui as rui
        from klayout_tools.schematic import ui as sdl_ui
        from klayout_tools.verify import ui as verify_ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.resize(1300, 850)
        mw.create_layout("sky130A", 1)
        v = mw.current_view()
        cv = v.active_cellview()
        ly = cv.layout()
        top = cv.cell = ly.create_cell("t")
        MET1 = ly.layer(68, 20)
        top.shapes(MET1).insert(pya.DBox(0, 0, 1, 1))
        drc, sdl = verify_ui._instance, sdl_ui._instance
        sdl.session._store(ly, top.name, {"instances": {}, "ports": []}, None, "sky130A")
        node = pya.LayerProperties()
        node.source = "68/20@1"
        v.insert_layer(v.begin_layers(), node)              # the box tool draws on the first layer
        v.max_hier()
        overlay_view.tick()
        events()
        v.zoom_box(pya.DBox(-2, -3, 6, 4))
        drc.timer.interval = sdl.timer.interval = 60000
        checks, check = [], sdl.check
        sdl.check = lambda *args, **kw: checks.append(1) or check(*args, **kw)
        for action, toggle in ((drc.a_live, drc.toggle_live), (sdl.a_live, sdl.toggle_live)):
            action.checked = True
            toggle()
        events()
        started = []                                         # the deck: its own test is in tools/verify
        drc.run = lambda *args, **kw: started.append(1)

        def pixel(x, y):
            box = v.box()
            scale = v.viewport_width() / box.width()
            return pya.Point(round((x - box.left) * scale), round((box.top - y) * scale))

        def click(x, y):
            v.send_mouse_move_event(pixel(x, y), 0)
            v.send_mouse_press_event(pixel(x, y), LEFT)
            v.send_mouse_release_event(pixel(x, y), LEFT)

        def seen(edit):
            """What the two show after ``edit``: the quick check's rules, the connectivity checks and decks it took."""
            checks.clear()
            started.clear()
            edit()
            events()
            return {"rules": sorted({r for r, _ in (drc.last_result or {}).get(0, [])}), "checks": len(checks),
                    "decks": len(started), "shapes": top.shapes(MET1).size()}

        def draw():
            v.switch_mode("box")
            v.current_layer = v.begin_layers()
            click(1.08, 0)
            v.send_mouse_move_event(pixel(1.5, 0.5), 0)
            click(2, 1)

        def move(dx):
            v.switch_mode("select")
            v.clear_selection()
            v.switch_mode("move")
            click(1.6, 0.5)
            v.send_mouse_move_event(pixel(1.6 + dx / 2, 0.5), 0)
            click(1.6 + dx, 0.5)

        def item(name):
            return lambda: mw.menu().action("edit_menu." + name).trigger()

        notes["drawn"] = seen(draw)
        notes["moved"] = seen(lambda: move(1))
        notes["undone"] = seen(item("undo"))
        v.switch_mode("select")
        v.clear_selection()
        click(1.6, 0.5)
        notes["deleted"] = seen(item("delete"))
        notes["script"] = seen(lambda: top.shapes(MET1).insert(pya.DBox(1.08, 0, 2, 1)))
        drc._tick()                                          # as the polling finds it
        sdl._tick()
        notes["polled"] = seen(lambda: None)
        sdl._tick()

        def route():
            v.switch_mode(rui.TOOL)
            tool = rui.plugin_of(v)
            tool.mouse_click_event(pya.DPoint(0.5, 0.5), LEFT, True)
            tool.mouse_moved_event(pya.DPoint(0.5, 3), 0, True)
            tool.mouse_click_event(pya.DPoint(0.5, 3), LEFT, True)
            return tool

        ticks, tick = [], drc._tick
        drc._tick = lambda *args: ticks.append(1) or tick(*args)
        notes["routed"] = seen(route)
        notes["routed"]["looked"] = len(ticks)
        notes["wire ended"] = seen(rui.plugin_of(v).stop)
        # paused for a large layout: Check connectivity, as the message says, and the next poll keeps its result
        large = sdl_ui.MAX_LIVE_UM, sdl_ui.MAX_LARGE_CELL_OBJECTS
        sdl_ui.MAX_LIVE_UM, sdl_ui.MAX_LARGE_CELL_OBJECTS = 0.5, 0
        sdl._tick()
        paused = sdl.paused_context is not None
        sdl.check(show_browser=False)
        sdl._tick()
        notes["paused"] = {"paused": paused, "kept": sdl.last is not None}
        sdl_ui.MAX_LIVE_UM, sdl_ui.MAX_LARGE_CELL_OBJECTS = large
        for action, toggle in ((drc.a_live, drc.toggle_live), (sdl.a_live, sdl.toggle_live)):
            action.checked = False
            toggle()
        ticks.clear()
        notes["live off"] = seen(item("undo"))
        notes["live off"]["looked"] = len(ticks)
    except Exception:          # noqa: BLE001
        notes["error"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
