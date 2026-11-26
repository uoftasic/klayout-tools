"""Interactive wiring, Altium-style (roadmap Phase 5.3): a wire follows the
cursor from the last fixed point with one 90 degree bend, each click fixes a
corner, and a click on another piece of the net finishes it.

``Wiring(router, at, terms)`` starts a wire on the metal under ``at`` (the
highest routing layer there), on that piece's net. Then:

* ``preview(cursor)`` -> ``Leg``: the path from the last fixed point to the
  cursor. An L (along the layer's preferred direction first; ``flip()``
  swaps it) where both arms are legal; otherwise the shortest way round on
  the same layer, with few bends; otherwise the part of the L that is legal
  (``Leg.ok`` False). A cursor over a wall snaps to the nearest free node.
  Over another piece of the net (on any layer), the leg ends on it, at the
  nearest place within SNAP where the wire lands (else anywhere on that
  piece of metal; on another layer, where the via stack down or up to it is
  legal): ``Leg.finish``;
* ``commit(cursor)``: inserts that leg (cleaned up like a routed
  connection: notches and necks filled, violations reported) and fixes its
  end as the next corner;
* ``layer(+1 / -1)``, ``layer_numbered(n)`` (metal n, 0 for li): the next
  leg on another layer, through the via stack at the last fixed point
  (refused where a via would break a rule);
* ``back()``: takes the last leg out again.

Legality is the router's (``maze.Router``): the grid of free nodes is built
once, over a window round the start (``SPAN``), and again when the cursor
leaves it.
"""

import heapq
from dataclasses import dataclass, field

import klayout.db as db
import numpy as np

from .maze import NoRoute

SPAN = 40.0           # um: half the side of the grid window
SNAP = 1.0            # um: how far a cursor over a wall snaps to a free node
BEND = 8              # a bend costs this many grid steps in the detour search
DETOUR = 3.0          # um: the detour search looks this far beyond the leg's box
EXPAND = 60000        # nodes the detour search may expand


@dataclass
class Leg:
    path: list = field(default_factory=list)       # nodes (z, y, x)
    ok: bool = True                                # reaches the cursor (else only the legal part of the L)
    finish: bool = False                           # ends on another piece of the net
    boxes: list = field(default_factory=list)      # [(layer name, DBox)] for drawing


