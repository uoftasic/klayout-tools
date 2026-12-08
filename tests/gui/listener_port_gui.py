# KLayout macro (klayout -nc -e -rm tests/gui/listener_port_gui.py, under Xvfb) for
# tests/gui/test_listener_port_gui.py: started while the xschem listener's port ($KT_LAYOUT_PORT) is taken, KLayout
# does not listen. Writes $OUT (JSON) and ends KLayout with os._exit, without flushing stdout: the "port taken"
# line has to be in the log already.

import json
import os
import traceback

import pya

notes = {}


def run():
    try:
        from klayout_tools.schematic import ui
        notes["listening"] = ui._instance.listener is not None
    except Exception:          # noqa: BLE001
        notes["error"] = traceback.format_exc()
    with open(os.environ["OUT"], "w") as f:
        json.dump(notes, f)
    os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 3000
t.timeout = run
t.start()
