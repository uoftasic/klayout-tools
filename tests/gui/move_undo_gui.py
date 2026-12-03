# KLayout macro (klayout -e -rm tests/gui/move_undo_gui.py, under Xvfb) for tests/gui/test_move_undo_gui.py:
# two moves with Move with routing and a Save tapeout GDS between them, a blocked move, then Undo three times: every device is
# back where it was (scratch copies made with layout.dup() kept the view's undo manager, and planning on them
# wiped the undo history, so only the last move could be undone). Writes $UNDO_OUT (JSON), ends with os._exit.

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
        events()
        start = where()
        tool = move_ui.MovePlugin(v)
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
        for _ in range(3):              # the second move, the first move, the adoption of the wiring
            mw.cm_undo()
            events()
        notes["away"] = sorted(n for n, p in where().items() if p != start[n])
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
