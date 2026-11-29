"""KLayout GUI: Tools > Schematic-driven layout.

* "Import schematic...": the devices of an xschem schematic (the .sch
  itself, netlisted by xschem in batch, or its LVS netlist) placed into
  the current cell as Magic-backed PCells (parked; instances already linked
  are updated), the layout linked to the schematic (``<layout>.sdl.json``).
* "Check connectivity" (Ctrl+Alt+K): opens, shorts and floating terminals
  against the schematic, in the marker browser ("SDL connectivity"); flight
  lines (yellow) join the pieces of each open net, floating terminals boxed.
* "Live connectivity" (checkable): refresh on the first quiet poll after an edit.
* "Update from schematic (ECO)...": the changed schematic re-imported onto the
  placed layout; placement and routing stay, the report says what changed.
* "Save schematic link": writes the link next to the layout file (after a
  first save or a Save As).
* "Clear flight lines".
* "Show room outlines", "Select room", "Copy room...", "Make block from room": rooms of a
  hierarchical schematic (one per block instance, ``sdl.rooms``): select a
  room with its devices and wires; repeat one room's placement and wires
  onto other rooms of its block; turn a room into a block cell placed for
  every room of its block.

The work is done by ``sdl.session``; this module only wires it to the menu,
the view and the marker browser.
"""

import os

import pya
import pdk_rules

from live_verify import dirty

from . import check as chk, rooms
from . import session as sess

MENU = "tools_menu.sdl"
RTL_MENU = MENU + ".rtl_blocks"
RDB_NAME = "SDL connectivity"
TICK_MS = 150
MAX_LIVE_UM = 2000.0          # larger cells also get a hierarchy size check
MAX_LARGE_CELL_OBJECTS = 2000
FILTER = "xschem schematics and netlists (*.sch *.spice *.spc *.sp *.cir *.net);;xschem schematics (*.sch);;" \
         "SPICE netlists (*.spice *.spc *.sp *.cir *.net);;All files (*)"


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


