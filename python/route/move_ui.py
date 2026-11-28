"""Pick up, nudge, and place a linked device with its route extensions."""

import pya

from sdl.importer import instances_by_name

from .maze import NoRoute
from .move import plan_move

TOOL = "klayout_tools_move_routed"
ARROWS = {0x01000012: (-1, 0), 0x01000013: (0, 1), 0x01000014: (1, 0), 0x01000015: (0, -1)}
ENTER = (0x01000004, 0x01000005)
ESCAPE = 0x01000000


class MovePlugin(pya.Plugin):
    mode = TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.mw = pya.Application.instance().main_window()
        self.timer = pya.QTimer(self.mw)
        self.timer.interval = 130
        self.timer.timeout = self.preview
        self.markers = []
        self.name = None
        self.dragging = False

    def activated(self):
        self.set_cursor(pya.Cursor.Cross)
        self.mw.message("Move Routed: pick or drag a device", 10000)

    def deactivated(self):
        self.reset()

    def reset(self):
        self.timer.stop()
        self.markers = []
        self.name = None
        self.dragging = False

    def drag_cancel(self):
        self.reset()

    def pick(self, at):
        from .ui import _context

        ctx = _context(self.view)
        if ctx is None:
            return False
        layout, cell, sc, table = ctx
        hits = [(inst.dbbox().area(), name, inst) for name, inst in instances_by_name(cell).items()
                if name in sc["instances"] and inst.dbbox().contains(at)]
        if not hits:
            self.mw.message("Move Routed: click a linked device", 5000)
            return False
        _, self.name, instance = min(hits, key=lambda hit: hit[:2])
        self.layout, self.cell, self.table = layout, cell, table
        self.original = instance.cplx_trans
        self.box = instance.dbbox()
        self.anchor = at
        self.delta = pya.Vector()
        self.step = max(1, round(table.grid / layout.dbu))
        self._show()
        self.mw.message("Move Routed: click to drop; arrows: nudge; Enter: place; Esc: cancel", 10000)
        return True

    def _show(self, plan=None, error=False):
        self.markers = []
        color = 0xff4936 if error else 0xffd000
        marker = pya.Marker(self.view)
        marker.set(self.box.moved(self.delta.to_dtype(self.layout.dbu)))
        marker.frame_color = color
        marker.dither_pattern = 0
        self.markers.append(marker)
        if plan:
            for shape in plan.removed:
                marker = pya.Marker(self.view)
                marker.set(shape.polygon.to_dtype(self.layout.dbu))
                marker.frame_color = 0xa0a0a0
                marker.line_style = 2
                marker.dither_pattern = 0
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
        plan = plan_move(self.layout, self.cell, ctx[2], ctx[3], self.name, self.delta, leave_open)
        return instance, plan

    def preview(self):
        self.timer.stop()
        if self.name is not None:
            try:
                _, plan = self._plan()
            except NoRoute as error:
                self._show(error=True)
                self.mw.message("Move Routed: " + str(error), 5000)
            else:
                self._show(plan)

    def place(self, leave_open=False):
        from .ui import _recheck

        self.timer.stop()
        if self.delta == pya.Vector():
            self.reset()
            return
        try:
            instance, plan = self._plan(leave_open)
        except NoRoute as error:
            self._show(error=True)
            self.mw.message("Move Routed: %s. Adjust the placement or Esc to cancel" % error, 7000)
            return
        self.view.transaction("Move routed device")
        try:
            plan.insert(self.layout, self.cell, self.table, instance)
        finally:
            self.view.commit()
        self.reset()
        _recheck()

    def _move_to(self, p):
        d = (p - self.anchor).to_itype(self.layout.dbu)
        delta = pya.Vector(round(d.x / self.step) * self.step, round(d.y / self.step) * self.step)
        if delta != self.delta:
            self.delta = delta
            self._show()
            self.timer.start()

    def mouse_button_pressed_event(self, p, buttons, prio):
        if prio and self.name is None and buttons & pya.ButtonState.LeftButton:
            self.dragging = self.pick(p)
            return self.dragging
        return False

    def mouse_button_released_event(self, p, buttons, prio):
        if prio and self.dragging:
            self.dragging = False
            self._move_to(p)
            self.place()
            return True
        return False

    def mouse_moved_event(self, p, buttons, prio):
        if not prio:
            return False
        if self.name is not None:
            self._move_to(p)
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
                self.pick(p)
            else:
                self._move_to(p)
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
            self.preview()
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
        plugin = MovePlugin(view)
        self.plugins.append(plugin)
        return plugin
