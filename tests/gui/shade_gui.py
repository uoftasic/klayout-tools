# KLayout macro (klayout -e -rm tests/gui/shade_gui.py, under Xvfb) for tests/gui/test_shade_gui.py (RTE-23): the
# see-through shading of the Route tool on a small met1 layout: where it lies after a zoom, a resize and on a dark
# background, that the mouse goes through it, the menu item, the pattern where it can't be drawn, and a layout closed
# with it on the screen. Writes $SHADE_OUT (JSON) and quits KLayout the normal way, with the shading on the screen.

import json
import os
import time
import traceback

import pya

OUT = os.environ["SHADE_OUT"]
notes, keep = {}, []


def events(n=10):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def layout(mw):
    """A new layout with two pads of met1 on nets of their own, the Route tool on: (view, tool)."""
    from klayout_tools.core import props
    from klayout_tools.route import ui as rui
    from klayout_tools.schematic import importer
    from klayout_tools.schematic import ui as sdl_ui
    from klayout_tools.workbench import overlay_view
    mw.create_layout("sky130A", 1)
    view = mw.current_view()
    cv = view.active_cellview()
    ly = cv.layout()
    top = cv.cell = ly.create_cell("t")
    for name, x in (("a", 0), ("b", 4)):
        pad = ly.create_cell("pad_" + name)
        pad.shapes(ly.layer(68, 20)).insert(pya.DBox(0, 0, 0.6, 0.6))
        pad.shapes(ly.layer(68, 5)).insert(pya.DText("P", 0.3, 0.3))
        inst = top.insert(pya.DCellInstArray(pad.cell_index(), pya.DTrans(pya.DVector(x, 0))))
        inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
    link = {"instances": {n: {"kind": "block", "terminals": {"P": net}} for n, net in (("a", "N"), ("b", "M"))},
            "ports": []}
    sdl_ui._instance.session._store(ly, top.name, link, None, "sky130A")
    view.add_missing_layers()
    view.max_hier()
    overlay_view.tick()                     # its overlay layout, made once per view, would end a wire
    events()
    view.zoom_box(pya.DBox(-1, -3, 6, 3))
    view.switch_mode(rui.TOOL)
    return view, rui.plugin_of(view)


def walk():
    from klayout_tools.core import actions
    from klayout_tools.route import shade
    app = pya.Application.instance()
    mw = app.main_window()
    mw.resize(1300, 850)
    view, tool = layout(mw)
    dbu = view.active_cellview().layout().dbu
    canvas = shade._canvas(view.widget())

    def begin(tool=tool):
        tool.mouse_click_event(pya.DPoint(0.3, 0.3), pya.ButtonState.LeftButton, True)
        events()

    def look(tool=tool):
        return [type(m).__name__ for m in tool.halo], [p.isVisible() for p in shade._state["panes"].values()]

    def lies():
        """[points in the shading, points outside, wrong ones]: tinted against the same picture without the tint."""
        pane, halo = shade._state["panes"][id(view)], tool.wiring.halo()
        events()
        tinted = canvas.grab().toImage()
        pane.hide()
        plain = canvas.grab().toImage()
        pane.show()
        to, height, out = view.viewport_trans(), view.viewport_height(), [0, 0, 0]
        near = max(1, int(2 / to.mag / dbu))                        # two pixels: the outline itself is left out
        for x in range(5, view.viewport_width() - 5, 9):
            for y in range(5, height - 5, 7):
                p = (to.inverted() * pya.DPoint(x, height - 1 - y)).to_itype(dbu)
                around = pya.Region(pya.Box(p.x - near, p.y - near, p.x + near, p.y + near))
                inside = (around - halo).is_empty()
                if not inside and not (around & halo).is_empty():
                    continue
                a, b = tinted.pixel(x, y), plain.pixel(x, y)
                differs = max(abs((a >> k & 255) - (b >> k & 255)) for k in (0, 8, 16)) > 8
                out[0 if inside else 1] += 1
                out[2] += differs != inside
        return out

    begin()
    notes["wire"] = look()
    middle = view.viewport_trans() * pya.DPoint(4.3, 0.3)           # in the shading
    under = canvas.childAt(pya.QPoint(int(middle.x), int(view.viewport_height() - middle.y)))
    notes["mouse"] = under is None                                  # nothing of the canvas takes the mouse from it
    notes["lies"] = {"start": lies()}
    view.zoom_box(pya.DBox(2.5, -1, 5.5, 1.5))
    notes["lies"]["zoomed"] = lies()
    mw.resize(1000, 700)
    notes["lies"]["resized"] = lies()
    background = app.get_config("background-color")
    app.set_config("background-color", "#000000")
    notes["lies"]["dark"] = lies()
    app.set_config("background-color", background)
    events()
    action = shade._state["action"]
    notes["title"], notes["checked"] = action.title, action.is_checked()
    actions.trigger(shade.ACTION)                                   # off, in the middle of a wire
    events()
    notes["off"] = look() + (app.get_config(shade.CONFIG), tool.wiring is not None)
    actions.trigger(shade.ACTION)
    events()
    notes["on"] = look() + (app.get_config(shade.CONFIG), tool.wiring is not None)

    def broken(self, *_):
        raise RuntimeError("no")

    draw, shade.Pane._draw = shade.Pane._draw, broken               # an error while painting: the pattern
    tool.shade_again()
    events()
    notes["error"] = look() + (shade._state["failed"],)
    shade.Pane._draw = draw
    tool.shade_again()
    notes["after the error"] = look()
    actions.trigger(shade.ACTION)
    actions.trigger(shade.ACTION)
    events()
    notes["tried again"] = look()
    tool.stop()
    events()
    notes["ended"] = look()
    panes, name = dict(shade._state["panes"]), shade.CANVAS         # the drawing area not found: the pattern
    shade._state["panes"].clear()
    shade.CANVAS = "another name"
    begin()
    notes["no canvas"] = look()
    tool.stop()
    shade.CANVAS = name
    shade._state["panes"].update(panes)
    begin()
    mw.close_current_view()                                         # with the shading on the screen
    events()
    _, other = layout(mw)
    begin(other)
    notes["next layout"] = look(other)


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
