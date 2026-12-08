"""Drag Segment (RTE-10, phase A): drag a straight run of a routed wire sideways, its neighbours stretching.

Hovering outlines the run a press would take. Press on it and drag, or click it and move: the run follows the
cursor across itself, snapped to the routing grid; the wire is drawn again and checked once the cursor rests
(green: clean; red: what is wrong is marked). Releasing (or clicking) places it in one undo step; on red the edit
stays pending: drag on, nudge with the arrow keys (Shift: ten steps), Enter to place, Esc or right click to cancel.
"""

import time

import pya

from . import drag

TOOL = "klayout_tools_drag_segment"
ARROWS = {0x01000012: (-1, 0), 0x01000013: (0, 1), 0x01000014: (1, 0), 0x01000015: (0, -1)}
ENTER = (0x01000004, 0x01000005)
ESCAPE = 0x01000000
PREVIEW_MS, PREVIEW_MAX_MS = 60, 600      # wait for the cursor to rest: twice the last plan's time, within these
CACHE = 64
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

    # -- state ------------------------------------------------------------------------------------------
    def activated(self):
        self.set_cursor(pya.Cursor.Cross)
        self.mw.message("Drag Segment: press on a routed wire's run and drag it sideways; Esc: Select", 10000)

    def deactivated(self):
        self.reset()

    def drag_cancel(self):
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
        return _context(self.view, quiet=quiet)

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
        try:
            chain, run = drag.pick(layout, cell, table, at, self._visible(layout))
            drag.moved(chain, run, pya.Vector())
        except drag.DragError:
            return
        self.hover = [self._marker(drag.run_box(table, chain, run, layout.dbu), YELLOW, width=2)]

    def _show(self, plan=None):
        dbu = self.layout.dbu
        self.markers = [self._marker(self.box.moved(self.offset.to_dtype(dbu)), YELLOW, width=2)]
        if plan is None:
            return
        color = RED if plan.violations else GREEN
        for _, shape in self.chain.shapes:
            self.markers.append(self._marker(shape.polygon.to_dtype(dbu), GREY, style=2))
        for region in plan.shapes.values():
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
            chain, run = drag.pick(layout, cell, table, at, self._visible(layout))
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
                        "Enter: place; Esc: cancel", 10000)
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
            self.mw.message("Drag Segment: %s. Move on, or Esc to cancel" % plan.violations[0][0], 8000)
            return
        self.view.transaction("Drag route segment")
        try:
            drag.commit(self.layout, self.cell, self.table, plan)
        except drag.DragError as error:
            self.mw.message("Drag Segment: %s" % error, 6000)
        finally:
            self.view.commit()
        self.reset()
        _recheck()

    def _move_to(self, p):
        pitch = int(round(drag.PITCH / self.layout.dbu))
        offset = drag.perpendicular(self.chain, self.run, (p - self.anchor).to_itype(self.layout.dbu), pitch)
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
            self._move_to(p)
            if self.offset != pya.Vector():
                self.place()
            return True
        return False

    def mouse_moved_event(self, p, buttons, prio):
        if not prio:
            return False
        if self.chain is not None:
            self._move_to(p)
            return True
        self._show_hover(p)
        return False

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            if self.chain is not None:
                self.reset()
            else:
                self.view.switch_mode("select")
        elif buttons & pya.ButtonState.LeftButton:
            if self.chain is None:
                self.pick(p)
            else:
                self._move_to(p)
                self.place()
        else:
            return False
        return True

    def key_event(self, key, buttons):
        if key == ESCAPE:
            if self.chain is not None:
                self.reset()
            else:
                self.view.switch_mode("select")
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
