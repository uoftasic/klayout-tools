"""Trunk (RTE-7): a supply line in two clicks, and every pin of its net joined to it (``trunk``).

Choose the net (N), click where the line starts and click where it ends: it runs straight across or up, at the net's
width (Net rules, or the route width), on the metal the router prefers for that direction unless a digit chose one. The
preview shows the line, red with the reason where something is in its way, and which pins it will join. The line and its
taps are one undo step. Shift+click on a wire that is there already joins the pins of its net to it.
"""

import pya

from klayout_tools.core import actions as core_actions
from klayout_tools.core.busy import working
from klayout_tools.schematic.constraints import ConstraintError

from . import maze, trunk
from .interactive import WIDTHS

TOOL = "klayout_tools_trunk"
ESCAPE = 0x01000000
KEY_NET, KEY_NARROWER, KEY_WIDER = 0x4e, 0x5b, 0x5d
DIGITS = {0x30 + n: n for n in range(1, 7)}
KEYS_USED = ["N", "[", "]"] + [str(n) for n in DIGITS.values()]
RED, GREY = 0xff3030, 0xa0a0a0


class TrunkPlugin(pya.Plugin):
    mode = TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.mw = pya.Application.instance().main_window()
        self.net = None             # kept from one trunk to the next, like the layer
        self.metal = None           # the number of the metal a digit chose
        self.width = None           # um, from [ and ]: else the net's
        self.cell = None            # (cellview, cell) the net was chosen in
        self.begin = self.trunk = self.line = self.last = None
        self.pins = []              # [[DPoint]]: the net's pins, by piece
        self.markers = []

    # -- state ------------------------------------------------------------------------------------------
    def activated(self):
        self.set_cursor(pya.Cursor.Cross)
        core_actions.borrow_shortcuts("trunk", KEYS_USED)
        self.status()

    def deactivated(self):
        core_actions.return_shortcuts("trunk")
        self.reset()

    def drag_cancel(self):
        self.reset()

    def reset(self):
        self.begin = self.trunk = self.line = None
        self.pins, self.markers = [], []

    def status(self, extra=""):
        layer = "metal %d" % self.metal if self.metal else "metal by direction"
        wide = "%g um" % self.width if self.width else "the net's width"
        if self.trunk is not None and self.line is not None:
            layer, wide = self.line.layer, "%g um" % self.line.width
        todo = "click its end; right click: cancel" if self.begin is not None else \
            "click its start; Shift+click a wire: join its net's pins to it"
        self.mw.message("Trunk of %s, %s, %s - %s; N: net; 1-6: metal; [ ]: width%s" % (
            self.net or "(no net yet)", layer, wide, todo, "  " + extra if extra else ""), 20000)

    def _context(self):
        from .ui import _context
        ctx = _context(self.view)
        if ctx is not None:
            cv = self.view.active_cellview()
            here = (cv.index(), cv.cell.cell_index())
            if self.cell is not None and here != self.cell:             # another cell, with nets of its own
                self.net = None
                self.reset()
            self.cell = here
        return ctx

    def _engine(self, net):
        """The ``trunk.Trunk`` of ``net`` on the layout as it is, or None with a message."""
        from .ui import _bad_rules, _how
        ctx = self._context()
        if ctx is None:
            return None
        try:
            how = _how(self.view, ctx[2], ctx[3])
            del how["taper"]
            if self.metal:
                how["layers"] = trunk.metals_to(ctx[0], ctx[3], how["layers"], self.metal)
            out = trunk.Trunk(*ctx, net, **how)
        except ConstraintError as e:
            _bad_rules(e)
            return None
        except (KeyError, ValueError) as e:
            self.mw.message("Trunk: %s" % e.args[0], 8000)
            return None
        if self.width:
            out.width = self.width
        return out

    # -- the net ----------------------------------------------------------------------------------------
    def choose_net(self, name=None):
        """Ask for the net (``name``: that one). The nets with a width of their own come first."""
        from . import priority, rules
        ctx = self._context()
        if ctx is None:
            return None
        nets = priority.nets(ctx[2])
        if name is None:
            try:
                wide = {n.upper() for n, rule in rules.of_layout(
                    ctx[2], self.view.active_cellview().filename() or None).items() if rule.width}
            except ConstraintError:
                wide = set()                            # said when the line is drawn
            nets = sorted(nets, key=lambda n: n.upper() not in wide)
            name = pya.InputDialog.ask_item("Trunk", "Net", nets, nets.index(self.net) if self.net in nets else 0)
        if name not in nets:
            return None
        self.net = name
        self.reset()
        self.status()
        return name

    def _net_at(self, p):
        """The net of the metal under ``p``, the highest first, or None."""
        ctx = self._context()
        if ctx is None:
            return None
        from . import nets as route_nets
        for name in reversed([entry[0] for entry in ctx[3].stack]):
            found = route_nets.nets_at_point(*ctx, name, p)
            if found:
                return found[0]
        return None

    # -- the line ---------------------------------------------------------------------------------------
    def start(self, p):
        """The line starts at ``p``. Without a net chosen it is that of the metal there, or asked for."""
        if self._context() is None:
            return False
        if self.net is None and (self._pick(p) or self.choose_net()) is None:
            return False
        self.trunk = self._engine(self.net)
        if self.trunk is None:
            return False
        self.begin = self.last = p
        self.pins = [[t.at for t in ts] for ts in self.trunk.pieces().values()]
        self.status()
        return True

    def _pick(self, p):
        net = self._net_at(p)
        if net is not None:
            self.net = net
        return net

    def _layer(self, a, b):
        names = [layer.name for layer in self.trunk.router.layers]
        chosen = next((n for n in names if self.metal and n.endswith(str(self.metal))), None)
        return chosen or self.trunk.layer_for(a, b)

    def preview(self, p):
        """Show the line from its start to ``p`` and the pins it will join. Returns the Line."""
        self.last = p
        self.line = line = self.trunk.line(self._layer(self.begin, p), self.begin, p, names=False)
        from .ui import COLOURS
        self.markers = [self._marker(line.box, RED if line.blocked else COLOURS.get(line.layer, GREY), width=2)]
        for _, box in line.blocked[:20]:
            self.markers.append(self._marker(box.enlarged(0.05, 0.05), RED, width=3))
        for piece in self.pins:
            pin, to = min(((at, trunk._on_box(line.box, at)) for at in piece), key=lambda c: c[0].distance(c[1]))
            if pin != to:
                self.markers.append(self._marker(pya.DEdge(pin, to), GREY, style=2))
        self.status("in the way: %s" % line.blocked[0][0] if line.blocked else "%d pins" % len(self.pins))
        return line

    def _marker(self, shape, color, width=1, style=0):
        m = pya.Marker(self.view)
        m.set(shape)
        m.color = m.frame_color = color
        m.line_width, m.line_style, m.dither_pattern = width, style, 3
        return m

    def place(self, p):
        """Draw the line to ``p`` and the taps, one undo step. Returns the ``trunk.Result``, or None with the reason."""
        engine = self._engine(self.net)                 # on the layout as it is now
        if engine is None:
            return None
        self.trunk = engine
        line = engine.line(self._layer(self.begin, p), self.begin, p)
        if line.blocked or line.a == line.b:
            why = line.blocked[0][0] if line.blocked else "it has no length"
            self.mw.message("Trunk: not drawn, %s" % why, 10000)
            return None
        return self._do("Trunk of %s" % self.net, lambda: engine.draw(line))

    def tap(self, p):
        """Join the pins of the net of the wire at ``p`` to it; one on no net yet gets the chosen net's."""
        from . import nets as route_nets
        from .ui import _branch_at
        ctx = self._context()
        branch = _branch_at(self.view, p, "Trunk") if ctx is not None else None
        if branch is None:
            return None
        found = sorted(route_nets.nets_at(*ctx, branch))
        if len(found) > 1:
            self.mw.message("Trunk: this wire is on several nets: %s" % ", ".join(found), 8000)
            return None
        if not found:                                   # on no pin yet: the chosen net's
            found = [self.net or self.choose_net()]
            if found[0] is None:
                return None
        engine = self._engine(found[0])
        if engine is None:
            return None
        metal = trunk.branch_metal(ctx[0], ctx[1], ctx[3], branch)
        return self._do("Join the pins of %s" % found[0], lambda: engine.tap(metal))

    def _do(self, title, work):
        from .ui import _recheck, show_layers
        self.view.transaction(title)
        failed = None
        try:
            with working(title):
                out = work()
            show_layers(self.view)
        except maze.NoRoute as e:
            failed = e
        finally:
            self.view.commit()
        self.reset()
        _recheck()
        self.mw.message("Trunk: nothing drawn, %s" % failed if failed is not None else self.describe(out), 15000)
        return None if failed is not None else out

    @staticmethod
    def describe(out):
        """The Result in a line."""
        from .ui import _narrow_text
        n = len(out.taps)
        parts = ["%s, %d tap%s" % ("%.1f um long" % out.trunk.length if out.trunk else "wire as it was", n,
                                   "" if n == 1 else "s")]
        if not out.routes:
            parts = ["every pin is joined already"] if not out.failed else []
        if out.others:
            parts.append("%d joined to another wire of the net instead" % len(out.others))
        if out.failed:
            parts.append("%d pins not joined: %s" % (len(out.failed), "; ".join("%s: %s" % f for f in out.failed[:3])))
        bad = [r.violations[0][0] for r in out.routes if r.violations]
        if bad:
            parts.append("DRC: %s" % bad[0])
        narrow = _narrow_text(out.routes)
        return "Trunk of %s: %s" % (out.net, "; ".join(parts + ([narrow] if narrow else [])))

    # -- events -----------------------------------------------------------------------------------------
    def mouse_moved_event(self, p, buttons, prio):
        if not prio or self.begin is None:
            return False
        self.preview(p)
        return True

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            if self.begin is not None:
                self.reset()
                self.status()
            else:
                self.view.switch_mode("select")
        elif not buttons & pya.ButtonState.LeftButton:
            return False
        elif self.begin is not None:
            self.place(p)
        elif buttons & pya.ButtonState.ShiftKey:
            self.tap(p)
        else:
            self.start(p)
        return True

    def choose_metal(self, number):
        """The trunk on metal ``number``; the same again: by direction. True, also when there is none (said)."""
        kept = self.metal
        self.metal = number if number != kept else None
        ctx = self._context()
        try:
            if ctx is not None and self.metal:
                trunk.metals_to(ctx[0], ctx[3], list(maze.DEFAULT_LAYERS[ctx[3].name]), self.metal)
        except ValueError as e:
            self.metal = kept
            self.mw.message("Trunk: %s" % e, 8000)
            return True
        if self.begin is not None:
            self.trunk = self._engine(self.net)
            if self.trunk is None:
                self.reset()
            else:
                self.preview(self.last)
                return True
        self.status()
        return True

    def step_width(self, wider):
        """``]`` / ``[``: the trunk's next width up or down the Route tool's steps; the taps keep theirs."""
        now = self.line.width if self.line is not None else self.width or 0.0
        steps = [w for w in WIDTHS if (w > now + 1e-9 if wider else w < now - 1e-9)]
        if steps:
            self.width = steps[0] if wider else steps[-1]
        elif not wider:
            self.width = None
        if self.trunk is not None:
            self.trunk.width = self.width or max(self.trunk.tap_width or 0.0, self.trunk.rule.width or 0.0) or None

    def key_event(self, key, buttons):
        if key == ESCAPE:
            if self.begin is None:
                self.view.switch_mode("select")
            self.reset()
            return True
        if key == KEY_NET:
            self.choose_net()
            return True
        if key in DIGITS:
            return self.choose_metal(DIGITS[key])
        elif key in (KEY_NARROWER, KEY_WIDER):
            self.step_width(key == KEY_WIDER)
        else:
            return False
        if self.begin is not None:
            self.preview(self.last)
        else:
            self.status()
        return True


class TrunkFactory(pya.PluginFactory):
    def __init__(self, plugins):
        super().__init__()
        self.plugins = plugins
        self.has_tool_entry = True
        self.register(-996, TOOL, "Trunk")

    def create_plugin(self, manager, root, view):
        self.plugins[:] = [p for p in self.plugins if p.view is not None and not p.view.destroyed()]
        p = TrunkPlugin(view)
        self.plugins.append(p)
        return p
