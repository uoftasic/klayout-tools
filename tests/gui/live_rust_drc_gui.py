"""Exercise the opt-in live RustDRC action with a real RustDRC binary."""

import os
from pathlib import Path
import time
import traceback

import pya


def until(predicate):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        pya.QApplication.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Live RustDRC did not finish in time")


def check():
    from klayout_tools.core import actions
    from klayout_tools.verify import results, ui
    from klayout_tools.workbench import sidebar

    live = ui._instance
    live.mw.load_layout(os.environ["RUST_LIVE_GDS"], "sky130A", 1)
    view = live.mw.current_view()
    panel = sidebar._instance
    actions.trigger("workbench.manual_mode")
    manual_lvs = panel.tool_items["verify.rust_lvs"]
    assert manual_lvs.parent().parent().text(0) == "Manual layout" and not manual_lvs.isDisabled()
    actions.trigger("workbench.manual_mode")
    cv = view.active_cellview()
    shapes = cv.cell.shapes(cv.layout().layer(68, 20))
    x = cv.cell.dbbox().right + 3
    shapes.insert(pya.DBox(x, 0, x + 1, 1))
    shapes.insert(pya.DBox(x + 1.1, 0, x + 2.1, 1))
    bridge_box = pya.DBox(x + 0.9, 0, x + 1.2, 1)
    bridge = shapes.insert(bridge_box)
    key = live._key(view, cv)

    def rust_markers():
        return live.known.get(key, {}).get(results.RUST_TIER, [])

    actions.trigger("verify.drc_live_rust")
    assert live.a_rust.is_checked() and not live.a_live.is_checked()
    until(lambda: live.runs == 1)
    assert rust_markers() == [], rust_markers()
    bridge.delete()
    until(lambda: live.runs == 2)
    assert [rule for rule, _ in rust_markers()] == ["m1.2"], rust_markers()
    assert any(view.rdb(i).description == ui.RDB_NAME for i in range(view.num_rdbs()))
    bridge = shapes.insert(bridge_box)
    until(lambda: live.runs == 3)
    assert rust_markers() == [], rust_markers()

    # Repair the gap while its report is in flight, before the next edit poll.
    live.timer.stop()
    bridge.delete()
    live._tick()
    live._tick()
    assert live.job and live.job.get("rust")
    bridge = shapes.insert(bridge_box)
    until(lambda: live.proc is None)
    assert live.runs == 3 and live.rust_waiting and rust_markers() == []
    live._tick()
    live._tick()
    until(lambda: live.runs == 4)
    assert rust_markers() == [], rust_markers()

    bridge.delete()
    live._tick()
    live._tick()
    assert live.job and live.job.get("rust")
    actions.trigger("verify.drc_live")
    until(lambda: live.proc is None)
    assert live.a_live.is_checked() and not live.a_rust.is_checked()
    assert live.live and not live.rust_live
    assert live.runs == 4 and rust_markers() == []


def run():
    output = Path(os.environ["RUST_LIVE_OUT"])
    try:
        check()
    except Exception:
        output.write_text(traceback.format_exc())
        os._exit(1)
    output.write_text("ok")
    os._exit(0)


timer = pya.QTimer(pya.Application.instance().main_window())
timer.singleShot = True
timer.timeout = run
timer.start(1500)
