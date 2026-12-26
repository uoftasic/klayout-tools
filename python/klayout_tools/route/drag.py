"""Drag a straight run of a routed wire sideways, its neighbours stretching; split a run, flip a corner (RTE-10).

A routed leg records the centreline it was drawn from (``props.ROUTE_PATH``: its corners, and both ends of each
via). The legs of one branch that meet end to end are joined into one ``Chain``. A run is the straight piece
between two corners; dragging it moves it perpendicular to itself, with the vias at its corners, and its two
neighbours (perpendicular to it) get longer or shorter. Where there is no such neighbour, because the wire lands
there or goes straight on, the end stays and a short piece across, a jog, joins it to the run. So a run can be split:
``marks`` are points inside runs that ``pick`` takes as their ends. ``flipped`` turns the two runs at a corner into the
other two sides of their rectangle. Wires that end on metal the move takes away go along with that end (``carried``).

The edited centreline is drawn again with the router's own ``_draw`` and ``_clean`` on a copy of the layout without the
old legs, and checked there: width, spacing and minimum area (``_new_violations``), cut spacing, shorts to other nets,
the connections the old wire made, and the enclosure of other wires' vias on it. ``commit`` replaces the old legs'
shapes by the new ones, in the same branch, as one leg.

A branch with no record, or with one its shapes no longer match (routed before RTE-10, adopted or edited since), is read
from its shapes when they are a single line (``centreline``). Refused, with the reason: other such wires, and a 45
degree stretch (RTE-20) and the runs beside it.

    chain, run = pick(layout, cell, table, at)           # at: a DPoint over a routed wire
    plan = plan_drag(layout, cell, table, chain, run, db.Vector(0, 500))
    if not plan.violations:
        commit(layout, cell, table, plan)
    plan = plan_flip(layout, cell, table, *pick_corner(layout, cell, table, at, 0.1))
"""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace

import klayout.db as db

from klayout_tools.core import props
from klayout_tools.schematic.terminals import inside_point

from . import centreline, slant
from .branches import Branch, ownership, width_of
from .maze import DEFAULT_LAYERS, Router

PITCH = 0.05          # um: the router's grid (``Router(pitch=...)``), which a run snaps to


class DragError(ValueError):
    pass


@dataclass
class Chain:
    key: tuple                     # the branch: (order, uid)
    nodes: list                    # [(layer name, db.Point)] dbu: ends, corners, both ends of each via
    shapes: list                   # [(layer index, Shape)] of the legs drawn from ``nodes``
    width: float = None            # um, if routed wider than the minimum

    def runs(self):
        """Indexes i of the runs: nodes i and i + 1 on one layer at two points."""
        return [i for i in range(len(self.nodes) - 1)
                if self.nodes[i][0] == self.nodes[i + 1][0] and self.nodes[i][1] != self.nodes[i + 1][1]]


@dataclass
class DragPlan:
    chain: Chain
    run: int                       # None: a flipped corner
    offset: object                 # db.Vector, dbu: perpendicular to the run, on the grid
    nodes: list                    # the edited centreline
    shapes: dict = field(default_factory=dict)       # layer name -> Region, dbu: the new legs
    violations: list = field(default_factory=list)   # [(rule text, DBox or DEdgePair)]
    labels: list = field(default_factory=list)       # [(layer index, Shape, Text or Polygon, or None)] (``labels``)
    others: list = field(default_factory=list)       # [(Chain, nodes, shapes)] of the wires that go along

    def edits(self):
        """[(Chain, nodes, shapes)] of every wire the plan changes."""
        return [(self.chain, self.nodes, self.shapes)] + self.others


def _simplify(nodes, fold=0):
    """``nodes`` without repeated points on a layer and without the middle of straight runs. ``fold`` (dbu): a
    backtrack no longer than this (a wire that turns back on itself by a grid step, as a hand-routed leg can at
    a corner, where its end was snapped to a pin's centre and the next leg starts on the track) is folded away:
    its metal lies inside the wire's width."""
    out = []
    for n in nodes:
        if out and out[-1] == n:
            continue
        out.append(n)
    k = 1
    while k < len(out) - 1:
        (la, a), (lb, b), (lc, c) = out[k - 1], out[k], out[k + 1]
        line = la == lb == lc and ((a.x == b.x == c.x) or (a.y == b.y == c.y))
        ahead = (b.x - a.x) * (c.x - b.x) >= 0 and (b.y - a.y) * (c.y - b.y) >= 0
        if line and (ahead or min(a.distance(b), b.distance(c)) <= fold):
            del out[k]
            k = max(k - 1, 1)
        else:
            k += 1
    return out


def _routing_layers(layout, table):
    """Layer indexes of the metals and cuts a route can be drawn on."""
    names = {n for m, cut, _, _ in table.stack for n in (m, cut) if n}
    return [li for n in names if n in table.layers and (li := layout.find_layer(*table.layer(n))) is not None]


