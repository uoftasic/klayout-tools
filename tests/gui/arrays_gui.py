# KLayout macro (klayout -e -rm tests/gui/arrays_gui.py, under Xvfb) for tests/gui/test_arrays_gui.py: import the
# matched 5T OTA (designs/ota5t_cc), make the input pair a matched array from the selection and the mirror from
# the constraint file, check that each is one undo step, split one and make it again, route all and check.
# Writes $ARR_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import traceback
from unittest.mock import patch

import pya

OUT = os.environ["ARR_OUT"]
WORK = os.environ["ARR_WORK"]
app = pya.Application.instance()
app.set_config("tip-window-hidden", "only-top-level-shown-by-default=3,editor-mode=4")
notes = {}


def finish(code=0):
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(code)


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.schematic import importer
        from klayout_tools.schematic import ui
        u = ui._instance
        mw = app.main_window()
        gds = os.path.join(WORK, "ota5t_cc.gds")
        sch = os.path.join(WORK, "ota5t_cc.sch")
        mw.create_layout("sky130", 1)
        v = mw.current_view()
        cv = v.active_cellview()
        cv.cell = cv.layout().create_cell("ota5t_cc")
        v.save_as(cv.index(), gds, pya.SaveLayoutOptions())

        def names():
            return sorted(importer.instance_name(i) for i in cv.cell.each_inst())

        with patch.object(pya.FileDialog, "ask_open_file_name", return_value=sch), \
                patch.object(pya.InputDialog, "ask_item", return_value="Park in rows"), \
                patch.object(pya.MessageBox, "info"):
            actions.trigger("schematic.import")
        notes["imported"] = names()

        # select XM1 and XM2, Make matched array from selection
        have = importer.instances_by_name(cv.cell)
        sel = []
        for n in ("XM1", "XM2"):
            p = pya.ObjectInstPath()
            p.cv_index, p.top = cv.index(), cv.cell.cell_index()
            p.append_path(pya.InstElement(have[n]))
            sel.append(p)
        v.object_selection = sel
        with patch.object(pya.MessageBox, "question", return_value=pya.MessageBox.Yes) as q:
            actions.trigger("matching.make_array")
        notes["asked_pair"] = q.call_args[0][1] if q.call_args else None
        notes["after_pair"] = names()

        # the rest from the constraint file: only the mirror is left
        with patch.object(pya.MessageBox, "question", return_value=pya.MessageBox.Yes) as q:
            actions.trigger("matching.from_constraints")
        notes["asked_constraints"] = q.call_args[0][1] if q.call_args else None
        notes["after_constraints"] = names()

        # each is one undo step
        mw.cm_undo()
        notes["undo_1"] = names()
        mw.cm_undo()
        notes["undo_2"] = names()
        mw.cm_redo()
        mw.cm_redo()
        notes["redo"] = names()
        # undo both again and make them anew: the link's entries of undone arrays must not block it
        mw.cm_undo()
        mw.cm_undo()
        with patch.object(pya.MessageBox, "question", return_value=pya.MessageBox.Yes):
            actions.trigger("matching.from_constraints")
        notes["again"] = names()
        # split then undo the split: the array is whole again
        have = importer.instances_by_name(cv.cell)
        u.split_array("XM3+XM4")
        mw.cm_undo()
        notes["split_undone"] = names()

        # split the pair (selected), then make it again
        have = importer.instances_by_name(cv.cell)
        p = pya.ObjectInstPath()
        p.cv_index, p.top = cv.index(), cv.cell.cell_index()
        p.append_path(pya.InstElement(have["XM1+XM2"]))
        v.object_selection = [p]
        actions.trigger("matching.split_array")
        notes["split"] = names()
        u.make_array(["XM1", "XM2"], ask=False)
        notes["remade"] = names()

        # place in a column, route, check
        have = importer.instances_by_name(cv.cell)
        y = 0.0
        v.transaction("Place")
        for n in ("XM3+XM4", "XM1+XM2", "XM5"):
            b = have[n].dbbox()
            have[n].transform(pya.DTrans(round(-b.center().x / 0.005) * 0.005, round((y - b.top) / 0.005) * 0.005))
            y = have[n].dbbox().bottom - 3.0
        v.commit()
        actions.trigger("route.all")
        actions.trigger("route.label_ports")
        actions.trigger("schematic.check")
        notes["after_route"] = u.last.summary()
        notes["clean"] = u.last.clean
        notes["constraints"] = [m for _, m, _ in u.last.constraints]
        finish(0)
    except Exception:
        notes["error"] = traceback.format_exc()
        finish(1)


t = pya.QTimer(app.main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
