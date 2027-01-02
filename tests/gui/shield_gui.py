"""Driven by test_shield_gui.py inside KLayout (Xvfb): "Shield a net..." (RTE-7) on the routed 5T OTA."""

import json
import os
import sys
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
net = os.environ["NETLIST"]
rules_file = os.path.splitext(net)[0] + ".constraints.yaml"
out = {}

try:
    from klayout_tools import libraries
    from klayout_tools.core import actions
    from klayout_tools.route import shield, ui as rui
    from klayout_tools.schematic import importer, ui
    from klayout_tools.workbench import menu
    import klayout_magic_pcells as kmp

    kmp.register("sky130A")
    libraries.register(["sky130A"])
    mw = pya.Application.instance().main_window()
    menu.install()
    u = ui.install()
    out["action"] = actions.get("route.shield") is not None
    cv = mw.create_layout("sky130A", 1)
    cv.cell = cv.layout().create_cell("ota5t")
    u.session.import_netlist(cv.layout(), cv.cell, net, pdk="sky130A")
    places = {"3": (-7, 10), "4": (7, 10), "1": (-7, 0), "2": (7, 0), "5": (0, -10)}
    for name, inst in importer.instances_by_name(cv.cell).items():
        to = pya.DPoint(*places[name[-1]]) - inst.dbbox().center()
        inst.transform(pya.DTrans(round(to.x / 0.005) * 0.005, round(to.y / 0.005) * 0.005))
    v = mw.current_view()
    v.zoom_fit()
    u.check(show_browser=False)
    rui.route_all(v)
    out["routed"] = u.last.clean

    def count(of=None):
        return len(shield.shapes_for(cv.layout(), cv.cell, of))

    table = rui._context(v)[3]
    for name in ("met2", "met1"):                                 # a selected wire of VOUT is offered
        li = cv.layout().layer(*table.layer(name))
        for s in cv.cell.shapes(li).each():
            o = pya.ObjectInstPath()
            o.cv_index, o.top, o.layer, o.shape = cv.index(), cv.cell_index, li, s
            v.object_selection = [o]
            from klayout_tools.route import shield_ui
            if shield_ui.selected_net(v, *rui._context(v)) == "VOUT":
                break
        else:
            continue
        break
    w = rui.shield_net(v, exec_dialog=False)
    out["selected"] = w["pick_net"].currentText
    v.object_selection = []

    w = rui.shield_net(v, exec_dialog=False)
    out["offers"] = [w["pick_by"].currentText, w["file"].isEnabled(), w["remove"].isEnabled()]
    w["choose"]("net", "VSS")
    w["choose"]("by", "VSS")
    out["itself"] = w["ok"].isEnabled()
    w["choose"]("net", "VOUT")
    w["choose"]("by", "VSS")
    done, failed = w["do"]["ok"]()
    out["drawn"] = [count("VOUT") > 0, [list(f) for f in failed], u.last.clean]
    out["text"] = shield.text(done[0])
    mw.cm_undo()
    out["undone"] = count() == 0
    mw.cm_redo()
    out["redone"] = count() > 0

    w = rui.shield_net(v, exec_dialog=False)
    w["choose"]("net", "VOUT")
    out["can_remove"] = w["remove"].isEnabled()
    w["do"]["remove"]()
    out["removed"] = [count() == 0, u.last.clean]

    with open(rules_file, "w") as f:
        f.write("shield:\n  - {net: VOUT, with: VSS, layers: [met2]}\n  - {net: VINP, with: VSS}\n")
    w = rui.shield_net(v, exec_dialog=False)
    out["file"] = [w["file"].isEnabled(), w["file"].text, w["pick_net"].currentText, w["pick_by"].currentText]
    done, failed = w["do"]["file"]()
    out["from_file"] = [[r.net, sorted(r.coverage)] for r in done], [list(f) for f in failed], u.last.clean

    with open(rules_file, "w") as f:
        f.write("shield:\n  - {net: VOUT}\n")
    there = count()
    out["broken"] = [rui.shield_net(v, exec_dialog=False) is None, count() == there]
except Exception:
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
pya.Application.instance().exit(0)
