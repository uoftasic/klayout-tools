# KLayout macro (klayout -e -rm tests/gui/erc_gui.py, under Xvfb) for tests/gui/test_erc_gui.py (PWR-5): the Power ERC of
# the reference buck from the menu, alone and with a simulation's raw file picked in the file dialog. Writes $ERC_OUT
# (JSON) and ends KLayout with os._exit.

import json
import os
import time
import traceback
from unittest.mock import patch

import pya

OUT = os.environ["ERC_OUT"]
notes = {}


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.02)


def markers(view):
    """The messages in the view's Power ERC marker databases, one list per database."""
    out = []
    for i in range(view.num_rdbs()):
        db = view.rdb(i)
        if db.description == "Power ERC":
            out.append(sorted(db.category_by_id(item.category_id()).name() for item in db.each_item()))
    return out


def run():
    try:
        from klayout_tools.core import actions
        from klayout_tools.workbench import menu
        mw = pya.Application.instance().main_window()
        menu.install()
        mw.load_layout(os.environ["ERC_GDS"], 0)
        events()
        view = mw.current_view()
        actions.trigger("verify.erc")
        events()
        notes["alone"] = markers(view)
        with patch.object(pya.FileDialog, "ask_open_file_name", return_value=os.environ["ERC_RAW"]) as ask:
            actions.trigger("verify.erc_simulation")
            notes["asked_in"] = ask.call_args.args[1]
        events()
        notes["simulated"] = markers(view)
        with patch.object(pya.FileDialog, "ask_open_file_name", return_value=None):
            actions.trigger("verify.erc_simulation")
        notes["cancelled"] = markers(view)
    except Exception:  # noqa: BLE001 - reported to the test
        notes["error"] = traceback.format_exc()
    with open(OUT, "w") as f:
        json.dump(notes, f)
    os._exit(0)


run()
