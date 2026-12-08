# KLayout macro (klayout -e -rm tests/gui/abut_gui.py, under Xvfb) for tests/gui/test_abut_gui.py (PLC-3): on a
# three-device stack, Abut selected transistors on XM1 and XM2, then one Undo; Chain on all three (selected), then
# one Undo. Writes $ABUT_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["ABUT_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools.schematic import importer, ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["ABUT_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cv = v.active_cellview()
        cell = cv.cell
        u = ui._instance

        def boxes():
            return {n: str(i.dbbox()) for n, i in importer.instances_by_name(cell).items()}

        start = boxes()
        rep = u.abut(["XM1", "XM2"])
        notes["abut"] = {"net": rep["net"], "swapped": rep["swapped"]}
        notes["abut_moved"] = [n for n, b in boxes().items() if b != start[n]]
        notes["abut_open"] = sorted(u.last.pairs) if u.last else None
        mw.cm_undo()
        events()
        notes["abut_undone"] = boxes() == start
        # the record goes with the undo: nothing for the check to report as broken
        from klayout_tools.schematic import abut
        notes["abut_records_after_undo"] = abut.records(cell, u._array_link()[2]["sidecar"])
        u.check(show_browser=False)
        notes["abut_broken_after_undo"] = [list(a[:3]) for a in u.last.abutments] if u.last else None
        # Chain on the selection
        sel = []
        for name, inst in importer.instances_by_name(cell).items():
            p = pya.ObjectInstPath()
            p.cv_index, p.top = cv.index(), cell.cell_index()
            p.append_path(pya.InstElement(inst))
            sel.append(p)
        v.object_selection = sel
        rep = u.chain()
        notes["chain"] = {"abutted": [list(a) for a in rep["abutted"]], "breaks": rep["breaks"],
                          "failed": rep["failed"]}
        notes["chain_open"] = sorted(u.last.pairs) if u.last else None
        mw.cm_undo()
        events()
        notes["chain_undone"] = boxes() == start
        u.check(show_browser=False)
        notes["chain_broken_after_undo"] = [list(a[:3]) for a in u.last.abutments] if u.last else None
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
