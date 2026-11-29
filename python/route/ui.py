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
  another point on the net's metal (any layer) ends the wire there, with vias down
  or up as needed;
* 1, 2, 3 (0: li): the next leg on that metal, through the via stack at the
  last corner; / or B: the bend the other way round; Backspace: takes the
  last leg back; right click: ends the wire, staying in the tool; Esc: ends
  it and returns to Select, as KLayout's own drawing tools do (Space, +, -
  keep their meaning);
* Ctrl+click on a flight line: the router routes that connection (holding
  Ctrl shows it first); Shift+click: every flight line of its net.

Menu: "Route all flight lines" (Ctrl+Alt+R), "Unroute Branch" (click a
route branch to remove it), "Label ports" (a label and pin
for each schematic port on its net's metal, for LVS), "Grow small metal to
minimum area" (pads no wire landed on, such as the second gate contact of a
gf180mcuD pfet_03v3).

After each wire, route or menu action the connectivity check runs, so routed
flight lines disappear. ``click``, ``route_all``, ``label`` and the plugin's
event methods are what tests/gui drives.
"""

import os

import pya

from . import branches, maze

TOOL = "klayout_tools_route"
UNROUTE_TOOL = "klayout_tools_unroute"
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
    ln = s.session.link(cv.layout(), cv.filename() or None, cv.cell)
    if ln is None:
        pya.Application.instance().main_window().message(
            "Route: this cell has no schematic link (Import schematic first)", 5000)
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


def _same_geometry(a, b):
    return (a.shapes.keys() == b.shapes.keys() and
            all((reg ^ b.shapes[name]).is_empty() for name, reg in a.shapes.items()))


def _nearest_flight(result, point):
    return min(((_dist(point, p, q), net, a, b, p, q) for net, pairs in result.pairs.items()
                for (a, b), (p, q) in zip(pairs, result.opens[net])), key=lambda hit: hit[0])


def click(view, at, whole_net=False, pick=None):
    """Route the flight line nearest ``at`` (a DPoint), or all of its net's; None if none is near."""
    s = _sdl()
    res = s.last if s is not None and s.last is not None else s.check(show_browser=False) if s else None
    if res is None or not res.pairs:
        pya.Application.instance().main_window().message("Route: no flight lines (Check connectivity first)", 5000)
        return None
    pick = pick if pick is not None else view.box().width() * PICK
    dist, net, a, b, p, q = _nearest_flight(res, at)
    if dist > pick:
        pya.Application.instance().main_window().message("Route: no flight line here", 3000)
        return None

    def work(ly, cell, sidecar, table):
        if whole_net:
            return maze.route_opens(ly, cell, sidecar, table, nets=[net])
        try:
            return [maze.Router(ly, cell, table).route(a, b, net, insert=True, focus=(p, q))], []
        except maze.NoRoute as e:
            return [], [(net, str(e))]

    return _run(view, "Route %s" % net, work)


def route_all(view):
    return _run(view, "Route all flight lines", lambda ly, cell, sc, t: maze.route_opens(ly, cell, sc, t))


def unroute_branch(view, at):
    """Remove the branch under the cursor in one undo step."""
    cv = view.active_cellview()
    cell = cv.cell
    mw = pya.Application.instance().main_window()
    if cell is None:
        return None
    layout = cv.layout()
    point = at.to_itype(layout.dbu)
    pick = pya.Box(point, point)
    visible = {li for node in view.each_layer()
               if node.visible and node.source_cellview in (-1, cv.index()) and (li := node.layer_index()) >= 0}
    hits = {tag[0] for li in visible for shape in cell.shapes(li).each_touching(pick)
            if (tag := branches.ownership(shape)) is not None and shape.polygon.inside(point)}
    if not hits:
        mw.message("Unroute Branch: click a visible routed wire or via", 5000)
        return None
    if len(hits) > 1:
        mw.message("Unroute Branch: multiple branches here. Click away from the junction", 5000)
        return None
    try:
        shapes = branches.removable_shapes(layout, cell, hits.pop())
    except branches.UnrouteError as e:
        mw.message("Unroute Branch: " + str(e), 5000)
        return None

    view.transaction("Unroute Branch")
    try:
        view.object_selection = []
        for shape in shapes:
            shape.delete()
    finally:
        view.commit()
    _recheck()
    mw.message("Unroute Branch: removed %d shapes" % len(shapes), 5000)
    return len(shapes)


