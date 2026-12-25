"""Docked controls and results for the active layout cell."""

import os

import pya
from klayout_tools.core import actions
from klayout_tools.core import pdk as core_pdk

from klayout_tools.schematic import importer, rooms



ROLE = 256                  # Qt::UserRole: the action ID on a tool item


class LayoutSidebar:
    def __init__(self, sdl):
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

        switches = pya.QHBoxLayout()
        layout.addLayout(switches)
        self.toggles = [
            self._toggle(body, switches, "Live connectivity", lambda: actions.get("schematic.live")),
            self._toggle(body, switches, "Live DRC", lambda: actions.get("verify.drc_live"),
                         needs_link=False),
        ]
        # the tools above the results, with a handle between them
        split = pya.QSplitter(pya.Qt.Vertical, body)
        layout.addWidget(split)
        # every tool, in the folders of the menu's "More tools" (workbench.menu.FOLDERS); filled by build_tools
        # once every package has registered its actions
        self.tools = pya.QTreeWidget(split)
        self.tools.setHeaderHidden(True)
        self.tools.setAccessibleName("Tools")
        self.tools.setIndentation(14)
        self.tools.itemClicked = lambda item, column: self._tool_clicked(item)
        self.tool_items = {}                 # action ID -> QTreeWidgetItem
        self.folders = {}                    # folder name -> QTreeWidgetItem

        self.tabs = pya.QTabWidget(split)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        body.setMinimumWidth(270)
        page, col = self._tab("Rooms")
        self.room_list = self._list(page, col, "rooms", self._select_schematic_item)
        page, col = self._tab("Opens")
        self.open_list = self._list(page, col, "opens", self._zoom)
        page, col = self._tab("Issues")
        self.issue_filter = pya.QComboBox(page)
        self.issue_filter.setAccessibleName("Verify result filter")
        self.issue_filter.addItems(["All", "Connectivity", "Constraints", "DRC", "LVS"])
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
        actions.register("workbench.sidebar", self.action)

    def _tab(self, name):
        page = pya.QWidget(self.tabs)
        column = pya.QVBoxLayout(page)
        self.tabs.addTab(page, name)
        return page, column

    # -- the tool tree ---------------------------------------------------------------------------------
    # which tools need what: "cell" an open cell, "link" a cell linked to a schematic (the default), "rtl" an RTL
    # room picked in the Rooms tab
    NEEDS_CELL = {"schematic.import", "verify.drc_visible", "verify.drc_live", "verify.drc_live_rust", "verify.drc_clear",
                  "verify.save_tapeout", "verify.tapeout_checks", "verify.fill_keepout", "verify.save_filled",
                  "verify.pex", "verify.rust_drc", "verify.limits", "verify.template", "gen.place_cell", "gen.metal_mesh", "gen.via_wall",
                  "workbench.flatten_instances", "verify.lvs_reference"}
    WHY_DISABLED = {"cell": "Open a layout cell first", "link": "Needs a schematic link: Import schematic first",
                    "rtl": "Pick an RTL room in the Rooms tab first"}

    def build_tools(self):
        """Fill the tree with the registered actions for the current workbench mode."""
        from klayout_tools.workbench import menu
        self.tools.clear()
        self.tool_items.clear()
        self.folders.clear()
        manual = menu.manual_mode()
        folders = [("manual", "Manual layout", menu.MANUAL_TOOLS)] if manual else menu.FOLDERS
        for name, title, ids in folders:
            folder = pya.QTreeWidgetItem(self.tools)
            folder.setText(0, title)
            folder.setFlags(pya.Qt.ItemIsEnabled)
            self.folders[name] = folder
            self._add_tools(folder, ids)
        _, title, ids = menu.RUST_FOLDER
        rust_folder = pya.QTreeWidgetItem(self.folders["manual" if manual else "verify"])
        rust_folder.setText(0, title)
        rust_folder.setFlags(pya.Qt.ItemIsEnabled)
        self._add_tools(rust_folder, ids)
        for name in (("manual",) if manual else ("schematic", "route", "verify")):
            self.folders[name].setExpanded(True)
        self.toggles[0][0].setVisible(not manual)
        self.tabs.setTabVisible(0, not manual)
        self.tabs.setTabVisible(1, not manual)
        previous_filter = self.issue_filter.currentText
        self.issue_filter.blockSignals(True)
        self.issue_filter.clear()
        self.issue_filter.addItems(["All", "DRC", "LVS"] if manual else
                                   ["All", "Connectivity", "Constraints", "DRC", "LVS"])
        self.issue_filter.setCurrentIndex(max(0, self.issue_filter.findText(previous_filter)))
        self.issue_filter.blockSignals(False)
        self.tools.setMinimumHeight(220)
        self.refresh()

    def _add_tools(self, folder, ids):
        for action_id in ids:
            action = actions.get(action_id)
            if action is None:
                continue
            item = pya.QTreeWidgetItem(folder)
            item.setText(0, action.title.replace("...", "…"))
            item.setData(0, ROLE, action_id)
            if action.shortcut:
                item.setToolTip(0, action.shortcut)
            self.tool_items[action_id] = item

    def run(self, action_id):
        """What a click on the tool does (also for tests): trigger its action, an RTL one on the picked room."""
        if action_id.startswith("rtl."):
            from klayout_tools.rtl.ui import ACTION_IDS
            command = next(name for name, aid in ACTION_IDS.items() if aid == action_id)
            self._run_rtl(command)
        elif action_id in ("schematic.check", "verify.drc_visible"):
            # results go to the Issues tab rather than a marker browser window
            if action_id == "schematic.check":
                self.sdl.check(show_browser=False)
            else:
                from klayout_tools.verify import ui as drc_ui
                if drc_ui._instance is not None:
                    drc_ui._instance.check_visible(show_browser=False)
            self.tabs.setCurrentIndex(2)
            self.refresh()
        else:
            self._trigger(actions.get(action_id))

    def _tool_clicked(self, item):
        action_id = item.data(0, ROLE)
        if action_id and not item.isDisabled():
            self.run(str(action_id))

    def _refresh_tools(self, cv, link, rtl_room, manual):
        for action_id, item in self.tool_items.items():
            action = actions.get(action_id)
            if action_id.startswith("rtl."):
                need, usable = "rtl", rtl_room is not None
            elif action_id in self.NEEDS_CELL or (manual and action_id == "verify.rust_lvs"):
                need, usable = "cell", cv is not None
            else:
                need, usable = "link", link is not None
            checked = action is not None and action.checkable and action.is_checked()
            enabled = action is not None and (usable or checked)
            item.setFlags(pya.Qt.ItemIsEnabled if enabled else pya.Qt.NoItemFlags)
            shortcut = action.shortcut if action is not None else ""
            item.setToolTip(0, shortcut if enabled else self.WHY_DISABLED[need])
            if action is not None and action.checkable:
                item.setCheckState(0, pya.Qt.Checked if checked else pya.Qt.Unchecked)
        rtl = self.folders.get("rtl")
        if rtl is not None:
            rtl.setHidden(rtl_room is None)
            if rtl_room is not None:
                rtl.setExpanded(True)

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
            self.sdl.rtl.commands[command](path)
            self.refresh()

    @staticmethod
    def _zoom(view, box):
        if box is not None:
            margin = max(box.width(), box.height(), 2.0) * 0.3
            view.zoom_box(box.enlarged(margin, margin))

    def refresh(self):
        from klayout_tools.verify import results as drc_results_mod
        from klayout_tools.verify import ui as drc_ui
        from klayout_tools.workbench.menu import manual_mode
        manual = manual_mode()
        view, cv = self._active()
        key = self._key(view, cv)
        if key != self.context:
            self.context = key
            self.entries.clear()
        path = (cv.filename() or None) if cv else None
        link = self.sdl.session.link(cv.layout(), path, cv.cell) if cv else None
        source = (link["sidecar"].get("source") or {}) if link else {}
        if cv:
            technology = (link["pdk"] if link else core_pdk.current(cv.technology)) or cv.technology or "PDK unknown"
            source_path = source.get("path")
            schematic = (os.path.basename(source_path) if source_path
                         else ("Schematic linked" if link else "No schematic link"))
            if source_path and source.get("sha256"):
                stale = self.sdl.session.stale(cv.layout(), path, cv.cell)
                schematic += "  ·  " + {True: "Schematic changed", False: "Up to date",
                                        None: "Source unavailable"}[stale]
            self.header.setText("%s  ·  %s\n%s" % (cv.cell.name, technology,
                                                    "Manual layout" if manual else schematic))
        else:
            self.header.setText("No active cell")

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
            # a matched array is one row with its devices; arrays split or undone (kept in the link) none
            from klayout_tools.matching import arrays
            placed = arrays.placed(cv.cell, link["sidecar"])
            members = arrays.owners(placed, link["sidecar"]["instances"])
            for path, spec in link["sidecar"]["instances"].items():
                if path in members or (arrays.is_array(spec) and path not in placed):
                    continue
                if path not in saved_rooms and path.partition("/")[0] not in saved_rooms:
                    items[path] = spec["cell"] if spec.get("kind") == "block" else spec.get("model") or spec["cell"]
                    if path in placed:
                        items[path] = "matched array of %s" % ", ".join(spec["devices"].values())
            room_rows = [("%s (%s)" % (path, name), path) for path, name in sorted(items.items())]
        self._replace("rooms", self.room_list, room_rows)
        self._refresh_tools(cv, link, self._rtl_room(view, cv, link), manual)

        connectivity = self.sdl.last if not manual and self.sdl.last_context == key and link else None
        whole_cell = cv.cell.dbbox() if cv is not None and cv.cell is not None else pya.DBox()
        opens, connectivity_issues = [], []
        if connectivity:
            for net, lines in connectivity.opens.items():
                opens.extend((net, pya.DBox(a, b)) for a, b in lines)
            connectivity_issues.extend(("Open  ·  " + name, bounds) for name, bounds in opens)
            connectivity_issues.extend(("Short  ·  " + ", ".join(nets), box)
                                       for nets, box in zip(connectivity.shorts, connectivity.short_regions))
            connectivity_issues.extend(("Floating  ·  %s %s" % (t.instance or "", t.name), t.box)
                                       for t in connectivity.floating)
            connectivity_issues.extend(("Floating ring  ·  %s%s" % (name, ", should be on " + net if net else ""), box)
                                       for name, box, net in getattr(connectivity, "rings", ()))
            connectivity_issues.extend((f"Shared well or tap  ·  {name}: {reason}", box)
                                       for name, reason, box in connectivity.well_groups)
            connectivity_issues.extend(("No well tap  ·  %s" % name, box)
                                       for name, box in getattr(connectivity, "untapped", ()))
            connectivity_issues.extend(("Block  ·  %s: %s" % (name, sub.summary()), whole_cell)
                                       for name, sub in getattr(connectivity, "blocks", ()))
            connectivity_issues.extend(("No access  ·  %s %s" % (t.instance or "", t.name),
                                        pya.DBox(t.at, t.at).enlarged(0.5, 0.5))
                                       for t in connectivity.unavailable)
            connectivity_issues.extend(("Parameter  ·  %s %s" % (name, ", ".join(
                "%s %s≠%s" % (k, drawn, want) for k, (drawn, want) in sorted(diff.items()))), box)
                for name, diff, box in connectivity.parameters)
        self._replace("opens", self.open_list, opens)
        whole = cv.cell.dbbox() if cv is not None and cv.cell is not None else pya.DBox()
        constraint_issues = [("Constraint  ·  %s: %s" % (group, msg), box if box is not None else whole)
                             for group, msg, box in (connectivity.constraints if connectivity else [])]

        drc = drc_ui._instance
        drc_results = drc.known.get(key, {}) if drc else {}
        drc_issues = []
        for tier, markers in sorted(drc_results.items()):
            source_name = "Quick DRC" if tier == 0 else "RustDRC" if tier == drc_results_mod.RUST_TIER else "PDK deck"
            drc_issues.extend(("%s  ·  %s" % (source_name, rule), shape.bbox()) for rule, shape in markers)
        from klayout_tools.workbench import lvs as lvs_run
        lvs = lvs_run.result(view, cv, manual=manual) if cv else None
        lvs_issues = [("LVS  ·  " + m.text(), m.box)
                      for m in (lvs or {}).get("mismatches", []) if m.kind != "circuit"]
        from klayout_tools.workbench import signoff as signoff_run
        signed = signoff_run.result(view, cv) if cv and not manual else None
        signoff_issues = [(text, whole) for text in (signed or {}).get("issues", [])]     # no boxes: the cell
        drc_issues += [i for i in signoff_issues if i[0].startswith("Magic DRC")]
        lvs_issues += [i for i in signoff_issues if not i[0].startswith("Magic DRC")]
        all_issues = connectivity_issues + constraint_issues + drc_issues + lvs_issues
        issues = {"All": all_issues, "Connectivity": connectivity_issues, "Constraints": constraint_issues,
                  "DRC": drc_issues, "LVS": lvs_issues}[self.issue_filter.currentText]
        self._replace("issues", self.issue_list, issues)
        running = drc and drc.job and drc.job["key"] == key
        pending = drc and key in drc.pending
        notice = drc.deck_notice.get(key) if drc else None
        if lvs and lvs["status"] in ("running", "error"):
            self.status.setText(lvs["message"])
        elif signed and signed["status"] in ("running", "error"):
            self.status.setText(signed["message"])
        elif running:
            if drc.job.get("rust"):
                self.status.setText("RustDRC running")
            else:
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
        elif connectivity or drc_results or lvs:
            self.status.setText("No issues in the latest checks" + (" (LVS: match)" if lvs else ""))
        else:
            self.status.setText("Run a check to see results")
        if not manual and self.sdl.live and key is not None and self.sdl.paused_context == key:
            self.status.setText("Live connectivity paused for this large cell. Use Check connectivity.\n" +
                                self.status.text)


_instance = None


def install(sdl):
    global _instance
    if _instance is None:
        _instance = LayoutSidebar(sdl)
    return _instance
