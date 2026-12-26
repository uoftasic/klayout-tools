"""Drag a straight run of a routed wire sideways, its neighbours stretching (RTE-10, phase A).

A routed leg records the centreline it was drawn from (``props.ROUTE_PATH``: its corners, and both ends of each
via). The legs of one branch that meet end to end are joined into one ``Chain``. A run is the straight piece
between two corners; dragging it moves it perpendicular to itself, with the vias at its corners, and its two
neighbours (perpendicular to it) get longer or shorter. The edited centreline is drawn again with the router's
own ``_draw`` and ``_clean`` on a copy of the layout without the old legs, and checked there: width, spacing and
minimum area (``_new_violations``), cut spacing, shorts to other nets, and the connections the old wire made.
``commit`` replaces the old legs' shapes by the new ones, in the same branch, as one leg.

Refused, with the reason: a run that ends where the wire lands (a pin, a pad or another wire: phase B adds a
jog there), a run whose neighbour across a via continues straight, a 45 degree stretch (RTE-20) and the runs beside
it, and wires with no record or with a record the shapes no longer match (routed before RTE-10, adopted, hand-drawn
or edited since).

    chain, run = pick(layout, cell, table, at)           # at: a DPoint over a routed wire
    plan = plan_drag(layout, cell, table, chain, run, db.Vector(0, 500))
    if not plan.violations:
        commit(layout, cell, table, plan)
"""

from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.core import props
from klayout_tools.schematic.terminals import inside_point

from . import slant
from .branches import Branch, ownership, width_of
from .maze import Router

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
    run: int
    offset: object                 # db.Vector, dbu: perpendicular to the run, on the grid
    nodes: list                    # the edited centreline
    shapes: dict = field(default_factory=dict)       # layer name -> Region, dbu: the new legs
    violations: list = field(default_factory=list)   # [(rule text, DBox or DEdgePair)]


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
    """The Chains of branch ``key``: its recorded legs, joined where one ends where the next starts."""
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
    return out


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


def pick(layout, cell, table, at, layers=None):
    """(Chain, run index) of the routed run under ``at`` (a DPoint), on the highest layer there; ``layers``: the
    layer indexes to look at (default all). Raises DragError saying why nothing can be dragged there."""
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
        raise DragError("click a routed wire")
    order = {name: k for k, (name, _, _, _) in enumerate(table.stack)}
    best = None
    for key in hits:
        for chain in chains(layout, cell, table, key):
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
        raise DragError("this wire has no centreline to drag (routed before dragging was added, made editable, "
                        "or changed since): unroute and route it again")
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


def perpendicular(chain, run, delta, pitch):
    """``delta`` (a Vector, dbu) cut to its part across run ``run``, so that it ends on a multiple of ``pitch`` (dbu) or
    in line with another run of the wire, which can lie between those (a wire drawn along a wall, RTE-22)."""
    a, b = chain.nodes[run][1], chain.nodes[run + 1][1]
    across = "y" if a.y == b.y else "x"
    at = getattr(a, across)
    to = at + getattr(delta, across)
    places = {int(round(to / pitch)) * pitch, at} | {getattr(p, across) for _, p in chain.nodes}
    d = min(places, key=lambda place: (abs(place - to), place != at)) - at
    return db.Vector(0, d) if a.y == b.y else db.Vector(d, 0)


def moved(chain, run, offset):
    """The centreline with run ``run`` moved by ``offset`` (perpendicular to it) and its neighbours stretched."""
    nodes = chain.nodes
    lo, hi = _group(nodes, run, -1), _group(nodes, run + 1, +1)
    if lo == 0 or hi == len(nodes) - 1:
        raise DragError("this run ends where the wire lands (a pin, a pad or another wire): drag a run "
                        "between two bends")
    a, b = nodes[run][1], nodes[run + 1][1]
    horizontal = a.y == b.y
    for k, j, via in ((lo - 1, lo, lo != run), (hi + 1, hi, hi != run + 1)):
        p, q = nodes[k][1], nodes[j][1]
        if slanted(p, q):
            raise DragError("the wire goes on at 45 degrees at this run's end: drag a run between two right-angled bends")
        if (p.x == q.x) != horizontal:
            raise DragError("the wire goes on straight %s at this run's end: drag a run between two bends"
                            % ("through the via" if via else "(it turns back on itself there)"))
    out = list(nodes)
    for k in range(lo, hi + 1):
        out[k] = (nodes[k][0], nodes[k][1] + offset)
    return _simplify(out)


def plan_drag(layout, cell, table, chain, run, offset, square_metals=None):
    """A DragPlan: run ``run`` of ``chain`` moved by ``offset`` (a Vector, dbu, made perpendicular and snapped
    to the grid), drawn and checked on a copy of the layout. The live layout is not changed."""
    pitch = int(round(PITCH / layout.dbu))
    offset = perpendicular(chain, run, offset, pitch)
    nodes = moved(chain, run, offset)
    if offset == db.Vector():
        nodes = list(chain.nodes)
    shapes, violations = redraw(layout, cell, table, chain, nodes, square_metals)
    return DragPlan(chain, run, offset, nodes, shapes, violations)


