# KLayout macro (klayout -e -rm tests/gui/drag_gui.py, under Xvfb) for tests/gui/test_drag_gui.py (RTE-10): the Drag
# Segment tool with mouse and key events sent through KLayout's view, on one wire of met1 and met2 between two pads: a
# drag, a drag into other metal, splitting with double clicks, snapping, corners, and undo after each. Writes $DRAG_OUT
# (JSON) and quits KLayout.

import json
import os
import time
import traceback

import pya

OUT = os.environ["DRAG_OUT"]
LEFT, RIGHT, CTRL = pya.ButtonState.LeftButton, pya.ButtonState.RightButton, pya.ButtonState.ControlKey
WIRE = [("met1", 0, 0), ("met1", 0, 2000), ("met2", 0, 2000), ("met2", 6000, 2000), ("met1", 6000, 2000),
        ("met1", 6000, 0)]
notes, keep = {}, []


def events(n=5):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def draw(ly, top, table, nodes, **record):
    """A routed wire along ``nodes``."""
    from klayout_tools import route
    from klayout_tools.route.branches import Branch
    r = route.Router(ly, top, table)
    r.x0 = r.y0 = 0
    z = {layer.name: k for k, layer in enumerate(r.layers)}
    shapes, _ = r._draw([(z[name], pya.Point(x, y)) for name, x, y in nodes])
    Branch(ly, top, table).insert(shapes, **record)


def layout(mw):
    """The wire between two pads, a met2 bar 1.5 um above it and the port label OUT on it: (view, cell, table)."""
    from klayout_tools import pdk
    from klayout_tools.schematic import ui as sdl_ui
    from klayout_tools.workbench import overlay_view
    table = pdk.get("sky130A")
    mw.create_layout("sky130A", 1)
    view = mw.current_view()
    cv = view.active_cellview()
    ly = cv.layout()
    top = cv.cell = ly.create_cell("t")
    for x in (0, 6):
        top.shapes(ly.layer(68, 20)).insert(pya.DBox(x - .25, -.25, x + .25, .25))
    top.shapes(ly.layer(69, 20)).insert(pya.DBox(1, 3.5, 5, 3.8))
    draw(ly, top, table, WIRE, centreline=WIRE)
    top.shapes(ly.layer(69, 5)).insert(pya.DText("OUT", 3, 2))
    sdl_ui._instance.session._store(ly, top.name, {"instances": {}, "ports": ["OUT"]}, None, "sky130A")
    view.add_missing_layers()
    view.max_hier()
    overlay_view.tick()
    events()
    view.zoom_box(pya.DBox(-2, -2, 8, 5))
    return view, top, table


