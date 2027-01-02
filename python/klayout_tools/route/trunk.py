"""Pin-to-trunk routing (RTE-7): a straight wire drawn for a net, and every piece of the net joined to it by a wire of
its own.

    t = Trunk(layout, cell, sidecar, table, "VDD", width=2.0)
    line = t.line("met3", DPoint(0, 10), DPoint(40, 10))    # the wire, and what is in its way (``Line.blocked``)
    result = t.draw(line)                                   # inserted, its pins tapped onto it

The taps are routed by ``maze.Router`` at the net's rules, the nearest piece first. Each ends on the trunk itself, not
on another tap, so that no pin's current runs through the wire of another; only a piece with no such way lands anywhere
on the net. When a piece is left over, the taps are drawn again with it first, and the better attempt is kept. ``tap``
does the same for metal that is there already, such as a wire drawn with the Route tool.
"""

from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.core import limits

from . import maze
from .branches import ownership
from .interactive import landing
from .rules import Rule

ROUNDS = 2             # further attempts, the pieces that were left over first


@dataclass
class Line:
    net: str
    layer: str
    a: object                                      # db.Point, on the axis of the wire
    b: object
    width: float                                   # um
    box: object                                    # db.DBox as drawn
    blocked: list = field(default_factory=list)    # [(reason, DBox)]


@dataclass
class Result:
    net: str
    trunk: object = None                           # maze.Route, None when the metal was there
    taps: list = field(default_factory=list)       # [maze.Route] that end on the trunk
    others: list = field(default_factory=list)     # [maze.Route] that end elsewhere on the net
    failed: list = field(default_factory=list)     # [(pin, reason)]

    @property
    def routes(self):
        return ([self.trunk] if self.trunk else []) + self.taps + self.others


def _on_box(box, p):
    """The point of ``box`` nearest ``p``."""
    return type(p)(min(max(p.x, box.left), box.right), min(max(p.y, box.bottom), box.top))


def metals_to(layout, table, layers, number):
    """``layers`` and the metals above them up to metal ``number`` (5: met5, metal5), which the router leaves out by
    itself. ValueError when the PDK has no such metal or the layout may not use it (``core.limits``)."""
    def digits(name):
        return int("".join(ch for ch in name if ch.isdigit()) or 0)
    up = [entry[0] for entry in table.stack]
    name = next((n for n in up if digits(n) == number), None)
    if name is None:
        raise ValueError("there is no metal %d" % number)
    why = limits.metal_reason(layout, table, name)
    if why:
        raise ValueError(why)
    return layers if name in layers else layers + up[up.index(layers[-1]) + 1:up.index(name) + 1]


def branch_metal(layout, cell, table, branch):
    """{layer name: Region} of the routed wire ``branch`` ((order, uid), as in ``branches.ownership``)."""
    out = {}
    for name in [entry[0] for entry in table.stack]:
        li = layout.find_layer(*table.layer(name))
        shapes = [s for s in cell.shapes(li).each() if (tag := ownership(s)) is not None and tag[0] == branch] \
            if li is not None else []
        if shapes:
            out[name] = db.Region([s.polygon for s in shapes]).merged()
    return out


