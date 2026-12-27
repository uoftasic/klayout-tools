# Drive Tools > Live verify in KLayout's GUI under Xvfb (tools/verify/gui_check.sh):
# draw a met1 gap, run "DRC visible area", then turn live mode on, add a
# second gap and wait for the live check. Writes $LV_WORK/notes.json and
# screenshots; ends KLayout with os._exit.

import json
import os
import sys

import pya
from klayout_tools.core import actions

sys.path.insert(0, os.environ["QTDRIVE_DIR"])
from qtdrive import Again, Steps, grab, mw  # noqa: E402

WORK = os.environ["LV_WORK"]
notes = {}


def done(ok=True):
    with open(os.path.join(WORK, "notes.json"), "w") as f:
        json.dump(notes, f, indent=1, default=str)
    os._exit(0 if ok else 1)


def live_drc():
    from klayout_tools.verify import ui as u
    return u._instance


def setup():
    m = mw()
    m.move(0, 0)
    m.resize(1400, 880)
    cv = m.create_layout("sky130A", 1)
    ly = cv.layout()
    top = ly.create_cell("TOP")
    cv.cell = top
    li = ly.layer(68, 20)
    top.shapes(li).insert(pya.DBox(0, 0, 1, 1))
    top.shapes(li).insert(pya.DBox(1.1, 0, 2, 1))      # 0.10 um gap: m1.2
    top.shapes(li).insert(pya.DBox(0, 3, 4, 4))
    v = m.current_view()
    v.add_missing_layers()
    v.zoom_box(pya.DBox(-3, -3, 9, 7))
    notes["menu"] = mw().menu().is_valid("klayout_tools.verify.verify_drc_visible")


def run_visible():
    actions.trigger("verify.drc_visible")


def wait_done():
    u = live_drc()
    if u.proc is not None or u.runs < 1:
        raise Again()
    worker = u.workers["sky130A"]
    assert worker.ready and not worker.failed
    notes["visible"] = {t: sorted(set(r for r, _ in m)) for t, m in u.last_result.items()}
    notes["markers_visible"] = len(u.markers)
    v = mw().current_view()
    notes["rdbs"] = [v.rdb(i).description for i in range(v.num_rdbs())]
    assert len(u.labels) == 1
    grab(os.path.join(WORK, "visible.png"))
    box = v.box()
    v.zoom_box(pya.DBox(-200, -200, 200, 200))
    assert not u.labels
    v.zoom_box(box)
    assert len(u.labels) == 1
    notes["labels_follow_zoom"] = True


def live_on():
    actions.trigger("verify.drc_live")     # checkable: toggles on
    notes["live"] = live_drc().live


def has_new_gap(tier):
    return any(shape.bbox().left > 5 for _, shape in live_drc().last_result.get(tier, []))


def edit():
    v = mw().current_view()
    cv = v.active_cellview()
    li = cv.layout().layer(68, 20)
    u = live_drc()
    notes["runs_before_edit"] = u.runs
    u.run(v, cv, v.box())
    cv.cell.shapes(li).insert(pya.DBox(5, 0, 6, 1))
    cv.cell.shapes(li).insert(pya.DBox(6.08, 0, 7, 1))   # 0.08 um gap
    u._tick()
    assert u.proc is not None and has_new_gap(0) and not has_new_gap(1)
    notes["fast_while_deck_busy"] = True


def wait_live():
    u = live_drc()
    if u.runs <= notes["runs_before_edit"] or u.proc is not None:
        raise Again()
    notes["live_result"] = {t: [(r, str(s.bbox())) for r, s in m] for t, m in u.last_result.items()}
    notes["markers_after_live"] = len(u.markers)      # the first gap's markers stay
    assert has_new_gap(0) and has_new_gap(1)
    assert not u.workers["sky130A"].failed
    grab(os.path.join(WORK, "live.png"))


def repair():
    v = mw().current_view()
    cv = v.active_cellview()
    u = live_drc()
    u.run(v, cv, v.box())
    cv.cell.shapes(cv.layout().layer(68, 20)).insert(pya.DBox(5.9, 0, 6.2, 1))
    # Changing the viewport before the next poll used to swallow the repair.
    v.zoom_box(pya.DBox(-4, -3, 8, 7))
    u._tick()
    assert u.proc is not None and not has_new_gap(0)       # the deck's own marker stays until the deck has run again
    notes["fast_clear_while_deck_busy"] = True


