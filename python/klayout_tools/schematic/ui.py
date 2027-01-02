"""KLayout GUI: the schematic, room and RTL actions (klayout-tools > Schematic, Rooms, RTL blocks).

* "Import schematic...": the devices of an xschem schematic (the .sch
  itself, netlisted by xschem in batch, or its LVS netlist) placed into
  the current cell as Magic-backed PCells (parked; instances already linked
  are updated), the layout linked to the schematic (``<layout>.kt.json``).
* "Check connectivity" (Ctrl+Alt+K): opens, shorts and floating terminals
  against the schematic, in the marker browser ("SDL connectivity"); flight
  lines (yellow) join the pieces of each open net, floating terminals boxed.
* "Live connectivity" (checkable): refresh on the first quiet poll after an edit.
* "Update from schematic (ECO)...": the changed schematic re-imported onto the
  placed layout; placement and routing stay, the report says what changed.
* "Clear flight lines".
* "Show selection in xschem", and "Follow xschem selection" (checkable, on): cross-probing (SCH-1) through
  xschem's Tcl server, ``schematic.xprobe`` one way, ``schematic.xfollow`` (polled) the other.
* "Make matched array from selection", "Make matched arrays from constraints", "Split matched array": two or
  more placed transistors (a pair, a mirror) replaced by one routed common-centroid CC_ARRAY, or put back
  (``matching.arrays``).
* "Fill area with decaps…": an empty area filled with decoupling capacitors, which are added to the xschem
  sheet first (``fill_ui``, ``power.fill``).
* "Show room outlines", "Select room", "Copy room...", "Make block from room": rooms of a
  hierarchical schematic (one per block instance, ``sdl.rooms``): select a
  room with its devices and wires; repeat one room's placement and wires
  onto other rooms of its block; turn a room into a block cell placed for
  every room of its block.

The work is done by ``sdl.session``; this module only wires it to the menu,
the view and the marker browser.
"""

import contextlib
import errno
import os
import time

import pya

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import actions, edits, overlay_store, overlays, props
from klayout_tools.core.busy import working

from klayout_tools.core import dirty

from . import check as chk, extensions, rooms, xschem
from . import session as sess

# menu item name -> core.actions ID
ACTION_IDS = {
    "sdl_import": "schematic.import", "sdl_check": "schematic.check", "sdl_live": "schematic.live",
    "sdl_locate_short": "schematic.locate_short", "sdl_locate_open": "schematic.locate_open",
    "sdl_eco": "schematic.eco", "sdl_clear": "schematic.clear",
    "sdl_room_outlines": "rooms.outlines", "sdl_room_select": "rooms.select", "sdl_room_copy": "rooms.copy",
    "sdl_room_block": "rooms.make_block", "sdl_room_reconnect": "rooms.reconnect",
    "sdl_abut": "rooms.abut", "sdl_chain": "rooms.chain", "sdl_fold": "rooms.fold",
    "sdl_place_in_row": "rooms.place_in_row",
    "sdl_well_group": "rooms.well_group", "sdl_place_again": "rooms.place_again", "sdl_room_fit": "rooms.fit",
    "sdl_device_setup": "schematic.device_setup", "sdl_decap_fill": "schematic.decap_fill",
    "sdl_array_make": "matching.make_array", "sdl_array_constraints": "matching.from_constraints",
    "sdl_array_split": "matching.split_array", "sdl_xprobe": "schematic.xprobe", "sdl_xfollow": "schematic.xfollow",
    "sdl_names": "schematic.names", "sdl_show": "schematic.show",
}
RDB_NAME = "SDL connectivity"
TICK_MS = 150
QUICK_MS = 100          # a check up to this long follows an edit at once; a longer one waits for a quiet tick
FOLLOW_MS = 300          # SCH-1: polling xschem while it answers
FOLLOW_IDLE_MS = 3000    # ... and while it does not (no xschem, or no listen port)
LISTEN_IDLE_MS = 500     # SCH-9: while xschem-tools has a connection open, check it for idle and unsent replies
MAX_LIVE_UM = 2000.0          # larger cells also get a hierarchy size check
MAX_LARGE_CELL_OBJECTS = 2000
FILTER = "xschem schematics and netlists (*.sch *.spice *.spc *.sp *.cir *.net *.cdl);;xschem schematics (*.sch);;" \
         "SPICE netlists (*.spice *.spc *.sp *.cir *.net);;CDL netlists (*.cdl);;All files (*)"


RECONNECT = "Wires that no longer fit: More tools > Route > Reconnect changed devices"


def _has_wires(cv):
    """Whether the cell of a view holds wires the router drew (they stay where they are when a device is drawn again)."""
    return any(props.route_ownership(shape) is not None for li in cv.layout().layer_indexes()
               for shape in cv.cell.shapes(li).each())


def _small_hierarchy(layout, cell):
    """Bound the work of flattening a physically large cell, including arrays."""
    sizes = {}
    layers = layout.layer_indexes()

    def count(current):
        index = current.cell_index()
        if index not in sizes:
            size = sum(current.shapes(li).size() for li in layers)
            for inst in current.each_inst():
                if size > MAX_LARGE_CELL_OBJECTS:
                    break
                copies = max(1, inst.na) * max(1, inst.nb)
                size += copies * (1 + count(inst.cell))
            sizes[index] = size
        return sizes[index]

    return count(cell) <= MAX_LARGE_CELL_OBJECTS



NETLIST_EXT = (".spice", ".sp", ".cir", ".cdl", ".net")


def _same_schematic(src):
    """The real paths a link source answers to for xschem: itself, and for a netlist (``ota5t.spice``) the
    xschem schematic of the same name next to it (``ota5t.sch``), which xschem-tools names in its requests."""
    real = os.path.realpath(src)
    out = {real}
    stem, ext = os.path.splitext(real)
    if ext.lower() in NETLIST_EXT and os.path.isfile(stem + ".sch"):
        out.add(stem + ".sch")
    return out

