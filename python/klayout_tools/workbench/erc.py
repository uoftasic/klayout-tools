"""Power ERC from the menu (roadmap PWR-5): ``power.erc`` on the active cell, its findings in KLayout's marker
browser. With a simulation's raw file, its voltages are checked against the devices' ratings too.

    klayout-tools > Verify > Power ERC                      action verify.erc
    klayout-tools > Verify > Power ERC with a simulation    action verify.erc_simulation
"""

import os
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.core import sidecar as sidecar_file

_state = {"action": None, "folder": None}


def run(view=None, raw_path=None):
    """Run the ERC on the active cell; returns the findings (or None with a message). ``raw_path``: an ngspice raw file
    whose voltages are checked too."""
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.power import erc
    from klayout_tools.schematic import ui as sdl_ui
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("ERC: no layout open", 5000)
        return None
    sdl = sdl_ui._instance
    path = cv.filename() or None
    link = sdl.session.link(cv.layout(), path, cv.cell) if sdl else None
    if link is None:
        mw.message("ERC: this cell has no schematic link (Import schematic first)", 8000)
        return None
    try:
        from klayout_tools.core.busy import working
        with working("Running ERC"):
            found = erc.run(cv.layout(), cv.cell, link["sidecar"], pdk_rules.get(link["pdk"]),
                            link.get("layout") or path, raw_path=raw_path)
    except Exception as e:     # noqa: BLE001 - shown to the user
        mw.message("ERC failed: %s" % e, 10000)
        return None
    base = sidecar_file.work_dir(path)
    work = base if base else tempfile.mkdtemp(prefix="kt_erc_")
    os.makedirs(work, exist_ok=True)
    rdb_path = erc.to_rdb(found, os.path.join(work, "erc.lyrdb"), cv.cell.name)
    rdb = pya.ReportDatabase("")
    rdb.load(rdb_path)
    old = next((i for i in range(view.num_rdbs()) if view.rdb(i).description == "Power ERC"), None)
    index = view.replace_rdb(old, rdb) if old is not None else view.add_rdb(rdb)
    if found:
        view.show_rdb(index, cv.index())
    mw.message("ERC: %d findings" % len(found) if found else "ERC: nothing found", 10000)
    return found


def run_with_simulation():
    """Ask for the raw file, starting where the last one was (or beside the layout), and run."""
    mw = pya.Application.instance().main_window()
    view = mw.current_view()
    cv = view.active_cellview() if view is not None else None
    layout = cv.filename() if cv is not None and cv.is_valid() else ""
    folder = _state["folder"] or (os.path.dirname(layout) if layout else "")
    path = pya.FileDialog.ask_open_file_name("Waveforms of a simulation of this cell", folder,
                                             "ngspice raw files (*.raw);;All files (*)")
    if not path:
        return None
    _state["folder"] = os.path.dirname(path)
    return run(raw_path=path)


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["action"] is not None:
        return
    a = pya.Action()
    a.title = "Power ERC"
    a.on_triggered = lambda: run()
    actions.register("verify.erc", a)
    b = pya.Action()
    b.title = "Power ERC with a simulation..."
    b.on_triggered = lambda: run_with_simulation()
    actions.register("verify.erc_simulation", b)
    _state["action"] = (a, b)
