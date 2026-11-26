"""Click-and-route in the KLayout GUI (roadmap Phase 5.3), on top of Tools >
Schematic-driven layout (``sdl.ui``), whose connectivity check draws the
flight lines.

The "Route" tool (toolbar) wires by hand, Altium-style
(``route.interactive.Wiring``):

* click on metal: a wire starts there, on that piece's net and layer;
* move: the wire follows the cursor from the last fixed point with one 90
  degree bend (round a wall if the bend can't be legal); red: only the part
  up to the wall is legal;
* click: fixes that corner (the leg is inserted, one undo step); a click on
  another piece of the net (any layer) ends the wire there, with vias down
  or up as needed;
* 1, 2, 3 (0: li): the next leg on that metal, through the via stack at the
  last corner; / or B: the bend the other way round; Backspace: takes the
  last leg back; right click: ends the wire, staying in the tool; Esc: ends
  it and returns to Select, as KLayout's own drawing tools do (Space, +, -
  keep their meaning);
* Ctrl+click on a flight line: the router routes that connection (holding
  Ctrl shows it first); Shift+click: every flight line of its net.

Menu: "Route all flight lines" (Ctrl+Alt+R), "Label ports" (a label and pin
for each schematic port on its net's metal, for LVS).

After each wire, route or menu action the connectivity check runs, so routed
flight lines disappear. ``click``, ``route_all``, ``label`` and the plugin's
event methods are what tests/gui drives.
"""

import pya

from . import maze

TOOL = "klayout_tools_route"
PICK = 0.02           # a click picks flight lines within this fraction of the visible width


def _sdl():
    from sdl import ui as sdl_ui
    return sdl_ui.install()


def _context(view):
    """(layout, cell, sidecar, table) of the view's cell, or None without a schematic link."""
    import pdk_rules
    s = _sdl()
    cv = view.active_cellview()
    if s is None or cv.cell is None:
        return None
    ln = s.session.link(cv.layout(), cv.filename() or None)
    if ln is None:
        pya.Application.instance().main_window().message(
            "Route: this layout has no schematic link (Import schematic netlist first)", 5000)
        return None
    return cv.layout(), cv.cell, ln["sidecar"], pdk_rules.get(ln["pdk"])


def _dist(p, a, b):
    """Distance from DPoint p to the segment a-b."""
    e = pya.DEdge(a, b)
    if e.is_degenerate():
        return p.distance(a)
    t = max(0.0, min(1.0, ((p.x - a.x) * (b.x - a.x) + (p.y - a.y) * (b.y - a.y)) / e.sq_length()))
    return p.distance(pya.DPoint(a.x + t * (b.x - a.x), a.y + t * (b.y - a.y)))


def _report(view, routes, failed):
    msg = "Route: %d routed" % len(routes)
    if routes:
        msg += " (%.1f um, %d vias)" % (sum(r.length for r in routes), sum(r.vias for r in routes))
    bad = [r for r in routes if r.violations]
    if bad:
        msg += "; %d with DRC issues (%s)" % (len(bad), bad[0].violations[0][0])
    if failed:
        msg += "; %d not routed: %s" % (len(failed), "; ".join("%s: %s" % f for f in failed[:3]))
    pya.Application.instance().main_window().message(msg, 10000)
    return msg


def _run(view, title, work):
    """``work(layout, cell, sidecar, table)`` -> ([Route], failed) as one undo step, then the check."""
    ctx = _context(view)
    if ctx is None:
        return None
    view.transaction(title)
    try:
        routes, failed = work(*ctx)
    finally:
        view.commit()
    _sdl().check(show_browser=False)
    _report(view, routes, failed)
    return routes, failed


def click(view, at, whole_net=False, pick=None):
    """Route the flight line nearest ``at`` (a DPoint), or all of its net's; None if none is near."""
    s = _sdl()
    res = s.last if s is not None and s.last is not None else s.check(show_browser=False) if s else None
    if res is None or not res.pairs:
        pya.Application.instance().main_window().message("Route: no flight lines (Check connectivity first)", 5000)
        return None
    pick = pick if pick is not None else view.box().width() * PICK
    dist, net, a, b = min(((_dist(at, a.at, b.at), net, a, b) for net, pairs in res.pairs.items()
                           for a, b in pairs), key=lambda t: t[0])
    if dist > pick:
        pya.Application.instance().main_window().message("Route: no flight line here", 3000)
        return None

    def work(ly, cell, sidecar, table):
        if whole_net:
            return maze.route_opens(ly, cell, sidecar, table, nets=[net])
        try:
            return [maze.Router(ly, cell, table).route(a, b, net, insert=True)], []
        except maze.NoRoute as e:
            return [], [(net, str(e))]

    return _run(view, "Route %s" % net, work)


