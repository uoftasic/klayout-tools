"""Interactive wiring, Altium-style (roadmap Phase 5.3): a wire follows the
cursor from the last fixed point with one 90 degree bend (or a 45 degree
stretch, RTE-20), each click fixes a corner, and a click on another point on
the net's metal finishes it.

``Wiring(router, at, terms)`` starts a wire on the metal under ``at`` (the
highest routing layer there), on that piece's net. Then:

* ``preview(cursor)`` -> ``Leg``: the path from the last fixed point to the
  cursor. An L (along the layer's preferred direction first; ``flip()``
  swaps it) where both arms are legal; otherwise the shortest way round on
  the same layer, with few bends; otherwise the part of the L that is legal
  (``Leg.ok`` False). A cursor over a wall snaps to the nearest free node.
  Over metal on the same net, the leg ends at the nearest legal landing
  on the clicked metal, with a via stack if the metal is on another layer:
  ``Leg.finish``;
* ``commit(cursor)``: inserts that leg (cleaned up like a routed
  connection: notches and necks filled, violations reported) and fixes its
  end as the next corner;
* ``layer(+1 / -1)``, ``layer_numbered(n)`` (metal n, 0 for li): the next
  leg on another layer, through the via stack at the last fixed point
  (refused where a via would break a rule);
* ``via_leg(cursor, +1 / -1)`` (RTE-18): the leg to the cursor with a via to the next layer at its end, for
  ``commit_leg`` to insert as one leg; refused, with the reason, where that via can't be;
* ``slanted`` (RTE-20): the leg is a straight run and a 45 degree stretch instead (``flip()``: the stretch first),
  wherever one of the two orders is legal and the PDK allows such edges on the layer (``can_slant``); elsewhere, and
  round walls, it has right angles as before;
* ``back()``: takes the last leg out again;
* ``set_width(um)`` / ``wider()`` / ``narrower()`` (RTE-11): the wire width of the next legs, on the
  ``WIDTHS`` ladder from the layers' minimum; ``None`` is the minimum. Committed legs keep theirs.

``halo()`` is where the next leg's metal may not go on its layer, for the tool to shade, and ``gap(leg)`` the gap a
stopped leg leaves to what stopped it (RTE-1).

Legality is the router's (``maze.Router``): the grid of free nodes is built
once, over a window round the start (``SPAN``), and again when the cursor
leaves it.
"""

import heapq
from dataclasses import dataclass, field

import klayout.db as db
import numpy as np

from . import halo as halos
from . import slant
from .branches import Branch
from .maze import NoRoute

SPAN = 40.0           # um: half the side of the grid window
SNAP = 1.0            # um: how far a cursor over a wall snaps to a free node
BEND = 8              # a bend costs this many grid steps in the detour search
DETOUR = 3.0          # um: the detour search looks this far beyond the leg's box
EXPAND = 60000        # nodes the detour search may expand
MAZE_CELLS = 1_000_000
# um: the steps of ``wider`` / ``narrower`` (RTE-11); below the first comes the layers' own minimum
WIDTHS = (0.3, 0.4, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0, 15.0, 20.0)


@dataclass
class Leg:
    path: list = field(default_factory=list)       # nodes (z, y, x)
    ok: bool = True                                # reaches the cursor (else only the legal part of the L)
    finish: bool = False                           # ends on existing metal of the net
    shapes: dict = field(default_factory=dict)      # cleaned maze preview, reused at commit
    boxes: list = field(default_factory=list)      # [(layer name, DBox)] for drawing
    ahead: tuple = None                            # the node (z, y, x) a wall kept it from, where it stopped at one
    going_on: str = None                           # the layer it ends on with a via's bare pad, to go on from there


@dataclass
class MazePreview:
    first: Leg = None
    continuation: Leg = None
    message: str = ""


def _joined(free, a, b):
    """Whether nodes ``a`` and ``b`` (row, column) of the 2D bool mask ``free`` are in one 4-connected free area
    (True when scipy is missing: then the search finds out). A hover over a spot no wire can reach used to run
    the detour search to its limit on every mouse move: on the Miller OTA, 60 ms on average and up to 270 ms."""
    if not free[b]:
        return False
    try:
        from scipy import ndimage
    except ImportError:
        return True
    free = free.copy()
    free[a] = True            # the search may start on the wire's own metal: only its neighbours must be free
    labels, _ = ndimage.label(free)
    return labels[a] == labels[b]


