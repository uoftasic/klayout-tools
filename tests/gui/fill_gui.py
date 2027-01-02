"""Driven by test_fill_gui.py inside KLayout (Xvfb): "Fill area with decaps…" (GEN-3) on a copy of the 5T OTA."""

import json
import os
import sys
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
sch = os.environ["SCH"]
out = {}


def sheet():
    with open(sch) as f:
        return f.read()


try:
    from klayout_tools import libraries
    from klayout_tools.core import actions
    from klayout_tools.schematic import importer, ui
    from klayout_tools.workbench import menu
    import klayout_magic_pcells as kmp

    kmp.register("sky130A")
    libraries.register(["sky130A"])
    mw = pya.Application.instance().main_window()
    menu.install()
    u = ui.install()
    u._error = lambda title, e: out.setdefault("errors", []).append("%s: %s" % (title, e))
    out["action"] = actions.get("schematic.decap_fill") is not None
    cv = mw.create_layout("sky130A", 1)
    cv.cell = cv.layout().create_cell("ota5t")
    u.decap_fill(exec_dialog=False)
    out["unlinked"] = not hasattr(u, "fill_widgets")
    u.session.import_netlist(cv.layout(), cv.cell, sch, pdk="sky130A")
    v = mw.current_view()
    before, was = sorted(importer.instances_by_name(cv.cell)), sheet()

    u.decap_fill(exec_dialog=False)
    out["without_ruler"] = u.fill_widgets["area"].currentText
    u.fill_widgets["dialog"].reject()
    ruler = pya.Annotation()
    ruler.p1, ruler.p2 = pya.DPoint(0, -70), pya.DPoint(80, -10)
    v.insert_annotation(ruler)
    u.decap_fill(exec_dialog=False)
    w = u.fill_widgets
    out["start"] = [w[k].currentText for k in ("area", "device", "plus", "minus")]
    out["rows"], out["markers"] = w["table"].rowCount, len(w["state"]["markers"])
    out["full"] = sum(b.C_fF for b in w["state"]["blocks"]) / 1000
    w["target"].setText("5")
    w["look"]()
    out["target"], out["note"] = sum(b.C_fF for b in w["state"]["blocks"]) / 1000, w["note"].text
    w["target"].setText("1000")
    w["look"]()
    out["short"] = w["note"].text
    w["target"].setText("five")
    w["look"]()
    out["bad"] = [w["note"].text, w["add"].isEnabled(), w["accept"]() is None]
    w["target"].setText("")
    w["minus"].setCurrentIndex(w["plus"].currentIndex)
    out["one_net"] = [w["note"].text, w["add"].isEnabled()]
    w["minus"].setCurrentText("VSS")
    devices = [w["device"].itemText(i) for i in range(w["device"].count)]
    w["device"].setCurrentIndex(devices.index("cap_mim_m3_1"))
    out["mim"] = [w["length"].text, w["table"].item(0, 3).text]
    out["only_looked"] = sheet() == was and sorted(importer.instances_by_name(cv.cell)) == before
    w["device"].setCurrentIndex(0)
    from unittest import mock
    full = u.session.update

    def half(*args, **kw):                          # fails after the new devices are in
        full(*args, **kw)
        raise RuntimeError("broke")
    with mock.patch.object(u.session, "update", side_effect=half):
        out["failed"] = [w["accept"]() is None, out.pop("errors"), sheet() == was]
    mw.cm_undo()
    out["failed"].append(sorted(importer.instances_by_name(cv.cell)) == before)
    got = w["accept"]()
    out["added"] = got["added"]
    out["after"] = sorted(set(importer.instances_by_name(cv.cell)) - set(before))
    out["in_sheet"] = [sheet().startswith(was), all("name=%s" % n[1:] in sheet() for n in got["added"])]
    out["report"], out["cleared"] = u.fill_report, len(w["state"]["markers"])
    out["checked"] = [u.last is not None, len(u.last.shorts)]
    mw.cm_undo()
    out["undone"] = sorted(importer.instances_by_name(cv.cell)) == before
    mw.cm_redo()
    out["redone"] = sorted(set(importer.instances_by_name(cv.cell)) - set(before))
    with open(sch, "a") as f:                       # edited since: the dialog doesn't open
        f.write("T {edited} 0 0 0 0 0.2 0.2 {}\n")
    del u.fill_widgets
    u.decap_fill(exec_dialog=False)
    out["stale"] = [not hasattr(u, "fill_widgets"), out.get("errors")]
except Exception:
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
pya.Application.instance().exit(0)