def route_all(view):
    return _run(view, "Route all flight lines", lambda ly, cell, sc, t: maze.route_opens(ly, cell, sc, t))


def label(view):
    ctx = _context(view)
    if ctx is None:
        return None
    ly, cell, sidecar, table = ctx
    view.transaction("Label ports")
    try:
        router = maze.Router(ly, cell, table)
        got = maze.label_ports(router, maze.net_terminals(ly, cell, sidecar, table), sidecar.get("ports", []))
    finally:
        view.commit()
    missing = [p for p in sidecar.get("ports", []) if p not in got]
    pya.Application.instance().main_window().message(
        "Route: %d ports labelled%s" % (len(got), "; no metal yet for " + ", ".join(missing) if missing else ""), 8000)
    return got


def _recheck():
    s = _sdl()
    if s is not None:
        s.check(show_browser=False)


# preview colours per routing layer (the rest grey); illegal (cut short) legs are drawn red and dashed
COLOURS = {"li": 0x9f6fff, "met1": 0x2f8fff, "met2": 0xff4fd0, "met3": 0x2fbf5f, "metal1": 0x2f8fff,
           "metal2": 0xff4fd0, "metal3": 0x2fbf5f}
# keys while wiring, all unbound in KLayout's default shortcuts (tests/gui checks): the digits pick the layer
# (metal n, 0 for li), / or B flips the bend, Backspace takes a leg back. Esc is KLayout's Edit > Cancel, which
# reaches the tool as drag_cancel.
KEY_DIGITS = {0x30 + n: n for n in range(10)}
KEY_FLIP = (0x2f, 0x42)                              # / B
KEY_BACKSPACE, KEY_ESCAPE = 0x01000003, 0x01000000
KEYS_USED = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "/", "B", "Backspace"]