class Trunk:
    """The trunk of ``net`` in a linked cell. ``width``: um, of the trunk and the taps, where it is more than the net's
    rule (``rules``: {net: ``rules.Rule``}); ``Trunk.width`` changes the trunk's alone. ``KeyError`` for a net without
    pins."""

    def __init__(self, layout, cell, sidecar, table, net, width=None, rules=None, layers=None):
        from klayout_tools.schematic.check import port_terminals
        self.ly, self.cell, self.net = layout, cell, net
        kw = dict(layers=layers) if layers else {}
        self.router = maze.router_of(layout, cell, sidecar, table, width=width, rules=rules, taper=True, **kw)
        r = self.router
        terms = maze.net_terminals(layout, cell, sidecar, table, (r.l2n, r.regions))
        for t in port_terminals(layout, cell, set(sidecar.get("ports", ())), table):
            terms.setdefault(t.name, []).append(t)
        self.terms = terms
        if not self.terms.get(net):
            raise KeyError("net %s has no pins here" % net)
        self.rule = r.rules.get(net.upper()) or Rule()
        self.width = max(width or 0.0, self.rule.width or 0.0) or None
        self.tap_width = width
        self._look()

    # -- what is there ---------------------------------------------------------------------------------
    def _look(self):
        """The net's metal and everything else, by layer, from the router's extraction."""
        r = self.router
        found = {n.cluster_id: n for n in (maze._net_or_none(r, t) for t in self.terms[self.net]) if n}
        self.own = [r._own(list(found.values()), layer.name) for layer in r.layers]
        self.rest = [(r._region(layer.name) - own).merged() for layer, own in zip(r.layers, self.own)]
        self.plates = db.Region()
        index = {layer.name: z for z, layer in enumerate(r.layers)}
        for mim in r.mims:
            if mim.metal in index:
                self.plates += r._capacitors(mim).interacting(self.own[index[mim.metal]])

    def pieces(self):
        """{cluster: [Terminal]}: the net's pins by the piece of metal they are on."""
        out = {}
        for t in self.terms[self.net]:
            n = maze._net_or_none(self.router, t)
            if n is not None:
                out.setdefault(n.cluster_id, []).append(t)
        return out

    def _name(self, layer, box):
        """The net of the metal in ``box`` on ``layer``, in words."""
        r = self.router
        there = self.rest[layer] & db.Region(box)
        for poly in there.each_merged():
            from klayout_tools.schematic.terminals import inside_point
            n = r.l2n.probe_net(r.regions[r.layers[layer].name], inside_point(poly, self.ly.dbu))
            for net, ts in self.terms.items() if n is not None else ():
                if any((m := maze._net_or_none(r, t)) and m.cluster_id == n.cluster_id for t in ts):
                    return net
        return "another net"

    # -- the line --------------------------------------------------------------------------------------
    def layer_for(self, a, b):
        """The name of the layer the router likes best for a wire from ``a`` to ``b``: the lowest of the cheapest."""
        across = 0 if abs(b.x - a.x) >= abs(b.y - a.y) else 1
        return min(self.router.layers, key=lambda layer: layer.cost[across]).name

    def line(self, layer, a, b, names=True):
        """The Line on ``layer`` from ``a`` (DPoint) straight across or up to beside ``b``, with what is in its way.
        ``names=False``: without saying whose metal that is, which takes longer."""
        r, dbu, g = self.router, self.ly.dbu, self.router.grid
        z = next(k for k, l_ in enumerate(r.layers) if l_.name == layer)
        if abs(b.x - a.x) >= abs(b.y - a.y):
            b = db.DPoint(b.x, a.y)
        else:
            b = db.DPoint(a.x, b.y)
        a, b = (db.Point(*(int(round(v / dbu / g)) * g for v in (p.x, p.y))) for p in (a, b))
        r.set_width(self.width, self.rule.vias)
        rule = r.layers[z]
        box = db.Box(a, b).enlarged(rule.w // 2, rule.w // 2)
        out = Line(self.net, layer, a, b, rule.w * dbu, box.to_dtype(dbu))
        space = rule.s_wide if rule.wide_wire else rule.s
        near = self.rest[z] & db.Region(box.enlarged(rule.s_wide, rule.s_wide))
        hit = near & db.Region(box)
        for poly in hit.merged().each():
            out.blocked.append(("%s of %s is in the way" % (layer, self._name(z, poly.bbox()) if names else
                                                            "another net"), poly.bbox().to_dtype(dbu)))
        if not out.blocked:
            for pair in db.Region(box).separation_check(near, space, False, db.Metrics.Euclidian).each():
                wall = pair.second.bbox().enlarged(1, 1)
                out.blocked.append(("closer than %g um to %s of %s" % (
                    space * dbu, layer, self._name(z, wall) if names else "another net"), pair.bbox().to_dtype(dbu)))
        return out

    def _route_of(self, line):
        """The maze.Route of ``line``, cleaned up against the net's own metal and checked."""
        r = self.router
        z = next(k for k, l_ in enumerate(r.layers) if l_.name == line.layer)
        r.set_width(self.width, self.rule.vias)
        shapes, route = r._draw([(z, line.a), (z, line.b)], self.net)
        r._clean(shapes, self.own, self.rest)
        kept, r.own_plates = r.own_plates, self.plates
        try:
            route.violations = r._new_violations(shapes)
        finally:
            r.own_plates = kept
        route.shapes = shapes
        return route

    def draw(self, line):
        """Insert ``line`` and tap the net's pieces onto it. Returns the Result; NoRoute, with nothing drawn, when
        something is in the way of the line or no pin can be joined to it."""
        if line.blocked:
            raise maze.NoRoute(line.blocked[0][0])
        if line.a == line.b:
            raise maze.NoRoute("the trunk has no length")
        route = self._route_of(line)
        if route.violations:
            raise maze.NoRoute("it would break a rule: %s" % route.violations[0][0])
        route.insert(self.ly, self.cell, self.router.T)
        self.router.extract()
        out = self.tap({line.layer: db.Region(line.box.to_itype(self.ly.dbu))})
        out.trunk = route
        if not out.taps and not out.others and not self._joined(line):
            maze._take_out(self.ly, self.cell, [route])
            self.router.extract()
            raise maze.NoRoute("no pin of %s can be joined to it: %s" % (
                self.net, "; ".join("%s: %s" % f for f in out.failed[:2]) or "none has metal"))
        return out

    def _joined(self, line):
        at = self._terminal({line.layer: db.Region(line.box.to_itype(self.ly.dbu))})
        return self.router._net(at).cluster_id in self.pieces()

    # -- the taps --------------------------------------------------------------------------------------
    def _terminal(self, metal, near=None):
        """A Terminal on ``metal`` ({layer: Region}), at the point nearest ``near`` (DPoint)."""
        from klayout_tools.schematic.terminals import Terminal
        best = None
        for name, region in metal.items():
            for part in region.decompose_trapezoids_to_region().each() if not region.is_box() else region.each():
                box = part.bbox().enlarged(-1, -1).to_dtype(self.ly.dbu)
                p = box.center() if near is None or not part.is_box() else _on_box(box, near)
                d = p.distance(near) if near is not None else -part.area()
                if best is None or d < best[0]:
                    best = (d, name, p)
        _, name, p = best
        return Terminal(None, "trunk", name, p, db.DBox(p, p))

    def _todo(self, metal):
        """[(distance, pin, its Terminal on the trunk)] of the pieces that are not on the trunk's yet."""
        trunk = self.router._net(self._terminal(metal)).cluster_id
        out = []
        for cluster, ts in self.pieces().items():
            if cluster == trunk:
                continue
            at = [(t.at.distance((to := self._terminal(metal, t.at)).at), k, t, to) for k, t in enumerate(ts)]
            d, _, pin, to = min(at, key=lambda c: c[:2])
            out.append((d, pin, to))
        return sorted(out, key=lambda c: (c[0], str(c[1].at)))

    def _attempt(self, metal, first=()):
        """([Route], {pin's place: (pin, reason)}): every piece tapped, those with a pin in ``first`` first."""
        routes, missed = [], {}
        while True:
            todo = [t for t in self._todo(metal) if str(t[1].at) not in missed]
            if not todo:
                return routes, missed
            _, pin, to = min(todo, key=lambda c: (str(c[1].at) not in first, c[0]))
            try:
                start = landing(self.router, pin) or pin.at
                routes.append(self.router.route_to(pin, [to], self.net, insert=True, focus=(start, to.at),
                                                   onto=metal))
            except maze.NoRoute as e:
                missed[str(pin.at)] = (pin, str(e))

    def tap(self, metal):
        """Join every piece of the net to ``metal`` ({layer name: Region}), which is on the net or on none. Returns the
        Result."""
        self.router.set_width(self.tap_width)
        routes, missed = self._attempt(metal)
        first = list(missed)
        for _ in range(ROUNDS if missed and routes else 0):
            maze._take_out(self.ly, self.cell, routes)
            self.router.extract()
            again, left = self._attempt(metal, first)
            if len(left) < len(missed):
                routes, missed = again, left
            else:                                                       # no better: as it was
                maze._take_out(self.ly, self.cell, again)
                for route in routes:
                    route.insert(self.ly, self.cell, self.router.T)
                self.router.extract()
            more = [at for at in left if at not in first]
            if not missed or not more:
                break
            first = more + first
        out = Result(self.net, taps=routes)
        for pin, why in missed.values():
            left = [t for _, t, _ in self._todo(metal)]
            if not any(t.at == pin.at for t in left):
                continue                                                # joined by another piece's wire
            try:
                to = self._terminal(metal, pin.at)
                out.others.append(self.router.route_to(pin, [to], self.net, insert=True))
            except maze.NoRoute:
                out.failed.append((".".join(n for n in (pin.instance, pin.name) if n), why))
        return out