def grow_small(view):
    """Metal pieces under the minimum area grown to it (``maze.fix_min_area``), one undo step."""
    ctx = _context(view)
    if ctx is None:
        return None
    ly, cell, _, table = ctx
    view.transaction("Grow small metal")
    try:
        fixed, left = maze.fix_min_area(maze.Router(ly, cell, table))
    finally:
        view.commit()
    msg = "Route: %d small pieces of metal grown to the minimum area" % len(fixed)
    if left:
        msg += "; %d could not be (no room): %s" % (len(left), ", ".join("%s at %s" % (n, b.center())
                                                                         for n, b in left[:3]))
    pya.Application.instance().main_window().message(msg, 10000)
    return fixed, left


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
    mode = TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.wiring = None
        self.markers = []
        self.last = None             # the last cursor position
        self.maze_cursor = False
        self.ghost = None            # (connection key, connectivity result, previewed route)
        self.picking_destination = False
        self.destination = None
        self.destination_preview = None

    # -- drawing --------------------------------------------------------------------------------------
    def _clear(self):
        self.markers = []

    def _draw(self, items, ok=True, ghost=False, append=False, width=1):
        """Draw per-layer boxes or polygons in layout coordinates."""
        if not append:
            self._clear()
        for name, box in items:
            m = pya.Marker(self.view)
            m.set(box)
            m.color = COLOURS.get(name, 0xa0a0a0) if ok else 0xff3030
            m.frame_color = m.color
            m.line_width = width
            m.dither_pattern = 3 if ghost else (1 if name in COLOURS else 0)
            if not ok:
                m.line_style = 2
            self.markers.append(m)

    def _status(self, extra=""):
        w = self.wiring
        msg = "Route %s on %s - Ctrl: maze to cursor; click: corner, on %s metal: end; 1-3: layer (0: li); / or B: bend; " \
              "Backspace: back; right click: end; Esc: end and Select" % (w.net or "(no net)", w.layer_name(),
                                                                          w.net or "the net's")
        pya.Application.instance().main_window().message(msg + ("  " + extra if extra else ""), 20000)

    def _preview(self):
        if self.picking_destination:
            return None
        if self.destination is not None:
            return self._show_destination(self.last)
        if self.wiring is not None and self.last is not None:
            leg = self.wiring.preview(self.last, maze=self.maze_cursor)
            self._draw(leg.boxes, leg.ok, ghost=self.maze_cursor)
            return leg
        return None

    # -- wiring ---------------------------------------------------------------------------------------
    def arm_destination(self):
        if self.wiring is None:
            pya.Application.instance().main_window().message("Maze to Destination: start a wire in Route first", 5000)
            return
        self.destination = self.destination_preview = None
        self.picking_destination = True
        self._clear()
        pya.Application.instance().main_window().message("Maze to Destination: click a same-net pad or track", 10000)

    def _cancel_destination(self):
        active = self.picking_destination or self.destination is not None
        self.picking_destination = False
        self.destination = self.destination_preview = None
        if active:
            self.maze_cursor = False
            self._status()
            self._preview()
        return active

    def _at_destination(self, at):
        return at.distance(self.destination[0]) <= self.wiring.r.p * self.wiring.dbu

    def _show_destination(self, at, refresh=False):
        w = self.wiring
        preview = w.maze_to(at, self.destination, finish=self._at_destination(at), refresh=refresh)
        self.destination_preview = (at, preview)
        self._draw(preview.first.boxes if preview.first else (), width=2)
        if preview.continuation:
            self._draw(preview.continuation.boxes, ghost=True, append=True)
        for point, color in ((w._point(*preview.first.path[-1][1:]).to_dtype(w.dbu)
                              if preview.first else at, 0xff4f30 if not preview.first else 0xffd000),
                             (w._point(*preview.continuation.path[-1][1:]).to_dtype(w.dbu)
                              if preview.continuation else self.destination[0],
                              0xff4f30 if preview.message else 0xffd000)):
            marker = pya.Marker(self.view)
            marker.set(pya.DBox(point, point))
            marker.vertex_size = 8
            marker.color = marker.frame_color = color
            self.markers.append(marker)
        if preview.message:
            pya.Application.instance().main_window().message("Maze to Destination: " + preview.message, 4000)
        return preview

    def _destination_click(self, at):
        w = self.wiring
        mw = pya.Application.instance().main_window()
        if self.picking_destination:
            try:
                self.destination = w.destination_at(at)
            except maze.NoRoute as error:
                mw.message("Maze to Destination: " + str(error), 5000)
                return
            self.picking_destination = False
            mw.message("Maze to Destination: click to place a leg, or click the destination to finish", 10000)
            self._show_destination(at)
            return

        previous = self.destination_preview
        preview = self._show_destination(at, refresh=True)
        leg = preview.first
        if leg is None:
            return
        if previous and previous[0].distance(at) <= w.dbu:
            former = previous[1].first
            if former is None or not _same_geometry(former, leg):
                mw.message("Maze preview updated. Click again to place the leg", 5000)
                return
        if len(leg.path) > 1:
            self.view.transaction("Place maze leg")
            try:
                w.commit_leg(leg)
            finally:
                self.view.commit()
            if not leg.finish:
                _recheck()
                self._show_destination(at, refresh=True)
        if leg.finish:
            self.stop()
            mw.message("Route: wire done", 6000)

    def start(self, p):
        ctx = _context(self.view)
        if ctx is None:
            return False
        from sdl.check import port_terminals

        from .interactive import Wiring
        ly, cell, sidecar, table = ctx
        terms = maze.net_terminals(ly, cell, sidecar, table)
        for terminal in port_terminals(ly, cell, set(sidecar.get("ports", ())), table):
            terms.setdefault(terminal.name, []).append(terminal)
        try:
            self.wiring = Wiring(maze.Router(ly, cell, table), p, terms)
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
            leg = self.wiring.commit(p, maze=self.maze_cursor)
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
        self.picking_destination = False
        self.destination = self.destination_preview = None
        self._clear()
        _recheck()

    # -- events ---------------------------------------------------------------------------------------
    def mouse_moved_event(self, p, buttons, prio):
        if not prio:
            return False
        self.last = p
        self.maze_cursor = bool(buttons & pya.ButtonState.ControlKey)
        if self.wiring is not None:
            self._preview()
            return True
        if buttons & pya.ButtonState.ControlKey:
            self._ghost(p)
        elif self.ghost is not None:
            self.ghost = None
            self._clear()
        return False

    def _ghost(self, p, commit=False):
        """Preview a flight line, or validate and insert the geometry shown on hover."""
        s = _sdl()
        ctx = _context(self.view)
        if ctx is None:
            self.ghost = None
            self._clear()
            return
        cv = self.view.active_cellview()
        context = (id(self.view), cv.index(), cv.cell.cell_index())
        res = s.check(show_browser=False) if commit or s.last_context != context else s.last
        hit = _nearest_flight(res, p) if res and res.pairs else None
        if hit is None or hit[0] > self.view.box().width() * PICK:
            self.ghost = None
            self._clear()
            return
        _, net, a, b, fp, fq = hit
        key = (context, net, a, b)
        previous = self.ghost
        if not commit and previous and previous[0] == key and previous[1] is res:
            return
        ly, cell, _, table = ctx
        self.ghost = None
        self._clear()
        try:
            route = maze.Router(ly, cell, table).route(a, b, net, focus=(fp, fq))
        except maze.NoRoute as e:
            s.mw.message("Route: %s" % e, 3000)
            return
        if commit and not route.violations:
            if previous is None or (previous[0] == key and _same_geometry(previous[2], route)):
                shown = previous[2] if previous else route

                def insert(ly, cell, sidecar, table):
                    shown.insert(ly, cell, table)
                    return [shown], []

                _run(self.view, "Route %s" % net, insert)
                return
            s.mw.message("Route changed. Ctrl+click again to accept the updated preview.", 4000)
        self.ghost = (key, res, route)
        self._draw([(n, poly.to_dtype(ly.dbu)) for n, reg in route.shapes.items()
                    for poly in reg.each()], ok=not route.violations, ghost=True)
        for point in route.landings:
            marker = pya.Marker(self.view)
            marker.set(pya.DBox(point, point))
            marker.vertex_size = 8
            marker.color = marker.frame_color = 0xffd000
            self.markers.append(marker)

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            if self.wiring is not None:
                if not self._cancel_destination():
                    self.stop()
                return True
            return False
        if not buttons & pya.ButtonState.LeftButton:
            return False
        self.last = p
        self.maze_cursor = bool(buttons & pya.ButtonState.ControlKey)
        if self.wiring is not None:
            if self.picking_destination or self.destination is not None:
                self._destination_click(p)
            else:
                self.corner(p)
        elif buttons & pya.ButtonState.ControlKey:
            self._ghost(p, commit=True)
        elif buttons & pya.ButtonState.ShiftKey:
            self.ghost = None
            self._clear()
            click(self.view, p, whole_net=True)
        else:
            self.ghost = None
            self._clear()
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
            if not self._cancel_destination():
                self.stop()
            return True
        else:
            return False
        self._preview()
        return True

    def drag_cancel(self):
        """Esc (Edit > Cancel): KLayout ends the wire and returns to Select, as with its own drawing tools."""
        if not self._cancel_destination():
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
        icon = os.path.join(os.path.dirname(__file__), "route.png")
        self.register(-1000, TOOL, "Route", icon)

    def create_plugin(self, manager, root, view):
        p = RoutePlugin(view)
        _plugins.append(p)
        return p


