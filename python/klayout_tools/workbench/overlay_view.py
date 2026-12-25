"""The overlay layout in the view (roadmap PLT-5, docs/archive/overlays.md C3).

Rooms and RTL pin plans are not in the design (``core.overlay_store``). In the GUI each design layout gets its
overlay layout as a second layout of the same view, made without the PDK's layers, so:

* rooms and pin plans draw over the design and can be selected and edited with KLayout's own tools, together with
  the design's shapes and instances;
* KLayout's undo covers them like any edit (the tools already wrap their edits in ``view.transaction``);
* the design stays the active layout: when the overlay becomes active (a click in its layer entries), the design
  is made active again, since every tool works on the active layout;
* the overlay's top cell places the pin-plan cells where their blocks are, refreshed every tick;
* when the design's file is saved (its modification time changes, seen by the tick or when the view closes), the
  sidecar is written with the rooms and pin plans: the JSON is written only on design save, so the GDS and its
  sidecar on disk stay a pair;
* the overlay layout itself is saved to a scratch file whenever it changes, only so that KLayout does not ask
  to save an untitled layout on close. That file is never read back: the sidecar is the stored copy;
* a change to rooms or pin plans marks the design as modified (a layout property, ``EDIT_MARK``, which GDS does
  not store; OASIS keeps it as a file property), so closing asks to save the design and the edit is not lost.
  The mark and the pin plans' placement are updated just before each ``view.commit()``, inside the edit's undo
  step: a layout change outside a transaction makes KLayout drop the undo history (only the last edit could be
  undone). The tick does it only for edits made with KLayout's own tools.

    from klayout_tools.workbench import overlay_view
    overlay_view.install(sdl)      # sdl: the schematic UI, for its session
"""

import json
import os
import tempfile

import pya

from klayout_tools.core import overlay_store, sidecar

TICK_MS = 400
_state = {"timer": None, "sdl": None, "saved": {}, "dirty": {}, "busy": False, "scratch": None, "views": set(),
          "stored": {}}
EDIT_MARK = "kt_overlay_edit"


is_overlay = overlay_store.is_overlay


def design_index(view, index):
    """The design cellview an overlay cellview belongs to (its own index for a design)."""
    layout = view.cellview(index).layout()
    owner = layout.meta_info_value(overlay_store.OWNER_KEY)
    if owner is None:
        return index
    for i in range(view.cellviews()):
        if view.cellview(i).layout().meta_info_value("kt_overlay_id") == owner:
            return i
    return index


def ensure(view, index):
    """Give the design cellview ``index`` its overlay cellview (once); returns the overlay's index."""
    cv = view.cellview(index)
    design = cv.layout()
    if is_overlay(design) or cv.cell is None:
        return None
    found = overlay_store.cellview_index(view, design)
    if found is not None:
        return found
    sdl = _state["sdl"]
    if sdl is not None:
        sdl.session.link(design, cv.filename() or None, cv.cell)     # loads the rooms and pin plans from the sidecar
    overlay_store.get(design)                           # the key, and any old 255/20 and 255/21 moved out
    active = view.active_cellview_index
    new = view.create_layout(cv.technology, True, False)  # no PDK layers: only the overlay group shows
    layout = view.cellview(new).layout()
    overlay_store.attach(design, layout)
    top = layout.cell(cv.cell.name) or layout.create_cell(cv.cell.name)
    view.cellview(new).cell = top
    view.active_cellview_index = active
    if id(view) not in _state["views"]:
        _state["views"].add(id(view))
        view.on_close += lambda: _closing(view)
    return new


def _scratch(view, index):
    if _state["scratch"] is None:
        _state["scratch"] = tempfile.mkdtemp(prefix="kt_overlays_")
    return os.path.join(_state["scratch"], "overlay_%d_%d.gds" % (id(view), index))


def _content(design):
    return json.dumps(overlay_store.dump(design), sort_keys=True)


def _mark_edits(design):
    """Mark the design modified when its rooms or pin plans differ from what the sidecar has."""
    key = design.meta_info_value("kt_overlay_id")
    now = _content(design)
    stored = _state["stored"].setdefault(key, now)
    if now != stored and design.property(EDIT_MARK) != now[-64:] + str(len(now)):
        design.set_property(EDIT_MARK, now[-64:] + str(len(now)))


def _keep_clean(view, index):
    """Save the overlay layout to its scratch file when it changed, so closing never asks about it."""
    if view.cellview(index).is_dirty():
        view.save_as(index, _scratch(view, index), pya.SaveLayoutOptions())


def _closing(view):
    try:
        for i in range(view.cellviews()):
            if not is_overlay(view.cellview(i).layout()):
                _save_on_design_save(view, i)
    except RuntimeError:
        pass


