"""KLayout GUI: Tools > Schematic-driven layout.

* "Import schematic netlist...": the devices of an xschem netlist placed into
  the current cell as Magic-backed PCells (parked; instances already linked
  are updated), the layout linked to the schematic (``<layout>.sdl.json``).
* "Check connectivity" (Ctrl+Alt+K): opens, shorts and floating terminals
  against the schematic, in the marker browser ("SDL connectivity"); flight
  lines (yellow) join the pieces of each open net, floating terminals boxed.
* "Live connectivity" (checkable): the check again whenever the cell has
  changed and the change has settled (a second with no further change).
* "Update from schematic (ECO)...": the changed schematic re-imported onto the
  placed layout; placement and routing stay, the report says what changed.
* "Save schematic link": writes the link next to the layout file (after a
  first save or a Save As).
* "Clear flight lines".

The work is done by ``sdl.session``; this module only wires it to the menu,
the view and the marker browser.
"""

import os

import pya

from . import check as chk
from . import session as sess

MENU = "tools_menu.sdl"
RDB_NAME = "SDL connectivity"
TICK_MS = 1000
MAX_LIVE_UM = 2000.0          # live mode skips cells larger than this on a side
FILTER = "SPICE netlists (*.spice *.spc *.sp *.cir *.net);;All files (*)"


class SdlUI:
    def __init__(self):
        self.app = pya.Application.instance()
        self.mw = self.app.main_window()
        self.session = sess.Session()
        self.markers = []
        self.live = False
        self.prev = None
        self.prev_key = None
        self.dirty = False
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = TICK_MS
        self.timer.timeout = self._tick
        self.last = None             # the last sdl.check.Result
        self._actions = []

    # -- menu -------------------------------------------------------------------------------------------
    def install(self):
        menu = self.mw.menu()
        if not menu.is_valid(MENU):
            menu.insert_menu("tools_menu.end", "sdl", "Schematic-driven layout")
        items = [("sdl_import", "Import schematic netlist...", None, self.import_netlist),
                 ("sdl_check", "Check connectivity", "Ctrl+Alt+K", self.check),
                 ("sdl_live", "Live connectivity", None, self.toggle_live),
                 ("sdl_eco", "Update from schematic (ECO)...", None, self.update),
                 ("sdl_save", "Save schematic link", None, self.save_link),
                 ("sdl_clear", "Clear flight lines", None, self.clear)]
        for name, title, shortcut, cb in items:
            a = pya.Action()
            a.title = title
            if shortcut:
                a.shortcut = shortcut
            if name == "sdl_live":
                a.checkable = True
                self.a_live = a
            a.on_triggered = cb
            menu.insert_item(MENU + ".end", name, a)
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
        path = pya.FileDialog.ask_open_file_name("Schematic netlist (xschem, LVS mode)", start, FILTER)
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
        ln = self.session.link(cv.layout(), self._path(cv))
        if ln is None:
            if show_browser:
                self.mw.message("SDL: this layout has no schematic link (Import schematic netlist first)", 5000)
            return None
        if ln.get("path") is None and self._path(cv):
            self.session.save(cv.layout(), self._path(cv))
        try:
            res = self.session.check(cv.layout(), cv.cell, self._path(cv))
        except Exception as e:     # noqa: BLE001
            self._error("Check failed", e)
            return None
        self.last = res
        self._publish(v, cv, res, show_browser)
        return res

    def update(self):
        v, cv = self._view()
        if v is None:
            return
        ln = self.session.link(cv.layout(), self._path(cv))
        if ln is None:
            self.mw.message("SDL: this layout has no schematic link (Import schematic netlist first)", 5000)
            return
        default = self.session.schematic(cv.layout(), self._path(cv)) or ""
        path = pya.FileDialog.ask_open_file_name("Changed schematic netlist", default, FILTER)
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
        self.mw.message("SDL: " + ("clean - " if res.clean else "") + res.summary(), 10000)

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
        for t in res.floating:
            m = pya.Marker(view)
            m.set(t.box)
            m.color = 0xff00ff
            m.line_width = 2
            self.markers.append(m)

    # -- live mode --------------------------------------------------------------------------------------
    def toggle_live(self):
        self.live = bool(self.a_live.is_checked())
        self.prev = None
        if self.live:
            self.timer.start()
            self.check(show_browser=False)
        else:
            self.timer.stop()

    def _tick(self):
        from live_verify import dirty
        v = self.mw.current_view()
        if v is None or v.active_cellview().cell is None:
            return
        cv = v.active_cellview()
        if self.session.link(cv.layout(), self._path(cv)) is None:
            return
        box = cv.cell.dbbox()
        if box.empty() or box.width() > MAX_LIVE_UM or box.height() > MAX_LIVE_UM:
            return
        key = (cv.index(), cv.cell.cell_index())
        snap = dirty.snapshot(cv.layout(), cv.cell, box)
        if self.prev is None or key != self.prev_key:
            self.prev, self.prev_key = snap, key
            return
        changed = dirty.changed(self.prev, snap, cv.layout().dbu) is not None
        self.prev = snap
        if changed:
            self.dirty = True
            return
        if self.dirty:
            self.dirty = False
            self.check(show_browser=False)


_instance = None


def install():
    global _instance
    if _instance is None and pya.Application.instance().main_window() is not None:
        _instance = SdlUI()
        _instance.install()
    return _instance
