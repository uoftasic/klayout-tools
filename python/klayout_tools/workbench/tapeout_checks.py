"""Tapeout checks and fill from the menu (roadmap PLT-6): pattern density and Magic's antenna check on the active
cell; its tapeout GDS with fill; fill keepouts.

The cell is written as the tapeout GDS would be (``verify.tapeout``: overlays left out, failed PCells refused)
into the layout's work folder; density is measured here (``verify.fill``, a second or so), the antenna check
runs Magic in a background process (``verify.antenna``). Each result goes into KLayout's marker browser
("Density", "Antenna") and a summary into the status bar.

    klayout-tools > Verify > Tapeout checks (density, antenna)      action verify.tapeout_checks
    klayout-tools > Verify > Draw fill keepout                      action verify.fill_keepout
    klayout-tools > Extract and save > Save tapeout GDS with fill... action verify.save_filled

Density limits apply to a whole chip: on a block smaller than one 700 um window only the whole-block average
is measured, which a block on its own usually misses; that is reported, not counted as a failure.
"""

import os
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.core import sidecar as sidecar_file

_state = {"action": None, "proc": None, "job": None, "last": None, "fill_proc": None, "fill_job": None,
          "last_fill": None}


def _show(view, cv, path, name, show):
    rdb = pya.ReportDatabase("")
    rdb.load(path)
    old = next((i for i in range(view.num_rdbs()) if view.rdb(i).description == name), None)
    index = view.replace_rdb(old, rdb) if old is not None else view.add_rdb(rdb)
    if show:
        view.show_rdb(index, cv.index())


def run(view=None):
    """Start the checks on the active cell. Returns the started job ({"density", "work", ...}), or None."""
    from klayout_tools.core import pdk as core_pdk
    from klayout_tools.verify import antenna, fill, tapeout
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("Tapeout checks: no layout open", 5000)
        return None
    if _state["proc"] is not None:
        mw.message("Tapeout checks: a run is in progress", 5000)
        return None
    pdk = core_pdk.current(cv) or "sky130A"
    path = cv.filename() or None
    base = sidecar_file.work_dir(path)
    work = os.path.join(base, "tapeout_checks") if base else tempfile.mkdtemp(prefix="kt_tapeout_")
    os.makedirs(work, exist_ok=True)
    gds = os.path.join(work, cv.cell.name + ".gds")
    try:
        tapeout.write(cv.layout(), cv.cell, gds, pdk)
        dens = fill.density(gds, cv.cell.name, pdk)
        dens.write_rdb(os.path.join(work, "density.lyrdb"))
        job = antenna.job(gds, cv.cell.name, os.path.join(work, "antenna"), pdk)
    except Exception as e:     # noqa: BLE001 - shown to the user
        mw.message("Tapeout checks: %s" % e, 10000)
        return None
    _show(view, cv, os.path.join(work, "density.lyrdb"), "Density", not dens.ok and dens.checked_windows)
    job.update(view=view, cv=cv.index(), top=cv.cell.name, pdk=pdk, gds=gds, work=work, density=dens)
    proc = pya.QProcess(mw)
    proc.workingDirectory = job["cwd"]
    proc.setProcessChannelMode(pya.QProcess.MergedChannels)
    proc.finished = lambda *_: _finished()
    _state["proc"], _state["job"] = proc, job
    proc.start(job["cmd"][0], job["cmd"][1:])
    mw.message("Tapeout checks: %s; antenna check running in Magic" % _density_text(dens), 10000)
    return job


def _density_text(dens):
    if dens.ok:
        return "density within limits"
    if not dens.checked_windows:
        return "density: block smaller than one window, whole-block average outside the chip limits (%d layers)" \
            % len({e[0] for e in dens.errors})
    return "density: %d windows outside the limits" % len(dens.errors)


def _finished():
    from klayout_tools.verify import antenna
    mw = pya.Application.instance().main_window()
    job, proc = _state["job"], _state["proc"]
    _state["proc"] = _state["job"] = None
    log = bytes(proc.readAllStandardOutput()).decode(errors="replace") if proc is not None else ""
    try:
        res = antenna.read(log, job["top"], job["pdk"], job["gds"])
    except Exception as e:     # noqa: BLE001 - shown to the user
        _state["last"] = {"density": job["density"], "antenna": None, "error": str(e)}
        mw.message("Tapeout checks: %s; antenna check failed: %s" % (_density_text(job["density"]), e), 15000)
        return
    rdb = res.write_rdb(os.path.join(job["work"], "antenna.lyrdb"))
    _state["last"] = {"density": job["density"], "antenna": res, "error": None}
    view = job["view"]
    try:
        if not view.destroyed():
            _show(view, view.cellview(job["cv"]), rdb, "Antenna", not res.ok)
    except Exception:     # noqa: BLE001 - the status bar still says it
        pass
    ant = "no antenna violations" if res.ok else "%d antenna violations" % len(res.violations)
    mw.message("Tapeout checks: %s; %s" % (_density_text(job["density"]), ant), 15000)


