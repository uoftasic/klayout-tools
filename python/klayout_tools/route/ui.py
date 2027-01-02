"""Click-and-route in the KLayout GUI (roadmap Phase 5.3), on top of Tools >
Schematic-driven layout (``sdl.ui``), whose connectivity check draws the
flight lines.

The "Route" tool (toolbar) wires by hand, Altium-style
(``route.interactive.Wiring``):

* click on metal: a wire starts there, on that piece's net and layer;
* move: the wire follows the cursor from the last fixed point with one 90
  degree bend (round a wall if the bend can't be legal); red: only the part
  up to the wall is legal;
* A (RTE-20): 45 degree bends instead, and back: a straight run and a 45 degree stretch (/ or B: the stretch first);
* while a wire is drawn, the area its metal may not enter on its layer is shaded (``route.halo``), and a wire stopped
  by a wall shows the gap with its value;
* click: fixes that corner (the leg is inserted, one undo step); a click on
  another point on the net's metal (any layer) ends the wire there, with vias down
  or up as needed;
* V, Shift+V (RTE-18): fixes the corner at the cursor with a via there and goes on one metal up or down;
* 1, 2, 3 (0: li): the next leg on that metal, through the via stack at the
  last corner; / or B: the bend the other way round; Backspace: takes the
  last leg back; right click: ends the wire, staying in the tool; Esc: ends
  it and returns to Select, as KLayout's own drawing tools do (Space, +, -
  keep their meaning);
* Ctrl+click on a flight line: the router routes that connection (holding
  Ctrl shows it first); Shift+click: every flight line of its net;
* Net rules... (``rules_ui``): width, spacing and cuts by net (RTE-7), which every command here that routes follows.
* Shield a net... (``shield_ui``): metal of a quiet net on both sides of a net's wires (RTE-7).
* [ and ]: the wire width (RTE-11), one step down or up the ``interactive.WIDTHS``
  ladder from the layers' minimum, for the wire being drawn and for the router
  (Ctrl+click, Shift+click, Route all); "Route width..." sets it to any value.

Menu: "Route all flight lines" (Ctrl+Alt+R), "Route width..." (the width every route is drawn at), "Routing
order..." (priority groups: which nets Route all routes first, ``route.priority``), "Unroute branch" (click a
route branch to remove it), "Remove stubs" (dead-end routing, route.stubs), "Label ports" (a label and pin
for each schematic port on its net's metal, for LVS), "Grow small metal to
minimum area" (pads no wire landed on, such as the second gate contact of a
gf180mcuD pfet_03v3).

After each wire, route or menu action the connectivity check runs, so routed
flight lines disappear. ``click``, ``route_all``, ``label`` and the plugin's
event methods are what tests/gui drives.
"""

import os

import pya

from klayout_tools.core import actions as core_actions, colours, edits
from klayout_tools.core.busy import working

from klayout_tools.schematic.check import routing_layers
from klayout_tools.schematic.constraints import ConstraintError
from . import branches, maze, shade, stubs
from . import nets as route_nets
from .settings import (route_width, set_route_width, set_slanted_bends,  # noqa: F401 (part of this module's API)
                       slanted_bends)

TOOL = "klayout_tools_route"
UNROUTE_TOOL = "klayout_tools_unroute"
PICK = 0.02           # a click picks flight lines within this fraction of the visible width
GHOST_MAX_CELLS = 4_000_000   # grid cap for interactive Ctrl-hover flight-line previews
GHOST_LIMIT = 60_000          # A* expansion cap for Ctrl-hover flight-line previews


def _ghost_failure(reason):
    """The status line for a Ctrl-hover preview that found no route: a capped search is not a refusal."""
    if reason == "search limit reached":
        return "Route: no preview within the hover search limit; Ctrl+click searches further"
    return "Route: %s" % reason


_schematic_ui = None        # the schematic-driven layout UI (schematic.ui.SdlUI), given by install()


def _width_text(width=None):
    width = route_width() if width is None else width
    return "width %g um" % width if width else "minimum width"


def ask_route_width(view):
    """Ask for the route width (0: each layer's minimum)."""
    value = pya.InputDialog.ask_double_ex("Route width", "Wire width for Route and Route all, um (0: each layer's "
                                          "minimum; snapped up to the manufacturing grid):",
                                          route_width() or 0.0, 0.0, 100.0, 3)
    if value is None:
        return None
    set_route_width(value)
    plugin = plugin_of(view)
    if plugin is not None and plugin.wiring is not None:
        plugin.wiring.set_width(route_width())
        plugin._status()
    pya.Application.instance().main_window().message("Route: %s" % _width_text(), 5000)
    return route_width()


def _bend_text(wiring=None):
    if not slanted_bends():
        return "90 degree bends"
    if wiring is not None and not wiring.can_slant():
        return "90 degree bends (all %s allows)" % wiring.layer_name()
    return "45 degree bends"


def _sdl():
    return _schematic_ui


def _context(view, quiet=False):
    """(layout, cell, sidecar, table) of the view's cell, or None without a schematic link (said in the status
    bar unless ``quiet``)."""
    from klayout_tools import pdk as pdk_rules
    s = _sdl()
    cv = view.active_cellview()
    if s is None or cv.cell is None:
        return None
    ln = s.session.link(cv.layout(), cv.filename() or None, cv.cell)
    if ln is None:
        if quiet:
            return None
        pya.Application.instance().main_window().message(
            "Route: this cell has no schematic link (Import schematic first)", 5000)
        return None
    return cv.layout(), cv.cell, ln["sidecar"], pdk_rules.get(ln["pdk"])


def _how(view, sidecar, table):
    """How the router draws in the view's cell: the route width, the nets' own rules (the constraint file's net classes,
    RTE-7) and the layout's metals, as keywords of ``maze.Router``. ValueError when the constraint file has mistakes."""
    from . import rules
    cv = view.active_cellview()
    ln = _sdl().session.link(cv.layout(), cv.filename() or None, cv.cell)
    return dict(width=route_width(), rules=rules.of_layout(sidecar, ln.get("layout") or cv.filename() or None),
                taper=True, layers=routing_layers(sidecar, table))


