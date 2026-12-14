# KLayout macro (klayout -e -rm tests/gui/manual_mode_gui.py, under Xvfb) for tests/gui/test_manual_mode_gui.py:
# Manual mode on the 5T OTA. Flatten selected instances on XM1: the instance goes, its shapes land in the top cell,
# one Undo brings it back (one undo step per GUI edit). Run LVS against netlist with a reference whose top
# subcircuit has another name: it matches, and a reference with XM1 resized does not. Writes $MANUAL_OUT (JSON), ends
# with os._exit.

import json
import os
import time
import traceback
from unittest.mock import patch

import pya

OUT = os.environ["MANUAL_OUT"]
notes = {}


def events(n=10):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.05)


def lvs_against(path, v, cv):
    from klayout_tools.core import actions
    from klayout_tools.workbench import lvs as lvs_run
    with patch.object(pya.FileDialog, "ask_open_file_name", return_value=path):
        actions.trigger("verify.lvs_reference")
    deadline = time.monotonic() + 300
    while (lvs_run.result(v, cv, manual=True) or {}).get("status") == "running" and time.monotonic() < deadline:
        events(1)
    got = lvs_run.result(v, cv, manual=True) or {}
    return {"status": got.get("status"), "matched": got.get("matched"), "message": got.get("message")}


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.schematic.importer import instances_by_name
        from klayout_tools.workbench import lvs as lvs_run
        from klayout_tools.workbench import menu
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["MANUAL_GDS"], "sky130A", 0)
        events()                    # KLayout clears the undo history once the loaded layout is settled
        v = mw.current_view()
        cv = v.active_cellview()
        top = cv.cell

        def state():
            return {"names": sorted(instances_by_name(top)), "instances": top.child_instances(),
                    "shapes": sum(top.shapes(li).size() for li in cv.layout().layer_indexes())}

        before = state()
        actions.trigger(menu.MANUAL_MODE)
        notes["manual"] = menu.manual_mode()
        actions.trigger("workbench.flatten_instances")             # nothing selected: refused, nothing changes
        notes["empty_unchanged"] = state() == before and not mw.manager().has_undo()
        p = pya.ObjectInstPath()
        p.cv_index, p.top = cv.index(), top.cell_index()
        p.append_path(pya.InstElement(instances_by_name(top)["XM1"]))
        v.object_selection = [p]
        actions.trigger("workbench.flatten_instances")
        events()
        after = state()
        notes["flattened"] = {"gone": "XM1" not in after["names"],
                              "one_less": after["instances"] == before["instances"] - 1,
                              "more_shapes": after["shapes"] > before["shapes"],
                              "selection_cleared": len(v.object_selection) == 0}
        mw.cm_undo()
        events()
        notes["undone"] = state() == before
        notes["one_step"] = not mw.manager().has_undo()
        notes["lvs_renamed"] = lvs_against(os.environ["MANUAL_REF"], v, cv)
        notes["lvs_resized"] = lvs_against(os.environ["MANUAL_REF_BAD"], v, cv)
        notes["linked_lvs_untouched"] = lvs_run.result(v, cv) is None      # the linked run has its own record
        actions.trigger(menu.MANUAL_MODE)
        notes["manual_off"] = not menu.manual_mode()
    except Exception:
        notes["error"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f)
    os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
