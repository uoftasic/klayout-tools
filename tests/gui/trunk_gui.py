"""Driven by test_trunk_gui.py inside KLayout (Xvfb): the Trunk tool (RTE-7) on the placed 5T OTA."""

import json
import os
import sys
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
net = os.environ["NETLIST"]
LEFT, RIGHT, SHIFT = pya.ButtonState.LeftButton, pya.ButtonState.RightButton, pya.ButtonState.ShiftKey
out = {}


try:
    from klayout_tools import libraries
    from klayout_tools.core import actions
    from klayout_tools.route import trunk_ui, ui as rui
    from klayout_tools.schematic import importer, ui
    from klayout_tools.workbench import menu
    import klayout_magic_pcells as kmp

    kmp.register("sky130A")
    libraries.register(["sky130A"])
    mw = pya.Application.instance().main_window()
    menu.install()
    u = ui.install()
    cv = mw.create_layout("sky130A", 1)
    cv.cell = cv.layout().create_cell("ota5t")
    u.session.import_netlist(cv.layout(), cv.cell, net, pdk="sky130A")
    places = {"3": (-7, 10), "4": (7, 10), "1": (-7, 0), "2": (7, 0), "5": (0, -10)}
    for name, inst in importer.instances_by_name(cv.cell).items():
        to = pya.DPoint(*places[name[-1]]) - inst.dbbox().center()
        inst.transform(pya.DTrans(round(to.x / 0.005) * 0.005, round(to.y / 0.005) * 0.005))
    v = mw.current_view()
    v.zoom_fit()
    with open(os.path.splitext(net)[0] + ".constraints.yaml", "w") as f:
        f.write("net_classes:\n  power: {nets: [VDD, VSS], width: 2.0, vias: 4}\n")

    def shapes():
        return sum(cv.cell.shapes(li).size() for li in cv.layout().layer_indexes())

    def at(x, y, button=LEFT):
        tool.mouse_moved_event(pya.DPoint(x, y), 0, True)
        return tool.mouse_click_event(pya.DPoint(x, y), button, True)

    actions.trigger("route.trunk")
    out["mode"] = v.mode_name() == trunk_ui.TOOL
    tool = rui.plugin_of(v, trunk_ui.TOOL)
    said = []

    class Window:                                                   # the status bar's messages
        def message(self, text, ms=0):
            said.append(text)
    tool.mw = Window()
    asked = []
    real = pya.InputDialog.ask_item
    pya.InputDialog.ask_item = lambda title, label, items, k: asked.append((list(items), k)) or "VDD"
    done = []
    describe = tool.describe
    tool.describe = lambda res: done.append(describe(res)) or done[-1]
    empty = shapes()
    at(-12, 16)                                                     # no metal and no net yet: asked for
    out["asked"] = [asked[0][0][:2], asked[0][1], tool.net]
    line = tool.preview(pya.DPoint(12, 16.7))
    out["preview"] = [line.layer, line.width, line.a.y == line.b.y, line.blocked, len(tool.markers) > 2]
    tool.key_event(0x34, 0)
    out["metal 4"] = tool.line.layer
    tool.key_event(0x36, 0)
    out["metal 6"] = [said[-1], tool.metal]
    tool.key_event(0x34, 0)
    tool.key_event(trunk_ui.KEY_WIDER, 0)
    out["wider"] = [tool.line.layer, tool.line.width]
    tool.key_event(trunk_ui.KEY_NARROWER, 0)
    out["narrower"] = tool.line.width
    at(0, 0, RIGHT)
    out["cancelled"] = [tool.begin is None, len(tool.markers), shapes() == empty, tool.net]
    at(-12, 16)
    at(12, 16.7)
    out["drawn"] = [shapes() > empty, tool.begin is None, done[-1]]
    opens = u.last.opens
    out["open after"] = ["VDD" in opens, "VSS" in opens]
    with_trunk = shapes()

    tool.choose_net("VSS")
    at(-12, 16.5)                                                   # across the VDD trunk
    line = tool.preview(pya.DPoint(12, 16.5))
    out["blocked"] = [bool(line.blocked), tool.markers[0].color & 0xffffff == trunk_ui.RED]
    at(12, 16.5)
    out["refused"] = [shapes() == with_trunk, tool.begin is not None]
    at(0, 0, RIGHT)

    mw.cm_undo()
    out["undone"] = shapes() == empty
    mw.cm_redo()
    out["redone"] = shapes() == with_trunk

    tool.net = None                                                 # the net of the metal that is clicked
    at(0, 16)
    out["from metal"] = tool.net
    at(0, 0, RIGHT)

    # a wire that is there: a trunk without its taps, then Shift+click on it
    engine = tool._engine("VSS")
    line = engine.line("met3", pya.DPoint(-12, -17), pya.DPoint(12, -17))
    engine._route_of(line).insert(cv.layout(), cv.cell, engine.router.T)
    rui.show_layers(v)
    tool.net = "VSS"
    tool.mouse_click_event(pya.DPoint(0, -17), LEFT | SHIFT, True)
    out["tapped"] = [done[-1], "VSS" in u.last.opens, said[-1]]
    tool.net = None
    tool.mouse_click_event(pya.DPoint(-11.5, -17), LEFT | SHIFT, True)
    out["again"] = done[-1]
    at(0, 0, RIGHT)
    out["left"] = v.mode_name() != trunk_ui.TOOL
    pya.InputDialog.ask_item = real
    if os.environ.get("SHOT"):
        v.save_image(os.environ["SHOT"], 900, 900)
except Exception:
    out["error"] = traceback.format_exc()
with open(os.environ["OUT"], "w") as f:
    json.dump(out, f)
pya.Application.instance().exit(0)
