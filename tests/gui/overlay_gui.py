"""Driven by test_overlay_gui.py inside KLayout (Xvfb): rooms and pin plans in the view's overlay layout (PLT-5)."""

import json
import os
import sys
import time
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
gds = os.environ["KT_OVERLAY_GDS"]
out = {}
try:
    from klayout_tools.rtl import blocks
    from klayout_tools.schematic import rooms
    from klayout_tools.workbench import menu, overlay_view

    mw = pya.Application.instance().main_window()
    mw.load_layout(gds, 0)
    menu.install()
    overlay_view.tick()
    v = mw.current_view()
    cv = v.cellview(0)
    out["cellviews"], out["active"] = v.cellviews(), v.active_cellview_index
    out["dirty_open"] = [v.cellview(i).is_dirty() for i in range(v.cellviews())]
    have = rooms.read(cv.layout(), cv.cell)
    out["rooms"] = {p: list(r["box"].to_s().replace("(", "").replace(")", "").replace(";", ",").split(","))
                    for p, r in have.items()}
    anchor = next(i for i in cv.cell.each_inst() if i.cell.name.endswith("$rtl"))
    out["pins"] = len(blocks.planned_pins(cv.layout(), anchor))
    v.active_cellview_index = 1                     # a click in the overlay's layer entries
    overlay_view.tick()
    out["active_after"] = v.active_cellview_index
    original = pya.DBox(have["x1"]["box"])
    v.transaction("Grow room")
    rooms._set_box(cv.layout(), cv.cell, have["x1"], have["x1"]["box"].enlarged(1, 1))
    v.commit()
    overlay_view.tick()
    out["dirty_edit"] = [v.cellview(i).is_dirty() for i in range(v.cellviews())]
    mw.cm_undo()
    out["undo"] = rooms.read(cv.layout(), cv.cell)["x1"]["box"] == original
    mw.cm_redo()
    overlay_view.tick()
    time.sleep(1.1)                                 # a new modification time for the saved file
    v.save_as(0, gds, pya.SaveLayoutOptions())      # File > Save
    overlay_view.tick()
    out["dirty_saved"] = [v.cellview(i).is_dirty() for i in range(v.cellviews())]
    with open(gds + ".kt.json") as f:
        out["sidecar_room"] = json.load(f)["overlay"]["mixed_top"]["255/20"]
    back = pya.Layout()
    back.read(gds)
    # an edit made before the timer has seen the view: still there to undo after it has
    mw.load_layout(gds, 1)
    late, lcv = mw.current_view(), mw.current_view().active_cellview()
    late.transaction("Early edit")
    early = lcv.layout().create_cell("EARLY").name
    late.commit()
    out["early_cellviews"] = late.cellviews()
    overlay_view.tick()
    mw.cm_undo()
    out["early_undone"] = lcv.layout().cell(early) is None
    out["gds_255"] = [back.get_info(li).to_s() for li in back.layer_indexes() if back.get_info(li).layer == 255]
except Exception:          # noqa: BLE001
    out["error"] = traceback.format_exc()
with open(os.environ["KT_OVERLAY_OUT"], "w") as f:
    json.dump(out, f)
pya.Application.instance().exit(0)