def _narrow_text(routes):
    """Where wires are under their rule, for the report: "VDD 3.1 of 24 um and 2 of 8 vias", or nothing."""
    by_net = {}
    for r in routes:
        if r.narrow or r.single:
            by_net.setdefault(r.net, [])
    for r in routes:
        if r.net in by_net:
            by_net[r.net].append(r)
    parts = []
    for net, rs in sorted(by_net.items()):
        wire, vias = sum(r.narrow for r in rs), sum(r.single for r in rs)
        bits = (["%.1f of %.1f um" % (wire, sum(r.length for r in rs))] if wire >= 0.05 else []) + (
            ["%d of %d vias" % (vias, sum(r.vias for r in rs))] if vias else [])
        if bits:
            parts.append("%s %s" % (net, " and ".join(bits)))
    more = ", and %d nets more" % (len(parts) - 4) if len(parts) > 4 else ""
    return "under their width, spacing or cuts for lack of room: %s%s" % (", ".join(parts[:4]), more) if parts else ""


def _dist(p, a, b):
    """Distance from DPoint p to the segment a-b."""
    e = pya.DEdge(a, b)
    if e.is_degenerate():
        return p.distance(a)
    t = max(0.0, min(1.0, ((p.x - a.x) * (b.x - a.x) + (p.y - a.y) * (b.y - a.y)) / e.sq_length()))
    return p.distance(pya.DPoint(a.x + t * (b.x - a.x), a.y + t * (b.y - a.y)))


def _report(view, routes, failed, note=""):
    msg = "Route: %d routed" % len(routes)
    if routes:
        msg += " (%.1f um, %d vias)" % (sum(r.length for r in routes), sum(r.vias for r in routes))
    bad = [r for r in routes if r.violations]
    if bad:
        msg += "; %d with DRC issues (%s)" % (len(bad), bad[0].violations[0][0])
    if failed:
        msg += "; %d not routed: %s" % (len(failed), "; ".join("%s: %s" % f for f in failed[:3]))
    narrow = _narrow_text(routes)
    msg += "; " + narrow if narrow else ""
    msg += note
    pya.Application.instance().main_window().message(msg, 10000)
    return msg


def show_layers(view):
    """Add the metals and cuts that hold shapes in the view's cell but have no entry in its layer panel: a wire on a
    metal the layout did not use before would be there and not be seen (a view opened without the PDK's layer file).
    Called inside an edit's transaction: changed outside one, the layer list makes KLayout drop the undo history."""
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import pdk as core_pdk
    cv = view.active_cellview()
    pdk = core_pdk.current(cv)
    if pdk not in pdk_rules.NAMES:
        return []
    table, layout = pdk_rules.get(pdk), cv.layout()
    shown = set()
    it = view.begin_layers()
    while not it.at_end():
        node = it.current()
        if not node.has_children() and node.cellview() in (-1, cv.index()):
            shown.add((node.source_layer, node.source_datatype))
        it.next()
    added = []
    if (-1, -1) in shown:                    # an entry for every layer (*/*)
        return added
    for name in (n for metal, cut, _, _ in table.stack for n in (metal, cut) if n):
        layer = tuple(table.layer(name))
        li = layout.find_layer(*layer)
        if li is None or layer in shown or cv.cell.bbox_per_layer(li).empty():
            continue
        node = pya.LayerPropertiesNode()
        node.source = "%d/%d@%d" % (layer + (cv.index() + 1,))
        node.name = name
        node.frame_color = node.fill_color = COLOURS.get(name, 0x808080)
        node.dither_pattern = 5
        view.insert_layer(view.end_layers(), node)
        added.append(name)
    return added


def _run(view, title, work, note=lambda: ""):
    """``work(layout, cell, sidecar, table)`` -> ([Route], failed) as one undo step, then the check; ``note()``
    is added to the report."""
    ctx = _context(view)
    if ctx is None:
        return None
    view.transaction(title)
    try:
        with working(title):
            routes, failed = work(*ctx)
        show_layers(view)
    except ConstraintError as e:
        _bad_rules(e)
        return None
    finally:
        view.commit()
    _sdl().check(show_browser=False)
    _report(view, routes, failed, note())
    return routes, failed


def _bad_rules(error):
    """Nothing is routed by rules that can't be read: a thin supply wire would go unnoticed."""
    pya.Application.instance().main_window().message("Route: nothing routed, the constraint file has mistakes: %s" % (
        "; ".join(error.problems)), 15000)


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
            return maze.route_opens(ly, cell, sidecar, table, nets=[net], **_how(view, sidecar, table))
        try:
            return [maze.router_of(ly, cell, sidecar, table, **_how(view, sidecar, table)).route(
                a, b, net, insert=True, focus=(p, q))], []
        except maze.NoRoute as e:
            return [], [(net, str(e))]

    return _run(view, "Route %s" % net, work)


def route_all(view):
    """Route every flight line; when none is left, grow the pads no route landed on (a MOS gate contact, a via
    pad) to the minimum area in the same undo step (``maze.fix_min_area``), as Grow small metal does. Only now,
    not at import: the grown metal is in the top cell and would not follow a device that is moved."""
    grown = []

    def work(ly, cell, sc, t):
        routes, failed = maze.route_opens(ly, cell, sc, t, **_how(view, sc, t))
        if not failed:
            fixed, left = maze.fix_min_area(maze.Router(ly, cell, t))
            grown.extend(fixed)
            grown.extend(None for _ in left)        # pieces with no room, reported below
        return routes, failed

    def note():
        fixed = [g for g in grown if g is not None]
        left = len(grown) - len(fixed)
        text = "; %d small pads grown to the minimum area" % len(fixed) if fixed else ""
        return text + ("; %d small pads have no room to grow (Grow small metal lists them)" % left if left else "")

    return _run(view, "Route all flight lines" + (" at %g um" % route_width() if route_width() else ""), work, note)


