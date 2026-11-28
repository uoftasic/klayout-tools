"""One connection at a time: an A* maze router over a fine grid, legal by
construction against the PDK's rule table (``pdk_rules``).

A connection joins two pieces of one net, each given by a terminal (an
``sdl`` Terminal: a conductor layer and a point on it, e.g. the two ends of a
flight line). The layout is extracted (``sdl.check.extract``); the two pieces'
metal is where the route may start and end, every other shape on a routing
layer is an obstacle.

The grid: nodes every ``pitch`` (0.05 um) in a window around the connection,
one plane per routing layer (sky130A: li, met1, met2, met3; gf180mcuD:
metal1..metal3). A wire is a square of its layer's minimum width moved from
node to node; a via a cut with square pads (the larger enclosure on all
sides). A node is free for a wire when it lies outside every obstacle grown
by the layer's spacing (the wide-metal spacing next to wide shapes) plus half
the wire width, with round corners (Euclidean distance, as the decks measure
it), so a wire on free nodes keeps spacing; a via node likewise with half
the pad, on both layers, and away from other cuts by the cut spacing. Two
free neighbours are joined safely because every grown obstacle is wider than
the pitch.

Wires cost their length times a per-layer, per-direction factor (preferred
direction 1, the other 3; li 4: it is there to reach li-only terminals, such
as Magic's guard rings on sky130A); a via costs ``VIA_COST``.

After the search: gaps narrower than the spacing between the new metal and
the net's own (notches, also corner to corner) are filled. A route starts and ends where its wire
fits inside the metal it lands on; on metal narrower than the wire it may
overhang a corner, and the neck that leaves is closed with a box. The window
is checked for width and space (Euclidean, as the decks measure) before and
after. If anything is new, the search runs again with the wire kept away
from it (``RETRIES`` times); what remains is reported in ``Route.violations``.
"""

import heapq
from dataclasses import dataclass, field

import klayout.db as db
import numpy as np

from pdk_rules import ROUTING_LAYERS as DEFAULT_LAYERS

from .branches import Branch

# cost per um along x and along y
COST = {"li": (4.0, 4.0), "met1": (1.5, 1.5), "met2": (3.0, 1.0), "met3": (1.0, 3.0), "met4": (3.0, 1.0),
        "metal1": (1.5, 1.5), "metal2": (3.0, 1.0), "metal3": (1.0, 3.0), "metal4": (3.0, 1.0)}
VIA_COST = 1.0
RETRIES = 3            # searches again, around what the last one broke


class NoRoute(RuntimeError):
    pass


@dataclass
class _Layer:
    name: str
    w: int              # wire width, dbu
    s: int              # spacing
    s_wide: int         # spacing next to wide metal
    wide: int           # what counts as wide (either side at least this)
    area: float         # um2
    cost: tuple


@dataclass
class _Via:
    cut: str
    size: int
    space: int
    pad: tuple          # (lower, upper) half sizes, dbu


@dataclass
class Route:
    net: str
    shapes: dict = field(default_factory=dict)       # layer name -> Region (dbu)
    length: float = 0.0                              # um of wire
    vias: int = 0
    violations: list = field(default_factory=list)   # [(rule text, DEdgePair or DBox)]

    landings: tuple = ()  # actual first and last grid points (um)

    def insert(self, layout, cell, table):
        Branch(layout, cell, table).insert(self.shapes)


