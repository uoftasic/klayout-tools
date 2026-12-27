"""KLayout macro: the picture of live DRC in docs/guide/live-drc.md (docs/img/live_drc.png). Two met2 boxes too
close to the wiring of the 5T OTA, the second one just drawn, as the quick check marks them.

    LIVE_DRC_PNG=docs/img/live_drc.png xvfb-run -a klayout -nc -e -rm tools/screenshots/live_drc_gui.py

Needs klayout-tools installed in KLayout.
"""

import os
import time
import traceback

import pya

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GDS = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")
LYP = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "klayout", "tech", "sky130A.lyp")
VIEW = pya.DBox(-2.6, 2.6, 0.9, 5.1)
BOXES = (pya.DBox(-1.97, 2.9, -1.55, 3.9), pya.DBox(-0.8, 3.6, -0.4, 4.6))


def events(n=20):
    for _ in range(n):
        pya.QApplication.processEvents()
        time.sleep(0.01)


def run():
    try:
        from klayout_tools.verify import ui
        mw = pya.Application.instance().main_window()
        mw.resize(1500, 950)
        cv = mw.load_layout(GDS, "sky130A", 1)
        view = mw.current_view()
        view.load_layer_props(LYP)
        view.max_hier()
        view.set_config("background-color", "#ffffff")
        view.set_config("grid-visible", "false")
        live = ui._instance
        live.a_live.checked = True
        live.toggle_live()
        view.zoom_box(VIEW)
        events()
        met2 = cv.cell.shapes(cv.layout().layer(69, 20))
        for box in BOXES:
            live.edit_over = True                  # as if the deck had reported the edit before
            met2.insert(box)
            live._tick()
        events()
        view.widget().grab().save(os.environ["LIVE_DRC_PNG"])
    except Exception:          # noqa: BLE001
        traceback.print_exc()
    finally:
        os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window())
t.singleShot = True
t.interval = 1500
t.timeout = run
t.start()
