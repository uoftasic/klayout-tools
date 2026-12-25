"""Driven by test_template_gui.py inside KLayout (Xvfb): New layout from template (TPO-2)."""

import json
import os
import sys
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
out = {}
try:
    from klayout_tools import libraries
    from klayout_tools.core import actions, limits
    from klayout_tools.workbench import menu, overlay_view
    from klayout_tools.workbench import template as ui

    mw = pya.Application.instance().main_window()
    menu.install()
    libraries.register(["sky130A"])
    out["action"] = actions.get("schematic.template") is not None
    t, note = ui.new_layout(os.environ["TEMPLATE"])
    overlay_view.tick()
    v = mw.current_view()
    cv = v.cellview(0)
    out["cell"], out["technology"] = cv.cell.name, cv.technology
    box = cv.cell.dbbox()
    out["box"] = [box.left, box.bottom, box.right, box.top]
    out["limits"] = limits.get(cv.layout())
    out["note"] = note
    out["again"] = ui._symbol(t, os.path.dirname(os.environ["TEMPLATE"]))
    v.save_as(0, os.environ["GDS"], pya.SaveLayoutOptions())
    overlay_view.tick()
    # Check against template (TPO-3): the empty template's pins are on no device; a shape outside, then undone
    from klayout_tools.workbench import template_check
    ui.known.clear()                                 # as in a new session: the file is found beside the layout
    out["found"] = template_check.find(cv)
    actions.trigger("verify.template")
    out["check"] = [rule for rule, _ in template_check._state["last"]]
    v.transaction("outside")
    cv.cell.shapes(cv.layout().layer(69, 20)).insert(pya.DBox(70, 20, 83, 21))
    v.commit()
    actions.trigger("verify.template")
    out["check_outside"] = [rule for rule, _ in template_check._state["last"]]
    out["browser"] = [v.num_rdbs(), v.rdb(0).description, v.rdb(0).num_items()]
    mw.cm_undo()
    actions.trigger("verify.template")
    out["check_undone"] = [rule for rule, _ in template_check._state["last"]]
    with open(os.environ["GDS"] + ".kt.json") as f:
        out["saved"] = json.load(f)
except Exception:          # noqa: BLE001
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
os._exit(0)
