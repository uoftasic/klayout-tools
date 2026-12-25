# KLayout macro (klayout -e -rm tests/gui/refit_gui.py, under Xvfb) for tests/gui/test_refit_gui.py (RTE-4): Reconnect
# changed devices after a device's parameters were changed as in its dialog, with nothing selected, then one Undo; then
# with a device selected that fits as it is. Writes $REFIT_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["REFIT_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.route import ui as route_ui
        from klayout_tools.schematic import importer, ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["REFIT_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cv = v.active_cellview()
        cell, u, messages = cv.cell, ui._instance, []

        def state():
            u.check(show_browser=False)
            wires = sorted("%s %s" % (cv.layout().get_info(li), s.to_s()) for li in cv.layout().layer_indexes()
                           for s in cell.shapes(li).each() if route_ui.branches.ownership(s) is not None)
            return {"shorts": u.last.shorts, "opens": sorted(u.last.opens), "wires": wires}

        class Window:                               # the main window, with its status bar messages kept
            def __getattr__(self, name):
                return getattr(mw, name)

            def message(self, text, *args):
                messages.append(text)
                return mw.message(text, *args)

        class App:
            def main_window(self):
                return Window()

        def reconnect():
            real = pya.Application.instance
            pya.Application.instance = staticmethod(App)
            try:
                actions.trigger("route.reconnect_changed")          # as a menu click
            finally:
                pya.Application.instance = real
            events()
            return next(m for m in reversed(messages) if m.startswith("Reconnect changed devices"))

        def picture(name):
            if os.environ.get("REFIT_PNG"):
                v.zoom_fit()
                v.max_hier()
                events()
                v.save_image(os.environ["REFIT_PNG"] % name, 1200, 1000)

        route_ui.adopt_wiring(v, quiet=True)
        notes["routed"] = state()
        v.transaction("PCell parameters")
        importer.instances_by_name(cell)["XM5"].change_pcell_parameters({"nf": 4})
        v.commit()
        events()
        notes["changed"] = state()
        picture("changed")
        notes["message"] = reconnect()
        notes["reconnected"] = state()
        picture("reconnected")
        mw.cm_undo()
        events()
        notes["undone"] = state()
        mw.cm_undo()                                # the parameters, too
        events()
        p = pya.ObjectInstPath()
        p.cv_index, p.top = cv.index(), cell.cell_index()
        p.append_path(pya.InstElement(importer.instances_by_name(cell)["XM1"]))
        v.object_selection = [p]
        notes["selected"] = reconnect()
        v.object_selection = []
        notes["nothing"] = reconnect()
        notes["end"] = state()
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
