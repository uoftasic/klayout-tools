"""Power ERC from the menu (roadmap PWR-5): ``power.erc`` on the active cell, its findings in KLayout's marker
browser.

    klayout-tools > Verify > Power ERC      action verify.erc
"""

import os
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.core import sidecar as sidecar_file

_state = {"action": None}


def run(view=None):
    """Run the ERC on the active cell; returns the findings (or None with a message)."""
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
            found = erc.run(cv.layout(), cv.cell, link["sidecar"], pdk_rules.get(link["pdk"]), link.get("layout") or path)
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


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["action"] is not None:
        return
    a = pya.Action()
    a.title = "Power ERC"
    a.on_triggered = lambda: run()
    actions.register("verify.erc", a)
    _state["action"] = a