class RoutePlugin(pya.Plugin):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.wiring = None
        self.markers = []
        self.last = None             # the last cursor position
        self.ghost = None            # (key, Route) of the Ctrl preview

    # -- drawing --------------------------------------------------------------------------------------
    def _clear(self):
        self.markers = []

    def _draw(self, items, ok=True):
        """``items``: [(layer name, DBox)]."""
        self._clear()
        for name, box in items:
            m = pya.Marker(self.view)
            m.set(box)
            m.color = COLOURS.get(name, 0xa0a0a0) if ok else 0xff3030
            m.frame_color = m.color
            m.line_width = 1
            m.dither_pattern = 1 if name in COLOURS else 0
            if not ok:
                m.line_style = 2
            self.markers.append(m)

    def _status(self, extra=""):
        w = self.wiring
        msg = "Route %s on %s - click: corner, on %s metal: end; 1-3: layer (0: li); / or B: bend; " \
              "Backspace: back; right click: end; Esc: end and Select" % (w.net or "(no net)", w.layer_name(),
                                                                          w.net or "the net's")
        pya.Application.instance().main_window().message(msg + ("  " + extra if extra else ""), 20000)

    def _preview(self):
        if self.wiring is not None and self.last is not None:
            leg = self.wiring.preview(self.last)
            self._draw(leg.boxes, leg.ok)
            return leg
        return None

    # -- wiring ---------------------------------------------------------------------------------------
    def start(self, p):
        ctx = _context(self.view)
        if ctx is None:
            return False
        from .interactive import Wiring
        ly, cell, sidecar, table = ctx
        try:
            self.wiring = Wiring(maze.Router(ly, cell, table), p, maze.net_terminals(ly, cell, sidecar, table))
        except maze.NoRoute as e:
            pya.Application.instance().main_window().message("Route: %s" % e, 5000)
            return False
        self.last = p
        self._status()
        return True

    def corner(self, p):
        """Commit the leg to ``p`` (one undo step); ends the wire if it reached the net."""
        self.view.transaction("Route leg")
        try:
            leg = self.wiring.commit(p)
        finally:
            self.view.commit()
        note = ""
        if getattr(self.wiring, "violations", None):
            note = "DRC: %s" % self.wiring.violations[0][0]
        elif not leg.ok:
            note = "stopped at a wall"
        if self.wiring.done:
            self.stop()
            pya.Application.instance().main_window().message("Route: wire done" + ("; " + note if note else ""), 8000)
        else:
            self._status(note)
            self._preview()
        return leg

    def stop(self):
        """End the wire (its legs stay) and check connectivity."""
        if self.wiring is None:
            return
        self.wiring = None
        self._clear()
        _recheck()

    # -- events ---------------------------------------------------------------------------------------
    def mouse_moved_event(self, p, buttons, prio):
        if not prio:
            return False
        self.last = p
        if self.wiring is not None:
            self._preview()
            return True
        if buttons & pya.ButtonState.ControlKey:
            self._ghost(p)
        elif self.ghost is not None:
            self.ghost = None
            self._clear()
        return False

    def _ghost(self, p):
        """The router's route for the flight line under ``p``, shown before a Ctrl+click."""
        s = _sdl()
        ctx = _context(self.view)
        if s is None or s.last is None or not s.last.pairs or ctx is None:
            return
        pick = self.view.box().width() * PICK
        d, net, a, b = min(((_dist(p, a.at, b.at), net, a, b) for net, pairs in s.last.pairs.items()
                            for a, b in pairs), key=lambda t: t[0])
        if d > pick:
            if self.ghost is not None:
                self.ghost = None
                self._clear()
            return
        key = (net, str(a.at), str(b.at))
        if self.ghost is None or self.ghost[0] != key:
            ly, cell, _, table = ctx
            try:
                r = maze.Router(ly, cell, table).route(a, b, net)
            except maze.NoRoute:
                return
            self.ghost = (key, r)
            dbu = ly.dbu
            self._draw([(n, poly.bbox().to_dtype(dbu)) for n, reg in r.shapes.items() for poly in reg.each()])

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            if self.wiring is not None:
                self.stop()
                return True
            return False
        if not buttons & pya.ButtonState.LeftButton:
            return False
        self.last = p
        if self.wiring is not None:
            self.corner(p)
        elif buttons & pya.ButtonState.ControlKey:
            self.ghost = None
            self._clear()
            click(self.view, p)
        elif buttons & pya.ButtonState.ShiftKey:
            click(self.view, p, whole_net=True)
        else:
            self.start(p)
        return True

    def key_event(self, key, buttons):
        if self.wiring is None:
            return False
        if key in KEY_DIGITS:
            if not self.wiring.layer_numbered(KEY_DIGITS[key]):
                self._status("no such layer, or no via possible here")
            else:
                self._status()
        elif key in KEY_FLIP:
            self.wiring.flip()
        elif key == KEY_BACKSPACE:
            self.view.transaction("Route: take back a leg")
            try:
                self.wiring.back()
            finally:
                self.view.commit()
            self._status()
        elif key == KEY_ESCAPE:
            self.stop()
            return True
        else:
            return False
        self._preview()
        return True

    def drag_cancel(self):
        """Esc (Edit > Cancel): KLayout ends the wire and returns to Select, as with its own drawing tools."""
        self.stop()

    def activated(self):
        self.set_cursor(pya.Cursor.Cross)

    def deactivated(self):
        self.stop()
        self.ghost = None
        self._clear()


class RouteFactory(pya.PluginFactory):
    def __init__(self):
        super().__init__()
        self.has_tool_entry = True
        self.register(-1000, TOOL, "Route", "Route: click metal to wire by hand; Ctrl+click a flight line to route it")

    def create_plugin(self, manager, root, view):
        p = RoutePlugin(view)
        _plugins.append(p)
        return p


_plugins = []


def plugin_of(view):
    """The Route tool's plugin KLayout made for ``view`` (once the tool has been picked there), or None."""
    return next((p for p in reversed(_plugins) if p.view is view), None)


_factory = None
_actions = []


def install():
    """The Route tool and the menu items (after sdl.ui's)."""
    global _factory
    s = _sdl()
    if s is None or _factory is not None:
        return _factory
    _factory = RouteFactory()
    mw = pya.Application.instance().main_window()
    menu = mw.menu()
    for name, title, shortcut, cb in (("route_all", "Route all flight lines", "Ctrl+Alt+R", route_all),
                                      ("route_ports", "Label ports", None, label)):
        a = pya.Action()
        a.title = title
        if shortcut:
            a.shortcut = shortcut
        a.on_triggered = (lambda f: lambda: f(mw.current_view()) if mw.current_view() else None)(cb)
        menu.insert_item("tools_menu.sdl.end", name, a)
        _actions.append(a)
    return _factory
