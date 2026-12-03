# KLayout macro (klayout -e -rm tests/gui/room_move_gui.py, under Xvfb) for tests/gui/test_room_move_gui.py (SCH-5):
# on a two-inverter chain with x1 routed and joined to x2, Select room x1 and KLayout's own Edit > Selection > Move
# by (cm_sel_move) move the room's rectangle (in the overlay layout), its devices and its wires together, also with
# the room layer hidden; one Undo puts all of it back. Then Reconnect room routes the wire to x2 again, one undo
# step. Writes $ROOM_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["ROOM_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def move_by(mw, dx, dy):
    """Edit > Selection > Move by, its two fields filled when the dialog is up."""
    seen = {}

    def fill():
        dialog = pya.QApplication.activeModalWidget()
        seen["title"] = dialog.windowTitle if dialog else None
        if dialog is None:
            return
        edits = [o for o in dialog.findChildren(pya.QRegularExpression(".*"))
                 if type(o).__name__.startswith("QLineEdit")]
        for edit, value in zip(edits, ("%g" % dx, "%g" % dy)):
            edit.setText(value)
        dialog.accept()
    t = pya.QTimer(mw)
    t.singleShot = True
    t.interval = 300
    t.timeout = fill
    t.start()
    mw.cm_sel_move()
    events()
    return seen.get("title")


def run():
    try:
        from klayout_tools.schematic import check, importer, rooms, ui
        from klayout_tools.workbench import overlay_view
        from klayout_tools import pdk as pdk_rules
        mw = pya.Application.instance().main_window()
        mw.load_layout(os.environ["ROOM_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cv = v.active_cellview()
        ly, cell = cv.layout(), cv.cell
        u = ui._instance
        ln = u.session.link(ly, u._path(cv), cell)
        sc, table = ln["sidecar"], pdk_rules.get("sky130A")

        def state():
            insts = importer.instances_by_name(cell)
            wires = sorted(str(sh.dbbox()) for _, sh in rooms.wires(ly, cell, sc, table, "x1"))
            return {"room": str(rooms.read(ly, cell)["x1"]["box"]),
                    "devices": {n: str(i.dbbox()) for n, i in insts.items()}, "wires": wires}

        def crossing():
            res = check.check(ly, cell, sc, table)
            return sorted(n for n, ps in res.pairs.items() for a, b in ps
                          if (a.instance or "").startswith("x1/") != (b.instance or "").startswith("x1/"))

        start = state()
        notes["crossing_start"] = crossing()
        notes["selected"] = u.select_room("x1")
        notes["dialog"] = move_by(mw, -6, -6)        # the same in x and y: the dialog's field order doesn't matter
        overlay_view.tick()
        moved = state()
        down = pya.DVector(-6, -6)
        notes["rooms_seen"] = [start["room"], moved["room"]]
        notes["room_moved"] = moved["room"] == str(rooms.read(ly, cell)["x1"]["box"]) and \
            moved["room"] == str(pya.DBox.from_s(start["room"]).moved(down))
        notes["devices_moved"] = all(
            moved["devices"][n] == (str(pya.DBox.from_s(b).moved(down)) if n.startswith("x1/") else b)
            for n, b in start["devices"].items())
        notes["crossing_moved"] = crossing()
        mw.cm_undo()
        events()
        overlay_view.tick()
        notes["undo_all"] = state() == start
        # the same with the room layer hidden in the overlay layout's layer list
        ov = next(i for i in range(v.cellviews()) if i != cv.index())
        hidden = []
        for lp in v.each_layer():
            if lp.cellview() == ov:
                lp.visible = False
                hidden.append(lp.source)
        events()
        u.select_room("x1")
        move_by(mw, -6, -6)
        overlay_view.tick()
        notes["hidden_room_moved"] = str(rooms.read(ly, cell)["x1"]["box"]) == moved["room"]
        notes["hidden_devices_moved"] = state()["devices"] == moved["devices"]
        # Reconnect room: the wire to x2 again, one undo step
        rep, res = u.reconnect_room("x1")
        notes["reconnect"] = {"nets": rep["nets"], "failed": rep["failed"], "removed": rep["removed"]}
        notes["crossing_after"] = crossing()
        mw.cm_undo()
        events()
        notes["undo_reconnect"] = crossing() == notes["crossing_moved"]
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
