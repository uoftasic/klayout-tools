"""Drag Segment (RTE-10): drag a straight run of a routed wire sideways, its neighbours stretching.

Hovering outlines the run a press would take. Press on it and drag, or click it and move: the run follows the
cursor across itself, snapped to the routing grid, and close to a line with another run or an end of the wire onto
that line (dashed; Ctrl: not). The wire is drawn again and checked once the cursor rests (green: clean; red: what is
wrong is marked). Releasing (or clicking) places it in one undo step; on red the edit stays pending: drag on, nudge
with the arrow keys (Shift: ten steps), Enter to place, right click to cancel (Esc: and back to Select).

A double click on a run splits it there, so that each part is dragged alone; another one on the mark takes it away.
The marks are the tool's own and go with the next edit or a right click. / or B over a corner flips it, in one undo
step.
"""

import time

import pya

from klayout_tools.core import actions as core_actions

from . import drag

TOOL = "klayout_tools_drag_segment"
ARROWS = {0x01000012: (-1, 0), 0x01000013: (0, 1), 0x01000014: (1, 0), 0x01000015: (0, -1)}
ENTER = (0x01000004, 0x01000005)
ESCAPE = 0x01000000
PREVIEW_MS, PREVIEW_MAX_MS = 60, 600      # wait for the cursor to rest: twice the last plan's time, within these
CACHE = 64
SNAP_PX, SNAP_MAX = 10, 0.5               # how near a line pulls a run, and a corner or a mark is hit; at most (um)
KEYS_FLIP = (0x2f, 0x42)                  # / B, as in the Route tool
DOUBLE_CLICK = 0.6                        # s: a double click that placed a run does not mark it too
GREEN, RED, YELLOW, GREY = 0x30c050, 0xff4936, 0xffd000, 0xa0a0a0


