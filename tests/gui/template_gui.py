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
    with open(os.environ["GDS"] + ".kt.json") as f:
        out["saved"] = json.load(f)
except Exception:          # noqa: BLE001
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
os._exit(0)
