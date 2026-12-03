# KLayout macro (klayout -e -rm tests/gui/tutorial_gui.py, under Xvfb) for tests/gui/test_tutorial_gui.py:
# the steps of docs/guide/tutorial-ota5t.md, through the same menu actions, from an empty layout to a saved,
# routed, LVS-matched 5T OTA and its tapeout GDS. Writes $TUT_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback
from unittest.mock import patch

import pya

OUT = os.environ["TUT_OUT"]
WORK = os.environ["TUT_WORK"]
app = pya.Application.instance()
app.set_config("tip-window-hidden", "only-top-level-shown-by-default=3,editor-mode=4")
notes = {}

# The tutorial's placement: three rows, centres in um (step 4)
PLACE = {"XM3": (-4, 8), "XM4": (4, 8), "XM1": (-4, 0), "XM2": (4, 0), "XM5": (0, -8)}


def finish(code=0):
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(code)


def step(name):
    notes.setdefault("steps", []).append(name)
    with open(OUT + ".steps", "a") as f:
        f.write(name + "\n")


def save(mw, v, cv, gds):
    """Step 8, from the event loop: File > Save, then (once the overlay tick wrote it) the link, the tapeout."""
    step('8. save')
    # File > Save on a layout with a name. Not mw.cm_save(): from a macro under Xvfb it hangs once the event loop
    # has run (seen with KLayout 0.30.14 even with no klayout-tools action in between)
    v.save_as(cv.index(), gds, pya.SaveLayoutOptions())
    deadline = time.monotonic() + 10
    poll = pya.QTimer(mw)
    poll.interval = 200

    def saved():
        if not os.path.isfile(gds + ".kt.json") and time.monotonic() < deadline:
            return
        poll.stop()
        try:
            from klayout_tools.core import actions
            notes["link_saved"] = os.path.isfile(gds + ".kt.json")
            if notes["link_saved"]:
                from klayout_tools.schematic import importer
                notes["link_instances"] = sorted(importer.read_link(gds + ".kt.json")["ota5t"]["instances"])
            step("tapeout")
            tapeout = os.path.join(WORK, "ota5t_tapeout.gds")
            with patch.object(pya.FileDialog, "ask_save_file_name", return_value=tapeout):
                actions.trigger("verify.save_tapeout")
            notes["tapeout"] = os.path.isfile(tapeout)
            finish(0)
        except Exception:
            notes["error"] = traceback.format_exc()
            finish(1)

    poll.timeout = saved
    poll.start()


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.schematic import importer
        from klayout_tools.schematic import ui
        from klayout_tools.workbench import lvs as lvs_run
        u = ui._instance
        mw = app.main_window()
        gds = os.path.join(WORK, "ota5t.gds")
        sch = os.path.join(WORK, "ota5t.sch")

        step('2. a new layout')
        # 2. a new layout in the PDK's technology, top cell ota5t, saved at once
        mw.create_layout("sky130", 1)
        v = mw.current_view()
        cv = v.active_cellview()
        cv.cell = cv.layout().create_cell("ota5t")
        v.save_as(cv.index(), gds, pya.SaveLayoutOptions())

        step('3. Import schematic')
        # 3. Import schematic...
        with patch.object(pya.FileDialog, "ask_open_file_name", return_value=sch), \
                patch.object(pya.InputDialog, "ask_item", return_value="Park in rows"), \
                patch.object(pya.MessageBox, "info") as info:
            actions.trigger("schematic.import")
        notes["import"] = info.call_args[0][1] if info.call_args else None
        notes["parked"] = sorted(importer.instance_name(i) for i in cv.cell.each_inst())

        step('4. place')
        # 4. place: drag each device to its row (one move each, as the Move tool would)
        for inst in list(cv.cell.each_inst()):
            x, y = PLACE[importer.instance_name(inst)]
            b = inst.dbbox()
            v.transaction("Move")
            inst.transform(pya.DTrans(round((x - b.center().x) / 0.005) * 0.005,
                                      round((y - b.center().y) / 0.005) * 0.005))
            v.commit()

        step('5. Check connectivity')
        # 5. Check connectivity: the flight lines
        actions.trigger("schematic.check")
        notes["before"] = u.last.summary()

        step('6. Route all')
        # 6. Route all, Label ports, check again
        actions.trigger("route.all")
        actions.trigger("route.label_ports")
        actions.trigger("schematic.check")
        notes["after"] = u.last.summary()
        notes["clean"] = u.last.clean

        step('7. Run LVS')
        actions.trigger("verify.lvs")
        # wait from the event loop: the steps after this run from a timer
        deadline = time.monotonic() + 300
        poll = pya.QTimer(mw)
        poll.interval = 200

        def lvs_done():
            if lvs_run.result(v, cv)["status"] == "running" and time.monotonic() < deadline:
                return
            poll.stop()
            notes["lvs"] = lvs_run.result(v, cv)["message"]
            save(mw, v, cv, gds)

        poll.timeout = lvs_done
        poll.start()
    except Exception:
        notes["error"] = traceback.format_exc()
        finish(1)


t = pya.QTimer(app.main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
