# KLayout macro (klayout -e -rm tests/gui/xfollow_gui.py, under Xvfb) for tests/gui/test_xfollow_gui.py: with xschem
# running on $KT_XSCHEM_PORT and the 5T OTA's layout open, what is selected in xschem is shown in the layout
# (SCH-1, schematic.xfollow). Writes $OUT (JSON), ends with os._exit.
import os, json, traceback, time, pya
OUT = os.environ["OUT"]; notes = {}


def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pya.QApplication.processEvents(); time.sleep(0.02)


def selected(v):
    from klayout_tools.schematic import importer
    return sorted(importer.instance_name(s.inst()) for s in v.object_selection if s.is_cell_inst())


def run():
    try:
        mw = pya.Application.instance().main_window()
        from klayout_tools.schematic import ui, xprobe
        from klayout_tools.route import ui as rui
        mw.load_layout(os.environ["GDS"], 0); settle(1)
        u = ui._instance
        v = mw.current_view()
        notes["on_by_default"] = bool(u.a_follow.is_checked()) and u.follow_timer.isActive()
        xs = xprobe.send
        # followed by the timer alone
        xs("xschem select instance M3")
        settle(1.5)
        notes["timer"] = selected(v)
        # a tick by hand: two devices, then a label's net, then nothing new
        xs("xschem unselect_all"); xs("xschem select instance M1"); xs("xschem select instance M2")
        notes["devices"] = list(u._follow_tick() or ())
        notes["devices_selected"] = selected(v)
        notes["unchanged"] = u._follow_tick()
        label = next(n.split()[0].strip("{}") for n in xs("xschem instance_list").replace("\r", "").split("\n")
                     if n.split()[1:2] == ["{lab_pin.sym}"] and xs("xschem getprop instance %s lab"
                                                                    % n.split()[0].strip("{}")) == "VOUT")
        xs("xschem unselect_all"); xs("xschem select instance %s" % label)
        notes["net"] = list(u._follow_tick() or ())
        notes["net_markers"] = len(u.follow_markers)
        # another tool in use: held back, then shown once Select is back
        v.switch_mode(rui.TOOL); settle(0.2)
        xs("xschem unselect_all"); xs("xschem select instance M5")
        notes["while_routing"] = u._follow_tick()
        notes["held_back"] = selected(v)
        v.switch_mode("select"); settle(1.0)                  # the timer shows it once Select is back
        notes["back_to_select"] = selected(v)
        # Show selection in xschem does not come straight back
        from klayout_tools.schematic import importer
        inst = importer.instances_by_name(v.active_cellview().cell)["XM4"]
        p = pya.ObjectInstPath(); p.cv_index = v.active_cellview().index(); p.top = v.active_cellview().cell.cell_index()
        p.append_path(pya.InstElement(inst)); v.object_selection = [p]
        u.xprobe()
        notes["xschem_after_show"] = xs("xschem selected_set")
        notes["no_echo"] = u._follow_tick()
        # switched off
        u.a_follow.checked = False; u.toggle_follow()
        notes["off"] = not u.follow_timer.isActive()
    except Exception:
        notes["error"] = traceback.format_exc()
    json.dump(notes, open(OUT, "w"), indent=1); os._exit(0)


t = pya.QTimer(pya.Application.instance().main_window()); t.singleShot = True; t.interval = 1500; t.timeout = run
t.start()
