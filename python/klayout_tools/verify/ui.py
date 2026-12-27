"""KLayout GUI: live DRC and the Verify actions (klayout-tools > Verify).

* "DRC visible area" (Ctrl+Alt+D): tier 0 at once, then the PDK deck in a
  background QProcess; the results go to the marker database "Live DRC"
  (shown in the Marker Browser) and as red markers on the canvas.
* "Live DRC" (Ctrl+Alt+L, checkable): poll for edits (``core.edits`` tells
  of most of them at once), check tier 0 on the first changed tick and
  start the deck after one quiet tick. Views larger than MAX_VIEW_UM on a
  side are skipped.
* "Live RustDRC": run RustDRC on a snapshot of the
  active cell after edits settle.
* "Clear live DRC markers".
"""

import shutil

import pya
from klayout_tools.core import actions, colours, edits, threads

from . import deck, dirty, engine, marks, pdk, results, rust, tapeout
from .worker import DeckWorker

RDB_NAME = "Live DRC"
TICK_MS = 150
MAX_VIEW_UM = 300.0
MIN_AREA_UM = 5.0
LABEL_MIN_PX_PER_UM = 12
LABEL_CHAR_PX = 8               # about the width of a character of a label
LABEL_PX = 16                   # the height a label takes
MANY = 1000                     # an edit that brings more violations at once: which edge it drew is not kept
TARGET_MIN_PX = 4               # a line where an edge has to be is drawn this far or farther from the edge
RED = 0xff0000
WIDTH, NEW_WIDTH = 2, 4         # of a violation's edges, and of those the last edit brought, px
DASHED = 2                      # KLayout's line style


