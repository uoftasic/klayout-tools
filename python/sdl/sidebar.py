"""Docked controls and results for the active layout cell."""

import os

import pya

from . import importer, rooms
from .session import pdk_for

MENU = "tools_menu.layout_sidebar"


class LayoutSidebar:
    def __init__(self, sdl):
        from live_verify import ui as drc_ui
        from route.ui import actions as route_actions

        self.sdl = sdl
        self.mw = sdl.mw
        self.entries = {}
        self.context = None
        self.dock = pya.QDockWidget("Layout sidebar", self.mw)
        self.dock.setObjectName("klayout_tools_layout_sidebar")
        body = pya.QWidget(self.dock)
        layout = pya.QVBoxLayout(body)
        self.header = pya.QLabel("No active cell", body)
        self.header.setWordWrap(True)
        self.header.setTextFormat(pya.Qt.PlainText)
        layout.addWidget(self.header)

        self.toggles = [
            self._toggle(body, layout, "Live connectivity", lambda: sdl.a_live),
            self._toggle(body, layout, "Live DRC", lambda: getattr(drc_ui._instance, "a_live", None),
                         needs_link=False),
        ]
        self.tabs = pya.QTabWidget(body)
        layout.addWidget(self.tabs)
        page, col = self._tab("Schematic")
        self.import_button = self._button(page, col, "Import schematic…", sdl.import_netlist)
        self.update_button = self._button(page, col, "Update from schematic…", sdl.update)
        self.toggles.append(self._toggle(page, col, "Show room outlines", lambda: sdl.a_rooms))
        self.room_list = self._list(page, col, "rooms", self._select_schematic_item)
        self.rtl_controls = pya.QWidget(page)
        rtl_grid = pya.QGridLayout(self.rtl_controls)
        self.rtl_buttons = {}
        for index, (label, name) in enumerate([
            ("Resize room", "sdl_rtl_resize"), ("RTL settings", "sdl_rtl_settings"),
            ("Place pins", "sdl_rtl_pins"), ("Check pins", "sdl_rtl_preflight"),
            ("Harden", "sdl_rtl_harden"), ("Run status", "sdl_rtl_status"),
        ]):
            button = pya.QPushButton(label, self.rtl_controls)
            button.clicked = lambda *_, command=name: self._run_rtl(command)
            rtl_grid.addWidget(button, index // 2, index % 2)
            self.rtl_buttons[name] = button
        col.addWidget(self.rtl_controls)
        self.rtl_controls.hide()

        page, col = self._tab("Route")
        self.route_button = self._button(page, col, "Activate Route", self._activate_route)
        self.route_all_button = self._button(page, col, "Route all flight lines",
                                             lambda: self._trigger(route_actions["route_all"]))
        self.ports_button = self._button(page, col, "Label ports",
                                         lambda: self._trigger(route_actions["route_ports"]))
        self.open_list = self._list(page, col, "opens", self._zoom)

        page, col = self._tab("Verify")
        self.check_button = self._button(page, col, "Check connectivity", lambda: sdl.check(show_browser=False))
        self.drc_button = self._button(page, col, "DRC visible area", self._check_drc)
        self.issue_filter = pya.QComboBox(page)
        self.issue_filter.setAccessibleName("Verify result filter")
        self.issue_filter.addItems(["All", "Connectivity", "DRC"])
        col.addWidget(self.issue_filter)
        self.status = pya.QLabel("", page)
        self.status.setWordWrap(True)
        col.addWidget(self.status)
        self.issue_list = self._list(page, col, "issues", self._zoom)
        self.issue_filter.currentIndexChanged = lambda *_: self.refresh()

        self.dock.setWidget(body)
        self.mw.addDockWidget(pya.Qt.RightDockWidgetArea, self.dock)
        self.dock.hide()
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = 200
        self.timer.timeout = self.refresh
        self.dock.visibilityChanged = self._visible

        self.action = pya.Action()
        self.action.title = "Layout sidebar"
        self.action.on_triggered = self.toggle
        self.mw.menu().insert_item("tools_menu.end", "layout_sidebar", self.action)

    def _tab(self, name):
        page = pya.QWidget(self.tabs)
        column = pya.QVBoxLayout(page)
        self.tabs.addTab(page, name)
        return page, column

    @staticmethod
    def _button(parent, column, title, callback):
        button = pya.QPushButton(title, parent)
        button.clicked = lambda *_: callback()
        column.addWidget(button)
        return button

    def _toggle(self, parent, column, title, get_action, needs_link=True):
        checkbox = pya.QCheckBox(title, parent)
        checkbox.clicked = lambda *_: self._trigger(get_action())
        column.addWidget(checkbox)
        return checkbox, get_action, needs_link

    def _list(self, parent, column, key, callback):
        widget = pya.QListWidget(parent)
        widget.currentRowChanged = lambda row: self._picked(key, row, callback)
        column.addWidget(widget)
        return widget

    def _picked(self, key, row, callback):
        entries = self.entries.get(key, [])
        view, cv = self._active()
        if 0 <= row < len(entries) and self.context == self._key(view, cv):
            callback(view, entries[row][1])

    def _trigger(self, action):
        if action is not None:
            action.trigger()
            self.refresh()

    def toggle(self):
        self.dock.setVisible(not self.dock.isVisible())
        if self.dock.isVisible():
            self.dock.raise_()

    def _visible(self, visible):
        if visible:
            self.refresh()
            self.timer.start()
        else:
            self.timer.stop()

    def _active(self):
        view = self.mw.current_view()
        if view is None:
            return None, None
        cv = view.active_cellview()
        return (view, cv) if cv.cell is not None else (None, None)

    @staticmethod
    def _key(view, cv):
        return (id(view), cv.index(), cv.cell.cell_index()) if cv is not None else None

    def _replace(self, key, widget, rows):
        previous = self.entries.get(key)
        if rows == previous:
            return
        previous = previous or ()
        current = widget.currentRow
        selected = previous[current] if key == "issues" and 0 <= current < len(previous) else None
        self.entries[key] = rows
        blocked = widget.blockSignals(True)
        try:
            widget.clear()
            widget.addItems([title for title, _ in rows])
            if selected in rows:
                widget.setCurrentRow(rows.index(selected))
        finally:
            widget.blockSignals(blocked)

    def _activate_route(self):
        from route.ui import TOOL
        view, _ = self._active()
        if view is not None:
            view.switch_mode(TOOL)

    def _select_schematic_item(self, view, path):
        cv = view.active_cellview()
        if path in rooms.read(cv.layout(), cv.cell):
            self.sdl.select_room(path)
        else:
            instance = importer.instances_by_name(cv.cell).get(path)
            if instance is not None:
                selected = pya.ObjectInstPath()
                selected.cv_index, selected.top = cv.index(), cv.cell.cell_index()
                selected.append_path(pya.InstElement(instance))
                view.object_selection = [selected]
        self.refresh()

    def _rtl_room(self, view, cv, link):
        if not link or link["pdk"] != "sky130A" or self.context != self._key(view, cv):
            return None
        row, entries = self.room_list.currentRow, self.entries.get("rooms", [])
        if 0 <= row < len(entries):
            path = entries[row][1]
            if link["sidecar"]["instances"].get(path, {}).get("rtl"):
                return path
        return None

    def _run_rtl(self, command):
        view, cv = self._active()
        if cv is None:
            return
        link = self.sdl.session.link(cv.layout(), cv.filename() or None, cv.cell)
        path = self._rtl_room(view, cv, link)
        if path is not None:
            self.sdl.rtl_commands[command](path)
            self.refresh()

    def _check_drc(self):
        from live_verify import ui as drc_ui
        if drc_ui._instance is not None:
            drc_ui._instance.check_visible(show_browser=False)
            self.refresh()

    @staticmethod
    def _zoom(view, box):
        if box is not None:
            margin = max(box.width(), box.height(), 2.0) * 0.3
            view.zoom_box(box.enlarged(margin, margin))

    def refresh(self):
        from live_verify import ui as drc_ui
        view, cv = self._active()
        key = self._key(view, cv)
        if key != self.context:
            self.context = key
            self.entries.clear()
        path = (cv.filename() or None) if cv else None
        link = self.sdl.session.link(cv.layout(), path, cv.cell) if cv else None
        source = (link["sidecar"].get("source") or {}) if link else {}
        if cv:
            technology = (link["pdk"] if link else pdk_for(cv.technology)) or cv.technology or "PDK unknown"
            source_path = source.get("path")
            schematic = (os.path.basename(source_path) if source_path
                         else ("Schematic linked" if link else "No schematic link"))
            if source_path and source.get("sha256"):
                stale = self.sdl.session.stale(cv.layout(), path, cv.cell)
                schematic += "  ·  " + {True: "Schematic changed", False: "Up to date",
                                        None: "Source unavailable"}[stale]
            self.header.setText("%s  ·  %s\n%s" % (cv.cell.name, technology, schematic))
        else:
            self.header.setText("No active cell")

        for button in (self.route_button, self.route_all_button, self.ports_button,
                       self.check_button, self.update_button):
            button.setEnabled(link is not None)
        self.import_button.setEnabled(cv is not None)
        self.drc_button.setEnabled(key is not None and drc_ui._instance is not None)
        for checkbox, get_action, needs_link in self.toggles:
            action = get_action()
            checked = action is not None and action.is_checked()
            applicable = link is not None if needs_link else cv is not None
            checkbox.setEnabled(action is not None and (applicable or checked))
            checkbox.setChecked(checked)

        room_rows = []
        if link:
            saved_rooms = rooms.read(cv.layout(), cv.cell)
            items = {path: room["block"] for path, room in saved_rooms.items()}
            for path, spec in link["sidecar"]["instances"].items():
                if path not in saved_rooms and path.partition("/")[0] not in saved_rooms:
                    items[path] = spec["cell"] if spec.get("kind") == "block" else spec.get("model") or spec["cell"]
            room_rows = [("%s (%s)" % (path, name), path) for path, name in sorted(items.items())]
        self._replace("rooms", self.room_list, room_rows)
        self.rtl_controls.setVisible(self._rtl_room(view, cv, link) is not None)

        connectivity = self.sdl.last if self.sdl.last_context == key and link else None
        opens, connectivity_issues = [], []
        if connectivity:
            for net, lines in connectivity.opens.items():
                opens.extend((net, pya.DBox(a, b)) for a, b in lines)
            connectivity_issues.extend(("Open  ·  " + name, bounds) for name, bounds in opens)
            connectivity_issues.extend(("Short  ·  " + ", ".join(nets), box)
                                       for nets, box in zip(connectivity.shorts, connectivity.short_regions))
            connectivity_issues.extend(("Floating  ·  %s %s" % (t.instance or "", t.name), t.box)
                                       for t in connectivity.floating)
            connectivity_issues.extend(("No access  ·  %s %s" % (t.instance or "", t.name),
                                        pya.DBox(t.at, t.at).enlarged(0.5, 0.5))
                                       for t in connectivity.unavailable)
        self._replace("opens", self.open_list, opens)

        drc = drc_ui._instance
        drc_results = drc.known.get(key, {}) if drc else {}
        drc_issues = []
        for tier, markers in sorted(drc_results.items()):
            source_name = "Quick DRC" if tier == 0 else "PDK deck"
            drc_issues.extend(("%s  ·  %s" % (source_name, rule), shape.bbox()) for rule, shape in markers)
        all_issues = connectivity_issues + drc_issues
        issues = {"All": all_issues, "Connectivity": connectivity_issues,
                  "DRC": drc_issues}[self.issue_filter.currentText]
        self._replace("issues", self.issue_list, issues)
        running = drc and drc.job and drc.job["key"] == key
        pending = drc and key in drc.pending
        notice = drc.deck_notice.get(key) if drc else None
        if running:
            self.status.setText("PDK deck running in a fresh process" if drc.job.get("fresh_process")
                                else "PDK deck running")
        elif pending:
            self.status.setText("PDK deck queued")
        elif notice:
            self.status.setText(notice)
        elif len(issues) < len(all_issues):
            self.status.setText("%d of %d results" % (len(issues), len(all_issues)))
        elif issues:
            self.status.setText("%d results" % len(issues))
        elif connectivity or drc_results:
            self.status.setText("No issues in the latest checks")
        else:
            self.status.setText("Run a check to see results")
        if self.sdl.live and key is not None and self.sdl.paused_context == key:
            self.status.setText("Live connectivity paused for this large cell. Use Check connectivity.\n" +
                                self.status.text)


_instance = None


def install(sdl):
    global _instance
    if _instance is None:
        _instance = LayoutSidebar(sdl)
    return _instance