def _legs(layout, cell, table, key):
    """[(first member, last member, nodes, [(layer index, Shape)])] of branch ``key``'s legs whose record still
    matches their shapes: every member there, and the centreline's wires inside them."""
    members, records = {}, []
    for li in _routing_layers(layout, table):
        for shape in cell.shapes(li).each():
            tag = ownership(shape)
            if tag is None or tag[0] != key:
                continue
            members[tag[1]] = (li, shape)
            rec = props.route_path_of(shape.property(props.ROUTE_PATH))
            if rec is not None and rec[0] == tag[1]:
                records.append(rec)
    out = []
    for first, last, nodes in sorted(records):
        if any(m not in members for m in range(first, last + 1)):
            continue
        shapes = [members[m] for m in range(first, last + 1)]
        out.append((first, last, [(name, db.Point(x, y)) for name, x, y in nodes], shapes))
    return out


def _covered(layout, table, nodes, shapes):
    """Whether each wire of ``nodes`` lies inside ``shapes`` (a stale record does not)."""
    metal = {}
    for li, shape in shapes:
        metal.setdefault(li, db.Region()).insert(shape.polygon)
    for (la, a), (lb, b) in zip(nodes, nodes[1:]):
        if la != lb:
            continue
        li = layout.find_layer(*table.layer(la))
        line = db.Region(slant.strip(a, b, 1, 1) if slanted(a, b) else db.Box(a, b).enlarged(1, 1))
        if li not in metal or not (line - metal[li]).is_empty():
            return False
    return True


def chains(layout, cell, table, key):
    """The Chains of branch ``key``: its recorded legs, joined where one ends where the next starts; with no record that
    fits, the wire its shapes show, if they show one."""
    out = []
    fold = int(round(PITCH / layout.dbu))
    for _, _, nodes, shapes in _legs(layout, cell, table, key):
        if not _covered(layout, table, nodes, shapes):
            continue
        if out and out[-1].nodes[-1] == nodes[0]:
            out[-1].nodes = _simplify(out[-1].nodes + nodes, fold)
            out[-1].shapes += shapes
        else:
            out.append(Chain(key, _simplify(nodes, fold), list(shapes)))
    for chain in out:
        chain.width = max((w for _, s in chain.shapes if (w := width_of(s))), default=None)
    if not out:
        try:
            out.append(_read(layout, cell, table, key))
        except centreline.NotAWire:
            pass
    return out


def _read(layout, cell, table, key):
    """The Chain that the shapes of branch ``key`` show. Raises centreline.NotAWire."""
    shapes = [(li, s) for li in _routing_layers(layout, table) for s in cell.shapes(li).each()
              if (tag := ownership(s)) is not None and tag[0] == key]
    nodes, width = centreline.recover(layout, table, shapes)
    return Chain(key, _simplify(nodes, int(round(PITCH / layout.dbu))), shapes, width)


def slanted(a, b):
    """Whether the run between two Points is a 45 degree stretch."""
    return a.x != b.x and a.y != b.y


def _half_width(table, name, width, dbu):
    w = table.width_space(name)[0]
    if width:
        w = max(w, width)
    return int(round(w / dbu)) // 2


def run_box(table, chain, run, dbu):
    """The DBox the wire of run ``run`` covers (the one around it for a 45 degree stretch)."""
    name, a = chain.nodes[run]
    b = chain.nodes[run + 1][1]
    hw = _half_width(table, name, chain.width, dbu)
    return db.Box(a, b).enlarged(hw, hw).to_dtype(dbu)


def marked(chain, marks):
    """``chain`` with the points of ``marks`` ([(layer name, Point)]) that lie inside a straight run as nodes, so that
    each is the end of two runs."""
    nodes = [chain.nodes[0]]
    for name, b in chain.nodes[1:]:
        a = nodes[-1][1]
        if nodes[-1][0] == name and not slanted(a, b):
            inside = {p for layer, p in marks if layer == name and p not in (a, b) and db.Edge(a, b).contains(p)}
            nodes += [(name, p) for p in sorted(inside, key=a.distance)]
        nodes.append((name, b))
    return replace(chain, nodes=nodes)


def pick(layout, cell, table, at, layers=None, marks=()):
    """(Chain, run index) of the routed run under ``at`` (a DPoint), on the highest layer there; ``layers``: the
    layer indexes to look at (default all). ``marks``: [(layer name, Point)] where runs are split (``marked``). Raises
    DragError saying why nothing can be dragged there."""
    dbu = layout.dbu
    p = at.to_itype(dbu)
    probe = db.Box(p, p)
    hits = {}
    for li in _routing_layers(layout, table):
        if layers is not None and li not in layers:
            continue
        for shape in cell.shapes(li).each_touching(probe):
            tag = ownership(shape)
            if tag is not None and shape.polygon.inside(p):
                hits.setdefault(tag[0], set()).add(li)
    if not hits:
        if any(shape.polygon.inside(p) for li in _routing_layers(layout, table) if layers is None or li in layers
               for shape in cell.shapes(li).each_touching(probe) if not shape.is_text()):
            raise DragError("this metal is not a routed wire's. Make wiring editable (More tools > Route) makes it one")
        raise DragError("click a routed wire")
    order = {name: k for k, (name, _, _, _) in enumerate(table.stack)}
    best = None
    for key in hits:
        for chain in chains(layout, cell, table, key):
            chain = marked(chain, marks)
            for i in chain.runs():
                name = chain.nodes[i][0]
                if layout.find_layer(*table.layer(name)) not in hits[key]:
                    continue
                a, b = chain.nodes[i][1], chain.nodes[i + 1][1]
                half = _half_width(table, name, chain.width, dbu)
                if run_box(table, chain, i, dbu).contains(at) and (
                        not slanted(a, b) or db.Edge(a, b).distance_abs(p) <= half):
                    rank = (order.get(name, -1), -db.Edge(a, b).euclidian_distance(p))
                    if best is None or rank > best[0]:
                        best = (rank, chain, i)
    if best is None:
        why = "it changed since"
        for key in hits:
            try:
                _read(layout, cell, table, key)
            except centreline.NotAWire as error:
                why = str(error)
        raise DragError("this wire has no centreline to drag along (%s): unroute and route it again" % why)
    if slanted(*(best[1].nodes[k][1] for k in (best[2], best[2] + 1))):
        raise DragError("a 45 degree stretch can't be dragged: drag a straight run between two right-angled bends, or "
                        "unroute the wire and draw it again")
    return best[1], best[2]


