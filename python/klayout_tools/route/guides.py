"""What a device dragged with Move Routed snaps to besides a shared strip (``snap``): the smallest spacing to what
stays, and edges and centres in line with other devices (roadmap RTE-19).

``Guides`` is made once, when devices are picked, for the part of the layout on the screen. For every spacing rule it
pairs the boxes of the moving shapes with those of the shapes that stay: a pair forbids a box of offsets, so where the
devices may go is a matter of intervals. ``snap`` looks them up for one mouse step, x and y each for itself, without
touching the layout.

The rules are those of the table: each layer to itself (wells and implants may also touch), n- and p-active to n-well,
metal to a MIM capacitor, and no instance onto another, as ``move.plan_move`` asks. Wires on the nets of the moving
devices are left out: they are drawn again after the move.
"""

from dataclasses import dataclass

import klayout.db as db
import numpy as np

from klayout_tools.core.units import um
from klayout_tools.schematic import abstract
from klayout_tools.schematic.abut import FILL
from klayout_tools.schematic.importer import instance_name
from klayout_tools.schematic.terminals import inside_point

# On the screen: a target pulls from PULL_PX away, holds until HOLD_PX, and gives way to one BETTER_PX nearer. A spacing
# pulls from at most half of itself outwards (from inside it, where the devices are too close, from PULL_PX as well),
# and at least from REACH um.
PULL_PX, HOLD_PX, BETTER_PX = 8, 12, 4
REACH = 0.1
NEIGHBOURS = 8          # the nearest devices are lined up with, not every one on the screen
OUTLINES = 300
STEP = 50               # dbu: how finely 45 degree edges are followed
FINE = 0.2              # um per pixel past which spacings are too small to see, and shapes too many to pair
EPS = 1e-6
SPACE, ALIGN = "space", "align"
EDGES = (("left edges", "centres", "right edges"), ("bottom edges", "centres", "top edges"))


@dataclass
class Hold:
    """What holds the devices on one axis (0: x, 1: y)."""
    axis: int
    kind: str           # SPACE or ALIGN
    at: int             # the offset on this axis, dbu
    away: float         # how far that is from the mouse, dbu
    text: str = ""
    line: object = None     # the gap (SPACE) or the common edge (ALIGN), a DEdge in um
    label: object = None    # where the text goes, a DPoint in um: on the gap, or at the moving device's end of the edge
    pair: int = -1          # the pair of boxes, or (moving box, staying box, edge)


