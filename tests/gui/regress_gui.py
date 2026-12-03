# KLayout macro (klayout -e -rm tests/gui/regress_gui.py, under Xvfb) for tests/gui/test_regress_gui.py (PLT-7):
# 1. LVS started on the 5T OTA, then the active cell switched to another one while the deck runs: a second run is
#    refused, the sidebar keeps refreshing, and the result lands on the OTA only;
# 2. the sidebar's tab, Verify filter and Live connectivity survive collapsing and reopening the dock;
# 3. Show selection in xschem, a device and a wire, against the xschem the test started ($KT_XSCHEM_PORT).
# Writes $REG_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["REG_OUT"]
notes = {}
app = pya.Application.instance()
mw = app.main_window()


def finish():
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(0)


def fail():
    notes["error"] = traceback.format_exc()
    finish()


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.workbench import lvs
        from klayout_tools.workbench import sidebar as sb
        mw.load_layout(os.environ["REG_GDS"], 0)
        v = mw.current_view()
        cv = v.active_cellview()
        ota = cv.cell
        other = cv.layout().create_cell("other")
        other.shapes(cv.layout().layer(68, 20)).insert(pya.DBox(0, 0, 1, 1))
        panel = sb._instance
        if not panel.dock.isVisible():
            panel.toggle()

        actions.trigger("verify.lvs")
        notes["started"] = (lvs.result(v, cv) or {}).get("status")
        cv.cell = other                                     # switch while the deck runs
        panel.refresh()
        notes["other_while_running"] = lvs.result(v, v.active_cellview())
        actions.trigger("verify.lvs")                       # one run at a time: refused, nothing recorded
        notes["second_run"] = lvs.result(v, v.active_cellview())
        deadline = time.monotonic() + 300
        poll = pya.QTimer(mw)
        poll.interval = 200

        def done():
            try:
                cv_now = v.active_cellview()
                cv_now.cell = ota
                status = (lvs.result(v, cv_now) or {}).get("status")
                cv_now.cell = other
                if status == "running" and time.monotonic() < deadline:
                    return
                poll.stop()
                panel.refresh()                             # the other cell shown: no result for it
                notes["other_after"] = lvs.result(v, v.active_cellview())
                cv_now.cell = ota
                panel.refresh()
                res = lvs.result(v, cv_now)
                notes["ota_after"] = {"status": res["status"], "message": res["message"]}
                settings()
            except Exception:
                fail()

        poll.timeout = done
        poll.start()
    except Exception:
        fail()


def settings():
    from klayout_tools.core import actions
    from klayout_tools.workbench import sidebar as sb
    panel = sb._instance
    panel.tabs.setCurrentIndex(2)
    panel.issue_filter.setCurrentIndex(panel.issue_filter.findText("DRC"))
    live = actions.get("schematic.live")
    if not live.is_checked():
        actions.trigger("schematic.live")
    before = (panel.tabs.currentIndex, panel.issue_filter.currentText, live.is_checked())
    panel.toggle()                                          # collapse
    pya.QApplication.processEvents()
    panel.toggle()                                          # and open again
    pya.QApplication.processEvents()
    panel.refresh()
    after = (panel.tabs.currentIndex, panel.issue_filter.currentText, live.is_checked())
    notes["settings"] = {"before": before, "after": after,
                         "live_box": panel.toggles[0][0].isChecked()}
    xprobe()
    finish()


def xprobe():
    """3. Show selection in xschem (SCH-1): a selected device, then a selected wire of VOUT."""
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.schematic import check, importer
    from klayout_tools.schematic import ui
    v = mw.current_view()
    cv = v.active_cellview()
    u = ui._instance
    p = pya.ObjectInstPath()
    p.cv_index, p.top = cv.index(), cv.cell.cell_index()
    p.append_path(pya.InstElement(importer.instances_by_name(cv.cell)["XM1"]))
    v.object_selection = [p]
    notes["xprobe_device"] = list(u.xprobe())
    T = pdk_rules.get("sky130A")
    label = next(iter(check.port_terminals(cv.layout(), cv.cell, {"VOUT"}, T)))
    li = cv.layout().find_layer(*T.layer(label.layer))
    at = pya.Point.from_dpoint(label.at * (1 / cv.layout().dbu))
    wire = next(s for s in cv.cell.shapes(li).each() if not s.is_text() and s.polygon.inside(at))
    p = pya.ObjectInstPath()
    p.cv_index, p.top, p.layer, p.shape = cv.index(), cv.cell.cell_index(), li, wire
    v.object_selection = [p]
    notes["xprobe_net"] = list(u.xprobe())


t = pya.QTimer(mw)
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
