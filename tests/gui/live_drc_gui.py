# KLayout macro (klayout -e -rm tests/gui/live_drc_gui.py, under Xvfb) for tests/gui/test_live_drc_gui.py (VER-1): Live
# DRC on, two met1 squares drawn too close, then moved until only their corners are: the entries and labels of tier 0.
# Then what is drawn of an old gap and of one that an edit brings.
# Writes $DRC_OUT (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback

import pya

OUT = os.environ["DRC_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def picture(name, widget):
    if os.environ.get("DRC_PNG"):
        events()
        widget.grab().save(os.environ["DRC_PNG"] % name)


def run():
    try:
        from klayout_tools.verify import results, ui
        mw = pya.Application.instance().main_window()
        mw.create_layout("sky130A", 1)
        live, view = ui._instance, mw.current_view()
        cv = view.active_cellview()
        cv.cell = cv.layout().create_cell("t")
        shapes = cv.cell.shapes(cv.layout().layer(68, 20))
        view.add_missing_layers()
        shapes.insert(pya.DBox(0, 0, 1, 1))
        other = shapes.insert(pya.DBox(3, 3, 4, 4))
        view.zoom_box(pya.DBox(-2, -1, 5, 4))
        shown, plain = [], results.describe

        def describe(rule, shape):
            shown.append(plain(rule, shape))
            return shown[-1]

        def look(box):
            """The tier-0 entries by category and the labels, with ``other`` at ``box``."""
            other.dbox = pya.DBox(*box)
            events()
            live.check_visible(show_browser=False)
            events()
            rdb = next(view.rdb(i) for i in range(view.num_rdbs()) if view.rdb(i).description == ui.RDB_NAME)
            names = {c.rdb_id(): c.name() for c in rdb.each_category()}
            entries = [(names[i.category_id()], [v.string() for v in i.each_value() if v.is_string()])
                       for i in rdb.each_item()]
            shown.clear()
            results.describe = describe
            try:
                live._draw_labels()
            finally:
                results.describe = plain
            return {"entries": sorted(e for e in entries if e[0].startswith("T0")), "labels": len(live.labels),
                    "shown": sorted(set(shown))}

        notes["side"] = look((1.1, 0, 2.1, 1))
        picture("label", mw)
        view.show_rdb(next(i for i in range(view.num_rdbs()) if view.rdb(i).description == ui.RDB_NAME), cv.index())
        events()
        for k, w in enumerate(pya.QApplication.topLevelWidgets()):
            if w.isVisible() and "arker" in str(w.windowTitle):
                picture("browser", w)
        notes["corner"] = look((1.07, 1.07, 2.07, 2.07))
        picture("corner", mw)
        notes["clean"] = look((1.1, 1.1, 2.1, 2.1))

        # Live, one edit after another. The deck's reports are given here: tools/verify/gui_check.py runs the real one.
        while live.proc is not None:
            events()
        live.clear()
        shapes.clear()
        for box in ((0, 0, 1, 1), (1.1, 0, 2, 1), (3, 0, 4, 1)):            # an old gap at x = 1
            shapes.insert(pya.DBox(*box))
        view.zoom_box(pya.DBox(-1, -1, 7, 3))
        live.a_live.checked = True
        live.toggle_live()
        live.timer.stop()
        live.run = lambda *args, **kw: None
        window = pya.DBox(-1, -1, 7, 3)
        live._check_fast(view, cv, window)
        old, new = "(1.1,0;1.1,1)/(1,1;1,0)", "(4.1,0;4.1,1)/(4,1;4,0)"

        def pair(text):
            return pya.DEdgePair.from_s(text)

        def marks():
            """[the x of an edge, its width in pixels], and the x of the lines where an edge has to be."""
            drawn = [part for markers in live.last_result.values() for _, shape in markers
                     for part in (shape.first, shape.second)]
            return {"edges": sorted([round(e.x1, 3), m.line_width] for e, m in zip(drawn, live.markers, strict=True)),
                    "labels": len(live.labels), "targets": len(live.targets)}

        def edit(change):
            change()
            live._tick()
            return marks()

        def report(*found):
            live._publish(view, cv, window, {1: [("m1.2", pair(t)) for t in found]}, final=True)
            return marks()

        added = []
        notes["old"] = marks()
        notes["added"] = edit(lambda: added.append(shapes.insert(pya.DBox(4.1, 0, 5, 1))))
        view.zoom_box(pya.DBox(3.5, -0.2, 4.7, 1.2))
        notes["zoomed in"] = marks()
        picture("new", mw)
        view.zoom_box(window)
        notes["far"] = edit(lambda: shapes.insert(pya.DBox(6, 0, 6.5, 1)))         # still the same burst
        notes["reported"] = report(old, new)
        notes["next"] = edit(lambda: shapes.insert(pya.DBox(6, 2, 6.5, 2.5)))      # another edit, not at the gap
        notes["has to be at"] = [round(edge.x1, 3) for edge in live.legal.values()]
        view.zoom_box(pya.DBox(-30, -30, 30, 30))
        notes["zoomed out"] = marks()
        view.zoom_box(window)
        notes["moved"] = edit(lambda: setattr(added[0], "dbox", pya.DBox(4.14, 0, 5, 1)))
        notes["repaired"] = report(old)
        live.clear()
        notes["cleared"] = [len(live.markers), len(live.labels), len(live.targets), len(live.new)]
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