class SdlUI:
    def __init__(self):
        self.app = pya.Application.instance()
        self.mw = self.app.main_window()
        self.session = sess.Session()
        self.markers = []
        self.room_markers = []
        self.room_overlay = None
        self.show_rooms = False
        self.live = False
        self.prev = None
        self.prev_key = None
        self.settling = False         # an edit was seen; check on the next quiet tick
        self.paused_context = None
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = TICK_MS
        self.timer.timeout = self._tick
        self.last = None             # the last sdl.check.Result
        self.last_context = None
        self._actions = []

    # -- menu -------------------------------------------------------------------------------------------
    def install(self):
        from .rtl_ui import RtlUI

        self.rtl = RtlUI(self)
        menu = self.mw.menu()
        if not menu.is_valid(MENU):
            menu.insert_menu("tools_menu.end", "sdl", "Schematic-driven layout")
        items = [("sdl_import", "Import schematic...", None, self.import_netlist),
                 ("sdl_check", "Check connectivity", "Ctrl+Alt+K", self.check),
                 ("sdl_live", "Live connectivity", None, self.toggle_live),
                 ("sdl_eco", "Update from schematic (ECO)...", None, self.update),
                 ("sdl_save", "Save schematic link", None, self.save_link),
                 ("sdl_clear", "Clear flight lines", None, self.clear),
                 ("sdl_room_outlines", "Show room outlines", None, self.toggle_rooms),
                 ("sdl_room_select", "Select room", None, lambda: self.select_room()),
                 ("sdl_room_copy", "Copy room...", None, lambda: self.copy_room()),
                 ("sdl_room_block", "Make block from room", None, lambda: self.make_block())]
        rtl_items = [("sdl_rtl_resize", "Resize RTL room...", self.rtl.resize_room),
                     ("sdl_rtl_settings", "RTL block settings...", self.rtl.configure),
                     ("sdl_rtl_estimate", "Estimate RTL fit and preview PDN...", self.rtl.estimate),
                     ("sdl_rtl_preview_pdn", "Preview generated RTL PDN...", self.rtl.generated_pdn),
                     ("sdl_rtl_suggest", "Suggest RTL size...", self.rtl.suggest),
                     ("sdl_rtl_search", "Find verified RTL size...", self.rtl.search_size),
                     ("sdl_rtl_apply_size", "Apply RTL size suggestion...", self.rtl.apply_suggestion),
                     ("sdl_rtl_pins", "Place RTL pins...", self.rtl.place),
                     ("sdl_rtl_preflight", "Check RTL pins...", self.rtl.pin_preflight),
                     ("sdl_rtl_harden", "Harden RTL block...", self.rtl.harden),
                     ("sdl_rtl_status", "RTL hardening status", lambda path=None: self.rtl.status())]
        self.rtl_commands = {name: cb for name, _, cb in rtl_items}
        items.extend((name, title, None, cb) for name, title, cb in rtl_items)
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
            a.on_triggered = cb
            parent = RTL_MENU if name in self.rtl_commands else MENU
            if parent == RTL_MENU and not menu.is_valid(RTL_MENU):
                menu.insert_menu(MENU + ".end", "rtl_blocks", "RTL blocks")
            menu.insert_item(parent + ".end", name, a)
            self._actions.append(a)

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
        v.transaction("SDL import")
        try:
            rep = self.session.import_netlist(cv.layout(), cv.cell, path, path=self._path(cv),
                                              technology=cv.technology)
        except Exception as e:     # noqa: BLE001 - shown to the user
            self._error("Import failed", e)
            return
        finally:
            v.commit()
        v.zoom_fit()
        note = "" if self._path(cv) else "\n\nThe layout has no file yet: save it, then Save schematic link."
        pya.MessageBox.info("Schematic-driven layout", sess.report_text(rep) + note, pya.MessageBox.Ok)
        self.check(show_browser=False)

    def check(self, show_browser=True):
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
            res = self.session.check(cv.layout(), cv.cell, self._path(cv))
        except Exception as e:     # noqa: BLE001
            self._error("Check failed", e)
            return None
        self.last = res
        self.last_context = (id(v), cv.index(), cv.cell.cell_index())
        self._publish(v, cv, res, show_browser)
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
        v.transaction("SDL update from schematic")
        try:
            rep = self.session.update(cv.layout(), cv.cell, path, self._path(cv))
        except Exception as e:     # noqa: BLE001
            self._error("Update failed", e)
            return
        finally:
            v.commit()
        pya.MessageBox.info("Schematic-driven layout", sess.report_text(rep), pya.MessageBox.Ok)
        self.check()

    def save_link(self):
        v, cv = self._view()
        if v is None:
            return
        if not self._path(cv):
            self.mw.message("SDL: save the layout first", 5000)
            return
        sc = self.session.save(cv.layout(), self._path(cv))
        self.mw.message("SDL: link written to %s" % sc if sc else "SDL: nothing to save (no import yet)", 5000)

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
        import pdk_rules
        table = pdk_rules.get(ln["pdk"])
        sel = []

        def shape_path(layer, shape):
            p = pya.ObjectInstPath()
            p.cv_index, p.top, p.layer, p.shape = cv.index(), cell.cell_index(), layer, shape
            return p

        room = have[path]
        annotation_layer = ly.find_layer(*rooms.ROOM_LAYER)
        sel.extend(shape_path(annotation_layer, room[key]) for key in ("shape", "text"))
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
        import pdk_rules
        table = pdk_rules.get(ln["pdk"])
        reports = {}
        v.transaction("Copy room %s" % src)
        try:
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

    def clear(self):
        self.markers = []
        self.mw.message("SDL: flight lines cleared", 2000)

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

    def _draw(self, view, res):
        self.markers = []
        for lines in res.opens.values():
            for p, q in lines:
                m = pya.Marker(view)
                m.set(pya.DEdge(p, q))
                m.color = 0xffd000
                m.line_width = 2
                m.vertex_size = 4
                self.markers.append(m)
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
        for t in res.unavailable:
            m = pya.Marker(view)
            box = pya.DBox(t.at, t.at).enlarged(0.15, 0.15)
            m.set(box)
            m.color = m.frame_color = 0xff9800
            m.line_width = 2
            m.line_style = 2
            m.vertex_size = 6
            self.markers.append(m)

    # -- live mode --------------------------------------------------------------------------------------
    def toggle_rooms(self):
        self.show_rooms = bool(self.a_rooms.is_checked())
        if not self.show_rooms:
            self.room_markers = []
            self.room_overlay = None
        self._update_timer()

    def toggle_live(self):
        self.live = bool(self.a_live.is_checked())
        self.prev = self.prev_key = None
        self._update_timer()

    def _update_timer(self):
        if self.live or self.show_rooms:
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

    def _tick(self):
        v = self.mw.current_view()
        if v is None or v.active_cellview().cell is None:
            self.prev = self.prev_key = None
            self.room_markers = []
            self.room_overlay = None
            return
        if v.is_transacting():
            return
        cv = v.active_cellview()
        ly, cell = cv.layout(), cv.cell
        link = self.session.link(ly, self._path(cv), cell)
        if self.show_rooms:
            outlines = rooms.outlines(ly, cell, link["sidecar"]) if link else []
            self._draw_rooms(v, cv, outlines)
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
                self.markers = []
                self.last = None
            self.prev = self.prev_key = None
            return
        sidecar = link["sidecar"]
        key = (id(v), cv.index(), cell.cell_index(), id(sidecar))
        # A cheap fingerprint, not a flattened snapshot: this runs every tick, also when nothing changed.
        geometry = dirty.fingerprint(ly, cell)
        # Port label edits can change the checked nets (a huge top cell is fingerprinted without its texts).
        ports = chk.port_terminals(ly, cell, set(sidecar.get("ports", [])), pdk_rules.get(link["pdk"]))
        labels = sorted((p.name, p.layer, p.at.x, p.at.y) for p in ports)
        previous = self.prev
        self.prev = geometry, labels
        if key != self.prev_key or previous is None:
            # A new cell, view or link: check at once.
            self.prev_key = key
            self.settling = False
            self.check(show_browser=False)
        elif previous != self.prev:
            # Edited: wait for a quiet tick, so a burst of edits costs one check, not one per tick.
            self.settling = True
        elif self.settling:
            self.settling = False
            self.check(show_browser=False)


_instance = None


def install():
    global _instance
    if _instance is None and pya.Application.instance().main_window() is not None:
        _instance = SdlUI()
        _instance.install()
    return _instance