class UnroutePlugin(pya.Plugin):
    mode = UNROUTE_TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view

    def activated(self):
        self.set_cursor(pya.Cursor.Cross)
        pya.Application.instance().main_window().message("Unroute Branch: click a wire or via. Esc: Select", 10000)

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            self.view.switch_mode("select")
        elif buttons & pya.ButtonState.LeftButton:
            unroute_branch(self.view, p)
        else:
            return False
        return True

    def key_event(self, key, buttons):
        if key != KEY_ESCAPE:
            return False
        self.view.switch_mode("select")
        return True


class UnrouteFactory(pya.PluginFactory):
    def __init__(self):
        super().__init__()
        self.has_tool_entry = True
        self.register(-999, UNROUTE_TOOL, "Unroute")

    def create_plugin(self, manager, root, view):
        plugin = UnroutePlugin(view)
        _plugins.append(plugin)
        return plugin


_plugins = []


def plugin_of(view, mode=TOOL):
    """The plugin KLayout made for this mode and view, or None."""
    return next((p for p in reversed(_plugins) if p.view is view and p.mode == mode), None)


def maze_to_destination(view):
    plugin = plugin_of(view)
    if plugin is None or view.mode_name() != TOOL:
        pya.Application.instance().main_window().message("Maze to Destination: start a wire in Route first", 5000)
        return
    plugin.arm_destination()


