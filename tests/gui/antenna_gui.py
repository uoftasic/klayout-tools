# KLayout macro (klayout -e -rm tests/gui/antenna_gui.py, under Xvfb) for tests/gui/test_antenna_gui.py (RTE-14): two
# nets with a long met1 wire on a gate. Fix antennas with one wire selected, one Undo, then on the whole cell, and the
# Tapeout checks before and after. Writes $ANT_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["ANT_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.core import actions
        from klayout_tools.schematic import antennas
        from klayout_tools.workbench import menu, overlay_view, tapeout_checks
        mw = pya.Application.instance().main_window()
        menu.install()
        mw.load_layout(os.environ["ANT_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cv = v.active_cellview()
        ly, cell, table = cv.layout(), cv.cell, pdk_rules.get("sky130A")

        def content():
            return sorted((li, str(s)) for li in ly.layer_indexes() for s in cell.shapes(li).each())

        def gates():
            return [[a.layer, round(a.gates[0].center().y)] for a in antennas.violations(ly, cell, table)]

        def checks():
            tapeout_checks.run(v)
            for _ in range(3000):
                events(1)
                if tapeout_checks._state["proc"] is None:
                    break
            last = tapeout_checks.last()
            return last["error"] or [x.plane for x in last["antenna"].violations]

        def panel():
            out, it = [], v.begin_layers()
            while not it.at_end():
                if not it.current().has_children():
                    out.append(it.current().source)
                it.next()
            return [s for s in out if s.split("@")[0] in ("68/44", "69/20")]                # via, met2

        start = content()
        notes["panel_before"] = panel()
        notes["before"], notes["checks_before"] = gates(), checks()
        # the wire of the lower net, selected as a click does
        li = ly.find_layer(*table.layer("met1"))
        wire = max((s for s in cell.shapes(li).each() if s.bbox().width() > 100000), key=lambda s: -s.bbox().bottom)
        o = pya.ObjectInstPath()
        o.cv_index, o.top, o.layer, o.shape = cv.index(), cell.cell_index(), li, wire
        v.object_selection = [o]
        actions.trigger("route.fix_antennas")
        events()
        notes["selected"] = gates()
        mw.cm_undo()
        events()
        notes["panel_undone"] = panel()
        notes["undone"] = content() == start and gates() == notes["before"]
        v.object_selection = []
        actions.trigger("route.fix_antennas")
        events()
        notes["after"], notes["checks_after"] = gates(), checks()
        fixed, notes["panel_after"] = content(), panel()
        v.zoom_box(pya.DBox(-4, -4, 12, 12))
        events()
        if os.environ.get("ANT_PNG"):
            v.max_hier()
            v.save_image(os.environ["ANT_PNG"], 1200, 1200)
        mw.cm_undo()
        events()
        notes["undone_again"] = content() == start
        mw.cm_redo()
        events()
        notes["redone"] = content() == fixed
    except Exception:          # noqa: BLE001
        notes["error"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f)
    os._exit(0)


run()
