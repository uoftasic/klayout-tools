"""One-shot Rust verification actions for the active layout."""

import time

import pya

from klayout_tools.core import actions, pdk as core_pdk, sidecar
from klayout_tools.verify import rust
from klayout_tools.workbench import lvs

_process = None


def run(check, view=None, *, reference=None):
    from klayout_tools.schematic import ui as schematic_ui
    from klayout_tools.verify import tapeout

    global _process
    title = rust.ENGINES[check]
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message(f"{title}: no layout open", 5000)
        return
    if _process is not None:
        mw.message("A Rust verification trial is already running", 5000)
        return
    try:
        rust.executable(check)
        path = cv.filename() or None
        layout, cell = cv.layout(), cv.cell
        sdl = schematic_ui._instance
        link = sdl.session.link(layout, path, cell) if sdl else None
        pdk = (link or {}).get("pdk") if reference is None else None
        pdk = pdk or core_pdk.current(cv)
        if pdk not in rust.PDKS:
            raise ValueError(f"Choose a supported layout technology ({', '.join(rust.PDKS)})")
        work = rust.work_dir(sidecar.work_dir(path))
        spice = None
        if check == "lvs":
            if reference is not None:
                spice = work / "reference.spice"
                spice.write_text(reference + "\n")
            elif link:
                spice, _, _ = lvs._schematic_netlist(sdl, layout, path, cell, pdk, str(work))
            else:
                raise ValueError("Link a schematic or choose a reference netlist in Manual mode")
        gds = work / "layout.gds"
        tapeout.write(layout, cell, str(gds), pdk)
        cmd = rust.command(check, gds, cell.name, pdk, work, spice)
    except (OSError, ValueError, RuntimeError) as exc:
        mw.message(f"{title}: {exc}", 12000)
        return

    key = lvs.key_of(view, cv)
    start = time.monotonic()
    proc = pya.QProcess(mw)
    proc.workingDirectory = str(work)

    def finished(code, status):
        global _process
        _process = None
        stdout = bytes(proc.readAllStandardOutput()).decode(errors="replace")
        stderr = bytes(proc.readAllStandardError()).decode(errors="replace")
        try:
            message = rust.finish(check, work, code if status == pya.QProcess.NormalExit else None,
                                  stdout, stderr)
            if check == "drc" and not view.destroyed():
                active = view.active_cellview()
                if active.cell is not None and lvs.key_of(view, active) == key:
                    report = pya.ReportDatabase(title)
                    report.load(str(work / "drc.lyrdb"))
                    index = view.add_rdb(report)
                    if code == 1:
                        view.show_rdb(index, active.index())
        except (OSError, ValueError, RuntimeError) as exc:
            message = str(exc)
        mw.message(f"{message} ({time.monotonic() - start:.2f} s). Files: {work}", 15000)
        proc.deleteLater()

    def failed(error):
        if error == pya.QProcess.FailedToStart:
            finished(None, None)

    proc.finished = finished
    proc.errorOccurred = failed
    _process = proc
    mw.message(f"{title}: running a trial on {cell.name}", 5000)
    proc.start(cmd[0], cmd[1:])


def _run_lvs():
    from klayout_tools.workbench.menu import manual_mode

    if manual_mode():
        lvs.ask_reference(lambda view, reference: run("lvs", view, reference=reference))
    else:
        run("lvs")


def install():
    for name, callback in (("drc", lambda: run("drc")), ("lvs", _run_lvs)):
        action = pya.Action()
        action.title = f"Try {rust.ENGINES[name]}..." if name == "lvs" else "Try RustDRC"
        action.on_triggered = callback
        actions.register(f"verify.rust_{name}", action)
