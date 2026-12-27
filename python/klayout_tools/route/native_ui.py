"""Spacing feedback in KLayout's own tools: Box, Polygon, Path, Instance, Move and Partial (roadmap RTE-21).

KLayout's editor hooks (0.29.1 or newer) hand over what is being drawn, moved or changed on every step of the mouse.
``Feedback`` shades where it may not go on its layer, as the Route tool does, and draws a line with the value where it
is too close to something (``clearance``). Several layers at once, a device for one, get the lines only. The flight
lines of devices that are moved follow them. The hooks can't change where the shape goes, so nothing snaps.

Where a step takes longer than SLOW_MS, the next ones are only drawn when the mouse rests.
"""

import time

import pya

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import actions, edits
from klayout_tools.core import pdk as core_pdk
from klayout_tools.schematic.importer import instance_name

from .clearance import Clearance, device_layers, solid, spaced
from .guides import FINE

ACTION, CONFIG = "route.show_spacing", "klayout-tools-show-spacing"
LINES = 4               # gaps drawn at once
MOVING = 5000           # with more moving shapes than this there is no feedback
SLOW_MS, REST_MS = 50, 120


class Feedback(pya.EditorHooks):
    def __init__(self, schematic_ui):
        super().__init__()
        self.sdl = schematic_ui
        self.on = True
        self.late = pya.QTimer(pya.Application.instance().main_window())
        self.late.singleShot, self.late.interval, self.late.timeout = True, REST_MS, self._draw
        self.recheck = False
        edits.watch(self._moved)
        self._forget()

    def _forget(self):
        self.late.stop()
        self.markers, self.gaps, self.shade, self.shade_key = [], [], [], None
        self.view = self.table = self.cell = None
        self.clear, self.leave, self.now, self.rigid = {}, {}, {}, None
        self.names, self.boxes, self.spent = set(), None, 0
        self.first = True                       # no step of this edit has been drawn yet

    # -- one edit -------------------------------------------------------------------------------------------
    def _begin(self, cv):
        """An edit starts in the CellView ``cv``: its rules, if there are any. Zoomed out so far that spacings are too
        small to see, only flight lines are shown."""
        self._end()
        pdk = core_pdk.current(cv)
        view = cv.view()
        if not self.on or pdk is None or view is None or cv.ctx_cell() is None:
            return
        self.view, self.table = view, pdk_rules.get(pdk)
        self.layout, self.cell, self.dbu = cv.layout(), cv.ctx_cell(), cv.layout().dbu
        self.window = view.box().to_itype(self.dbu)
        fine = 1 / view.viewport_trans().mag <= FINE
        self.layers = {self.table.layer(n): n for n in spaced(self.table)} if fine else {}
        # with the MIM capacitors of the devices, so that a moved one is no wall for its own plate
        self.of_devices = device_layers(self.table) + list(self.table.mim_keepout) if fine else ()
        # the flight lines are those of the cell on the screen, not of one that is edited in its place
        shown = cv.cell is not None and cv.cell.cell_index() == self.cell.cell_index()
        self.context = (id(view), cv.index(), cv.cell.cell_index()) if shown else None

    def _end(self):
        if self.names:
            self.sdl.carry()
        self._forget()

    def _name(self, layer_index):
        info = self.layout.get_info(layer_index)
        return self.layers.get((info.layer, info.datatype))

    def _put(self, into, name, shape, trans):
        """Add a Shape, ``trans`` (dbu to um) where it goes, to the Regions ``into``."""
        polygon = shape.polygon if name is not None else None
        if polygon is not None:
            into.setdefault(name, pya.Region()).insert(polygon.transformed(trans).to_itype(self.dbu))

    def _put_instance(self, into, instance, trans):
        for name in self.of_devices:
            li = self.layout.find_layer(*self.table.layer(name))
            shapes = pya.Region(instance.cell.begin_shapes_rec(li)) if li is not None else pya.Region()
            if not shapes.is_empty():
                to = pya.CplxTrans(self.dbu).inverted() * trans
                for at in instance.cell_inst.each_cplx_trans():
                    into.setdefault(name, pya.Region()).insert(shapes.transformed(pya.ICplxTrans(to * at)))

    def _step(self):
        self.now, self.told = {}, False

    # -- drawing: Box, Polygon, Path, Instance --------------------------------------------------------------
    def begin_create_shapes(self, cv, layer):
        self._begin(cv)
        self.drawn = self._name(layer.layer_index()) if self.view is not None else None

    def begin_new_shapes(self):
        self._step()

    def create_shape(self, shape, trans):
        if self.view is not None:
            self._put(self.now, self.drawn, shape, trans)

    def end_new_shapes(self):
        self._show()

    def end_create_shapes(self):
        self._end()

    def begin_create_instances(self, cv):
        self._begin(cv)

    def begin_new_instances(self):
        self._step()

    def create_instance(self, instance, trans):
        if self.view is not None:
            self._put_instance(self.now, instance, trans)

    def end_new_instances(self):
        self._show()

    def end_create_instances(self):
        self._end()

    # -- Move and Partial -----------------------------------------------------------------------------------
    def begin_edit(self, cv):
        self._begin(cv)

    def begin_edits(self):
        self._step()

    def transformed(self, path, applied, trans):
        """``path`` is moved: by ``applied`` where it is in the layout, ``trans`` from there to the screen."""
        if self.view is None:
            return
        if not self.told:                       # everything goes the same way
            self.told = True
            self.trans = trans * pya.ICplxTrans(applied) * trans.inverted()
        if not self.first:                      # and what moves is known from the first step on
            return
        if self.rigid is None:
            self.rigid = {}
        if path.is_cell_inst():
            instance = path.inst()
            self._put_instance(self.rigid, instance, trans)
            if path.path_length() == 1 and instance_name(instance):
                self.names.add(instance_name(instance))
        else:
            self._put(self.rigid, self._name(path.layer), path.shape, trans)
        if sum(r.count() for r in self.rigid.values()) > MOVING:
            self._end()

    def modified(self, path, shape, trans):
        """``path`` is changed into ``shape``."""
        if self.view is not None:
            name = self._name(path.layer)
            self._put(self.now, name, shape, trans)
            if self.first:
                self._put(self.leave, name, path.shape, trans)

    def end_edits(self):
        self._show()

    def commit_edit(self):
        self.recheck = bool(self.names)

    def end_edit(self):
        self._end()

    def _moved(self):
        """After a move of devices whose flight lines were on the screen: look again, if live connectivity doesn't."""
        if self.recheck:
            self.recheck = False
            if not self.sdl.live:
                self.sdl.check(show_browser=False)

    # -- the feedback ---------------------------------------------------------------------------------------
    def shade_again(self):
        """The shading once more, after a change of how it is drawn (``shade``: the switch, or an error while painting)."""
        if self.view is not None and self.shade_key is not None:
            self.shade_key = None
            self._draw()

    def _show(self):
        if self.view is None:
            return
        if self.names:
            self._carry()
        self.first = False
        if self.spent > SLOW_MS:
            self.markers, self.gaps = [], []
            self.late.start()
        else:
            self._draw()

    def _carry(self):
        """The flight lines that end on the devices go with them; those that end on a wire stay with the wire."""
        if self.first:
            if not self.sdl.flights or self.context is None or self.sdl.last_context != self.context:
                self.names = set()
                return
            self.boxes = {instance_name(i): i.dbbox() for i in self.cell.each_inst() if instance_name(i) in self.names}
            self.names = set(self.boxes)            # without those selected in another layout of the view
            if not self.names:
                return
            self.centre = sum(self.boxes.values(), pya.DBox()).center()
        self.sdl.carry(self.names, self.trans * self.centre - self.centre, self.boxes)      # turned: about there

    def _shapes(self):
        """{layer: merged Region} of what is drawn or moved, where it is now."""
        if self.rigid is None:
            return {name: solid(region) for name, region in self.now.items()}
        by = pya.CplxTrans(self.dbu).inverted() * self.trans * pya.CplxTrans(self.dbu)
        return {name: solid(region.transformed(pya.ICplxTrans(by))) for name, region in self.rigid.items()}

    def _draw(self):
        from .shade import shading
        from .ui import gap_markers

        if self.view is None or self.view.destroyed():
            self._forget()
            return
        started = time.monotonic()
        shapes = self._shapes()
        gaps, key, region = [], None, None
        for name, shape in shapes.items():
            if name not in self.layers.values():       # a MIM capacitor without a spacing rule of its own
                continue
            if name not in self.clear:
                leave = self.rigid if self.rigid is not None else self.leave
                self.clear[name] = Clearance(self.layout, self.cell, self.table, name, self.window, leave)
            gaps += self.clear[name].gaps(shape)
            if len(shapes) == 1:
                key, region = self.clear[name].shade(shape)
        if key != self.shade_key:
            self.shade_key = key
            self.shade = shading(self.view, region, self.dbu) if region is not None else []
        self.gaps = sorted(gaps, key=lambda gap: gap.value - gap.least)[:LINES]
        self.markers = [marker for gap in self.gaps for marker in gap_markers(self.view, gap)]
        self.spent = 1000 * (time.monotonic() - started)


_state = {}


def _toggle():
    on = _state["action"].is_checked()
    _state["hooks"].on = on
    app = pya.Application.instance()
    app.set_config(CONFIG, "true" if on else "false")
    app.main_window().message("Spacing while editing: %s" % ("shown" if on else "not shown"), 4000)


def install(schematic_ui):
    """The hooks, and the action that switches them."""
    if _state:
        return _state["hooks"]
    action = pya.Action()
    action.title = "Show spacing while editing"
    action.checkable = True
    action.checked = pya.Application.instance().get_config(CONFIG) != "false"
    action.on_triggered = _toggle
    hooks = Feedback(schematic_ui)
    hooks.on = action.is_checked()
    hooks.register("klayout_tools_spacing")
    _state.update(action=action, hooks=hooks)
    actions.register(ACTION, action)
    return hooks