def _group(nodes, i, step):
    """The last index from ``i`` in direction ``step`` (-1, +1) still at node i's point: the via stack there."""
    k = i
    while 0 <= k + step < len(nodes) and nodes[k + step][1] == nodes[i][1]:
        k += step
    return k


def _without_loops(nodes):
    """``nodes`` without what lies between two visits to one place on one layer."""
    out = []
    for node in nodes:
        if node in out:
            del out[out.index(node) + 1:]
        else:
            out.append(node)
    return out


def perpendicular(chain, run, delta, pitch, reach=0):
    """``delta`` (a Vector, dbu) cut to its part across run ``run``, so that it ends on a multiple of ``pitch`` (dbu) or
    in line with another run or an end of the wire, which can lie between those (a wire drawn along a wall, RTE-22). A
    line within ``reach`` (dbu) goes before a multiple of the pitch."""
    a, b = chain.nodes[run][1], chain.nodes[run + 1][1]
    across = "y" if a.y == b.y else "x"
    at = getattr(a, across)
    to = at + getattr(delta, across)
    lines = {getattr(p, across) for _, p in chain.nodes}
    places = {line for line in lines if abs(line - to) <= reach} or {int(round(to / pitch)) * pitch} | lines
    d = min(places, key=lambda place: (abs(place - to), place != at)) - at
    return db.Vector(0, d) if a.y == b.y else db.Vector(d, 0)


def in_line(chain, run, offset):
    """The Point of the wire that run ``run``, moved by ``offset``, is in line with: the nearest corner or end that is
    not its own, or None."""
    nodes = chain.nodes
    a, b = nodes[run][1], nodes[run + 1][1]
    across = "y" if a.y == b.y else "x"
    to = getattr(a + offset, across)
    line = [p for _, p in nodes if p not in (a, b) and getattr(p, across) == to]
    return min(line, key=lambda p: min(p.distance(a + offset), p.distance(b + offset)), default=None)


def moved(chain, run, offset, free=(False, False)):
    """The centreline with run ``run`` moved by ``offset`` (perpendicular to it): a neighbour across it is stretched,
    with the via between them; where the wire lands or goes straight on, that stays and a jog is put in. ``free``:
    whether the wire's first and last end move with a run that ends there, as nothing holds them (``_free``)."""
    nodes = chain.nodes
    a, b = nodes[run][1], nodes[run + 1][1]
    lo, hi = _group(nodes, run, -1), _group(nodes, run + 1, +1)

    def jog(k, j, own, far):
        """Whether the wire stays at node ``j``, the outermost at the run's end ``own``. Node ``k`` comes after it."""
        if not 0 <= k < len(nodes):
            return not free[k >= 0]
        p, q = nodes[k][1], nodes[j][1]
        if slanted(p, q):
            raise DragError("the wire goes on at 45 degrees at this run's end: drag a run between two right-angled "
                            "bends")
        if (p.y == q.y) != (a.y == b.y):
            return False
        if j == own and (q.x - p.x) * (far.x - q.x) + (q.y - p.y) * (far.y - q.y) < 0:
            raise DragError("the wire turns back on itself at this run's end: drag a run between two bends")
        return True

    def at(k):
        return nodes[k][0], nodes[k][1] + offset

    left, right = nodes[lo:run + 1] + [at(run)], [at(run + 1)] + nodes[run + 1:hi + 1]
    if not jog(lo - 1, lo, run, b):
        left = [at(k) for k in range(lo, run + 1)]
    if not jog(hi + 1, hi, run + 1, a):
        right = [at(k) for k in range(run + 1, hi + 1)]
    return _simplify(_without_loops(_simplify(nodes[:lo] + left + right + nodes[hi + 1:])))


def _lies_on(table, nodes, width, name, p, dbu, inside=0):
    """Whether ``p`` lies on the wire along ``nodes`` on layer ``name``, or on its end there. ``inside``: that far (dbu)
    from its edge, or on its middle where it is narrower."""
    half = max(_half_width(table, name, width, dbu) - inside, 0)
    on = [at for layer, at in nodes if layer == name]
    boxes = [db.Box(at, at) for at in on]
    boxes += [db.Box(a, b) for (la, a), (lb, b) in zip(nodes, nodes[1:]) if la == lb == name and not slanted(a, b)]
    return any(box.enlarged(half, half).contains(p) for box in boxes)


