# KLayout macro (klayout -e -rm tests/gui/guides_gui.py, under Xvfb) for tests/gui/test_guides_gui.py (RTE-19): what
# Move Routed shows and snaps to while a transistor of a three-device stack is dragged with the mouse, and how long a
# mouse step takes on the Miller OTA. Writes $GUIDES_OUT (JSON), pictures beside $GUIDES_PNG when set, and ends with
# os._exit.

import json
import os
import time
import traceback
from unittest.mock import patch

import pya

OUT, PNG = os.environ["GUIDES_OUT"], os.environ.get("GUIDES_PNG")
LEFT, CTRL = pya.ButtonState.LeftButton, pya.ButtonState.ControlKey
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.route import guides, move_ui
        from klayout_tools.route import ui as rui
        from klayout_tools.schematic import importer, ui
        from klayout_tools.verify import engine
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.resize(1500, 950)
        u = ui._instance

        def load(path):
            mw.load_layout(path, 0)
            events()
            overlay_view.tick()
            events()
            v = mw.current_view()
            u.check(show_browser=False)
            actions.trigger("route.move_routed")
            return v, v.active_cellview().cell, rui.plugin_of(v, move_ui.TOOL)

        v, cell, tool = load(os.environ["GUIDES_GDS"])
        layout = cell.layout()

        def where():
            return {n: i.dbbox() for n, i in importer.instances_by_name(cell).items()}

        def pixel(p):
            at = v.viewport_trans() * p
            return pya.DPoint(at.x, v.viewport_height() - 1 - at.y)

        def drag(name, by, keys=0, shot=None):
            """``name`` picked and dragged by ``by`` (a DVector) without letting go: what is shown and what holds it."""
            at = where()[name].center()
            v.send_mouse_move_event(pixel(at), keys)
            v.send_mouse_press_event(pixel(at), LEFT | keys)
            for part in (0.5, 0.9, 1.0):
                v.send_mouse_move_event(pixel(at + by * part), LEFT | keys)
            assert tool.name == name, "picked %s" % tool.name
            if shot and PNG:
                events(3)
                v.save_image("%s_%s.png" % (PNG, shot), 1200, 800)
            to = tool.delta.to_dtype(layout.dbu)
            return {"at": [round(to.x, 3), round(to.y, 3)], "holds": [[h.kind, h.axis, h.text] for h in tool.holds],
                    "off": [round((to.x - by.x) * v.viewport_trans().mag, 1),
                            round((to.y - by.y) * v.viewport_trans().mag, 1)],
                    "markers": len(tool.markers), "strip": tool._snap() is not None}

        def flights():
            return sorted([net, round(at.x, 3), round(at.y, 3)] for _, net, at in u.net_labels)

        def deck():
            found = engine.check_area(layout, cell, cell.dbbox().enlarged(1, 1), "sky130A")
            return sorted({r for tier in (0, 1) for r, _ in found[tier]})

        start = where()
        box = start["XM1"] + start["XM2"] + start["XM3"]
        v.zoom_box(box.enlarged(3.0, 4.0))
        events()
        px = 1 / v.viewport_trans().mag
        deck_before = deck()

        # what is drawn: the outline of the shapes, and the flight lines of the device with their ends on it
        before, last = flights(), u.last
        ends = [(k, [t.instance for t in pair]) for k, pair in
                ((net, pair) for net, pairs in sorted(last.pairs.items()) for pair in pairs)]
        notes["lines"] = {"before": before, "ends": ends}
        with patch.object(u, "check") as check:
            notes["shown"] = drag("XM2", pya.DVector(0.6, 3.1), shot="shown")
            notes["body"] = [len(tool.body), tool.body[0][1] == start["XM2"],
                             all((s.bbox() + start["XM2"]) == start["XM2"] for _, s in tool.body[1:])]
            notes["lines"].update(moved=flights(), checks=check.call_count)
            v.send_key_press_event(move_ui.ESCAPE, 0)
        events()
        if tool.name is not None:
            tool.reset()
        notes["lines"]["back"] = flights()
        v.send_mouse_release_event(pixel(start["XM2"].center()), LEFT)
        events()
        notes["cancelled"] = where() == start
        v.switch_mode(move_ui.TOOL)

        # XM3 above XM1: up to the smallest spacing, in line with it; dropped there, clean, and undone in one step
        x = start["XM1"].center().x - start["XM3"].center().x
        tool.pick(start["XM3"].center())
        probe = tool._guides()
        up = start["XM1"].height() + 3
        y = min(at.y for at in (probe.snap(pya.Vector(round(x / layout.dbu), round(s / layout.dbu)), px / layout.dbu)[0]
                                for s in [start["XM1"].height() * 0.5 + 0.05 * k for k in range(int(up / 0.05))])
                if probe._free(at.y, *probe._forbidden(1, at.x)[:2])
                and at.y * layout.dbu > start["XM1"].height() * 0.6) * layout.dbu
        tool.reset()
        near = pya.DVector(x + 4 * px, y + 5 * px)
        notes["near"] = drag("XM3", near, shot="near")
        tool.preview()
        if PNG:
            events(3)
            v.save_image(PNG + "_plan.png", 1200, 800)
        notes["near"]["refused"] = [str(p) for p in tool.plans.values() if isinstance(p, Exception)]
        v.send_mouse_release_event(pixel(start["XM3"].center() + near), LEFT)
        events()
        now = where()
        notes["near"].update(placed=[round(now["XM3"].center().x - start["XM3"].center().x, 3),
                                     round(now["XM3"].center().y - start["XM3"].center().y, 3)],
                             new_errors=[r for r in deck() if r not in deck_before])
        mw.cm_undo()
        events()
        notes["near"]["undone"] = where() == start

        # the same with Ctrl: where the mouse is
        notes["ctrl"] = drag("XM3", near, keys=CTRL)
        v.send_mouse_release_event(pixel(start["XM3"].center() + near), LEFT | CTRL)
        events()
        now = where()
        notes["ctrl"]["placed"] = [round(now["XM3"].center().x - start["XM3"].center().x, 3),
                                   round(now["XM3"].center().y - start["XM3"].center().y, 3)]
        if where() != start:
            mw.cm_undo()
            events()
        tool.reset()
        # an arrow key moves off what holds it
        drag("XM3", near)
        v.send_key_press_event(0x01000014, 0)
        notes["arrow"] = [tool.delta.x - round(notes["near"]["at"][0] / layout.dbu), len(tool.holds)]
        tool.reset()
        v.switch_mode("select")

        # smooth: a mouse step on the Miller OTA, painting included
        v, cell, tool = load(os.environ["GUIDES_OTA"])
        v.zoom_fit()
        events()
        steps = {}
        for name in ("xinput", "xoutput", "XCC"):
            at = where()[name].center()
            assert tool.pick(at), name
            took = []
            with patch.object(guides.Guides, "_pairs") as made:
                for k in range(60):
                    t0 = time.perf_counter()
                    v.send_mouse_move_event(pixel(at + pya.DVector(-0.2 * k, 0.13 * k)), 0)
                    tool.timer.stop()               # the plan waits for the mouse to rest
                    pya.QApplication.processEvents()
                    took.append((time.perf_counter() - t0) * 1000)
                assert not made.called
            steps[name] = [round(sorted(took)[30], 1), round(max(took), 1), len(tool.body)]
            tool.reset()
        notes["steps"] = steps
        v.switch_mode("select")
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