class Wiring:
    def __init__(self, router, at, terms=None):
        """``router``: a maze.Router on the layout (freshly extracted); ``at``: a DPoint on metal;
        ``terms``: maze.net_terminals, for the net's name and its other pieces."""
        self.r = router
        self.dbu = router.ly.dbu
        self.terms = terms or {}
        self.z = None
        for z in reversed(range(len(router.layers))):
            reg = router.regions.get(router.layers[z].name)
            if reg is not None and router.l2n.probe_net(reg, at) is not None:
                self.z = z
                break
        if self.z is None:
            raise NoRoute("no metal here to start a wire on")
        self.anchor = (self.z, at)                       # where the start piece is, to find it again
        self.flipped = False
        self.legs = []                                   # [(start (z, Point), [(layer index, Shape)])]
        self.done = False
        self._build(at.to_itype(self.dbu))
        start = self._nearest(self.start[self.z], self._index(at), anywhere=False)
        if start is None:
            raise NoRoute("no room for a wire on this metal")
        self.point = (self.z, self._point(*start))      # the last fixed point (layer, dbu Point)

    # ------------------------------------------------------------------ the grid
    def _pieces(self):
        """(start net, [other pieces of its net], net name) from the current extraction."""
        r = self.r
        z, at = self.anchor
        na = r.l2n.probe_net(r.regions[r.layers[z].name], at)
        name, others = "", {}
        for net, ts in self.terms.items():
            clusters = {}
            for t in ts:
                try:
                    n = r._net(t)
                except NoRoute:
                    continue
                clusters[n.cluster_id] = n
            if na.cluster_id in clusters:
                name = net
                others = {k: v for k, v in clusters.items() if k != na.cluster_id}
                break
        return na, list(others.values()), name

    def _build(self, centre):
        r = self.r
        na, nbs, self.net = self._pieces()
        half = int(round(SPAN / self.dbu))
        self.window = db.Box(centre, centre).enlarged(half, half)
        self.wire, self.via, self.start, self.goal, self.own, self.others = r._prepare([na], nbs, self.window)
        self.x0, self.y0 = r.x0, r.y0
        self.wire_free = ~self.wire
        self.start &= self.wire_free
        self.goal &= self.wire_free
        self.target = np.zeros_like(self.goal)           # the other pieces' metal itself, where a click means "end"
        self.pieces = []
        for z, layer in enumerate(r.layers):
            metal = r._own(nbs, layer.name) & db.Region(self.window)
            self.pieces.append(metal)
            for bx in r._boxes(metal):
                r._mark(self.target[z], bx, 0, strict=False)

    def _use(self):
        """The router's grid origin set to this wire's (another route may have moved it)."""
        self.r.x0, self.r.y0 = self.x0, self.y0

    def _index(self, p):
        """(y, x) of the node nearest a DPoint or Point."""
        if isinstance(p, db.DPoint):
            p = p.to_itype(self.dbu)
        return (int(round((p.y - self.y0) / self.r.p)), int(round((p.x - self.x0) / self.r.p)))

    def _point(self, y, x):
        return db.Point(self.x0 + x * self.r.p, self.y0 + y * self.r.p)

    def _inside(self, y, x):
        return 0 <= y < self.wire.shape[1] and 0 <= x < self.wire.shape[2]

    def _nearest(self, mask, yx, anywhere=True):
        """The node of ``mask`` (2-D) nearest ``yx``, within SNAP (anywhere on the mask if ``anywhere`` is False
        and nothing is that close)."""
        y, x = yx
        k = int(round(SNAP / (self.r.p * self.dbu)))
        ny, nx = mask.shape
        y0, y1, x0, x1 = max(y - k, 0), min(y + k + 1, ny), max(x - k, 0), min(x + k + 1, nx)
        sub = np.argwhere(mask[y0:y1, x0:x1]) if y0 < y1 and x0 < x1 else np.zeros((0, 2), int)
        if len(sub):
            sub = sub + (y0, x0)
        elif not anywhere:
            sub = np.argwhere(mask)
        if not len(sub):
            return None
        d = (sub[:, 0] - y) ** 2 + (sub[:, 1] - x) ** 2
        best = sub[int(np.argmin(d))]
        return int(best[0]), int(best[1])

    def _around(self, mask, yx):
        """Nodes of ``mask`` within SNAP of ``yx``, nearest first."""
        y, x = yx
        k = int(round(SNAP / (self.r.p * self.dbu)))
        y0, x0 = max(y - k, 0), max(x - k, 0)
        sub = np.argwhere(mask[y0:y + k + 1, x0:x + k + 1]) + (y0, x0)
        order = np.argsort((sub[:, 0] - y) ** 2 + (sub[:, 1] - x) ** 2)
        return [(int(sub[i][0]), int(sub[i][1])) for i in order]

    def _on_piece(self, z, yx, lands):
        """Where a wire may end on the polygon of target metal under ``yx`` (layer z), nearest first: for a click
        on metal whose legal landings are all further than SNAP away (a strip next to a guard ring)."""
        p = self._point(*yx)
        piece = self.pieces[z].interacting(db.Region(db.Box(p, p).enlarged(1, 1)))
        mask = np.zeros_like(self.goal[z])
        for bx in self.r._boxes(piece):
            self.r._mark(mask, bx, 0, strict=False)
        sub = np.argwhere(mask & lands)
        order = np.argsort((sub[:, 0] - yx[0]) ** 2 + (sub[:, 1] - yx[1]) ** 2)
        return [(int(sub[i][0]), int(sub[i][1])) for i in order]

    def _ensure(self, cursor):
        """Rebuild the grid round the last point when the cursor leaves the window."""
        c = cursor.to_itype(self.dbu)
        margin = int(round(2.0 / self.dbu))
        if not self.window.enlarged(-margin, -margin).contains(c):
            self.r.extract()
            self._build(self.point[1])
        self._use()

    # ------------------------------------------------------------------ editing
    def flip(self):
        self.flipped = not self.flipped

    def layer(self, dz):
        """The next leg one layer up (+1) or down (-1); False where that can't be (no layer, or the via at the
        last point would break a rule)."""
        return self.layer_to(self.z + dz)

    def layer_to(self, z):
        """The next leg on layer ``z`` (an index into the router's layers), through the via stack at the last
        point; False where that can't be."""
        if not 0 <= z < len(self.r.layers):
            return False
        y, x = self._index(self.point[1])
        lo, hi = sorted((self.point[0], z))
        if not self._inside(y, x) or any(self.via[k][y, x] for k in range(lo, hi)):
            return False
        self.z = z
        return True

    def layer_numbered(self, n):
        """``layer_to`` the routing layer numbered ``n``: metal n (met1, metal2, ...), 0 for li. False if there
        is none or the vias can't be."""
        for z, layer in enumerate(self.r.layers):
            digits = "".join(ch for ch in layer.name if ch.isdigit())
            if (int(digits) if digits else 0) == n:
                return self.layer_to(z)
        return False

    def layer_name(self):
        return self.r.layers[self.z].name

    def _vias(self, y, x, z0, z1):
        """Nodes of a via stack at (y, x) from layer z0 to z1 (z0 excluded), or None if one is not allowed."""
        step = 1 if z1 > z0 else -1
        out = []
        for z in range(z0 + step, z1 + step, step):
            if self.via[min(z, z - step)][y, x]:
                return None
            out.append((z, y, x))
        return out

    def _free(self, z, y0, x0, y1, x1):
        """True if the straight run (y0, x0)-(y1, x1) on layer z is all free nodes."""
        if not (self._inside(y0, x0) and self._inside(y1, x1)):
            return False
        return bool(self.wire_free[z, min(y0, y1):max(y0, y1) + 1, min(x0, x1):max(x0, x1) + 1].all())

    @staticmethod
    def _run(z, y0, x0, y1, x1):
        """Nodes from (y0, x0) to (y1, x1), straight, the first one excluded."""
        if y0 == y1:
            s = 1 if x1 > x0 else -1
            return [(z, y0, x) for x in range(x0 + s, x1 + s, s)] if x1 != x0 else []
        s = 1 if y1 > y0 else -1
        return [(z, y, x0) for y in range(y0 + s, y1 + s, s)]

    def _order(self, dy, dx):
        """'h' (along x first) or 'v'."""
        cx, cy = self.r.layers[self.z].cost
        first = "h" if cx < cy else "v" if cy < cx else ("h" if abs(dx) >= abs(dy) else "v")
        return {"h": "v", "v": "h"}[first] if self.flipped else first

    def _ell(self, z, a, b, order):
        """The L from a to b (nodes (y, x)) on z: (nodes, legal length) - the nodes up to the first blocked one."""
        (y0, x0), (y1, x1) = a, b
        corner = (y0, x1) if order == "h" else (y1, x0)
        nodes = self._run(z, y0, x0, *corner) + self._run(z, *corner, y1, x1)
        for i, (_, y, x) in enumerate(nodes):
            if not self._inside(y, x) or not self.wire_free[z, y, x]:
                return nodes, i
        return nodes, len(nodes)

    def _detour(self, z, a, b):
        """The cheapest way from a to b on layer z (steps plus BEND per bend), within DETOUR of the two; or None."""
        k = int(round(DETOUR / (self.r.p * self.dbu)))
        ny, nx = self.wire.shape[1:]
        ylo, yhi = max(min(a[0], b[0]) - k, 0), min(max(a[0], b[0]) + k, ny - 1)
        xlo, xhi = max(min(a[1], b[1]) - k, 0), min(max(a[1], b[1]) + k, nx - 1)
        free = self.wire_free[z]
        dirs = ((0, 1), (0, -1), (1, 0), (-1, 0))
        g = {}
        heap = []
        for d in range(4):
            g[(a, d)] = 0
            heapq.heappush(heap, (abs(b[0] - a[0]) + abs(b[1] - a[1]), 0, a, d))
        came = {}
        n = 0
        while heap and n < EXPAND:
            _, gc, node, d = heapq.heappop(heap)
            if gc > g.get((node, d), 1 << 60):
                continue
            n += 1
            if node == b:
                out, key = [], (node, d)
                while key in came:
                    out.append((z,) + key[0])
                    key = came[key]
                return out[::-1]
            for nd, (sy, sx) in enumerate(dirs):
                y, x = node[0] + sy, node[1] + sx
                if not (ylo <= y <= yhi and xlo <= x <= xhi) or not free[y, x]:
                    continue
                c = gc + 1 + (BEND if nd != d and node != a else 0)
                key = ((y, x), nd)
                if c < g.get(key, 1 << 60):
                    g[key] = c
                    came[key] = (node, d)
                    heapq.heappush(heap, (c + abs(b[0] - y) + abs(b[1] - x), c, (y, x), nd))
        return None

    def preview(self, cursor):
        """The Leg from the last fixed point to ``cursor`` (a DPoint)."""
        self._ensure(cursor)
        z0, p0 = self.point
        a = self._index(p0)
        lead = [] if z0 == self.z else self._vias(a[0], a[1], z0, self.z) or []
        z = self.z
        b = self._index(cursor)
        leg = Leg()
        # the end: another piece of the net under the cursor (this layer, else one reachable by vias)
        tail = []
        if self._inside(*b):
            # over the net's other metal (this layer first): end at the nearest place within SNAP where the wire
            # lands, through a legal via stack if that metal is on another layer
            for zz in sorted(range(len(self.r.layers)), key=lambda q: abs(q - z)):
                if not self.target[zz][b]:
                    continue
                # on this layer the wire must fit on the metal; through vias, the pads must (the via mask)
                lands = self.goal[zz] if zz == z else self.target[zz]
                for c in self._around(lands, b) + self._on_piece(zz, b, lands):
                    stack = [] if zz == z else self._vias(c[0], c[1], z, zz)
                    if stack is not None and self.wire_free[z][c]:
                        b, tail, leg.finish = c, stack, True
                        break
                if leg.finish:
                    break
        if not leg.finish:
            snapped = self._nearest(self.wire_free[z], b) if self._inside(*b) else None
            if snapped is None:
                leg.ok = False
                return self._dress(leg, [(z0,) + a] + lead)
            b = snapped
        order = self._order(b[0] - a[0], b[1] - a[1])
        best = None
        for o in (order, {"h": "v", "v": "h"}[order]):
            nodes, n = self._ell(z, a, b, o)
            if n == len(nodes):
                best = nodes
                break
            if o == order:
                partial = nodes[:n]
        if best is None:
            best = self._detour(z, a, b)
        if best is None:
            best, leg.ok, leg.finish, tail = partial, False, False, []
        return self._dress(leg, [(z0,) + a] + lead + best + tail)

    def _dress(self, leg, path):
        leg.path = path
        shapes, _ = self.r._draw(path)
        for name, reg in shapes.items():
            for poly in reg.each():
                leg.boxes.append((name, poly.bbox().to_dtype(self.dbu)))
        return leg

    def commit(self, cursor):
        """Insert the leg to ``cursor``; returns it (``Leg.finish``: the wire is done). Nothing is inserted for
        an empty leg."""
        leg = self.preview(cursor)
        if len(leg.path) < 2:
            return leg
        r = self.r
        shapes, _ = r._draw(leg.path)
        r._clean(shapes, self.own, self.others)
        self.violations = r._new_violations(shapes)
        handles = []
        names = {l_.name: z for z, l_ in enumerate(r.layers)}
        for name, reg in shapes.items():
            li = r.ly.layer(*r.T.layer(name))
            z = names.get(name, len(r.layers))            # cuts: no own-metal bookkeeping
            for poly in reg.each():
                handles.append((z, r.top.shapes(li).insert(poly)))
                if z < len(self.own):
                    self.own[z].insert(poly)
        self.legs.append((self.point, handles))
        end = leg.path[-1]
        self.point = (end[0], self._point(end[1], end[2]))
        self.z = end[0]
        self.done = leg.finish
        return leg

    def back(self):
        """Take the last leg out again; False if there is none."""
        if not self.legs:
            return False
        start, handles = self.legs.pop()
        for _, sh in handles:
            if sh.is_valid():
                sh.delete()
        self.point = start
        self.z = start[0]
        self.done = False
        self.r.extract()
        self._build(self.point[1])
        return True


def landing(router, term):
    """A DPoint on the metal of ``term``'s piece of its net (any routing layer) nearest the terminal, where a
    wire of that layer fits: where a person would click to start or end a wire on it. None if it has none."""
    net = router._net(term)
    at = term.at.to_itype(router.ly.dbu)
    best = None
    for layer in router.layers:
        metal = router._own([net], layer.name)
        inner = metal.sized(-(layer.w // 2))
        for b in router._boxes(inner if not inner.is_empty() else metal):   # narrower than the wire: on it
            p = db.Point(min(max(at.x, b.left), b.right), min(max(at.y, b.bottom), b.top))
            d = p.distance(at)
            if best is None or d < best[0]:
                best = (d, p)
    return best[1].to_dtype(router.ly.dbu) if best else None