def _end_moved(nodes, offset):
    """``nodes`` with the first end moved by ``offset``, as when what it lands on moves: a run along the offset gets
    longer or shorter, one across it moves along."""
    chain = Chain(None, nodes, [])
    last = _group(nodes, 0, +1)
    if last == len(nodes) - 1:
        return [(name, p + offset) for name, p in nodes]
    p, q = nodes[last][1], nodes[last + 1][1]
    if slanted(p, q):
        raise DragError("a wire that lands here goes on at 45 degrees: it can't go along")
    if (p.x == q.x) == (offset.x == 0):
        out = [(name, at + offset if k <= last else at) for k, (name, at) in enumerate(nodes)]
        return _simplify(_without_loops(_simplify(out, float("inf"))))
    return moved(chain, last, offset, (True, False))


def _pad(table, layers, dbu):
    """Half the side (dbu) of the largest pad of a via between ``layers``; 0 for one layer."""
    sides = [table.um(cut) / 2 + max(table.um(below), table.um(above))
             for (lower, cut, below, above), (upper, _, _, _) in zip(table.stack, table.stack[1:])
             if lower in layers and upper in layers]
    return int(round(max(sides, default=0) / dbu))


def carried(layout, cell, table, chain, nodes, offset):
    """[(Chain, nodes)] of the wires that go along when ``chain`` gets the centreline ``nodes``, a run of it moved by
    ``offset``: those with an end on metal that then no longer holds all of it, where the wire lies ``offset`` farther.
    That end moves there, and so on for the wires that land on them."""
    dbu, out = layout.dbu, []
    queue, seen = [(chain, nodes)], [chain.shapes]
    routing = _routing_layers(layout, table)
    while queue:
        base, after = queue.pop(0)
        keys = {tag[0] for li, shape in base.shapes for at in routing
                for s in cell.shapes(at).each_touching(shape.bbox()) if (tag := ownership(s)) is not None}
        for other in (c for key in sorted(keys) for c in chains(layout, cell, table, key)):
            if other.shapes in seen:
                continue
            new = other.nodes
            for back in (False, True):
                ends = other.nodes[::-1] if back else other.nodes
                p, stack = ends[0][1], [name for name, _ in ends[:_group(ends, 0, +1) + 1]]
                pad = _pad(table, stack, dbu)
                if any(_lies_on(table, base.nodes, base.width, name, p, dbu)
                       and not _lies_on(table, after, base.width, name, p, dbu,
                                        max(pad, _half_width(table, name, other.width, dbu)))
                       and _lies_on(table, after, base.width, name, p + offset, dbu) for name in stack):
                    new = _end_moved(new[::-1] if back else new, offset)
                    new = new[::-1] if back else new
            if new is not other.nodes:
                seen.append(other.shapes)
                out.append((other, new))
                queue.append((other, new))
    return out


def _held(layout, cell, table, nodes, width, shapes):
    """Whether metal or a cut that is none of ``shapes`` [(layer index, Shape)] touches the first end of a wire along
    ``nodes``."""
    names = [name for name, _ in nodes[:_group(nodes, 0, +1) + 1]]
    half = max([_pad(table, names, layout.dbu)] + [_half_width(table, name, width, layout.dbu) for name in names])
    box = db.Box(nodes[0][1], nodes[0][1]).enlarged(half, half)
    cuts = [cut for (lower, cut, _, _), (upper, _, _, _) in zip(table.stack, table.stack[1:])
            if lower in names or upper in names]
    for name in names + cuts:
        li = layout.find_layer(*table.layer(name)) if name in table.layers else None
        if li is None:
            continue
        own = [shape for at, shape in shapes if at == li]
        for it in cell.begin_shapes_rec_touching(li, box):
            s = it.shape()
            if not s.is_text() and (it.path() or s not in own) and not (
                    db.Region(s.polygon.transformed(it.trans())) & db.Region(box.enlarged(1, 1))).is_empty():
                return True
    return False


def _free(layout, cell, table, chain, run, offset):
    """Whether the first and the last end of ``chain`` move with its run ``run``: the run ends there, and what touches
    that end is a wire that goes along. A jog to the old place would lead nowhere."""
    nodes = chain.nodes
    at = _group(nodes, run, -1) == 0, _group(nodes, run + 1, +1) == len(nodes) - 1
    if offset == db.Vector() or not any(at):
        return False, False
    going = carried(layout, cell, table, chain, moved(chain, run, offset, at), offset)
    shapes = chain.shapes + [shape for other, _ in going for shape in other.shapes]
    return tuple(ends and not _held(layout, cell, table, way, chain.width, shapes)
                 for ends, way in zip(at, (nodes, nodes[::-1])))


def corners(chain):
    """[(first, last)]: the nodes at each right-angled corner, a via at it included."""
    nodes, out, k = chain.nodes, [], 1
    while k < len(nodes) - 1:
        last = _group(nodes, k, +1)
        if last < len(nodes) - 1:
            a, p, c = nodes[k - 1][1], nodes[k][1], nodes[last + 1][1]
            if a != p and not slanted(a, p) and not slanted(p, c) and (a.x == p.x) != (p.x == c.x):
                out.append((k, last))
        k = last + 1
    return out