def net_rules(view, exec_dialog=True):
    """The Net rules dialog (``rules_ui``): the width, spacing and via cuts of the nets, by class. Kept in
    ``_rules_widgets``."""
    from klayout_tools.schematic import constraints

    from . import rules_ui
    global _rules_widgets
    ctx = _context(view)
    if ctx is None:
        return None
    cv = view.active_cellview()
    ln = _sdl().session.link(cv.layout(), cv.filename() or None, cv.cell)
    path = constraints.place(ctx[2], ln.get("layout") or cv.filename() or None)
    if path is None:
        pya.Application.instance().main_window().message("Net rules: the link names no schematic file", 8000)
        return None
    try:
        _rules_widgets = rules_ui.dialog(view, ctx[2], path, exec_dialog)
    except ConstraintError as e:
        if exec_dialog:
            pya.MessageBox.warning("Net rules", "%s has mistakes, correct them there first:\n\n%s" % (
                path, "\n".join(e.problems)), pya.MessageBox.Ok)
        _rules_widgets = None
    return _rules_widgets


def routing_order(view, exec_dialog=True):
    """The Routing order dialog (``route.priority``): the link's nets, unassigned on the left, priority groups on
    the right like a layer list (group 1 is routed first by Route all). Select nets and make them the top
    priority, a new group below, or add them to the selected group; move groups up and down; send nets back.
    OK stores the groups in the link. ``exec_dialog=False`` builds it and leaves it to the caller
    (``_order_widgets``)."""
    from . import priority as prio
    global _order_widgets
    ctx = _context(view)
    if ctx is None:
        return None
    _, cell, sc, _ = ctx
    groups = prio.groups(sc)
    every = prio.nets(sc)
    mw = pya.Application.instance().main_window()
    dialog = pya.QDialog(mw)
    dialog.setWindowTitle("Routing order · %s" % cell.name)
    dialog.resize(620, 440)
    column = pya.QVBoxLayout(dialog)
    note = pya.QLabel("Route all routes priority 1 first, then 2, and so on, then the unassigned nets; within a "
                      "group, the shortest flight line first.", dialog)
    note.setWordWrap(True)
    column.addWidget(note)
    body = pya.QWidget(dialog)
    row = pya.QHBoxLayout(body)
    pool = pya.QListWidget(body)
    pool.setSelectionMode(pya.QAbstractItemView.ExtendedSelection)
    middle = pya.QWidget(body)
    buttons = pya.QVBoxLayout(middle)
    tree = pya.QTreeWidget(body)
    tree.setHeaderLabels(["Priority groups"])
    tree.setSelectionMode(pya.QAbstractItemView.ExtendedSelection)
    row.addWidget(pool)
    row.addWidget(middle)
    row.addWidget(tree)
    column.addWidget(body)

    def refresh():
        assigned = {n.upper() for g in groups for n in g}
        pool.clear()
        for n in every:
            if n.upper() not in assigned:
                pool.addItem(n)
        tree.clear()
        for i, g in enumerate(groups):
            item = pya.QTreeWidgetItem(tree)
            item.setText(0, "Priority %d" % (i + 1))
            for n in g:
                pya.QTreeWidgetItem(item).setText(0, n)
            item.setExpanded(True)

    def picked_nets():
        return [it.text for it in pool.selectedItems()]

    def picked_tree():
        """(group indices, [(group index, net)]) selected on the right."""
        whole, nets = [], []
        for it in tree.selectedItems():
            parent = it.parent()
            if parent is None:
                whole.append(tree.indexOfTopLevelItem(it))
            else:
                nets.append((tree.indexOfTopLevelItem(parent), it.text(0)))
        return sorted(set(whole)), nets

    def new_group(at):
        nets = picked_nets()
        if nets:
            groups.insert(at if at >= 0 else len(groups), nets)
            refresh()

    def add_to_group():
        whole, nets = picked_tree()
        target = whole[0] if whole else (nets[0][0] if nets else None)
        if target is None or not picked_nets():
            mw.message("Routing order: select nets on the left and a group on the right", 5000)
            return
        groups[target].extend(picked_nets())
        refresh()

    def move(step):
        whole, nets = picked_tree()
        idx = whole[0] if whole else (nets[0][0] if nets else None)
        if idx is None or not 0 <= idx + step < len(groups):
            return
        groups[idx], groups[idx + step] = groups[idx + step], groups[idx]
        refresh()
        tree.topLevelItem(idx + step).setSelected(True)

    def unassign():
        whole, nets = picked_tree()
        for gi, n in nets:
            if gi not in whole and n in groups[gi]:
                groups[gi].remove(n)
        for gi in reversed(whole):
            groups.pop(gi)
        groups[:] = [g for g in groups if g]
        refresh()

    actions = (("Top priority →", lambda: new_group(0)), ("New group below →", lambda: new_group(-1)),
               ("Add to group →", add_to_group), ("Move group up", lambda: move(-1)),
               ("Move group down", lambda: move(1)), ("← Unassign", unassign))
    for label, callback in actions:
        button = pya.QPushButton(label, middle)
        button.clicked = lambda *_, callback=callback: callback()
        buttons.addWidget(button)
    buttons.addStretch(1)

    def accept():
        try:
            prio.set_groups(sc, groups)
        except ValueError as exc:
            pya.MessageBox.warning("Routing order", str(exc), pya.MessageBox.Ok)
            return None
        mw.message("Routing order: %d priority group(s); Route all routes them first." % len(groups), 8000)
        dialog.accept()
        return list(groups)

    bar = pya.QWidget(dialog)
    brow = pya.QHBoxLayout(bar)
    brow.addStretch(1)
    for label, callback in (("Cancel", dialog.reject), ("OK", accept)):
        button = pya.QPushButton(label, bar)
        button.clicked = lambda *_, callback=callback: callback()
        brow.addWidget(button)
    column.addWidget(bar)
    refresh()
    _order_widgets = dict(dialog=dialog, pool=pool, tree=tree, groups=groups, new_group=new_group,
                          add_to_group=add_to_group, move=move, unassign=unassign, accept=accept)
    if exec_dialog:
        dialog.exec_()
    return dialog


_order_widgets = None


