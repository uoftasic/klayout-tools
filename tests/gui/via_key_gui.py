# KLayout macro (klayout -e -rm tests/gui/via_key_gui.py, under Xvfb) for tests/gui/test_via_key_gui.py (RTE-18): V and
# Shift+V pressed in the Route tool. The leg and its via are one Undo and one Backspace, a refusal changes nothing and
# says why, and the wire goes on in the next layer. Writes $VIA_OUT (JSON), a screenshot to $VIA_PNG when set, and ends
# KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["VIA_OUT"]
V, BACKSPACE = 0x56, 0x01000003
notes = {}


def events(n=10):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def run():
    try:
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
        MET1, MET2, VIA, MET3 = (ly.layer(*ld) for ld in ((68, 20), (69, 20), (68, 44), (70, 20)))
        top.shapes(MET1).insert(pya.DBox(0, 0, 1, 1))
        top.shapes(MET2).insert(pya.DBox(8, -2, 10, 3))                     # in the way of a via at x 8 to 10
        sdl_ui._instance.session._store(ly, top.name, {"instances": {}, "ports": []}, None, "sky130A")
        v.add_missing_layers()
        v.max_hier()
        overlay_view.tick()
        events()
        v.zoom_box(pya.DBox(-1, -4, 12, 5))
        said = []

        def shapes():
            return [top.shapes(li).size() for li in (MET1, VIA, MET2, MET3)]

        def key(code, shift=False):
            v.send_key_press_event(code, pya.ButtonState.ShiftKey if shift else 0)
            events()

        def state():
            w = tool.wiring
            return {"shapes": shapes(), "layer": w.layer_name() if w else None, "legs": len(w.legs) if w else None,
                    "at": str(w.point[1].to_dtype(ly.dbu)) if w else None}

        v.switch_mode(rui.TOOL)
        tool = rui.plugin_of(v)
        key(V)                                                              # no wire yet: nothing
        notes["no wire"] = state()

        def move(x, y):
            tool.mouse_moved_event(pya.DPoint(x, y), 0, True)

        def refusal(code, shift=False):
            """The message of a refused key."""
            real = pya.MainWindow.message
            said.clear()
            pya.MainWindow.message = lambda self, text, *more: said.append(text) or real(self, text, *more)
            try:
                key(code, shift)
            finally:
                pya.MainWindow.message = real
            return [t for t in said if t.startswith("Route: no via")]

        tool.mouse_click_event(pya.DPoint(0.5, 0.5), pya.ButtonState.LeftButton, True)
        move(5, 0.5)
        notes["start"] = state()
        key(V)
        notes["up"] = state()
        move(5, 3)
        if os.environ.get("VIA_PNG"):
            events()
            mw.grab().save(os.environ["VIA_PNG"])
        key(V, shift=True)
        notes["down"] = state()
        move(9, 0.5)
        notes["refused"] = [refusal(V), state()]
        key(0x30)                                                           # 0: li
        notes["refused below"] = [refusal(V, shift=True), state()["shapes"]]
        key(0x31)                                                           # 1: met1 again
        key(BACKSPACE)                                                      # the second leg and its via
        notes["back"] = state()
        mw.cm_undo()                                                        # what Backspace did
        mw.cm_undo()                                                        # Shift+V
        notes["undone"] = shapes()
        mw.cm_undo()                                                        # V
        notes["undone twice"] = shapes()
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
