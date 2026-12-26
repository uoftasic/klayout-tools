# KLayout macro (klayout -e -rm tests/gui/halo_gui.py, under Xvfb) for tests/gui/test_halo_gui.py (RTE-1): the Route
# tool's shading while a wire is drawn on a small met1/met2 layout: when it is grown again (layer, width, window), when
# it stays, the gap at a wall, and that nothing is left however the wire ends. Writes $HALO_OUT (JSON), a screenshot to
# $HALO_PNG when set, and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["HALO_OUT"]
notes = {}


def events(n=10):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def run():
    try:
        from klayout_tools.core import props
        from klayout_tools.route import interactive
        from klayout_tools.route import ui as rui
        from klayout_tools.schematic import importer
        from klayout_tools.schematic import ui as sdl_ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.resize(1300, 850)
        mw.create_layout("sky130A", 1)
        v = mw.current_view()
        cv = v.active_cellview()
        ly = cv.layout()
        top = cv.cell = ly.create_cell("t")
        # a net on two pads of met1, and a third pad of another net between them; met2 of that net higher up
        for name, x, y, net in (("a", 0, 0, "N"), ("b", 8, 0, "N"), ("c", 4.015, 0, "M")):       # c off the nodes
            pad = ly.create_cell("pad_" + name)
            pad.shapes(ly.layer(68, 20)).insert(pya.DBox(0, 0, 0.6, 0.6))
            inst = top.insert(pya.DCellInstArray(pad.cell_index(), pya.DTrans(pya.DVector(x, y))))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            pad.shapes(ly.layer(68, 5)).insert(pya.DText("P", 0.3, 0.3))
        top.shapes(ly.layer(69, 20)).insert(pya.DBox(3, 2, 5, 3))
        link = {"instances": {n: {"kind": "block", "terminals": {"P": net}} for n, net in
                              (("a", "N"), ("b", "N"), ("c", "M"))}, "ports": []}
        sdl_ui._instance.session._store(ly, top.name, link, None, "sky130A")
        v.add_missing_layers()
        v.max_hier()
        overlay_view.tick()                  # its overlay layout, made once per view, would end a wire
        events()
        v.zoom_box(pya.DBox(-1, -4, 10, 4))
        v.switch_mode(rui.TOOL)
        tool = rui.plugin_of(v)
        grown, plain = [], interactive.Wiring.halo

        def halo(self):
            grown.append((self.layer_name(), self.net))
            return plain(self)

        def look():
            """(how often the shading was grown since the last look, the outlines' boxes in um, the texts)"""
            n = len(grown)
            grown.clear()
            boxes = []
            if tool.wiring is not None:
                boxes = sorted(str(p.bbox().to_dtype(ly.dbu)) for p in plain(tool.wiring).each())
            return [n, len(tool.halo), boxes]

        def move(x, y, keys=0):
            tool.mouse_moved_event(pya.DPoint(x, y), keys, True)

        def click(x, y, button=pya.ButtonState.LeftButton):
            tool.mouse_click_event(pya.DPoint(x, y), button, True)
            events()

        interactive.Wiring.halo = halo
        gaps, plain_gap = [], interactive.Wiring.gap

        def gap(self, leg):
            found = plain_gap(self, leg)
            gaps.append(found.text if found else None)
            return found

        interactive.Wiring.gap = gap
        notes["before"] = look()
        click(0.3, 0.3)
        notes["start"] = look()
        for k in range(30):
            move(1 + k * 0.05, 1)
        notes["moved"] = look()
        gaps.clear()
        move(3.95, 0.3)                      # against pad c, on the side the wire comes from
        notes["wall"] = [gaps[-1], len(tool.markers)]
        if os.environ.get("HALO_PNG"):
            events()
            mw.grab().save(os.environ["HALO_PNG"])
        click(3.95, 0.3)                     # ended there: the wire's right side, and still the same text
        move(3.95, 0.3)
        wires = [s.dbbox().right for s in top.shapes(ly.layer(68, 20)).each()]
        notes["at the wall"] = [[round(x, 3) for x in wires], gaps[-1]]
        undo = mw.menu().action("edit_menu.undo")
        for _ in range(100):                 # KLayout enables it up to 0.15 s after the edit
            if undo.is_enabled():
                break
            events()
        undo.trigger()
        events()
        notes["undone"] = top.shapes(ly.layer(68, 20)).size()
        click(2, 1.8, pya.ButtonState.RightButton)
        click(0.3, 0.3)
        look()
        move(2, 1.5)
        notes["open"] = gaps[-1]
        tool.key_event(0x32, 0)              # 2: met2
        notes["met2"] = look()
        tool.key_event(0x31, 0)              # 1: back to met1
        tool.key_event(0x5d, 0)              # ]: wider
        notes["wider"] = look()
        tool.key_event(0x5b, 0)
        look()
        click(2, 1.5)                        # a corner: the same window, layer and width
        notes["corner"] = look()
        move(2, 60)                          # out of the window of the grid
        notes["window"] = look()
        move(2, 1.8)
        look()
        click(2, 1.8, pya.ButtonState.RightButton)
        notes["ended"] = look() + [tool.halo_key]
        click(0.3, 0.3)
        notes["again"] = look()
        tool.drag_cancel()                   # Esc
        notes["cancelled"] = look() + [tool.halo_key]
        click(0.3, 0.3)
        v.switch_mode("select")
        events()
        notes["other tool"] = [len(tool.halo), tool.halo_key]
    except Exception:          # noqa: BLE001
        notes["error"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