def wait_repair():
    if live_drc().proc is not None:
        raise Again()
    assert not has_new_gap(0) and not has_new_gap(1)
    assert len(live_drc().labels) == 1


def complete_old_clip():
    u = live_drc()
    u.timer.stop()
    v = mw().current_view()
    cv = v.active_cellview()
    shapes = cv.cell.shapes(cv.layout().layer(68, 20))
    bounds = pya.DBox(5.9, 0, 6.2, 1)
    bridge = next(shape for shape in shapes.each() if shape.dbox == bounds)
    shapes.erase(bridge)
    u.run(v, cv, v.box())
    assert u.proc is not None
    shapes.insert(bounds)


def wait_old_clip():
    if live_drc().proc is not None:
        raise Again()
    assert not has_new_gap(0) and not has_new_gap(1)
    notes["discarded_deck_before_poll"] = True
    live_drc().workers["sky130A"].process.kill()


def check_fallback():
    u = live_drc()
    if not u.workers["sky130A"].failed:
        raise Again()
    notes["runs_before_fallback"] = u.runs
    run_visible()


def wait_fallback():
    u = live_drc()
    if u.proc is not None or u.runs <= notes["runs_before_fallback"]:
        raise Again()
    assert u.last_result[1] and not has_new_gap(1)
    notes["fallback_after_worker_exit"] = True
    u.clear()


def setup_pad_move():
    global moving_instance, pad_area
    u = live_drc()
    v = mw().current_view()
    cv = v.active_cellview()
    ly = cv.layout()
    metal = ly.layer(68, 20)
    device = ly.create_cell("MOVE_SAMPLE")
    device.shapes(metal).insert(pya.DBox(0, 0, 1, 1))
    moving_instance = cv.cell.insert(pya.DCellInstArray(device.cell_index(), pya.DTrans(-9.0, 8.0)))
    pad_area = pya.DBox(3, 8, 3.2, 8.2)
    cv.cell.shapes(metal).insert(pad_area)
    v.zoom_box(pya.DBox(-13, -3, 17, 12))
    u.prev_key = None
    u._tick()


def pad_markers():
    return [(rule, str(shape)) for rule, shape in (live_drc().last_result or {}).get(1, [])
            if rule == "m1.6" and shape.bbox().touches(pad_area)]


def move_past_pad():
    moving_instance.transform(pya.DTrans(22.0, 0.0))
    u = live_drc()
    u._tick()
    assert not pad_markers()
    u._tick()


def verify_scoped_result():
    if live_drc().proc is not None:
        raise Again()
    assert not pad_markers()
    run_visible()


def verify_pad_stays():
    u = live_drc()
    if u.proc is not None:
        raise Again()
    original = pad_markers()
    assert original
    moving_instance.transform(pya.DTrans(-22.0, 0.0))
    u._tick()
    assert pad_markers() == original
    u._tick()
    notes["untouched_pad_markers_stay"] = True


def finish_pad_move():
    if live_drc().proc is not None:
        raise Again()
    assert len(pad_markers()) == 1
    live_drc().clear()
    assert not live_drc().labels and not live_drc().markers
    v = mw().current_view()
    assert all(v.rdb(i).description != "Live DRC" for i in range(v.num_rdbs()))
    notes["cleared_marker_database"] = True
    done()


def fail():
    grab(os.path.join(WORK, "FAILED.png"))
    done(False)


steps = Steps([(1500, setup), (800, run_visible), (500, wait_done), (500, live_on), (2500, edit),
               (500, wait_live), (300, repair), (500, wait_repair), (250, complete_old_clip),
               (500, wait_old_clip), (250, check_fallback), (500, wait_fallback),
               (250, setup_pad_move), (250, move_past_pad), (500, verify_scoped_result),
               (500, verify_pad_stays), (500, finish_pad_move)],
              os.path.join(WORK, "gui.log"), fail)
steps.start(2500)
