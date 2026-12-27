"""Driven by test_limits_gui.py inside KLayout (Xvfb): Layout limits on a layout without a schematic (TPO-1)."""

import json
import os
import sys
import time
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
gds = os.environ["GDS"]
out = {}
try:
    from klayout_tools import libraries
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import actions, limits
    from klayout_tools.gen.pcell import ViaStackPCell
    from klayout_tools.verify import engine
    from klayout_tools.workbench import generators, menu, overlay_view
    from klayout_tools.workbench import limits as ui

    mw = pya.Application.instance().main_window()
    mw.load_layout(gds, "sky130A", 0)
    menu.install()
    libraries.register(["sky130A"])
    overlay_view.tick()
    v = mw.current_view()
    cv = v.cellview(0)
    ly = cv.layout()
    table = pdk_rules.get("sky130A")
    out["action"] = actions.get("verify.limits") is not None
    out["cells_before"] = [c.split(": ")[1] for c in generators.placeable(v)]

    dlg, read, widgets = ui.dialog(table, limits.get(ly), exec_dialog=False)
    out["empty"] = read()
    widgets["top"].currentIndex = widgets["top"].findText("met3")
    widgets["forbid"].text = "HW_FET, *cap_mim*"
    values = read()
    ui.set_limits(v, *values)
    out["set"] = limits.get(ly)
    dlg, read, widgets = ui.dialog(table, limits.get(ly), exec_dialog=False)
    out["again"] = read()
    out["dirty"] = cv.is_dirty()
    mw.cm_undo()
    out["undone"] = limits.get(ly)
    mw.cm_redo()
    out["redone"] = limits.get(ly)

    out["cells_after"] = [c.split(": ")[1] for c in generators.placeable(v)]
    found = engine.check_area(ly, cv.cell, pya.DBox(-1, -1, 12, 12), "sky130A", tiers=(0,))[0]
    out["marks"] = [r for r, _ in found]

    def icon(top):
        """The VIA_STACK form's state for its top metal, as KLayout asks the PCell for it."""
        pcell = ViaStackPCell("sky130A")
        states = pya.PCellParameterStates()
        for p in pcell.get_parameters():
            states.parameter(p.name).value = p.default
        states.parameter("top").value = top
        pcell._param_states = states
        pcell.callback_impl("top")
        return states.parameter("top").tooltip
    out["form"] = {m: icon(m) for m in ("met3", "met4")}

    try:
        generators.mesh_over(v, "VSS", [("met4", "h", 1.0, 4.0)], outline=pya.DBox(0, 0, 10, 10))
        out["mesh"] = "drawn"
    except ValueError as e:
        out["mesh"] = str(e)
    inst, rep = generators.wall_around(v, "VSS", outline=pya.DBox(20, 0, 30, 10))
    out["wall_top"] = rep["levels"][-1]

    overlay_view.tick()
    time.sleep(1.1)                                 # a new modification time for the saved file
    v.save_as(0, gds, pya.SaveLayoutOptions())
    overlay_view.tick()
    with open(gds + ".kt.json") as f:
        out["saved"] = json.load(f)
    mw.load_layout(gds, "sky130A", 1)
    overlay_view.tick()
    out["reopened"] = limits.get(mw.current_view().cellview(0).layout())
except Exception:          # noqa: BLE001
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
os._exit(0)
