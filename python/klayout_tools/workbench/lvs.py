"""On-demand LVS from the Layout sidebar (roadmap VER-4).

Runs the PDK's KLayout LVS deck (``klayout_power_pcells.verify.klayout_lvs_job``) in a background process on a
copy of the active cell, against the schematic it is linked to; the result goes into KLayout's netlist browser
(full cross-highlighting) and, as a list of mismatched nets, devices and pins with their layout boxes
(``live_verify.lvs.mismatches``), into the sidebar's Verify tab.

    klayout-tools > Verify > Run LVS (KLayout deck)      action verify.lvs
"""

import os
import re
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.core import sidecar as sidecar_file

_state = {"runs": {}, "proc": None, "job": None, "action": None}


def key_of(view, cv):
    return (id(view), cv.index(), cv.cell.cell_index())


def result(view, cv):
    """{"status": "running" | "done" | "error", "matched", "mismatches", "report", "message"} of the cell's last
    run, or None."""
    return _state["runs"].get(key_of(view, cv)) if cv is not None and cv.cell is not None else None


def _schematic_netlist(sdl, layout, path, cell, pdk, work):
    """A SPICE copy of the linked schematic whose top subcircuit has the layout cell's name."""
    from klayout_tools.schematic import xschem
    ln = sdl.session.link(layout, path, cell)
    source = sdl.session.schematic(layout, path, cell)
    if ln is None or not source:
        raise ValueError("this cell has no schematic link (Import schematic first)")
    spice = xschem.netlist(source, pdk, work) if xschem.is_schematic(source) else source
    with open(spice) as f:
        text = f.read()
    want = ln["sidecar"].get("top") or cell.name
    if want != cell.name:
        text = re.sub(r"(?im)^(\s*\.subckt\s+)%s(\s)" % re.escape(want), r"\g<1>%s\2" % cell.name, text, count=1)
    out = os.path.join(work, cell.name + "_schematic.spice")
    with open(out, "w") as f:
        f.write(text)
    rtl = sorted({spec["model"] for spec in ln["sidecar"]["instances"].values() if spec.get("rtl")})
    return out, rtl, ln["pdk"]


def run(view=None):
    """Start LVS on the active cell. Returns the started job, or None (with a message) when it can't start."""
    from klayout_tools.verify import signoff as verify
    from klayout_tools.schematic import ui as sdl_ui
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("LVS: no layout open", 5000)
        return None
    if _state["proc"] is not None:
        mw.message("LVS: a run is in progress", 5000)
        return None
    sdl = sdl_ui._instance
    layout, cell = cv.layout(), cv.cell
    path = cv.filename() or None
    key = key_of(view, cv)
    try:
        base = sidecar_file.work_dir(path)
        work = os.path.join(base, "lvs") if base else tempfile.mkdtemp(prefix="kt_lvs_")
        os.makedirs(work, exist_ok=True)
        link = sdl.session.link(layout, path, cell) if sdl else None
        pdk = (link or {}).get("pdk") or "sky130A"
        spice, rtl, pdk = _schematic_netlist(sdl, layout, path, cell, pdk, work)
        gds = os.path.join(work, cell.name + ".gds")
        opts = pya.SaveLayoutOptions()
        opts.select_cell(cell.cell_index())
        layout.write(gds, opts)
        job = verify.klayout_lvs_job(gds, cell.name, spice, work, pdk,
                                     blackboxes=tuple(rtl) if pdk == "sky130A" else ())
    except Exception as e:     # noqa: BLE001 - shown to the user
        _state["runs"][key] = {"status": "error", "message": str(e), "mismatches": []}
        mw.message("LVS: %s" % e, 10000)
        return None
    job.update(key=key, view=view, cv_index=cv.index(), top=cell.name,
               blackboxes=tuple(rtl) if pdk == "sky130A" else ())
    _state["runs"][key] = {"status": "running", "mismatches": [], "message": "LVS running"}
    proc = pya.QProcess(mw)
    proc.workingDirectory = job["cwd"]
    proc.finished = lambda *_: _finished()
    _state["proc"], _state["job"] = proc, job
    proc.start(job["cmd"][0], job["cmd"][1:])
    mw.message("LVS: running the %s KLayout deck on %s" % (pdk, cell.name), 5000)
    return job


def _finished():
    from klayout_tools.verify import signoff as verify
    from klayout_tools.verify import lvs as lv
    mw = pya.Application.instance().main_window()
    job, proc = _state["job"], _state["proc"]
    _state["proc"] = _state["job"] = None
    log = ""
    if proc is not None:
        log = bytes(proc.readAllStandardOutput()).decode(errors="replace")[-600:]
    if not os.path.isfile(job["report"]):
        _state["runs"][job["key"]] = {"status": "error", "mismatches": [],
                                      "message": "LVS wrote no report: " + log.strip()[-200:]}
        mw.message("LVS failed: no report", 10000)
        return
    matched, circuits, lvs = verify.klayout_lvs_read(job["report"], job["top"], job["blackboxes"])
    found = lv.mismatches(lvs)
    _state["runs"][job["key"]] = {"status": "done", "matched": matched, "mismatches": found,
                                  "report": job["report"],
                                  "message": "LVS: match" if matched else "LVS: %d mismatches" % len(
                                      [m for m in found if m.kind != "circuit"])}
    view = job["view"]
    try:
        if not view.destroyed():
            index = view.add_lvsdb(lvs)
            if not matched:
                view.show_lvsdb(index, job["cv_index"])
    except Exception:     # noqa: BLE001 - the list in the sidebar stays
        pass
    mw.message(_state["runs"][job["key"]]["message"], 10000)


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["action"] is not None:
        return
    a = pya.Action()
    a.title = "Run LVS (KLayout deck)"
    a.on_triggered = lambda: run()
    actions.register("verify.lvs", a)
    _state["action"] = a