def walk():
    from klayout_tools.route import drag, drag_ui
    from klayout_tools.route import ui as rui
    from klayout_tools.route.branches import ownership
    mw = pya.Application.instance().main_window()
    mw.resize(1300, 850)
    view, cell, table = layout(mw)
    ly = cell.layout()
    other = mw.menu().action("zoom_menu.zoom_fit")                  # a menu item with one of the tool's keys
    bound, other.shortcut = other.shortcut, "B"
    view.switch_mode(rui.TOOL)
    view.switch_mode(drag_ui.TOOL)
    notes["key"] = [other.effective_shortcut()]
    tool = rui.plugin_of(view, drag_ui.TOOL)

    def pixel(x, y):
        p = view.viewport_trans() * pya.DPoint(x, y)
        return pya.DPoint(p.x, view.viewport_height() - 1 - p.y)

    def move(x, y, keys=0):
        view.send_mouse_move_event(pixel(x, y), keys)
        events()

    def press(x, y):
        move(x, y)
        view.send_mouse_press_event(pixel(x, y), LEFT)

    def release(x, y, keys=0):
        view.send_mouse_release_event(pixel(x, y), LEFT | keys)
        events()

    def carry(start, end, keys=0):
        """Press at ``start``, move to ``end`` and release there."""
        press(*start)
        for k in (.5, 1):
            move(start[0] + (end[0] - start[0]) * k, start[1] + (end[1] - start[1]) * k, LEFT | keys)
        release(*end, keys)

    def click(x, y, button=LEFT):
        move(x, y)
        view.send_mouse_press_event(pixel(x, y), button)
        view.send_mouse_release_event(pixel(x, y), button)
        events()

    def double(x, y):
        click(x, y)
        view.send_mouse_double_clicked_event(pixel(x, y), LEFT)
        view.send_mouse_release_event(pixel(x, y), LEFT)
        events()

    def key(code):
        view.send_key_press_event(code, 0)
        events()

    def wire():
        """The centreline, and where the label is on met2 (None: not there)."""
        name = next(t[0] for s in cell.shapes(ly.layer(68, 20)).each() if (t := ownership(s)) is not None)
        chain, = drag.chains(ly, cell, table, name)
        at = [s.text.position() for s in cell.shapes(ly.layer(69, 5)).each() if s.is_text()]
        return [[n, p.x, p.y] for n, p in chain.nodes], [at[0].x, at[0].y] if at else None

    def undo():
        """Edit > Undo, once KLayout has enabled it."""
        action = mw.menu().action("edit_menu.undo")
        for _ in range(50):
            if action.is_effective_enabled():
                break
            events()
        action.trigger()
        events()
        return wire()

    def pending():
        return tool.chain is not None

    notes["start"] = wire()
    move(3, 2)
    notes["hover"] = len(tool.hover)
    carry((3, 2), (3, 1.2))
    notes["dragged"], notes["dragged undone"] = wire(), undo()
    carry((0, 1), (-.6, 1))                                         # a run that ends on a pad
    notes["jog"], notes["jog undone"] = wire(), undo()
    carry((3, 2), (3, 3.4))                                         # onto the bar: red, and it stays pending
    double(3, 3.4)
    notes["into the bar"] = wire(), pending(), len(tool.markers) > 2, len(tool.marks)
    click(3, 3.4, RIGHT)
    notes["cancelled"] = pending(), view.mode_name() == drag_ui.TOOL

    double(2, 2)
    notes["one mark"] = [[n, p.x, p.y] for n, p in tool.marks], pending(), len(tool.mark_lines)
    double(4, 2)
    carry((3, 2), (3, 1.4))
    notes["bump"], notes["marks after it"], notes["bump undone"] = wire(), len(tool.marks), undo()
    double(2, 2)
    double(2, 2)
    notes["mark taken away"] = len(tool.marks)
    double(2, 2)
    click(2, 2, RIGHT)
    notes["right click"] = len(tool.marks), view.mode_name() == drag_ui.TOOL
    double(2, 2)
    view.switch_mode("select")
    notes["key"].append(other.effective_shortcut())
    other.shortcut = bound
    view.switch_mode(drag_ui.TOOL)
    notes["another tool"] = len(tool.marks)

    near = tool._reach() * .6                                       # in line with the pads, and with Ctrl held
    carry((3, 2), (3, near))
    notes["snapped"], notes["snapped undone"] = wire(), undo()
    carry((3, 2), (3, near), CTRL)
    notes["not snapped"] = wire()
    undo()
    press(3, 2)
    move(3, 1, LEFT)
    move(3, near, LEFT)
    notes["line shown"] = len(tool.markers)
    click(3, near, RIGHT)
    tool.reset()

    move(0, 2)
    notes["hover on a corner"] = len(tool.hover)
    key(0x2f)
    notes["corner"], notes["corner undone"] = wire(), undo()
    move(3, 2)
    key(0x42)
    notes["no corner"] = wire()

    shape = cell.shapes(ly.layer(68, 20)).insert(pya.DBox(2, -1, 3, 1))     # where the flipped corner would go
    move(0, 2)
    key(0x2f)
    notes["refused"] = [wire(), len(tool.markers) > 2]
    move(0, 1.2)
    notes["refused"].append(len(tool.markers))
    shape.delete()

    click(3, 2)                                                     # click, move, double click: placed, not split
    move(3, 1.2)
    double(3, 1.2)
    notes["double click places"], notes["marks then"], notes["undone"] = wire(), len(tool.marks), undo()

    draw(ly, cell, table, [("met2", 4500, 2000), ("met2", 4500, 3200)])     # lands on the run; no centreline recorded

    def landing():
        near = pya.Box(4450, 3000, 4550, 3100)
        return [str(s.bbox()) for s in cell.shapes(ly.layer(69, 20)).each_touching(near)]

    notes["landing"] = [landing()]
    press(3, 2)
    move(3, 1.6, LEFT)
    tool.preview()
    notes["landing"].append(len(tool._plan().others))
    release(3, 1.2)
    notes["landing"].append(landing())
    undo()
    notes["landing"].append(landing())


def run():
    try:
        walk()
    except Exception:          # noqa: BLE001
        notes["exception"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    app = pya.Application.instance()

    def leave():
        dialog = app.activeModalWidget()        # KLayout's tip on hidden cells: with it open, exit does nothing
        if dialog is not None:
            dialog.reject()
        else:
            app.exit(0)

    end = pya.QTimer(app.main_window())
    end.interval, end.timeout = 200, leave
    end.start()
    keep.append(end)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