def flipped(chain, first, last):
    """The centreline with the corner at the nodes ``first`` to ``last`` (``corners``) on the other side: the two runs
    that meet there go the other way round their rectangle. Where one then lies on the wire's next run, the two become
    one, and where the wire comes back to a place, the way round goes."""
    nodes = chain.nodes
    a, p, c = nodes[first - 1][1], nodes[first][1], nodes[last + 1][1]
    for k, end in ((_group(nodes, first - 1, -1), a), (_group(nodes, last + 1, +1), c)):
        beyond = k - 1 if end == a else k + 1
        if 0 <= beyond < len(nodes) and slanted(nodes[beyond][1], end):
            raise DragError("the wire goes on at 45 degrees beside this corner: it can't be flipped")
    to = a + (c - p)
    out = [(name, to if first <= k <= last else at) for k, (name, at) in enumerate(nodes)]
    return _simplify(_without_loops(_simplify(out, float("inf"))), float("inf"))


def pick_corner(layout, cell, table, at, reach, layers=None):
    """(Chain, first node, last node) of the routed wires' corner nearest to ``at`` (a DPoint), at most ``reach`` (um)
    away; ``layers`` as in ``pick``. Raises DragError when there is none."""
    dbu = layout.dbu
    p, reach = at.to_itype(dbu), int(round(reach / dbu))
    keys = set()
    for li in _routing_layers(layout, table):
        if layers is None or li in layers:
            keys |= {tag[0] for s in cell.shapes(li).each_touching(db.Box(p, p).enlarged(reach, reach))
                     if (tag := ownership(s)) is not None}
    found = [(chain.nodes[first][1].distance(p), key, first, last, chain) for key in keys
             for chain in chains(layout, cell, table, key) for first, last in corners(chain)]
    best = min(found, key=lambda f: f[:4], default=None)
    if best is None or best[0] > reach:
        raise DragError("no corner of a routed wire here")
    return best[4], best[2], best[3]


def plan_drag(layout, cell, table, chain, run, offset, square_metals=None):
    """A DragPlan: run ``run`` of ``chain`` moved by ``offset`` (a Vector, dbu, made perpendicular and snapped
    to the grid), drawn and checked on a copy of the layout. The live layout is not changed."""
    pitch = int(round(PITCH / layout.dbu))
    offset = perpendicular(chain, run, offset, pitch)
    nodes = moved(chain, run, offset, _free(layout, cell, table, chain, run, offset))
    if offset == db.Vector():
        nodes = list(chain.nodes)
    return _plan(layout, cell, table, chain, run, offset, nodes, square_metals)


def plan_flip(layout, cell, table, chain, first, last, square_metals=None):
    """A DragPlan: the corner at the nodes ``first`` to ``last`` of ``chain`` flipped, drawn and checked like a drag."""
    return _plan(layout, cell, table, chain, None, db.Vector(), flipped(chain, first, last), square_metals)


def _plan(layout, cell, table, chain, run, offset, nodes, square_metals):
    more = carried(layout, cell, table, chain, nodes, offset) if offset != db.Vector() else []
    batches = [[(chain, nodes)]]
    for edit in more:                               # the wires that go along, those of one width drawn at once
        same = next((batch for batch in batches[1:] if batch[0][0].width == edit[0].width), None)
        if same is None:
            batches.append([edit])
        else:
            same.append(edit)
    shapes, violations = _redraw(layout, cell, table, batches, square_metals, keep=True)
    edits = [edit + (drawn,) for edit, drawn in zip([e for batch in batches for e in batch], shapes)]
    texts = _all_labels(layout, cell, table, edits)
    return DragPlan(chain, run, offset, nodes, shapes[0], violations, texts, edits[1:])


def redraw(layout, cell, table, chain, nodes, square_metals=None, layers=None):
    """({layer name: Region}, [(rule text, where)]) of ``chain`` drawn along the centreline ``nodes`` instead of its
    own, on a copy of the layout; the live layout is not changed. ``layers``: the metals the router may use, when not
    its usual ones."""
    shapes, violations = _redraw(layout, cell, table, [[(chain, nodes)]], square_metals, layers)
    return shapes[0], violations


@contextmanager
def _without(layout, cell, table, chains):
    """(Cell, {layer name: Region}): ``cell`` in a copy of the layout without the shapes of ``chains``, and those."""
    from klayout_tools.schematic import abstract
    names = {layout.find_layer(*table.layer(n)): n for metal, cut, _, _ in table.stack for n in (metal, cut)
             if n in table.layers}
    copy = db.Layout()
    copy.assign(layout)
    with abstract.shared(copy, layout):
        top, old = copy.cell(cell.cell_index()), {}
        for li, shape in (s for chain in chains for s in chain.shapes):
            value = shape.property(props.ROUTE_BRANCH)
            twin = next((o for o in top.shapes(li).each_touching(shape.bbox())
                         if o.property(props.ROUTE_BRANCH) == value and o.polygon == shape.polygon), None)
            if twin is None:
                raise DragError("the wire changed. Pick it again")
            old.setdefault(names[li], db.Region()).insert(shape.polygon)
            twin.delete()
        yield top, old


def _touched(router, old):
    """[(layer name, DPoint)]: a point on every piece of metal that the wires ``old`` overlapped or had a cut on."""
    out, dbu = [], router.ly.dbu
    for layer in router.layers:
        region = router.regions.get(layer.name)
        cuts = {cut for (metal, cut, _, _), (upper, _, _, _) in zip(router.T.stack, router.T.stack[1:])
                if layer.name in (metal, upper)}
        wires = db.Region()
        for name in {layer.name} | cuts:
            wires += old.get(name, db.Region())
        if region is not None and not wires.is_empty():
            at = [inside_point(poly, dbu) for poly in region.interacting(wires).each()]
            out += [(layer.name, p) for p in at if router.l2n.probe_net(region, p) is not None]
    return out


