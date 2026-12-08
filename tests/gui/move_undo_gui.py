# KLayout macro (klayout -e -rm tests/gui/move_undo_gui.py, under Xvfb) for tests/gui/test_move_undo_gui.py:
# a pick cancelled with Esc (the wiring adopted at the pick is taken back, no undo step is left), two moves with
# Move with routing and a Save tapeout GDS between them, a blocked move, then Undo twice: every device is back where
# it was and the wiring's tags are as loaded (scratch copies made with layout.dup() kept the view's undo manager,
# and planning on them wiped the undo history, so only the last move could be undone; the adoption of the design's
# wiring was an undo step of its own). Writes $UNDO_OUT (JSON), ends with os._exit.

import json
import os
import time
import traceback
from unittest.mock import patch

import pya

OUT = os.environ["UNDO_OUT"]
notes = {}


def events():
    for _ in range(30):
        pya.QApplication.processEvents()
        time.sleep(0.05)


def run():
    try:
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["UNDO_GDS"], 0)
        v = mw.current_view()
        cv = v.active_cellview()
        from klayout_tools.core import actions
        from klayout_tools.route import move_ui
        from klayout_tools.schematic.importer import instances_by_name

        def where():
            return {n: str(i.dbbox().center()) for n, i in instances_by_name(cv.cell).items()}
        from klayout_tools.route.branches import ownership

        def tagged():
            return sum(ownership(s) is not None for li in cv.layout().layer_indexes()
                       for s in cv.cell.shapes(li).each())
        # the reference design is stored with its wiring adopted: take the tags off, as a design script leaves it
        # (outside a transaction, before there is any undo history)
        from klayout_tools.core import props
        for li in cv.layout().layer_indexes():
            shapes = cv.cell.shapes(li)
            items = []
            for s in shapes.each():
                values = {k: x for k, x in (s.properties() or {}).items() if k != props.ROUTE_BRANCH}
                if s.is_text():
                    items.append(pya.TextWithProperties(s.text, values) if values else s.text)
                else:
                    items.append(pya.PolygonWithProperties(s.polygon, values) if values else s.polygon)
            shapes.clear()
            for item in items:
                shapes.insert(item)
        events()
        start = where()
        tags0 = tagged()
        tool = move_ui.MovePlugin(v)
        # picked (the script-drawn wiring becomes the router's), then Esc: nothing stays behind
        assert tool.pick(instances_by_name(cv.cell)["XM1"].dbbox().center())
        adopted = tagged()
        # the preview's pick box is an outline (dither 1), not a solid fill (0) that hides the green or red
        from klayout_tools.route import drag_ui
        notes["dither"] = {"move": sorted({m.dither_pattern for m in tool.markers}),
                           "drag": drag_ui.DragPlugin(v)._marker(pya.DBox(0, 0, 1, 1), 0xffd000).dither_pattern}
        tool.key_event(move_ui.ESCAPE, 0)
        events()
        notes["cancel"] = {"adopted": adopted > tags0, "tags_back": tagged() == tags0,
                           "no_undo": not mw.manager().has_undo(), "same": where() == start}
        moved = []
        for name, d in (("XM1", pya.Vector(300, 0)), ("XM5", pya.Vector(0, -300))):
            assert tool.pick(instances_by_name(cv.cell)[name].dbbox().center()), name
            tool.delta = d
            tool.place()
            events()
            moved.append(where()[name] != start[name])
            if name == "XM1":
                out = os.path.join(os.path.dirname(OUT), "tapeout.gds")
                with patch.object(pya.FileDialog, "ask_save_file_name", return_value=out):
                    actions.trigger("verify.save_tapeout")
                notes["tapeout"] = os.path.isfile(out)
        notes["moved"] = moved
        # a blocked move (XM1 dropped onto XM2) is refused: nothing changes, no undo step, the pick stays
        before = where()
        have = instances_by_name(cv.cell)
        on_xm2 = (have["XM2"].dbbox().center() - have["XM1"].dbbox().center()).to_itype(cv.layout().dbu)
        assert tool.pick(have["XM1"].dbbox().center())
        tool.delta = pya.Vector(on_xm2.x, on_xm2.y)
        tool.place()
        events()
        notes["blocked"] = {"unchanged": where() == before, "still_picked": tool.name == "XM1",
                            "message": mw.message_text() if hasattr(mw, "message_text") else None}
        # the refused offset is kept, and an arrow nudge waits for the keys to stop instead of planning at once
        notes["cached_refusal"] = len(tool.plans) == 1
        tool.key_event(next(iter(move_ui.ARROWS)), 0)
        notes["nudge_deferred"] = [len(tool.plans) == 1, tool.timer.isActive()]
        tool.reset()
        for _ in range(2):              # the second move, the first move with the adoption of the wiring
            mw.cm_undo()
            events()
        notes["away"] = sorted(n for n, p in where().items() if p != start[n])
        notes["undone"] = {"tags_back": tagged() == tags0, "no_undo": not mw.manager().has_undo()}
    except Exception:
        notes["error"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f)
    os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
