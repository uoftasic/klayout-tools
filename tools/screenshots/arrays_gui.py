# KLayout macro that walks through Make matched array under Xvfb and takes the pictures of designs/README.md:
# the imported 5T OTA with its input pair selected and the sidebar's Matched arrays folder open, the dialog that
# says what the array will be, and the layout with both arrays made. Run by tools/screenshots/arrays_shots.sh as
#
#   klayout -e -rm tools/screenshots/arrays_gui.py
#
# Writes $KMP_SHOT_WORK/raw/arrays-*.png and ends KLayout with os._exit. Uses qtdrive.py, as cc_gui.py does.

import os
import shutil
import sys
from unittest.mock import patch

import pya

_here = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(_here))
sys.path.insert(0, os.path.join(os.environ.get("KMP_REPO") or os.path.join(REPO, "..", "klayout-magic-pcells"),
                                "tools", "screenshots"))
from qtdrive import Again, Steps, app, cls_of, dock, find, global_rect, grab, mw, toplevel, union  # noqa: E402

WORK = os.environ.get("KMP_SHOT_WORK", "/work")
RAW = os.path.join(WORK, "raw")
LOG = os.path.join(WORK, "arrays-gui.log")
SOURCE = os.path.join(REPO, "designs", "ota5t_cc", "sky130A")
LYP = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "klayout", "tech", "sky130A.lyp")
state = {}

a = app()
a.set_config("background-color", "#ffffff")
a.set_config("tip-window-hidden", "only-top-level-shown-by-default=3,editor-mode=4")
a.set_config("grid-visible", "false")
a.commit_config()


def colours():
    """The PDK's layer colours: a layout made in the session gets no layer list of its own."""
    v = state["view"]
    v.load_layer_props(LYP)
    v.add_missing_layers()
    v.max_hier()


def shot(name, rect=None):
    os.makedirs(RAW, exist_ok=True)
    grab(os.path.join(RAW, name + ".png"), rect)


def finish():
    with open(os.path.join(WORK, "done-arrays"), "w") as f:
        f.write("ok\n")
    os._exit(0)


def fail():
    try:
        shot("FAILED-arrays")
    finally:
        os._exit(1)


def window():
    m = mw()
    m.move(0, 0)
    m.resize(1440, 900)
    for name in ("navigator_dock_widget", "bookmarks_dock_widget", "lt_dock_widget", "libs_dock_widget",
                 "eo_dock_widget"):
        d = dock(name)
        if d is not None:
            d.hide()


def tips():
    for _ in range(3):
        t = toplevel(name="TipDialog")
        if t is None:
            return
        b = [x for x in find(t, cls="QPushButton", visible=True)
             if x.objectName in ("yes_button", "ok_button", "close_button")]
        b[0].click()


def import_ota():
    from klayout_tools.core import actions
    for f in ("ota5t_cc.sch", "ota5t_cc.constraints.yaml"):
        shutil.copy(os.path.join(SOURCE, f), WORK)
    gds = os.path.join(WORK, "ota5t_cc.gds")
    mw().create_layout("sky130", 1)
    v = mw().current_view()
    cv = v.active_cellview()
    cv.cell = cv.layout().create_cell("ota5t_cc")
    v.save_as(cv.index(), gds, pya.SaveLayoutOptions())
    with patch.object(pya.FileDialog, "ask_open_file_name", return_value=os.path.join(WORK, "ota5t_cc.sch")), \
            patch.object(pya.MessageBox, "info"):
        actions.trigger("schematic.import")
    state["view"], state["cv"] = v, cv


def sidebar():
    from klayout_tools.workbench import sidebar as sb
    s = sb._instance
    if not s.dock.isVisible():
        s.toggle()
    for name, folder in s.folders.items():
        folder.setExpanded(name == "matching")
    mw().resizeDocks([s.dock], [420], pya.Qt.Horizontal)


def select_pair():
    from klayout_tools.schematic import importer
    v, cv = state["view"], state["cv"]
    have = importer.instances_by_name(cv.cell)
    sel = []
    for n in ("XM1", "XM2"):
        p = pya.ObjectInstPath()
        p.cv_index, p.top = cv.index(), cv.cell.cell_index()
        p.append_path(pya.InstElement(have[n]))
        sel.append(p)
    v.object_selection = sel
    colours()
    v.zoom_fit()


def grab_selected():
    shot("arrays-select")


def make():
    from klayout_tools.core import actions
    actions.trigger("matching.make_array")         # modal: the next steps run in its event loop


def grab_dialog():
    box = next((w for w in pya.QApplication.topLevelWidgets()
                if w.isVisible() and "QMessageBox" in cls_of(w)), None)
    if box is None:
        raise Again()
    shot("arrays-dialog", global_rect(box, 2))
    yes = [b for b in find(box, cls="QPushButton", visible=True) if "Yes" in b.text]
    yes[0].click()


def mirror():
    """The mirror from the constraint file, then the column of designs/ota5t_cc/layout.py, Route all, Label ports."""
    from klayout_tools.core import actions
    from klayout_tools.schematic import importer
    with patch.object(pya.MessageBox, "question", return_value=pya.MessageBox.Yes):
        actions.trigger("matching.from_constraints")
    v, cv = state["view"], state["cv"]
    have = importer.instances_by_name(cv.cell)
    y = 0.0
    v.transaction("Place")
    for n in ("XM3+XM4", "XM1+XM2", "XM5"):
        b = have[n].dbbox()
        have[n].transform(pya.DTrans(round(-b.center().x / 0.005) * 0.005, round((y - b.top) / 0.005) * 0.005))
        y = have[n].dbbox().bottom - 3.0
    v.commit()
    actions.trigger("route.all")
    actions.trigger("route.label_ports")
    actions.trigger("schematic.check")
    v.clear_object_selection()
    colours()
    v.zoom_fit()


def grab_made():
    shot("arrays-made")


STEPS = [(1500, window), (500, tips), (500, import_ota), (1500, sidebar), (800, select_pair), (1500, grab_selected),
         (300, make), (1200, grab_dialog), (1500, mirror), (3000, grab_made), (300, finish)]

steps = Steps(STEPS, LOG, fail)
steps.start(2000)
