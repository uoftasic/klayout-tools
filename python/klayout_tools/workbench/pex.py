"""Parasitic extraction from the menu (roadmap VER-5).

Runs kpex (``verify.pex``) in a background process on a copy of the active cell. When the cell is linked to a
schematic, kpex gets it, so the netlist follows the schematic's port order and device names and kpex checks the
device totals and pins against it. The result is a SPICE netlist in the layout's work folder
(``<layout>.kt/pex/<cell>_<mode>.spice``), and a summary: each net's capacitance and each port's resistance to its
devices.

    klayout-tools > Verify > Extract parasitics (kpex)...      action verify.pex

RC mode (resistance and coupling capacitance) is the one to simulate with; C mode (capacitance only, one node per
net) is much quicker on large layouts: kpex's RC run on the whole buck reference (two 2 mm power FETs) took over
20 minutes.
"""

import os
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.core import pdk as core_pdk
from klayout_tools.core import sidecar as sidecar_file

_state = {"runs": {}, "proc": None, "job": None, "action": None, "dialog": None}
MODES = (("RC: resistance and coupling capacitance", "RC"), ("C: capacitance to ground only (quick)", "C"),
         ("CC: coupling capacitance, one node per net", "CC"))


def result(view, cv):
    """{"status": "running" | "done" | "error", "netlist", "report", "message"} of the cell's last run, or None."""
    from klayout_tools.workbench.lvs import key_of
    return _state["runs"].get(key_of(view, cv)) if cv is not None and cv.cell is not None else None


def run(view=None, mode=None):
    """Start kpex on the active cell. ``mode`` None asks. Returns the job, or None (with a message)."""
    from klayout_tools.schematic import ui as sdl_ui
    from klayout_tools.verify import pex
    from klayout_tools.workbench.lvs import _schematic_netlist, key_of
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("Extraction: no layout open", 5000)
        return None
    if _state["proc"] is not None:
        mw.message("Extraction: a run is in progress", 5000)
        return None
    if not pex.available():
        mw.message("Extraction: kpex is not installed (pip install klayout-pex)", 10000)
        return None
    if mode is None:
        labels = [label for label, _ in MODES]
        picked = pya.InputDialog.ask_item("Extract parasitics (kpex)", "Extraction mode for %s:" % cv.cell.name,
                                          labels, 0)
        if picked is None:
            return None
        mode = dict(MODES)[picked]
    sdl = sdl_ui._instance
    layout, cell = cv.layout(), cv.cell
    path = cv.filename() or None
    key = key_of(view, cv)
    try:
        base = sidecar_file.work_dir(path)
        work = os.path.join(base, "pex") if base else tempfile.mkdtemp(prefix="kt_pex_")
        os.makedirs(work, exist_ok=True)
        link = sdl.session.link(layout, path, cell) if sdl else None
        pdk = (link or {}).get("pdk") or core_pdk.name(cv.technology) or "sky130A"
        spice = None
        if link is not None:
            spice, _, pdk = _schematic_netlist(sdl, layout, path, cell, pdk, work)
        gds = os.path.join(work, cell.name + ".gds")
        opts = pya.SaveLayoutOptions()
        opts.select_cell(cell.cell_index())
        layout.write(gds, opts)
        job = pex.job(gds, cell.name, work, pdk, schematic=spice, mode=mode)
    except Exception as e:     # noqa: BLE001 - shown to the user
        _state["runs"][key] = {"status": "error", "message": str(e)}
        mw.message("Extraction: %s" % e, 10000)
        return None
    job.update(key=key)
    _state["runs"][key] = {"status": "running", "message": "kpex running (%s)" % mode}
    proc = pya.QProcess(mw)
    proc.workingDirectory = job["cwd"]
    proc.finished = lambda *_: _finished()
    _state["proc"], _state["job"] = proc, job
    env = ["%s=%s" % (k, job["env"][k]) for k in ("PDK_ROOT", "PDK")]
    proc.start("env", env + job["cmd"])
    mw.message("Extraction: kpex %s on %s%s" % (mode, cell.name, " against the schematic" if spice else ""), 8000)
    return job


def _finished():
    from klayout_tools.verify import pex
    mw = pya.Application.instance().main_window()
    job, proc = _state["job"], _state["proc"]
    _state["proc"] = _state["job"] = None
    res = pex.read(job["result"])
    if not res["ok"]:
        log = bytes(proc.readAllStandardOutput()).decode(errors="replace")[-400:] if proc is not None else ""
        message = "kpex failed at %s: %s" % (res["stage"], "; ".join(res["errors"]) or log.strip())
        _state["runs"][job["key"]] = {"status": "error", "message": message}
        mw.message(message[:300], 15000)
        return
    netlist = job["netlist"] if os.path.isfile(job["netlist"]) else res["netlist"]
    try:
        text = pex.report(netlist)
    except Exception as e:     # noqa: BLE001 - the netlist is still there
        text = "Could not summarise the netlist: %s" % e
    notes = res["problems"] + [w for w in res["warnings"] if not w.startswith("--schematic supplies")]
    if notes:
        text += "\n\nkpex says:\n" + "\n".join("  " + n for n in notes)
    text += "\n\nNetlist: %s" % netlist
    _state["runs"][job["key"]] = {"status": "done", "netlist": netlist, "report": text, "mode": job["mode"],
                                  "message": "Extraction done: %s" % netlist}
    mw.message("Extraction done (%s): %s" % (job["mode"], netlist), 15000)
    show(text)


def show(text):
    mw = pya.Application.instance().main_window()
    dialog = pya.QDialog(mw)
    dialog.setWindowTitle("Parasitics (kpex)")
    box = pya.QVBoxLayout(dialog)
    output = pya.QPlainTextEdit(dialog)
    output.setReadOnly(True)
    output.setPlainText(text)
    box.addWidget(output)
    dialog.resize(820, 520)
    _state["dialog"] = dialog          # kept, so the non-modal dialog is not collected
    dialog.show()


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["action"] is not None:
        return
    a = pya.Action()
    a.title = "Extract parasitics (kpex)..."
    a.on_triggered = lambda: run()
    actions.register("verify.pex", a)
    _state["action"] = a
