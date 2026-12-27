# KLayout macro (klayout -e -rm tests/gui/native_gui.py, under Xvfb) for tests/gui/test_native_gui.py (RTE-21): what is
# shown while KLayout's own Box, Path, Move, Partial and Instance tools are used with the mouse, in both PDKs, and while
# a device of the 5T OTA is moved. Writes $NATIVE_OUT (JSON), pictures beside $NATIVE_PNG when set, and ends KLayout
# with os._exit.

import json
import os
import time
import traceback

import pya

OUT, PNG, OTA = os.environ["NATIVE_OUT"], os.environ.get("NATIVE_PNG"), os.environ["NATIVE_OTA"]
LEFT = pya.ButtonState.LeftButton
METAL2 = {"sky130A": (69, 20), "gf180mcuD": (36, 0)}
notes = {"errors": []}


def events(n=6):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.route import native_ui, shade
        from klayout_tools.schematic import ui as sdl_ui
        from klayout_tools.schematic.importer import instances_by_name
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.resize(1300, 850)
        hooks, sdl = native_ui._state["hooks"], sdl_ui._instance

        def noted(call):
            """KLayout drops what a hook raises: keep it."""
            def inner(*args):
                try:
                    return call(*args)
                except Exception:          # noqa: BLE001
                    notes["errors"].append(traceback.format_exc())
            return inner

        for name in dir(native_ui.Feedback):
            if not name.startswith("__") and name in vars(native_ui.Feedback):
                setattr(hooks, name, noted(getattr(hooks, name)))
        hooks.late.timeout = hooks._draw

        def view():
            return mw.current_view()

        def pixel(x, y):
            box = view().box()
            scale = view().viewport_width() / box.width()
            return pya.Point(round((x - box.left) * scale), round((box.top - y) * scale))

        def move(x, y):
            view().send_mouse_move_event(pixel(x, y), 0)
            events(2)

        def click(x, y):
            move(x, y)
            view().send_mouse_press_event(pixel(x, y), LEFT)
            view().send_mouse_release_event(pixel(x, y), LEFT)
            events(2)

        def edit(item):
            action = mw.menu().action("edit_menu." + item)
            for _ in range(50):                             # KLayout enables Undo a little after the edit
                if action.is_enabled():
                    break
                events(2)
            action.trigger()
            events()

        def shown(shot=None):
            if shot and PNG:
                view().save_image("%s_%s.png" % (PNG, shot), 1200, 800)
            return {"gaps": [g.text for g in hooks.gaps], "lines": len(hooks.markers),
                    "shade": sum(getattr(s, "outlines", 1) for s in hooks.shade)}

        def tool(mode, li=None):
            view().switch_mode("select")
            view().clear_selection()
            view().switch_mode(mode)
            if li is not None:
                view().current_layer = view().begin_layers()

        def broken(*_):
            raise RuntimeError("no")

        def drawing(pdk):
            """Metal 2 at x = 0..1 and 3..4; the shapes go into the gap between them."""
            mw.create_layout(pdk, 1)
            pya.Application.instance().set_config("edit-grid", "0.05")     # coarser than a pixel
            cv = view().active_cellview()
            ly = cv.layout()
            top, sub = ly.create_cell("t"), ly.create_cell("SUB")
            cv.cell = top
            m2 = ly.layer(*METAL2[pdk])
            sub.shapes(m2).insert(pya.DBox(0, 0, 0.5, 0.5))
            for x in (0, 3):
                top.shapes(m2).insert(pya.DBox(x, 0, x + 1, 1))
            node = pya.LayerProperties()
            node.source = "%d/%d@1" % METAL2[pdk]
            # first: ``tool`` makes the first layer the current one (sky130A's technology lists its own layers)
            view().insert_layer(view().begin_layers(), node)
            view().max_hier()
            overlay_view.tick()
            view().zoom_box(pya.DBox(-1, -2, 5, 2))
            events()
            out = {}

            tool("box", m2)
            click(2, 0.2)
            move(1.8, 0.5)
            out["box, room"] = shown()
            move(1.1, 0.8)
            out["box, close"] = shown("box_" + pdk)
            # an error while painting the tint: the pattern takes over at once, not when the walls change
            draw, shade.Pane._draw = shade.Pane._draw, broken
            for tint in [s for s in hooks.shade if hasattr(s, "pane")]:
                tint.pane.drawn = None
                tint.pane.repaint()
            events(10)
            shade.Pane._draw = draw
            out["box, paint failed"] = sorted({type(s).__name__ for s in hooks.shade})
            actions.trigger(shade.ACTION)                   # off and on: the tint is tried again
            actions.trigger(shade.ACTION)
            events()
            click(1.1, 0.8)
            out["box, done"] = shown()
            out["shapes"] = top.shapes(m2).size()
            edit("undo")

            tool("path", m2)
            click(0.5, 0.5)
            move(0.5, 1.5)
            out["path, from the metal"] = shown()
            click(0.5, 1.5)
            move(1.5, 1.5)
            click(3.5, 1.5)
            move(3.5, 1.15)
            out["path, close"] = shown()
            edit("cancel")
            out["path, cancelled"] = shown()

            tool("move")
            click(3.5, 0.5)
            move(3.4, 0.5)
            out["move, its old place"] = shown()
            move(1.6, 0.5)
            out["move, close"] = shown()
            click(1.6, 0.5)
            out["move, done"] = [shown(), str(max(s.dbbox().left for s in top.shapes(m2).each()))]
            edit("undo")

            tool("partial")
            click(3, 0.5)
            move(2.9, 0.5)
            out["partial, room"] = shown()
            move(1.1, 0.5)
            out["partial, close"] = shown()
            edit("cancel")

            pya.Application.instance().set_config("edit-inst-lib-name", "")
            pya.Application.instance().set_config("edit-inst-cell-name", "SUB")
            tool("instance")
            events()
            move(1.7, 0.1)
            out["instance, room"] = shown()
            move(1.1, 0.1)
            out["instance, close"] = shown()
            edit("cancel")

            actions.trigger(native_ui.ACTION)
            tool("box", m2)
            click(2, 0.2)
            move(1.1, 0.8)
            out["switched off"] = [shown(), pya.Application.instance().get_config(native_ui.CONFIG)]
            edit("cancel")
            actions.trigger(native_ui.ACTION)
            out["switched on"] = pya.Application.instance().get_config(native_ui.CONFIG)

            view().zoom_box(pya.DBox(-300, -200, 300, 200))
            events()
            tool("box", m2)
            click(2, 0.2)
            move(1.1, 0.8)
            out["zoomed out"] = shown()
            edit("cancel")
            return out

        def no_tips():
            """KLayout's own hints (the Instance tool's) take the click that opens them."""
            dialog = pya.QApplication.activeModalWidget()
            if dialog is not None:
                dialog.close()

        tips = pya.QTimer(mw)
        tips.interval, tips.timeout = 50, no_tips
        tips.start()
        for pdk in METAL2:
            notes[pdk] = drawing(pdk)
        mw.create_layout("", 1)                             # no PDK, no rules
        cv = view().active_cellview()
        cv.cell = cv.layout().create_cell("t")
        cv.layout().layer(69, 20)
        node = pya.LayerProperties()
        node.source = "69/20@1"
        view().insert_layer(view().end_layers(), node)
        view().zoom_box(pya.DBox(-1, -2, 5, 2))
        tool("box", 0)
        click(1, 0)
        move(2, 1)
        notes["no pdk"] = shown()
        edit("cancel")

        # a device of the OTA, two of whose wires are gone
        cv = mw.load_layout(OTA, "sky130A", 1)
        overlay_view.tick()
        events()
        view().max_hier()
        m2 = cv.layout().layer(*METAL2["sky130A"])
        for shape in list(cv.cell.shapes(m2).each()):
            if shape.dbbox().height() > 5 and abs(shape.dbbox().center().x) > 1.8:
                shape.delete()
        checks, check = [], sdl.check
        sdl.check = lambda *args, **kw: checks.append(1) or check(*args, **kw)
        sdl.check(show_browser=False)
        view().zoom_box(pya.DBox(-9, -11, 9, 11))
        events()

        def lines():
            return sorted([net, round(at.x, 3), round(at.y, 3)] for _, net, at in sdl.net_labels)

        def pick(name):
            device = instances_by_name(cv.cell)[name]
            path = pya.ObjectInstPath()
            path.cv_index, path.top = cv.index(), cv.cell.cell_index()
            path.append_path(pya.InstElement(device))
            view().switch_mode("select")
            view().object_selection = [path]
            view().switch_mode("move")
            return device, device.dbbox().center()

        device, at = pick("XM1")
        notes["ends"] = sorted([sdl.net_labels[k][1], ["XM1" == o for o in owners]] for _, k, _, owners in sdl.flights)
        before = lines()
        click(at.x, at.y)
        move(at.x - 0.05, at.y)
        first = shown()
        move(at.x - 2, at.y + 0.6)
        by = hooks.trans.disp
        notes["device"] = {"before": before, "moved": lines(), "by": [by.x, by.y], "nudged": first,
                           "shown": shown("device")}
        edit("cancel")
        notes["device"]["cancelled"] = [lines(), shown()]
        device, at = pick("XM1")
        checks.clear()
        click(at.x, at.y)
        move(at.x - 1, at.y)
        click(at.x - 2, at.y + 0.6)
        events()
        to = device.dbbox().center() - at
        notes["device"]["placed"] = [round(to.x, 1), round(to.y, 1), len(checks),
                                     sdl.lines_end_on({"XM1": device.dbbox()})]
        edit("undo")
        notes["device"]["undone"] = str(instances_by_name(cv.cell)["XM1"].dbbox().center()) == str(at)
        steps = []
        device, at = pick("XM1")
        click(at.x, at.y)
        for k in range(20):
            start = time.monotonic()
            view().send_mouse_move_event(pixel(at.x - 0.1 * k, at.y), 0)
            steps.append(1000 * (time.monotonic() - start))
        notes["step ms"] = sorted(steps)[10]
        edit("cancel")
    except Exception:          # noqa: BLE001
        notes["error"] = traceback.format_exc()
    try:
        with open(OUT, "w") as f:
            json.dump(notes, f, indent=1)
    finally:
        os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