class Wiring:
    def __init__(self, router, at, terms=None, slanted=False):
        """``router``: a maze.Router on the layout (freshly extracted); ``at``: a DPoint on metal;
        ``terms``: maze.net_terminals, for the net's name and its other pieces; ``slanted``: with 45 degree bends."""
        self.r = router
        self.dbu = router.ly.dbu
        try:                      # loaded here, on the click that starts a wire, not on a later mouse move
            from scipy import ndimage  # noqa: F401
        except ImportError:
            pass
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
        self.flipped = False                             # the bend the other way round, with right angles
        self.slanted, self.slant_first = slanted, False  # 45 degree bends; that stretch before the straight run
        self.legs = []                                   # [(start (z, Point), [(layer name, Shape)])]
        self.builds = 0                                  # how often the grid was built: ``halo`` changes with it
        self.branch = None
        self.done = False
        p = at.to_itype(self.dbu)
        self._build(p)
        start = self._landing_on(self.z, p, self._index(p))
        if start is None:
            raise NoRoute("no room for a wire on this metal")
        self.point = (self.z, self._point(*start))      # the last fixed point (layer, dbu Point)

    # ------------------------------------------------------------------ the grid
    def _pieces(self):
        """(start net, [other pieces of its net], net name) from the current extraction."""
        r = self.r
        z, at = self.anchor
        na = r.l2n.probe_net(r.regions[r.layers[z].name], at)
        if na is None:
            raise NoRoute("the starting conductor is gone")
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

    def _build(self, centre, window=None):
        r = self.r
        na, nbs, self.net = self._pieces()
        half = int(round(SPAN / self.dbu))
        self.window = window if window is not None else db.Box(centre, centre).enlarged(half, half)
        self.wire, self.via, _, _, self.own, self.others = r._prepare([na], nbs, self.window)
        self.x0, self.y0 = r.x0, r.y0
        self.own_plates = r.own_plates
        self.wire_free = ~self.wire
        self.builds += 1
        self._walls = {}

    def _use(self):
        """The router's grid origin set to this wire's (another route may have moved it)."""
        self.r.x0, self.r.y0 = self.x0, self.y0
        self.r.own_plates = self.own_plates

    def _violations(self, shapes, finish, going_on=None):
        """The router's findings for a leg; a finishing one has to join the net's own MIM plate or keep away.
        ``going_on``: the layer the next leg starts on from a via's pad, which is too small only until then."""
        r = self.r
        kept, r.own_plates = r.own_plates, db.Region() if finish else self.own_plates
        try:
            found = r._new_violations(shapes)
        finally:
            r.own_plates = kept
        return [v for v in found if going_on is None or not v[0].startswith(going_on + " area")]

    def walls(self, z=None):
        """What metal on layer ``z`` (default: the next leg's) keeps away from, in the window of the grid
        (``halo.Wall``)."""
        z = self.z if z is None else z
        if z not in self._walls:
            self._walls[z] = self.r.walls(z, self.own[z], self.others[z], self.window)
        return self._walls[z]

    def halo(self):
        """Where the next leg's metal may not go on its layer, as a Region (dbu): the other nets' metal grown by the
        spacing it asks for, and MIM capacitors by theirs. It changes with the layer and with ``builds``."""
        return halos.halo(self.walls(), self.window)

    def gap(self, leg):
        """The ``halo.Gap`` between a leg that stopped at a wall and that wall; None for another leg."""
        if leg.ahead is None or not leg.path or leg.path[-1][0] != leg.ahead[0] or leg.ahead[0] != self.z:
            return None
        half = self.r.layers[self.z].w // 2
        end, ahead = (db.Box(p, p).enlarged(half, half) for p in
                      (self._point(*leg.path[-1][1:]), self._point(*leg.ahead[1:])))
        return halos.gap(self.walls(), self.r.layers[self.z].name, end, ahead, self.dbu)

    def _index(self, p):
        """(y, x) of the node nearest a DPoint or Point."""
        if isinstance(p, db.DPoint):
            p = p.to_itype(self.dbu)
        return (int(round((p.y - self.y0) / self.r.p)), int(round((p.x - self.x0) / self.r.p)))

    def _point(self, y, x):
        return db.Point(self.x0 + x * self.r.p, self.y0 + y * self.r.p)

    def _inside(self, y, x):
        return 0 <= y < self.wire.shape[1] and 0 <= x < self.wire.shape[2]

    def _nearest(self, mask, yx, fallback=False):
        """The nearest node within SNAP, or anywhere on the mask if fallback is enabled."""
        y, x = yx
        k = int(round(SNAP / (self.r.p * self.dbu)))
        ny, nx = mask.shape
        y0, y1, x0, x1 = max(y - k, 0), min(y + k + 1, ny), max(x - k, 0), min(x + k + 1, nx)
        sub = np.argwhere(mask[y0:y1, x0:x1]) if y0 < y1 and x0 < x1 else np.zeros((0, 2), int)
        if len(sub):
            sub = sub + (y0, x0)
        elif fallback:
            sub = np.argwhere(mask)
        if not len(sub):
            return None
        d = (sub[:, 0] - y) ** 2 + (sub[:, 1] - x) ** 2
        best = sub[int(np.argmin(d))]
        return int(best[0]), int(best[1])

    def _via_clear_mask(self, mask, k, center, x0=None, y0=None):
        """Nodes in ``mask`` (2D bool) within cut-k Euclidean spacing of a via array centred at ``center``."""
        rule = self.r.vias[k]
        p = self.r.p
        x0 = self.r.x0 if x0 is None else x0
        y0 = self.r.y0 if y0 is None else y0
        reach = 2 * rule.half + rule.space
        ny, nx = mask.shape
        i0, i1 = max((center.x - reach - x0) // p, 0), min(-(-(center.x + reach - x0) // p), nx - 1)
        j0, j1 = max((center.y - reach - y0) // p, 0), min(-(-(center.y + reach - y0) // p), ny - 1)
        if i0 > i1 or j0 > j1:
            return None
        xs = np.maximum(np.abs(x0 + np.arange(i0, i1 + 1) * p - center.x) - 2 * rule.half, 0)
        ys = np.maximum(np.abs(y0 + np.arange(j0, j1 + 1) * p - center.y) - 2 * rule.half, 0)
        return (slice(j0, j1 + 1), slice(i0, i1 + 1)), (xs[None, :] ** 2 + ys[:, None] ** 2 < rule.space * rule.space)

    def _landing(self, cursor, yx, lead_cuts=None):
        """Nearest legal grid point on the metal under the cursor, checking the current layer first."""
        p = cursor.to_itype(self.dbu)
        for target in sorted(range(len(self.r.layers)), key=lambda layer: abs(layer - self.z)):
            at = self._landing_on(target, p, yx, lead_cuts=lead_cuts)
            if at is not None:
                return at, target
        return None

    def _landing_on(self, target, p, yx, lead_cuts=None):
        r, z = self.r, self.z
        piece = self._copper_at(target, p)
        if piece.is_empty():
            return None
        lands = np.zeros_like(self.wire_free[z])
        if target == z:
            r._ends(lands, piece, r.layers[z].w // 2, snap=True)
        else:
            r._mark_inside(lands, piece)
            lo, hi = sorted((z, target))
            for k in range(lo, hi):
                lands &= ~self.via[k]
                if lead_cuts and k in lead_cuts:
                    hit = self._via_clear_mask(lands, k, lead_cuts[k])
                    if hit is not None:
                        lands[hit[0]] &= ~hit[1]
        lands &= self.wire_free[z]
        return self._nearest(lands, yx, fallback=True)

    def _copper_at(self, layer, p):
        probe = db.Region(db.Box(p, p).enlarged(1, 1))
        return db.Region([p_ for p_ in self.own[layer].interacting(probe).each_merged() if p_.inside(p)])

    def _ensure(self, cursor):
        """Rebuild the grid round the last point when the cursor leaves the window, unless the window
        is already the full SPAN box centred on the last point (avoids rebuilding on every mouse move
        when the cursor is farther than SPAN away)."""
        c = cursor.to_itype(self.dbu)
        margin = int(round(2.0 / self.dbu))
        if not self.window.enlarged(-margin, -margin).contains(c):
            half = int(round(SPAN / self.dbu))
            target = db.Box(self.point[1], self.point[1]).enlarged(half, half)
            if target != self.window:
                self.r.extract()
                self._build(self.point[1], target)
        self._use()

    # ------------------------------------------------------------------ editing
    def flip(self):
        if self.slanted and self.can_slant():
            self.slant_first = not self.slant_first
        else:
            self.flipped = not self.flipped

    def can_slant(self, z=None):
        """Whether the PDK allows 45 degree edges on layer ``z`` (default: the next leg's)."""
        return self.r.T.allows_45(self.r.layers[self.z if z is None else z].name)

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

    def via_leg(self, cursor, dz, maze=False):
        """The Leg to ``cursor`` that ends in a via to the layer above (``dz`` 1) or below (-1), where the wire goes on
        once ``commit_leg`` has inserted it. NoRoute, with the reason, where there is no such layer or the via would
        break a rule; nothing is inserted then."""
        z = self.z + dz
        if not 0 <= z < len(self.r.layers):
            raise NoRoute("no routing layer %s %s" % ("above" if dz > 0 else "below", self.layer_name()))
        leg = self.preview(cursor, maze=maze, land=False)
        if leg.path[-1][0] != self.z or not leg.ok and leg.ahead is None:
            raise NoRoute("no way to the cursor on %s" % self.layer_name())
        (z0, *a), (_, *b) = leg.path[0], leg.path[-1]
        path = leg.path
        if a == b:                          # still at the last corner: from its own layer, past a layer key's choice
            path = [(z0, *a)]
        vias = self._stack(path, path[-1][0], z)
        if len(path + vias) < 2:
            return Leg(path=path)           # back on the corner's own layer
        return self._preview_leg(path + vias, going_on=self.r.layers[z].name)

    def _stack(self, path, z0, z1):
        """The nodes of the via stack from layer ``z0`` to ``z1`` at the end of ``path``, or NoRoute with what a cut
        there would break."""
        _, y, x = path[-1]
        at = self._point(y, x)
        crossed = [(min(p[0], q[0]), self._point(*q[1:])) for p, q in zip(path, path[1:]) if p[0] != q[0]]
        step = 1 if z1 > z0 else -1
        out = []
        for z in range(z0, z1, step):
            k = min(z, z + step)
            rule = self.r.vias[k]
            here = db.Region(db.Box(at, at).enlarged(rule.half, rule.half))
            if not (self.r._region(rule.cut) & here).is_empty():
                raise NoRoute("there is a %s here already" % rule.cut)
            apart = min((max(abs(at.x - c.x) - 2 * rule.half, 0) ** 2 + max(abs(at.y - c.y) - 2 * rule.half, 0) ** 2
                         for cut, c in crossed if cut == k), default=rule.space ** 2)
            if self.via[k][y, x] or apart < rule.space ** 2:
                raise NoRoute("no room for a %s here: %s" % (rule.cut, self._via_stop(k, at)))
            out.append((z + step, y, x))
        return out

    def _via_stop(self, k, at):
        """What a via between layers ``k`` and ``k`` + 1 at ``at`` (dbu Point) is too close to, in words."""
        rule = self.r.vias[k]
        for z, half in zip((k, k + 1), rule.pad):
            name, pad = self.r.layers[z].name, db.Box(at, at).enlarged(half, half)
            gap = halos.gap(self.walls(z), name, pad, pad, self.dbu)
            if gap is not None:
                return gap.text if gap.edge.length() > 0 else "it would touch %s of another net" % name
        near = db.Region(db.Box(at, at).enlarged(rule.half, rule.half))
        for mim in self.r.mims:
            if rule.cut in mim.cuts and not (near.sized(mim.cuts[rule.cut]) & self.r._capacitors(mim)).is_empty():
                return "too close to a MIM capacitor"
        return "too close to another %s" % rule.cut

    # ------------------------------------------------------------------ width (RTE-11)
    def width(self):
        """The wire width of the next leg on the current layer, um (the layer's minimum when none is set)."""
        return self.r.layers[self.z].w * self.dbu

    def set_width(self, width):
        """Draw the next legs ``width`` um wide (None: the minimum). The grid of free nodes is built again for
        it; returns the width the router set (snapped to the grid), or None."""
        set_to = self.r.set_width(width)
        self.r.extract()
        self._build(self.point[1], self.window)
        return set_to

    def wider(self):
        now = self.width()
        nxt = next((w for w in WIDTHS if w > now + 1e-9), None)
        return self.set_width(nxt) if nxt is not None else self.r.width

    def narrower(self):
        now = self.width()
        smaller = [w for w in WIDTHS if w < now - 1e-9]
        minimum = self.r.layers[self.z].w_min * self.dbu
        return self.set_width(smaller[-1] if smaller and smaller[-1] > minimum + 1e-9 else None)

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

    def _slant(self, z, a, b, slant_first):
        """The nodes from a to b (nodes (y, x)) on z along a straight run and a 45 degree stretch, or None where they
        are not all free or there is nothing to slant."""
        dy, dx = b[0] - a[0], b[1] - a[1]
        n, sy, sx = min(abs(dy), abs(dx)), 1 if dy > 0 else -1, 1 if dx > 0 else -1
        if not n:
            return None
        bend = (a[0] + n * sy, a[1] + n * sx) if slant_first else (b[0] - n * sy, b[1] - n * sx)
        start, straight = (a, (*bend, *b)) if slant_first else (bend, (*a, *bend))
        stretch = [(z, start[0] + k * sy, start[1] + k * sx) for k in range(n + 1)]
        if not self._free(z, *straight) or not self._clear(z, stretch, sy * sx):
            return None
        run = self._run(z, *straight)
        return stretch[1:] + run if slant_first else run + stretch[1:]

    def _clear(self, z, nodes, up):
        """Whether a 45 degree stretch along ``nodes`` keeps away from everything on layer z. The free nodes are for the
        square end of a wire, whose corners reach further than the stretch does, so where one of them isn't free the
        stretch itself is measured. ``up``: 1 along (1, 1), -1 along (1, -1)."""
        layer, ends = self.r.layers[z], [self._point(*n[1:]) for n in (nodes[0], nodes[-1])]
        stretch = db.Region(slant.strip(*ends, layer.w // 2, slant.half(layer.w, self.r.grid)))
        near = stretch.bbox()
        for wall in self.walls(z):
            if wall.shape is not None and wall.box.enlarged(2 * wall.space, 2 * wall.space).touches(near) \
                    and not slant.beside(stretch, wall.space, db.Region(wall.shape)).is_empty():
                return False
        tight = [(y, x) for _, y, x in nodes if not self.wire_free[z, y, x]]
        if not tight:
            return True
        points = [self._point(y, x) for y, x in tight]
        o = db.Point(0, 0)
        section = slant.strip(o, o, layer.w // 2, slant.half(layer.w, self.r.grid))       # of the wire at a node
        if up < 0:
            section = section.transformed(db.Trans(db.Trans.M0))
        xs, ys = (np.array([getattr(p, axis) for p in points]) for axis in ("x", "y"))
        around = db.Box(*(int(v) for v in (xs.min(), ys.min(), xs.max(), ys.max())))
        for wall in self.walls(z):
            reach = layer.w // 2 + wall.space
            if wall.box.enlarged(reach, reach).touches(around) and slant.near(
                    wall.shape or db.Polygon(wall.box), section, xs, ys, wall.space, wall.square).any():
                return False
        return True

    def _slanted_leg(self, a, b, lead, tail, plain):
        """The Leg from node a to b with a 45 degree stretch, the straight run first (``flip``: last), else the other way
        round; None where neither keeps the rules. ``lead``, ``tail``: the vias before and after; ``plain``: the Leg to
        take the rest from."""
        for slant_first in (self.slant_first, not self.slant_first):
            nodes = self._slant(self.z, a, b, slant_first)
            if nodes is not None:
                try:
                    leg = self._preview_leg(lead + nodes + tail, finish=plain.finish, small=True)
                except NoRoute:
                    continue
                leg.ahead = plain.ahead
                return leg
        return None

    def _detour(self, z, a, b):
        """The cheapest way from a to b on layer z (steps plus BEND per bend), within DETOUR of the two; or None."""
        k = int(round(DETOUR / (self.r.p * self.dbu)))
        ny, nx = self.wire.shape[1:]
        ylo, yhi = max(min(a[0], b[0]) - k, 0), min(max(a[0], b[0]) + k, ny - 1)
        xlo, xhi = max(min(a[1], b[1]) - k, 0), min(max(a[1], b[1]) + k, nx - 1)
        free = self.wire_free[z]
        if not _joined(free[ylo:yhi + 1, xlo:xhi + 1], (a[0] - ylo, a[1] - xlo), (b[0] - ylo, b[1] - xlo)):
            return None       # no way round within the window: fail now, not after EXPAND steps (RTE-13)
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

    def _maze_leg(self, z, a, b, blocked_cuts=()):
        # Crop the existing obstacle and via masks to the cursor leg and its detour margin.
        margin = int(round(DETOUR / (self.r.p * self.dbu)))
        y = max(0, min(a[0], b[0]) - margin)
        x = max(0, min(a[1], b[1]) - margin)
        window = np.s_[:, y:max(a[0], b[0]) + margin + 1, x:max(a[1], b[1]) + margin + 1]
        wire = self.wire[window]
        if wire.size > MAZE_CELLS:
            raise NoRoute("interactive search window too large")
        via = self.via[window]
        if blocked_cuts:
            via = via.copy()
            x0, y0 = self.r.x0 + x * self.r.p, self.r.y0 + y * self.r.p
            for k, center in blocked_cuts:
                hit = self._via_clear_mask(via[k], k, center, x0=x0, y0=y0)
                if hit is not None:
                    via[k][hit[0]] |= hit[1]
        start = np.zeros_like(wire)
        goal = np.zeros_like(wire)
        start[z, a[0] - y, a[1] - x] = True
        goal[z, b[0] - y, b[1] - x] = True
        path = self.r._search(wire, via, start, goal, limit=EXPAND)
        return [(layer, row + y, col + x) for layer, row, col in path[1:]]

    def _destination_grid(self, points, refresh=False):
        span = db.Box(self.point[1], self.point[1])
        for p in points:
            span += db.Box(p, p)
        margin = round(2 * DETOUR / self.dbu)
        window = span.enlarged(margin, margin)
        if refresh or not self.window.contains(window.p1) or not self.window.contains(window.p2):
            _, _, nx, ny = self.r._grid(window)
            if nx * ny * len(self.r.layers) > 4 * MAZE_CELLS:
                raise NoRoute("destination span is too large")
            self.r.extract()
            self._build(self.point[1], window)
        self._use()

    def destination_at(self, at):
        """Lock a location and layer on the wire's net."""
        point = at.to_itype(self.dbu)
        self._destination_grid([point], refresh=True)
        for z in sorted(range(len(self.r.layers)), key=lambda z: abs(z - self.z)):
            if not self._copper_at(z, point).is_empty():
                return at, z
        raise NoRoute("click a pad or track on the wire's net")

    def _fixed_search(self, source, goals, prefix=None, budget=None):
        r = self.r
        z, y, x = source
        if not self._inside(y, x):
            raise NoRoute("the fixed point is outside the search window")
        if self.wire[source]:
            raise NoRoute("no clearance at the fixed point")
        failure = "search limit reached"
        for distance in (DETOUR, 2 * DETOUR):
            if budget is not None and budget[0] <= 0:
                raise NoRoute("search limit reached")
            margin = round(distance / (r.p * self.dbu))
            y0 = max(0, min(y, min(g[1] for g in goals)) - margin)
            x0 = max(0, min(x, min(g[2] for g in goals)) - margin)
            y1 = max(y, max(g[1] for g in goals)) + margin + 1
            x1 = max(x, max(g[2] for g in goals)) + margin + 1
            clip = np.s_[:, y0:y1, x0:x1]
            wire = self.wire[clip]
            if wire.size > MAZE_CELLS:
                raise NoRoute("interactive search window too large")
            start, end = np.zeros_like(wire), np.zeros_like(wire)
            start[z, y - y0, x - x0] = True
            for layer, row, col in goals:
                end[layer, row - y0, col - x0] = True
            via = self.via[clip]
            if prefix:
                via = via.copy()
                r.x0, r.y0 = self.x0 + x0 * r.p, self.y0 + y0 * r.p
                try:
                    for k, rule in enumerate(r.vias):
                        for box in r._boxes(prefix.get(rule.cut, db.Region())):
                            r._keep_away(via[k], box, rule.half, rule.space)
                finally:
                    self._use()
            step_limit = min(EXPAND, budget[0]) if budget is not None else EXPAND
            try:
                path = r._search(wire, via, start, end, limit=step_limit, _budget=budget)
                return [(layer, row + y0, col + x0) for layer, row, col in path]
            except NoRoute as error:
                failure = str(error)
                if "search limit" in failure or (budget is not None and budget[0] <= 0):
                    break
        raise NoRoute(failure)

    def _preview_leg(self, path, prefix=None, finish=False, going_on=None, small=False):
        """The Leg along ``path``, cleaned up; NoRoute where it breaks a rule. ``small``: metal under the minimum area is
        fine, as the wire may go on from there."""
        leg = Leg(path=path, finish=finish, going_on=going_on)
        if len(path) < 2:
            return leg
        r = self.r
        shapes, _ = r._draw(path)
        own = self.own
        if prefix:
            own = [region + prefix.get(layer.name, db.Region()) for layer, region in zip(r.layers, own)]
        r._clean(shapes, own, self.others)
        combined = dict(prefix or {})
        for name, region in shapes.items():
            combined[name] = combined[name] + region if name in combined else region
        violations = [v for v in self._violations(combined, finish, going_on) if not small or " area < " not in v[0]]
        if violations:
            raise NoRoute(violations[0][0])
        leg.shapes = shapes
        leg.boxes = [(name, poly.to_dtype(self.dbu)) for name, region in shapes.items() for poly in region.each()]
        return leg

    def maze_to(self, cursor, destination, finish=False, refresh=False):
        """Preview a waypoint leg and its continuation, or the direct finishing leg."""
        at, target_layer = destination
        goal_point = at.to_itype(self.dbu)
        cursor_point = cursor.to_itype(self.dbu)
        try:
            self._destination_grid([goal_point] if finish else [goal_point, cursor_point], refresh)
            copper = self._copper_at(target_layer, goal_point)
            if copper.is_empty():
                raise NoRoute("the destination is gone")
            r = self.r
            radius = round(SNAP / self.dbu)
            local = db.Region(db.Box(goal_point, goal_point).enlarged(radius, radius))
            destination_metal = copper & local
            finish = finish or any(poly.inside(cursor_point) for poly in destination_metal.each_merged())
            # Keep enough copper outside the landing window to test the end width.
            hw = r.layers[target_layer].w // 2
            lands = np.zeros_like(self.wire_free[target_layer])
            r._ends(lands, copper & local.sized(hw), hw, snap=True)
            lands &= self.wire_free[target_layer]
            gy, gx = self._index(goal_point)
            k = max(1, radius // r.p)
            y0, x0 = max(0, gy - k), max(0, gx - k)
            goals = [(target_layer, int(y) + y0, int(x) + x0)
                     for y, x in np.argwhere(lands[y0:gy + k + 1, x0:gx + k + 1])]
            if not goals and finish:
                raise NoRoute("no legal landing near the destination")
            z0, p0 = self.point
            a = self._index(p0)
            lead = self._vias(*a, z0, self.z)
            if lead is None:
                raise NoRoute("the starting via stack is blocked")
            prefix = [(z0,) + a] + lead
            source = prefix[-1]
            starting_cuts = r._draw(prefix)[0] if lead else None
            if finish:
                path = prefix[:-1] + self._fixed_search(source, goals, starting_cuts)
                return MazePreview(self._preview_leg(path, finish=True))
        except NoRoute as error:
            return MazePreview(message=str(error))

        first = None
        problem = "no legal junction near the cursor"
        # A wire can start on the same track it is being routed back to.
        finish_at_contact = set(goals).isdisjoint(prefix)
        goal_nodes = set(goals) if finish_at_contact else set()
        # Bound total A* work across layers so blocked continuations cannot stall mouse moves.
        budget = [2 * EXPAND]
        for z in sorted(range(len(self.r.layers)), key=lambda z: abs(z - self.z)):
            if budget[0] <= 0:
                break
            near = self._nearest(self.wire_free[z], self._index(cursor_point))
            if near is None:
                continue
            junction = (z,) + near
            try:
                path = prefix[:-1] + self._fixed_search(source, [junction], starting_cuts, budget=budget)
                end = next((i + 1 for i, node in enumerate(path) if node in goal_nodes), None)
                leg = self._preview_leg(path[:end], finish=end is not None)
            except NoRoute as error:
                if first is None:
                    problem = str(error)
                continue
            new_metal = leg.shapes.get(r.layers[target_layer].name)
            if leg.finish or (finish_at_contact and new_metal is not None
                              and not new_metal.interacting(destination_metal).is_empty()):
                leg.finish = True
                return MazePreview(leg)
            if first is None:
                first = leg
            if not goals:
                return MazePreview(first, message="no legal landing near the destination")
            try:
                path = self._fixed_search(junction, goals, leg.shapes, budget=budget)
                return MazePreview(leg, self._preview_leg(path, leg.shapes, finish=True))
            except NoRoute as error:
                problem = "continuation: " + str(error)
        return MazePreview(first, message=problem)

    def preview(self, cursor, maze=False, land=True):
        """The Leg from the last fixed point to ``cursor`` (a DPoint). ``land``: over metal of the net, end on it."""
        self._ensure(cursor)
        z0, p0 = self.point
        a = self._index(p0)
        lead = [] if z0 == self.z else self._vias(a[0], a[1], z0, self.z)
        if lead is None:
            leg = Leg(ok=False)
            return self._dress(leg, [(z0,) + a])
        z = self.z
        a_pt = self._point(*a)
        lead_cuts = {k: a_pt for k in range(min(z0, z), max(z0, z))} if lead else None
        b = self._index(cursor)
        leg = Leg()
        # Both the starting piece and the net's other pieces can provide a landing.
        tail = []
        tail_cuts = ()
        landing = self._landing(cursor, b, lead_cuts=lead_cuts) if land and self._inside(*b) else None
        if landing:
            lb, target = landing
            vias = self._vias(*lb, z, target)
            if vias is not None:
                b, tail = lb, vias
                if tail:
                    b_pt = self._point(*b)
                    tail_cuts = tuple((k, b_pt) for k in range(min(z, target), max(z, target)))
                leg.finish = b != a or bool(lead or tail)
            else:
                landing = None
        if not landing:
            snapped = self._nearest(self.wire_free[z], b) if self._inside(*b) else None
            if snapped is None:
                leg.ok = False
                return self._dress(leg, [(z0,) + a] + lead)
            dy, dx = b[0] - snapped[0], b[1] - snapped[1]
            if dy or dx:                  # the cursor is over a wall: every node nearer to it is too close to one
                step = (dy > 0) - (dy < 0), (dx > 0) - (dx < 0)
                leg.ahead = (z, snapped[0] + (step[0] if abs(dy) >= abs(dx) else 0),
                             snapped[1] + (step[1] if abs(dx) > abs(dy) else 0))
            b = snapped
        if maze:
            blocked_cuts = (tuple(lead_cuts.items()) if lead_cuts else ()) + tail_cuts
            try:
                path = self._maze_leg(z, a, b, blocked_cuts=blocked_cuts)
            except NoRoute:
                leg.ok = leg.finish = False
                leg.ahead = None
                return self._dress(leg, [(z0,) + a])
            leg.path = [(z0,) + a] + lead + path + tail
            result = self.r._geometry(leg.path, self.own, self.others, self.net, self.window)
            leg.shapes = result.shapes
            leg.ok = not result.violations
            leg.boxes = [(name, poly.to_dtype(self.dbu)) for name, reg in leg.shapes.items()
                         for poly in reg.each()]
            return leg
        if self.slanted and self.can_slant():
            slanted = self._slanted_leg(a, b, [(z0,) + a] + lead, tail, leg)
            if slanted is not None:
                return slanted
        order = self._order(b[0] - a[0], b[1] - a[1])
        best = None
        for o in (order, {"h": "v", "v": "h"}[order]):
            nodes, n = self._ell(z, a, b, o)
            if n == len(nodes):
                best = nodes
                break
            if o == order:
                partial, ahead = nodes[:n], nodes[n]
        if best is None:
            best = self._detour(z, a, b)
        if best is None:
            best, leg.ok, leg.finish, tail, leg.ahead = partial, False, False, [], ahead
        return self._dress(leg, [(z0,) + a] + lead + best + tail)

    def _dress(self, leg, path):
        leg.path = path
        shapes, _ = self.r._draw(path)
        for name, reg in shapes.items():
            for poly in reg.each():
                leg.boxes.append((name, poly.bbox().to_dtype(self.dbu)))
        return leg

    def commit(self, cursor, maze=False):
        """Insert the leg to ``cursor``; returns it (``Leg.finish``: the wire is done). Nothing is inserted for
        an empty leg."""
        leg = self.preview(cursor, maze=maze)
        if len(leg.path) < 2 or (maze and not leg.ok):
            return leg
        return self.commit_leg(leg)

    def commit_leg(self, leg):
        """Insert the preview's first leg at the current grid origin."""
        if len(leg.path) < 2:                    # nothing to draw: on with the layer it ends on
            self.z = leg.path[-1][0]
            return leg
        r = self.r
        self._use()
        shapes = leg.shapes
        if not shapes:
            shapes, _ = r._draw(leg.path)
            r._clean(shapes, self.own, self.others)
        self.violations = self._violations(shapes, leg.finish, leg.going_on)
        if self.branch is None:
            self.branch = Branch(r.ly, r.top, r.T)
        handles = self.branch.insert(shapes, r.width, r.centreline(leg.path))
        names = {l_.name: z for z, l_ in enumerate(r.layers)}
        vias = {v.cut: k for k, v in enumerate(r.vias)}
        for name, shape in handles:
            if name in names:
                self.own[names[name]].insert(shape.polygon)
            if name in r.regions:
                r.regions[name].insert(shape.polygon)
            if name in vias:
                r._region(name).insert(shape.polygon)        # the full cuts the grid keeps vias away from
            if name in vias:
                k = vias[name]
                rule = r.vias[k]
                r._keep_away(self.via[k], shape.bbox(), rule.half, rule.space)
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
        if not self.legs:
            self.branch = None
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
        for piece in slant.pieces(inner if not inner.is_empty() else metal):   # narrower than the wire: on it
            b = piece.bbox()
            p = db.Point(min(max(at.x, b.left), b.right), min(max(at.y, b.bottom), b.top))
            if not piece.inside(p):
                p = slant.apart(db.Polygon(db.Box(p, p).enlarged(1, 1)), piece)[2]
            d = p.distance(at)
            if best is None or d < best[0]:
                best = (d, p)
    return best[1].to_dtype(router.ly.dbu) if best else None
