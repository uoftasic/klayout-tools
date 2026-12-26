# KLayout macro (klayout -e -rm tests/gui/fold_gui.py, under Xvfb) for tests/gui/test_fold_gui.py (PLC-3): Fold
# transistors to a height on every device (nothing selected, the height typed into its dialog), then one Undo; then on
# one selected device. Writes $FOLD_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["FOLD_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.schematic import fold, importer, ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["FOLD_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cv = v.active_cellview()
        cell = cv.cell
        u = ui._instance

        def fingers():
            return {n: int(i.pcell_parameters_by_name()["nf"]) for n, i in importer.instances_by_name(cell).items()}

        asked, messages = [], []

        def ask(title, label, value, decimals):
            asked.append([title, label, value, decimals])
            return 6.0

        pya.InputDialog.ask_double = staticmethod(ask)
        plain = u.mw.message
        notes["start"] = fingers()

        class Window:                               # the main window, with its status bar messages kept
            def __getattr__(self, name):
                return getattr(mw, name)

            def message(self, text, *args):
                messages.append(text)
                return plain(text, *args)

        u.mw = Window()
        actions.trigger("rooms.fold")               # as a menu click, with nothing selected
        events()
        notes["asked"], notes["all"], notes["message"] = asked, fingers(), [m for m in messages if "port" not in m][-1]
        notes["parameters"] = len(u.last.parameters) if u.last else None
        if os.environ.get("FOLD_PNG"):
            v.zoom_fit()
            events()
            v.save_image(os.environ["FOLD_PNG"], 1200, 800)
        mw.cm_undo()
        events()
        notes["undone"] = fingers()
        notes["left_after_undo"] = [n for n, i in importer.instances_by_name(cell).items() if fold.fingers(i)]
        u.check(show_browser=False)
        notes["parameters_after_undo"] = len(u.last.parameters) if u.last else None
        p = pya.ObjectInstPath()
        p.cv_index, p.top = cv.index(), cell.cell_index()
        p.append_path(pya.InstElement(importer.instances_by_name(cell)["XMN"]))
        v.object_selection = [p]
        u.fold(limit=6.0)
        notes["one"] = fingers()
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