def _keep_design_active(view):
    i = view.active_cellview_index
    if i >= 0 and is_overlay(view.cellview(i).layout()):
        view.active_cellview_index = design_index(view, i)


def _save_on_design_save(view, index):
    cv = view.cellview(index)
    path = cv.filename()
    if not path or not os.path.isfile(path):
        return
    stamp = os.stat(path).st_mtime_ns
    key = (path, id(cv.layout()))
    last = _state["saved"].get(key)
    _state["saved"][key] = stamp
    # whether this session had unsaved edits, sticky until a save: a file that changes on disk while the layout
    # here is clean was written by someone else (another program, a script), and the link must not be
    # overwritten with this session's older copy
    was_dirty = _state["dirty"].get(key, False)
    _state["dirty"][key] = was_dirty or cv.is_dirty()
    sdl = _state["sdl"]
    ln = sdl.session.file_link(cv.layout(), path) if sdl is not None else None
    if ln is None or last == stamp:
        return
    # First sight of this file: write the link only when it is not this file's yet (a layout imported into
    # before it had a file, or saved under a new name); a layout opened with its sidecar is left alone.
    if last is None and ln.get("path") == sidecar.path(path):
        return
    if last is not None and not (was_dirty and not cv.is_dirty()):
        return
    _state["dirty"][key] = False
    sdl.session.save(cv.layout(), path)
    _state["stored"][cv.layout().meta_info_value("kt_overlay_id")] = _content(cv.layout())


def tick():
    if _state["busy"]:
        return
    mw = pya.Application.instance().main_window()
    view = mw.current_view() if mw is not None else None
    if view is None or view.cellviews() == 0 or view.is_transacting():
        return
    _state["busy"] = True
    try:
        _keep_design_active(view)
        for i in range(view.cellviews()):
            cv = view.cellview(i)
            if is_overlay(cv.layout()) or cv.cell is None:
                continue
            ov = ensure(view, i)
            if ov is not None:
                otop = view.cellview(ov).layout().cell(cv.cell.name)
                if otop is None:
                    otop = view.cellview(ov).layout().create_cell(cv.cell.name)
                if view.cellview(ov).cell is None or view.cellview(ov).cell.cell_index() != otop.cell_index():
                    view.cellview(ov).cell = otop
                overlay_store.sync_instances(cv.layout(), cv.cell)
                _keep_clean(view, ov)
                _mark_edits(cv.layout())
            _save_on_design_save(view, i)
    finally:
        _state["busy"] = False


def _before_commit(view):
    """Inside the closing transaction: the pin plans placed where their blocks now are, the design marked
    modified when its rooms or pin plans changed, a new overlay layer put in the layer panel's group."""
    if _state["busy"]:
        return
    try:
        for i in range(view.cellviews()):
            cv = view.cellview(i)
            if cv.cell is None or is_overlay(cv.layout()) or overlay_store.cellview_index(view, cv.layout()) is None:
                continue
            overlay_store.sync_instances(cv.layout(), cv.cell)
            _mark_edits(cv.layout())
        from klayout_tools.workbench import layer_panel
        layer_panel.sync(view)
    except RuntimeError:
        pass


def _before_transaction(view):
    """Give each design of ``view`` its overlay layout before an edit begins. Adding a layout to a view makes KLayout
    drop the undo history, so an edit made before the first tick could not be undone after it."""
    if _state["busy"]:
        return
    _state["busy"] = True
    try:
        for i in range(view.cellviews()):
            layout = view.cellview(i).layout()
            if not is_overlay(layout) and overlay_store.cellview_index(view, layout) is None:
                ensure(view, i)
    except RuntimeError:
        pass
    finally:
        _state["busy"] = False


def _hook_edits():
    """Run ``_before_transaction`` and ``_before_commit`` in every ``LayoutView.transaction()`` and ``commit()`` made
    from Python (every klayout-tools edit)."""
    if getattr(pya.LayoutView.commit, "_kt_hooked", False):
        return
    begin = pya.LayoutView.transaction

    def transaction(view, *args):
        if not view.is_transacting():
            _before_transaction(view)
        return begin(view, *args)
    pya.LayoutView.transaction = transaction
    original = pya.LayoutView.commit

    def commit(view):
        if view.is_transacting():
            _before_commit(view)
        return original(view)
    commit._kt_hooked = True
    pya.LayoutView.commit = commit


def install(sdl):
    mw = pya.Application.instance().main_window()
    _state["sdl"] = sdl
    if mw is None or _state["timer"] is not None:
        return
    _hook_edits()
    timer = pya.QTimer(mw)
    timer.interval = TICK_MS
    timer.timeout = tick
    timer.start()
    _state["timer"] = timer
