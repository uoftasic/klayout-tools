"""Edit a gap at 5 Hz in the routed sky130A OTA and time live marker publication."""

import json
import math
import os
from pathlib import Path
from time import perf_counter
import traceback

import pya
from klayout_tools.core import actions

REPO = Path(__file__).resolve().parents[2]
OUT = Path(os.environ["LV_BENCH_OUT"])
COUNT = 40
PERIOD_MS = 200
app = pya.Application.instance()
app.set_config("hide-empty-layers", "false")
app.set_config("tip-window-hidden", "only-top-level-shown-by-default=3,editor-mode=4")


class Benchmark:
    def __init__(self, live_drc):
        self.u = live_drc
        self.edit_times = []
        self.latencies = []
        self.pending = None
        self.bridge = None
        self.last_gap = False
        self.edit_timer = pya.QTimer(self.u.mw)
        self.edit_timer.interval = PERIOD_MS
        self.edit_timer.timeout = self.edit
        self.deadline = pya.QTimer(self.u.mw)
        self.deadline.singleShot = True
        self.deadline.timeout = self.finish
        self.probe = pya.QTimer(self.u.mw)
        self.probe.interval = 5
        self.probe.timeout = self.observe

    def start(self):
        self.u.mw.load_layout(str(REPO / "designs/ota5t/sky130A/ota5t.gds"), 0)
        view = self.u.mw.current_view()
        cv = view.active_cellview()
        layout, top = cv.layout(), cv.cell
        self.shapes = top.shapes(layout.layer(68, 20))
        x = top.dbbox().right + 3
        self.shapes.insert(pya.DBox(x, 0, x + 1, 1))
        self.shapes.insert(pya.DBox(x + 1.1, 0, x + 2, 1))
        self.bridge_box = pya.DBox(x + 0.9, 0, x + 1.2, 1)
        self.bridge = self.shapes.insert(self.bridge_box)
        self.gap = pya.DBox(x + 1, 0, x + 1.1, 1)
        view.zoom_fit()
        actions.trigger("verify.drc_live")
        self.edit_timer.start()
        self.probe.start()
        self.deadline.start(COUNT * PERIOD_MS + 2000)

    def edit(self):
        if self.bridge is None:
            self.bridge = self.shapes.insert(self.bridge_box)
        else:
            self.bridge.delete()
            self.bridge = None
        now = perf_counter()
        self.edit_times.append(now)
        self.pending = (now, self.bridge is None)
        if len(self.edit_times) == COUNT:
            self.edit_timer.stop()

    def observe(self):
        result = self.u.last_result or {}
        has_gap = any(shape.bbox().touches(self.gap) for _, shape in result.get(0, []))
        if has_gap != self.last_gap:
            self.last_gap = has_gap
            if self.pending and has_gap == self.pending[1]:
                self.latencies.append(perf_counter() - self.pending[0])
                self.pending = None

    def finish(self):
        ordered = sorted(self.latencies)
        duration = self.edit_times[-1] - self.edit_times[0]
        report = {
            "samples": len(self.edit_times),
            "updates": len(ordered),
            "edit_hz": (len(self.edit_times) - 1) / duration,
            "update_hz": (len(ordered) - 1) / duration,
            "p95_ms": 1000 * ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None,
            "max_ms": 1000 * ordered[-1] if ordered else None,
        }
        OUT.write_text(json.dumps(report, indent=2))
        os._exit(0)


def start():
    global benchmark
    try:
        from klayout_tools.verify.ui import _instance
        benchmark = Benchmark(_instance)
        benchmark.start()
    except Exception:
        OUT.write_text(traceback.format_exc())
        os._exit(1)


timer = pya.QTimer(app.main_window())
timer.singleShot = True
timer.timeout = start
timer.start(1500)
