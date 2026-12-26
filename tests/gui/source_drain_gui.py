# KLayout macro (klayout -e -rm tests/gui/source_drain_gui.py, under Xvfb) for tests/gui/test_source_drain_gui.py
# (SCH-12): on a NAND gate without wires, in both PDKs, the drain strip of a transistor is tied to its own guard ring
# with a box drawn by the mouse; the flight lines turn round, the Route tool and Route all finish the cell that way, and
# Undo takes it back. Writes $SD_OUT (JSON), the routed layouts to $SD_DIR/<pdk>_routed.gds, pictures beside $SD_PNG
# when set, and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT, FOLDER, PNG = os.environ["SD_OUT"], os.environ["SD_DIR"], os.environ.get("SD_PNG")
LEFT = pya.ButtonState.LeftButton
METAL = {"sky130A": "li", "gf180mcuD": "metal1"}
notes = {}


def events(n=6):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def walk(pdk):
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import actions
    from klayout_tools.route import ui as route_ui
    from klayout_tools.schematic import terminals
    from klayout_tools.schematic import ui as sdl_ui
    from klayout_tools.schematic.importer import instances_by_name
    from klayout_tools.workbench import overlay_view
    mw, sdl, table = pya.Application.instance().main_window(), sdl_ui._instance, pdk_rules.get(pdk)
    cv = mw.load_layout(os.path.join(FOLDER, pdk + ".gds"), pdk, 1)
    view, ly, cell = mw.current_view(), cv.layout(), cv.cell
    view.max_hier()
    overlay_view.tick()
    pya.Application.instance().set_config("edit-grid", "0.005")
    link = sdl.session.link(ly, cv.filename(), cell)["sidecar"]
    name = next(n for n in link["instances"] if n.endswith("M2"))
    layer = METAL[pdk]
    li = ly.layer(*table.layer(layer))
    out = {}

    def pixel(p):
        at = view.viewport_trans() * p
        return pya.DPoint(at.x, view.viewport_height() - 1 - at.y)

    def click(p):
        view.send_mouse_move_event(pixel(p), 0)
        events(2)
        view.send_mouse_press_event(pixel(p), LEFT)
        view.send_mouse_release_event(pixel(p), LEFT)
        events(3)

    def undo():
        action = mw.menu().action("edit_menu.undo")
        for _ in range(50):                             # KLayout enables Undo a little after the edit
            if action.is_enabled():
                break
            events(2)
        action.trigger()
        events()

    def strips(device):
        found = [t for t in terminals.placed(ly, cell, link, table) if t.instance == device and t.name in "DS"]
        return sorted(found, key=lambda t: t.at.x)

    def state(shot=None):
        """What the check says, and which strips of the device (left to right) the flight lines of X and VSS end at."""
        sdl.check(show_browser=False)
        events()
        if shot and PNG:
            view.save_image("%s_%s_%s.png" % (PNG, pdk, shot), 1500, 950)
        res, at = sdl.last, [t.at.x for t in strips(name)]
        ends = {net: sorted({at.index(t.at.x) for pair in res.pairs.get(net, ()) for t in pair
                             if t.instance == name and t.at.x in at}) for net in ("X", "VSS")}
        return {"shorts": res.shorts, "swapped": [n for n, _ in res.swapped], "ends": ends, "clean": res.clean,
                "text": res.summary()}

    left, right = strips(name)
    box = instances_by_name(cell)[name].dbbox()
    view.zoom_box(box.enlarged(1, 1))
    events()
    out["start"] = state("start")
    # the device's metal around the strip on the left: the ring's column is the first piece to its left
    metal = pya.Region(instances_by_name(cell)[name].cell.begin_shapes_rec(li))
    metal = metal.transformed(instances_by_name(cell)[name].cplx_trans).merged()
    y = left.at.y
    row = metal & pya.Region(pya.DBox(box.left, y - 0.01, left.at.x, y + 0.01).to_itype(ly.dbu))
    edge = sorted(p.bbox().to_dtype(ly.dbu).right for p in row.each())[0]
    width = table.width_space(layer)[0]
    node = pya.LayerProperties()
    node.source = "%d/%d@1" % table.layer(layer)
    view.insert_layer(view.begin_layers(), node)
    view.current_layer = view.begin_layers()
    view.switch_mode("box")
    click(pya.DPoint(edge - 0.1, y - width))
    click(pya.DPoint(left.at.x, y + width))
    view.switch_mode("select")
    out["shapes"] = [str(s.dbbox()) for s in cell.shapes(li).each()]
    out["tied"] = state("tied")
    undo()
    out["undone"] = state()
    mw.menu().action("edit_menu.redo").trigger()
    events()
    out["again"] = state()
    # the Route tool: from the strip on the right, whose net is X now, to the other transistor's
    other = next(n for n in link["instances"] if n.endswith("M1"))
    target = next(t for t in strips(other) if t.name == "S")
    view.zoom_box((box + instances_by_name(cell)[other].dbbox()).enlarged(1, 1))
    view.switch_mode(route_ui.TOOL)
    events()
    click(right.at)
    tool = route_ui.plugin_of(view)
    out["wire's net"] = tool.wiring.net if tool.wiring is not None else None
    click(target.at)
    out["wire done"] = tool.wiring is None
    view.switch_mode("select")
    out["wired"] = state("wired")
    actions.trigger("route.all")
    events(20)
    actions.trigger("route.label_ports")
    events(20)
    view.zoom_fit()
    out["routed"] = state("routed")
    ly.write(os.path.join(FOLDER, pdk + "_routed.gds"))
    return out


def run():
    try:
        pya.Application.instance().main_window().resize(1500, 950)
        for pdk in os.environ["SD_PDKS"].split(","):
            notes[pdk] = walk(pdk)
    except Exception:          # noqa: BLE001
        notes["error"] = traceback.format_exc()
    finally:
        with open(OUT, "w") as f:
            json.dump(notes, f, indent=1)
        os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
