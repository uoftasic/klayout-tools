"""KLayout GUI: every klayout-tools action, triggered with no layout, on an empty layout and on an unlinked layout
with some metal. Run by test_actions_gui.py under Xvfb:

    xvfb-run -a klayout -nc -e -rm tests/gui/actions_gui.py      (ACTIONS_GUI_OUT=<json>, ACTIONS_GUI_WORK=<dir>)

Every dialog is answered with Cancel, so an action that asks something stops there. For each (state, action) the
notes record what the user saw: status-bar messages, message boxes, dialogs asked, and the tool mode left
behind. An exception in an action is printed by KLayout as ``Warning: <Error>`` between this script's ``KT_BEGIN``
and ``KT_END`` lines on stderr, which the test reads.
"""

import json
import os
import sys
import time
import traceback

import pya

OUT = os.environ["ACTIONS_GUI_OUT"]
WORK = os.environ["ACTIONS_GUI_WORK"]
# actions that start a long background job or another program even when they can't do anything useful are
# still triggered; these only need a moment longer to settle
SETTLE_S = 0.2


def main():
    from unittest.mock import patch
    from klayout_tools.core import actions
    from klayout_tools.workbench import menu
    mw = pya.Application.instance().main_window()
    seen = []

    def said(kind):
        def record(*args, **kw):
            text = " ".join(str(a) for a in args if isinstance(a, str))
            seen.append((kind, text[:200]))
            return None
        return record

    def box(kind):
        def record(*args, **kw):
            seen.append((kind, " ".join(str(a) for a in args if isinstance(a, str))[:200]))
            return pya.MessageBox.Cancel
        return record

    patches = [
        patch.object(pya.MainWindow, "message", said("status")),
        patch.object(pya.MessageBox, "info", box("info")),
        patch.object(pya.MessageBox, "warning", box("warning")),
        patch.object(pya.MessageBox, "critical", box("critical")),
        patch.object(pya.MessageBox, "question", box("question")),
        patch.object(pya.QDialog, "exec_", lambda self, *a: seen.append(("dialog", type(self).__name__)) or 0),
        patch.object(pya.QMessageBox, "exec_",
                     lambda self, *a: seen.append(("dialog", str(self.text)[:200])) or pya.QMessageBox.Cancel),
    ]
    # QMessageBox's static boxes (question(parent, title, text, ...)) are modal too
    for name in ("question", "warning", "information", "critical"):
        patches.append(patch.object(pya.QMessageBox, name, staticmethod(
            lambda *a, _k=name: seen.append(("dialog " + _k, " ".join(str(x) for x in a if isinstance(x, str))[:200]))
            or pya.QMessageBox.Cancel)))
    for cls in (pya.InputDialog, pya.FileDialog):
        for name in [n for n in dir(cls) if n.startswith("ask")]:
            patches.append(patch.object(cls, name, said("ask")))
    for name in [n for n in dir(pya.QInputDialog) if n.startswith("get")] + \
            [n for n in dir(pya.QFileDialog) if n.startswith("get")]:
        cls = pya.QInputDialog if hasattr(pya.QInputDialog, name) else pya.QFileDialog
        patches.append(patch.object(cls, name, said("ask")))
    for p in patches:
        p.start()

    def settle(seconds=SETTLE_S):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            pya.QApplication.processEvents()
            time.sleep(0.01)

    def close_all():
        while mw.views() > 0:
            mw.close_current_view()
        settle()

    def empty():
        close_all()
        mw.create_layout("sky130A", 1)
        cv = mw.current_view().active_cellview()
        cv.cell = cv.layout().create_cell("empty")
        settle(1.0)       # the overlay layout joins the view first, which resets the tool, as after any open

    def unlinked():
        close_all()
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("plain")
        top.shapes(ly.layer(68, 20)).insert(db.DBox(0, 0, 20, 5))        # sky130A met1
        path = os.path.join(WORK, "plain.gds")
        ly.write(path)
        mw.load_layout(path, "sky130A", 1)
        settle(1.0)

    notes = {"states": {}}
    ids = actions.ids()
    notes["ids"] = ids
    notes["checkable"] = [aid for aid in ids if actions.get(aid).is_checkable()]
    for state, setup in (("none", close_all), ("empty", empty), ("unlinked", unlinked)):
        results = {}
        for aid in ids:
            setup()
            if aid in menu.MANUAL_ONLY:
                actions.trigger(menu.MANUAL_MODE)
            a = actions.get(aid)
            seen.clear()
            print("KT_BEGIN %s %s" % (state, aid), file=sys.stderr, flush=True)
            a.trigger()
            settle()
            print("KT_END %s %s" % (state, aid), file=sys.stderr, flush=True)
            if menu.manual_mode():
                actions.trigger(menu.MANUAL_MODE)
            view = mw.current_view()
            mode = view.mode_name() if view is not None else None
            results[aid] = {"seen": list(seen), "mode": mode}
            if view is not None and mode not in ("select", None):
                view.switch_mode("select")
                settle()
        notes["states"][state] = results
    for p in patches:
        p.stop()
    close_all()
    return notes


def run():
    try:
        notes = main()
    except Exception:     # noqa: BLE001 - reported by the test
        notes = {"error": traceback.format_exc()}
    with open(OUT, "w") as f:
        json.dump(notes, f, indent=1)
    os._exit(0)


# after KLayout has run its autorun macros (klayout-tools registers its actions there)
t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
