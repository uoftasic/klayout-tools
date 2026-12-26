# KLayout macro (klayout -e -rm tests/gui/slant_gui.py, under Xvfb) for tests/gui/test_slant_gui.py (RTE-20): A pressed in
# the Route tool, before a wire and while one is drawn, the preview and status line, / with 45 degree bends, li, the
# next wire, and Undo. Writes $SLANT_OUT (JSON), a screenshot to $SLANT_PNG when set, and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["SLANT_OUT"]
A, SLASH = 0x41, 0x2f
notes = {}


def events(n=10):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def run():
    try:
        from klayout_tools.route import interactive, settings
        from klayout_tools.route import ui as rui
        from klayout_tools.schematic import ui as sdl_ui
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
        top.shapes(MET1).insert(pya.DBox(9, -3, 9.5, 4))                    # another net
        sdl_ui._instance.session._store(ly, top.name, {"instances": {}, "ports": []}, None, "sky130A")
        v.add_missing_layers()
        v.max_hier()
        overlay_view.tick()
        events()
        v.zoom_box(pya.DBox(-1, -4, 12, 6))
        said = []
        real = pya.MainWindow.message
        pya.MainWindow.message = lambda self, text, *more: said.append(text) or real(self, text, *more)
        shown, preview = [], interactive.Wiring.preview                     # the legs the tool drew as previews

        def kept(self, *args, **kw):
            shown.append(preview(self, *args, **kw))
            return shown[-1]
        interactive.Wiring.preview = kept

        def key(code):
            v.send_key_press_event(code, 0)
            events()

        def lean(legs):
            """The number of 45 degree steps of ``legs``."""
            return sum(a[1] != b[1] and a[2] != b[2] for leg in legs for a, b in zip(leg.path, leg.path[1:]))

        def bends():
            """What the status line says of the bends, and the previewed leg's 45 degree steps."""
            text = said[-1] if said else ""
            return [next((t for t in ("90 degree bends (all li allows)", "45 degree bends", "90 degree bends")
                          if t in text.split(" - ")[0]), None), lean(shown[-1:])]

        def move(x, y):
            tool.mouse_moved_event(pya.DPoint(x, y), 0, True)
            events()

        def click(x, y):
            tool.mouse_click_event(pya.DPoint(x, y), pya.ButtonState.LeftButton, True)
            events()

        def metal():
            return pya.Region(top.shapes(MET1)).merged()

        v.switch_mode(rui.TOOL)
        tool = rui.plugin_of(v)
        notes["default"] = settings.slanted_bends()
        click(0.5, 0.5)
        move(5, 3)
        notes["right angles"] = bends()
        key(A)                                                              # while the wire is drawn
        notes["slanted"] = bends()
        path = shown[-1].path
        corner = path[next(
            n for n, (a, b) in enumerate(zip(path, path[1:])) if a[1] != b[1] and a[2] != b[2])]
        notes["corner"] = str(tool.wiring._point(*corner[1:]).to_dtype(ly.dbu))
        if os.environ.get("SLANT_PNG"):
            events()
            mw.grab().save(os.environ["SLANT_PNG"])
        key(SLASH)
        notes["flipped"] = bends()
        first = shown[-1].path[:2]
        notes["stretch first"] = first[0][1] != first[1][1] and first[0][2] != first[1][2]
        click(5, 3)
        notes["drawn"] = [metal().count(), all(p.is_rectilinear() for p in metal().each())]
        key(0x30)                                                           # 0: li
        move(7, 5)
        notes["li"] = bends()
        key(0x31)                                                           # 1: met1
        move(7, 4)
        notes["met1 again"] = bends()
        tool.stop()
        mw.cm_undo()
        notes["undone"] = [metal().count(), all(p.is_rectilinear() for p in metal().each())]
        v.switch_mode("ruler")                                              # another tool, and back: remembered
        events()
        v.switch_mode(rui.TOOL)
        tool = rui.plugin_of(v)
        click(0.5, 0.5)
        move(4, 2)
        notes["next wire"] = bends()
        tool.stop()
        said.clear()
        shown.clear()
        key(A)                                                              # before a wire
        notes["off"] = [settings.slanted_bends()] + bends()
        click(0.5, 0.5)
        move(4, 2)
        notes["wire after"] = bends()
        tool.stop()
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