def _branch_at(view, at, title):
    """The route branch under ``at`` (one visible wire or via), or None with a message saying why."""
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
        mw.message("%s: click a visible routed wire or via" % title, 5000)
        return None
    if len(hits) > 1:
        mw.message("%s: multiple branches here. Click away from the junction" % title, 5000)
        return None
    return hits.pop()


def unroute_branch(view, at):
    """Remove the branch under the cursor in one undo step."""
    mw = pya.Application.instance().main_window()
    branch = _branch_at(view, at, "Unroute branch")
    if branch is None:
        return None
    cv = view.active_cellview()
    layout, cell = cv.layout(), cv.cell
    try:
        shapes = branches.removable_shapes(layout, cell, branch)
    except branches.UnrouteError as e:
        mw.message("Unroute branch: " + str(e), 5000)
        return None

    view.transaction("Unroute branch")
    try:
        view.object_selection = []
        for shape in shapes:
            shape.delete()
    finally:
        view.commit()
    _recheck()
    mw.message("Unroute branch: removed %d shapes" % len(shapes), 5000)
    return len(shapes)


def unroute_connection(view, at):
    """Remove the stretch of routing under the cursor between its two nearest junctions (RTE-12,
    ``route.unroute``), in one undo step, whatever order its branches were drawn in."""
    from . import unroute
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    ly, cell, sidecar, table = ctx
    view.transaction("Unroute connection")
    try:
        view.object_selection = []
        got = unroute.connection(ly, cell, table, at, sidecar)
    except unroute.NoConnection as e:
        mw.message("Unroute connection: %s" % e, 5000)
        return None
    finally:
        view.commit()
    _recheck()
    mw.message("Unroute connection: removed %s" % ", ".join("%.2f um2 of %s" % (a, n) for n, a in sorted(got.items())),
               5000)
    return got


def unroute_mode(view, what):
    """Enter the Unroute tool for a branch per click ("branch") or a connection per click ("connection")."""
    _unroute_what["mode"] = what
    view.switch_mode(UNROUTE_TOOL)
    plugin = plugin_of(view, UNROUTE_TOOL)
    if plugin is not None:
        plugin.activated()


def _unroute(view, title, nets_of):
    """Remove every branch on the nets ``nets_of(layout, cell, sidecar, table)`` names, in one undo step."""
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    names = nets_of(*ctx)
    if not names:
        return None
    view.transaction(title)
    try:
        view.object_selection = []
        removed, kept = route_nets.unroute_nets(*ctx, names)
    finally:
        view.commit()
    _recheck()
    msg = "%s: %s: removed %d branches" % (title, ", ".join(names), len(removed))
    if kept:
        msg += "; %d kept (%s)" % (len(kept), kept[0][1])
    mw.message(msg, 10000)
    return removed, kept


def unroute_net(view, at):
    """Shift+click in Unroute: remove every branch of the net under the cursor (and of a net shorted to it)."""
    mw = pya.Application.instance().main_window()
    branch = _branch_at(view, at, "Unroute Net")
    if branch is None:
        return None

    def nets_of(ly, cell, sc, t):
        found = route_nets.nets_at(ly, cell, sc, t, branch)
        if not found:
            mw.message("Unroute Net: this wire is on no schematic net", 5000)
        return found
    return _unroute(view, "Unroute Net", nets_of)


def remove_stubs(view, at=None, reach=5.0):
    """Remove dead-end routing (``route.stubs``) in one undo step: router-drawn metal and vias that connect
    nothing, as a move with routing can leave. With ``at`` (Ctrl+click in Unroute) only within ``reach`` um of
    it, else in the whole cell."""
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    window = pya.DBox(at, at).enlarged(reach, reach) if at is not None else None
    view.transaction("Remove stubs")
    try:
        view.object_selection = []
        n = stubs.remove(*ctx, window=window)
    finally:
        view.commit()
    _recheck()
    mw.message("Remove stubs: %s" % ("removed %d dead-end shapes" % n if n else "no dead-end routing found"),
               5000)
    return n


def adopt_wiring(view, quiet=False):
    """Make wiring the Route tool did not draw (a design script's, or drawn by hand) the router's own
    (``branches.adopt``), so Move with routing, Unroute branch and Remove stubs work on it; one undo step.
    Returns the number of branches made."""
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    layout, cell, _, table = ctx
    view.transaction("Make wiring editable")
    try:
        made = branches.adopt(layout, cell, table)
    finally:
        view.commit()
    if made or not quiet:
        mw.message("Make wiring editable: %s" % ("%d branches of existing wiring can now be moved and unrouted"
                                                 % made if made else "all wiring is already editable"), 8000)
    return made


def reconnect_rings(view):
    """Tie every guard ring the connectivity check finds floating back to its net (``route.rings``), in one
    undo step."""
    from . import rings
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    view.transaction("Reconnect floating rings")
    try:
        view.object_selection = []
        tied, failed = rings.reconnect(*ctx)
    finally:
        view.commit()
    _recheck()
    if not tied and not failed:
        msg = "no floating guard rings"
    else:
        msg = "; ".join(["tied " + t for t in tied] + ["%s not tied: %s" % f for f in failed])
    mw.message("Reconnect floating rings: " + msg, 10000)
    return tied, failed


def reconnect_changed(view):
    """Repair the wiring of the devices whose contacts moved when they were drawn again (``route.refit``): the selected
    ones, or with none selected those whose wires no longer fit. One undo step. Returns the ``refit.Report``."""
    from . import refit
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    title = "Reconnect changed devices"
    names = [n for n in _sdl().selected_names(view, view.active_cellview()) if n in ctx[2]["instances"]]
    view.transaction(title)
    try:
        view.object_selection = []
        with working(title):
            how = {k: v for k, v in _how(view, ctx[2], ctx[3]).items() if k in ("width", "rules")}
            rep = refit.refit(*ctx, names, **how) if names else refit.refit_changed(*ctx, **how)
        show_layers(view)
    except ConstraintError as e:
        _bad_rules(e)
        return None
    finally:
        view.commit()
    _recheck()
    mw.message("%s: %s" % (title, refit.describe(rep)), 15000)
    return rep


