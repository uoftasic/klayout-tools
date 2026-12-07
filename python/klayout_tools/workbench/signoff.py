"""Sign off from the menu: Magic DRC and netgen LVS of the active cell against its linked schematic.

Runs ``verify.signoff_run`` in a background process on a copy of the cell (the same copy and schematic netlist
as Run LVS), then shows the result in a message and in the sidebar's Issues tab (Magic DRC rules with their
counts, the netgen result with its log).

    klayout-tools > Verify > Sign off (Magic DRC, netgen LVS)      action verify.signoff
"""

import json
import os
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.core import sidecar as sidecar_file

_state = {"runs": {}, "proc": None, "job": None, "action": None}


def key_of(view, cv):
    return (id(view), cv.index(), cv.cell.cell_index())


def result(view, cv):
    """{"status": "running" | "done" | "error", "message", "issues": [text], ...} of the cell's last run, or
    None."""
    return _state["runs"].get(key_of(view, cv)) if cv is not None and cv.cell is not None else None


def summary(out):
    """(clean, message, issues) from ``signoff.json``'s content."""
    issues = []
    for what, err in sorted(out.get("errors", {}).items()):
        issues.append("%s did not run: %s" % ("Magic DRC" if what == "magic_drc" else "netgen LVS", err))
    rules = out.get("magic_drc")
    if rules:
        issues.extend("Magic DRC  ·  %s (%d)" % (rule, n) for rule, n in sorted(rules.items()))
    net = out.get("netgen")
    if net is not None and not net["matched"]:
        issues.append("netgen LVS  ·  no match: %s" % net["report"])
    drc = "Magic DRC did not run" if rules is None else ("Magic DRC clean" if not rules else
                                                         "Magic DRC %d errors" % sum(rules.values()))
    lvs = "netgen did not run" if net is None else ("netgen LVS match" if net["matched"] else "netgen LVS no match")
    return not issues, "Sign off: %s, %s" % (drc, lvs), issues


def run(view=None):
    """Start the sign-off of the active cell. Returns the started job, or None (with a message)."""
    from klayout_tools.schematic import ui as sdl_ui
    from klayout_tools.verify import signoff_run
    from klayout_tools.workbench import lvs
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("Sign off: no layout open", 5000)
        return None
    if _state["proc"] is not None:
        mw.message("Sign off: a run is in progress", 5000)
        return None
    sdl = sdl_ui._instance
    layout, cell = cv.layout(), cv.cell
    path = cv.filename() or None
    key = key_of(view, cv)
    try:
        base = sidecar_file.work_dir(path)
        work = os.path.join(base, "signoff") if base else tempfile.mkdtemp(prefix="kt_signoff_")
        os.makedirs(work, exist_ok=True)
        if os.path.exists(os.path.join(work, signoff_run.RESULT)):
            os.remove(os.path.join(work, signoff_run.RESULT))
        spice, rtl, pdk = lvs._schematic_netlist(sdl, layout, path, cell, "sky130A", work)
        # written for Magic as klayout-magic-pcells writes its own jobs: device variants named <device>__kmp_<hash>
        # (a cell named like a device model is a subcircuit to Magic, which netgen can't use), no context cell
        from klayout_magic_pcells import export
        gds = os.path.join(work, cell.name + ".gds")
        top = export.export_cell(layout, cell, gds, None).top
        cmd = signoff_run.command(gds, top, spice, work, pdk, rtl)
    except Exception as e:     # noqa: BLE001 - shown to the user
        _state["runs"][key] = {"status": "error", "message": "Sign off: %s" % e, "issues": []}
        mw.message("Sign off: %s" % e, 10000)
        return None
    job = {"key": key, "work": work, "cmd": cmd, "top": cell.name}
    _state["runs"][key] = {"status": "running", "message": "Sign off running (Magic DRC, netgen LVS)", "issues": []}
    proc = pya.QProcess(mw)
    proc.workingDirectory = work
    proc.finished = lambda *_: _finished()
    _state["proc"], _state["job"] = proc, job
    proc.start(cmd[0], cmd[1:])
    mw.message("Sign off: Magic DRC and netgen LVS of %s running (a minute or more)" % cell.name, 8000)
    return job


def _finished():
    from klayout_tools.verify import signoff_run
    mw = pya.Application.instance().main_window()
    job, proc = _state["job"], _state["proc"]
    _state["proc"] = _state["job"] = None
    log = bytes(proc.readAllStandardOutput()).decode(errors="replace") if proc is not None else ""
    path = os.path.join(job["work"], signoff_run.RESULT)
    if not os.path.isfile(path):
        msg = "Sign off failed: " + (log.strip()[-300:] or "no result")
        _state["runs"][job["key"]] = {"status": "error", "message": msg, "issues": []}
        mw.message(msg, 10000)
        return
    with open(path) as f:
        out = json.load(f)
    clean, message, issues = summary(out)
    _state["runs"][job["key"]] = {"status": "done", "clean": clean, "message": message, "issues": issues,
                                  "result": out}
    mw.message(message, 15000)
    pya.MessageBox.info("Sign off", message + ("" if clean else "\n\n" + "\n".join(issues[:20])) +
                        "\n\nFiles: " + job["work"], pya.MessageBox.Ok)


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["action"] is not None:
        return
    a = pya.Action()
    a.title = "Sign off (Magic DRC, netgen LVS)"
    a.on_triggered = lambda: run()
    actions.register("verify.signoff", a)
    _state["action"] = a