class DragPlugin(pya.Plugin):
    mode = TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.mw = pya.Application.instance().main_window()
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = PREVIEW_MS
        self.timer.timeout = self.preview
        self.markers = []
        self.hover = []
        self.chain = None
        self.dragging = False
        self.plans = {}
        self.marks, self.marks_cell, self.mark_lines = [], None, []
        self.last, self.placed = None, 0.0
        self.refused = None                 # the corner whose problem is marked

    # -- state ------------------------------------------------------------------------------------------
    def activated(self):
        self.set_cursor(pya.Cursor.Cross)
        core_actions.borrow_shortcuts("drag", ["/", "B"])
        self.mw.message("Drag Segment: press on a routed wire's run and drag it sideways; double click: split the run "
                        "there; / or B over a corner: flip it; Esc: Select", 10000)

    def deactivated(self):
        core_actions.return_shortcuts("drag")
        self.reset()
        self._drop_marks()

    def drag_cancel(self):
        if self.chain is None:
            self._drop_marks()
        self.reset()

    def reset(self):
        self.timer.stop()
        self.timer.interval = PREVIEW_MS
        self.markers = []
        self.hover = []
        self.chain = None
        self.dragging = False
        self.plans = {}

    def _cell(self, quiet=False):
        """(layout, cell, sidecar, table) of the view's linked cell, or None."""
        from .ui import _context
        ctx = _context(self.view, quiet=quiet)
        if self.marks and (ctx is None or self.marks_cell != ctx[:2]):
            self._drop_marks()
        return ctx

    def _reach(self):
        """How near (um) the cursor hits a corner or a mark, and a line pulls a run."""
        return min(SNAP_PX / self.view.viewport_trans().mag, SNAP_MAX)

    # -- marks: where runs are split ----------------------------------------------------------------------
    def _drop_marks(self):
        self.marks, self.marks_cell, self.mark_lines = [], None, []

    def _show_marks(self, table, dbu):
        self.mark_lines = []
        for name, p in self.marks:
            half = int(round(table.width_space(name)[0] / dbu))
            for d in (pya.Vector(half, half), pya.Vector(half, -half)):
                self.mark_lines.append(self._marker(pya.Edge(p - d, p + d).to_dtype(dbu), YELLOW, width=2))

    def mark(self, at):
        """Split the run under ``at`` there, or take the mark there away. True if there is a run."""
        ctx = self._cell()
        if ctx is None:
            return False
        layout, cell, _, table = ctx
        dbu, reach = layout.dbu, self._reach()
        there = next((m for m in self.marks if m[1].to_dtype(dbu).distance(at) <= reach), None)
        if there is not None:
            self.marks.remove(there)
            self.mw.message("Drag Segment: mark taken away", 5000)
        else:
            try:
                chain, run = drag.pick(layout, cell, table, at, self._visible(layout), self.marks)
            except drag.DragError as error:
                self.mw.message("Drag Segment: %s" % error, 6000)
                return False
            a, b = chain.nodes[run][1], chain.nodes[run + 1][1]
            pitch = int(round(drag.PITCH / dbu))
            to = at.to_itype(dbu)
            p = pya.Point(a.x if a.x == b.x else int(round(to.x / pitch)) * pitch,
                          a.y if a.y == b.y else int(round(to.y / pitch)) * pitch)
            if p in (a, b) or not pya.Edge(a, b).contains(p):
                self.mw.message("Drag Segment: too near the end of the run to split it", 5000)
                return False
            self.marks.append((chain.nodes[run][0], p))
            self.marks_cell = (layout, cell)
            self.mw.message("Drag Segment: the run is split here; drag either part. Double click the mark to take it "
                            "away", 10000)
        self.hover = []
        self._show_marks(table, dbu)
        return True

    # -- corners ------------------------------------------------------------------------------------------
    def flip(self, at):
        """Flip the corner at ``at``, in one undo step. True if there was one and it could be."""
        from .ui import _recheck
        ctx = self._cell()
        if ctx is None or at is None:
            return False
        layout, cell, _, table = ctx
        self.markers = []
        try:
            plan = drag.plan_flip(layout, cell, table, *drag.pick_corner(layout, cell, table, at, self._reach(),
                                                                       self._visible(layout)))
        except drag.DragError as error:
            self.mw.message("Drag Segment: %s" % error, 6000)
            return False
        if plan.violations:
            self.refused = at
            self._show_plan(plan, layout.dbu)
            self.mw.message("Drag Segment: this corner can't be flipped: %s" % plan.violations[0][0], 8000)
            return False
        self.view.transaction("Flip corner")
        try:
            drag.commit(layout, cell, table, plan)
        finally:
            self.view.commit()
        self.hover = []
        self._drop_marks()
        self.mw.message("Drag Segment: corner flipped", 4000)
        _recheck()
        return True

    def _visible(self, layout):
        """Layer indexes a pick may use: all but those the layer list shows as hidden (a layer created by a script
        has no entry there until KLayout adds one, and still counts)."""
        cv = self.view.active_cellview()
        hidden = {li for node in self.view.each_layer()
                  if not node.visible and node.source_cellview in (-1, cv.index()) and (li := node.layer_index()) >= 0}
        return set(layout.layer_indexes()) - hidden

    # -- drawing ----------------------------------------------------------------------------------------
    def _marker(self, shape, color, dither=1, style=0, width=1):     # dither 1: hollow (0 is solid)
        m = pya.Marker(self.view)
        m.set(shape)
        m.color = m.frame_color = color
        m.dither_pattern = dither
        m.line_style = style
        m.line_width = width
        return m

    def _show_hover(self, at):
        self.hover = []
        ctx = self._cell(quiet=True)
        if ctx is None:
            return
        layout, cell, _, table = ctx
        visible = self._visible(layout)
        try:
            chain, run = drag.pick(layout, cell, table, at, visible, self.marks)
            drag.moved(chain, run, pya.Vector())
            self.hover = [self._marker(drag.run_box(table, chain, run, layout.dbu), YELLOW, width=2)]
        except drag.DragError:
            pass
        try:
            chain, first, _ = drag.pick_corner(layout, cell, table, at, self._reach(), visible)
        except drag.DragError:
            return
        name, p = chain.nodes[first]
        half = max(chain.width or 0, table.width_space(name)[0]) / 2
        self.hover.append(self._marker(pya.DBox(p.to_dtype(layout.dbu), p.to_dtype(layout.dbu)).enlarged(half, half),
                                       YELLOW, dither=5))

    def _show(self, plan=None):
        dbu = self.layout.dbu
        self.markers = [self._marker(self.box.moved(self.offset.to_dtype(dbu)), YELLOW, width=2)]
        line = drag.in_line(self.chain, self.run, self.offset) if self.offset != pya.Vector() else None
        if line is not None:
            ends = [self.chain.nodes[k][1] + self.offset for k in (self.run, self.run + 1)]
            near = min(ends, key=line.distance)
            self.markers.append(self._marker(pya.Edge(near, line).to_dtype(dbu), YELLOW, style=2))
        if plan is not None:
            self._show_plan(plan, dbu)

    def _show_plan(self, plan, dbu):
        color = RED if plan.violations else GREEN
        for chain, _, shapes in plan.edits():                   # the wire, and those that go along
            for _, shape in chain.shapes:
                self.markers.append(self._marker(shape.polygon.to_dtype(dbu), GREY, style=2))
            for region in shapes.values():
                for polygon in region.each():
                    self.markers.append(self._marker(polygon.to_dtype(dbu), color, dither=3))
        for _, where in plan.violations:
            self.markers.append(self._marker(where.bbox(), RED, width=3))

    # -- planning ---------------------------------------------------------------------------------------
    def pick(self, at):
        ctx = self._cell()
        if ctx is None:
            return False
        layout, cell, _, table = ctx
        try:
            chain, run = drag.pick(layout, cell, table, at, self._visible(layout), self.marks)
            drag.moved(chain, run, pya.Vector())              # refused here, before anything moves
        except drag.DragError as error:
            self.mw.message("Drag Segment: %s" % error, 6000)
            return False
        self.layout, self.cell, self.table = layout, cell, table
        self.chain, self.run = chain, run
        self.anchor = at
        self.offset = pya.Vector()
        self.box = drag.run_box(table, chain, run, layout.dbu)
        self.plans = {}
        self.hover = []
        self._show()
        self.mw.message("Drag Segment: move across the run; release or click: place; arrows: nudge; "
                        "Enter: place; right click: cancel", 10000)
        return True

    def _plan(self):
        ctx = self._cell()
        if ctx is None or ctx[:2] != (self.layout, self.cell):
            raise drag.DragError("the active cell changed")
        if any(not shape.is_valid() for _, shape in self.chain.shapes):
            raise drag.DragError("the wire changed. Pick it again")
        key = (self.offset.x, self.offset.y)
        if key not in self.plans:
            t0 = time.monotonic()
            try:
                plan = drag.plan_drag(self.layout, self.cell, self.table, self.chain, self.run, self.offset)
            except drag.DragError as error:
                plan = error
            spent = int((time.monotonic() - t0) * 1000)
            self.timer.interval = max(PREVIEW_MS, min(PREVIEW_MAX_MS, 2 * spent))
            if len(self.plans) >= CACHE:
                self.plans.pop(next(iter(self.plans)))
            self.plans[key] = plan
        plan = self.plans[key]
        if isinstance(plan, drag.DragError):
            raise plan
        return plan

    def preview(self):
        self.timer.stop()
        if self.view.destroyed():
            self.reset()
            return
        if self.chain is None:
            return
        try:
            plan = self._plan()
        except drag.DragError as error:
            self._show()
            self.mw.message("Drag Segment: %s" % error, 5000)
            return
        self._show(plan)
        if plan.violations:
            self.mw.message("Drag Segment: %s" % plan.violations[0][0], 5000)

    def place(self):
        from .ui import _recheck
        self.timer.stop()
        if self.view.destroyed():
            self.reset()
            return
        if self.offset == pya.Vector():
            self.reset()
            return
        try:
            plan = self._plan()
        except drag.DragError as error:
            self.mw.message("Drag Segment: %s" % error, 6000)
            self.reset()
            return
        if plan.violations:
            self._show(plan)
            self.mw.message("Drag Segment: %s. Move on, or right click to cancel" % plan.violations[0][0], 8000)
            return
        self.view.transaction("Drag route segment")
        try:
            drag.commit(self.layout, self.cell, self.table, plan)
        except drag.DragError as error:
            self.mw.message("Drag Segment: %s" % error, 6000)
        finally:
            self.view.commit()
        self.reset()
        self._drop_marks()
        self.placed = time.monotonic()
        _recheck()

    def _move_to(self, p, buttons=0):
        pitch = int(round(drag.PITCH / self.layout.dbu))
        reach = 0 if buttons & pya.ButtonState.ControlKey else int(self._reach() / self.layout.dbu)
        offset = drag.perpendicular(self.chain, self.run, (p - self.anchor).to_itype(self.layout.dbu), pitch, reach)
        if offset != self.offset:
            self.offset = offset
            self._show()
            self.timer.start()

    # -- events -----------------------------------------------------------------------------------------
    def mouse_button_pressed_event(self, p, buttons, prio):
        if prio and self.chain is None and buttons & pya.ButtonState.LeftButton:
            self.dragging = self.pick(p)
            return self.dragging
        return False

    def mouse_button_released_event(self, p, buttons, prio):
        if prio and self.dragging:
            self.dragging = False
            self._move_to(p, buttons)
            if self.offset != pya.Vector():
                self.place()
            return True
        return False

    def mouse_moved_event(self, p, buttons, prio):
        if not prio:
            return False
        self.last = p
        if self.chain is not None:
            self._move_to(p, buttons)
            return True
        if self.refused is not None and p.distance(self.refused) > 2 * self._reach():
            self.refused, self.markers = None, []
        self._show_hover(p)
        return False

    def mouse_double_click_event(self, p, buttons, prio):
        if not prio or not buttons & pya.ButtonState.LeftButton:
            return False
        moved = self.chain is not None and self.offset != pya.Vector()      # an edit that waits for a free place
        if not moved and time.monotonic() - self.placed > DOUBLE_CLICK:
            self.reset()                        # the first of the two clicks picked the run
            self.mark(p)
        return True

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            if self.chain is not None:
                self.reset()
            elif self.marks:
                self._drop_marks()
            else:
                self.view.switch_mode("select")
        elif buttons & pya.ButtonState.LeftButton:
            if self.chain is None:
                self.pick(p)
            else:
                self._move_to(p, buttons)
                self.place()
        else:
            return False
        return True

    def key_event(self, key, buttons):
        if key == ESCAPE:
            if self.chain is not None:
                self.reset()
            elif self.marks:
                self._drop_marks()
            else:
                self.view.switch_mode("select")
        elif self.chain is None and key in KEYS_FLIP:
            self.flip(self.last)
        elif self.chain is not None and key in ARROWS:
            x, y = ARROWS[key]
            pitch = int(round(drag.PITCH / self.layout.dbu))
            step = pitch * (10 if buttons & pya.ButtonState.ShiftKey else 1)
            offset = drag.perpendicular(self.chain, self.run, self.offset + pya.Vector(x * step, y * step), pitch)
            if offset != self.offset:
                self.offset = offset
                self._show()
                self.timer.start()
        elif self.chain is not None and key in ENTER:
            self.place()
        else:
            return False
        return True


class DragFactory(pya.PluginFactory):
    def __init__(self, plugins):
        super().__init__()
        self.plugins = plugins
        self.has_tool_entry = True
        self.register(-997, TOOL, "Drag Segment")

    def create_plugin(self, manager, root, view):
        self.plugins[:] = [p for p in self.plugins if p.view is not None and not p.view.destroyed()]
        plugin = DragPlugin(view)
        self.plugins.append(plugin)
        return plugin
