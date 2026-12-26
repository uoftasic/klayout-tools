"""Pick up, nudge, and place a linked device with its route extensions.

A transistor dragged near a place where it can share a source or drain strip with a neighbour jumps there
(``snap``), and one that is abutted to others takes its row along; picked with Shift it goes alone (PLC-3). Otherwise
a device stops at the smallest spacing to what is there, or in line with a neighbour (``guides``, RTE-19); Ctrl turns
the snapping off. Its shapes and the ends of its flight lines follow the mouse.
"""

import time

import pya

from klayout_tools.schematic.importer import instance_name, instances_by_name

from . import snap as snapping
from .branches import adopt
from .guides import ALIGN, FINE, Guides
from .maze import NoRoute
from .move import group_at, plan_move
from .stubs import remove as remove_stubs

TOOL = "klayout_tools_move_routed"
ARROWS = {0x01000012: (-1, 0), 0x01000013: (0, 1), 0x01000014: (1, 0), 0x01000015: (0, -1)}
ENTER = (0x01000004, 0x01000005)
ESCAPE = 0x01000000
UNDO_TEXT = "Move routed device"
# The preview plans the move on the UI thread (0.2-0.7 s on the Miller OTA, the most with wide wires), so it waits
# for the cursor to rest: twice the last plan's time, between these bounds (ms). Plans are kept per offset.
PREVIEW_MS, PREVIEW_MAX_MS = 130, 800
CACHE = 64
# A strip to share pulls the device in from this many pixels on the screen, at most this far in the layout (um)
SNAP_PX, SNAP_MAX = 14, 1.0
MOVING, HELD, REFUSED = 0xffd000, 0x30d060, 0xff4936