def _sides(router, points):
    """(own, others): per layer of the router the metal of the nets at ``points``, and all other metal."""
    nets = {}
    for name, at in points:
        net = router.l2n.probe_net(router.regions[name], at)
        if net is not None:
            nets.setdefault(net.cluster_id, net)
    own = [router._own(list(nets.values()), layer.name) for layer in router.layers]
    return own, [(router._region(layer.name) - own[z]).merged() for z, layer in enumerate(router.layers)]


def _beside_wide(router, wires):
    """[(rule text, where)]: where ``wires`` are closer to wide metal than its spacing, their own net's too (a wire that
    leaves a capacitor's plate close to its corner)."""
    dbu, out = router.ly.dbu, []
    for layer in router.layers:
        metal = wires.get(layer.name)
        if metal is None or metal.is_empty() or layer.s_wide <= layer.s:
            continue
        near = db.Region(metal.bbox().enlarged(layer.s_wide, layer.s_wide))
        there = (router._region(layer.name).interacting(near) + metal).merged()
        thin = layer.wide // 2 - 1
        wide = there.sized(-thin).sized(thin) & there
        if wide.is_empty():
            continue
        edges = there.edges()
        of_wide = edges & wide.edges()
        square = layer.name in router.square_metals
        metric = db.Metrics.Square if square else db.Metrics.Euclidian
        for pairs in (of_wide.separation_check(edges - of_wide, layer.s_wide, False, metric),
                      of_wide.space_check(layer.s_wide, False, metric)):
            out += [("%s space < %g beside wide metal" % (layer.name, layer.s_wide * dbu), pair.to_dtype(dbu))
                    for pair in pairs.each()
                    if not metal.interacting(db.Region(pair.bbox().enlarged(1, 1))).is_empty()]
    return out


def _small_holes(router, wires):
    """[(rule text, where)]: the holes under the minimum area in the metal that ``wires`` are part of."""
    dbu, out = router.ly.dbu, []
    for layer in router.layers:
        metal, rule = wires.get(layer.name), router.T.rules.get(layer.name + "_hole_area")
        if metal is None or metal.is_empty() or rule is None:
            continue
        holes = (router._region(layer.name).interacting(metal) + metal).merged().holes()
        out += [("%s hole area < %g" % (layer.name, rule.value), hole.bbox().to_dtype(dbu)) for hole in holes.each()
                if hole.area() * dbu * dbu < rule.value - 1e-9]
    return out


def _problems(router, others, wires):
    """{key: (rule text, where)}: what is wrong with the metal and cuts ``wires`` {layer name: Region} in the layout."""
    dbu = router.ly.dbu
    found = list(router._new_violations(wires)) + _beside_wide(router, wires) + _small_holes(router, wires)
    for z, layer in enumerate(router.layers):
        metal = wires.get(layer.name)
        if metal is not None:
            found += [("%s: would short to another net" % layer.name, poly.bbox().to_dtype(dbu))
                      for poly in others[z].interacting(metal).each()]
    for v in router.vias:
        cuts = wires.get(v.cut)
        if cuts is not None:
            there = router._region(v.cut)
            found += [("%s space < %g" % (v.cut, v.space * dbu), ep.to_dtype(dbu))
                      for ep in cuts.separation_check(there, v.space).each()]
            found += [("%s: would overlap another cut" % v.cut, cut.bbox().to_dtype(dbu))       # so the wrong size
                      for cut in (cuts + there).merged().interacting(cuts).each()
                      if (cut.bbox().width(), cut.bbox().height()) != (v.size, v.size)]
    return {(text, str(where)): (text, where) for text, where in found}


def _covers(top, table, old):
    """A function giving [(rule text, where)] of the cuts of other wires that ``top`` covers less than now with the
    wires ``old`` in it: called after they were drawn again. A cut needs its layer's enclosure."""
    layout, checks = top.layout(), []

    def metal(name, box):
        return db.Region(top.begin_shapes_rec_touching(layout.layer(*table.layer(name)), box)).merged()

    for (lower, cut, below, above), (upper, _, _, _) in zip(table.stack, table.stack[1:]):
        li = layout.find_layer(*table.layer(cut)) if cut in table.layers else None
        for name, rule in ((lower, below), (upper, above)):
            if li is None or name not in old:
                continue
            by = table.um(rule)
            cuts = db.Region(top.begin_shapes_rec_touching(li, old[name].bbox())).interacting(old[name])
            need = cuts.sized(int(round(by / layout.dbu))).merged()
            if not need.is_empty():
                lacks = need - metal(name, need.bbox()) - old[name]
                checks.append((name, "%s: a %s of another wire would be covered by less than %g" % (name, cut, by),
                               need, lacks))

    def less():
        return [(text, poly.bbox().to_dtype(layout.dbu)) for name, text, need, lacks in checks
                for poly in (need - metal(name, need.bbox()) - lacks).merged().each()]
    return less