class SdlUI:
    def __init__(self):
        self.app = pya.Application.instance()
        self.mw = self.app.main_window()
        self.session = sess.Session(write_on_change=False)      # the sidecar is written on design save (PLT-5)
        self._clear_lines()
        self.room_markers = []
        self._room_joined = {}        # (layout, cell, room) -> nets joined across its edge at Select room (SCH-5)
        self.short_markers = []       # Locate short's path, until the next check
        self.room_overlay = None
        self.show_rooms = False
        self.carried = (frozenset(), pya.DVector(), None)   # devices drawn elsewhere for now, how far off (``carry``)
        self.show_conn = True         # "Show connectivity": flight lines and markers drawn (the check still runs)
        self.show_names = False       # "Show device names": each linked instance's schematic name on it
        self.name_markers = []
        self.name_overlay = None
        self.live = False
        self.prev = None
        self.prev_key = None
        self.settling = False         # an edit was seen; check on the next quiet tick
        self.check_ms = 0             # how long the last check took
        self.paused_context = None
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = TICK_MS
        self.timer.timeout = self._tick
        self.last = None             # the last sdl.check.Result
        # SCH-1: following xschem's selection (schematic.xfollow), on by default; polls only a linked layout
        self.follow = True
        self.follow_last = None      # the last xschem selection seen (shown, or seen while paused)
        self.follow_markers = []
        self.follow_timer = pya.QTimer(self.mw)
        self.follow_timer.interval = FOLLOW_MS
        self.follow_timer.timeout = self._follow_tick
        self.last_context = None
        # SCH-9, SCH-10: the listener for xschem-tools' messages (schematic.listener), woken by socket notifiers
        # on the GUI thread; a timer runs only while a connection is open
        self.listener = None
        self.notifiers = {}           # socket fd -> QSocketNotifier
        self.listen_timer = pya.QTimer(self.mw)
        self.listen_timer.interval = LISTEN_IDLE_MS
        self.listen_timer.timeout = self._listen_tick
        self.push_pending = None      # (view index, cellview index, cell name) of a queued push_to_layout
        self.pushing = False
        self._actions = []
        self.rtl = None              # the RTL blocks' UI (klayout_tools.rtl.ui.RtlUI), set by the workbench

    # -- menu -------------------------------------------------------------------------------------------
    def install(self):
        items = [("sdl_import", "Import schematic...", None, self.import_netlist),
                 ("sdl_check", "Check connectivity", "Ctrl+Alt+K", self.check),
                 ("sdl_locate_short", "Locate short", None, lambda: self.locate_short()),
                 ("sdl_locate_open", "Locate open", None, lambda: self.locate_open()),
                 ("sdl_live", "Live connectivity", None, self.toggle_live),
                 ("sdl_show", "Show connectivity", None, self.toggle_show),
                 ("sdl_eco", "Update from schematic (ECO)...", None, self.update),
                 ("sdl_clear", "Clear flight lines", None, self.clear),
                 ("sdl_xprobe", "Show selection in xschem", None, lambda: self.xprobe()),
                 ("sdl_xfollow", "Follow xschem selection", None, self.toggle_follow),
                 ("sdl_names", "Show device names", None, self.toggle_names),
                 ("sdl_room_outlines", "Show room outlines", None, self.toggle_rooms),
                 ("sdl_room_select", "Select room", None, lambda: self.select_room()),
                 ("sdl_room_copy", "Copy room...", None, lambda: self.copy_room()),
                 ("sdl_room_reconnect", "Reconnect room after a move", None, lambda: self.reconnect_room()),
                 ("sdl_room_block", "Make block from room", None, lambda: self.make_block()),
                 ("sdl_well_group", "Generate shared well and taps…", None, lambda: self.make_well_group()),
                 ("sdl_place_again", "Place again…", None, lambda: self.place_again()),
                 ("sdl_room_fit", "Fit room to devices", None, lambda: self.fit_rooms()),
                 ("sdl_abut", "Abut selected transistors", None, lambda: self.abut()),
                 ("sdl_chain", "Chain selected transistors in a row", None, lambda: self.chain()),
                 ("sdl_fold", "Fold transistors to a height…", None, lambda: self.fold()),
                 ("sdl_place_in_row", "Place standard cells in rows…", None, lambda: self.place_in_row()),
                 ("sdl_device_setup", "Device setup…", None, lambda: self.device_setup()),
                 ("sdl_decap_fill", "Fill area with decaps…", None, lambda: self.decap_fill()),
                 ("sdl_array_make", "Make matched array from selection", None, lambda: self.make_array()),
                 ("sdl_array_constraints", "Make matched arrays from constraints", None,
                  lambda: self.arrays_from_constraints()),
                 ("sdl_array_split", "Split matched array", None, lambda: self.split_array())]
        for name, title, shortcut, cb in items:
            a = pya.Action()
            a.title = title
            if shortcut:
                a.shortcut = shortcut
            if name == "sdl_live":
                a.checkable = True
                self.a_live = a
            if name == "sdl_room_outlines":
                a.checkable = True
                self.a_rooms = a
            if name == "sdl_show":
                a.checkable = True
                a.checked = True
                self.a_show = a
            if name == "sdl_names":
                a.checkable = True
                self.a_names = a
            if name == "sdl_xfollow":
                a.checkable = True
                a.checked = True
                self.a_follow = a
            a.on_triggered = cb
            actions.register(ACTION_IDS[name], a)
            self._actions.append(a)
        edits.watch(self._edited)
        if self.follow:
            self.follow_timer.start()
        self.start_listener()

    # -- helpers ----------------------------------------------------------------------------------------
    def _view(self):
        v = self.mw.current_view()
        if v is None or v.active_cellview().cell is None:
            self.mw.message("SDL: no layout open", 3000)
            return None, None
        return v, v.active_cellview()

    @staticmethod
    def _path(cv):
        return cv.filename() or None

    def _error(self, title, e):
        pya.MessageBox.warning("Schematic-driven layout", "%s:\n%s" % (title, e), pya.MessageBox.Ok)

    # -- actions ----------------------------------------------------------------------------------------
    def import_netlist(self):
        v, cv = self._view()
        if v is None:
            return
        start = os.path.dirname(self._path(cv) or "") or os.getcwd()
        path = pya.FileDialog.ask_open_file_name("xschem schematic, or its netlist (LVS mode)", start, FILTER)
        if not path:
            return
        modes = [("Park in rows", "park"), ("Place by connectivity", "connectivity")]
        if xschem.is_schematic(path):
            modes.insert(1, ("Use schematic positions", "schematic"))
        choices = {label: (mode, False) for label, mode in modes}
        choices.update({f"{label} with shared taps": (mode, True) for label, mode in modes})
        choice = pya.InputDialog.ask_item("Import schematic", "Initial placement", list(choices), 0)
        if not choice:
            return
        placement, grouped_taps = choices[choice]
        v.transaction("SDL import")
        try:
            with working("Importing the schematic"):
                rep = self.session.import_netlist(cv.layout(), cv.cell, path, path=self._path(cv),
                                                  technology=cv.technology, placement=placement, grouped_taps=grouped_taps)
        except Exception as e:     # noqa: BLE001 - shown to the user
            self._error("Import failed", e)
            return
        finally:
            v.commit()
        v.zoom_fit()
        note = "" if self._path(cv) else "\n\nThe layout has no file yet: the link is written next to it when you save it."
        pya.MessageBox.info("Schematic-driven layout", sess.report_text(rep) + note, pya.MessageBox.Ok)
        self.check(show_browser=False)

    def check(self, show_browser=True, seen=None):
        """Check connectivity and draw the result. ``seen``: the ``_live_state`` the live check has just taken; other
        callers' edits are then not checked a second time by the live check."""
        started = time.monotonic()
        self.settling = False
        v, cv = self._view()
        if v is None:
            return None
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            if show_browser:
                self.mw.message("SDL: this cell has no schematic link (Import schematic first)", 5000)
            return None
        if ln.get("path") is None and self._path(cv):
            self.session.save(cv.layout(), self._path(cv))
        try:
            with working("Checking connectivity") if show_browser else contextlib.nullcontext():
                res = self.session.check(cv.layout(), cv.cell, self._path(cv))
        except Exception as e:     # noqa: BLE001
            self._error("Check failed", e)
            return None
        self.last = res
        self.last_context = (id(v), cv.index(), cv.cell.cell_index())
        self._publish(v, cv, res, show_browser)
        self.check_ms = 1000 * (time.monotonic() - started)
        if self.live and self.paused_context != self.last_context:  # paused: its next tick would clear this result
            self.prev_key, self.prev = seen or self._live_state(v, cv, ln)
        edits.happened()                     # most tools check right after their edit: Live DRC looks now, too
        return res

    def update(self):
        v, cv = self._view()
        if v is None:
            return
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            self.mw.message("SDL: this cell has no schematic link (Import schematic first)", 5000)
            return
        default = self.session.schematic(cv.layout(), self._path(cv), cv.cell) or ""
        path = pya.FileDialog.ask_open_file_name("Changed schematic (or netlist)", default, FILTER)
        if not path:
            return
        self.update_from(v, cv, path)

    def update_from(self, v, cv, path):
        """Update from schematic ``path`` onto the view's cell: one undo step, the report, then the check."""
        v.transaction("SDL update from schematic")
        try:
            with working("Updating from the schematic"):
                rep = self.session.update(cv.layout(), cv.cell, path, self._path(cv))
        except Exception as e:     # noqa: BLE001
            self._error("Update failed", e)
            return
        finally:
            v.commit()
        note = "\n\n" + RECONNECT if (rep.get("updated") or rep.get("rewired")) and _has_wires(cv) else ""
        pya.MessageBox.info("Schematic-driven layout", sess.report_text(rep) + note, pya.MessageBox.Ok)
        self.check()

    # -- messages from xschem-tools (SCH-9, SCH-10; docs/contracts/xschem/messages.md) ----------------------
    def start_listener(self, port=None):
        """Listen on 127.0.0.1 ($KT_LAYOUT_PORT, else 2023). A taken port is said once and nothing listens."""
        from . import listener
        if self.listener is not None:
            return self.listener
        try:
            self.listener = listener.Server(self, port)
        except OSError as e:
            reason = "is taken" if e.errno == errno.EADDRINUSE else "is unavailable"
            text = "xschem-tools link: port %s %s (%s); Show in layout and Push to layout from xschem " \
                   "will not reach this KLayout" % (port or listener.port(), reason, e.strerror or e)
            # flushed: KLayout's stdout is often a pipe or a file, and a buffered line is lost when KLayout is
            # ended; the status line after startup, which would otherwise write over it
            print("klayout-tools: " + text, flush=True)
            self.mw.message(text, 10000)
            again = pya.QTimer(self.mw)
            again.singleShot = True
            again.interval = 2000
            again.timeout = lambda: self.mw.message(text, 10000)
            again.start()
            self._port_taken = again
            return None
        self.listener.on_drop = self._unwatch
        self._watch(self.listener.fileno())
        return self.listener

    def stop_listener(self):
        self.listen_timer.stop()
        if self.listener is not None:
            self._unwatch(self.listener.sock)
            self.listener.close()
            self.listener = None

    def _watch(self, fd):
        if fd not in self.notifiers:
            n = pya.QSocketNotifier(fd, pya.QSocketNotifier.Read, self.mw)
            n.activated = lambda *_: self._listen_tick()
            self.notifiers[fd] = n

    def _unwatch(self, sock):
        n = self.notifiers.pop(sock.fileno(), None)
        if n is not None:
            n.setEnabled(False)
            n.deleteLater()

    def _listen_tick(self):
        """Accept, read and answer what xschem-tools sent; then run a queued push_to_layout."""
        if self.listener is None:
            return
        self.listener.poll()
        for sock in self.listener.sockets():
            self._watch(sock.fileno())
        if self.listener.conns:
            if not self.listen_timer.isActive():
                self.listen_timer.start()
        else:
            self.listen_timer.stop()
        if self.push_pending is not None and not self.pushing:
            self._run_push()

    def _layout_for(self, schematic):
        """(view index, cellview index, cell name, link) of the open layout linked to ``schematic``, chosen as
        messages.md says: the active view's cell, else the one linked cell; ProbeError otherwise."""
        from .listener import ProbeError
        want = os.path.realpath(schematic)
        current = self.mw.current_view_index
        hits = []
        for vi in range(self.mw.views()):
            view = self.mw.view(vi)
            for ci in range(view.cellviews()):
                cv = view.cellview(ci)
                if not cv.is_valid():
                    continue
                layout, path = cv.layout(), self._path(cv)
                got = self.session.link(layout, path)
                names = sorted(((got or {}).get("cells") or {}))
                if cv.cell is not None and cv.cell.name in names:          # the shown cell first
                    names.remove(cv.cell.name)
                    names.insert(0, cv.cell.name)
                for name in names:
                    src = self.session.schematic(layout, path, name)
                    if src and want in _same_schematic(src):
                        hits.append((vi, ci, name, id(layout)))
        if not hits:
            raise ProbeError("not_linked", "no open layout is linked to %s" % schematic)
        shown = [h for h in hits if h[0] == current and self.mw.view(h[0]).active_cellview_index == h[1]]
        if shown:
            return shown[0][:3]
        if len({(h[3], h[2]) for h in hits}) == 1:
            return hits[0][:3]
        raise ProbeError("ambiguous", "%d open layouts are linked to %s and none is the active one; "
                                      "switch to the one to use" % (len(hits), schematic))

    def _show_layout(self, vi, ci, name):
        """Bring the chosen view, cellview and cell forward: (view, cellview)."""
        if self.mw.current_view_index != vi:
            self.mw.select_view(vi)
        v = self.mw.view(vi)
        if v.active_cellview_index != ci:
            v.active_cellview_index = ci
        cv = v.cellview(ci)
        if cv.cell is None or cv.cell.name != name:
            cv.cell = cv.layout().cell(name)
        return v, cv

    def _layout_info(self, cv):
        f = self._path(cv)
        return {"file": os.path.abspath(f) if f else None, "cell": cv.cell.name}

    def select_instances(self, schematic, instances):
        """select_instances: select and zoom to the devices of ``instances`` (paths from the top schematic) in
        the layout linked to ``schematic``. {"found", "missing", "layout"} for the ack."""
        from . import importer, xfollow
        from .listener import ProbeError
        if self.pushing:
            raise ProbeError("failed", "KLayout is updating the layout from the schematic; try again")
        vi, ci, name = self._layout_for(schematic)
        v, cv = self._show_layout(vi, ci, name)
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        found, missing, names = xfollow.match_paths(instances, ln["sidecar"].get("instances") or {})
        by_name = importer.instances_by_name(cv.cell)
        chosen, box = [], pya.DBox()
        for n in names:
            inst = by_name.get(n)
            if inst is None:
                continue
            p = pya.ObjectInstPath()
            p.cv_index, p.top = cv.index(), cv.cell.cell_index()
            p.append_path(pya.InstElement(inst))
            chosen.append(p)
            box += inst.dbbox()
        v.object_selection = chosen
        if not box.empty():
            margin = max(box.width(), box.height(), 2.0) * 0.5
            v.zoom_box(box.enlarged(margin, margin))
        self._follow_seen()          # xschem's own selection, now shown: Follow xschem selection skips it
        if instances:
            self.mw.message("From xschem: %s%s" % (", ".join(names) or "nothing in the layout",
                                                   "; not in the layout: " + ", ".join(missing) if missing else ""),
                            5000)
        return {"found": found, "missing": missing, "layout": self._layout_info(cv)}

    def push_to_layout(self, schematic):
        """push_to_layout: queue Update from schematic for the layout linked to ``schematic`` (run by the next
        listener tick, after the ack is sent). {"layout"} for the ack."""
        from .listener import ProbeError
        if self.pushing or self.push_pending is not None:
            raise ProbeError("busy", "an update from the schematic is already queued or running")
        vi, ci, name = self._layout_for(schematic)
        self.push_pending = (vi, ci, name, schematic)
        cv = self.mw.view(vi).cellview(ci)
        f = self._path(cv)
        return {"layout": {"file": os.path.abspath(f) if f else None, "cell": name}}

    def _run_push(self):
        vi, ci, name, schematic = self.push_pending
        self.pushing = True
        try:
            if vi >= self.mw.views() or ci >= self.mw.view(vi).cellviews():
                self.mw.message("Push to layout: the layout was closed", 8000)
                return
            v, cv = self._show_layout(vi, ci, name)
            self.update_from(v, cv, schematic)     # the .sch xschem saved, also for a layout linked to its netlist
        finally:
            self.push_pending = None
            self.pushing = False

    # -- rooms (sdl.rooms) -------------------------------------------------------------------------------
    def _room_of_selection(self, view, cv):
        """The room the current selection is in: a selected device's instance path, or a room's own shape."""
        from . import importer
        have = rooms.read(cv.layout(), cv.cell)
        for sel in view.each_object_selected():
            if sel.is_cell_inst():
                name = importer.instance_name(sel.inst())
                for path in have:
                    if name and (name == path or name.startswith(path + "/")):
                        return path
            elif sel.shape and sel.shape.is_valid():
                for path, r in have.items():
                    if sel.shape in (r["shape"], r["text"]):
                        return path
        return None

    def _ask_room(self, have, title):
        if not have:
            self.mw.message("SDL: this cell has no rooms (import a hierarchical schematic)", 5000)
            return None
        return pya.InputDialog.ask_item(title, "Room:", sorted(have), 0)

    def select_room(self, path=None):
        """Select a room's annotation, devices, and contained wires for KLayout's native editing tools."""
        from . import importer
        v, cv = self._view()
        if v is None:
            return None
        ly, cell = cv.layout(), cv.cell
        have = rooms.read(ly, cell)
        path = path or self._room_of_selection(v, cv) or self._ask_room(have, "Select room")
        ln = self.session.link(ly, self._path(cv), cell)
        if not path or path not in have or ln is None:
            return None
        sc = ln["sidecar"]
        from klayout_tools import pdk as pdk_rules
        table = pdk_rules.get(ln["pdk"])
        sel = []

        def shape_path(layer, shape):
            p = pya.ObjectInstPath()
            p.cv_index, p.top, p.layer, p.shape = cv.index(), cell.cell_index(), layer, shape
            return p

        room = have[path]
        # the room itself is in the overlay layout (core.overlay_store), shown as another cellview of this view
        ov_index = overlay_store.cellview_index(v, ly)
        if ov_index is not None:
            ov = v.cellview(ov_index)
            for key in ("shape", "text"):
                p = pya.ObjectInstPath()
                p.cv_index, p.top = ov_index, ov.cell.cell_index()
                p.layer, p.shape = overlay_store.find_layer(ly, overlays.ROOM), room[key]
                sel.append(p)
        insts = importer.instances_by_name(cell)
        members = rooms.members(sc, path)
        if "rtl" in sc["instances"].get(path, {}):
            members.append(path)
        for n in members:
            if n in insts:
                p = pya.ObjectInstPath()
                p.cv_index, p.top = cv.index(), cell.cell_index()
                p.append_path(pya.InstElement(insts[n]))
                sel.append(p)
        for name, sh in rooms.wires(ly, cell, sc, table, path):
            if sh.dbbox().inside(room["box"]):
                sel.append(shape_path(ly.find_layer(*table.layer(name)), sh))
        v.object_selection = sel
        # the nets joined across the room's edge now: Reconnect room joins these again after a move
        self._room_joined[(id(ly), cell.cell_index(), path)] = rooms.joined_across(ly, cell, sc, table, path)
        self.mw.message("SDL: room %s selected (%d objects)" % (path, len(sel)), 5000)
        return len(sel)

    def copy_room(self, src=None, targets=None, mirror=None):
        """Repeat a room's placement and wires onto other rooms of its block (sdl.rooms.copy), one undo step, then
        check. Asks for what isn't given: the source (else the room the selection is in), the targets (one, or all
        of the block's), whether to mirror."""
        v, cv = self._view()
        if v is None:
            return None
        ly, cell = cv.layout(), cv.cell
        ln = self.session.link(ly, self._path(cv), cell)
        have = rooms.read(ly, cell)
        if ln is None or not have:
            self.mw.message("SDL: this cell has no rooms (import a hierarchical schematic)", 5000)
            return None
        src = src or self._room_of_selection(v, cv) or self._ask_room(have, "Copy room: from")
        if not src or src not in have:
            return None
        if "rtl" in ln["sidecar"]["instances"].get(src, {}):
            self.mw.message("Use Place RTL pins to edit this room's edge pins.", 5000)
            return None
        specs = ln["sidecar"]["instances"]
        same = sorted(p for p, r in have.items()
                      if r["block"] == have[src]["block"] and p != src and "rtl" not in specs.get(p, {}))
        if not same:
            self.mw.message("SDL: no other room of block %s" % have[src]["block"], 5000)
            return None
        if targets is None:
            every = "all rooms of %s (%d)" % (have[src]["block"], len(same))
            pick = pya.InputDialog.ask_item("Copy room %s" % src, "Onto:", [every] + same, 0)
            if not pick:
                return None
            targets = same if pick == every else [pick]
        if mirror is None:
            how = pya.InputDialog.ask_item("Copy room %s" % src, "Orientation:", ["as is", "mirrored left to right"], 0)
            if not how:
                return None
            mirror = how.startswith("mirrored")
        from klayout_tools import pdk as pdk_rules
        table = pdk_rules.get(ln["pdk"])
        reports = {}
        v.transaction("Copy room %s" % src)
        try:
            with working("Copying room %s" % src):
                for t in targets:
                    reports[t] = rooms.copy(ly, cell, ln["sidecar"], table, src, t, mirror=mirror)
        finally:
            v.commit()
        res = self.check(show_browser=False)
        notes = ["%s: %d devices, %d wires" % (t, len(r["placed"]), r["wires"]) for t, r in reports.items()]
        bad = ["%s overlaps %s" % o for r in reports.values() for o in r["overlaps"][:2]]
        bad += ["%s has no %s" % (t, m) for t, r in reports.items() for m in r["missing"][:2]]
        self.mw.message("SDL: room %s copied (%s)%s" % (src, "; ".join(notes), "; " + "; ".join(bad) if bad else ""),
                        10000)
        return reports, res

    def reconnect_room(self, path=None):
        """After a room was moved with Select room and KLayout's Move: route the nets that cross its edge again and
        remove the wires left hanging (``rooms.reconnect``), one undo step, then check. Only the nets that were
        joined across the edge when the room was selected; without a Select room first, every flight line across
        it."""
        v, cv = self._view()
        if v is None:
            return None
        ly, cell = cv.layout(), cv.cell
        ln = self.session.link(ly, self._path(cv), cell)
        have = rooms.read(ly, cell)
        if ln is None or not have:
            self.mw.message("SDL: this cell has no rooms (import a hierarchical schematic)", 5000)
            return None
        path = path or self._room_of_selection(v, cv) or self._ask_room(have, "Reconnect room")
        if not path or path not in have:
            return None
        from klayout_tools import pdk as pdk_rules
        table = pdk_rules.get(ln["pdk"])
        nets = self._room_joined.get((id(ly), cell.cell_index(), path))
        try:
            rules = extensions.get("net_rules")(ln["sidecar"], ln.get("layout") or self._path(cv))
        except ValueError as e:                 # a constraint file with mistakes
            self._error("Reconnect room", str(e))
            return None
        v.transaction("Reconnect room %s" % path)
        try:
            with working("Reconnecting room %s" % path):
                width = extensions.get("route_width")()
                rep = rooms.reconnect(ly, cell, ln["sidecar"], table, path, width=width, nets=nets, rules=rules)
        finally:
            v.commit()
        res = self.check(show_browser=False)
        if not rep["nets"]:
            text = "no net crossing its edge is open"
        else:
            text = "%d routes on %s, %d loose wires removed" % (rep["routes"], ", ".join(rep["nets"]), rep["removed"])
            if rep["failed"]:
                text += "; not routed: " + "; ".join("%s (%s)" % f for f in rep["failed"][:3])
        self.mw.message("SDL: room %s reconnected: %s" % (path, text), 10000)
        return rep, res

    def make_block(self, path=None):
        """Room ``path`` (else the one the selection is in, else asked for) made into a block cell, and every room
        of its block with the same parameters replaced by an instance of it (``Session.make_block``), one undo
        step, then the check."""
        v, cv = self._view()
        if v is None:
            return None
        have = rooms.read(cv.layout(), cv.cell)
        path = path or self._room_of_selection(v, cv) or self._ask_room(have, "Make block from room")
        if not path or path not in have:
            return None
        v.transaction("Make block from room %s" % path)
        try:
            rep = self.session.make_block(cv.layout(), cv.cell, path, self._path(cv))
        except (ValueError, KeyError) as e:
            self._error("Make block from room", e)
            return None
        finally:
            v.commit()
        self.check(show_browser=False)
        kept = "; kept as rooms: " + "; ".join("%s (%s)" % kv for kv in sorted(rep["kept"].items())) \
            if rep["kept"] else ""
        self.mw.message("SDL: cell %s made; placed for %s%s" % (rep["cell"], ", ".join(rep["replaced"]), kept), 10000)
        return rep

    PLACE_MODES = {"Place by connectivity": "connectivity", "Use schematic positions": "schematic",
                   "Park in rows": "park"}

    def place_again(self, path=None, mode=None):
        """Place the selected linked instances (or the room the selection is in, or one asked for) again, one
        undo step (``Session.place_again``)."""
        v, cv, ln = self._array_link()
        if ln is None:
            return None
        layout, top = cv.layout(), cv.cell
        names = [] if path else self.selected_names(v, cv)
        if not names and path is None:
            path = self._room_of_selection(v, cv) or self._ask_room(rooms.read(layout, top), "Place again")
            if path is None:
                return None
        if mode is None:
            choice = pya.InputDialog.ask_item("Place again", "Placement", list(self.PLACE_MODES), 0)
            if not choice:
                return None
            mode = self.PLACE_MODES[choice]
        v.transaction("Place again")
        try:
            with working("Placing again"):
                rep = self.session.place_again(layout, top, names, room=path if not names else None, mode=mode,
                                               path=self._path(cv))
        except (ValueError, LookupError, RuntimeError) as exc:
            self._error("Place again", exc)
            return None
        finally:
            v.commit()
        self.check(show_browser=False)
        notes = []
        if rep["overflow"]:
            notes.append("larger than room %s (Rooms > Fit room to devices)" % path)
        if rep["below"]:
            notes.append("placed below the cell: no room where the selection was")
        if rep["unplaced"]:
            notes.append("left in place (no symbol position): " + ", ".join(rep["unplaced"]))
        notes.extend("shared well and taps kept for regeneration: %s" % error
                     for _, error in rep["well_groups_refused"])
        self.mw.message("Placed %d instances again%s. Wires were not moved: see the check."
                        % (len(rep["moved"]), "; " + "; ".join(notes) if notes else ""), 10000)
        return rep

    def device_setup(self, exec_dialog=True):
        """The Device setup dialog (``device_setup.Setup``): groups of devices placed side by side (the
        constraint file's match groups and symmetric pairs), and the cell a power FET or a decap is drawn as
        (SCH-2, GEN-3). OK
        writes the file and, when a kind changed, updates the layout (one undo step). ``exec_dialog=False``
        builds it and leaves it to the caller (``self.setup_widgets``)."""
        from . import constraints as cons
        from . import device_setup as ds
        from .importer import base_name
        v, cv, ln = self._array_link()
        if ln is None:
            return None
        layout, top = cv.layout(), cv.cell
        try:
            setup = ds.Setup(self.session, layout, top, self._path(cv))
        except (ValueError, LookupError, OSError) as exc:
            self._error("Device setup", exc)
            return None
        dialog = pya.QDialog(self.mw)
        dialog.setWindowTitle("Device setup · %s" % top.name)
        dialog.resize(1220, 460)
        column = pya.QVBoxLayout(dialog)
        tabs = pya.QTabWidget(dialog)
        column.addWidget(tabs)

        # -- groups: one row per match group or symmetry entry
        page = pya.QWidget(tabs)
        lay = pya.QVBoxLayout(page)
        note = pya.QLabel("Devices of a group are placed side by side in one row (import, Place again) and "
                          "checked as matched. Write a match group's devices as XM1, XM2; symmetric pairs as "
                          "XM1=XM2, XM3=XM4. Saved to %s." % os.path.basename(setup.file), page)
        note.setWordWrap(True)
        lay.addWidget(note)
        table = pya.QTableWidget(page)
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["Type", "Name", "Style / axis", "Devices"])
        table.horizontalHeader.setStretchLastSection(True)
        lay.addWidget(table)
        types = {"match": "Matched group", "symmetry": "Symmetric pairs"}

        def styles(combo, kind, current=None):
            combo.clear()
            choices = list(cons.STYLES if kind == "match" else cons.AXES)
            combo.addItems(choices)
            combo.setCurrentIndex(choices.index(current) if current in choices else
                                  (choices.index("adjacent") if kind == "match" else 0))

        def add_row(g):
            r = table.rowCount
            table.insertRow(r)
            kind = pya.QComboBox(table)
            kind.addItems(list(types.values()))
            kind.setCurrentIndex(list(types).index(g["type"]))
            style = pya.QComboBox(table)
            styles(style, g["type"], g.get("style") or g.get("axis"))
            kind.currentIndexChanged = lambda i, style=style: styles(style, list(types)[i])
            table.setCellWidget(r, 0, kind)
            table.setItem(r, 1, pya.QTableWidgetItem(g.get("name", "")))
            table.setCellWidget(r, 2, style)
            table.setItem(r, 3, pya.QTableWidgetItem(g["devices"]))

        entries = []          # the rows' file entries (notes, ratios, self) kept through the edit

        def fill():
            table.setRowCount(0)
            entries.clear()
            for g in setup.groups:
                entries.append(g.get("_entry"))
                add_row(g)

        def read():
            groups = []
            for r in range(table.rowCount):
                kind = list(types)[table.cellWidget(r, 0).currentIndex]
                name, devices = table.item(r, 1), table.item(r, 3)
                g = {"type": kind, "name": name.text if name else "", "devices": devices.text if devices else ""}
                g["style" if kind == "match" else "axis"] = table.cellWidget(r, 2).currentText
                if r < len(entries) and entries[r] is not None:
                    g["_entry"] = entries[r]
                groups.append(g)
            return [g for g in groups if g["devices"].strip()]

        def from_selection(*_):
            names = list(dict.fromkeys(base_name(n) for n in self.selected_names(v, cv)))
            setup.groups = read()
            try:
                setup.add(names)
            except ValueError as exc:
                self.mw.message("Select two or more linked devices first (%s)." % exc, 5000)
                return
            fill()

        def detect(*_):
            setup.groups = read()
            added = setup.detect()
            fill()
            self.mw.message("Detected %d new group(s)." % added, 5000)

        def remove(*_):
            r = table.currentRow()
            if r >= 0:
                table.removeRow(r)
                if r < len(entries):
                    entries.pop(r)

        bar = pya.QWidget(page)
        row = pya.QHBoxLayout(bar)
        def show_row(*_):
            r = table.currentRow()
            if r < 0:
                self.mw.message("Pick a row first", 3000)
                return
            item = table.item(r, 3)
            text = item.text if item else ""
            names = [n for n in ds.re.split(r"[,=;\s]+", text) if n]
            self._show_devices(v, cv, names)

        for label, callback in (("Show in layout", show_row), ("Add from selection", from_selection),
                                ("Detect", detect),
                                ("Add empty row", lambda *_: (entries.append(None), add_row(
                                    {"type": "match", "name": "", "devices": ""}))),
                                ("Remove", remove)):
            button = pya.QPushButton(label, bar)
            button.clicked = lambda *_, callback=callback: callback()
            row.addWidget(button)
        lay.addWidget(bar)
        tabs.addTab(page, "Pairs and groups")
        fill()

        # -- device kinds: the power FETs and decaps, and the cell each is drawn as
        kpage = pya.QWidget(tabs)
        klay = pya.QVBoxLayout(kpage)
        kinds_table = pya.QTableWidget(kpage)
        kinds_table.setColumnCount(8)
        kinds_table.setHorizontalHeaderLabels(["Device", "Model, W × L (µm), m", "Drawn as", "Finger (µm)", "Rows",
                                               "Grid (µm)", "W : H", "Draws"])
        for col, tip in ((3, "Length of one finger; empty: the schematic's W / nf, for a decap about 10 µm"),
                         (4, "Rows of fingers (of units, for a MIM decap) on top of each other; empty for a decap: "
                             "as many as bring it closest to W : H"),
                         (5, "Finger cell: width of the met3/met4 stripes over the fingers; 0: none"),
                         (6, "Decap: the block's width over its height, when Rows is empty; 1: square")):
            kinds_table.horizontalHeaderItem(col).setToolTip(tip)
        kinds_table.horizontalHeader.setStretchLastSection(True)
        klay.addWidget(kinds_table)
        combos = {}
        filling = [False]           # the table is being filled: its itemChanged is not the user's

        def put(r, col, text):
            filling[0] = True
            try:
                kinds_table.setItem(r, col, pya.QTableWidgetItem(text))
            finally:
                filling[0] = False

        def put_shape(r, name, kind):
            """The shape columns from ``setup.shapes``; empty for what the kind doesn't have."""
            s = setup.shape(name, kind) or {}
            wf = "%g" % s["w_finger"] if s.get("w_finger") else ""
            texts = {"finger": (wf, "%d" % (s.get("rows") or 1), "%g" % (s.get("grid_w") or 0), ""),
                     "decap": (wf, "%d" % s["rows"] if s.get("rows") else "", "", "%g" % (s.get("aspect") or 1))}
            for col, text in zip((3, 4, 5, 6), texts.get(kind, ("", "", "", ""))):
                put(r, col, text)

        def read_shape(r, name, kind):
            """The shape columns into ``setup.shapes``. ValueError for what is not a number."""
            cells = [kinds_table.item(r, col) for col in (3, 4, 5, 6)]
            wf, rows, grid, aspect = [c.text.strip() if c else "" for c in cells]
            if kind == "decap":
                try:
                    shape = {"w_finger": float(wf) if wf else None, "rows": int(rows or 0),
                             "aspect": float(aspect or 1)}
                except ValueError:
                    raise ValueError("finger length, rows and W : H are numbers (rows a whole one)") from None
                if shape["rows"] < 0 or shape["aspect"] <= 0 or (wf and shape["w_finger"] <= 0):
                    raise ValueError("finger length and W : H are above 0, rows 0 or more")
                setup.shapes[name] = shape
                return
            try:
                shape = {"w_finger": float(wf) if wf else None, "rows": int(rows or 1), "grid_w": float(grid or 0)}
            except ValueError:
                raise ValueError("finger length, rows and grid are numbers (rows a whole one)") from None
            if shape["rows"] < 1 or shape["grid_w"] < 0 or (shape["w_finger"] is not None and shape["w_finger"] <= 0):
                raise ValueError("finger length and rows are above 0, the grid 0 or more")
            setup.shapes[name] = shape

        def show(r, name, kind):
            try:
                if kind in ("finger", "decap"):
                    read_shape(r, name, kind)
                p = setup.preview(name, kind)
                text = "%s, W %g µm" % (kind, p["W"])
                if kind == "decap":
                    text = "decap, " + p["text"]
                if kind == "finger":
                    text = "finger, %.1f × %.1f µm, %d fingers of %.4g µm, W %g µm" % (
                        tuple(p["bbox_um"]) + (p["nf"], p["w_finger"], p["W"]))
                copies = setup.copies(name) if kind == "standard" else 0
                if copies:
                    text += ", %d separate cells (%s: one cell)" % (copies, setup.suggested_kind(name))
                if kind == "waffle":
                    text += ", %d × %d cells" % (p["nx"], p["ny"])
                for _, want, got, err in setup.width_warnings({name: kind}):
                    text += "  ⚠ schematic W %g µm (%+.2f%%): KLayout LVS will not match" % (want, 100 * err)
            except ValueError as exc:
                text = "cannot: %s" % exc
            put(r, 7, text)
            kinds_table.item(r, 7).setToolTip(text)        # longer than the column, at times

        def chosen(r, dev, i):
            put_shape(r, dev["name"], dev["allowed"][i])
            show(r, dev["name"], dev["allowed"][i])

        for r, dev in enumerate(setup.rows):
            kinds_table.insertRow(r)
            kinds_table.setItem(r, 0, pya.QTableWidgetItem(dev["name"]))
            kinds_table.setItem(r, 1, pya.QTableWidgetItem("%s, %g × %g, %d" % (dev["model"], dev["W"],
                                                                              dev["L"] or 0, dev["m"])))
            combo = pya.QComboBox(kinds_table)
            combo.addItems(dev["allowed"])
            combo.setCurrentIndex(dev["allowed"].index(setup.kinds[dev["name"]]))
            combo.currentIndexChanged = lambda i, r=r, dev=dev: chosen(r, dev, i)
            kinds_table.setCellWidget(r, 2, combo)
            combos[dev["name"]] = combo
            chosen(r, dev, combo.currentIndex)

        def edited(item):
            if not filling[0] and item.column() in (3, 4, 5, 6):
                dev = setup.rows[item.row()]
                if combos[dev["name"]].currentText in ("finger", "decap"):
                    show(item.row(), dev["name"], combos[dev["name"]].currentText)

        def suggest(*_):
            r = kinds_table.currentRow()
            kind = setup.suggested_kind(setup.rows[r]["name"]) if r >= 0 else None
            if kind is None:
                self.mw.message("Pick a device that can be drawn as a finger cell or a decap first", 5000)
                return
            dev = setup.rows[r]
            setup.suggest(dev["name"], kind)
            combos[dev["name"]].setCurrentIndex(dev["allowed"].index(kind))
            chosen(r, dev, dev["allowed"].index(kind))

        for col, width in enumerate((110, 250, 90, 85, 50, 75, 50)):        # the rest is the last column's
            kinds_table.setColumnWidth(col, width)
        kinds_table.itemChanged = edited
        if setup.rows:
            button = pya.QPushButton("Suggest a shape", kpage)
            button.setToolTip("Draw the row's device as one finger cell, or one decap, about as wide as it is high")
            button.clicked = suggest
            klay.addWidget(button)
        if not setup.rows:
            klay.addWidget(pya.QLabel("No device of this schematic has another cell to choose on %s."
                                      % setup.pdk, kpage))
        tabs.addTab(kpage, "Device types")

        def accept(*_):
            setup.groups = read()
            for r, dev in enumerate(setup.rows):
                name = dev["name"]
                setup.kinds[name] = combos[name].currentText
                if setup.kinds[name] in ("finger", "decap"):
                    try:
                        read_shape(r, name, setup.kinds[name])
                    except ValueError as exc:
                        self._error("Device setup", "%s: %s" % (name, exc))
                        return None
            changed = setup.changed_kinds()
            for name, kind in changed.items():
                try:
                    setup.preview(name, kind)
                except ValueError as exc:
                    self._error("Device setup", "%s: %s" % (name, exc))
                    return None
            widths = setup.width_warnings(changed)
            if widths and not getattr(self, "setup_confirm_widths", False):
                lines = "\n".join("%s: schematic %g µm, drawn %g µm (%+.2f%%)" % (n, a, b, 100 * e)
                                   for n, a, b, e in widths)
                answer = pya.MessageBox.warning(
                    "Device setup", "These devices draw another width than the schematic says:\n%s\n\nKLayout's "
                    "LVS compares MOS width exactly and will report a mismatch until the schematic gives the drawn "
                    "width (netgen accepts it). Apply anyway?" % lines, pya.MessageBox.Yes + pya.MessageBox.No)
                if answer != pya.MessageBox.Yes:
                    return None
            v.transaction("Device setup")
            try:
                with working("Applying the device setup"):
                    out = setup.apply()
            except (ValueError, LookupError, RuntimeError) as exc:
                self._error("Device setup", exc)
                return None
            finally:
                v.commit()
            if out["update"] is not None:
                self.check(show_browser=False)
            parts = []
            if out["file"]:
                parts.append("%d group(s) in %s" % (out["groups"], os.path.basename(out["file"])))
            if changed:
                parts.append("redrawn: " + ", ".join("%s as %s" % kv for kv in sorted(changed.items())))
            self.mw.message("Device setup: %s. Place again to use the groups." % ("; ".join(parts) or "no change"),
                            10000)
            dialog.accept()
            return out

        buttons = pya.QWidget(dialog)
        brow = pya.QHBoxLayout(buttons)
        brow.addStretch(1)
        for label, callback in (("Cancel", dialog.reject), ("OK", accept)):
            button = pya.QPushButton(label, buttons)
            button.clicked = lambda *_, callback=callback: callback()
            brow.addWidget(button)
        column.addWidget(buttons)
        self.setup_widgets = dict(dialog=dialog, setup=setup, groups=table, kinds=kinds_table, combos=combos,
                                  suggest=suggest, from_selection=from_selection, detect=detect, remove=remove,
                                  accept=accept, read=read)
        if not exec_dialog:
            return dialog
        dialog.exec_()
        return dialog

    def decap_fill(self, exec_dialog=True):
        """The "Fill area with decaps…" dialog (``fill_ui``, GEN-3)."""
        from . import fill_ui
        return fill_ui.decap_fill(self, exec_dialog)

    def fit_rooms(self, path=None):
        """The room of the selection (or ``path``), else every room, resized to its devices plus the margin:
        one undo step (``rooms.fit``)."""
        v, cv = self._view()
        if v is None:
            return None
        ly, cell = cv.layout(), cv.cell
        ln = self.session.link(ly, self._path(cv), cell)
        if ln is None or not rooms.read(ly, cell):
            self.mw.message("Fit room: this cell has no rooms (import a hierarchical schematic)", 5000)
            return None
        path = path or self._room_of_selection(v, cv)
        v.transaction("Fit room to devices")
        try:
            rep = rooms.fit(ly, cell, ln["sidecar"], [path] if path else None)
        except ValueError as exc:
            self._error("Fit room", exc)
            return None
        finally:
            v.commit()
        self.room_overlay = None              # redraw the outlines
        notes = []
        if rep["empty"]:
            notes.append("no devices placed in " + ", ".join(rep["empty"]))
        if rep["overlaps"]:
            notes.append("now overlapping: " + ", ".join("%s and %s" % ab for ab in rep["overlaps"]))
        self.mw.message("Fitted %s%s" % (", ".join(rep["fitted"]) or "no room",
                                        "; " + "; ".join(notes) if notes else ""), 10000)
        return rep

    def _show_devices(self, view, cv, devices):
        """Select the linked instances of schematic devices ``devices`` (their copies too) and zoom to them."""
        from .importer import base_name, instances_by_name
        want = {d.upper() for d in devices}
        found = [(n, i) for n, i in sorted(instances_by_name(cv.cell).items()) if base_name(n).upper() in want]
        view.clear_object_selection()
        box = pya.DBox()
        for _, inst in found:
            p = pya.ObjectInstPath()
            p.cv_index, p.top = cv.index(), cv.cell.cell_index()
            p.append_path(pya.InstElement.new(inst))
            view.select_object(p)
            box += inst.dbbox()
        if not box.empty():
            view.zoom_box(box.enlarged(box.width() * 0.3 + 1, box.height() * 0.3 + 1))
        self.mw.message("Shown: %s" % (", ".join(n for n, _ in found) or "none of them is placed"), 5000)
        return [n for n, _ in found]

    def make_well_group(self, path=None):
        from . import well_groups

        v, cv, ln = self._array_link()
        if ln is None:
            return None
        data, layout, top = ln["sidecar"], cv.layout(), cv.cell
        names = rooms.members(data, path) if path else self.selected_names(v, cv)
        if not names:
            path = self._room_of_selection(v, cv) or self._ask_room(rooms.read(layout, top), "Shared well and taps")
            if path is None:
                self.mw.message("Select linked MOS devices or a room for shared well and taps.", 5000)
                return None
            names = rooms.members(data, path)
        v.transaction("Generate shared well and taps")
        try:
            group = well_groups.make(layout, top, data, pdk_rules.get(ln["pdk"]), names)
        except (ValueError, RuntimeError) as exc:
            self._error("Shared well and taps", exc)
            return None
        finally:
            v.commit()
        self.check(show_browser=False)
        self.mw.message(f"Shared body tap generated for {len(names)} MOS devices.", 5000)
        return group

    # -- abutment (schematic.abut, PLC-3) -----------------------------------------------------------------------
    def abut(self, names=None):
        """The second selected transistor (or of ``names``) moved to share an end strip with the first: one undo
        step, then the check. Says why when they can't."""
        return self._abut_action(names, chain=False)

    def chain(self, names=None):
        """The selected transistors (or ``names``) lined up in one row that shares the most diffusion (an Euler
        trail over their source and drain nets), the first staying where it is: one undo step, then the check."""
        return self._abut_action(names, chain=True)

    def _abut_action(self, names, chain):
        from . import abut
        v, cv, ln = self._array_link()
        if v is None:
            return None
        names = names or self.selected_names(v, cv)
        title = "Chain transistors" if chain else "Abut transistors"
        if len(names) < 2 or (not chain and len(names) != 2):
            self.mw.message("SDL: select %s linked transistors" % ("two or more" if chain else "two"), 5000)
            return None
        from klayout_tools import pdk as pdk_rules
        ly, cell, table = cv.layout(), cv.cell, pdk_rules.get(ln["pdk"])
        rep = None
        v.transaction(title)
        try:
            if chain:
                rep = abut.chain(ly, cell, ln["sidecar"], table, names)
            else:
                rep = abut.abut(ly, cell, ln["sidecar"], table, names[0], names[1])
        except (abut.AbutError, KeyError) as e:
            self._error(title, e)
        finally:
            v.commit()
        if rep is None:
            return None
        self.check(show_browser=False)
        if chain:
            text = "%d abutted, %d breaks" % (len(rep["abutted"]), rep["breaks"])
            if rep["failed"]:
                text += "; not abutted: " + "; ".join("%s-%s (%s)" % f for f in rep["failed"][:3])
        else:
            text = "%s on %s%s" % (names[1], rep["net"], ", swapped " + ", ".join(rep["swapped"]) if rep["swapped"] else "")
        self.mw.message("SDL: %s: %s" % (title.lower(), text), 10000)
        return rep

    def fold(self, names=None, limit=None):
        """The selected transistors (or ``names``; with none selected, every linked one of the cell) drawn with the
        fingers that make each at most ``limit`` um high (asked when None): one undo step, then the check."""
        from . import fold
        v, cv, ln = self._array_link()
        if v is None:
            return None
        title = "Fold transistors to a height"
        names = names or self.selected_names(v, cv) or None
        devices, skipped = fold.foldable(cv.cell, ln["sidecar"], names)
        if not devices:
            self.mw.message("SDL: select linked transistors (none in %s)" % ("the selection" if names else "this cell"),
                            5000)
            return None
        if limit is None:
            now = sorted(fold.height(inst) for inst in devices.values())
            limit = pya.InputDialog.ask_double(
                title, "%d transistor%s, now %s um high with their guard rings.\nMaximum height, um:" % (
                    len(now), "s" if len(now) > 1 else "",
                    "%.2f" % now[0] if now[-1] - now[0] < 0.005 else "%.2f to %.2f" % (now[0], now[-1])),
                round(now[len(now) // 2] + 0.005, 2), 2)
            if limit is None:
                return None
        rep = None
        v.transaction(title)
        try:
            rep = fold.fold(cv.layout(), cv.cell, ln["sidecar"], pdk_rules.get(ln["pdk"]), names, limit)
        except (ValueError, RuntimeError) as e:
            self._error(title, e)
        finally:
            v.commit()
        if rep is None:
            return None
        self.check(show_browser=False)
        parts = ["%d folded" % len(rep["folded"]), "%d fit as they are" % len(rep["kept"])]
        if rep["too_tall"]:
            parts.append("too high at any number of fingers: " + ", ".join(
                "%s (%.2f um)" % kv for kv in sorted(rep["too_tall"].items())[:3]))
        if rep["skipped"]:
            parts.append("left out: " + ", ".join("%s (%s)" % kv for kv in sorted(rep["skipped"].items())[:3]))
        if rep["overlaps"]:
            parts.append("now overlapping, use Place again: " + ", ".join("%s-%s" % o for o in rep["overlaps"][:3]))
        elif rep["folded"] and _has_wires(cv):
            parts.append(RECONNECT)
        self.mw.message("SDL: " + "; ".join(parts), 10000)
        return rep

    # -- standard cells in rows (schematic.stdcells, SCH-4) -------------------------------------------------------
    def place_in_row(self, names=None, rows=None):
        """The selected standard cells (or ``names``; with none selected, every linked standard cell of the cell)
        lined up in ``rows`` rows (asked when None) on their library's site grid, with taps and end caps: one undo
        step, then the check."""
        from . import importer, stdcells
        v, cv, ln = self._array_link()
        if v is None:
            return None
        title = "Place standard cells in rows"
        specs = ln["sidecar"]["instances"]
        names = names or self.selected_names(v, cv) or sorted(
            n for n, spec in specs.items() if spec.get("kind") == stdcells.KIND)
        names = [n for n in names if specs.get(n, {}).get("kind") == stdcells.KIND]
        if not names:
            self.mw.message("SDL: select linked standard cells (none in this cell)", 5000)
            return None
        if rows is None:
            choices = ["About square"] + ["%d row%s" % (k, "s" if k > 1 else "") for k in range(1, min(len(names), 8) + 1)]
            pick = pya.InputDialog.ask_item(title, "%d cells in:" % len(names), choices, 0)
            if pick is None:
                return None
            rows = None if pick == choices[0] else int(pick.split()[0])
        have = importer.instances_by_name(cv.cell)
        rep = None
        v.transaction(title)
        try:
            rep = stdcells.place_in_row(cv.layout(), cv.cell, [have[n] for n in names if n in have], ln["pdk"], rows)
        except (ValueError, RuntimeError) as e:
            self._error(title, e)
        finally:
            v.commit()
        if rep is None:
            return None
        self.check(show_browser=False)
        self.mw.message("SDL: %d cells in %d rows, %d taps, %d end caps" % (
            len(names), rep["rows"], rep["taps"], rep["endcaps"]), 10000)
        return rep

    # -- matched arrays (matching.arrays) --------------------------------------------------------------------
    def selected_names(self, view, cv):
        """Linked instance names of the selected top-level instances."""
        from . import importer
        out = []
        for sel in view.each_object_selected():
            if not sel.is_cell_inst() or sel.cv_index != cv.index():
                continue
            inst = sel.path_nth(0).inst() if sel.path_length() > 0 else sel.inst()
            name = importer.instance_name(inst)
            if name and name not in out:
                out.append(name)
        return out

    def _array_link(self):
        v, cv = self._view()
        if v is None:
            return None, None, None
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            self.mw.message("SDL: this cell has no schematic link (Import schematic first)", 5000)
            return None, None, None
        return v, cv, ln

    def _make_arrays(self, v, cv, groups, title):
        """Make each of ``groups`` ([[device, ...]]) an array, one undo step; then the check. Returns the names."""
        made = []
        v.transaction(title)
        try:
            for names in groups:
                made.append(self.session.make_array(cv.layout(), cv.cell, names, self._path(cv))[0])
        except ValueError as e:
            self._error(title, e)
        finally:
            v.commit()
        if made:
            from . import importer
            have = importer.instances_by_name(cv.cell)
            sel = []
            for name in made:
                p = pya.ObjectInstPath()
                p.cv_index, p.top = cv.index(), cv.cell.cell_index()
                p.append_path(pya.InstElement(have[name]))
                sel.append(p)
            v.object_selection = sel
            self.check(show_browser=False)
        return made

    @staticmethod
    def _describe(proposal):
        pins = ", ".join("%s %s" % kv for kv in proposal["terminals"].items())
        drawn = ""              # a resistor string's note has its pattern and unit size already
        if "unit_params" in proposal["params"]:
            drawn = ", pattern %s, %s" % (proposal["grid"], proposal["params"]["unit_params"])
        return "%s\n  %s%s\n  pins: %s" % (proposal["name"], proposal["note"], drawn, pins)

    def make_array(self, names=None, ask=True):
        """The selected transistors (or ``names``) replaced by one matched CC_ARRAY, or the selected resistors by one
        RES_STRING, after showing what it will be."""
        from . import extensions
        arrays = extensions.get("arrays")
        v, cv, ln = self._array_link()
        if v is None:
            return None
        names = names or self.selected_names(v, cv)
        if len(names) < 2:
            self.mw.message("Matched array: select two or more transistors or resistors (Shift+click), or use "
                            "Make matched arrays from constraints", 8000)
            return None
        try:
            proposal = arrays.propose(ln["sidecar"], names, cv.layout(), cv.cell)
        except ValueError as e:
            self._error("Make matched array", e)
            return None
        if ask and pya.MessageBox.question(
                "Make matched array",
                "Replace these devices by one routed block?\n\n%s\n\nThe devices stay in the "
                "schematic link; Split matched array puts them back. Edit the block with Q (pattern, gaps, "
                "dummies)." % self._describe(proposal), pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes:
            return None
        made = self._make_arrays(v, cv, [names], "Make matched array")
        return made[0] if made else None

    def arrays_from_constraints(self, ask=True):
        """An array for every common-centroid group of the schematic's constraint file not made yet."""
        from . import extensions
        arrays = extensions.get("arrays")
        from . import constraints
        v, cv, ln = self._array_link()
        if v is None:
            return None
        path = constraints.for_layout(ln["sidecar"], ln.get("layout") or self._path(cv))
        if not path:
            self._error("Make matched arrays", "The schematic has no constraint file (<design>.constraints.yaml "
                        "next to it). Write one with: python3 -m klayout_tools.schematic.constraints detect "
                        "<schematic> --write")
            return None
        try:
            cons = constraints.load(path)
        except constraints.ConstraintError as e:
            self._error("Make matched arrays", "\n".join(e.problems))
            return None
        specs = ln["sidecar"]["instances"]
        taken = arrays.owners(arrays.placed(cv.cell, ln["sidecar"]), specs)
        ok, skipped = [], []
        for group in cons.match:
            if group.get("style") != "common_centroid":
                continue
            names = [next((n for n in specs if n.upper() == d.upper()), d) for d in group["devices"]]
            if any(c in taken for n in names for c in arrays.copies(specs, arrays.base(n)) or [n]):
                continue
            try:
                ok.append((group, names, arrays.propose(ln["sidecar"], names, cv.layout(), cv.cell)))
            except ValueError as e:
                skipped.append("%s: %s" % (group.get("name", "+".join(names)), e))
        if not ok:
            self._error("Make matched arrays", "No common-centroid group to make.%s" % (
                "\n\n" + "\n".join(skipped) if skipped else ""))
            return None
        text = "\n\n".join(self._describe(p) for _, _, p in ok)
        if skipped:
            text += "\n\nNot made:\n" + "\n".join(skipped)
        if ask and pya.MessageBox.question("Make matched arrays", "Make these arrays from %s?\n\n%s" % (
                os.path.basename(path), text), pya.MessageBox.Yes | pya.MessageBox.No) != pya.MessageBox.Yes:
            return None
        return self._make_arrays(v, cv, [names for _, names, _ in ok], "Make matched arrays")

    def split_array(self, name=None):
        """The selected matched array (else the one asked for) back as its devices."""
        from . import extensions
        arrays = extensions.get("arrays")
        v, cv, ln = self._array_link()
        if v is None:
            return None
        have = sorted(arrays.placed(cv.cell, ln["sidecar"]))
        if name is None:
            name = next((n for n in self.selected_names(v, cv) if n in have), None)
        if name is None:
            if not have:
                self.mw.message("Matched array: this cell has none", 5000)
                return None
            name = have[0] if len(have) == 1 else pya.InputDialog.ask_item("Split matched array", "Array:", have, 0)
        if not name:
            return None
        v.transaction("Split matched array")
        try:
            members = self.session.split_array(cv.layout(), cv.cell, name, self._path(cv))
        except ValueError as e:
            self._error("Split matched array", e)
            return None
        finally:
            v.commit()
        self.check(show_browser=False)
        self.mw.message("Matched array %s split into %s" % (name, ", ".join(members)), 8000)
        return members

    def xprobe(self):
        """The selected device, or the net of the selected wire, shown in xschem (``schematic.xprobe``, SCH-1)."""
        from . import extensions
        route_nets = extensions.get("route_nets")
        from . import importer, xprobe
        v, cv = self._view()
        if v is None:
            return None
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            self.mw.message("SDL: this cell has no schematic link (Import schematic first)", 5000)
            return None
        what, found = None, False
        try:
            for sel in v.each_object_selected():
                if sel.cv_index != cv.index():
                    continue
                if sel.is_cell_inst():
                    inst = sel.path_nth(0).inst() if sel.path_length() > 0 else sel.inst()
                    name = importer.instance_name(inst)
                    if name:
                        spec = ln["sidecar"]["instances"].get(name, {})
                        names = list(spec.get("devices", {}).values()) or [name]     # a matched array: its devices
                        what = "device " + ", ".join(names)
                        found = xprobe.show_instance(names[0])
                        break
                elif sel.shape is not None and sel.path_length() == 0:
                    table = pdk_rules.get(ln["pdk"])
                    info = cv.layout().get_info(sel.layer)
                    layer = next((n for n, ld in table.layers.items() if ld == (info.layer, info.datatype)), None)
                    if layer is None:
                        continue
                    from .terminals import inside_point
                    at = inside_point(sel.shape.polygon, cv.layout().dbu) if not sel.shape.is_text() \
                        else sel.shape.dtext.position()
                    found_nets = route_nets.nets_at_point(cv.layout(), cv.cell, ln["sidecar"], table, layer, at)
                    if found_nets:
                        what = "net " + ", ".join(found_nets)
                        found = xprobe.show_net(found_nets[0])
                        break
        except xprobe.XschemUnavailable as e:
            self.mw.message("Show in xschem: %s" % e, 10000)
            return None
        self._follow_seen()
        if what is None:
            self.mw.message("Show in xschem: select a device, or a wire on a schematic net", 5000)
        else:
            self.mw.message("Show in xschem: %s %s" % (what, "shown" if found else "not found in the open schematic"),
                            5000)
        return what, found

    def clear(self):
        self._clear_lines()
        self.short_markers = []
        self.mw.message("SDL: flight lines cleared", 2000)

    def locate_open(self, net=None):
        """Outline each separately connected piece of an open net in a colour of its own (``sdl.debug.open_pieces``)
        and zoom to the net; with several open nets, ask which."""
        from . import debug
        v, cv = self._view()
        if v is None:
            return None
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            self.mw.message("SDL: this cell has no schematic link (Import schematic first)", 5000)
            return None
        res = self.check(show_browser=False)
        if net is None:
            choices = sorted(res.opens) if res else []
            if not choices:
                self.mw.message("Locate open: no open nets", 5000)
                return None
            net = choices[0] if len(choices) == 1 else pya.InputDialog.ask_item(
                "Locate open", "Which net?", choices, 0)
            if not net:
                return None
        pieces = debug.open_pieces(cv.layout(), cv.cell, ln["sidecar"], pdk_rules.get(ln["pdk"]), net)
        colours = (0x00c8ff, 0xff7f00, 0x9c27b0, 0x4caf50, 0xe91e63, 0x795548)
        self.short_markers = []
        box = pya.DBox()
        for k, (_, shapes) in enumerate(pieces):
            for _, poly in shapes:
                m = pya.Marker(v)
                m.set(poly)
                m.color = m.frame_color = colours[k % len(colours)]
                m.dither_pattern = 1
                m.line_width = 3
                self.short_markers.append(m)
                box += poly.bbox()
        if not box.empty():
            v.zoom_box(box.enlarged(box.width() * 0.05 + 1, box.height() * 0.05 + 1))
        self.mw.message("Locate open %s: %d pieces (%s)" % (
            net, len(pieces), "; ".join(", ".join(names[:3]) + ("..." if len(names) > 3 else "")
                                        for names, _ in pieces[:4])), 15000)
        return pieces

    def locate_short(self, nets=None):
        """Draw the shortest path through a shorted net's metal from one net's terminal to the other's
        (``sdl.debug.short_path``) and zoom to it; with several shorts, ask which."""
        from . import debug
        v, cv = self._view()
        if v is None:
            return None
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            self.mw.message("SDL: this cell has no schematic link (Import schematic first)", 5000)
            return None
        table = pdk_rules.get(ln["pdk"])
        if nets is None:
            found, _ = debug.shorts(cv.layout(), cv.cell, ln["sidecar"], table)
            if not found:
                self.mw.message("Locate short: no shorts", 5000)
                return None
            choices = [" / ".join(names) for names, _ in found]
            pick = choices[0] if len(choices) == 1 else pya.InputDialog.ask_item(
                "Locate short", "Which short?", choices, 0)
            if not pick:
                return None
            nets = tuple(pick.split(" / ")[:2])
        path = debug.short_path(cv.layout(), cv.cell, ln["sidecar"], table, nets)
        if path is None or not path.path:
            self.mw.message("Locate short: no path found between %s" % " and ".join(nets), 5000)
            return path
        self.short_markers = []
        for _, poly in path.path:
            m = pya.Marker(v)
            m.set(poly)
            m.color = m.frame_color = 0x00c8ff
            m.dither_pattern = 1
            m.line_width = 3
            self.short_markers.append(m)
        v.zoom_box(path.bbox().enlarged(path.bbox().width() * 0.1 + 1, path.bbox().height() * 0.1 + 1))
        self.mw.message("Locate short %s / %s: %d shapes, %.1f um from one net's terminal to the other's; the "
                        "bridge is on this path" % (path.nets[0], path.nets[1], len(path.path), path.length_um),
                        15000)
        return path

    # -- results ----------------------------------------------------------------------------------------
    def _publish(self, view, cv, res, show_browser):
        rdb = pya.ReportDatabase(RDB_NAME)
        chk.to_rdb(res, cv.cell.name, cv.layout().dbu, rdb)
        idx = next((i for i in range(view.num_rdbs()) if view.rdb(i).description == RDB_NAME), None)
        idx = view.replace_rdb(idx, rdb) if idx is not None else view.add_rdb(rdb)
        if show_browser and not res.clean:
            view.show_rdb(idx, cv.index())
        self._draw(view, res)
        note = ""
        if self.session.stale(cv.layout(), self._path(cv), cv.cell):
            note = " - the schematic changed since the last import: Update from schematic"
        self.mw.message("SDL: " + ("clean - " if res.clean else "") + res.summary() + note, 10000)

    def toggle_show(self):
        """Hide the flight lines and markers (the check and Live connectivity go on), or draw the last result."""
        self.show_conn = bool(self.a_show.is_checked())
        v = self.mw.current_view()
        if not self.show_conn:
            self._clear_lines()
            self.short_markers = []
            self.mw.message("SDL: connectivity hidden (Show connectivity to draw it again)", 4000)
        elif v is not None and self.last is not None and v.active_cellview().cell is not None:
            cv = v.active_cellview()
            if self.last_context == (id(v), cv.index(), cv.cell.cell_index()):
                self._draw(v, self.last)
            else:
                self.check(show_browser=False)

    def _clear_lines(self):
        """Take away what the last check drew."""
        self.markers, self.net_labels = [], []
        self.flights = []             # the flight lines: (marker, index in net_labels, ends, the ends' instances)

    def _draw(self, view, res):
        self._clear_lines()
        self.short_markers = []
        if not self.show_conn:
            return
        for net, lines in sorted(res.opens.items()):
            for (p, q), ends in zip(lines, res.pairs[net]):
                m = pya.Marker(view)
                m.set(pya.DEdge(p, q))
                m.color = 0xffd000
                m.line_width = 2
                m.vertex_size = 4
                self.markers.append(m)
                # the net's name at the line's middle, a fixed size on screen (SCH-7)
                label = pya.Marker(view)
                label.color = label.frame_color = 0xb08800
                self.markers.append(label)
                self.flights.append((m, len(self.net_labels), (p, q), tuple(t.instance for t in ends)))
                self.net_labels.append((label, net, pya.DPoint((p.x + q.x) / 2, (p.y + q.y) / 2)))
        self._watch_zoom(view)
        self._size_labels(view)
        if self.carried[0]:
            self.carry(*self.carried)
        for box in res.short_regions:
            m = pya.Marker(view)
            m.set(box)
            m.dither_pattern = 1
            m.frame_color = 0xff4433
            m.line_width = 2
            self.markers.append(m)
        for t in res.floating:
            m = pya.Marker(view)
            m.set(t.box)
            m.color = 0xff00ff
            m.line_width = 2
            self.markers.append(m)
        for _, box, _ in res.rings:          # guard rings tied to no net: dashed magenta outline
            m = pya.Marker(view)
            m.set(box)
            m.color = m.frame_color = 0xff00ff
            m.dither_pattern = 1
            m.line_width = 2
            m.line_style = 2
            self.markers.append(m)
        for _, _, box in res.well_groups:
            m = pya.Marker(view)
            m.set(box)
            m.color = m.frame_color = 0xff9800
            m.dither_pattern = 1
            m.line_width = 2
            m.line_style = 2
            self.markers.append(m)
        for t in res.unavailable:
            m = pya.Marker(view)
            box = pya.DBox(t.at, t.at).enlarged(0.15, 0.15)
            m.set(box)
            m.color = m.frame_color = 0xff9800
            m.line_width = 2
            m.line_style = 2
            m.vertex_size = 6
            self.markers.append(m)

    def lines_end_on(self, boxes):
        """Whether the flight lines drawn still end on the devices ``boxes`` ({name: DBox}): not after an edit that the
        check hasn't seen (an undo with live connectivity off)."""
        return all(boxes[owner].enlarged(0.001, 0.001).contains(at)
                   for _, _, ends, owners in self.flights for at, owner in zip(ends, owners) if owner in boxes)

    def carry(self, names=(), by=None, boxes=None):
        """Draw the flight lines with their ends on the devices ``names`` moved by ``by`` (a DVector, um), as the last
        check found them; without arguments, back where they were. For a move that isn't made yet (RTE-19). ``boxes``
        ({name: DBox}): the devices go without their wires, so a line that ends on a wire outside its box stays."""
        before = self.carried[0]
        self.carried = (frozenset(names), by or pya.DVector(), boxes)
        now, by, _ = self.carried
        for marker, k, ends, owners in self.flights:
            if not any(o in now or o in before for o in owners):
                continue
            p, q = (at + by if owner in now and (boxes is None or boxes[owner].enlarged(0.001, 0.001).contains(at))
                    else at for at, owner in zip(ends, owners))
            marker.set(pya.DEdge(p, q))
            label, net, _ = self.net_labels[k]
            self.net_labels[k] = (label, net, pya.DPoint((p.x + q.x) / 2, (p.y + q.y) / 2))
            self._size_label(*self.net_labels[k])

    LABEL_PX = 12          # flight-line net names: their height on screen

    def _size_labels(self, view=None):
        """Redraw the flight lines' net names at LABEL_PX on screen, whatever the zoom."""
        view = view or self.mw.current_view()
        if view is None or not self.net_labels:
            return
        mag = view.viewport_trans().mag or 1.0
        self.label_size = self.LABEL_PX / mag
        for label in self.net_labels:
            self._size_label(*label)

    def _size_label(self, marker, net, at):
        t = pya.DText(net, pya.DTrans(pya.DVector(at.x, at.y)))
        t.size = self.label_size
        t.halign, t.valign = pya.HAlign.HAlignCenter, pya.VAlign.VAlignBottom
        marker.set(t)

    def _watch_zoom(self, view):
        if not hasattr(self, "_zoom_views"):
            self._zoom_views = set()
        if id(view) not in self._zoom_views:
            self._zoom_views.add(id(view))
            view.on_viewport_changed.add(lambda: self._size_labels(view))

    # -- following xschem's selection (SCH-1) ---------------------------------------------------------
    def toggle_follow(self):
        self.follow = bool(self.a_follow.is_checked())
        self.follow_last = None
        self.follow_markers = []
        if self.follow:
            self.follow_timer.interval = FOLLOW_MS
            self.follow_timer.start()
            self.mw.message("Following xschem's selection (xschem needs the xschem-tools add-on, or "
                            "set xschem_listen_port, in its xschemrc)", 5000)
        else:
            self.follow_timer.stop()

    def _follow_seen(self):
        """Record xschem's selection as seen, so the next poll does not show it back (after Show selection in
        xschem changed it)."""
        from . import xfollow, xprobe
        try:
            self.follow_last = xfollow.poll()
        except xprobe.XschemUnavailable:
            pass

    def _follow_tick(self):
        """One poll: xschem's selection, shown in the layout when it changed. Every 0.3 s while xschem answers,
        every 3 s while it doesn't; nothing for a layout without a schematic link, or while a tool other than
        Select is in use (the selection is shown once Select is back)."""
        from . import xfollow, xprobe
        if not self.follow:
            return None
        v = self.mw.current_view()
        cv = v.active_cellview() if v is not None else None
        if cv is None or cv.cell is None or v.mode_name() != "select":
            return None
        ln = self.session.link(cv.layout(), self._path(cv), cv.cell)
        if ln is None:
            return None
        try:
            sel = xfollow.poll()
        except xprobe.XschemUnavailable:
            self.follow_timer.interval = FOLLOW_IDLE_MS
            return None
        self.follow_timer.interval = FOLLOW_MS
        if sel == self.follow_last:
            return None
        self.follow_last = sel
        if sel.empty:
            self.follow_markers = []
            return None
        return self.show_followed(v, cv, ln, sel)

    def show_followed(self, v, cv, ln, sel):
        """Select and zoom to ``sel``'s devices in the layout, or outline its net: (kind, names)."""
        from . import debug, importer, xfollow
        sc = ln["sidecar"]
        kind, what = xfollow.targets(sel, sc.get("instances") or {}, xfollow.schematic_nets(sc))
        self.follow_markers = []
        if kind == "devices":
            by_name = importer.instances_by_name(cv.cell)
            chosen, box = [], pya.DBox()
            for name in what:
                inst = by_name.get(name)
                if inst is None:
                    continue
                p = pya.ObjectInstPath()
                p.cv_index, p.top = cv.index(), cv.cell.cell_index()
                p.append_path(pya.InstElement(inst))
                chosen.append(p)
                box += inst.dbbox()
            v.object_selection = chosen
            if not box.empty():
                margin = max(box.width(), box.height(), 2.0) * 0.5
                v.zoom_box(box.enlarged(margin, margin))
            self.mw.message("From xschem: %s" % ", ".join(what), 5000)
        elif kind == "net":
            pieces = debug.open_pieces(cv.layout(), cv.cell, sc, pdk_rules.get(ln["pdk"]), what)
            box = pya.DBox()
            for _, shapes in pieces:
                for _, poly in shapes:
                    m = pya.Marker(v)
                    m.set(poly)
                    m.color = m.frame_color = 0xffd000
                    m.dither_pattern = 1
                    m.line_width = 2
                    self.follow_markers.append(m)
                    box += poly.bbox()
            v.object_selection = []
            if not box.empty():
                v.zoom_box(box.enlarged(box.width() * 0.05 + 1, box.height() * 0.05 + 1))
            self.mw.message("From xschem: net %s" % what if pieces else "From xschem: net %s has no metal" % what,
                            5000)
        else:
            self.mw.message("From xschem: %s" % what, 4000)
        return kind, what

    # -- live mode --------------------------------------------------------------------------------------
    def toggle_rooms(self):
        self.show_rooms = bool(self.a_rooms.is_checked())
        if not self.show_rooms:
            self.room_markers = []
            self.room_overlay = None
        self._update_timer()

    def toggle_names(self):
        self.show_names = bool(self.a_names.is_checked())
        if not self.show_names:
            self.name_markers = []
            self.name_overlay = None
        self._update_timer()

    def _draw_names(self, view, cv, link):
        """Each linked instance's schematic name, centred on it, sized to it; redrawn when an instance moves."""
        from . import importer
        insts = importer.instances_by_name(cv.cell) if link else {}
        key = (id(view), cv.index(), cv.cell.cell_index(),
               tuple(sorted((n, str(i.dcplx_trans)) for n, i in insts.items())))
        if key == self.name_overlay:
            return
        self.name_overlay = key
        self.name_markers = []
        for name, inst in sorted(insts.items()):
            box = inst.dbbox()
            if box.empty():
                continue
            size = max(0.2, min(5.0, 0.12 * min(box.width(), box.height()) + 0.1))
            label = pya.Marker(view)
            text = pya.DText(name, pya.DTrans(box.center()), size, -1)
            text.halign, text.valign = 1, 1          # centred
            label.set_text(text)
            label.color = 0x7fd3ff
            label.text_frame_enabled = False
            self.name_markers.append(label)

    def toggle_live(self):
        self.live = bool(self.a_live.is_checked())
        self.prev = self.prev_key = None
        self._update_timer()

    def _update_timer(self):
        if self.live or self.show_rooms or self.show_names:
            self._tick()
            self.timer.start()
        else:
            self.timer.stop()

    def _draw_rooms(self, view, cv, outlines):
        key = (id(view), cv.index(), cv.cell.cell_index(), outlines)
        if key == self.room_overlay:
            return
        self.room_overlay = key
        self.room_markers = []
        for path, block, box, state in outlines:
            color = {"ok": 0xc3818f, "outside": 0xffb06a, "overlap": 0xf3cf72}[state]
            for edge in pya.DPolygon(box).each_edge():
                marker = pya.Marker(view)
                marker.set(edge)
                marker.color = color
                marker.line_width = 1
                marker.vertex_size = 0
                self.room_markers.append(marker)

            name = "%s (%s)" % (path, block)
            if state != "ok":
                name += "  " + state
            label = pya.Marker(view)
            label.set_text(pya.DText(name, pya.DTrans(box.left, box.top + 0.15), 0.35, -1))
            label.color = color
            label.text_frame_enabled = False
            self.room_markers.append(label)

    def _edited(self):
        if self.live:
            self.timer.start()
            self._tick(edited=True)

    def _tick(self, edited=False):
        from klayout_tools.core import busy
        if busy.active():                    # a step is running (its popup is painting): next turn
            return
        v = self.mw.current_view()
        if v is None or v.active_cellview().cell is None:
            self.prev = self.prev_key = None
            self.room_markers = []
            self.room_overlay = None
            self.name_markers = []
            self.name_overlay = None
            return
        if v.is_transacting():
            return
        cv = v.active_cellview()
        ly, cell = cv.layout(), cv.cell
        link = self.session.link(ly, self._path(cv), cell)
        if self.show_rooms:
            outlines = rooms.outlines(ly, cell, link["sidecar"]) if link else []
            self._draw_rooms(v, cv, outlines)
        if self.show_names:
            self._draw_names(v, cv, link)
        if not self.live:
            return
        box = cell.dbbox()
        large = max(box.width(), box.height()) > MAX_LIVE_UM
        paused = link is not None and large and not _small_hierarchy(ly, cell)
        context = (id(v), cv.index(), cell.cell_index()) if paused else None
        if paused and context != self.paused_context:
            self.mw.message("SDL: live connectivity paused for this large layout. Use Check connectivity.", 10000)
        self.paused_context = context
        if link is None or paused:
            if self.prev_key is not None:
                self._clear_lines()
                self.last = None
            self.prev = self.prev_key = None
            return
        key, state = self._live_state(v, cv, link)
        fresh = key != self.prev_key or self.prev is None        # a new cell, view or link: check at once
        changed = state != self.prev
        self.prev_key, self.prev = key, state
        if changed and not fresh and not (edited and self.check_ms <= QUICK_MS):
            # Edited: wait for a quiet tick, so a burst of edits costs one check, not one per tick. Right after an
            # edit that KLayout or a tool told of (``core.edits``) a quick check doesn't wait.
            self.settling = True
        elif changed or fresh or self.settling:
            self.check(show_browser=False, seen=(key, state))

    @staticmethod
    def _live_state(view, cv, link):
        """(what is being watched, what the live check last saw of it)."""
        ly, cell, sidecar = cv.layout(), cv.cell, link["sidecar"]
        # A cheap fingerprint, not a flattened snapshot: this runs every tick, also when nothing changed.
        geometry = dirty.fingerprint(ly, cell)
        # Port label edits can change the checked nets (a huge top cell is fingerprinted without its texts).
        ports = chk.port_terminals(ly, cell, set(sidecar.get("ports", [])), pdk_rules.get(link["pdk"]))
        labels = sorted((p.name, p.layer, p.at.x, p.at.y) for p in ports)
        return (id(view), cv.index(), cell.cell_index(), id(sidecar)), (geometry, labels)


_instance = None


def install():
    global _instance
    if _instance is None and pya.Application.instance().main_window() is not None:
        _instance = SdlUI()
        _instance.install()
    return _instance