_factory = None
_unroute_factory = None
_move_factory = None
actions = {}


def install():
    """The Route tool and the menu items (after sdl.ui's)."""
    from .move_ui import TOOL as MOVE_TOOL, MoveFactory

    global _factory, _unroute_factory, _move_factory
    s = _sdl()
    if s is None or _factory is not None:
        return _factory
    _factory = RouteFactory()
    _unroute_factory = UnrouteFactory()
    _move_factory = MoveFactory(_plugins)
    mw = pya.Application.instance().main_window()
    menu = mw.menu()
    for name, title, shortcut, cb in (("route_all", "Route all flight lines", "Ctrl+Alt+R", route_all),
                                      ("maze_destination", "Maze to Destination", None, maze_to_destination),
                                      ("unroute_branch", "Unroute Branch", None, lambda view: view.switch_mode(UNROUTE_TOOL)),
                                      ("move_routed", "Move with Routing", None, lambda view: view.switch_mode(MOVE_TOOL)),
                                      ("route_ports", "Label ports", None, label),
                                      ("route_area", "Grow small metal to minimum area", None, grow_small)):
        a = pya.Action()
        a.title = title
        if shortcut:
            a.shortcut = shortcut
        a.on_triggered = (lambda f: lambda: f(mw.current_view()) if mw.current_view() else None)(cb)
        menu.insert_item("tools_menu.sdl.end", name, a)
        actions[name] = a
    return _factory