class Guides:
    def __init__(self, layout, cell, table, movers, picked, window, fine=True):
        """``movers``: the instances that move; ``picked``: the one under the mouse; ``window``: what is on the screen,
        a dbu Box. ``fine``: with the spacings of the layers, not only instances and lines (see FINE)."""
        self.layout, self.cell, self.table = layout, cell, table
        self.dbu = layout.dbu
        self.step = max(1, round(table.grid / layout.dbu))
        self.movers = list(movers)
        self.window = window
        self.box = db.Box()
        for inst in self.movers:
            self.box += inst.bbox()
        self.others = [i for i in cell.each_touching_inst(window) if i not in self.movers]
        self.wires = self._own_wires() if fine else {}
        self._cache = {}
        self._pairs(self._rules() if fine else ())
        boxes = [picked.bbox()] + ([self.box] if self.box != picked.bbox() else [])
        self.moving = _array(boxes)
        self.around = [i for i in self.others if instance_name(i) and window.contains(i.bbox().center())
                       and not _holds(i.bbox(), self.box)]
        self.staying = _array([i.bbox() for i in self.around])

    # ------------------------------------------------------------------ the shapes
    def _own_wires(self):
        """{metal: Region}: the metal on the nets the moving devices touch."""
        l2n, regions = abstract.extract(self.layout, self.cell, self.table)
        nets = {}
        for name in self.table.conductors:
            if name in regions and name not in self.table.gate:
                for poly in self._flat(self.movers, name).merged().each():
                    net = l2n.probe_net(regions[name], inside_point(poly, self.dbu))
                    if net is not None:
                        nets[net.cluster_id] = net
        out = {}
        for name in self.table.conductors:
            if name in regions:
                own = db.Region()
                for net in nets.values():
                    own += l2n.shapes_of_net(net, regions[name], True)
                out[name] = own.merged()
        return out

    def _flat(self, instances, name):
        li = self.layout.find_layer(*self.table.layer(name))
        out = db.Region()
        if li is None:
            return out
        for inst in instances:
            shapes = db.Region(inst.cell.begin_shapes_rec(li))
            if not shapes.is_empty():
                for trans in inst.cell_inst.each_cplx_trans():
                    out += shapes.transformed(trans)
        return out

    def _drawn(self, name, moving):
        """The shapes of a layer that move, or those on the screen that stay."""
        key = (name, moving)
        if key not in self._cache:
            if moving:
                self._cache[key] = self._flat(self.movers, name).merged()
            else:
                li = self.layout.find_layer(*self.table.layer(name))
                top = db.Region(self.cell.shapes(li)) if li is not None else db.Region()
                if name in self.wires:
                    top = top.merged() - self.wires[name]
                self._cache[key] = ((self._flat(self.others, name) + top) & db.Region(self.window)).merged()
        return self._cache[key]

    def _active(self, implant, moving):
        """Active under ``implant`` ("n" or "p") outside the n-well."""
        generic = "tap" in self.table.layers
        layers = ("diff", "tap") if generic else (self.table.gate[0],)
        doping = {"n": "nsdm", "p": "psdm"} if generic else {"n": "nplus", "p": "pplus"}
        active = db.Region()
        for name in layers:
            active += self._drawn(name, moving)
        return (active & self._drawn(doping[implant], moving)) - self._drawn("nwell", moving)

    def _rules(self):
        """(name, um, may touch, moving Region, staying Region) for each rule there are shapes for."""
        t, cuts = self.table, {c for _, c, _ in self.table.connect}
        actives = [n for n in ("diff", "tap") if n in t.layers] or [t.gate[0]]
        for name in t.layers:
            if name in cuts or t.width_space(name)[1] is None:
                continue
            space = t.width_space(name)[1]
            if name == "nwell" and "nwell_s_diff" in t.rules:            # wells that may be on different nets
                yield from self._graded(name, "nwell_s_diff", "nwell_s_diff_mv", self._drawn(name, True),
                                        self._drawn(name, False), True)
                continue
            if name in actives:
                if name == actives[0]:              # one rule for diffusion and taps together
                    both = [sum((self._drawn(n, m) for n in actives), db.Region()).merged() for m in (True, False)]
                    yield from self._graded("active", "%s_s" % name, "diff_tap_s_mv", *both)
                continue
            yield name, space, name not in t.conductors, self._drawn(name, True), self._drawn(name, False)
        if "nwell" in t.layers:
            for implant, key in (("n", "ndiff_nwell_s"), ("p", "ptap_nwell_s")):
                for moving in (True, False):
                    sides = self._active(implant, moving), self._drawn("nwell", not moving)
                    yield from self._graded(implant + "-active to n-well", key, key + "_mv",
                                            *(sides if moving else reversed(sides)))
        for cap, (metal, rule, *_) in t.mim_keepout.items():
            name = metal + " to MIM capacitor"
            yield name, t.um(rule), False, self._drawn(cap, True), self._drawn(metal, False) - self._plates(cap, metal)
            yield name, t.um(rule), False, self._drawn(metal, True) - self._drawn(cap, True), self._drawn(cap, False)

    def _graded(self, name, key, thick, a, b, may_touch=False):
        """A rule between ``a`` (moving) and ``b``: the table's ``key``, or ``thick`` where either is a thick-oxide
        device's."""
        t = self.table
        mark = next((n for n in ("hvi", "dualgate") if n in t.layers), None)
        if mark is None or thick not in t.rules:
            yield name, t.um(key), may_touch, a, b
            return
        thick_a, thick_b = a.interacting(self._drawn(mark, True)), b.interacting(self._drawn(mark, False))
        yield name, t.um(key), may_touch, a - thick_a, b - thick_b
        yield name, t.um(thick), may_touch, thick_a, b
        yield name, t.um(thick), may_touch, a - thick_a, thick_b

    def _plates(self, cap, metal):
        return self._drawn(metal, False).interacting(self._drawn(cap, False))

    def _pairs(self, rules):
        """The arrays ``snap`` reads: one row for a pair of boxes that keep a distance. ``low`` / ``high``: the offsets
        (x, y) at which the moving box touches the staying one on either side."""
        self.names, moving, staying, space, touch, rule = [], [], [], [], [], []

        def add(name, s, may_touch, a, b):
            if a and b:
                self.names.append(name)
                a, b = _array(a), _array(b)
                n = len(a) * len(b)
                moving.append(np.repeat(a, len(b), axis=0))
                staying.append(np.tile(b, (len(a), 1)))
                space.append(np.full(n, s))
                touch.append(np.full(n, may_touch))
                rule.append(np.full(n, len(self.names) - 1))

        for name, s, may_touch, a, b in rules:
            s = round(s / self.dbu)
            # gaps too narrow for anything of the other side to be in: solid
            add(name, s, may_touch, *(_boxes(r.sized(s).sized(-s)) for r in (a, b)))
        # the devices may not get onto an instance they aren't on yet (``plan_move``)
        add("", 0, False, [self.box], [
            i.bbox() for i in self.others
            if (i.bbox() & self.box).area() == 0 and not i.cell.name.startswith(FILL)])
        none = np.zeros((0, 4))
        m, s = np.concatenate(moving or [none]), np.concatenate(staying or [none])
        low, high = s[:, :2] - m[:, 2:], s[:, 2:] - m[:, :2]
        keep = np.ones(len(m), bool)
        cells = tuple(self.table.stdcells)
        if cells and any(i.cell.name.startswith(cells) for i in self.movers):       # rails and wells of a row join
            keep = np.hypot(*np.maximum(np.maximum(low, -high), 0).T) >= np.concatenate(space or [np.zeros(0)]) - EPS
        self.m, self.s, self.low, self.high = m[keep], s[keep], low[keep], high[keep]
        self.space = np.concatenate(space or [np.zeros(0)])[keep]
        self.touch = np.concatenate(touch or [np.zeros(0, bool)])[keep]
        self.rule = np.concatenate(rule or [np.zeros(0, int)])[keep]

    def outline(self, pixel):
        """[DPolygon]: the shapes of the moving devices to show at the mouse, by layer without cuts and implants. What
        is closer than a few pixels is drawn as one, and layers are left out past OUTLINES polygons."""
        t = self.table
        names = [n for n in t.layers if n in ("nwell", "diff", "tap", *t.gate, *t.mim_keepout)]
        names += [n for n in t.conductors if n not in names]
        out = []
        for name in names:
            grow = round(2 * pixel)
            shapes = [p for p in self._drawn(name, True).sized(grow).sized(-grow).merged().each()
                      if max(p.bbox().width(), p.bbox().height()) >= 4 * pixel]
            if len(out) + len(shapes) <= OUTLINES:
                out += [p.to_dtype(self.dbu) for p in shapes]
        return out

    # ------------------------------------------------------------------ one mouse step
    def _forbidden(self, axis, at):
        """(low, high, pair): the open intervals of offsets on ``axis`` that a rule forbids while the other axis is at
        ``at``."""
        o = 1 - axis
        gap = np.maximum(self.low[:, o] - at, at - self.high[:, o])             # under 0: they face each other
        near = np.nonzero(np.where(self.space > 0, gap < self.space - EPS, gap < -EPS))[0]
        reach = np.sqrt(np.maximum(self.space[near] ** 2 - np.maximum(gap[near], 0) ** 2, 0))
        low, high = self.low[near, axis], self.high[near, axis]
        split = self.touch[near] & (gap[near] <= EPS)                           # touching and overlapping are fine
        whole = ~split
        return (np.concatenate([low[whole] - reach[whole], low[split] - reach[split], high[split]]),
                np.concatenate([high[whole] + reach[whole], low[split], high[split] + reach[split]]),
                np.concatenate([near[whole], near[split], near[split]]))

    @staticmethod
    def _free(at, low, high):
        return not np.any((low + EPS < at) & (at < high - EPS))

    def _spacing(self, axis, raw, at, pixel, held):
        low, high, pair = self._forbidden(axis, at)
        if not len(pair):
            return None
        inside = not self._free(raw, low, high)
        g = self.step
        ends = np.concatenate([np.floor(low / g + EPS), np.ceil(high / g - EPS)]) * g
        away = np.abs(ends - raw)
        limit = np.maximum(self.space[pair] / 2, REACH / self.dbu)
        limit = np.full(len(ends), np.inf) if inside else np.concatenate([limit, limit])
        found, best = {}, None
        near = np.nonzero((away <= HOLD_PX * pixel) & (away <= limit * HOLD_PX / PULL_PX))[0]
        for k in near[np.argsort(away[near], kind="stable")]:
            at = int(ends[k])
            if at in found or not self._free(at, low, high):
                continue
            hold = found[at] = Hold(axis, SPACE, at, float(away[k]), pair=int(pair[k % len(pair)]))
            if best is None and hold.away <= min(limit[k], PULL_PX * pixel):
                best = hold
        return _choose(found, best, held, pixel)

    def _alignment(self, axis, raw, at, pixel, held):
        """Edges and centres in line with another device's, the nearest device first among equals."""
        if not len(self.staying):
            return None
        o, g = 1 - axis, self.step
        m, s = self.moving, self.staying
        lines = [np.stack([b[:, axis], (b[:, axis] + b[:, axis + 2]) / 2, b[:, axis + 2]], axis=1) for b in (m, s)]
        ends = np.round((lines[1][None, :, :] - lines[0][:, None, :]) / g) * g          # moving box, staying box, edge
        away = np.abs(ends - raw)
        shift = {axis: raw, o: at}
        apart = np.hypot(*(np.maximum(np.maximum(s[None, :, k] - m[:, None, k + 2] - shift[k],
                                                 m[:, None, k] + shift[k] - s[None, :, k + 2]), 0) for k in (0, 1)))
        close = apart <= np.sort(apart, axis=1)[:, :NEIGHBOURS][:, -1:]
        apart = np.broadcast_to(apart[:, :, None], ends.shape)
        low, high, _ = self._forbidden(axis, at)
        found, best = {}, None
        near = np.argwhere((away <= HOLD_PX * pixel) & close[:, :, None])
        for k in sorted(map(tuple, near), key=lambda k: (away[k], apart[k], k[2] == 1)):
            if int(ends[k]) in found or not self._free(ends[k], low, high):
                continue
            hold = found[int(ends[k])] = Hold(axis, ALIGN, int(ends[k]), float(away[k]), pair=tuple(int(i) for i in k))
            if best is None and hold.away <= PULL_PX * pixel:
                best = hold
        return _choose(found, best, held, pixel)

    def snap(self, raw, pixel, held=()):
        """(offset, [Hold]) for the mouse at the offset ``raw`` (a Vector), a pixel of the screen being ``pixel`` dbu.
        ``held``: the Holds of the last step. A spacing goes before an alignment."""
        at, raws = [raw.x, raw.y], (raw.x, raw.y)
        last = {(h.kind, h.axis): h.at for h in held}
        holds = {}
        for _ in range(2):                          # the nearer spacing first, the other axis from there
            ways = [self._spacing(a, raws[a], at[1 - a], pixel, last.get((SPACE, a))) for a in (0, 1) if a not in holds]
            way = min((w for w in ways if w is not None), key=lambda w: w.away, default=None)
            if way is None:
                break
            holds[way.axis] = way
            at[way.axis] = way.at
        for axis in (0, 1):
            if axis not in holds:
                way = self._alignment(axis, raws[axis], at[1 - axis], pixel, last.get((ALIGN, axis)))
                if way is not None:
                    holds[axis] = way
                    at[axis] = way.at
        out = [self._told(h, at) for h in holds.values()]
        return db.Vector(*at), [h for h in out if h is not None]

    # ------------------------------------------------------------------ saying it
    def owner(self, box, layer):
        """What a staying box on ``layer`` belongs to, in words."""
        inside = [i for i in self.others if _holds(i.bbox(), box)]
        if not inside:
            return "the wiring" if layer.split(" ")[0] in self.table.conductors else "drawn shapes"
        inst = min(inside, key=lambda i: i.bbox().area())
        return instance_name(inst) or inst.cell.name

    def _told(self, hold, at):
        """``hold`` with its text and line for the devices at ``at``; None if what held it is out of the way by now."""
        if hold.kind == SPACE:
            a, b = self.m[hold.pair] + (at[0], at[1], at[0], at[1]), self.s[hold.pair]
            ends, far = [_nearest(a[k], a[k + 2], b[k], b[k + 2]) for k in (0, 1)], None
            gap = np.hypot(ends[0][1] - ends[0][0], ends[1][1] - ends[1][0])
            space, name = self.space[hold.pair], self.names[self.rule[hold.pair]]
            other = self.owner(db.Box(*(int(v) for v in b)), name)
            if gap > space + self.step:
                return None
            if gap < space - EPS or not space:
                hold.text = ("%s edge to edge with %s" % (name, other)).lstrip()
            elif " to " in name:
                hold.text = "%s %s (%s)" % (name, um(gap * self.dbu), other)
            else:
                hold.text = "%s space %s to %s" % (name, um(gap * self.dbu), other)
        else:
            i, j, edge = hold.pair
            a, b = self.moving[i] + (at[0], at[1], at[0], at[1]), self.staying[j]
            line = (b[hold.axis], (b[hold.axis] + b[hold.axis + 2]) / 2, b[hold.axis + 2])[edge]
            o = 1 - hold.axis
            along = (min(a[o], b[o]), max(a[o + 2], b[o + 2]))
            ends, far = [(line, line), along] if hold.axis == 0 else [along, (line, line)], a[o + 2] == along[1]
            hold.text = "%s in line with %s" % (EDGES[hold.axis][edge], instance_name(self.around[j]))
        p, q = (db.DPoint(ends[0][e] * self.dbu, ends[1][e] * self.dbu) for e in (0, 1))
        hold.line = db.DEdge(p, q)
        hold.label = p + (q - p) * 0.5 if far is None else q if far else p
        return hold


def _choose(found, best, held, pixel):
    """``best``, unless the target held so far is still in reach and not BETTER_PX further away."""
    keep = found.get(held)
    if keep is not None and (best is None or best.away + BETTER_PX * pixel > keep.away):
        return keep
    return best


def _nearest(a0, a1, b0, b1):
    if a1 <= b0:
        return a1, b0
    if b1 <= a0:
        return a0, b1
    middle = (max(a0, b0) + min(a1, b1)) / 2
    return middle, middle


def _holds(outer, inner):
    return outer.contains(inner.p1) and outer.contains(inner.p2)


def _boxes(region):
    """[Box] that cover ``region``; a 45 degree stretch in steps of STEP, not by the one box around it."""
    out = []
    for poly in region.merged().each():
        for piece in poly.decompose_trapezoids():
            b = piece.bbox()
            if piece.is_box():
                out.append(b)
                continue
            for y in range(b.bottom, b.top, STEP):
                out += [p.bbox() for p in (db.Region(piece) & db.Region(db.Box(b.left, y, b.right, y + STEP))).each()]
    return out


def _array(boxes):
    return np.array([(b.left, b.bottom, b.right, b.top) for b in boxes], float).reshape(-1, 4)
