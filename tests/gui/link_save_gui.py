# KLayout macro (klayout -e -rm tests/gui/link_save_gui.py, under Xvfb) for tests/gui/test_link_save_gui.py: a
# layout whose file and link another program rewrites while it is open here keeps that link (the overlay tick
# used to write this session's older copy over it); a save from this session still writes the link.
# Writes $OUT (JSON), ends with os._exit.

import json
import os
import time
import traceback

import pya

OUT, GDS = os.environ["OUT"], os.environ["GDS"]
LINK = GDS + ".kt.json"
notes = {}


def events(seconds=1.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pya.QApplication.processEvents()
        time.sleep(0.05)


def run():
    try:
        mw = pya.Application.instance().main_window()
        mw.load_layout(GDS, 0)
        view = mw.current_view()
        cv = view.active_cellview()
        events()
        # another program rewrites the layout and its link
        with open(LINK) as f:
            data = json.load(f)
        data["written_elsewhere"] = True
        with open(LINK, "w") as f:
            json.dump(data, f, indent=1)
        other = pya.Layout()
        other.read(GDS)
        other.write(GDS)
        os.utime(GDS, None)
        events()
        with open(LINK) as f:
            notes["kept"] = json.load(f).get("written_elsewhere", False)
        # this session edits and saves: the link is written
        view.transaction("edit")
        cv.cell.shapes(cv.layout().layer(235, 4)).insert(pya.DBox(0, 0, 1, 1))
        view.commit()
        events(0.8)
        view.save_as(cv.index(), GDS, pya.SaveLayoutOptions())
        events()
        with open(LINK) as f:
            notes["saved"] = "written_elsewhere" not in json.load(f)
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
