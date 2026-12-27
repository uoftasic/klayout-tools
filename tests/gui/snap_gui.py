# KLayout macro (klayout -e -rm tests/gui/snap_gui.py, under Xvfb) for tests/gui/test_snap_gui.py (PLC-3): Move Routed
# with the mouse on a three-device stack. XM2 dragged to near XM1 jumps onto the strip they share and is abutted
# there, XM3 likewise beside XM2; then the row is dragged by its middle device, and XM3 taken out of it with Shift.
# Each drag is one Undo. Writes $SNAP_OUT (JSON), a screenshot of a preview to $SNAP_PNG when set, and ends with
# os._exit.

import json
import os
import time
import traceback
from unittest.mock import Mock, patch

import pya

OUT = os.environ["SNAP_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.route import move_ui
        from klayout_tools.route import ui as rui
        from klayout_tools.schematic import abut, importer, ui
        from klayout_tools.workbench import overlay_view
        mw = pya.Application.instance().main_window()
        mw.resize(1500, 950)
        mw.load_layout(os.environ["SNAP_GDS"], 0)
        events()
        overlay_view.tick()
        events()
        v = mw.current_view()
        cell = v.active_cellview().cell
        u = ui._instance
        LEFT, SHIFT = pya.ButtonState.LeftButton, pya.ButtonState.ShiftKey

        def where():
            return {n: i.dbbox() for n, i in importer.instances_by_name(cell).items()}

        def records():
            return sorted(sorted((r[0], r[2])) for r in abut.records(cell, {}))

        def pixel(p):
            at = v.viewport_trans() * p
            return pya.DPoint(at.x, v.viewport_height() - 1 - at.y)

        def drag(name, by, keys=0, shot=None):
            """``name`` dragged by ``by`` (a DVector) with the left button; what the preview held before the drop."""
            at = where()[name].center()
            end = at + by
            v.send_mouse_move_event(pixel(at), keys)
            v.send_mouse_press_event(pixel(at), LEFT | keys)
            v.send_mouse_move_event(pixel(at + by * 0.5), LEFT | keys)      # KLayout sends the press on with this
            assert tool.name == name, "picked %s" % tool.name
            moving = sorted(tool._names())
            v.send_mouse_move_event(pixel(end), LEFT | keys)
            tool.preview()
            ends = [at for _, _, both, owners in u.flights for at, owner in zip(both, owners) if owner == name]
            on = all(where()[name].contains(at) for at in ends)
            snap = tool._snap()
            held = {"moving": moving, "lines": on, "snap": snap.text() if snap else None, "markers": len(tool.markers),
                    "refused": [str(p) for p in tool.plans.values() if isinstance(p, Exception)]}
            if shot:
                events(5)
                v.save_image(shot, 1200, 700)
            v.send_mouse_release_event(pixel(end), LEFT | keys)
            events()
            return held

        def moved(since):
            return {n: [round(b.center().x - since[n].center().x, 3), round(b.center().y - since[n].center().y, 3)]
                    for n, b in where().items() if b != since[n]}

        box = where()["XM1"] + where()["XM2"] + where()["XM3"]
        v.zoom_box(box.enlarged(2.0, 4.0))
        events()
        actions.trigger("route.move_routed")
        tool = rui.plugin_of(v, move_ui.TOOL)
        start = where()

        def beside(a, b, net, off):
            """The drag that puts ``b`` ``off`` (um) beside the place where it shares ``net`` with ``a``."""
            from klayout_tools.route import snap
            link = u._array_link()[2]["sidecar"]
            found = snap.find(cell.layout(), cell, link, tool.table, {b})
            near = [s for s in found.values() if (a, net) in [(j[0], n) for j, n in zip(s.joins, s.nets)]]
            return near[0].delta.to_dtype(cell.layout().dbu) + pya.DVector(*off)

        tool.pick(start["XM2"].center())        # the tool's rule table and link, for ``beside``
        tool.reset()
        # too far from the strip: dropped where the mouse is
        far = beside("XM1", "XM2", "X1", (0, 3))
        notes["far"] = drag("XM2", far)
        notes["far"]["records"] = records()
        mw.cm_undo()
        events()
        notes["far"]["undone"] = where() == start
        # near it: onto it
        px = 1 / v.viewport_trans().mag         # um: how large the window is, and so the zoom, varies
        off = (7 * px, -8 * px)
        to = beside("XM1", "XM2", "X1", off)
        notes["near"] = drag("XM2", to, shot=os.environ.get("SNAP_PNG"))
        x2 = where()["XM2"].center() - start["XM2"].center() - to
        notes["near"].update(records=records(), pulled=[round(x2.x / px, 3), round(x2.y / px, 3)],
                             open=sorted(u.last.pairs), broken=len(u.last.abutments))
        mw.cm_undo()
        events()
        notes["near"]["undone"] = [where() == start, records()]
        # XM2 beside XM1 again, then XM3 beside XM2
        drag("XM2", to)
        notes["third"] = drag("XM3", beside("XM2", "XM3", "X2", (-6 * px, 6 * px)))
        notes["third"].update(records=records(), open=sorted(u.last.pairs), broken=len(u.last.abutments))
        # the row, by its middle device
        row = where()
        notes["row"] = drag("XM2", pya.DVector(1.0, 2.0))
        notes["row"].update(moved=moved(row), records=records(), broken=len(u.last.abutments))
        mw.cm_undo()
        events()
        notes["row"]["undone"] = where() == row
        # one device out of it
        notes["alone"] = drag("XM3", pya.DVector(0, 3.0), keys=SHIFT)
        notes["alone"].update(moved=sorted(moved(row)), records=records(), broken=len(u.last.abutments))
        mw.cm_undo()
        events()
        notes["alone"]["undone"] = [where() == row, records()]
        # gates too close to share a strip: no pull, and the reason stays after the preview's own refusal
        mw.cm_undo()
        mw.cm_undo()
        events()
        assert where() == start
        v.transaction("L 0.15")
        for name in ("XM1", "XM2"):
            importer.instances_by_name(cell)[name].change_pcell_parameters({"l": 0.15})
        v.commit()
        events()
        short = where()
        said = []
        with patch.object(tool, "mw", Mock(wraps=mw, message=lambda text, ms: said.append(text))):
            notes["short"] = drag("XM2", beside("XM1", "XM2", "X1", (6 * px, 6 * px)))
        notes["short"].update(moved=sorted(moved(short)), said=said[-1], picked=tool.name)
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