def _pieces(nodes):
    """The runs of ``nodes`` on one layer, from via to via, as tuples of nodes, in the direction that sorts first."""
    out = [[nodes[0]]]
    for node in nodes[1:]:
        if node[0] == out[-1][-1][0]:
            out[-1].append(node)
        else:
            out.append([node])
    ways = [tuple((name, p.x, p.y) for name, p in piece) for piece in out]
    return [min(way, way[::-1]) for way in ways]


def _keep(layout, table, chain, nodes, metal):
    """``metal`` {layer name: Region}, drawn along ``nodes``, with the shapes ``chain`` has now where a piece of it
    stays as it is: the pad on a contact may have been drawn to fit there, which the router's own need not."""
    names = {layout.get_info(li): name for name in metal for li in [layout.find_layer(*table.layer(name))]
             if li is not None}
    old = {}
    for li, shape in chain.shapes:
        name = names.get(layout.get_info(li))
        if name is not None:
            old.setdefault(name, db.Region()).insert(shape.polygon)
    cuts = {cut: (lower, upper) for (lower, cut, _, _), (upper, _, _, _) in zip(table.stack, table.stack[1:])}
    before, after = _pieces(chain.nodes), _pieces(nodes)
    for piece in after:
        name = piece[0][0]
        if piece not in before or name not in old or name not in metal:
            continue

        def of(region):
            """The polygons of ``region`` that hold the piece, or None when they hold another one too."""
            there = region.merged()
            points = [[db.Region(db.Box(x - 1, y - 1, x + 1, y + 1)) for _, x, y in other]
                      for other in before + after if other != piece and other[0][0] == name]
            mine = db.Region([p for p in there.each() for _, x, y in piece if p.inside(db.Point(x, y))]).merged()
            return None if any(not (mine & at).is_empty() for ats in points for at in ats) else mine

        now, new = of(old[name]), of(metal[name])
        if now is None or new is None or now.is_empty() or new.is_empty():
            continue
        if all((metal.get(cut, db.Region()).interacting(new)
                ^ old.get(cut, db.Region()).interacting(now)).is_empty()
               for cut, sides in cuts.items() if name in sides):
            metal[name] = (metal[name].merged() - new + now).merged()
    return metal


def _redraw(layout, cell, table, batches, square_metals=None, layers=None, keep=False):
    """([{layer name: Region}] of every wire, [(rule text, where)]). ``batches``: lists of (Chain, nodes) of one width,
    drawn one list after the other, each with the ones before it in place. ``keep``: a piece of a wire that stays where
    it is keeps its shapes. What is wrong with the wires' metal as it stands (drawn by another check, or next to
    something that changed since) is left out."""
    dbu = layout.dbu
    grid = int(round(table.grid / dbu))
    edits = [edit for batch in batches for edit in batch]
    centrelines = [nodes for _, nodes in edits]
    if any(p.x % grid or p.y % grid for nodes in centrelines for _, p in nodes):
        raise DragError("this wire is off the manufacturing grid")
    if square_metals is None:           # as the Route tool measured a wire with a 45 degree stretch
        leans = any(a[0] == b[0] and slanted(a[1], b[1]) for nodes in centrelines for a, b in zip(nodes, nodes[1:]))
        square_metals = ("met1",) if table.name == "sky130A" and not leans else ()
    if layers is None:                  # the usual ones, and those between them and the wires'
        metals = [metal for metal, _, _, _ in table.stack]
        used = [metals.index(name) for name in DEFAULT_LAYERS[table.name]]
        used += [metals.index(name) for nodes in centrelines for name, _ in nodes]
        layers = metals[min(used):max(used) + 1]

    def start(top, width):
        return Router(top.layout(), top, table, layers=layers, pitch=PITCH, square_metals=square_metals, width=width)

    def put(top, wires, inserted):
        for name, region in wires.items():
            shapes = top.shapes(top.layout().layer(*table.layer(name)))
            inserted += [shapes.insert(polygon) for polygon in region.each()]

    out, violations = [], []
    with _without(layout, cell, table, [chain for chain, _ in edits]) as (top, old):
        less = _covers(top, table, old)
        router = start(top, batches[0][0][0].width)
        points = landed = _touched(router, old)
        everything, inserted = {}, []
        for batch in batches:
            if inserted:
                router = start(top, batch[0][0].width)
            own, others = _sides(router, points)
            index = {layer.name: z for z, layer in enumerate(router.layers)}
            if any(name not in index for _, nodes in batch for name, _ in nodes):
                raise DragError("this wire is on a layer the router does not use")
            drawn = {}
            for chain, nodes in batch:
                metal, _ = router._draw([(index[name], p) for name, p in nodes])
                if keep:
                    metal = _keep(layout, table, chain, nodes, metal)
                router._clean(metal, own, others)
                out.append(metal)
                for name, region in metal.items():
                    drawn[name] = (drawn.get(name, db.Region()) + region).merged()
                    everything[name] = (everything.get(name, db.Region()) + region).merged()
            if batch is not batches[-1]:
                put(top, drawn, inserted)
            points = points + [(nodes[0][0], nodes[0][1].to_dtype(dbu)) for _, nodes in batch]
        # all of them at once, in the layout without them: one alone may be too small, or too close to a gap that
        # another one closes
        if inserted:
            for shape in inserted:
                shape.delete()
            router = start(top, None)
            others = _sides(router, landed)[1]
        now = _problems(router, others, old)
        violations += [v for key, v in _problems(router, others, everything).items() if key not in now]
        put(top, everything, [])
        # the connections the old wires made are still made, and the cuts of others on them still covered
        router.extract()
        joined = {net.cluster_id for name, at in points
                  if (net := router.l2n.probe_net(router.regions[name], at)) is not None}
        if len(joined) > 1:
            box = db.Box()
            for _, s in edits[0][0].shapes:
                box += s.bbox()
            violations.append(("the wire would no longer join what it joined (another wire lands on it?)",
                               box.to_dtype(dbu)))
        violations += less()
    return out, violations