class Router:
    """Routes connections in ``top`` (a cell of ``layout``) with the rules of ``table``."""

    def __init__(self, layout, top, table, layers=None, pitch=0.05, margin=3.0, square_metals=()):
        self.ly, self.top, self.T = layout, top, table
        dbu = layout.dbu
        self.p = int(round(pitch / dbu))
        self.grid = max(int(round(table.grid / dbu)), 1)
        self.margin = int(round(margin / dbu))
        self.square_metals = set(square_metals)
        names = layers or DEFAULT_LAYERS[table.name]
        self.layers = []
        for n in names:
            w, s = table.width_space(n)
            wide = table.rules.get(n + "_s_wide")
            area = table.rules.get(n + "_area")
            self.layers.append(_Layer(n, int(round(w / dbu)), int(round(s / dbu)),
                                      int(round((wide.value if wide else s) / dbu)),
                                      int(round(wide.wide / dbu)) if wide else 1 << 40,
                                      area.value if area else 0.0, COST.get(n, (1.0, 1.0))))
        stack = {m: (cut, lo, hi) for m, cut, lo, hi in table.stack}
        self.vias = []
        for lo, hi in zip(names, names[1:]):
            cut, e_lo, e_hi = stack[lo]
            size = table.um(cut)
            self.vias.append(_Via(cut, int(round(size / dbu)), int(round(table.um(cut + "_s") / dbu)),
                                  (int(round((size / 2 + table.um(e_lo)) / dbu)),
                                   int(round((size / 2 + table.um(e_hi)) / dbu)))))
        self.extract()

    # ------------------------------------------------------------------ connectivity
    def extract(self):
        """Extract the layout again (after routes were inserted)."""
        from sdl import check
        self.l2n, self.regions = check.extract(self.ly, self.top, self.T)

    def _net(self, term):
        reg = self.regions.get(term.layer)
        net = self.l2n.probe_net(reg, term.at) if reg is not None else None
        if net is None:
            raise NoRoute("%s.%s: on no conductor" % (term.instance, term.name))
        return net

    def _region(self, name):
        if name in self.regions:
            return self.regions[name]
        li = self.ly.find_layer(*self.T.layer(name))
        return db.Region(self.top.begin_shapes_rec(li)).merged() if li is not None else db.Region()

    def _own(self, nets, name):
        out = db.Region()
        if name in self.regions:
            for n in nets:
                out += self.l2n.shapes_of_net(n, self.regions[name], True)
        return out.merged()

    # ------------------------------------------------------------------ grid
    def _grid(self, window):
        p = self.p
        x0, y0 = (window.left // p) * p, (window.bottom // p) * p
        nx, ny = (window.right - x0) // p + 1, (window.top - y0) // p + 1
        return x0, y0, nx, ny

    def _mark(self, mask, box, grow, strict=True, grow_y=None):
        """Set the nodes of ``mask`` inside ``box`` grown by ``grow`` (dbu; ``grow_y`` along y if given); strictly
        inside unless not ``strict``."""
        p, x0, y0 = self.p, self.x0, self.y0
        gy = grow if grow_y is None else grow_y
        l, b, r, t = box.left - grow - x0, box.bottom - gy - y0, box.right + grow - x0, box.top + gy - y0
        if strict:
            i0, i1, j0, j1 = l // p + 1, -(-r // p) - 1, b // p + 1, -(-t // p) - 1
        else:
            i0, i1, j0, j1 = -(-l // p), r // p, -(-b // p), t // p
        i0, j0 = max(i0, 0), max(j0, 0)
        i1, j1 = min(i1, mask.shape[1] - 1), min(j1, mask.shape[0] - 1)
        if i0 <= i1 and j0 <= j1:
            mask[j0:j1 + 1, i0:i1 + 1] = True

    def _ends(self, mask, region, hw, snap=False):
        """Where a route may start or end on ``region``: where the wire's end square fits inside it (no neck where
        the two meet), or, on metal narrower than the wire (Magic's li ring), anywhere on it.
        Manual snaps keep minimum-width centrelines and reach them from the closest grid row or column."""
        inset = max(hw - 1, 0) if snap else hw
        slack = min(self.p // 2, inset) if snap else 0
        for bx in self._boxes(region.sized(-inset)):
            gx = gy = 0
            if slack:
                # When an interval has no grid node, admit the closest one.
                if (bx.left - self.x0 - 1) // self.p == (bx.right - self.x0) // self.p:
                    gx = slack
                if (bx.bottom - self.y0 - 1) // self.p == (bx.top - self.y0) // self.p:
                    gy = slack
            self._mark(mask, bx, gx, strict=False, grow_y=gy)
        if not mask.any():
            for bx in self._boxes(region):
                self._mark(mask, bx, 0, strict=False)

    @staticmethod
    def _boxes(region):
        for poly in region.each():
            for piece in poly.decompose_trapezoids():
                yield piece.bbox()

    def _keep_away(self, mask, box, inner, space):
        """Set the nodes where a square of half-size ``inner`` centred on the node would come closer than ``space``
        to ``box``, measured as the decks measure (Euclidean): ``box`` grown by ``inner``, then by ``space`` with
        round corners. (Growing by ``inner + space`` square would forbid up to 41 % more at the corners: enough,
        at gf180mcuD's metal1 spacing, to leave no landing on a gate contact pad next to its source and drain.)"""
        self._mark(mask, box, inner + space, grow_y=inner)
        self._mark(mask, box, inner, grow_y=inner + space)
        p, x0, y0 = self.p, self.x0, self.y0
        ny, nx = mask.shape
        g = box.enlarged(inner, inner)
        for cx, cy in ((g.left, g.bottom), (g.left, g.top), (g.right, g.bottom), (g.right, g.top)):
            i0, i1 = max(-(-(cx - space - x0) // p), 0), min((cx + space - x0) // p, nx - 1)
            j0, j1 = max(-(-(cy - space - y0) // p), 0), min((cy + space - y0) // p, ny - 1)
            if i0 > i1 or j0 > j1:
                continue
            xs = x0 + np.arange(i0, i1 + 1) * p - cx
            ys = y0 + np.arange(j0, j1 + 1) * p - cy
            near = xs[None, :] ** 2 + ys[:, None] ** 2 < space * space
            mask[j0:j1 + 1, i0:i1 + 1] |= near

    def _obstacles(self, layer, others, grow_narrow, mask, grow_extra=0):
        for b in self._boxes(others):
            wide = min(b.width(), b.height()) >= layer.wide
            space = (layer.s_wide if wide else layer.s) + grow_extra
            if layer.name in self.square_metals:
                self._mark(mask, b, grow_narrow + space)
            else:
                self._keep_away(mask, b, grow_narrow, space)

    # ------------------------------------------------------------------ routing
    def route(self, a, b, net_name="", insert=False, focus=None, max_cells=None):
        """A Route from terminal ``a``'s piece of the net to terminal ``b``'s (a flight line). Raises NoRoute."""
        return self.route_to(a, [b], net_name, insert, focus=focus, max_cells=max_cells)

    def route_to(self, a, targets, net_name="", insert=False, focus=None, max_cells=None):
        """A Route from terminal ``a``'s piece of the net to the nearest piece holding one of ``targets``
        (terminals of the same net) other than ``a``'s own. A flight line's ``focus`` points seed the
        first search window. Each search can land anywhere on the pieces within that window."""
        na = self._net(a)
        pieces = {}
        for t in targets:
            n = self._net(t)
            if n.cluster_id != na.cluster_id:
                pieces.setdefault(n.cluster_id, (n, []))[1].append(t)
        if not pieces:
            raise NoRoute("%s: already connected" % (net_name or "net"))
        nbs = [n for n, _ in pieces.values()]
        near = min((t for _, ts in pieces.values() for t in ts), key=lambda t: t.at.distance(a.at))
        base_span = db.DBox(a.at, near.at).to_itype(self.ly.dbu)
        focus_span = db.DBox(focus[0], focus[1]).to_itype(self.ly.dbu) if focus is not None else base_span
        expanded_span = focus_span + base_span
        best = None
        last = None
        for span, k in ((focus_span, 1), (expanded_span, 3), (expanded_span, 8)):
            window = span.enlarged(self.margin * k, self.margin * k)
            if max_cells is not None:
                _, _, nx, ny = self._grid(window)
                if nx * ny * len(self.layers) > max_cells:
                    last = NoRoute("route search window too large")
                    break
            try:
                r = self._route(na, nbs, window, net_name)
            except NoRoute as e:
                last = e
                continue
            if best is None or len(r.violations) < len(best.violations):
                best = r
            if focus is None or not best.violations:
                break
        if best is None:
            raise last
        if insert:
            best.insert(self.ly, self.top, self.T)
            self.extract()
        return best

    def _prepare(self, na_list, nb_list, window):
        """The grid over ``window`` (dbu Box): (wire, via, start, goal, own, others). ``wire[z]``: no wire node
        here; ``via[k]``: no via between layers k and k + 1 here; ``start`` / ``goal``: where a route may begin
        and end, on the pieces ``na_list`` / ``nb_list``; ``own[z]`` / ``others[z]``: the metal of those pieces
        and everything else, as Regions."""
        L, V = self.layers, self.vias
        self.x0, self.y0, nx, ny = self._grid(window)
        nz = len(L)
        grow_max = max(max(l_.s_wide for l_ in L) + max(max(v.pad) for v in V), 0) + self.p
        clip = db.Region(window.enlarged(grow_max, grow_max))
        wire = np.zeros((nz, ny, nx), bool)
        start = np.zeros((nz, ny, nx), bool)
        goal = np.zeros((nz, ny, nx), bool)
        via = np.zeros((max(nz - 1, 1), ny, nx), bool)          # True: no via here
        own, others = [], []
        for z, layer in enumerate(L):
            o_a, o_b = self._own(na_list, layer.name) & clip, self._own(nb_list, layer.name) & clip
            mine = (o_a + o_b).merged()
            rest = (self._region(layer.name) & clip) - mine
            own.append(mine)
            others.append(rest)
            self._obstacles(layer, rest, layer.w // 2, wire[z])
            self._ends(start[z], o_a, layer.w // 2)
            self._ends(goal[z], o_b, layer.w // 2)
        for k, v in enumerate(V):
            self._obstacles(L[k], others[k], v.pad[0], via[k])
            self._obstacles(L[k + 1], others[k + 1], v.pad[1], via[k])
            for bx in self._boxes(self._region(v.cut) & clip):
                self._keep_away(via[k], bx, v.size // 2, v.space)
        return wire, via, start, goal, own, others

    def _route(self, na, nbs, window, net_name):
        L, V = self.layers, self.vias
        wire, via, start, goal, own, others = self._prepare([na], nbs, window)
        best = None
        index = {l_.name: z for z, l_ in enumerate(L)}
        for _ in range(RETRIES + 1):
            start &= ~wire
            goal &= ~wire
            if not start.any() or not goal.any():
                if best is not None:
                    return best
                raise NoRoute("%s: no free metal to start or end on in the window" % (net_name or "net"))
            try:
                path = self._search(wire, via, start, goal)
            except NoRoute:
                if best is not None:
                    return best
                raise
            r = self._geometry(path, own, others, net_name, window)
            if best is None or len(r.violations) < len(best.violations):
                best = r
            if not r.violations:
                break
            # what went wrong (a corner gap to the net's own metal the fill could not close): keep the wire
            # and the vias out of there and search again
            for rule, where in r.violations:
                z = index[rule.split()[0]]
                box = where.bbox().to_itype(self.ly.dbu)
                self._mark(wire[z], box, L[z].s + L[z].w // 2)
                if z < len(V):
                    self._mark(via[z], box, L[z].s + V[z].pad[0])
                if z > 0:
                    self._mark(via[z - 1], box, L[z].s + V[z - 1].pad[1])
        return best

    def _search(self, wire, via, start, goal, limit=None):
        nz, ny, nx = wire.shape
        pu = self.p * self.ly.dbu
        cx = [l_.cost[0] * pu for l_ in self.layers]
        cy = [l_.cost[1] * pu for l_ in self.layers]
        cmin = min(min(cx), min(cy))
        free = (~wire).ravel().tolist()
        novia = via.ravel().tolist()
        isgoal = goal.ravel().tolist()
        gz, gy, gx = np.nonzero(goal)
        gx0, gx1, gy0, gy1 = gx.min(), gx.max(), gy.min(), gy.max()
        plane = nx * ny

        def h(x, y):
            dx = gx0 - x if x < gx0 else (x - gx1 if x > gx1 else 0)
            dy = gy0 - y if y < gy0 else (y - gy1 if y > gy1 else 0)
            return (dx + dy) * cmin

        g, came, heap = {}, {}, []
        for z, y, x in zip(*np.nonzero(start)):
            i = (int(z) * ny + int(y)) * nx + int(x)
            g[i] = 0.0
            came[i] = -1
            heapq.heappush(heap, (h(int(x), int(y)), 0.0, i))
        expanded = 0
        while heap:
            f, gi, i = heapq.heappop(heap)
            if gi > g.get(i, float("inf")):
                continue
            expanded += 1
            if limit is not None and expanded > limit:
                raise NoRoute("interactive search limit reached")
            if isgoal[i]:
                path = []
                while i != -1:
                    z, r = divmod(i, plane)
                    path.append((z, r // nx, r % nx))
                    i = came[i]
                return path[::-1]
            z, r = divmod(i, plane)
            y, x = divmod(r, nx)
            steps = []
            if x > 0:
                steps.append((i - 1, cx[z], x - 1, y))
            if x < nx - 1:
                steps.append((i + 1, cx[z], x + 1, y))
            if y > 0:
                steps.append((i - nx, cy[z], x, y - 1))
            if y < ny - 1:
                steps.append((i + nx, cy[z], x, y + 1))
            if z < nz - 1 and not novia[z * plane + r]:
                steps.append((i + plane, VIA_COST, x, y))
            if z > 0 and not novia[(z - 1) * plane + r]:
                steps.append((i - plane, VIA_COST, x, y))
            for j, c, xx, yy in steps:
                if not free[j]:
                    continue
                gj = gi + c
                if gj < g.get(j, float("inf")):
                    g[j] = gj
                    came[j] = i
                    heapq.heappush(heap, (gj + h(xx, yy), gj, j))
        raise NoRoute("no path")

    def _geometry(self, path, own, others, net_name, window):
        """The metal of ``path`` (nodes (z, y, x), neighbours or vias), cleaned up against ``own`` and checked."""
        shapes, out = self._draw(path, net_name)
        self._clean(shapes, own, others)
        out.shapes = shapes
        out.violations = self._new_violations(shapes)
        return out

    def _draw(self, path, net_name=""):
        """({layer name: Region}, Route without shapes) of a path, as drawn: wires and vias, no clean-up."""
        L, V, p = self.layers, self.vias, self.p
        dbu = self.ly.dbu
        shapes = {}

        def add(name, box):
            shapes.setdefault(name, db.Region()).insert(box)

        def node(y, x):
            return db.Point(self.x0 + x * p, self.y0 + y * p)

        out = Route(net_name, landings=tuple(node(y, x).to_dtype(dbu) for _, y, x in (path[0], path[-1])))
        runs, changes = [[path[0]]], []
        for q in path[1:]:
            if q[0] == runs[-1][-1][0]:
                runs[-1].append(q)
            else:
                changes.append((runs[-1][-1], q))
                runs.append([q])
        for run in runs:
            z = run[0][0]
            hw = L[z].w // 2
            corners = [run[0]] + [q1 for q0, q1, q2 in zip(run, run[1:], run[2:])
                                  if (q1[1] - q0[1], q1[2] - q0[2]) != (q2[1] - q1[1], q2[2] - q1[2])] + [run[-1]]
            for c0, c1 in zip(corners, corners[1:]):
                add(L[z].name, db.Box(node(c0[1], c0[2]), node(c1[1], c1[2])).enlarged(hw, hw))
                out.length += (abs(c1[1] - c0[1]) + abs(c1[2] - c0[2])) * p * dbu
        for q0, q1 in changes:                       # a via between the two layers
            lo = min(q0[0], q1[0])
            v = V[lo]
            c = node(q1[1], q1[2])
            add(v.cut, db.Box(c, c).enlarged(v.size // 2, v.size // 2))
            add(L[lo].name, db.Box(c, c).enlarged(v.pad[0], v.pad[0]))
            add(L[lo + 1].name, db.Box(c, c).enlarged(v.pad[1], v.pad[1]))
            out.vias += 1
        return shapes, out

    def _clean(self, shapes, own, others):
        """Notches, corner gaps and necks between the new metal (``shapes``, changed in place) and ``own``."""
        L = self.layers
        # notches: gaps under the spacing between the new metal and the net's own, filled
        for z, layer in enumerate(L):
            r = shapes.get(layer.name)
            if r is None:
                continue
            metric = db.Metrics.Square if layer.name in self.square_metals else db.Metrics.Euclidian
            r.merge()
            u = (r + own[z]).merged()
            h = layer.s // 2 + 1
            r = (r + (u.sized(h).sized(-h) - u).interacting(r)).merged()
            # corner to corner gaps under the spacing (which sizing leaves open): the box between the two
            # corners, where it keeps the spacing to every other net
            keep = others[z].sized(layer.s_wide)
            for ep in (r + own[z]).merged().space_check(layer.s, False, metric).each():
                box = db.Region(ep.bbox())
                if box.interacting(r).is_empty() or not (box & keep).is_empty():
                    continue
                r = (r + box).merged()
            # necks: where a wire end overhangs a corner of metal narrower than the wire, two inner corners
            # come closer than the width across metal; a box of the width between them closes the neck
            for _ in range(3):
                necks = (r + own[z]).merged().width_check(layer.w, False, db.Metrics.Euclidian)
                patch = db.Region()
                for ep in necks.each():
                    b = ep.bbox()
                    gx, gy = max(layer.w - b.width(), 0), max(layer.w - b.height(), 0)
                    g = self.grid                          # outwards onto the manufacturing grid
                    patch.insert(db.Box((b.left - gx // 2) // g * g, (b.bottom - gy // 2) // g * g,
                                        -(-(b.right + gx - gx // 2) // g) * g, -(-(b.top + gy - gy // 2) // g) * g))
                patch = patch.interacting(r)
                if patch.is_empty():
                    break
                r = (r + patch).merged()
            shapes[layer.name] = r

    def _new_violations(self, shapes):
        """Width/space violations near the route that the route brings, and route pieces under the minimum area."""
        dbu = self.ly.dbu
        out = []
        for z, layer in enumerate(self.layers):
            r = shapes.get(layer.name)
            if r is None:
                continue
            near = r.bbox().enlarged(layer.s_wide * 2, layer.s_wide * 2)
            before = (self._region(layer.name) & db.Region(near)).merged()
            after = (before + r).merged()
            metric = db.Metrics.Square if layer.name in self.square_metals else db.Metrics.Euclidian

            def errs(reg):
                found = {}
                for ep in reg.width_check(layer.w, False, db.Metrics.Euclidian).each():
                    found[str(ep)] = ("%s width < %g" % (layer.name, layer.w * dbu), ep.to_dtype(dbu))
                for ep in reg.space_check(layer.s, False, metric).each():
                    found[str(ep)] = ("%s space < %g" % (layer.name, layer.s * dbu), ep.to_dtype(dbu))
                return found

            old = errs(before)
            out.extend(v for k, v in sorted(errs(after).items()) if k not in old)
            if layer.area:
                for poly in after.interacting(r).each():
                    if poly.area() * dbu * dbu < layer.area - 1e-9:
                        out.append(("%s area < %g" % (layer.name, layer.area), poly.bbox().to_dtype(dbu)))
        return out


def route_opens(layout, top, sidecar, table, nets=None, **kw):
    """Route the flight lines of ``sdl.check`` (of ``nets``, or all) one at a time, the shortest first,
    inserting each and checking again. Returns ([Route], [(net, reason)])."""
    from sdl import check
    router = Router(layout, top, table, **kw)
    done, failed, tried = [], [], set()
    while True:
        res = check.check(layout, top, sidecar, table)
        todo = sorted(((p.distance(q), net, a, b, p, q)
                       for net, pairs in res.pairs.items()
                       if nets is None or net in nets
                       for (a, b), (p, q) in zip(pairs, res.opens[net])
                       if (net, str(a.at), str(b.at)) not in tried), key=lambda t: t[:2])
        if not todo:
            return done, failed
        _, net, a, b, p, q = todo[0]
        tried.add((net, str(a.at), str(b.at)))
        try:
            done.append(router.route(a, b, net, insert=True, focus=(p, q)))
        except NoRoute as e:
            failed.append((net, str(e)))


def net_terminals(layout, top, sidecar, table):
    """{net: [Terminal]}: every linked instance terminal, by its schematic net."""
    from sdl import terminals
    out = {}
    for t in terminals.terminals(layout, top, sidecar, table):
        net = sidecar["instances"][t.instance]["terminals"].get(t.name)
        if net is not None:
            out.setdefault(net, []).append(t)
    return out


def label_ports(router, terms, ports, layers=None):
    """A label (and pin) for each port net on its metal, so LVS sees the ports: on the highest of ``layers``
    (the router's metals) where the net has metal, at a point inside it. ``terms``: ``net_terminals``.
    Returns {net: layer name}."""
    ly, top, T = router.ly, router.top, router.T
    names = [n for n in (layers or [l_.name for l_ in router.layers]) if n in T.label][::-1]
    out = {}
    for net in ports:
        if net not in terms:
            continue
        n = router._net(terms[net][0])
        for name in names:
            metal = router._own([n], name)
            if metal.is_empty():
                continue
            poly = max(metal.each(), key=lambda q: q.area())
            from sdl.terminals import inside_point
            at = inside_point(poly, ly.dbu)
            top.shapes(ly.layer(*T.label[name])).insert(db.DText(net, at.x, at.y))
            if T.pin[name] != T.label[name]:
                top.shapes(ly.layer(*T.pin[name])).insert(poly)
            out[net] = name
            break
    return out


def fix_min_area(router, insert=True):
    """Metal pieces under their layer's minimum area grown to it, where they can be: the gate contact pad a route
    didn't land on (gf180mcuD's pfet_03v3 has one at each end), an unconnected via pad. Each piece is extended on
    one side (the first, of the four, where the extension keeps the spacing to all other metal, Euclidean, and
    the layer's width) into the top cell. Returns ([(layer, DBox added)], [(layer, DBox of a piece left as it
    is)])."""
    ly, top, T = router.ly, router.top, router.T
    dbu, g = ly.dbu, router.grid
    fixed, left = [], []
    for layer in router.layers:
        if not layer.area:
            continue
        metal = router._region(layer.name).merged()
        need_area = layer.area / (dbu * dbu)
        for poly in list(metal.each()):
            short = need_area - poly.area()
            if short <= 0:
                continue
            b = poly.bbox()
            rest = metal - db.Region(poly)

            def errors(shape):
                """Spacing to other metal, width and notches of ``shape`` (edge pairs as text)."""
                found = {str(e) for e in rest.separation_check(shape, layer.s, False, db.Metrics.Euclidian).each()}
                found |= {str(e) for e in shape.width_check(layer.w, False, db.Metrics.Euclidian).each()}
                found |= {str(e) for e in shape.space_check(layer.s, False, db.Metrics.Euclidian).each()}
                return found

            before = errors(db.Region(poly))
            done = None
            for side in ("top", "bottom", "right", "left"):
                across = b.width() if side in ("top", "bottom") else b.height()
                across = max(across, layer.w)
                ext = -(-int(short / across + 1) // g) * g
                half = across // 2
                if side == "top":
                    cand = db.Box(b.center().x - half, b.top - 1, b.center().x + across - half, b.top + ext)
                elif side == "bottom":
                    cand = db.Box(b.center().x - across // 2, b.bottom - ext, b.center().x + across - across // 2,
                                  b.bottom + 1)
                elif side == "right":
                    cand = db.Box(b.right - 1, b.center().y - across // 2, b.right + ext,
                                  b.center().y + across - across // 2)
                else:
                    cand = db.Box(b.left - ext, b.center().y - across // 2, b.left + 1,
                                  b.center().y + across - across // 2)
                cand = db.Box((cand.left // g) * g, (cand.bottom // g) * g, -(-cand.right // g) * g,
                              -(-cand.top // g) * g)
                grown = (db.Region(poly) + db.Region(cand)).merged()
                if not (rest & db.Region(cand)).is_empty() or errors(grown) - before:   # nothing new allowed
                    continue
                done = cand
                break
            if done is None:
                left.append((layer.name, b.to_dtype(dbu)))
                continue
            fixed.append((layer.name, done.to_dtype(dbu)))
            if insert:
                top.shapes(ly.layer(*T.layer(layer.name))).insert(done)
    if insert and fixed:
        router.extract()
    return fixed, left