def unroute_shorted(view):
    """The ECO rip-up: remove the routing of every net the connectivity check finds shorted (what a changed
    schematic broke), so Route all can route them again."""
    from klayout_tools.schematic import check
    mw = pya.Application.instance().main_window()

    def nets_of(ly, cell, sc, t):
        found = route_nets.shorted_nets(check.check(ly, cell, sc, t))
        if not found:
            mw.message("Unroute shorted nets: no shorts", 5000)
        return found
    return _unroute(view, "Unroute shorted nets", nets_of)


def fix_antennas(view):
    """Draw a jump to the metal above next to every gate whose antenna ratio is too high (``route.jumps``), in one
    undo step; with wires selected, only on their nets. Returns (jumps, failed) as ``jumps.repair`` does."""
    from . import jumps
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    layout, cell, _, table = ctx
    within = {}
    for o in view.object_selection:
        if o.is_cell_inst() or o.cv_index != view.active_cellview().index():
            continue
        info = layout.get_info(o.layer)
        name = table.layer_name((info.layer, info.datatype))
        if name is not None and not o.shape.is_text():
            within.setdefault(name, pya.Region()).insert(o.shape.polygon.transformed(o.trans()))
    view.transaction("Fix antennas")
    try:
        view.object_selection = []
        done, failed = jumps.repair(layout, cell, table, within or None)
        show_layers(view)
    finally:
        view.commit()
    _recheck()
    if not done and not failed:
        msg = "every gate is within its antenna limits" + (" on the selected wires" if within else "")
    else:
        msg = "; ".join((["%d jump%s drawn (%s)" % (len(done), "" if len(done) == 1 else "s", ", ".join(
            "%s over %s at (%.1f, %.1f) um" % (p.over, p.metal, p.at.x, p.at.y) for p in done[:3]))] if done else [])
            + ["%s: %s" % (a.describe(), why) for a, why in failed[:3]])
    mw.message("Fix antennas: " + msg, 15000)
    return done, failed


def shield_net(view, exec_dialog=True):
    """The "Shield a net" dialog (``shield_ui``): metal of a quiet net beside a net's wires. Kept in ``_shield_widgets``."""
    from klayout_tools.schematic import constraints

    from . import shield, shield_ui
    global _shield_widgets
    mw = pya.Application.instance().main_window()
    ctx = _context(view)
    if ctx is None:
        return None
    cv = view.active_cellview()
    ln = _sdl().session.link(cv.layout(), cv.filename() or None, cv.cell)
    try:
        how = _how(view, ctx[2], ctx[3])
        path = constraints.for_layout(ctx[2], ln.get("layout") or cv.filename() or None)
        entries = shield.of_constraints(constraints.load(path)) if path else []
    except ConstraintError as e:
        _bad_rules(e)
        return None

    def apply(what, value):
        if what == "remove":
            n = shield_ui.take_out(view, ctx, value)
            _recheck()
            mw.message("Shield: %d shapes of %s's shield removed" % (n, value), 8000)
            return n
        with working(shield_ui.TITLE):
            done, failed = shield_ui.draw(view, ctx, value, how)
        show_layers(view)
        _recheck()
        mw.message(shield_ui.report(done, failed), 15000)
        return done, failed

    _shield_widgets = shield_ui.dialog(view, ctx, entries, apply, exec_dialog)
    return _shield_widgets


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
        "Route: %d ports labelled%s" % (len(got), "; not connected to a labelled pin, or no metal yet: " + ", ".join(missing) if missing else ""), 8000)
    return got


def _recheck():
    edits.happened()
    s = _sdl()
    if s is not None:
        s.check(show_browser=False)


# preview colours per routing layer (the rest grey); illegal (cut short) legs are drawn red and dashed
COLOURS = {"li": 0x9f6fff, "met1": 0x2f8fff, "met2": 0xff4fd0, "met3": 0x2fbf5f, "met4": 0xffa020,
           "metal1": 0x2f8fff, "metal2": 0xff4fd0, "metal3": 0x2fbf5f, "metal4": 0xffa020}
LABEL_PX, LABEL_CHAR_PX = 14, 8              # the height of the text beside the cursor, the width of a character


def _label(view, text, at, away=None, clear=0.0):
    """A Marker with ``text`` beside ``at`` (DPoint), on the side away from the vector ``away`` and ``clear`` um off it:
    black, or white where the view's background is dark, with an outline in the background's colour that keeps it
    readable over a drawing."""
    px = view.box().width() / max(view.viewport_width(), 1)              # um
    right, up = away is None or away.x <= 0, away is None or away.y <= 0
    x = at.x + clear + 8 * px if right else at.x - clear - (len(text) * LABEL_CHAR_PX + 8) * px
    y = at.y + clear + 6 * px if up else at.y - clear - (LABEL_PX + 6) * px
    m = pya.Marker(view)
    m.set_text(pya.DText(text, pya.DTrans(x, y), LABEL_PX * px, -1))
    m.color = m.frame_color = colours.contrast(view)
    m.halo, m.vertex_size, m.text_frame_enabled = 1, 0, False
    return m


GAP_COLOUR = 0xd02020                        # the gap at a wall
# keys while wiring, all unbound in KLayout's default shortcuts (tests/gui checks): the digits pick the layer
# (metal n, 0 for li), / or B flips the bend, Backspace takes a leg back. Esc is KLayout's Edit > Cancel, which
# reaches the tool as drag_cancel.
KEY_DIGITS = {0x30 + n: n for n in range(10)}
KEY_FLIP = (0x2f, 0x42)                              # / B
KEY_BENDS = 0x41                                     # A
KEY_BACKSPACE, KEY_ESCAPE = 0x01000003, 0x01000000
_unroute_what = {"mode": "branch"}       # what a plain click takes in the Unroute tool: "branch" or "connection"
KEY_NARROWER, KEY_WIDER = 0x5b, 0x5d                 # [ ]
KEY_VIA = 0x56                                       # V, Shift+V
KEYS_USED = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "/", "B", "A", "Backspace", "[", "]", "V", "Shift+V"]


