"""Shields (RTE-7): metal of a quiet net beside the wires of a sensitive one, on both sides wherever there is room.

    result = shield.shield(layout, cell, sidecar, table, "VOUT", "VSS")     # drawn and tied; not checked
    result.coverage                                                         # {layer: share of the band that is shield}

It comes after routing. On each layer, the band beside the net's wires (from its spacing to ``checker.SHIELD_BAND``) that is
free of everything else is filled with the other net's metal, as wide as there is room for, and each piece is joined to
that net by the router. A piece that cannot be joined is taken out again: metal on no net would couple the wire to what
is on its other side. So a shield is as complete as the room around the wire allows, and the result says how complete.

The shapes carry ``props.ROUTE_SHIELD`` with the net they are for. ``remove`` takes them out, and ``shield`` does so first,
so that it can be run again after the wires changed.
"""

from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.core import props

from . import maze
from .branches import Branch, ownership
from .rules import Rule

LEAST = 1.0             # um: a shorter piece is not worth its via


@dataclass
class Result:
    net: str
    by: str
    coverage: dict = field(default_factory=dict)    # {layer name: share of the band beside the net that is shield}
    before: dict = field(default_factory=dict)      # the same without the new metal
    pieces: int = 0
    area: float = 0.0                               # um2 of shield metal
    left: list = field(default_factory=list)        # [(layer name, DBox, reason)]: pieces that could not stay
    routes: list = field(default_factory=list)      # the ties


def shapes_for(layout, cell, net=None):
    """The shield shapes in ``cell``, those for ``net`` or all."""
    return [s for li in layout.layer_indexes() for s in cell.shapes(li).each()
            if (v := s.property(props.ROUTE_SHIELD)) is not None and (net is None or v == net.upper())]


def remove(layout, cell, net=None):
    """Take the shields for ``net`` (or all) out of ``cell``. Returns how many shapes that were."""
    shapes = shapes_for(layout, cell, net)
    for s in shapes:
        s.delete()
    return len(shapes)


def _metal(router, terms, net):
    """[Region per layer]: the metal of the pieces of ``net``."""
    found = {n.cluster_id: n for n in (maze._net_or_none(router, t) for t in terms.get(net, ())) if n}
    return [router._own(list(found.values()), layer.name) for layer in router.layers]


def _own_wires(layout, cell, table, layer, metal):
    """The part of ``metal`` that is drawn in the cell itself: the net's routing, as the checker takes it."""
    li = layout.find_layer(*table.layer(layer.name))
    return (db.Region(cell.shapes(li)) & metal).merged() if li is not None else db.Region()


def _pieces(router, z, wires, rest, gap, outer):
    """The shield metal there is room for beside ``wires`` on layer ``z``: Polygons. ``rest``: everything else on the layer,
    ``gap`` to ``outer`` (dbu): the band beside the wires."""
    layer = router.layers[z]
    near = rest & db.Region(wires.bbox().enlarged(outer + layer.s_wide, outer + layer.s_wide))
    walls = near.sized(layer.s) + router._broad(layer, wires.bbox().enlarged(outer, outer)).sized(layer.s_wide)
    for mim in router.mims:
        caps = router._capacitors(mim)
        if mim.metal == layer.name and not caps.is_empty():
            walls += caps.sized(mim.space + mim.grow)
    walls += wires.sized(gap)
    # the inside of a bend, where two stretches would come closer than the spacing, is one piece
    band = wires.sized(outer)
    half = layer.s // 2 + router.grid
    band = band.sized(half).sized(-half) - walls
    thin = layer.w_min // 2 - 1
    band = (band.sized(-thin).sized(thin) & band).merged()
    for _ in range(6):
        # two blocks that meet at a corner only, or pass an obstacle's corner too close to each other: cut them back
        # until they are apart
        bad = band.space_check(layer.s, False, db.Metrics.Euclidian) + band.width_check(
            layer.w_min, False, db.Metrics.Euclidian)
        if bad.is_empty():
            break
        cut = db.Region([box.enlarged(2 * router.grid, 2 * router.grid) for box in
                         (router._on_grid(pair.bbox()) for pair in bad.each())])
        band = ((band - cut).sized(-thin).sized(thin) & (band - cut)).merged()
    least = max(layer.area / router.ly.dbu ** 2, layer.w_min * LEAST / router.ly.dbu)
    return [p for p in band.each() if p.area() >= least and max(p.bbox().width(), p.bbox().height()) * router.ly.dbu
            >= LEAST]


def _tag(layout, cell, branch, net):
    for li in layout.layer_indexes():
        for s in [s for s in cell.shapes(li).each() if (tag := ownership(s)) is not None and tag[0] == branch]:
            s.set_property(props.ROUTE_SHIELD, net.upper())