class LiveDRC:
    def __init__(self):
        self.app = pya.Application.instance()
        self.mw = self.app.main_window()
        self.proc = None
        self.job = None
        self.workers = {}
        self.pending = {}             # per-cell deck requests waiting for the running deck
        self.markers = []
        self.labels = []
        self.targets = []             # where the edges of the violations in view have to be, with the labels
        self.edit = None              # what changed since the deck last reported, a Region; None: not known
        self.edit_over = False        # the deck has reported it: the next edit starts a new one
        self.new = set()              # the markers (``marks.key``) that these edits brought
        self.legal = {}               # tier-0 markers that an edit brought: where the edge it drew has to be
        self.label_view = None
        self.label_results = {}
        self.live = False
        self.rust_live = False
        self.rust_waiting = False
        self.prev = None
        self.prev_key = None
        self.prev_box = None
        self.prev_fp = None
        self.view_box = None           # the watched area of the last tick (prev_box: of the last snapshot)
        self.dirty = None
        self.dirty_scope = None
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = TICK_MS
        self.timer.timeout = self._tick
        self._finish_timer = pya.QTimer(self.mw)
        self._finish_timer.singleShot = True
        self._rust_timeout = pya.QTimer(self.mw)
        self._rust_timeout.singleShot = True
        self._rust_timeout.timeout = self._stop_rust
        self.last_result = None
        self.runs = 0
        self.known = {}               # (view id, cell index) -> {tier: markers} of earlier checks
        self.deck_notice = {}         # per-cell notice for an incomplete PDK deck check

    # -- menu ------------------------------------------------------------------
    def install(self):
        a = pya.Action()
        a.title = "DRC visible area"
        a.shortcut = "Ctrl+Alt+D"
        a.on_triggered = self.check_visible
        self.a_live = pya.Action()
        self.a_live.title = "Live DRC"
        self.a_live.shortcut = "Ctrl+Alt+L"
        self.a_live.checkable = True
        self.a_live.on_triggered = self.toggle_live
        self.a_rust = pya.Action()
        self.a_rust.title = "Live RustDRC"
        self.a_rust.checkable = True
        self.a_rust.on_triggered = self.toggle_rust
        c = pya.Action()
        c.title = "Clear live DRC markers"
        c.on_triggered = self.clear
        t = pya.Action()
        t.title = "Save tapeout GDS..."
        t.on_triggered = self.save_tapeout
        self._actions = [a, self.a_live, self.a_rust, c, t]
        actions.register("verify.drc_visible", a)
        actions.register("verify.drc_live", self.a_live)
        actions.register("verify.drc_live_rust", self.a_rust)
        actions.register("verify.drc_clear", c)
        actions.register("verify.save_tapeout", t)
        edits.watch(self._edited)

    # -- running -----------------------------------------------------------------
    def _view(self):
        v = self.mw.current_view()
        if v is None or v.active_cellview().cell is None:
            self.mw.message("Live verify: no layout open", 3000)
            return None, None
        return v, v.active_cellview()

    def check_visible(self, show_browser=True):
        v, cv = self._view()
        if v is None:
            return
        window = v.box()
        self._check_fast(v, cv, window)
        self.run(v, cv, window, show_browser=show_browser)

    @staticmethod
    def _key(view, cv):
        return (id(view), cv.index(), cv.cell.cell_index())

    def _check_fast(self, view, cv, window, scope=None):
        job = engine.prepare(cv.layout(), cv.cell, window, pdk.current(cv.technology), tiers=(0,))
        res = engine.finish(job)
        # Replace only the quick-check tier. The last deck report remains
        # available until a successful replacement covers the same area.
        self._publish(view, cv, window, res, scope=scope)

    def run(self, view, cv, window, show_browser=False, scope=None):
        if self.proc is not None:
            key = self._key(view, cv)
            if key in self.pending:
                _, _, previous, browser, previous_scope = self.pending[key]
                window = previous + window
                show_browser = show_browser or browser
                scope = self._combine_scopes(previous_scope, scope)
            self.pending[key] = (view, cv, window, show_browser, scope)
            return
        self.job = engine.prepare(cv.layout(), cv.cell, window, pdk.current(cv.technology), tiers=(1,))
        self.job.update(view=view, cv=cv, key=self._key(view, cv), browser=show_browser, scope=scope)
        if self.job["cmd"]:
            self.job["snapshot"] = dirty.snapshot(cv.layout(), cv.cell, self.job["cbox"])
            process = self.workers.get(self.job["pdk"])
            if process is None:
                process = self.workers[self.job["pdk"]] = DeckWorker(self.mw)
            if process.failed:
                self._run_once()
            else:
                self.proc = process.process
                process.submit(self.job, self._worker_finished)
        else:
            self._finished(0, None)

    def _worker_finished(self, ok):
        if ok:
            self._finished(0, None)
        elif self.job.get("stale") or not self._current_cell(self.job["view"], self.job["key"]):
            self._finished(1, None)
        else:
            self._run_once()

    def _run_once(self):
        self.job["fresh_process"] = True
        self.proc = pya.QProcess(self.mw)
        self.proc.workingDirectory = self.job["work"]
        self.proc.finished = self._finish_once
        self.proc.errorOccurred = self._process_error
        self.proc.start(self.job["cmd"][0], self.job["cmd"][1:])

    def _run_rust(self, view, cv, key, fingerprint):
        work = None
        try:
            technology = rust.layout_pdk(cv)
            work = rust.work_dir()
            gds = work / "layout.gds"
            cmd = rust.command("drc", gds, cv.cell.name, technology, work)
            tapeout.write(cv.layout(), cv.cell, str(gds), technology)
        except (OSError, ValueError, RuntimeError) as exc:
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)
            self._rust_failed(key, exc)
            return
        self.job = {"view": view, "key": key, "work": work, "rust": True, "fingerprint": fingerprint}
        self.proc = pya.QProcess(self.mw)
        self.proc.workingDirectory = str(work)
        self.proc.finished = self._finish_once
        self.proc.errorOccurred = self._process_error
        self._rust_timeout.start(120000)
        self.proc.start(cmd[0], cmd[1:] + ["--threads", str(threads.tool_threads(2))])

    def _stop_rust(self, *, timed_out=True):
        if self.job and self.job.get("rust"):
            self.job["timed_out" if timed_out else "stale"] = True
            self.proc.kill()

    def _rust_failed(self, key, error):
        message = f"RustDRC live check failed. {error}"
        self.deck_notice[key] = message
        self.mw.message(message, 8000)

    def _finish_rust(self, job, proc, code, status):
        self._rust_timeout.stop()
        view, key = job["view"], job["key"]
        if job.get("stale") or not self.rust_live or view != self.mw.current_view() or not self._current_cell(view, key):
            return
        cv = view.active_cellview()
        if view.is_transacting() or job["fingerprint"] != self._rust_fingerprint(cv):
            self.rust_waiting = True
            return
        try:
            if job.get("timed_out"):
                raise ValueError("Timed out")
            if status == pya.QProcess.CrashExit:
                raise ValueError("Process crashed")
            if code is None:
                raise ValueError(proc.errorString())
            stdout = bytes(proc.readAllStandardOutput()).decode(errors="replace")
            stderr = bytes(proc.readAllStandardError()).decode(errors="replace")
            rust.finish("drc", job["work"], code, stdout, stderr)
            markers = deck.read_report(str(job["work"] / "drc.lyrdb"))
        except (OSError, ValueError, RuntimeError) as exc:
            self._rust_failed(key, exc)
            return
        self.deck_notice.pop(key, None)
        self._publish(view, cv, cv.cell.dbbox(), {results.RUST_TIER: markers}, final=True)

    def _process_error(self, error):
        # FailedToStart does not emit finished. Crashes are handled there.
        if error == pya.QProcess.FailedToStart:
            self._finish_once(None, None)

    def _finish_once(self, code, status):
        # Keep the QProcess alive until Qt has returned from its signal handler.
        self._finish_timer.timeout = lambda: self._finished(code, status)
        self._finish_timer.start(0)

    @staticmethod
    def _deck_result(job, code, status):
        if not job["cmd"]:
            return {}, "PDK deck unavailable"
        if code is None:
            return {}, "PDK deck failed to start"
        if status is not None and status == pya.QProcess.CrashExit:
            return {}, "PDK deck process crashed"
        if code != 0:
            return {}, "PDK deck exited with code %d" % code
        try:
            res = engine.finish(job)
        except (OSError, RuntimeError):
            return {}, "PDK deck report could not be read"
        return res, None if 1 in res else "PDK deck produced no report"

    def _finished(self, code, status):
        job, self.job = self.job, None
        proc, self.proc = self.proc, None
        try:
            view = job["view"]
            if job.get("rust"):
                self._finish_rust(job, proc, code, status)
            elif not job.get("stale") and self._current_cell(view, job["key"]):
                if self._deck_geometry_changed(job):
                    if self.live and not self.rust_live and self.prev_key == job["key"]:
                        self._queue_dirty(job["window"], job["scope"])
                else:
                    res, notice = self._deck_result(job, code, status)
                    if notice:
                        self.deck_notice[job["key"]] = notice
                    else:
                        self.deck_notice.pop(job["key"], None)
                    self._publish(view, job["cv"], job["window"], res,
                                  final=True, show_browser=job["browser"], scope=job["scope"])
        finally:
            if job.get("rust"):
                proc.deleteLater()
            if "work" in job:
                shutil.rmtree(job["work"], ignore_errors=True)
        while self.pending:
            key = next(iter(self.pending))
            request = self.pending.pop(key)
            if self._current_cell(request[0], key):
                self.run(*request)
                break

    def _current_cell(self, view, key):
        if view.destroyed():
            return False
        cv = view.active_cellview()
        return cv.cell is not None and self._key(view, cv) == key

    @staticmethod
    def _deck_geometry_changed(job):
        before = job.get("snapshot")
        if before is None:
            return False
        if job["view"].is_transacting():
            return True
        cv = job["cv"]
        layout = cv.layout()
        current = dirty.snapshot(layout, cv.cell, job["cbox"])
        # A deck can finish after an edit but before the timer has seen it.
        return dirty.changed(before, current, layout.dbu) is not None

    def _merged(self, view, cv, win, res, scope=None):
        """Earlier markers outside this check's window, plus this check's."""
        key = self._key(view, cv)
        out = self.known.setdefault(key, {})
        dbu = cv.layout().dbu
        for tier, markers in res.items():
            before = out.get(tier)
            if tier == results.RUST_TIER:
                out[tier] = markers        # RustDRC checked the entire cell
                new = markers if before is not None else ()
                self.new = {k for k in self.new if k[0] != tier}
            else:
                keep = [(r, s) for r, s in before or ()
                        if not (s.bbox().touches(win) and results.in_scope(s, scope, dbu))]
                found = [(r, s) for r, s in markers if results.in_scope(s, scope, dbu)]
                out[tier] = keep + found
                new = marks.brought_of(found, self.edit, dbu)
            if new:
                known = {marks.key(tier, *m) for m in before or ()}
                new = {k: m for m in new if (k := marks.key(tier, *m)) not in known}
                self.new |= set(new)
            if tier == 0 and self.legal:
                still = {marks.key(tier, *m) for m in out[tier]}
                self.legal = {k: edge for k, edge in self.legal.items() if k in still}
            if tier == 0 and 0 < len(new) <= MANY:
                self.legal.update((k, marks.target(*m, self.edit, dbu)) for k, m in new.items())
        return out

    def _note_edit(self, edit):
        """An edit (what it changed, a Region; None: not known) joins those the deck has not reported yet."""
        if self.edit_over or self.edit is None or edit is None:
            self.edit, self.new, self.edit_over = edit, set(), False
        else:
            self.edit += edit

    def _publish(self, view, cv, window, res, final=False, show_browser=False, scope=None):
        name = cv.cell.name
        res = self._merged(view, cv, window, res, scope)
        self.last_result = dict(res)
        rdb = pya.ReportDatabase(RDB_NAME)
        results.to_rdb(rdb, name, res, RDB_NAME)
        idx = None
        for i in range(view.num_rdbs()):
            if view.rdb(i).description == RDB_NAME:
                idx = i
        idx = view.replace_rdb(idx, rdb) if idx is not None else view.add_rdb(rdb)
        if show_browser:
            view.show_rdb(idx, cv.index())
        if view == self.mw.current_view():
            self._draw(view, res)
        summary = ", ".join(f"{'RustDRC' if tier == results.RUST_TIER else f'T{tier}'} {len(markers)}"
                            for tier, markers in sorted(res.items())) or "clean"
        if final:
            self.runs += 1
            self.edit_over = True
            summary = self.deck_notice.get(self._key(view, cv), summary)
        self.mw.message("Live DRC%s: %s" % ("" if final else " (quick check)", summary), 5000)

    def _draw(self, view, res):
        self.markers = []
        for tier, markers in res.items():
            for rule, shape in markers:
                new = bool(self.new) and marks.key(tier, rule, shape) in self.new
                for part in marks.edges(shape):
                    self.markers.append(self._marker(view, part, RED, NEW_WIDTH if new else WIDTH, halo=new))
        if view != self.label_view:
            if self.label_view is not None and not self.label_view.destroyed():
                self.label_view.on_viewport_changed -= self._draw_labels
            self.label_view = view
            view.on_viewport_changed += self._draw_labels
        self.label_results = res
        self._draw_labels()

    @staticmethod
    def _marker(view, shape, color, width, halo=False, style=0):
        m = pya.Marker(view)
        try:
            m.set(shape)
        except TypeError:                    # not a shape KLayout can mark
            m.set(shape.bbox())
        m.color, m.line_width, m.vertex_size = color, width, 0
        if style:
            m.line_style = style
        if halo:
            m.halo = 1
        return m

    def _draw_labels(self):
        """The labels of the violations in view, and for the quick check where an edge has to be."""
        self.labels = []
        self.targets = []
        view = self.label_view
        if view is None or view.destroyed():
            self.label_view = None
            return
        box = view.box()
        if box.width() <= 0:
            return
        scale = view.viewport_width() / box.width()
        if scale < LABEL_MIN_PX_PER_UM:
            return
        rows = {}                            # the labels so far, their left and right ends by row
        neutral = colours.contrast(view)
        found = [(tier, rule, shape) for tier in sorted(self.label_results, reverse=True)
                 for rule, shape in self.label_results[tier] if shape.bbox().touches(box)]
        if self.new:                                                             # these get their label first
            found.sort(key=lambda marker: marks.key(*marker) not in self.new)
        for tier, rule, shape in found:
            if scale * marks.least(rule) >= TARGET_MIN_PX:
                key = marks.key(tier, rule, shape)
                legal = self.legal[key] if key in self.legal else marks.target(rule, shape)
                if legal is not None and scale * min(
                        legal.distance_abs(e.p1) for e in marks.edges(shape)) >= TARGET_MIN_PX:
                    self.targets.append(self._marker(view, legal, neutral, WIDTH, style=DASHED))
            x, y = shape.bbox().left, shape.bbox().top
            left, bottom = (x - box.left) * scale, (y - box.bottom) * scale
            row = int(bottom // LABEL_PX)
            near = [(a, b) for k in (row - 1, row, row + 1) for a, b, y0 in rows.get(k, ())
                    if b > left and abs(bottom - y0) < LABEL_PX]
            if any(a <= left for a, _ in near):
                continue
            name = results.describe(rule, shape) if tier == 0 else results.short(rule, shape)
            right = left + (len(name) + 1) * LABEL_CHAR_PX
            if any(a < right for a, _ in near):
                continue
            rows.setdefault(row, []).append((left, right, bottom))
            text = pya.DText(name, pya.DTrans(x, y + 4 / scale), 12 / scale, -1)
            marker = pya.Marker(view)
            marker.set_text(text)
            marker.color = RED
            marker.text_frame_enabled = False
            self.labels.append(marker)

    def save_tapeout(self):
        """Write a copy of the active cell without overlay layers (``live_verify.tapeout``); refuse while a PCell
        under it failed to draw."""
        from klayout_tools.core import pdk as core_pdk
        from . import tapeout
        v, cv = self._view()
        if v is None:
            return None
        path = pya.FileDialog.ask_save_file_name("Save tapeout GDS", tapeout.default_path(cv.filename(), cv.cell.name),
                                                 "GDS (*.gds *.GDS)")
        if not path:
            return None
        try:
            report = tapeout.write(cv.layout(), cv.cell, path, core_pdk.current(cv))
        except tapeout.FailedPCells as error:
            pya.MessageBox.warning("Save tapeout GDS", str(error), pya.MessageBox.Ok)
            return error
        self.mw.message("Tapeout: " + report.text(), 10000)
        return report

    def clear(self):
        self.markers = []
        self.labels = []
        self.targets = []
        self.label_results = {}
        self.known = {}
        self.edit, self.new = None, set()
        self.deck_notice.clear()
        self.last_result = {}
        self.dirty = None
        self.dirty_scope = None
        self.rust_waiting = False
        self.pending.clear()
        if self.job:
            self.job["stale"] = True
            self._stop_rust(timed_out=False)
        for index in range(self.mw.views()):
            view = self.mw.view(index)
            for i in range(view.num_rdbs() - 1, -1, -1):
                if view.rdb(i).description == RDB_NAME:
                    view.remove_rdb(i)
        self.mw.message("Live DRC markers cleared", 2000)

    # -- live mode ---------------------------------------------------------------
    def toggle_live(self):
        self._set_live(bool(self.a_live.is_checked()))

    def toggle_rust(self):
        enabled = bool(self.a_rust.is_checked())
        if enabled:
            try:
                rust.executable("drc")
            except ValueError as exc:
                self.a_rust.checked = False
                self.mw.message(f"Live DRC (RustDRC): {exc}", 8000)
                return
        self._set_live(enabled, use_rust=enabled)

    def _set_live(self, enabled, *, use_rust=False):
        if self.rust_live != use_rust:
            self.clear()
        self.live, self.rust_live = enabled, use_rust
        self.a_live.checked = enabled and not use_rust
        self.a_rust.checked = enabled and use_rust
        self.prev = self.prev_key = self.prev_box = self.prev_fp = self.view_box = None
        self.dirty = self.dirty_scope = None
        if self.live:
            self._tick()
            self.timer.start()
        else:
            self.timer.stop()
        title = "Live DRC (RustDRC)" if use_rust else "Live DRC"
        self.mw.message(f"{title} {'on' if enabled else 'off'}", 3000)

    @staticmethod
    def _combine_scopes(first, second):
        return None if first is None or second is None else first + second

    def _queue_dirty(self, window, scope):
        if self.dirty is not None:
            window = self.dirty + window
            scope = self._combine_scopes(self.dirty_scope, scope)
        self.dirty, self.dirty_scope = window, scope

    @staticmethod
    def _rust_fingerprint(cv):
        layout = cv.layout()
        try:
            technology = rust.layout_pdk(cv)
        except ValueError:
            technology = cv.technology
        return technology, layout.dbu, dirty.fingerprint(layout, cv.cell)

    def _tick_rust(self, view, cv):
        key = self._key(view, cv)
        fingerprint = self._rust_fingerprint(cv)
        if (key, fingerprint) != (self.prev_key, self.prev_fp):
            if key != self.prev_key:
                if self.job and self.job["key"] != key:
                    self._stop_rust(timed_out=False)
                self._draw(view, self.known.get(key, {}))
            self.prev_key, self.prev_fp = key, fingerprint
            self.rust_waiting = True
            return
        if self.rust_waiting and self.proc is None:
            self.rust_waiting = False
            self._run_rust(view, cv, key, fingerprint)

    def _edited(self):
        """Look at an edit now, not on the next poll; the deck keeps its quiet poll after it."""
        if self.live:
            self.timer.start()
            self._tick()

    def _tick(self):
        from klayout_tools.core import busy
        if busy.active():                    # a step is running (its popup is painting): next turn
            return
        v = self.mw.current_view()
        if v is None or v.active_cellview().cell is None:
            return
        if v.is_transacting():
            return
        cv = v.active_cellview()
        if self.rust_live:
            self._tick_rust(v, cv)
            return
        box = v.box()
        if box.width() > MAX_VIEW_UM or box.height() > MAX_VIEW_UM:
            return
        cell_key = self._key(v, cv)
        ly, cell = cv.layout(), cv.cell
        halo = pdk.HALO.get(pdk.current(cv.technology), 2.0)
        watch = box.enlarged(halo, halo)
        # Snapshots flatten and merge everything in view, so they are taken only when the cheap fingerprint moved
        # or the view settled on a new area. Between those, self.prev (of self.prev_box) still describes the
        # layout; None when the view moved and its new area has no snapshot yet.
        fp = dirty.fingerprint(ly, cell)
        ch = None
        scope = None
        edit = None
        if cell_key == self.prev_key:
            if fp != self.prev_fp:
                if self.prev is None:
                    ch = box          # edited before the moved view settled: nothing to compare, check it all
                else:
                    # Compare the same area on both sides so a pan or zoom cannot swallow an edit.
                    current = dirty.snapshot(ly, cell, self.prev_box)
                    edit = dirty.difference(self.prev, current)
                    scope = dirty.affected(edit, halo, ly.dbu)
                self.prev = current if scope is not None and watch == self.prev_box else \
                    dirty.snapshot(ly, cell, watch)
                self.prev_box = watch
                self._note_edit(edit)
            else:
                scope = pya.Region()
                if watch != self.prev_box or self.prev is None:
                    if watch == self.view_box:      # settled for one tick: worth a snapshot now
                        self.prev, self.prev_box = dirty.snapshot(ly, cell, watch), watch
                    else:                           # still panning or zooming
                        self.prev = None
            if scope is not None and watch != self.view_box:
                for markers in self.known.get(cell_key, {}).values():
                    for _, shape in markers:
                        bounds = shape.bbox()
                        if bounds.touches(box) and not bounds.inside(self.view_box):
                            scope.insert(bounds.enlarged(halo, halo).to_itype(ly.dbu))
            if scope is not None and not scope.is_empty():
                ch = scope.bbox().to_dtype(ly.dbu)
        else:
            self.dirty = self.dirty_scope = None
            self.edit, self.new = None, set()
            # Geometry might have changed while this cell was outside live polling.
            cached = self.known.get(cell_key, {})
            if any(shape.bbox().touches(box) for markers in cached.values() for _, shape in markers):
                ch = box
            elif self.label_view == v and self.prev_key is not None:
                self._draw(v, cached)
            self.prev, self.prev_box = dirty.snapshot(ly, cell, watch), watch
        self.prev_fp, self.prev_key, self.view_box = fp, cell_key, watch
        if ch is not None:
            c = ch.center()
            hw, hh = max(ch.width(), MIN_AREA_UM) / 2, max(ch.height(), MIN_AREA_UM) / 2
            window = pya.DBox(c.x - hw, c.y - hh, c.x + hw, c.y + hh).enlarged(halo, halo)
            self._queue_dirty(window, scope)
            if self.job and self.job["key"] == cell_key and self.job["cbox"].touches(ch):
                self.job["stale"] = True
                self._queue_dirty(self.job["window"], self.job["scope"])
            self._check_fast(v, cv, window, scope=scope)
            return
        if self.dirty is not None:
            window, scope = self.dirty, self.dirty_scope
            self.dirty = self.dirty_scope = None
            self.run(v, cv, window, scope=scope)


_instance = None


def install():
    global _instance
    if _instance is None and pya.Application.instance().main_window() is not None:
        _instance = LiveDRC()
        _instance.install()
    return _instance