def gap_markers(view, gap, clear=0.0):
    """[Marker]: a ``halo.Gap`` as a line between the two shapes, with its value beside the first, ``clear`` um off."""
    line = pya.Marker(view)
    line.set(gap.edge)
    line.line_width, line.vertex_size = 2, 4
    line.color = line.frame_color = GAP_COLOUR
    return [line, _label(view, gap.text, gap.edge.p1, gap.edge.d(), clear)]


class RoutePlugin(pya.Plugin):
    mode = TOOL

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.wiring = None
        self._wiring_cell = None
        self.markers = []
        self.halo = []               # the shading of where the wire's metal may not go (``_draw_halo``)
        self.halo_key = None         # the wire, grid and layer it was drawn for
        self.last = None             # the last cursor position
        self.maze_cursor = False
        self.ghost = None            # (connection key, connectivity result, previewed route)
        self.ghost_failed = None     # (connection key, connectivity result, error message)
        self.picking_destination = False
        self.destination = None
        self.destination_preview = None

    # -- drawing --------------------------------------------------------------------------------------
    def _clear(self):
        self.markers = []

    def _clear_ghost(self):
        self.ghost = None
        self.ghost_failed = None
        self._clear()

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

    def _draw_halo(self):
        """Shade where the wire's metal may not go on its layer (RTE-1). Grown once for a wire, layer, width and window,
        not on every mouse move; taken away when the wire ends."""
        w = self.wiring
        key = (id(w), w.builds, w.z) if w is not None else None
        if key == self.halo_key:
            return
        self.halo_key = key
        self.halo = shade.shading(self.view, w.halo(), w.dbu) if w is not None else []

    def shade_again(self):
        """The shading once more, after a change of how it is drawn."""
        self.halo_key = None
        self._draw_halo()

    def _draw_gap(self, leg):
        """The gap between a wire stopped at a wall and that wall, with its value."""
        gap = self.wiring.gap(leg)
        if gap is not None:
            self.markers += gap_markers(self.view, gap, self.wiring.width() / 2)

    def _status(self, extra=""):
        w = self.wiring
        if w is None:
            msg = "Route (%s, %s) - click metal: start a wire; Ctrl+click a flight line: route it; [ ]: width; " \
                  "A: 45 or 90 degree bends" % (_width_text(), _bend_text())
            pya.Application.instance().main_window().message(msg + ("  " + extra if extra else ""), 20000)
            return
        rule = w.rule.width if w.rule is not None else None
        wide = _width_text(w.width()) + (" (its rule: %g um)" % rule if rule and abs(rule - w.width()) > 1e-6 else "")
        msg = "Route %s on %s, %s, %s - Ctrl: maze to cursor; click: corner, on %s metal: end; V, Shift+V: via up, down; " \
              "1-3: layer (0: li); " \
              "/ or B: bend; A: 45 or 90 degrees; [ ]: width; Backspace: back; right click: end; Esc: end and Select" % (
                  w.net or "(no net)", w.layer_name(), wide, _bend_text(w), w.net or "the net's")
        pya.Application.instance().main_window().message(msg + ("  " + extra if extra else ""), 20000)

    def _wiring_valid(self):
        if self.wiring is None:
            return False
        if self.view.destroyed():
            self.wiring = None
            self._wiring_cell = None
            self._clear()
            self._draw_halo()
            return False
        cv = self.view.active_cellview()
        if cv.cell is None or (self._wiring_cell is not None and (cv.index(), cv.cell.cell_index()) != self._wiring_cell):
            self.stop()
            return False
        if any(not sh.is_valid() for _, handles in self.wiring.legs for _, sh in handles):
            self.stop()
            return False
        return True

    def _preview(self):
        if not self._wiring_valid():
            return None
        if self.picking_destination:
            return None
        if self.destination is not None:
            try:
                return self._show_destination(self.last)
            except maze.NoRoute as e:
                pya.Application.instance().main_window().message("Route: %s" % e, 5000)
                self.stop()
                return None
        if self.last is not None:
            try:
                leg = self.wiring.preview(self.last, maze=self.maze_cursor)
            except maze.NoRoute as e:
                pya.Application.instance().main_window().message("Route: %s" % e, 5000)
                self.stop()
                return None
            self._draw(leg.boxes, leg.ok, ghost=self.maze_cursor)
            self._draw_halo()
            self._draw_gap(leg)
            return leg
        return None

    # -- wiring ---------------------------------------------------------------------------------------
    def arm_destination(self):
        if self.wiring is None:
            pya.Application.instance().main_window().message("Maze to destination: start a wire in Route first", 5000)
            return
        self.destination = self.destination_preview = None
        self.picking_destination = True
        self._clear()
        pya.Application.instance().main_window().message("Maze to destination: click a same-net pad or track", 10000)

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
        self._draw_halo()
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
            pya.Application.instance().main_window().message("Maze to destination: " + preview.message, 4000)
        return preview

    def _destination_click(self, at):
        w = self.wiring
        mw = pya.Application.instance().main_window()
        if self.picking_destination:
            try:
                self.destination = w.destination_at(at)
            except maze.NoRoute as error:
                mw.message("Maze to destination: " + str(error), 5000)
                return
            self.picking_destination = False
            mw.message("Maze to destination: click to place a leg, or click the destination to finish", 10000)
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
                show_layers(self.view)
            finally:
                self.view.commit()
            edits.happened()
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
        from klayout_tools.schematic.check import port_terminals

        from .interactive import Wiring
        ly, cell, sidecar, table = ctx
        try:
            router = maze.Router(ly, cell, table, width=route_width(), layers=routing_layers(sidecar, table))
            terms = maze.net_terminals(ly, cell, sidecar, table, (router.l2n, router.regions))
            for terminal in port_terminals(ly, cell, set(sidecar.get("ports", ())), table):
                terms.setdefault(terminal.name, []).append(terminal)
            self.wiring = Wiring(router, p, terms, slanted_bends())
        except maze.NoRoute as e:
            pya.Application.instance().main_window().message("Route: %s" % e, 5000)
            return False
        cv = self.view.active_cellview()
        self._wiring_cell = (cv.index(), cv.cell.cell_index())
        self.last = p
        note = ""
        try:
            rules = {net.upper(): rule for net, rule in _how(self.view, sidecar, table)["rules"].items()}
            self.wiring.use_rule(rules.get((self.wiring.net or "").upper()))
        except ConstraintError as e:                # a wire drawn by hand needs no rules
            note = "(no net rules: the constraint file has mistakes: %s)" % "; ".join(e.problems)
        self._draw_halo()
        self._status(note)
        return True

    def corner(self, p):
        """Commit the leg to ``p`` (one undo step); ends the wire if it reached the net."""
        if not self._wiring_valid():
            return None
        self.view.transaction("Route leg")
        failed = None
        try:
            leg = self.wiring.commit(p, maze=self.maze_cursor)
            show_layers(self.view)
        except maze.NoRoute as e:
            failed = e
        finally:
            # always close the undo step: LayoutView.cancel() would leave it open, and the next edit would join it
            self.view.commit()
        edits.happened()
        if failed is not None:
            pya.Application.instance().main_window().message("Route: %s" % failed, 5000)
            self.stop()
            return None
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

    def via(self, dz):
        """V (``dz`` 1), Shift+V (-1): the leg to the cursor and a via at its end as one undo step, then on from there
        one layer up or down. Where that can't be, nothing changes and the message says why."""
        if not self._wiring_valid() or self.last is None:
            return None
        mw = pya.Application.instance().main_window()
        if self.picking_destination or self.destination is not None:
            mw.message("Route: finish or cancel Maze to destination before placing a via", 5000)
            return None
        try:
            leg = self.wiring.via_leg(self.last, dz, maze=self.maze_cursor)
        except maze.NoRoute as e:
            mw.message("Route: no via placed, %s" % e, 6000)
            return None
        if len(leg.path) > 1:
            self.view.transaction("Route leg and via")
            try:
                self.wiring.commit_leg(leg)
                show_layers(self.view)
            finally:
                self.view.commit()
            edits.happened()
        else:
            self.wiring.commit_leg(leg)
        self._status()
        self._preview()
        return leg

    def stop(self):
        """End the wire (its legs stay) and check connectivity."""
        if self.wiring is None:
            return
        self.wiring = None
        self._wiring_cell = None
        self.picking_destination = False
        self.destination = self.destination_preview = None
        self._clear()
        self._draw_halo()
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
        elif self.ghost is not None or self.ghost_failed is not None:
            self._clear_ghost()
        return False

    def _ghost(self, p, commit=False):
        """Preview a flight line, or validate and insert the geometry shown on hover."""
        s = _sdl()
        ctx = _context(self.view)
        if ctx is None:
            self._clear_ghost()
            return
        cv = self.view.active_cellview()
        context = (id(self.view), cv.index(), cv.cell.cell_index())
        res = s.check(show_browser=False) if commit or s.last_context != context else s.last
        hit = _nearest_flight(res, p) if res and res.pairs else None
        if hit is None or hit[0] > self.view.box().width() * PICK:
            self._clear_ghost()
            return
        _, net, a, b, fp, fq = hit
        key = (context, net, a, b)
        previous = self.ghost
        if not commit and previous and previous[0] == key and previous[1] is res:
            return
        if not commit and self.ghost_failed and self.ghost_failed[0] == key and self.ghost_failed[1] is res:
            s.mw.message(_ghost_failure(self.ghost_failed[2]), 3000)     # still on it: keep saying why
            return
        ly, cell, sidecar, table = ctx
        self._clear_ghost()
        max_cells = maze.MAX_CELLS if commit else GHOST_MAX_CELLS
        limit = maze.MAX_EXPAND if commit else GHOST_LIMIT
        try:
            route = maze.router_of(ly, cell, sidecar, table, **_how(self.view, sidecar, table)).route(
                a, b, net, focus=(fp, fq), max_cells=max_cells, limit=limit)
        except ConstraintError as e:
            _bad_rules(e)
            return
        except maze.NoRoute as e:
            if not commit:
                self.ghost_failed = (key, res, str(e))
            s.mw.message(_ghost_failure(str(e)) if not commit else "Route: %s" % e, 3000)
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
            if not self._wiring_valid():
                return True
            if self.picking_destination or self.destination is not None:
                self._destination_click(p)
            else:
                self.corner(p)
        elif buttons & pya.ButtonState.ControlKey:
            self._ghost(p, commit=True)
        elif buttons & pya.ButtonState.ShiftKey:
            self._clear_ghost()
            click(self.view, p, whole_net=True)
        else:
            self._clear_ghost()
            self.start(p)
        return True

    def step_width(self, wider):
        """``]`` / ``[``: the next width up or down the ladder, for the wire being drawn and the router."""
        from .interactive import WIDTHS
        if self._wiring_valid():
            set_route_width(self.wiring.wider() if wider else self.wiring.narrower())
            return route_width()
        now = route_width() or 0.0
        if wider:
            set_route_width(next((w for w in WIDTHS if w > now + 1e-9), now or WIDTHS[0]))
        else:
            smaller = [w for w in WIDTHS if w < now - 1e-9]
            set_route_width(smaller[-1] if smaller else None)
        return route_width()

    def key_event(self, key, buttons):
        if key in (KEY_NARROWER, KEY_WIDER):
            self.step_width(key == KEY_WIDER)
            self._status()
            if self.wiring is not None:
                self._preview()
            elif (self.ghost is not None or self.ghost_failed is not None) and self.last is not None:
                self._clear_ghost()
                self._ghost(self.last)
            return True
        if key == KEY_BENDS and not buttons:
            on = set_slanted_bends(not slanted_bends())
            if self._wiring_valid():
                self.wiring.slanted = on
                self._preview()
            self._status()
            return True
        if not self._wiring_valid():
            return False
        if key == KEY_VIA:
            self.via(-1 if buttons & pya.ButtonState.ShiftKey else 1)
            return True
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
            edits.happened()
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
        core_actions.borrow_shortcuts("route", KEYS_USED)       # KLayout binds 0 and 1 by default

    def deactivated(self):
        core_actions.return_shortcuts("route")
        self.stop()
        self._clear_ghost()


