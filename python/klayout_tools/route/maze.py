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

Wire width (RTE-11): ``Router(width=...)`` or ``set_width`` draws every wire at that width (snapped up to the
manufacturing grid, never under a layer's minimum) instead of the minimum: the free nodes, landings and
clean-up are sized from it, a wire as wide as a layer's wide-metal threshold keeps the wide spacing from
everything, and a layer change gets the largest via array that fits the narrower of the two wires (VIA_STACK's
fit, and the array spacing where the PDK has one). Width checks keep the layer's minimum.

Rules by net (RTE-7): ``Router(rules={net: rules.Rule})`` gives a net its width, its spacing to other nets and its cuts
per via. Device pins are often narrower, or closer together, than such a wire, so it is drawn to the rule where there
is room and steps down to the minimum where there is not (``_levels``): the search runs on the nodes the thinnest wire
may use and pays more where the full one does not fit, and each stretch is drawn at the widest level that is free
along it. ``Router(taper=True)`` does the same for ``width``, which otherwise is kept all the way or refused.
``Route.narrow`` says how much of the wire is under its rule. Each stretch is a leg of the route's branch with its own
width.

After the search: gaps narrower than the spacing between the new metal and
the net's own (notches, also corner to corner) are filled. A route starts and ends where its wire
fits inside the metal it lands on; on metal narrower than the wire it may
overhang a corner, and the neck that leaves is closed with a box. The window
is checked for width and space (Euclidean, as the decks measure) before and
after. If anything is new, the search runs again with the wire kept away
from it (``RETRIES`` times); what remains is reported in ``Route.violations``.
"""

import heapq
import random
from dataclasses import dataclass, field
from math import ceil

import klayout.db as db
import numpy as np

from klayout_tools.core import limits
from klayout_tools.pdk import ROUTING_LAYERS as DEFAULT_LAYERS

from . import guide, halo, slant
from .branches import Branch, ownership
from .joined import Joined
from .rules import Rule

# cost per um along x and along y
COST = {"li": (4.0, 4.0), "met1": (1.5, 1.5), "met2": (3.0, 1.0), "met3": (1.0, 3.0), "met4": (3.0, 1.0),
        "metal1": (1.5, 1.5), "metal2": (3.0, 1.0), "metal3": (1.0, 3.0), "metal4": (3.0, 1.0)}
VIA_COST = 1.0
RETRIES = 3            # searches again, around what the last one broke
MAX_CELLS = 12_000_000  # default 3D grid cap (~72 MB buffers; covers ~85x85 um at 50 nm pitch)
MAX_EXPAND = 250_000   # default A* node-expansion cap across windows and retries
GUIDE_AFTER = 20_000   # a search this long starts again with a map of the way round the obstacles (``guide``)
LIMIT_REACHED = "search limit reached"
RETRY_FACTOR = 8       # Route all searches a flight line that reached the cap once more, this much further
RETRY_FAILURES = 3     # and stops trying again after this many such searches found nothing (some 25 s each)
RIP_ROUNDS = 8         # Route all takes the wires around a failed flight line out and routes them in this many orders
RIP_EXPAND = 60_000    # with short searches: another order finds more than a longer search
RIP_CROWDING = 1.0     # and a step that closes in another net's contact costing this much more per um
RIP_FAILURES = 3       # and stops after this many flight lines it could not help so
TAPER = (1.0, 0.7, 0.45, 0.25)  # the widths a wire steps down through to the minimum, as parts of its own
TAPER_COST = 3.0       # what a wire narrower than its rule costs more per um, at most (``Router._taper_cost``)


class NoRoute(RuntimeError):
    pass


@dataclass
class _Layer:
    name: str
    w: int              # wire width as drawn, dbu (the minimum unless a width is set)
    s: int              # spacing
    s_wide: int         # spacing next to wide metal
    wide: int           # what counts as wide (either side at least this)
    area: float         # um2
    cost: tuple
    w_min: int = 0      # the layer's minimum width (width checks)
    hole: float = 0.0   # the minimum area of a hole in the metal, um2 (0: no rule)
    near: bool = False  # ``s_wide`` also between metal that is no farther than it from wide metal

    @property
    def wide_wire(self):
        return self.w >= self.wide


@dataclass
class _Via:
    cut: str
    size: int
    space: int
    pad: tuple          # (lower, upper) half sizes, dbu
    enc: tuple = (0, 0)     # the cut's enclosure by the lower and upper metal, dbu
    base_pad: tuple = None  # the pads of a single cut
    array: tuple = None     # (n cuts, from this many on a side, spacing): the PDK's array rule, if any
    n: int = 1              # cuts on a side (a wide wire's layer change: an n x n array)
    half: int = 0           # half the array's side, dbu

    def offsets(self):
        """Cut centre offsets along one side of the array (dbu)."""
        pitch = self.size + self.pitch_space()
        return [int(round((i - (self.n - 1) / 2) * pitch)) for i in range(self.n)]

    def pitch_space(self):
        return self.array[1] if self.array and self.n >= self.array[0] else self.space


@dataclass
class _Mim:
    cap: str            # the capacitor layer
    metal: str          # its bottom plate's metal
    space: int          # that metal, on another net, to the capacitor (dbu)
    cuts: dict          # cut layer -> distance to the capacitor (dbu)
    grow: int           # the bottom plate the decks measure from, past the capacitor (dbu)
    plate_space: int    # that plate to metal joined to it, and the drawn plate to other metal (dbu; 0: no rule)


@dataclass
class Route:
    net: str
    shapes: dict = field(default_factory=dict)       # layer name -> Region (dbu)
    length: float = 0.0                              # um of wire
    vias: int = 0
    violations: list = field(default_factory=list)   # [(rule text, DEdgePair or DBox)]

    landings: tuple = ()  # actual first and last grid points (um)
    width: float = None   # um, when routed wider than the minimum (RTE-11)
    narrow: float = 0.0   # um of wire under the net's rule: narrower, or closer to other nets
    single: int = 0       # vias with fewer cuts than the rule asks for
    legs: list = None     # [(shapes, width, centreline)] of a wire that changes its width
    centreline: list = field(default_factory=list)   # [(layer name, x, y)] dbu: corners and vias (RTE-10)

    branch: tuple = None  # (order, uid) of the shapes inserted last (``branches``)

    def insert(self, layout, cell, table):
        branch = Branch(layout, cell, table)
        for leg in self.legs or [(self.shapes, self.width, self.centreline)]:
            branch.insert(*leg)
        self.branch = (branch.order, branch.uid)


def layer_rules(table, name, dbu):
    """The _Layer of the layer ``name``: its width, spacing and area rules in dbu."""
    w, s = (v or 0 for v in table.width_space(name))
    wide, area, hole = (table.rules.get(name + key) for key in ("_s_wide", "_area", "_hole_area"))
    return _Layer(name, int(round(w / dbu)), int(round(s / dbu)), int(round((wide.value if wide else s) / dbu)),
                  int(round(wide.wide / dbu)) if wide else 1 << 40, area.value if area else 0.0,
                  COST.get(name, (1.0, 1.0)), int(round(w / dbu)), hole.value if hole else 0.0,
                  bool(wide and wide.near))


def mim_rules(table, dbu):
    """[_Mim]: what keeps metal and cuts away from the PDK's MIM capacitors."""
    return [_Mim(cap, metal, int(round(table.um(rule) / dbu)),
                 {cut: int(round(table.um(key) / dbu)) for cut, key in cuts.items()},
                 int(round(table.um(grow) / dbu)), int(round(table.um(joined) / dbu)) if joined else 0)
            for cap, (metal, rule, cuts, grow, joined) in table.mim_keepout.items()]


def _closer(a, b, space):
    """Whether boxes ``a`` and ``b`` overlap or come closer than ``space`` (Euclidean, as the decks measure)."""
    dx = max(0, b.left - a.right, a.left - b.right)
    dy = max(0, b.bottom - a.top, a.bottom - b.top)
    return dx * dx + dy * dy < space * space


class Router:
    """Routes connections in ``top`` (a cell of ``layout``) with the rules of ``table``."""

    def __init__(self, layout, top, table, layers=None, pitch=0.05, margin=3.0, square_metals=(), width=None,
                 rules=None, taper=False):
        self.ly, self.top, self.T = layout, top, table
        dbu = layout.dbu
        self.p = int(round(pitch / dbu))
        self.grid = max(int(round(table.grid / dbu)), 1)
        self.margin = int(round(margin / dbu))
        self.square_metals = set(square_metals)
        # the layout's highest metal (core.limits) holds for every tool that routes
        names = limits.allowed(layout, table, layers or DEFAULT_LAYERS[table.name])
        self.layers = [layer_rules(table, n, dbu) for n in names]
        stack = {m: (cut, lo, hi) for m, cut, lo, hi in table.stack}
        self.vias = []
        for lo, hi in zip(names, names[1:]):
            cut, e_lo, e_hi = stack[lo]
            size = table.um(cut)
            pad = (int(round((size / 2 + table.um(e_lo)) / dbu)), int(round((size / 2 + table.um(e_hi)) / dbu)))
            arr = table.rules.get(cut + "_s_array")
            self.vias.append(_Via(cut, int(round(size / dbu)), int(round(table.um(cut + "_s") / dbu)), pad,
                                  (int(round(table.um(e_lo) / dbu)), int(round(table.um(e_hi) / dbu))), pad,
                                  (int(arr.wide), int(round(arr.value / dbu))) if arr else None))
        self.width = None
        self.set_width(width)
        self.rules = {net.upper(): rule for net, rule in (rules or {}).items()}
        self.taper = taper
        self._terms = {}             # {NET: [Terminal]}: where the nets with a spacing of their own are (``know``)
        self._spaced = []            # [([Region per layer], um)]: their metal (``_nets_with_spacing``)
        self.mims = mim_rules(table, dbu)
        # The capacitors whose bottom plate is on the net being wired: a wire in progress may pass them, as it can
        # still join the plate. Empty for finished wiring, which has to touch the plate or keep away.
        self.own_plates = db.Region()
        self._net_plates = []
        self._plates_off = True            # keep the net's wires off its own plates too (``route_to``)
        self._cut_names = {c for _, c, _ in table.connect if c in table.layers}
        self._onto = None            # {layer name: Region}: where the route being searched may end (``route_to``)
        self.crowding = 0            # what wire next to another net's contact costs more per um (``_near_contacts``)
        self.joining = False         # an inserted route is added to the extraction instead of extracting again
        self.extract()

    def set_width(self, width=None, cuts=1):
        """Draw wires ``width`` um wide (None: each layer's minimum). Snapped up to twice the manufacturing grid
        so the wire's edges stay on it; a layer whose minimum is wider keeps its minimum. ``cuts``: at least so many
        in a via. Returns the width set."""
        dbu, g = self.ly.dbu, self.grid
        w = None
        if width:
            w = -(-int(round(width / dbu)) // (2 * g)) * 2 * g
        for layer in self.layers:
            layer.w = max(layer.w_min, w) if w else layer.w_min
        from klayout_tools.gen.via_stack import _fit
        for k, v in enumerate(self.vias):
            lo, hi = self.layers[k], self.layers[k + 1]
            v.n = 1
            if w:
                span = min(lo.w, hi.w)
                v.n = max(1, _fit(span, v.size, v.space, max(v.enc)))
                if v.array and v.n >= v.array[0]:         # the array spacing, then as many as fit with it
                    v.n = max(min(v.n, v.array[0] - 1), _fit(span, v.size, v.array[1], max(v.enc)))
            while v.n * v.n < cuts:
                v.n += 1
            v.half = (v.n * v.size + (v.n - 1) * v.pitch_space()) // 2
            v.pad = (max(v.base_pad[0], lo.w // 2, v.half + v.enc[0]),
                     max(v.base_pad[1], hi.w // 2, v.half + v.enc[1]))
        self.width = w * dbu if w else None
        return self.width

    # ------------------------------------------------------------------ connectivity
    def extract(self):
        """Extract the layout again (after routes were inserted). Connectivity and conductors come from the
        placed cells' cached abstracts (``schematic.abstract``: on the buck 0.03 s instead of 0.26 s, which a
        Move Routed plan paid after every wire it added); the abstracts keep one cut per joined pair, so the
        cut layers the grid keeps vias away from are read in full, flat, when first asked for (``_region``)."""
        from klayout_tools.schematic import abstract
        self.l2n, self.regions = abstract.extract(self.ly, self.top, self.T)
        self._cuts = {}
        self._caps = {}

    def _join(self, nets, route):
        """Take the inserted ``route`` between ``nets`` into the extraction (``joined``)."""
        if not isinstance(self.l2n, Joined):
            self.l2n = Joined(self.l2n, self.regions)
            self.regions = self.l2n.regions
        self.l2n.join(nets, route.shapes)
        for name, region in route.shapes.items():
            if name in self._cuts:
                self._cuts[name] = self._cuts[name] + region

    def _reached(self, nets, route):
        """The one of ``nets`` whose metal ``route`` ends on, or None when that is not plain."""
        touched = [n for n in nets if any(not (self._own([n], name) & region).is_empty()
                                          for name, region in route.shapes.items() if name in self.regions)]
        return touched[0] if len(touched) == 1 else None

    def know(self, terms):
        """Where the nets are ({net: [Terminal]}), so that other wires keep the spacing of those that have their own."""
        self._terms = {net.upper(): list(ts) for net, ts in terms.items()}

    def reach(self):
        """How far around a contact the wires count that can close it in, dbu: two wires and their spacings beside a
        via pad, on the widest layer."""
        return max(2 * (layer.w + layer.s) for layer in self.layers) + max(max(v.pad) for v in self.vias)

    def _capacitors(self, mim):
        """The MIM capacitors on layer ``mim.cap``, as a Region."""
        if mim.cap not in self._caps:
            li = self.ly.find_layer(*self.T.layer(mim.cap))
            self._caps[mim.cap] = db.Region(self.top.begin_shapes_rec(li)).merged() if li is not None else db.Region()
        return self._caps[mim.cap]

    def no_capacitors(self):
        return all(self._capacitors(mim).is_empty() for mim in self.mims)

    def _net(self, term):
        reg = self.regions.get(term.layer)
        net = self.l2n.probe_net(reg, term.at) if reg is not None else None
        if net is None:
            raise NoRoute("%s.%s: on no conductor" % (term.instance, term.name))
        return net

    def _region(self, name):
        if name in self._cut_names:
            if name not in self._cuts:
                li = self.ly.find_layer(*self.T.layer(name))
                self._cuts[name] = db.Region(self.top.begin_shapes_rec(li)) if li is not None else db.Region()
            return self._cuts[name]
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
        for piece in slant.pieces(region.sized(-inset)):
            if not piece.is_box():
                self._mark_piece(mask, piece)
                continue
            bx = piece.bbox()
            gx = gy = 0
            if slack:
                # When an interval has no grid node, admit the closest one.
                if (bx.left - self.x0 - 1) // self.p == (bx.right - self.x0) // self.p:
                    gx = slack
                if (bx.bottom - self.y0 - 1) // self.p == (bx.top - self.y0) // self.p:
                    gy = slack
            self._mark(mask, bx, gx, strict=False, grow_y=gy)
        if not mask.any():
            self._mark_inside(mask, region)

    def _mark_inside(self, mask, region):
        """Set the nodes of ``mask`` on the metal ``region``."""
        for piece in slant.pieces(region):
            if piece.is_box():
                self._mark(mask, piece.bbox(), 0, strict=False)
            else:
                self._mark_piece(mask, piece)

    def _mark_piece(self, mask, piece):
        """Set the nodes of ``mask`` inside the convex Polygon ``piece``."""
        for where, xs, ys in self._nodes(mask, piece.bbox()):
            mask[where] |= slant.distance(piece, xs, ys) == 0

    def _nodes(self, mask, box):
        """One (slices of ``mask``, x, y) of the nodes in ``box``, or none if there are none."""
        p, x0, y0 = self.p, self.x0, self.y0
        i0, i1 = max(-(-(box.left - x0) // p), 0), min((box.right - x0) // p, mask.shape[1] - 1)
        j0, j1 = max(-(-(box.bottom - y0) // p), 0), min((box.top - y0) // p, mask.shape[0] - 1)
        if i0 <= i1 and j0 <= j1:
            xs, ys = np.meshgrid(x0 + np.arange(i0, i1 + 1) * p, y0 + np.arange(j0, j1 + 1) * p)
            yield (slice(j0, j1 + 1), slice(i0, i1 + 1)), xs, ys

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

    def _metal_walls(self, layer, others):
        return halo.metal_walls(layer, others, layer.name in self.square_metals, self._broad(layer, others.bbox()))

    def _broad(self, layer, box):
        """The wide parts of the layout's metal on ``layer`` in ``box``, as wide as they are beyond it."""
        if layer.s_wide <= layer.s or box.empty():
            return db.Region()
        return halo.wide_part(layer, self._region(layer.name) & db.Region(box.enlarged(layer.wide, layer.wide)))

    def _plate_walls(self, mim, caps):
        return halo.plate_walls(mim, caps, self._region(mim.metal) if not caps.is_empty() else caps)

    def walls(self, z, own, others, window):
        """[Wall]: what the wires of layer ``z`` keep away from in ``window`` (dbu Box): the metal ``others`` (Region)
        and the MIM capacitors that don't sit on ``own``, the net's metal on that layer."""
        layer = self.layers[z]
        out = list(self._metal_walls(layer, others))
        for mim in self.mims:
            if mim.metal == layer.name:
                near = self._capacitors(mim).interacting(db.Region(window.enlarged(mim.space, mim.space)))
                out += self._plate_walls(mim, near.not_interacting(own))
        return out

    def _mark_walls(self, mask, walls, inner):
        """Set the nodes where a square of half-size ``inner`` is too close to one of ``walls``."""
        square, rounded = [], []
        for wall in walls:
            if wall.shape is not None:
                own = db.Polygon(db.Box(-inner, -inner, inner, inner))
                for where, xs, ys in self._nodes(mask, wall.box.enlarged(inner + wall.space, inner + wall.space)):
                    mask[where] |= slant.near(wall.shape, own, xs, ys, wall.space, wall.square)
            elif wall.square:
                square.append((wall.box, wall.space))
            else:
                rounded.append((wall.box, wall.space))
        self._mark_all(mask, square, inner, True)
        self._mark_all(mask, rounded, inner, False)

    def _mark_all(self, mask, boxes, inner, square):
        """``_keep_away`` (``square``: ``_mark`` with ``inner`` and the space) for all ``boxes`` [(Box, space)] at once: the
        nodes of each grid row that a box forbids are one run, and the runs are added up along the rows."""
        if not boxes:
            return
        ny, nx = mask.shape
        p = self.p
        b = np.array([(x.left, x.bottom, x.right, x.top, space) for x, space in boxes], np.int64)
        left, right = b[:, 0] - inner - self.x0, b[:, 2] + inner - self.x0
        low, high, space = b[:, 1] - inner - self.y0, b[:, 3] + inner - self.y0, b[:, 4]
        first = np.maximum((low - space) // p + 1, 0)                   # rows strictly within the space
        last = np.minimum(-(-(high + space) // p) - 1, ny - 1)
        rows = np.maximum(last - first + 1, 0)
        each = np.repeat(np.arange(len(b)), rows)
        if not len(each):
            return
        row = np.arange(len(each)) - np.repeat(np.cumsum(rows) - rows, rows) + first[each]
        y, space = row * p, space[each]
        if square:
            reach = space - 1
        else:                                       # how far the round corner reaches at this row
            off = np.maximum(np.maximum(low[each] - y, y - high[each]), 0)
            reach = np.floor(np.sqrt(space * space - off * off - 1.0)).astype(np.int64)
        i0 = np.maximum(-((reach - left[each]) // p), 0)
        i1 = np.minimum((right[each] + reach) // p, nx - 1)
        some = i0 <= i1
        flat = row[some] * (nx + 1)
        size = ny * (nx + 1)
        runs = (np.bincount(flat + i0[some], minlength=size) - np.bincount(flat + i1[some] + 1, minlength=size))
        mask |= np.cumsum(runs.reshape(ny, nx + 1), axis=1)[:, :nx] > 0

    def _obstacles(self, layer, others, inner, mask):
        self._mark_walls(mask, self._metal_walls(layer, others), inner)

    def _near_contacts(self, others, shape):
        """The nodes (bool, of ``shape``) where a wire leaves no track free between itself and the metal of a placed
        cell on another net (``others``): it closes that contact in on this side."""
        mask = np.zeros(shape, bool)
        for z, layer in enumerate(self.layers):
            li = self.ly.find_layer(*self.T.layer(layer.name))
            if li is None:
                continue
            it = self.top.begin_shapes_rec_touching(li, others[z].bbox())
            it.min_depth = 1
            cells = db.Region(it)
            for box in self._boxes(others[z] & cells):
                self._mark(mask[z], box, layer.w // 2 + layer.s + layer.w_min + layer.s)
        return mask

    # ------------------------------------------------------------------ routing
    def route(self, a, b, net_name="", insert=False, focus=None, max_cells=MAX_CELLS, width=None, limit=MAX_EXPAND):
        """A Route from terminal ``a``'s piece of the net to terminal ``b``'s (a flight line). Raises NoRoute."""
        return self.route_to(a, [b], net_name, insert, focus=focus, max_cells=max_cells, width=width, limit=limit)

    def route_to(self, a, targets, net_name="", insert=False, focus=None, max_cells=MAX_CELLS, width=None,
                 limit=MAX_EXPAND, onto=None):
        """A Route from terminal ``a``'s piece of the net to the nearest piece holding one of ``targets``
        (terminals of the same net) other than ``a``'s own. A flight line's ``focus`` points seed the
        first search window. Each search can land anywhere on the pieces within that window. ``width``: this
        route's wire width (um), else the router's (``set_width``). ``max_cells`` and ``limit`` bound grid
        memory and total A* expansions across window escalations and retries. ``onto`` ({layer name: Region}): end
        only on this metal of the targets, such as a trunk (``trunk``)."""
        if max_cells is None:
            max_cells = MAX_CELLS
        if limit is None:
            limit = MAX_EXPAND
        if width is not None:
            kept = self.width
            self.set_width(width)
            try:
                return self.route_to(a, targets, net_name, insert, focus, max_cells, limit=limit, onto=onto)
            finally:
                self.set_width(kept)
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
        budget = [limit]
        spans = ((focus_span, 1), (expanded_span, 3), (expanded_span, 8))
        # A net reaches its own MIM bottom plate by the capacitor cell's contacts, on another layer, where a landing
        # cannot leave a jog at the plate; on the plate's own metal only when there is no such route.
        passes = [True] if self.no_capacitors() else [True, False]
        self._onto = onto
        for plates_off, (span, k) in ((off, s) for off in passes for s in spans):
            if best is not None and not plates_off:
                break
            self._plates_off = plates_off
            window = span.enlarged(self.margin * k, self.margin * k)
            _, _, nx, ny = self._grid(window)
            if nx * ny * len(self.layers) > max_cells:
                # the smaller windows' failure says what blocks the route; the budget only when none ran
                last = last or NoRoute("route search window too large")
                continue
            if budget[0] <= 0:
                last = last or NoRoute(LIMIT_REACHED)
                break
            try:
                r = self._route(na, nbs, window, net_name, budget=budget)
            except NoRoute as e:
                last = e
                if budget[0] <= 0:
                    break
                continue
            if best is None or len(r.violations) < len(best.violations):
                best = r
            if focus is None or not best.violations:
                break
        if best is None:
            raise last
        if insert:
            best.insert(self.ly, self.top, self.T)
            reached = (nbs[0] if len(nbs) == 1 else self._reached(nbs, best)) if self.joining else None
            if reached is not None:
                self._join([na, reached], best)
            else:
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
        grow_max = max(max(l_.s_wide for l_ in L) + max([max(v.pad) for v in V] + [l_.w // 2 for l_ in L]), 0) + self.p
        if not self.no_capacitors():
            grow_max += max(mim.space for mim in self.mims)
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
            self._ends(start[z], o_a, layer.w // 2)
            self._ends(goal[z], o_b, layer.w // 2)
        self._mark_others(wire, via, own, others, window, clip)
        return wire, via, start, goal, own, others

    def _mark_others(self, wire, via, own, others, window, clip):
        """Set the nodes of ``wire`` and ``via`` where the wires and vias, as wide as they are set, may not go."""
        L, V = self.layers, self.vias
        for z, layer in enumerate(L):
            self._obstacles(layer, others[z], layer.w // 2, wire[z])
        for k, v in enumerate(V):
            self._obstacles(L[k], others[k], v.pad[0], via[k])
            self._obstacles(L[k + 1], others[k + 1], v.pad[1], via[k])
            self._mark_all(via[k], [(bx, v.space) for bx in self._boxes(self._region(v.cut) & clip)], v.half, False)
        self._mim_obstacles(window, own, wire, via)

    # ------------------------------------------------------------------ rules by net
    def _levels(self, net_name):
        """[Rule] a wire of net ``net_name`` is drawn with, from all its rule asks for down to the least: the last has
        no width, spacing or cuts of its own. Just one where there is nothing to step down."""
        rule = self.rules.get((net_name or "").upper())
        apart = any(r.spacing for r in self.rules.values())         # its own, or that of a net it passes
        if rule is None and not apart and not (self.taper and self.width):
            return [Rule(self.width)]
        rule = rule or Rule()
        width = max(rule.width or 0.0, self.width or 0.0)
        mins = [layer.w_min for layer in self.layers]           # a thick top metal's leaves the others their steps
        least = max(w for w in mins if w <= 3 * min(mins)) * self.ly.dbu
        out = [Rule(width * part, rule.spacing, rule.vias) for part in TAPER if width * part > least * 1.1]
        if apart or rule.vias > 1:
            out.append(Rule(None, rule.spacing, rule.vias))
        return out + [Rule()]

    def _taper_cost(self, levels):
        """What a um of wire under the rule costs more: as much as its resistance says, up to ``TAPER_COST``."""
        least = min(layer.w_min for layer in self.layers) * self.ly.dbu
        return min(TAPER_COST, max(1.0, (levels[0].width or 0.0) / least - 1))

    def _nets_with_spacing(self, own, net_name):
        """[([Region per layer], um)]: the metal of the other nets that have a spacing of their own."""
        out = []
        for net, rule in self.rules.items():
            if not rule.spacing or net == (net_name or "").upper():
                continue
            pieces = {n.cluster_id: n for t in self._terms.get(net, ()) for n in [_net_or_none(self, t)] if n}
            metal = [self._own(list(pieces.values()), layer.name) for layer in self.layers]
            if any(not m.is_empty() for m in metal):
                out.append((metal, rule.spacing))
        return out

    def _free_levels(self, levels, wire, via, own, others, window):
        """(level of each wire node, level of each via node): the index in ``levels`` of the first that is free there.
        ``wire`` and ``via`` are the last level's nodes, set for it."""
        L = self.layers
        dbu = self.ly.dbu
        last = len(levels) - 1
        wires, vias = np.full(wire.shape, last, np.uint8), np.full(via.shape, last, np.uint8)
        kept, crowding = self.width, self._net_plates
        plates = self.own_plates
        reach = max(max(l_.s_wide for l_ in L), *(int(round((r.spacing or 0) / dbu)) for r in levels))
        for k in range(last - 1, -1, -1):
            rule = levels[k]
            self.set_width(rule.width, rule.vias)
            far = reach + max([max(v.pad) for v in self.vias] + [l_.w for l_ in L]) + self.p
            clip = db.Region(window.enlarged(far, far))
            w, v = np.zeros(wire.shape, bool), np.zeros(via.shape, bool)
            self._mark_others(w, v, own, others, window, clip)
            self._mark_spacing(w, v, [others], rule.spacing)
            for metal, um in self._spaced:
                self._mark_spacing(w, v, [metal], um)
            for z, mim, caps in self._net_plates if self._plates_off else ():
                self._off_plate(z, mim, caps, w, v)
            wires[~w & ~wire] = k
            vias[~v & ~via] = k
        self.set_width(kept)
        self._net_plates, self.own_plates = crowding, plates
        return wires, vias

    def _mark_spacing(self, wire, via, metals, um):
        """Keep wires and via pads ``um`` from ``metals`` ([[Region per layer]]), where that is more than the layer's
        spacing."""
        space = int(round((um or 0) / self.ly.dbu))
        for metal in metals if space else ():
            for z, layer in enumerate(self.layers):
                if space <= layer.s:
                    continue
                boxes = [(box, space) for box in self._boxes(metal[z])]
                self._mark_all(wire[z], boxes, layer.w // 2, False)
                if z < len(self.vias):
                    self._mark_all(via[z], boxes, self.vias[z].pad[0], False)
                if z > 0:
                    self._mark_all(via[z - 1], boxes, self.vias[z - 1].pad[1], False)

    def _legs(self, path, levels, wires, vias):
        """[(level, [(z, y, x)])]: ``path`` in stretches of one level, each from the last node of the one before. A
        stretch of wire shorter than it is wide, between narrower ones, is drawn as narrow as the wider of them."""
        steps = [[int(vias[min(a[0], b[0]), a[1], a[2]]) if a[0] != b[0] else int(max(wires[a], wires[b])),
                  a[0] != b[0]] for a, b in zip(path, path[1:])]
        if not steps:
            return [(int(wires[path[0]]), list(path))]
        runs = []                                   # [level, is a via, first step, last step]
        for k, (level, change) in enumerate(steps):
            if runs and not change and not runs[-1][1] and runs[-1][0] == level:
                runs[-1][3] = k
            else:
                runs.append([level, change, k, k])
        pitch = self.p * self.ly.dbu
        for level in range(len(levels)):            # the widest first: what it becomes may be too short as well
            for i, run in enumerate(runs):
                beside = [runs[j][0] for j in (i - 1, i + 1) if 0 <= j < len(runs)]
                if (run[0] == level and not run[1] and beside and min(beside) > level
                        and (run[3] - run[2] + 1) * pitch < (levels[level].width or 0)):
                    run[0] = min(beside)
        out = []
        for level, _, first, last in runs:
            if out and out[-1][0] == level:
                out[-1][1].extend(path[first + 1:last + 2])
            else:
                out.append((level, list(path[first:last + 2])))
        return out

    def _mim_obstacles(self, window, own, wire, via):
        """Keep the bottom-plate metal away from the capacitors of other nets, and cuts away from every capacitor."""
        L, V = self.layers, self.vias
        index = {layer.name: z for z, layer in enumerate(L)}
        self.own_plates = db.Region()
        self._net_plates = []          # (layer index, _Mim, capacitors) of the net's own, for ``_route``
        for mim in self.mims:
            reach = max([mim.space, *mim.cuts.values()]) + max([max(v.pad) for v in V] + [l_.w for l_ in L])
            caps = self._capacitors(mim).interacting(db.Region(window.enlarged(reach, reach)))
            if caps.is_empty():
                continue
            z = index.get(mim.metal)
            if z is not None:
                mine = caps.interacting(own[z])
                self.own_plates += mine
                if not mine.is_empty():
                    self._net_plates.append((z, mim, mine))
                self._off_plate(z, mim, caps.not_interacting(mine), wire, via)
            for k, v in enumerate(V):
                if v.cut in mim.cuts:
                    for bx in self._boxes(caps):
                        self._mark(via[k], bx, v.half + mim.cuts[v.cut])

    def _off_plate(self, z, mim, caps, wire, via):
        """Keep the wires and via pads of layer ``z`` away from the capacitors ``caps`` (Region)."""
        V = self.vias
        walls = list(self._plate_walls(mim, caps))
        self._mark_walls(wire[z], walls, self.layers[z].w // 2)
        if z < len(V):
            self._mark_walls(via[z], walls, V[z].pad[0])
        if z > 0:
            self._mark_walls(via[z - 1], walls, V[z - 1].pad[1])

    def mim_errors(self, shapes, metal=None):
        """[(rule text, DBox)]: pieces of ``shapes`` ({layer name: Region}) too close to a MIM capacitor: metal of its
        bottom plate's layer that is not joined to the plate (``metal``: that layer with the shapes in it, by layer
        name; default the layout's and the shapes), and cuts on or next to it."""
        dbu = self.ly.dbu
        out = []

        def close(pieces, caps, space, metric=db.Metrics.Euclidian):
            zone = pieces.bbox().enlarged(space, space)
            near = caps.interacting(db.Region(zone))
            hit = db.Region([(ep.first.bbox() + ep.second.bbox()).enlarged(1, 1) for ep in
                             pieces.separation_check(near, space, False, metric).each()])
            return hit + (pieces & near)

        for mim in self.mims:
            caps = self._capacitors(mim)
            if caps.is_empty():
                continue
            r = shapes.get(mim.metal)
            if r is not None and not r.is_empty():
                other = caps if metal is not None else caps.not_interacting(self.own_plates)
                if metal is not None:
                    whole = metal[mim.metal].dup()     # a Region interacting with itself comes out empty
                else:
                    near = db.Region(r.bbox().enlarged(mim.space, mim.space))
                    whole = (self._region(mim.metal).interacting(near) + r).merged()
                for piece in whole.interacting(r).each():
                    joined = db.Region(piece)
                    rest = other.not_interacting(joined)
                    for poly in close((r & joined).merged(), rest.sized(mim.grow),
                                      mim.space - mim.grow).merged().each():
                        out.append(("%s to a MIM capacitor < %g" % (mim.metal, mim.space * dbu),
                                    poly.bbox().to_dtype(dbu)))
                    if mim.plate_space:
                        # the drawn plate, new or old, to the metal beside it (Magic)
                        beside = whole.interacting(other) if joined.interacting(caps).is_empty() \
                            else whole.not_interacting(joined)
                        for poly in close((r & joined).merged(), beside, mim.plate_space,
                                          db.Metrics.Square).merged().each():
                            out.append(("%s to a MIM bottom plate < %g" % (mim.metal, mim.plate_space * dbu),
                                        poly.bbox().to_dtype(dbu)))
                        # KLayout's deck: the metal, joined or not, to the part of it within the virtual plate
                        plate = caps.interacting(joined).sized(mim.grow) & joined
                        new = r.sized(1)
                        for ep in joined.separation_check(plate, mim.plate_space, False, db.Metrics.Euclidian,
                                                          None, None, None, False).each():
                            if not (new & db.Region(ep.first.bbox().enlarged(1, 1))).is_empty():
                                out.append(("%s to its MIM bottom plate < %g" % (mim.metal, mim.plate_space * dbu),
                                            ep.bbox().to_dtype(dbu)))
            for cut, space in mim.cuts.items():
                r = shapes.get(cut)
                if r is not None and not r.is_empty():
                    for poly in close(r.merged(), caps, space, db.Metrics.Square).merged().each():
                        out.append(("%s to a MIM capacitor < %g" % (cut, space * dbu), poly.bbox().to_dtype(dbu)))
        return out

    def _route(self, na, nbs, window, net_name, budget=None):
        """The best Route in ``window``, drawn with the net's rules (``_levels``)."""
        levels = self._levels(net_name)
        if len(levels) == 1:
            return self._route_in(na, nbs, window, net_name, budget, levels)
        kept, steps = self.width, budget[0] if budget is not None else MAX_EXPAND
        self.set_width(None)
        try:
            best = self._route_in(na, nbs, window, net_name, budget, levels)
            if best.violations:                     # a clean thin wire is better than a wide one with an error
                try:
                    thin = self._route_in(na, nbs, window, net_name, [steps], levels[-1:])
                except NoRoute:
                    return best
                if len(thin.violations) < len(best.violations):
                    thin.narrow, thin.single = thin.length, thin.vias
                    best = thin
            return best
        finally:
            self.set_width(kept)

    def _route_in(self, na, nbs, window, net_name, budget, levels):
        L, V = self.layers, self.vias
        wire, via, start, goal, own, others = self._prepare([na], nbs, window)
        if self._onto is not None:
            goal[:] = False
            for z, layer in enumerate(L):
                there = self._onto.get(layer.name)
                if there is not None:
                    self._ends(goal[z], there & db.Region(window), layer.w // 2)
        self.own_plates = db.Region()
        if self._plates_off:
            for z, mim, caps in self._net_plates:
                self._off_plate(z, mim, caps, wire, via)
        best = None
        index = {l_.name: z for z, l_ in enumerate(L)}
        near = self._near_contacts(others, wire.shape) if self.crowding else None
        wires = vias = None
        if len(levels) > 1:
            self._spaced = self._nets_with_spacing(own, net_name)
            wires, vias = self._free_levels(levels, wire, via, own, others, window)
        for attempt in range(RETRIES + 1):
            start &= ~wire
            goal &= ~wire
            if not start.any() or not goal.any():
                if best is not None:
                    return best
                raise NoRoute("%s: no free metal to start or end on in the window" % (net_name or "net"))
            if budget is not None and budget[0] <= 0:
                if best is not None:
                    return best
                raise NoRoute(LIMIT_REACHED)
            try:
                if wires is None:
                    path = self._search(wire, via, start, goal, limit=budget[0] if budget is not None else MAX_EXPAND,
                                        _budget=budget, near=near)
                else:
                    path = self._search_levels(levels, wires, vias, wire, via, start, goal, budget, near)
            except NoRoute:
                if best is not None:
                    return best
                raise
            if wires is None:
                r = self._geometry(path, own, others, net_name, window)
            else:
                r = self._tapered(path, levels, wires, vias, own, others, net_name)
            if best is None or len(r.violations) < len(best.violations):
                best = r
            if not r.violations:
                break
            # what went wrong (a corner gap to the net's own metal the fill could not close): keep the wire
            # and the vias out of there and search again
            cut_index = {v.cut: k for k, v in enumerate(V)}
            if wires is not None:                       # the thin wire there first; not at all when that did not help
                for rule, where in r.violations:
                    self._thin_at(where.bbox().to_itype(self.ly.dbu), levels, wires, vias)
                if attempt == 0:
                    continue
            for rule, where in r.violations:
                box = where.bbox().to_itype(self.ly.dbu)
                if rule.split()[0] in cut_index:           # cuts too close: no via there
                    k = cut_index[rule.split()[0]]
                    self._mark(via[k], box, V[k].space + V[k].half)
                    continue
                z = index[rule.split()[0]]
                self._mark(wire[z], box, (L[z].s_wide if "wide metal" in rule else L[z].s) + L[z].w // 2)
                if z < len(V):
                    self._mark(via[z], box, L[z].s + V[z].pad[0])
                if z > 0:
                    self._mark(via[z - 1], box, L[z].s + V[z - 1].pad[1])
        return best

    def _search_levels(self, levels, wires, vias, wire, via, start, goal, budget, near):
        """A path that keeps to the nodes where the full rule fits, as far as ``_taper_cost`` makes that worth it; one
        that does not look for them when the search reaches its limit. The first search is not taken off the budget, so
        that a rule never costs a connection."""
        limit = budget[0] if budget is not None else MAX_EXPAND
        crowding = self.crowding
        self.crowding = max(crowding, self._taper_cost(levels))
        thin = wires > 0
        try:
            return self._search(wire, via, start, goal, limit=limit, near=thin if near is None else thin | near,
                                thin_vias=vias > 0)
        except NoRoute as e:
            if str(e) != LIMIT_REACHED:
                raise
        finally:
            self.crowding = crowding
        return self._search(wire, via, start, goal, limit=limit, _budget=budget, near=near)

    def _thin_at(self, box, levels, wires, vias):
        """Only the last level where a wire or via of a wider one would touch ``box``."""
        last = len(levels) - 1
        half = int(round((levels[0].width or 0) / self.ly.dbu)) // 2
        for z, layer in enumerate(self.layers):
            mask = np.zeros(wires.shape[1:], bool)
            self._mark(mask, box, max(half, layer.w) + layer.s)
            wires[z][mask] = last
            if z < len(self.vias):
                vias[z][mask] = last

    def _search(self, wire, via, start, goal, limit=MAX_EXPAND, _budget=None, near=None, thin_vias=None):
        if limit is None:
            limit = MAX_EXPAND
        nz, ny, nx = wire.shape
        # Exact integer costs (0.1 nm units) avoid float-addition drift so equal-f ties break reliably
        # toward larger g (closer to the goal) instead of expanding whole equal-f rectangles like BFS.
        scale = 10_000
        pu = self.p * self.ly.dbu
        cx = [max(1, round(l_.cost[0] * pu * scale)) for l_ in self.layers]
        cy = [max(1, round(l_.cost[1] * pu * scale)) for l_ in self.layers]
        via_cost = round(VIA_COST * scale)
        # Compact 1-byte-per-cell buffers instead of .ravel().tolist() (8x smaller, avoids multi-GB OOM).
        # 0: no wire here, 1: free, 2: free, but each step here costs ``crowd`` more
        crowd = round(self.crowding * pu * scale)
        free = np.ascontiguousarray(~wire * np.uint8(1) if near is None else ~wire * (np.uint8(1) + near),
                                    dtype=np.uint8).tobytes()
        # 0: a via fits here, 1: none, 2: one, but with fewer cuts than the net's rule
        novia = np.ascontiguousarray(via if thin_vias is None else np.where(via, np.uint8(1), thin_vias * np.uint8(2)),
                                     dtype=np.uint8).tobytes()
        isgoal = np.ascontiguousarray(goal, dtype=np.uint8).tobytes()
        gz, gy, gx = np.nonzero(goal)
        if not len(gx):
            raise NoRoute("no path")
        gz0, gz1 = int(gz.min()), int(gz.max())
        gx0, gx1, gy0, gy1 = int(gx.min()), int(gx.max()), int(gy.min()), int(gy.max())
        # Exact, admissible, consistent 3D heuristic: minimum over layer choices (zx, zy) of
        # dx * cx[zx] + dy * cy[zy] + via_cost * min_layer_tour(z -> {zx, zy} -> [gz0, gz1]).
        # Pruning dominated (a, b, v) triples leaves ~1-3 linear terms per layer and eliminates
        # the huge equal-f plateaus caused by layer-cost differences and via transitions.
        dz = [gz0 - z if z < gz0 else (z - gz1 if z > gz1 else 0) for z in range(nz)]
        xs, ys = np.arange(nx, dtype=np.int64), np.arange(ny, dtype=np.int64)
        dx = np.maximum(np.maximum(gx0 - xs, xs - gx1), 0)[None, :]
        dy = np.maximum(np.maximum(gy0 - ys, ys - gy1), 0)[:, None]
        ahead = np.empty((nz, ny, nx), np.int64)             # the estimate of every node
        for z in range(nz):
            raw = {(cx[zx], cy[zy], min(abs(z - zx) + abs(zx - zy) + dz[zy], abs(z - zy) + abs(zy - zx) + dz[zx]) * via_cost)
                   for zx in range(nz) for zy in range(nz)}
            terms = [t for t in raw if not any(
                o != t and o[0] <= t[0] and o[1] <= t[1] and o[2] <= t[2] for o in raw)]
            ahead[z] = np.minimum.reduce([dx * a + dy * b + v for a, b, v in terms])
        starts = [int(i) for i in np.flatnonzero(start)]
        maps = free, novia, isgoal
        costs = cx, cy, via_cost, crowd
        steps = [0]
        try:
            try:
                return self._expand(maps, costs, wire.shape, ahead, starts, min(limit, GUIDE_AFTER), steps)
            except NoRoute as e:
                if str(e) != LIMIT_REACHED or limit <= GUIDE_AFTER:
                    raise
            # a long one: look at the way round the obstacles first
            dist = guide.coarse(wire, via, goal, cx, cy, via_cost, near, crowd, thin_vias)
            if dist is not None:
                dist = guide.spread(dist, wire.shape)
                if not (dist[start] < guide.FAR).any():
                    raise NoRoute("no path")
                # blocks count whole: a way through them is up to a block too long in x and in y
                ahead = np.maximum(ahead, dist - (guide.BLOCK - 1) * (min(cx) + min(cy)))
            return self._expand(maps, costs, wire.shape, ahead, starts, limit - steps[0], steps)
        finally:
            if _budget is not None:
                _budget[0] = max(0, _budget[0] - steps[0])

    @staticmethod
    def _expand(maps, costs, shape, ahead, starts, limit, steps):
        """A* over the grid ``shape`` from the nodes ``starts``: the path [(z, y, x)]. ``maps``, ``costs``: as ``_search``
        makes them; ``ahead``: the estimate of every node. Adds what it expanded to ``steps[0]``; raises NoRoute after
        ``limit``."""
        free, novia, isgoal = maps
        cx, cy, via_cost, crowd = costs
        nz, ny, nx = shape
        plane = nx * ny
        ahead = memoryview(np.ascontiguousarray(ahead)).cast("B").cast("q")
        inf = 1 << 62
        heappush = heapq.heappush
        heappop = heapq.heappop
        g, came, heap = {}, {}, []
        for i in starts:
            g[i] = 0
            came[i] = -1
            heappush(heap, (ahead[i], 0, i))
        expanded = 0
        try:
            while heap:
                _, neg_gi, i = heappop(heap)
                gi = -neg_gi
                if gi > g.get(i, inf):
                    continue
                expanded += 1
                if expanded > limit:
                    raise NoRoute(LIMIT_REACHED)
                if isgoal[i]:
                    path = []
                    while i != -1:
                        z, r = divmod(i, plane)
                        path.append((z, r // nx, r % nx))
                        i = came[i]
                    return path[::-1]
                z, r = divmod(i, plane)
                y, x = divmod(r, nx)
                cxz = cx[z]
                cyz = cy[z]
                if x > 0:
                    j = i - 1
                    if free[j]:
                        gj = gi + cxz if free[j] == 1 else gi + cxz + crowd
                        if gj < g.get(j, inf):
                            g[j] = gj
                            came[j] = i
                            heappush(heap, (gj + ahead[j], -gj, j))
                if x < nx - 1:
                    j = i + 1
                    if free[j]:
                        gj = gi + cxz if free[j] == 1 else gi + cxz + crowd
                        if gj < g.get(j, inf):
                            g[j] = gj
                            came[j] = i
                            heappush(heap, (gj + ahead[j], -gj, j))
                if y > 0:
                    j = i - nx
                    if free[j]:
                        gj = gi + cyz if free[j] == 1 else gi + cyz + crowd
                        if gj < g.get(j, inf):
                            g[j] = gj
                            came[j] = i
                            heappush(heap, (gj + ahead[j], -gj, j))
                if y < ny - 1:
                    j = i + nx
                    if free[j]:
                        gj = gi + cyz if free[j] == 1 else gi + cyz + crowd
                        if gj < g.get(j, inf):
                            g[j] = gj
                            came[j] = i
                            heappush(heap, (gj + ahead[j], -gj, j))
                if z < nz - 1 and (cut := novia[z * plane + r]) != 1:
                    j = i + plane
                    if free[j]:
                        gj = gi + via_cost if not cut else gi + 2 * via_cost
                        if gj < g.get(j, inf):
                            g[j] = gj
                            came[j] = i
                            heappush(heap, (gj + ahead[j], -gj, j))
                if z > 0 and (cut := novia[(z - 1) * plane + r]) != 1:
                    j = i - plane
                    if free[j]:
                        gj = gi + via_cost if not cut else gi + 2 * via_cost
                        if gj < g.get(j, inf):
                            g[j] = gj
                            came[j] = i
                            heappush(heap, (gj + ahead[j], -gj, j))
            raise NoRoute("no path")
        finally:
            steps[0] += expanded

    def _geometry(self, path, own, others, net_name, window, corners=None):
        """The metal of ``path`` (nodes (z, y, x), neighbours or vias), cleaned up against ``own`` and checked.
        ``corners``: where it is drawn, if not on the nodes."""
        shapes, out = self._draw(corners or self.corners(path), net_name)
        self._clean(shapes, own, others)
        out.shapes = shapes
        out.violations = self._new_violations(shapes)
        return out

    def _tapered(self, path, levels, wires, vias, own, others, net_name):
        """The Route along ``path`` with each stretch at its level (``_legs``), cleaned up and checked."""
        kept, legs, placed = self.width, [], {}
        out = Route(net_name)
        for level, nodes in self._legs(path, levels, wires, vias):
            rule = levels[level]
            self.set_width(rule.width, rule.vias)
            shapes, leg = self._draw(self.corners(nodes), net_name, placed)
            for name in shapes:
                shapes[name].merge()
            legs.append((shapes, leg.width, leg.centreline))
            out.length += leg.length
            out.vias += leg.vias
            if level:
                out.narrow += leg.length
                out.single += leg.vias
        out.width = max((w for _, w, _ in legs if w), default=None)
        out.landings = tuple(db.DPoint(at[1], at[2]) * self.ly.dbu for at in (legs[0][2][0], legs[-1][2][-1]))
        out.centreline = [at for _, _, line in legs for at in line]
        self.set_width(out.width)                   # the clean-up keeps the spacing of the widest stretch
        for shapes, _, _ in legs:
            for name, region in shapes.items():
                out.shapes.setdefault(name, db.Region()).insert(region)
        for region in out.shapes.values():
            region.merge()
        drawn = {name: region.dup() for name, region in out.shapes.items()}
        self._clean(out.shapes, own, others)
        self.set_width(kept)
        for name, region in out.shapes.items():     # what the clean-up added goes with the stretch it touches
            for extra in (region - drawn[name]).merged().each():
                extra = db.Region(extra)
                touched = [shapes for shapes, _, _ in legs if name in shapes
                           and not shapes[name].interacting(extra).is_empty()]
                where = touched[0] if touched else next(shapes for shapes, _, _ in legs if name in shapes)
                where[name] = (where[name] + extra).merged()
        out.legs = legs
        out.violations = self._new_violations(out.shapes)
        return out

    def _draw(self, corners, net_name="", placed=None):
        """({layer name: Region}, Route without shapes) of a wire along ``corners`` ([(layer index, Point)]), as drawn:
        wires and vias, no clean-up. ``placed``: {cut: [Box]} of the legs drawn before."""
        L, V = self.layers, self.vias
        dbu = self.ly.dbu
        shapes = {}

        def add(name, box):
            shapes.setdefault(name, db.Region()).insert(box)

        out = Route(net_name, landings=tuple(at.to_dtype(dbu) for _, at in (corners[0], corners[-1])), width=self.width)
        out.centreline = self.centreline(corners)
        runs, changes = [[corners[0]]], []
        for q in corners[1:]:
            if q[0] == runs[-1][-1][0]:
                runs[-1].append(q)
            else:
                changes.append((runs[-1][-1], q))
                runs.append([q])
        for run in runs:
            z = run[0][0]
            hw = L[z].w // 2
            points = [at for _, at in run]
            stretches = list(zip(points, points[1:])) or [(points[0], points[0])]
            leans = [False] + [a.x != b.x and a.y != b.y for a, b in stretches] + [False]
            for k, (a, b) in enumerate(stretches):
                out.length += a.distance(b) * dbu
                if leans[k + 1]:              # at 45 degrees (RTE-20), with the wire's end square where the run ends
                    add(L[z].name, slant.strip(a, b, hw, slant.half(L[z].w, self.grid)))
                    for at in ([a] if k == 0 else []) + ([b] if k == len(stretches) - 1 else []):
                        add(L[z].name, db.Box(at, at).enlarged(hw, hw))
                    continue
                box = db.Box(a, b).enlarged(hw, hw)
                if a != b and (leans[k] or leans[k + 2]):        # it stops at a 45 degree bend, mitred by the strip
                    along = db.Vector(hw * ((b.x > a.x) - (b.x < a.x)), hw * ((b.y > a.y) - (b.y < a.y)))
                    box = db.Box(a if leans[k] else a - along, b if leans[k + 2] else b + along).enlarged(
                        abs(along.y), abs(along.x))
                add(L[z].name, box)
        placed = {} if placed is None else placed
        for q0, q1 in changes:                       # a via between the two layers
            lo = min(q0[0], q1[0])
            v = V[lo]
            c = q1[1]
            cuts = [db.Box(db.Point(c.x + ox, c.y + oy), db.Point(c.x + ox, c.y + oy)).enlarged(v.size // 2,
                                                                                                v.size // 2)
                    for ox in v.offsets() for oy in v.offsets()]
            # two arrays of one route close together (a wide wire's vias at neighbouring corners): the cuts of
            # this one that would crowd the other's are left out, as long as some stay
            kept = [b for b in cuts if not any(_closer(b, o, v.space) for o in placed.get(v.cut, ()))]
            for b in kept or cuts:
                add(v.cut, b)
            placed.setdefault(v.cut, []).extend(kept or cuts)
            add(L[lo].name, db.Box(c, c).enlarged(v.pad[0], v.pad[0]))
            add(L[lo + 1].name, db.Box(c, c).enlarged(v.pad[1], v.pad[1]))
            out.vias += 1
        return shapes, out

    def centreline(self, corners):
        """[(layer name, x, y)] of ``corners``: what ``Branch.insert`` records so the leg can be redrawn after a drag
        (RTE-10)."""
        return [(self.layers[z].name, at.x, at.y) for z, at in corners]

    def corners(self, path):
        """[(layer index, Point)] of a path's ends, bends and vias (both ends of each), in dbu."""
        out = []
        for k, q in enumerate(path):
            if 0 < k < len(path) - 1:
                a, b = path[k - 1], path[k + 1]
                if a[0] == q[0] == b[0] and (q[1] - a[1], q[2] - a[2]) == (b[1] - q[1], b[2] - q[2]):
                    continue                     # the middle of a straight run
            out.append((q[0], db.Point(self.x0 + q[2] * self.p, self.y0 + q[1] * self.p)))
        return out

    def _clean(self, shapes, own, others):
        """Notches, corner gaps, necks, gaps beside wide metal and small holes between the new metal (``shapes``,
        changed in place) and ``own``."""
        L = self.layers
        # notches: gaps under the spacing between the new metal and the net's own, filled
        for z, layer in enumerate(L):
            r = shapes.get(layer.name)
            if r is None:
                continue
            metric = db.Metrics.Square if layer.name in self.square_metals else db.Metrics.Euclidian
            r.merge()
            h, keep = layer.s // 2 + 1, others[z].sized(layer.s_wide)
            slants = slant.is_slanted(r) or slant.is_slanted(own[z])
            for _ in range(3 if slants else 1):         # what fills a gap beside a 45 degree edge can leave another
                before = r
                if slants:
                    r = self._fill_notches(layer, r, own[z], others[z], metric)
                u = (r + own[z]).merged()
                gaps = (u.sized(h).sized(-h) - u).interacting(r)
                if slants:                              # what the sizing leaves along 45 degree edges is no gap
                    gaps = db.Region([g for g in gaps.each() if g.is_rectilinear() and all(
                        v % self.grid == 0 for q in g.each_point_hull() for v in (q.x, q.y))])
                r = (r + gaps).merged()
                # corner to corner gaps under the spacing (which sizing leaves open): the box between the two
                # corners, where it keeps the spacing to every other net
                for ep in (r + own[z]).merged().space_check(layer.s, False, metric).each():
                    box = db.Region(self._on_grid(ep.bbox()))
                    if box.interacting(r).is_empty() or not (box & keep).is_empty():
                        continue
                    r = (r + box).merged()
                if (r ^ before).is_empty():
                    break
            # necks: where a wire end overhangs a corner of metal narrower than the wire, two inner corners
            # come closer than the width across metal; a box of the width between them closes the neck
            keep_s = layer.s_wide if layer.wide_wire else layer.s
            for _ in range(3):
                necks = (r + own[z]).merged().width_check(layer.w_min, False, db.Metrics.Euclidian)
                patch = db.Region()
                for ep in necks.each():
                    b = ep.bbox()
                    gx, gy = max(layer.w_min - b.width(), 0), max(layer.w_min - b.height(), 0)
                    g = self.grid                          # outwards onto the manufacturing grid
                    # about the middle of the neck, else to one side of it, away from metal of another net
                    for fx, fy in ((1, 1), (1, 0), (1, 2), (0, 1), (2, 1), (0, 0), (0, 2), (2, 0), (2, 2)):
                        x, y = gx * fx // 2, gy * fy // 2
                        cand = db.Region(db.Box((b.left - x) // g * g, (b.bottom - y) // g * g,
                                                -(-(b.right + gx - x) // g) * g, -(-(b.top + gy - y) // g) * g))
                        if cand.interacting(r).is_empty():
                            break
                        if ((cand & others[z]).is_empty()
                                and cand.separation_check(others[z], keep_s, False, metric).is_empty()):
                            patch += cand
                            break
                if patch.is_empty():
                    break
                r = (r + patch).merged()
            if slants:                        # the boxes may have made new ones
                r = self._fill_notches(layer, r, own[z], others[z], metric)
            # small holes, and gaps beside the net's own wide metal under its spacing
            for _ in range(3):
                metal = r + own[z] + self._region(layer.name)       # ``own`` is cut off at the window
                gaps = [db.Region(self._on_grid(ep.bbox())) for ep in self._near_wide(layer, metal, r)]
                gaps = [gap for gap in gaps if not gap.is_empty()]
                fill = [gap for gap in gaps + [db.Region(h) for h in self._small_holes(layer, metal, r)]
                        if (gap & keep).is_empty()]
                if not fill:
                    break
                before = r
                for gap in fill:
                    r = r + gap
                r = r.merged()
                if (r ^ before).is_empty():
                    break
            shapes[layer.name] = r

    def _near_wide(self, layer, metal, new):
        """[EdgePair]: where wide parts of the Region ``metal`` have other metal closer than their spacing, at
        the shapes ``new``. One net's metal counts too: the decks measure notches the same way. With the layer's
        ``near`` rule, also where the metal round a wide part is closer to itself (sky130A's met2.3a)."""
        if layer.s_wide <= layer.s or new.is_empty():
            return []
        reach = layer.s_wide + layer.wide           # so far out, a part that is wide near ``new`` still is
        near = (metal & db.Region(new.bbox().enlarged(reach, reach))).merged()
        broad = halo.wide_part(layer, near)
        if broad.is_empty():
            return []
        metric = db.Metrics.Square if layer.name in self.square_metals else db.Metrics.Euclidian
        edges = near.edges()
        wide = edges & broad.edges()
        pairs = list(wide.separation_check(edges - wide, layer.s_wide, False, metric).each())
        pairs += wide.space_check(layer.s_wide, False, metric).each()
        if layer.near:
            beside = (near & broad.sized(layer.s_wide)) - broad
            pairs += (edges & beside.edges()).space_check(layer.s_wide, False, metric).each()
        return [ep for ep in pairs if not new.interacting(db.Region(ep.bbox().enlarged(1, 1))).is_empty()]

    def _small_holes(self, layer, metal, new):
        """[Polygon]: the holes under the layer's minimum area in the Region ``metal``, beside ``new``."""
        if not layer.hole or new.is_empty():
            return []
        least = layer.hole / self.ly.dbu ** 2
        reach = int(least / layer.s) + layer.s      # no such hole is longer, or it would be narrower than a gap may be
        near = (metal & db.Region(new.bbox().enlarged(reach, reach))).merged()
        return [hole for hole in near.holes().interacting(new).each() if hole.area() < least - 0.5]

    def _on_grid(self, box):
        """``box`` with its edges moved outwards onto the manufacturing grid."""
        g = self.grid
        return db.Box(box.left // g * g, box.bottom // g * g, -(-box.right // g) * g, -(-box.top // g) * g)

    def _fill_notches(self, layer, r, own, others, metric):
        """The new metal ``r`` with the 45 degree notches filled that it leaves with ``own`` (``slant.notches``), where
        that keeps the spacing to every other net."""
        for _ in range(3):
            fill = [t for t in slant.notches((r + own).merged(), layer.s, self.grid)
                    if not (new := db.Region(t)).interacting(r).is_empty() and (new & others).is_empty()
                    and new.separation_check(others, layer.s, False, metric).is_empty()]
            if not fill:
                break
            r = (r + db.Region(fill)).merged()
        return r

    def _new_violations(self, shapes):
        """Width/space violations near the route that the route brings, the spacing beside wide metal and holes under
        the minimum area included, and route pieces under the minimum area."""
        dbu = self.ly.dbu
        out = []
        for z, layer in enumerate(self.layers):
            r = shapes.get(layer.name)
            if r is None:
                continue
            near = r.bbox().enlarged(layer.s_wide * 2, layer.s_wide * 2)
            before = (self._region(layer.name) & db.Region(near)).merged()
            after = (before + r).merged()
            slants = slant.is_slanted(r)
            metric = db.Metrics.Square if layer.name in self.square_metals else db.Metrics.Euclidian

            def errs(reg):
                found = {}
                for ep in reg.width_check(layer.w_min, False, db.Metrics.Euclidian).each():
                    found[str(ep)] = ("%s width < %g" % (layer.name, layer.w_min * dbu), ep.to_dtype(dbu))
                for ep in reg.space_check(layer.s, False, metric).each():
                    found[str(ep)] = ("%s space < %g" % (layer.name, layer.s * dbu), ep.to_dtype(dbu))
                for ep in slant.beside(reg, layer.s).each() if slants else ():
                    found[str(ep)] = ("%s space < %.3g at 45 degrees" % (
                        layer.name, layer.s * slant.PARALLEL * dbu), ep.to_dtype(dbu))
                return found

            old = errs(before)
            out.extend(v for k, v in sorted(errs(after).items()) if k not in old)
            there = self._region(layer.name)
            for find, text in ((self._near_wide, "space < %g beside wide metal" % (layer.s_wide * dbu)),
                               (self._small_holes, "hole < %g um2" % layer.hole)):
                found = find(layer, there + r, r)
                old = {str(mark) for mark in find(layer, there, r)} if found else ()
                out += [("%s %s" % (layer.name, text), mark.bbox().to_dtype(dbu)) for mark in found
                        if str(mark) not in old]
            if layer.area:
                for poly in after.interacting(r).each():
                    if poly.area() * dbu * dbu < layer.area - 1e-9:
                        out.append(("%s area < %g" % (layer.name, layer.area), poly.bbox().to_dtype(dbu)))
        for v in self.vias:                    # cut spacing: the route's cuts among themselves and to the others
            r = shapes.get(v.cut)
            if r is None:
                continue
            near = r.bbox().enlarged(v.space * 2, v.space * 2)
            before = self._region(v.cut) & db.Region(near)
            old = {str(ep) for ep in before.space_check(v.space).each()}
            for ep in (before + r).space_check(v.space).each():
                if str(ep) not in old:
                    out.append(("%s space < %g" % (v.cut, v.space * dbu), ep.to_dtype(dbu)))
        return out + self.mim_errors(shapes)


def route_opens(layout, top, sidecar, table, nets=None, max_cells=MAX_CELLS, limit=MAX_EXPAND, priority=None, only=None,
                quick=False, further=True, swapped=None, **kw):
    """Route the flight lines of ``sdl.check`` (of ``nets``, or all) one at a time, inserting each and checking
    again: by priority group (``priority`` [[net, ...], ...], else the link's ``route_priority``; nets in no
    group last), and within a group the shortest first.

    A flight line that failed may be closed in by wires drawn before it. The wires of this run on its net and on the
    nets around its ends are then taken out and routed again in up to ``RIP_ROUNDS`` other orders (its net first, then
    shuffled), away from the contacts of other nets where there is room. The first order that leaves fewer flight
    lines open is kept, else the wires go back as they were. A net of an earlier priority group is not taken out.
    Last, the flight lines whose search reached ``limit`` are searched ``RETRY_FACTOR`` times further, until
    ``RETRY_FAILURES`` of these searches have failed.

    ``only(net, a, b)`` says which flight lines (between the Terminals ``a`` and ``b``) to route; the others are left
    alone. ``quick`` tries each line once, without the second orders and the longer search; ``further=False`` leaves
    out only the longer search. ``swapped``: as in ``schematic.check.check``. ``width=`` (um) routes them all at that
    wire width (``Router``), ``rules=`` and ``taper=`` with the nets' own rules. Returns ([Route], [(net, reason)]),
    the reasons of the nets still open."""
    from klayout_tools.schematic import check
    from . import priority as prio
    order = prio.rank(prio.groups(sidecar) if priority is None else priority)
    router = router_of(layout, top, sidecar, table, swapped, **kw)
    router.joining = True
    limit = MAX_EXPAND if limit is None else limit

    def lines(res, some):
        """[(sort key, net, a, b, p, q, name of the line)] of the flight lines of nets ``some``."""
        return [((order(net), p.distance(q), net), net, a, b, p, q, (net, str(a.at), str(b.at)))
                for net, pairs in res.pairs.items() if some is None or net in some
                for (a, b), (p, q) in zip(pairs, res.opens[net]) if only is None or only(net, a, b)]

    def run(some, limit, key=lambda t: t[0], skip=(), most=None):
        """Route the flight lines of nets ``some`` that are not in ``skip``, in the order of ``key``, until ``most``
        have failed. Returns ([Route], {line: reason}, the last check)."""
        got, missed, known = [], {}, {}
        while True:
            res = check.check(layout, top, sidecar, table, swapped=swapped, extracted=(router.l2n, router.regions),
                              known=known)
            todo = [t for t in lines(res, some) if t[-1] not in missed and t[-1] not in skip]
            if not todo or (most is not None and len(missed) >= most):
                if not isinstance(router.l2n, Joined):
                    return got, missed, res
                router.extract()            # what the added wires really connect
                known = {}
                continue
            _, net, a, b, p, q, line = min(todo, key=key)
            try:
                got.append(router.route(a, b, net, insert=True, focus=(p, q), max_cells=max_cells, limit=limit))
            except NoRoute as e:
                missed[line] = str(e)

    def rip_up(net, a, b, done, res):
        """Route ``net`` and the nets around the ends ``a`` and ``b`` of its open flight line in other orders: (all
        routes, {line: reason}, the last check), or None with the wires as they were when none leaves fewer open."""
        near = db.Region([t.box.to_itype(layout.dbu) for t in (a, b)]).sized(router.reach())
        victims = {r.net for r in done if r.net != net and order(r.net) >= order(net) and
                   any(not reg.interacting(near).is_empty() for reg in r.shapes.values())}
        if not victims:
            return None
        victims.add(net)
        out = [r for r in done if r.net in victims]
        before = len(lines(res, victims))
        _take_out(layout, top, out)
        router.extract()
        router.crowding = RIP_CROWDING
        for k in range(RIP_ROUNDS):
            shuffled = random.Random(k)             # the same orders every time
            got, missed, now = run(victims, min(limit, RIP_EXPAND), most=before, key=lambda t: (
                order(t[1]), t[1] != net if k == 0 else shuffled.random(), t[0]))
            if len(lines(now, victims)) < before:
                router.crowding = 0
                return [r for r in done if r.net not in victims] + got, missed, now
            _take_out(layout, top, got)
            router.extract()
        router.crowding = 0
        for r in out:
            r.insert(layout, top, table)
        router.extract()
        return None

    done, failed, res = run(nets, limit)
    if quick:
        return done, [(line[0], why) for line, why in failed.items() if line[0] in res.pairs]
    tried, misses = set(), 0
    while misses < RIP_FAILURES:
        t = next((t for t in sorted(lines(res, nets), key=lambda t: t[0]) if t[-1] in failed and t[-1] not in tried),
                 None)
        if t is None:
            break
        tried.add(t[-1])
        got = rip_up(t[1], t[2], t[3], done, res)
        if got is None:
            misses += 1
            continue
        done, missed, res = got
        failed.update(missed)
        now = {t[-1] for t in lines(res, nets)}
        failed = {line: why for line, why in failed.items() if line in now}

    again = {line: why for line, why in failed.items() if why == LIMIT_REACHED and line[0] in res.pairs}
    if again and further:
        others = {line: why for line, why in failed.items() if line not in again}
        got, missed, res = run({line[0] for line in again}, limit * RETRY_FACTOR, skip=others, most=RETRY_FAILURES)
        done += got
        failed = {**others, **again, **missed}
    return done, [(line[0], why) for line, why in failed.items() if line[0] in res.pairs]


def router_of(layout, top, sidecar, table, swapped=None, **kw):
    """A Router of a linked cell (``kw`` as for ``Router``) that knows where the nets with a spacing of their own
    are."""
    router = Router(layout, top, table, **kw)
    if any(rule.spacing for rule in router.rules.values()):
        router.know(net_terminals(layout, top, sidecar, table, (router.l2n, router.regions), swapped))
    return router


def _take_out(layout, top, routes):
    """Delete the shapes of ``routes`` (inserted Routes) from ``top``."""
    branches = {r.branch for r in routes}
    for li in layout.layer_indexes() if branches else ():
        for shape in [s for s in top.shapes(li).each() if (tag := ownership(s)) is not None and tag[0] in branches]:
            shape.delete()


def net_terminals(layout, top, sidecar, table, extracted=None, swapped=None):
    """{net: [Terminal]}: every linked instance terminal, by its schematic net (``schematic.terminals.by_net``)."""
    from klayout_tools.schematic import terminals
    return terminals.by_net(layout, top, sidecar, table, extracted, swapped)


def _net_or_none(router, terminal):
    """The extracted net under ``terminal`` (a label), None beside any metal."""
    try:
        return router._net(terminal)
    except NoRoute:
        return None


def label_ports(router, terms, ports, layers=None):
    """A label (and pin) for each port net on its metal, so LVS sees the ports: on the highest of ``layers``
    (the router's metals) where the net has metal, at a point inside it. ``terms``: ``net_terminals``.
    A net that already has its label on metal at the top (a cell template's pin, an earlier run) keeps it and gets no
    second one: LVS joins pieces labelled alike, so a second label would hide that the net is open.
    Returns {net: layer name}, without the nets whose label is on metal the devices are not connected to."""
    from klayout_tools.schematic import check
    ly, top, T = router.ly, router.top, router.T
    have = {}
    for t in check.port_terminals(ly, top, ports, T):
        have.setdefault(t.name, []).append(t)
    names = [n for n in (layers or [l_.name for l_ in router.layers]) if n in T.label][::-1]
    out = {}
    for net in ports:
        if net not in terms:
            continue
        n = router._net(terms[net][0])
        labelled = [(t.layer, at) for t in have.get(net, ()) for at in [_net_or_none(router, t)] if at is not None]
        if labelled:
            joined = [layer for layer, at in labelled if at.cluster_id == n.cluster_id]
            if joined:
                out[net] = joined[0]
            continue
        for name in names:
            metal = router._own([n], name)
            if metal.is_empty():
                continue
            poly = max(metal.each(), key=lambda q: q.area())
            from klayout_tools.schematic.terminals import inside_point
            at = inside_point(poly, ly.dbu)
            top.shapes(ly.layer(*T.label[name])).insert(db.DText(net, at.x, at.y))
            if T.pin[name] != T.label[name]:
                top.shapes(ly.layer(*T.pin[name])).insert(poly)
            out[net] = name
            break
    return out


def _area_extensions(box, short, width, grid, *, narrow=False):
    """Grid-snapped rectangles along an edge, full width or sliding at the minimum width."""
    for vertical, positive in ((True, True), (True, False), (False, True), (False, False)):
        lo, hi = (box.left, box.right) if vertical else (box.bottom, box.top)
        if narrow:
            span = ceil(width / grid) * grid
            if span >= hi - lo:
                continue
            starts = sorted(range(-(-lo // grid) * grid, hi - span + 1, grid),
                            key=lambda at: abs(2 * at + span - lo - hi))
        else:
            span = max(hi - lo, width)
            starts = [(lo + hi - span) // 2]
        ext = ceil(short / span / grid) * grid
        bottom, top = (box.bottom, box.top) if vertical else (box.left, box.right)
        start, stop = (top - 1, top + ext) if positive else (bottom - ext, bottom + 1)
        for at in starts:
            cand = db.Box(at, start, at + span, stop) if vertical else db.Box(start, at, stop, at + span)
            yield db.Box(cand.left // grid * grid, cand.bottom // grid * grid,
                         -(-cand.right // grid) * grid, -(-cand.top // grid) * grid)


def fix_min_area(router, insert=True, near=None):
    """Metal pieces under their layer's minimum area grown to it, where they can be: the gate contact pad a route
    didn't land on (gf180mcuD's pfet_03v3 has one at each end), an unconnected via pad. Try the full edge first,
    then a minimum-width extension at different offsets for rectangular pads. ``near`` ({metal name: Region}
    in database units) limits it to the pieces touching that region on their layer, and leaves alone any piece
    with metal drawn in an instance (a device's pad). Returns ([(layer, DBox added)], [(layer, DBox of a piece
    left as it is)])."""
    ly, top, T = router.ly, router.top, router.T
    dbu, g = ly.dbu, router.grid
    fixed, left = [], []
    for layer in router.layers:
        if not layer.area:
            continue
        metal = router._region(layer.name).merged()
        if near is not None:
            seed = near.get(layer.name)
            if seed is None or seed.is_empty():
                continue
            li = ly.find_layer(*T.layer(layer.name))
            owned = db.Region()
            if li is not None:
                it = top.begin_shapes_rec(li)
                it.min_depth = 1
                owned = db.Region(it)
            candidates = metal.interacting(seed).not_interacting(owned)
        else:
            candidates = metal
        need_area = round(layer.area / (dbu * dbu), 6)
        cuts = [router._region(cut) for cut in {cut for lower, cut, upper in T.connect
                                               if layer.name in (lower, upper)}]
        for poly in list(candidates.each()):
            short = need_area - poly.area()
            if short <= 0:
                continue
            b = poly.bbox()
            pad = db.Region(poly)
            rest = metal - pad
            obstacles = rest.dup()
            for cut in cuts:
                obstacles += cut.not_interacting(pad)

            def errors(shape):
                """Spacing to other metal, width and notches of ``shape`` (edge pairs as text)."""
                found = {str(e) for e in rest.separation_check(shape, layer.s, False, db.Metrics.Euclidian).each()}
                found |= {str(e) for e in shape.width_check(layer.w_min, False, db.Metrics.Euclidian).each()}
                found |= {str(e) for e in shape.space_check(layer.s, False, db.Metrics.Euclidian).each()}
                if not router.no_capacitors():
                    found |= {str(e) for e in router.mim_errors({layer.name: shape},
                                                                {layer.name: (beside + shape).merged()})}
                return found

            if not router.no_capacitors():
                reach = max(m.space for m in router.mims) + ceil(need_area / layer.w_min)
                beside = rest.interacting(db.Region(b.enlarged(reach, reach)))
            before = errors(pad)
            done = None
            fits_wire = poly.is_box() and min(b.width(), b.height()) >= layer.w_min
            for narrow in (False, True) if fits_wire else (False,):
                for cand in _area_extensions(b, short, layer.w_min, g, narrow=narrow):
                    extension = db.Region(cand)
                    if not extension.interacting(obstacles).is_empty():
                        continue
                    grown = (pad + extension).merged()
                    if grown.count() == 1 and grown.area() >= need_area and not errors(grown) - before:
                        done = cand
                        break
                if done is not None:
                    break
            if done is None:
                left.append((layer.name, b.to_dtype(dbu)))
                continue
            fixed.append((layer.name, done.to_dtype(dbu)))
            metal = (metal + db.Region(done)).merged()
            if insert:
                top.shapes(ly.layer(*T.layer(layer.name))).insert(done)
    if insert and fixed:
        router.extract()
    return fixed, left