class MovePlugin(pya.Plugin):
    mode = TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.mw = pya.Application.instance().main_window()
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = PREVIEW_MS
        self.timer.timeout = self.preview
        self.body = []              # [(marker, shape)]: the devices' box and shapes, moved along
        self.adoption = None
        self._forget()

    def activated(self):
        self.set_cursor(pya.Cursor.Cross)
        self.mw.message("Move Routed: pick or drag a device", 10000)

    def deactivated(self):
        self.reset()

    def reset(self, placed=False):
        """Drop the pick. Unless it was placed, the wiring made editable when it was picked is made plain again."""
        if not placed:
            self._undo_adoption()
        self.adoption = None
        self.timer.stop()
        self.timer.interval = PREVIEW_MS
        if self.body:
            self._carry()
        self._forget()

    def _forget(self):
        self.markers = []
        self.body = []
        self.name = None
        self.companions = []
        self.dragging = False
        self.plans = {}
        self.snaps = None
        self.refused = {}
        self.why = None
        self.guides = None          # (what is on the screen, Guides)
        self.holds = []             # what holds the devices where they are (guides.Hold)

    def _carry(self, names=(), by=None):
        """The flight lines of the devices ``names`` drawn ``by`` further, or all where they were."""
        from .ui import _sdl

        if _sdl() is not None:
            _sdl().carry(names, by)

    def drag_cancel(self):
        self.reset()

    def _adopt(self, layout, cell, table):
        """Wiring a design script or a hand drew has no branch tags: make it the router's (``branches.adopt``) in
        an undo step the placed move joins, so the move stays one undo step and a cancelled one can take the
        adoption back."""
        manager = self.mw.manager()
        tid = manager.transaction(UNDO_TEXT)
        try:
            made = adopt(layout, cell, table)
        finally:
            manager.commit()
        self.adoption = tid if made else None

    def _undo_adoption(self):
        """Undo the adoption made at the pick if it is still the last undo step (joining an empty transaction
        with it tells: KLayout joins only the last one, and drops an empty one)."""
        if self.adoption is None or self.view.destroyed():
            self.adoption = None
            return
        manager = self.mw.manager()
        last = manager.transaction(UNDO_TEXT, self.adoption) == self.adoption
        manager.commit()
        self.adoption = None
        if last:
            manager.undo()

    def pick(self, at, alone=False):
        """Pick what is at ``at`` (a DPoint); ``alone``: one device out of the row it is abutted in."""
        from .ui import _context, _recheck, _sdl

        ctx = _context(self.view)
        if ctx is None:
            return False
        layout, cell, sc, table = ctx
        self.reset()
        self._adopt(layout, cell, table)
        picked = group_at(cell, sc, at, table, alone)
        if picked is None:
            self.reset()
            self.mw.message("Move Routed: click a linked device, or the guard ring around a group", 5000)
            return False
        self.name, self.companions, what = picked
        instance = instances_by_name(cell)[self.name]
        self.layout, self.cell, self.table, self.sidecar = layout, cell, table, sc
        self.original = instance.cplx_trans
        self.box = instance.dbbox()
        for other in self.companions:
            self.box += other.dbbox()
        self.anchor = at
        self.delta = pya.Vector()
        self.step = max(1, round(table.grid / layout.dbu))
        devices = {instance_name(i): i.dbbox() for i in [instance] + self.companions}
        if _sdl() is not None and not _sdl().lines_end_on(devices):
            _recheck()
        for shape in [self.box] + self._guides().outline(self._pixel()):
            marker = pya.Marker(self.view)
            marker.dither_pattern = 1          # hollow: KLayout's pattern 0 is a solid fill that hides the preview
            marker.vertex_size = 0
            self.body.append((marker, shape))
        self._show()
        if " row " in what:
            what += "; Shift+click takes %s alone" % self.name
        self.mw.message("Move Routed: %s; click to drop; arrows: nudge; Enter: place; Esc: cancel" % what, 10000)
        return True

    def _names(self):
        """The linked devices that move."""
        found = {instance_name(i) for i in self.companions} | {self.name}
        return {n for n in found if n in self.sidecar["instances"]}

    def _snap(self):
        """The strips shared where the devices are now, a snap.Snap or None. Nudged there counts too."""
        found = self._snaps().get((self.delta.x, self.delta.y)) if self.delta != pya.Vector() else None
        return found if found is None or not found.wired else None

    def _snaps(self):
        if self.snaps is None:              # the layout does not change until the move is placed
            self.snaps = snapping.find(self.layout, self.cell, self.sidecar, self.table, self._names())
        return self.snaps

    def _pixel(self):
        """The size of a pixel on the screen, dbu."""
        return 1 / self.view.viewport_trans().mag / self.layout.dbu

    def _guides(self):
        """What there is to snap to in the part of the layout on the screen."""
        on_screen = self.view.box()
        if self.guides is None or self.guides[0] != on_screen:
            movers = [instances_by_name(self.cell)[self.name]] + self.companions
            self.guides = (on_screen, Guides(self.layout, self.cell, self.table, movers, movers[0],
                                             on_screen.to_itype(self.layout.dbu),
                                             fine=self._pixel() * self.layout.dbu <= FINE))
        return self.guides[1]

    def _pull(self, delta, free=False):
        """``delta`` (dbu), or that of something to snap to near it: a strip to share, else the smallest spacing or a
        line with a neighbour (``holds``). ``why``: the reason the strip near can't be shared. ``free``: no snapping."""
        self.why, held, self.holds = None, self.holds, []
        if free:
            self.mw.message("Move Routed: snapping is off while Ctrl is held", 3000)
            return delta
        reach = min(SNAP_PX / self.view.viewport_trans().mag, SNAP_MAX) / self.layout.dbu
        near = snapping.nearest(self._snaps(), delta, reach)
        if near is not None:
            at = (near.delta.x, near.delta.y)
            if at not in self.refused:
                self.refused[at] = snapping.refusal(self.layout, self.cell, self.table, near)
            self.why = self.refused[at]
            if not self.why:
                self.mw.message("Move Routed: drop here and %s (Ctrl: no snapping)" % near.text(), 7000)
                return near.delta
        delta, self.holds = self._guides().snap(delta, self._pixel(), held)
        said = [self.why] if self.why else []
        said += [h.text for h in self.holds]
        if said:
            self.mw.message("Move Routed: %s%s" % ("; ".join(said), " (Ctrl: no snapping)" if self.holds else ""), 7000)
        return delta

    def _refusal(self, error):
        """What to say about a move that can't be made: beside a strip that can't be shared, why not comes first."""
        return "%s (%s)" % (self.why, error) if self.why else str(error)

    def _show(self, plan=None, error=False):
        from .ui import _label

        self.markers = []
        color, held = (REFUSED, REFUSED) if error else (MOVING, HELD)
        by = self.delta.to_dtype(self.layout.dbu)
        for marker, shape in self.body:
            marker.set(shape.moved(by))
            marker.color = marker.frame_color = color
        self._carry(self._names(), by)
        for hold in self.holds:
            marker = pya.Marker(self.view)
            marker.set(hold.line)
            marker.color = marker.frame_color = held
            marker.line_width, marker.vertex_size = 2, 4
            if hold.kind == ALIGN:
                marker.line_style = 2
            middle = hold.line.p1 + hold.line.d() * 0.5
            self.markers += [marker, _label(self.view, hold.text, hold.label, middle - hold.label)]
        shared = self._snap()
        for strip in shared.strips if shared else ():
            marker = pya.Marker(self.view)
            marker.set(strip)
            marker.color = marker.frame_color = held
            marker.line_width = 3
            marker.dither_pattern = 3
            self.markers.append(marker)
        if shared and shared.strips:
            box = shared.strips[0].bbox()
            self.markers.append(_label(self.view, shared.text(), pya.DPoint(box.right, box.top)))
        if plan:
            for shape in plan.removed:
                marker = pya.Marker(self.view)
                marker.set(shape.polygon.to_dtype(self.layout.dbu))
                marker.frame_color = 0xa0a0a0
                marker.line_style = 2
                marker.dither_pattern = 1
                self.markers.append(marker)
            for route in plan.routes:
                for region in route.shapes.values():
                    for polygon in region.each():
                        marker = pya.Marker(self.view)
                        marker.set(polygon.to_dtype(self.layout.dbu))
                        marker.color = marker.frame_color = color
                        marker.dither_pattern = 3
                        self.markers.append(marker)

    def _plan(self, leave_open=False):
        from .ui import _context

        ctx = _context(self.view)
        if ctx is None or ctx[:2] != (self.layout, self.cell):
            raise NoRoute("the active cell changed")
        instance = instances_by_name(self.cell).get(self.name)
        if instance is None or instance.cplx_trans != self.original:
            raise NoRoute("the device changed. Pick it again")
        key = (self.delta.x, self.delta.y, leave_open)
        if key in self.plans:          # previews do not edit the layout, so a plan stays good until placed
            plan = self.plans[key]
            if isinstance(plan, NoRoute):
                raise plan
            return instance, plan
        t0 = time.monotonic()
        try:
            plan = plan_move(self.layout, self.cell, ctx[2], ctx[3], self.name, self.delta, leave_open,
                             companions=self.companions, snap=self._snap())
        except NoRoute as error:
            plan = error
        spent = int((time.monotonic() - t0) * 1000)
        self.timer.interval = max(PREVIEW_MS, min(PREVIEW_MAX_MS, 2 * spent))
        if len(self.plans) >= CACHE:
            self.plans.pop(next(iter(self.plans)))
        self.plans[key] = plan
        if isinstance(plan, NoRoute):
            raise plan
        return instance, plan

    def preview(self):
        self.timer.stop()
        if self.view.destroyed():
            self.reset()
            return
        if self.name is not None:
            try:
                _, plan = self._plan()
            except NoRoute as error:
                self._show(error=True)
                self.mw.message("Move Routed: " + self._refusal(error), 7000)
            else:
                self._show(plan)

    def place(self, leave_open=False):
        from .ui import _recheck

        self.timer.stop()
        if self.view.destroyed():
            self.reset()
            return
        if self.delta == pya.Vector():
            self.reset()
            return
        try:
            instance, plan = self._plan(leave_open)
        except NoRoute as error:
            self._show(error=True)
            self.mw.message("Move Routed: %s. Adjust the placement or Esc to cancel" % self._refusal(error), 7000)
            return
        from .ui import _context
        old_box = instance.dbbox()
        for other in self.companions:
            old_box += other.dbbox()
        notes = [self._snap().text()] if self._snap() else []
        manager = self.mw.manager()
        if self.adoption is not None:
            manager.transaction(UNDO_TEXT, self.adoption)       # one undo step with the pick's adoption
        else:
            manager.transaction(UNDO_TEXT)
        try:
            gone = plan.insert(self.layout, self.cell, self.table, instance)
            # the old wires' ends at the device's old place, and legs the reconnection made redundant (RTE-3)
            window = old_box + old_box.moved(self.delta.to_dtype(self.layout.dbu))
            for route in plan.routes:
                for region in route.shapes.values():
                    window += region.bbox().to_dtype(self.layout.dbu)
            stubs = remove_stubs(self.layout, self.cell, _context(self.view)[2], self.table,
                                 window=window.enlarged(2.0, 2.0))
        finally:
            manager.commit()
        self.reset(placed=True)
        _recheck()
        if gone:
            notes.append("no longer abutted: " + ", ".join("%s and %s" % pair for pair in gone))
        if stubs:
            notes.append("%d dead-end shapes removed" % stubs)
        if notes:
            self.mw.message("Move Routed: placed; " + "; ".join(notes), 5000)

    def _move_to(self, p, buttons=0):
        d = (p - self.anchor).to_itype(self.layout.dbu)
        before = [h.text for h in self.holds]
        delta = self._pull(pya.Vector(round(d.x / self.step) * self.step, round(d.y / self.step) * self.step),
                           free=bool(buttons & pya.ButtonState.ControlKey))
        if delta != self.delta or before != [h.text for h in self.holds]:
            self.delta = delta
            self._show()
            self.timer.start()

    def mouse_button_pressed_event(self, p, buttons, prio):
        if prio and self.name is None and buttons & pya.ButtonState.LeftButton:
            self.dragging = self.pick(p, bool(buttons & pya.ButtonState.ShiftKey))
            return self.dragging
        return False

    def mouse_button_released_event(self, p, buttons, prio):
        if prio and self.dragging:
            self.dragging = False
            self._move_to(p, buttons)
            self.place()
            return True
        return False

    def mouse_moved_event(self, p, buttons, prio):
        if not prio:
            return False
        if self.name is not None:
            self._move_to(p, buttons)
            return True
        return False

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            self.reset()
            self.view.switch_mode("select")
        elif buttons & pya.ButtonState.LeftButton:
            if self.name is None:
                self.pick(p, bool(buttons & pya.ButtonState.ShiftKey))
            else:
                self._move_to(p, buttons)
                self.place()
        else:
            return False
        return True

    def key_event(self, key, buttons):
        if key == ESCAPE:
            self.reset()
            self.view.switch_mode("select")
        elif self.name is not None and key in ARROWS:
            x, y = ARROWS[key]
            step = self.step * (10 if buttons & pya.ButtonState.ShiftKey else 1)
            self.delta += pya.Vector(x * step, y * step)
            self.why, self.holds = None, []
            self._show()
            self.timer.start()           # held or repeated arrows: one plan once they stop
        elif self.name is not None and key in ENTER:
            self.place(leave_open=bool(buttons & pya.ButtonState.ShiftKey))
        else:
            return False
        return True


class MoveFactory(pya.PluginFactory):
    def __init__(self, plugins):
        super().__init__()
        self.plugins = plugins
        self.has_tool_entry = True
        self.register(-998, TOOL, "Move Routed")

    def create_plugin(self, manager, root, view):
        self.plugins[:] = [p for p in self.plugins if p.view is not None and not p.view.destroyed()]
        plugin = MovePlugin(view)
        self.plugins.append(plugin)
        return plugin