class RouteFactory(pya.PluginFactory):
    def __init__(self):
        super().__init__()
        self.has_tool_entry = True
        icon = os.path.join(os.path.dirname(__file__), "route.png")
        self.register(-1000, TOOL, "Route", icon)

    def create_plugin(self, manager, root, view):
        _prune_plugins()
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
        what = ("the stretch between its two nearest junctions" if _unroute_what["mode"] == "connection"
                else "its branch")
        pya.Application.instance().main_window().message(
            "Unroute: click a wire or via for %s, Shift+click for its whole net, Ctrl+click for the "
            "dead-end stubs around it. Esc: Select" % what, 10000)

    def mouse_click_event(self, p, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            self.view.switch_mode("select")
        elif buttons & pya.ButtonState.LeftButton and buttons & pya.ButtonState.ShiftKey:
            unroute_net(self.view, p)
        elif buttons & pya.ButtonState.LeftButton and buttons & pya.ButtonState.ControlKey:
            remove_stubs(self.view, p)
        elif buttons & pya.ButtonState.LeftButton:
            if _unroute_what["mode"] == "connection":
                unroute_connection(self.view, p)
            else:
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
        _prune_plugins()
        plugin = UnroutePlugin(view)
        _plugins.append(plugin)
        return plugin


_plugins = []


def _prune_plugins():
    _plugins[:] = [p for p in _plugins if p.view is not None and not p.view.destroyed()]


def plugin_of(view, mode=TOOL):
    """The plugin KLayout made for this mode and view, or None."""
    _prune_plugins()
    return next((p for p in reversed(_plugins) if p.view is view and p.mode == mode), None)


def maze_to_destination(view):
    plugin = plugin_of(view)
    if plugin is None or view.mode_name() != TOOL:
        pya.Application.instance().main_window().message("Maze to destination: start a wire in Route first", 5000)
        return
    plugin.arm_destination()


_factory = None
_unroute_factory = None
_move_factory = None
_drag_factory = None
_trunk_factory = None
# menu item name -> core.actions ID
ACTION_IDS = {"route_tool": "route.tool", "route_all": "route.all", "trunk": "route.trunk", "maze_destination": "route.maze_destination",
              "unroute_branch": "route.unroute_branch", "unroute_connection": "route.unroute_connection", "unroute_shorted": "route.unroute_shorted",
              "move_routed": "route.move_routed", "drag_segment": "route.drag_segment", "remove_stubs": "route.remove_stubs",
              "reconnect_rings": "route.reconnect_rings", "reconnect_changed": "route.reconnect_changed",
              "adopt_wiring": "route.adopt_wiring",
              "route_ports": "route.label_ports", "route_area": "route.grow_small_metal",
              "fix_antennas": "route.fix_antennas",
              "route_width": "route.width", "routing_order": "route.order", "net_rules": "route.rules",
              "shield": "route.shield"}


def install(schematic_ui):
    """The Route tool and its actions, working on the layouts ``schematic_ui`` (schematic.ui.SdlUI) links; the
    workbench passes it, so route needs no UI module of another package."""
    from .drag_ui import TOOL as DRAG_TOOL, DragFactory
    from .move_ui import TOOL as MOVE_TOOL, MoveFactory
    from .trunk_ui import TOOL as TRUNK_TOOL, TrunkFactory
    from . import native_ui

    global _factory, _unroute_factory, _move_factory, _drag_factory, _trunk_factory, _schematic_ui
    _schematic_ui = schematic_ui
    s = _sdl()
    if s is None or _factory is not None:
        return _factory
    _factory = RouteFactory()
    _unroute_factory = UnrouteFactory()
    _move_factory = MoveFactory(_plugins)
    _drag_factory = DragFactory(_plugins)
    _trunk_factory = TrunkFactory(_plugins)
    hooks = native_ui.install(s)
    shade.install(lambda: [hooks.shade_again()] +
                  [p.shade_again() for p in _plugins if p.mode == TOOL and not p.view.destroyed()])
    mw = pya.Application.instance().main_window()
    for name, title, shortcut, cb in (("route_tool", "Route tool", None, lambda view: view.switch_mode(TOOL)),
                                      ("route_all", "Route all flight lines", "Ctrl+Alt+R", route_all),
                                      ("trunk", "Trunk with taps", None, lambda view: view.switch_mode(TRUNK_TOOL)),
                                      ("route_width", "Route width...", None, ask_route_width),
                                      ("routing_order", "Routing order...", None, routing_order),
                                      ("net_rules", "Net rules...", None, net_rules),
                                      ("shield", "Shield a net...", None, shield_net),
                                      ("maze_destination", "Maze to destination", None, maze_to_destination),
                                      ("unroute_branch", "Unroute branch", None, lambda view: unroute_mode(view, "branch")),
                                      ("unroute_connection", "Unroute connection", None,
                                       lambda view: unroute_mode(view, "connection")),
                                      ("unroute_shorted", "Unroute shorted nets", None, unroute_shorted),
                                      ("remove_stubs", "Remove stubs", None, remove_stubs),
                                      ("reconnect_rings", "Reconnect floating rings", None, reconnect_rings),
                                      ("reconnect_changed", "Reconnect changed devices", None, reconnect_changed),
                                      ("adopt_wiring", "Make wiring editable", None, adopt_wiring),
                                      ("move_routed", "Move with routing", None, lambda view: view.switch_mode(MOVE_TOOL)),
                                      ("drag_segment", "Drag route segment", None,
                                       lambda view: view.switch_mode(DRAG_TOOL)),
                                      ("route_ports", "Label ports", None, label),
                                      ("route_area", "Grow small metal to minimum area", None, grow_small),
                                      ("fix_antennas", "Fix antennas with jumps", None, fix_antennas)):
        action_id = ACTION_IDS[name]
        a = pya.Action()
        a.title = title
        if shortcut:
            a.shortcut = shortcut
        a.on_triggered = (lambda f, t: lambda: f(mw.current_view()) if mw.current_view() else
                          mw.message("%s: open a layout first" % t.rstrip("."), 5000))(cb, title)
        core_actions.register(action_id, a)
    return _factory