def _nearest(nodes, names, p):
    """(layer name, Point): the point nearest to ``p`` on the nodes and straight runs of the centreline ``nodes`` on the
    layers ``names``, or None."""
    at = [(name, q) for name, q in nodes if name in names]
    for (la, a), (lb, b) in zip(nodes, nodes[1:]):
        if la == lb and la in names and not slanted(a, b):
            box = db.Box(a, b)
            at.append((la, db.Point(min(max(p.x, box.left), box.right), min(max(p.y, box.bottom), box.top))))
    return min(at, key=lambda place: p.distance(place[1]), default=None)


def _all_labels(layout, cell, table, edits):
    """``labels`` of every wire of ``edits`` [(Chain, nodes, shapes)], each label once."""
    out, seen = [], set()
    for edit in edits:
        for li, shape, new in labels(layout, cell, table, *edit, edits=edits):
            if shape not in seen:
                seen.add(shape)
                out.append((li, shape, new))
    return out


def labels(layout, cell, table, chain, nodes, shapes, edits=()):
    """What becomes of the port labels on ``chain`` when it is drawn as ``shapes`` along ``nodes``: [(layer index for
    the new one, Shape, Text or Polygon in its place, or None)]. A label that would be left beside its wire goes to the
    nearest point of it, and a pin shape that would reach past the metal is drawn again as the wire's metal; both on
    another layer when the wire has none left on theirs. ``edits``: all wires that change with it."""
    out, used = [], {name for name, _ in nodes}
    edits = edits or [(chain, nodes, shapes)]

    def own(name):
        """The chain's shapes on layer ``name``."""
        li = layout.find_layer(*table.layer(name))
        return [s for at, s in chain.shapes if at == li]

    def metal(name):
        """All metal on layer ``name`` with the wires drawn again."""
        li = layout.find_layer(*table.layer(name))
        region = db.Region()
        if li is not None:
            inside = db.RecursiveShapeIterator(layout, cell, li)
            mine = {s for wire, _, _ in edits for at, s in wire.shapes if at == li}
            inside.min_depth = 1
            region += db.Region(inside)
            region += db.Region([s.polygon for s in cell.shapes(li).each() if s not in mine and not s.is_text()])
        for _, _, drawn in edits:
            region += drawn.get(name, db.Region())
        return region.merged()

    def on(region, p):
        return not region.interacting(db.Region(db.Box(p, p).enlarged(1, 1))).is_empty()

    for name, ld in table.label.items():
        old = db.Region([s.polygon for s in own(name)])
        if old.is_empty():
            continue
        names = {name} if name in used else used & set(table.label)
        li = layout.find_layer(*ld)
        li_pin = layout.find_layer(*table.pin[name]) if table.pin.get(name, ld) != ld else None
        texts, pins = ([] if at is None else [s for s in cell.shapes(at).each_touching(old.bbox())
                                              if s.is_text() == text] for at, text in ((li, True), (li_pin, False)))
        texts = [s for s in texts if on(old, s.text.position())]
        pins = [s for s in pins if not db.Region(s.polygon).interacting(old).is_empty()]
        there = metal(name) if texts or pins else None
        for shape in texts:
            p = shape.text.position()
            to = None if on(there, p) else _nearest(nodes, names, p)
            if to is not None:
                out.append((layout.layer(*table.label[to[0]]), shape, shape.text.moved(to[1] - p)))
        for shape in pins:
            if (db.Region(shape.polygon) - there).is_empty():
                continue
            to = _nearest(nodes, names, shape.bbox().center())
            if to is None:
                continue
            wire = (there if to[0] == name else metal(to[0])).interacting(shapes.get(to[0], db.Region()))
            under = wire.interacting(db.Region(shape.polygon))
            new = max((wire if under.is_empty() else under).each(), key=lambda polygon: polygon.area(), default=None)
            out.append((layout.layer(*table.pin[to[0]]), shape, new.dup() if new is not None else None))
    return out


def commit(layout, cell, table, plan):
    """Replace the shapes of the plan's wires by the new ones, each in its branch, as one leg recording its centreline,
    and their labels. Returns the new (layer name, Shape) handles."""
    edits = plan.edits()
    old = [s for chain, _, _ in edits for _, s in chain.shapes]
    if not all(shape.is_valid() for shape in old + [s for _, s, _ in plan.labels]):
        raise DragError("the wire changed. Pick it again")
    for shape in old:
        shape.delete()
    for li, shape, new in plan.labels:
        values = shape.properties()
        shape.delete()
        if new is not None:
            made = cell.shapes(li).insert(new)
            for key, value in values.items():
                made.set_property(key, value)
    out = []
    for chain, nodes, shapes in edits:
        branch = Branch.resume(layout, cell, table, chain.key)
        out += branch.insert(shapes, chain.width, [(n, p.x, p.y) for n, p in nodes])
    return out