def save_filled(view=None, path=None):
    """Save the active cell as a tapeout GDS with fill (``verify.fill``), in the background: the tapeout copy is
    written now, the PDK's fill engine runs in its own process, and when it ends the fill cell is placed in the
    copy at ``path`` and its density measured ("Density" in the marker browser). Returns the started job."""
    from klayout_tools.core import pdk as core_pdk
    from klayout_tools.verify import fill, tapeout
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("Tapeout GDS with fill: no layout open", 5000)
        return None
    if _state.get("fill_proc") is not None:
        mw.message("Tapeout GDS with fill: a fill run is in progress", 5000)
        return None
    pdk = core_pdk.current(cv) or "sky130A"
    if path is None:
        default = tapeout.default_path(cv.filename(), cv.cell.name).replace("_tapeout.gds", "_tapeout_filled.gds")
        path = pya.FileDialog.ask_save_file_name("Save tapeout GDS with fill", default, "GDS (*.gds)")
        if not path:
            return None
    base = sidecar_file.work_dir(cv.filename() or None)
    work = os.path.join(base, "fill") if base else tempfile.mkdtemp(prefix="kt_fill_")
    os.makedirs(work, exist_ok=True)
    gds = os.path.join(work, cv.cell.name + ".gds")
    try:
        tapeout.write(cv.layout(), cv.cell, gds, pdk)
        # the copy has no overlays: the keepouts drawn on 255/40 come from the open layout
        j = fill.job(gds, cv.cell.name, work, pdk, keepouts=fill.drawn_keepouts(cv.layout(), cv.cell))
    except Exception as e:     # noqa: BLE001 - shown to the user
        mw.message("Tapeout GDS with fill: %s" % e, 10000)
        return None
    j.update(view=view, cv=cv.index(), gds=gds, path=path, pdk=pdk, work=work)
    proc = pya.QProcess(mw)
    proc.workingDirectory = j["cwd"]
    proc.setProcessChannelMode(pya.QProcess.MergedChannels)
    proc.finished = lambda *_: _fill_finished()
    _state["fill_proc"], _state["fill_job"] = proc, j
    proc.start(j["cmd"][0], j["cmd"][1:])
    mw.message("Tapeout GDS with fill: filling %s in the background" % j["top"], 10000)
    return j


def _fill_finished():
    from klayout_tools.verify import fill
    mw = pya.Application.instance().main_window()
    j, proc = _state.get("fill_job"), _state.get("fill_proc")
    _state["fill_proc"] = _state["fill_job"] = None
    log = bytes(proc.readAllStandardOutput()).decode(errors="replace") if proc is not None else ""
    code = proc.exitCode() if proc is not None else 1
    try:
        f = j["finish"](log, code)
        fill.merge(j["gds"], j["top"], f.path, j["path"])
        dens = fill.density(j["path"], j["top"], j["pdk"])
        dens.write_rdb(os.path.join(j["work"], "density_filled.lyrdb"))
    except Exception as e:     # noqa: BLE001 - shown to the user
        _state["last_fill"] = {"error": str(e)}
        mw.message("Tapeout GDS with fill failed: %s" % e, 15000)
        return
    _state["last_fill"] = {"error": None, "fill": f, "density": dens, "path": j["path"]}
    try:
        view = j["view"]
        if not view.destroyed():
            _show(view, view.cellview(j["cv"]), os.path.join(j["work"], "density_filled.lyrdb"), "Density",
                  not dens.ok and dens.checked_windows)
    except Exception:     # noqa: BLE001 - the status bar still says it
        pass
    mw.message("Tapeout GDS with fill: wrote %s (%d fill shapes); %s"
               % (j["path"], sum(f.shapes.values()), _density_text(dens)), 15000)


def draw_keepout(view=None):
    """Make the fill-keepout overlay (255/40) a layer of the active layout, select it and switch to the box tool:
    what is drawn there, fill (``verify.fill``) keeps out of, and Save tapeout GDS leaves out."""
    from klayout_tools.core import overlays
    from . import layer_panel
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("Fill keepout: no layout open", 5000)
        return None
    # the layer list is part of KLayout's undo: changed inside a transaction, or the undo history is dropped
    view.transaction("Fill keepout layer")
    try:
        cv.layout().layer(*overlays.FILL_KEEPOUT)
        layer_panel.update(view)
    finally:
        view.commit()
    group = layer_panel._find_group(view)
    c = group.first_child() if group is not None else None
    while c is not None and not c.at_end():
        node = c.current()
        if (node.source_layer, node.source_datatype) == overlays.FILL_KEEPOUT and node.cellview() == cv.index():
            view.current_layer = c
            break
        c.next_sibling(1)
    view.switch_mode("box")
    mw.message("Fill keepout: draw boxes or polygons on this layer; fill keeps out of them", 8000)
    return cv.index()


def last():
    """{"density", "antenna", "error"} of the last finished run, or None."""
    return _state["last"]


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["action"] is not None:
        return
    a = pya.Action()
    a.title = "Tapeout checks (density, antenna)"
    a.on_triggered = lambda: run()
    actions.register("verify.tapeout_checks", a)
    k = pya.Action()
    k.title = "Draw fill keepout"
    k.on_triggered = lambda: draw_keepout()
    actions.register("verify.fill_keepout", k)
    w = pya.Action()
    w.title = "Save tapeout GDS with fill..."
    w.on_triggered = lambda: save_filled()
    actions.register("verify.save_filled", w)
    _state["filled_action"] = w
    _state["action"] = a
    _state["keepout_action"] = k
