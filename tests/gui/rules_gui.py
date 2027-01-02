"""Driven by test_rules_gui.py inside KLayout (Xvfb): net rules (RTE-7) from the dialog to the wires, on the 5T OTA."""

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


def text():
    with open(rules_file) as f:
        return f.read()


try:
    from klayout_tools import libraries
    from klayout_tools.core import actions
    from klayout_tools.route import interactive, maze, ui as rui
    from klayout_tools.route.branches import width_of
    from klayout_tools.schematic import importer, ui
    from klayout_tools.workbench import menu
    import klayout_magic_pcells as kmp

    kmp.register("sky130A")
    libraries.register(["sky130A"])
    mw = pya.Application.instance().main_window()
    menu.install()
    u = ui.install()
    out["action"] = actions.get("route.rules") is not None
    cv = mw.create_layout("sky130A", 1)
    cv.cell = cv.layout().create_cell("ota5t")
    u.session.import_netlist(cv.layout(), cv.cell, net, pdk="sky130A")
    places = {"3": (-7, 10), "4": (7, 10), "1": (-7, 0), "2": (7, 0), "5": (0, -10)}
    for name, inst in importer.instances_by_name(cv.cell).items():
        to = pya.DPoint(*places[name[-1]]) - inst.dbbox().center()
        inst.transform(pya.DTrans(round(to.x / 0.005) * 0.005, round(to.y / 0.005) * 0.005))
    v = mw.current_view()
    v.zoom_fit()

    w = rui.net_rules(v, exec_dialog=False)
    out["nets"] = [w["pool"].item(i).text for i in range(w["pool"].count)]
    for i in range(w["pool"].count):
        w["pool"].item(i).setSelected(w["pool"].item(i).text in ("VDD", "VSS"))
    w["new"]()
    t = w["table"]
    out["row"] = [t.item(0, c).text for c in range(t.columnCount)]
    t.item(0, 2).text = "wide"
    out["bad"] = [w["note"].text, w["ok"].isEnabled()]
    t.item(0, 2).text = "2"
    t.item(0, 4).text = "4"
    out["good"] = [w["note"].text, w["ok"].isEnabled()]
    t.item(0, 1).text = "VDD, VSS, NOPE"
    out["strange"] = [w["note"].text, w["ok"].isEnabled()]
    t.item(0, 1).text = "VDD, VSS"
    out["no_file_yet"] = not os.path.exists(rules_file)
    out["saved"] = w["accept"]()
    out["file"] = text()

    w = rui.net_rules(v, exec_dialog=False)                       # opened again, and the file edited meanwhile
    out["again"] = [w["table"].item(0, c).text for c in range(5)]
    with open(rules_file, "a") as f:
        f.write("# mine\n")
    w["table"].item(0, 2).text = "3"
    out["meanwhile"] = [w["accept"](), w["note"].text, "# mine" in text(), "width: 2" in text()]
    w["dialog"].reject()

    plugin_of = rui.plugin_of
    v.switch_mode(rui.TOOL)
    ctx = rui._context(v)
    u.check(show_browser=False)
    said = []
    real = rui._report
    rui._report = lambda *a, **k: said.append(real(*a, **k)) or said[-1]
    routes, failed = rui.route_all(v)
    out["failed"] = [list(map(str, f)) for f in failed]
    out["widths"] = sorted({(r.net, r.width) for r in routes if r.width}, key=str)
    out["thin_others"] = all(r.width is None for r in routes if r.net not in ("VDD", "VSS"))
    out["report"] = said[-1]
    out["clean"] = u.last.clean
    mw.cm_undo()
    out["undone"] = not any(width_of(s) for li in cv.layout().layer_indexes() for s in cv.cell.shapes(li).each())

    tool = plugin_of(v)                                           # a wire by hand
    pad = cv.layout().layer(68, 20)
    cv.cell.shapes(pad).insert(pya.DBox(-20, -20, -15, -15))      # met1 joined to nothing: no net, no rule
    router = maze.Router(cv.layout(), cv.cell, ctx[3])
    terms = maze.net_terminals(*ctx)
    for name in ("VDD", "VINP"):
        at = next(p for p in (interactive.landing(router, t) for t in terms[name]) if p)
        tool.start(at)
        rule = tool.wiring.rule
        before = tool.wiring.width()
        steps = [tool.wiring.wider() for _ in range(8)]
        out["hand_" + name] = [rule.width if rule else None, round(before, 3), steps]
        tool.stop()
    rui.set_route_width(None)

    with open(rules_file, "w") as f:
        f.write("net_classes:\n  power: {nets: [VDD], width: wide}\n")
    shapes = sum(cv.cell.shapes(li).size() for li in cv.layout().layer_indexes())
    out["broken"] = [rui.route_all(v) is None, rui.net_rules(v, exec_dialog=False) is None,
                     shapes == sum(cv.cell.shapes(li).size() for li in cv.layout().layer_indexes())]
    tool.start(at)
    out["broken"].append(tool.wiring is not None)
    tool.stop()
except Exception:
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
pya.Application.instance().exit(0)
