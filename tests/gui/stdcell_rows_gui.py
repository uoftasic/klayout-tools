# KLayout macro (klayout -e -rm tests/gui/stdcell_rows_gui.py, under Xvfb) for tests/gui/test_stdcell_rows_gui.py
# (SCH-4): on an imported chain of sky130A standard cells, Place standard cells in rows with nothing selected (every
# linked standard cell, two rows), then one Undo. Writes $ROWS_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["ROWS_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools.core import actions, props
        from klayout_tools.schematic import importer, ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["ROWS_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cell = v.active_cellview().cell
        u = ui._instance

        def state():
            return sorted((i.cell.name, str(i.dbbox())) for i in cell.each_inst())

        start = state()
        notes["action"] = actions.get("rooms.place_in_row") is not None
        rep = u.place_in_row(rows=2)
        notes["report"] = {"rows": rep["rows"], "taps": rep["taps"], "endcaps": rep["endcaps"]}
        notes["fills"] = sum(1 for i in cell.each_inst() if i.property(props.STDCELL_FILL))
        notes["moved"] = sorted(n for n, i in importer.instances_by_name(cell).items()
                                if (i.cell.name, str(i.dbbox())) not in start)
        notes["open"] = sorted(u.last.opens) if u.last else None
        mw.cm_undo()
        events()
        notes["undone"] = state() == start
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