def shield(layout, cell, sidecar, table, net, by, layers=None, rules=None, routing=None, band=None):
    """Draw the shield of ``net`` with metal of net ``by`` and tie it. ``layers``: names, all routing layers the net's wires
    use when None. ``rules``: {net: ``rules.Rule``}; the net's spacing holds for its shield too. ``routing``: the layers
    the ties may use. Returns the Result; KeyError for a net without pins, ``maze.NoRoute`` when the net has no wires."""
    from klayout_tools.matching.checker import SHIELD_BAND, shield_band
    from klayout_tools.schematic.check import port_terminals
    band = SHIELD_BAND if band is None else band
    if net.upper() == by.upper():
        raise ValueError("%s can't shield itself" % net)
    remove(layout, cell, net)
    # the ties are drawn at the minimum: they carry no current
    apart = {n: Rule(None, r.spacing, 1) for n, r in (rules or {}).items() if r.spacing}
    router = maze.router_of(layout, cell, sidecar, table, rules=apart, taper=True,
                            **(dict(layers=routing) if routing else {}))
    terms = maze.net_terminals(layout, cell, sidecar, table, (router.l2n, router.regions))
    for t in port_terminals(layout, cell, set(sidecar.get("ports", ())), table):
        terms.setdefault(t.name, []).append(t)
    for name in (net, by):
        if not terms.get(name):
            raise KeyError("net %s has no pins here" % name)
    dbu = layout.dbu
    spacing = (router.rules.get(net.upper()) or Rule()).spacing or 0.0
    other = (router.rules.get(by.upper()) or Rule()).spacing or 0.0
    metal = _metal(router, terms, net)
    out = Result(net, by)
    drawn, wires = [], {}
    quiet = _metal(router, terms, by)
    for z, layer in enumerate(router.layers):
        if layers and layer.name not in layers:
            continue
        mine = _own_wires(layout, cell, table, layer, metal[z])
        if mine.is_empty():
            continue
        wires[z] = mine
        out.before[layer.name] = shield_band(mine, quiet[z], band, spacing, dbu)
        gap = max(layer.s, int(round(max(spacing, other) / dbu)))
        if not router._broad(layer, mine.bbox()).interacting(mine).is_empty():
            gap = max(gap, layer.s_wide)
        outer = max(int(round((spacing + band) / dbu)), gap + layer.w_min)
        rest = (router._region(layer.name) - mine).merged()
        drawn += [(z, p) for p in _pieces(router, z, mine, rest, gap, outer)]
    if not wires:
        raise maze.NoRoute("%s has no wires on %s" % (net, ", ".join(layers) if layers else "the routing layers"))

    todo = []                                   # [(layer index, Polygon, branch)], the largest first
    for z, p in sorted(drawn, key=lambda d: (-d[1].area(), str(d[1]))):
        name = router.layers[z].name
        shapes = {name: db.Region(p)}
        if router._new_violations(shapes):
            out.left.append((name, p.bbox().to_dtype(dbu), "it would break a rule"))
            continue
        branch = Branch(layout, cell, table)
        branch.insert(shapes)
        _tag(layout, cell, (branch.order, branch.uid), net)
        todo.append((z, p, (branch.order, branch.uid)))
    router.extract()
    router.joining = True
    tied = list(terms[by])
    why = {}
    while todo:                                 # a piece may be reached over one that is tied already
        again = []
        for z, p, branch in todo:
            at = _inside(router.layers[z].name, p, dbu)
            try:
                route = router.route_to(at, tied, by, insert=True)
            except maze.NoRoute as e:
                if "already connected" not in str(e):
                    why[branch] = str(e)
                    again.append((z, p, branch))
                    continue
            else:
                if route.violations:
                    maze._take_out(layout, cell, [route])
                    router.extract()
                    why[branch] = "its tie would break a rule"
                    again.append((z, p, branch))
                    continue
                _tag(layout, cell, route.branch, net)
                out.routes.append(route)
            tied.append(at)
            out.pieces += 1
            out.area += p.area() * dbu * dbu
        if len(again) == len(todo):
            break
        todo = again
    gone = {branch for _, _, branch in todo}
    for s in shapes_for(layout, cell, net) if gone else ():
        if ownership(s)[0] in gone:
            s.delete()
    out.left += [(router.layers[z].name, p.bbox().to_dtype(dbu), why[branch]) for z, p, branch in todo]
    router.extract()
    quiet = _metal(router, terms, by)
    out.coverage = {router.layers[z].name: shield_band(mine, quiet[z], band, spacing, dbu) for z, mine in wires.items()}
    return out


def _inside(name, polygon, dbu):
    """A Terminal on the shield piece ``polygon``."""
    from klayout_tools.schematic.terminals import Terminal, inside_point
    at = inside_point(polygon, dbu)
    return Terminal(None, "shield", name, at, db.DBox(at, at))


def text(result):
    """The result in a line: "VOUT shielded by VSS: met1 61 %, met2 70 % (4 pieces)"."""
    parts = ["%s %.0f %%" % (name, 100 * share) for name, share in result.coverage.items()]
    out = "%s shielded by %s: %s of the band beside its wires (%d pieces)" % (
        result.net, result.by, ", ".join(parts), result.pieces)
    if result.left:
        out += "; %d pieces left out: %s" % (len(result.left), result.left[0][2])
    return out


def of_constraints(constraints):
    """[(net, by, layers or None)] of the constraint file's ``shield`` entries."""
    return [(s["net"], s["with"], s.get("layers")) for s in constraints.shield]