def redraw(layout, cell, table, chain, nodes, square_metals=None, layers=None):
    """({layer name: Region}, [(rule text, where)]) of ``chain`` drawn along the centreline ``nodes`` instead of its
    own, on a copy of the layout; the live layout is not changed. ``layers``: the metals the router may use, when not
    its usual ones."""
    dbu = layout.dbu
    grid = int(round(table.grid / dbu))
    if any(p.x % grid or p.y % grid for _, p in nodes):
        raise DragError("this wire is off the manufacturing grid")
    if square_metals is None:           # as the Route tool measured a wire with a 45 degree stretch
        leans = any(a[0] == b[0] and slanted(a[1], b[1]) for a, b in zip(nodes, nodes[1:]))
        square_metals = ("met1",) if table.name == "sky130A" and not leans else ()
    from klayout_tools.schematic import abstract
    scratch = db.Layout()
    scratch.assign(layout)
    with abstract.shared(scratch, layout):
        top = scratch.cell(cell.cell_index())
        old = {}
        for li, shape in chain.shapes:
            value = shape.property(props.ROUTE_BRANCH)
            twin = next((o for o in top.shapes(li).each_touching(shape.bbox())
                         if o.property(props.ROUTE_BRANCH) == value and o.polygon == shape.polygon), None)
            if twin is None:
                raise DragError("the wire changed. Pick it again")
            old.setdefault(li, db.Region()).insert(shape.polygon)
            twin.delete()
        router = Router(scratch, top, table, layers=layers, pitch=PITCH, square_metals=square_metals, width=chain.width)
        index = {layer.name: z for z, layer in enumerate(router.layers)}
        if any(name not in index for name, _ in nodes):
            raise DragError("this wire is on a layer the router does not use")
        # what the old wire joined: the pieces of metal it overlapped, and a point on each
        probes, nets = [], {}
        for layer in router.layers:
            li = scratch.find_layer(*table.layer(layer.name))
            region = router.regions.get(layer.name)
            if li not in old or region is None:
                continue
            for poly in region.interacting(old[li]).each():
                at = inside_point(poly, dbu)
                net = router.l2n.probe_net(region, at)
                if net is not None:
                    probes.append((layer.name, at))
                    nets.setdefault(net.cluster_id, net)
        own = [router._own(list(nets.values()), layer.name) for layer in router.layers]
        others = [(router._region(layer.name) - own[z]).merged() for z, layer in enumerate(router.layers)]

        def draw(centreline):
            """The centreline's metal, cleaned up, and its problems as {key: (rule text, where)}."""
            drawn, _ = router._draw([(index[name], p) for name, p in centreline])
            router._clean(drawn, own, others)
            found = list(router._new_violations(drawn))
            for z, layer in enumerate(router.layers):
                metal = drawn.get(layer.name)
                if metal is not None:
                    found += [("%s: would short to another net" % layer.name, poly.bbox().to_dtype(dbu))
                              for poly in others[z].interacting(metal).each()]
            for v in router.vias:
                cuts = drawn.get(v.cut)
                if cuts is not None:
                    found += [("%s space < %g" % (v.cut, v.space * dbu), ep.to_dtype(dbu))
                              for ep in cuts.separation_check(router._region(v.cut), v.space).each()]
            return drawn, {(text, str(where)): (text, where) for text, where in found}

        # what the wire as it stands would be reported for (drawn by another check, or next to something that
        # changed since) is not the drag's doing
        _, known = draw(chain.nodes)
        shapes, found = draw(nodes)
        violations = [v for k, v in found.items() if k not in known]
        # the connections the old wire made are still made
        for name, region in shapes.items():
            top.shapes(scratch.layer(*table.layer(name))).insert(region)
        router.extract()
        joined = {router.l2n.probe_net(router.regions[name], at).cluster_id
                  for name, at in probes if router.l2n.probe_net(router.regions[name], at) is not None}
        if len(joined) > 1:
            box = db.Box()
            for _, s in chain.shapes:
                box += s.bbox()
            violations.append(("the wire would no longer join what it joined (another wire lands on it?)",
                               box.to_dtype(dbu)))
    return shapes, violations


def commit(layout, cell, table, plan):
    """Replace the chain's shapes by the plan's, in the same branch, as one leg recording its centreline.
    Returns the new (layer name, Shape) handles."""
    for _, shape in plan.chain.shapes:
        if not shape.is_valid():
            raise DragError("the wire changed. Pick it again")
    for _, shape in plan.chain.shapes:
        shape.delete()
    branch = Branch.resume(layout, cell, table, plan.chain.key)
    return branch.insert(plan.shapes, plan.chain.width, [(n, p.x, p.y) for n, p in plan.nodes])
