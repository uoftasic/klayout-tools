"""Run RustLVS from the menu actions in KLayout, with a real rustlvs: the linked schematic, then netlists picked in
Manual mode. Driven by test_rust_lvs_gui.py."""

import json
import os
import time
import traceback
from unittest.mock import patch

import pya


def check(notes):
    from klayout_tools.core import actions
    from klayout_tools.schematic import ui as schematic_ui
    from klayout_tools.workbench import rust_verify

    work = os.environ["RUST_LVS_WORK"]
    mw = pya.Application.instance().main_window()
    messages = []
    show = pya.MainWindow.message
    pya.MainWindow.message = lambda self, text, *more: messages.append(text) or show(self, text, *more)

    def run():
        messages.clear()
        actions.trigger("verify.rust_lvs")
        deadline = time.monotonic() + 60
        while rust_verify._process is not None and time.monotonic() < deadline:
            pya.QApplication.processEvents()
            time.sleep(0.01)
        return messages[-1].split(" (")[0].split(". Files")[0] if messages else "no message"

    mw.load_layout(os.path.join(work, "ota5t.gds"), "sky130A", 1)
    view = mw.current_view()
    cv = view.active_cellview()
    assert schematic_ui._instance.session.link(cv.layout(), cv.filename(), cv.cell), "no schematic link"
    notes["linked"] = run()
    actions.trigger("workbench.manual_mode")
    for name in ("simulation", "wider"):
        with patch.object(pya.FileDialog, "ask_open_file_name", return_value=os.path.join(work, name + ".spice")):
            notes[name] = run()
    actions.trigger("workbench.manual_mode")
    cv.technology = "gf180mcu"
    notes["other technology"] = run()


def main():
    notes = {}
    try:
        check(notes)
    except Exception:
        notes["error"] = traceback.format_exc()
    with open(os.environ["RUST_LVS_OUT"], "w") as f:
        json.dump(notes, f)
    os._exit(0)


timer = pya.QTimer(pya.Application.instance().main_window())
timer.singleShot = True
timer.timeout = main
timer.start(1500)
