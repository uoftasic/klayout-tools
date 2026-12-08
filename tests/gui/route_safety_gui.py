# KLayout macro (klayout -nc -e -rm tests/gui/route_safety_gui.py, under Xvfb) for
# tests/gui/test_route_safety_gui.py:
# 1. Ctrl-hover over an 80x80 um blocked flight line fails cleanly without OOM/stall, and a second
#    hover on the same flight line uses the failed-ghost cache without invoking Router.route again;
# 2. Undo (Ctrl+Z) while a wire / destination pick is active invalidates leg shapes and the next
#    mouse move stops wiring cleanly instead of leaking NoRoute;
# 3. LiveDRC._draw_labels() survives a closed view and clears label_view; plugin_of() prunes it.

import json
import os
import traceback

import pya

OUT = os.environ["OUT"]
notes = {}
app = pya.Application.instance()
app.set_config("tip-window-hidden", "only-top-level-shown-by-default=3,editor-mode=4")
mw = app.main_window()


def finish():
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(0)


def run():
    try:
        from klayout_tools import pdk
        from klayout_tools.core import props
        from klayout_tools.route import maze, ui as route_ui
        from klayout_tools.schematic import importer, ui as sdl_ui
        from klayout_tools.verify import ui as drc_ui

        u = sdl_ui._instance
        T = pdk.get("sky130A")

        # 1. Ctrl-hover over an 80x80 um blocked flight line + failed-ghost caching.
        mw.create_layout("sky130A", 1)
        v1 = mw.current_view()
        cv1 = v1.active_cellview()
        ly1 = cv1.layout()
        ly1.dbu = 0.001
        top1 = ly1.create_cell("long_blocked")
        cv1.cell = top1
        pad = ly1.create_cell("pad")
        pad.shapes(ly1.layer(*T.layer("met1"))).insert(pya.DBox(0, 0, 0.5, 0.5))
        pad.shapes(ly1.layer(*T.label["met1"])).insert(pya.DText("P", 0.25, 0.25))
        sc1 = {"instances": {}, "ports": []}
        for name, x, y in (("a", 0, 0), ("b", 80000, 80000)):
            inst = top1.insert(pya.CellInstArray(pad.cell_index(), pya.Trans(x, y)))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            sc1["instances"][name] = {"kind": "block", "terminals": {"P": "N"}}
        for layer in ("li", "met1", "met2", "met3"):
            for xy in ((79, 79, 81.5, 79.4), (79, 81.1, 81.5, 81.5),
                       (79, 79, 79.4, 81.5), (81.1, 79, 81.5, 81.5)):
                top1.shapes(ly1.layer(*T.layer(layer))).insert(pya.DBox(*xy))
        u.session._store(ly1, top1.name, sc1, None, "sky130A")
        res = u.check(show_browser=False)
        v1.zoom_fit()
        v1.switch_mode(route_ui.TOOL)
        pl1 = route_ui.plugin_of(v1)
        p, q = res.opens["N"][0]
        mid = pya.DPoint((p.x + q.x) / 2, (p.y + q.y) / 2)
        calls = [0]
        orig_route = maze.Router.route

        def spy_route(self, *args, **kw):
            calls[0] += 1
            return orig_route(self, *args, **kw)

        messages = []
        real_sdl = route_ui._sdl

        class Recorder:                          # the status line the failed preview writes
            def message(self, text, ms=0):
                messages.append(text)
                mw.message(text, ms)

        class Sdl:
            def __init__(self, sdl):
                self._sdl = sdl

            def __getattr__(self, name):
                return Recorder() if name == "mw" else getattr(self._sdl, name)

        maze.Router.route = spy_route
        route_ui._sdl = lambda: Sdl(real_sdl())
        try:
            pl1.mouse_moved_event(mid, pya.ButtonState.ControlKey, True)
            pl1.mouse_moved_event(pya.DPoint(mid.x + 0.1, mid.y), pya.ButtonState.ControlKey, True)
        finally:
            maze.Router.route = orig_route
            route_ui._sdl = real_sdl
        notes["ghost_messages"] = messages
        notes["limit_text"] = route_ui._ghost_failure("search limit reached")
        notes["ghost_calls"] = calls[0]
        notes["ghost_cached_failure"] = pl1.ghost is None and pl1.ghost_failed is not None
        pl1.mouse_moved_event(mid, 0, True)
        notes["ghost_cleared"] = pl1.ghost_failed is None

        # 2. Undo while wiring / Maze to Destination is active + mouse move on deleted geometry.
        mw.create_layout("sky130A", 1)
        v2 = mw.current_view()
        cv2 = v2.active_cellview()
        ly2 = cv2.layout()
        ly2.dbu = 0.001
        top2 = ly2.create_cell("undo_wiring")
        cv2.cell = top2
        v2.transaction("Draw pads")
        top2.shapes(ly2.layer(*T.layer("met1"))).insert(pya.DBox(0, 0, 0.5, 0.5))
        top2.shapes(ly2.layer(*T.layer("met1"))).insert(pya.DBox(4, 0, 4.5, 0.5))
        v2.commit()
        u.session._store(ly2, top2.name, {"instances": {}, "ports": []}, None, "sky130A")
        v2.switch_mode(route_ui.TOOL)
        pl2 = route_ui.plugin_of(v2)
        pl2.start(pya.DPoint(0.25, 0.25))
        pl2.corner(pya.DPoint(2.0, 0.25))
        pl2.arm_destination()
        mw.cm_undo()
        pl2.mouse_moved_event(pya.DPoint(3.0, 0.25), 0, True)
        notes["undo_stopped_wiring"] = pl2.wiring is None

        # 2b. an action that fails partway still closes its undo step, so the next edit is not folded into it
        from unittest.mock import patch
        from klayout_tools.route import stubs as route_stubs

        def half_then_fail(layout, cell, *a, **k):
            cell.shapes(layout.layer(*T.layer("met1"))).insert(pya.DBox(10, 0, 10.5, 0.5))
            raise RuntimeError("planted failure")
        with patch.object(route_stubs, "remove", half_then_fail):
            try:
                route_ui.remove_stubs(v2)
            except RuntimeError:
                pass
        notes["closed_after_error"] = not v2.is_transacting()
        v2.transaction("Later edit")
        top2.shapes(ly2.layer(*T.layer("met1"))).insert(pya.DBox(20, 0, 20.5, 0.5))
        v2.commit()
        mw.cm_undo()                     # takes back the later edit only
        boxes = [s.dbox for s in top2.shapes(ly2.layer(*T.layer("met1"))).each()]
        notes["undo_separate"] = (any(b.left == 10 for b in boxes), any(b.left == 20 for b in boxes))

        # 3. LiveDRC._draw_labels() and route plugin pruning after view close.
        drc = drc_ui._instance
        mw.create_layout("sky130A", 1)
        v3 = mw.current_view()
        cv3 = v3.active_cellview()
        ly3 = cv3.layout()
        ly3.dbu = 0.001
        top3 = ly3.create_cell("drc_close")
        cv3.cell = top3
        top3.shapes(ly3.layer(68, 20)).insert(pya.DBox(0, 0, 1, 1))
        top3.shapes(ly3.layer(68, 20)).insert(pya.DBox(1.05, 0, 2, 1))
        v3.zoom_box(pya.DBox(-1, -1, 3, 2))
        v3.switch_mode(route_ui.TOOL)
        before_plugins = len(route_ui._plugins)
        drc._check_fast(v3, cv3, v3.box())
        v3.close()
        drc._draw_labels()
        notes["drc_label_view_cleared"] = drc.label_view is None
        notes["pruned_closed_plugin"] = (route_ui.plugin_of(v3) is None and len(route_ui._plugins) < before_plugins)
    except Exception:
        notes["error"] = traceback.format_exc()
    finish()


t = pya.QTimer(mw)
t.singleShot = True
t.interval = 1000
t.timeout = run
t.start()
