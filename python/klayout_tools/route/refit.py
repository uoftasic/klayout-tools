"""Wires kept when a device's contacts change under them (roadmap RTE-4).

A linked device drawn again with other parameters (edited, updated from the schematic, folded) has its strips and gate
contacts elsewhere: old landings lie on another terminal, miss the metal or stand too close to it. ``refit`` repairs
the wiring of such devices and leaves the rest alone:

1. The cell without those devices tells which net each piece of wiring belongs to: its other terminals, its port
   labels, the guard rings it ties.
2. Pieces that still land well stay. The others are cut away over the device, on the layers it has metal on.
3. What the cuts opened, and the devices' terminals on nets that have wires, are routed again at the width the net
   had; dead ends go, and port labels left on no metal are placed again.

What can't be routed stays open and is reported: a flight line shows, a short would not. A device that now touches
another cell (a transistor grown into its guard ring) needs room, not wires: it is reported and its wiring left alone.

    from klayout_tools.route import refit
    names = refit.changed(layout, cell, sidecar, table)      # whose wires no longer fit
    rep = refit.refit(layout, cell, sidecar, table, names)
"""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from math import comb, hypot

import klayout.db as db

from klayout_tools.core import props
from klayout_tools.schematic import abut, check
from klayout_tools.schematic.importer import instance_name, instances_by_name
from klayout_tools.schematic.terminals import inside_point

from . import hier, slant, stubs
from .branches import Branch, adopt, ownership, width_of
from .maze import Router, _take_out, fix_min_area, label_ports, net_terminals, route_opens

REACH = 5.0         # um around a device where wires that lead nowhere are looked for, and wires in the way taken out


@dataclass
class Report:
    devices: list = field(default_factory=list)     # the devices looked at
    cut: int = 0                                    # wire shapes cut away or shortened
    routes: list = field(default_factory=list)      # the new Routes
    stubs: int = 0                                  # dead-end shapes removed
    failed: list = field(default_factory=list)      # [(net, why)]: still open
    manual: list = field(default_factory=list)      # [(device, what is wrong)]: left to repair by hand


def describe(rep):
    """One line for the status bar."""
    if not rep.devices:
        return "every wire still fits its device"
    parts = ["%s: %d wires cut, %d routed" % (", ".join(rep.devices), rep.cut, len(rep.routes))
             if rep.cut or rep.routes else "%s: nothing to change" % ", ".join(rep.devices)]
    parts += ["%s: %s" % (name, why) for name, why in rep.manual[:3]]
    if rep.failed:
        parts.append("not routed: " + ", ".join("%s (%s)" % f for f in rep.failed[:3]))
    bad = [r for r in rep.routes if r.violations]
    if bad:
        parts.append("%d with DRC issues (%s)" % (len(bad), bad[0].violations[0][0]))
    return "; ".join(parts)


def _copy(layout, cell):
    # not layout.dup(): the copy would keep the view's undo manager
    work = db.Layout()
    work.assign(layout)
    return work, work.cell(cell.cell_index())


class _Wiring:
    """The cell's connectivity without the devices ``names``: which net each piece of metal is on. ``swapped``: the
    devices wired with source and drain swapped, which only the whole wiring tells."""

    def __init__(self, layout, cell, sidecar, table, names, swapped):
        self.dbu = layout.dbu
        work, top = _copy(layout, cell)
        for name, inst in instances_by_name(top).items():
            if name in names:
                inst.delete()
        rest = dict(sidecar, instances={n: s for n, s in sidecar["instances"].items() if n not in names})
        self.layout, self.top, self.table = work, top, table
        self.l2n, self.regions = check.extract(work, top, table)
        self.nets = defaultdict(set)                # cluster id -> the schematic nets on it
        self.at = {}                                # terminal -> cluster id
        terms = net_terminals(work, top, rest, table, swapped=swapped)
        for port in check.port_terminals(work, top, set(sidecar.get("ports", ())), table):
            terms.setdefault(port.name, []).append(port)
        for net, items in terms.items():
            for term in items:
                cluster = self.cluster(term.layer, term.at)
                if cluster is not None:
                    self.nets[cluster].add(net)
                    self.at[_key(term)] = cluster
        self.rings = {c for t in stubs.anchors(work, top, rest, table)
                      if (c := self.cluster(t.layer, t.at)) is not None}

    def cluster(self, layer, at):
        region = self.regions.get(layer)
        net = self.l2n.probe_net(region, at) if region is not None else None
        return net.cluster_id if net is not None else None

    def of(self, layer, shape):
        return self.cluster(layer, inside_point(shape.polygon, self.dbu))

    def metal(self, cluster, layer):
        """Everything on ``cluster`` on ``layer``: wires, guard rings, the other devices' metal."""
        net = self.l2n.netlist().top_circuit().net_by_cluster_id(cluster)
        return self.l2n.shapes_of_net(net, self.regions[layer], True) if net is not None else db.Region()

    def placed(self, layer, box):
        """The metal of the other cells placed in the layout (no wires) around ``box``."""
        li = self.layout.find_layer(*self.table.layer(layer))
        if li is None:
            return db.Region()
        it = self.top.begin_shapes_rec_touching(li, box)
        it.min_depth = 1
        return db.Region(it).merged()

    def net(self, cluster):
        """The one net on ``cluster``, or None (no terminal, or a short that has nothing to do with the devices)."""
        nets = self.nets.get(cluster, ())
        return next(iter(nets)) if len(nets) == 1 else None


def _swapped(layout, cell, sidecar, table):
    """The devices wired with source and drain swapped, and wired completely: no flight line ends at either. The old
    wires of a device that got more fingers can land on its strips as if it were swapped, and leave the others open."""
    names = abut.by_wiring(layout, cell, sidecar, table)
    if not names:
        return names
    pairs = check.check(layout, cell, sidecar, table, swapped=names).pairs.values()
    return names - {t.instance for some in pairs for pair in some for t in pair if t.name in ("D", "S")}


def _key(term):
    return term.instance, term.name, term.layer, round(term.at.x, 4), round(term.at.y, 4)


class _Metal:
    """The metal and cuts of the devices ``names`` as they are now, by layer and net."""

    def __init__(self, layout, cell, sidecar, table, names, swapped):
        work, top = _copy(layout, cell)
        for li in work.layer_indexes():
            top.shapes(li).clear()
        for inst in [i for i in top.each_inst() if instance_name(i) not in names]:
            inst.delete()
        l2n, regions = check.extract(work, top, table)
        layers, cuts = hier.stack(table)
        self.all = {n: regions[n].merged() for n in layers if n in regions and not regions[n].is_empty()}
        self.metals = [n for n in self.all if n not in cuts]
        # a cut above or below the devices' metal lands on it
        self.cuts = {c: pair for c, pair in cuts.items() if set(pair) & set(self.metals)}
        self.own = {}                               # net -> {layer: Region}
        self.parts = {}                             # connected piece -> ({layer: Region}, {(device, net)} on it)
        rest = dict(sidecar, instances={n: s for n, s in sidecar["instances"].items() if n in names})
        for net, items in net_terminals(work, top, rest, table, swapped=swapped).items():
            for term in items:
                hit = l2n.probe_net(regions[term.layer], term.at) if term.layer in regions else None
                if hit is None:
                    continue
                if hit.cluster_id not in self.parts:
                    shapes = {n: l2n.shapes_of_net(hit, regions[n], True) for n in self.all}
                    self.parts[hit.cluster_id] = (shapes, set())
                self.parts[hit.cluster_id][1].add((term.instance, net))
        for shapes, on in self.parts.values():
            for net in {net for _, net in on}:
                own = self.own.setdefault(net, {n: db.Region() for n in self.all})
                for name, region in shapes.items():
                    own[name] += region
        for own in self.own.values():
            for region in own.values():
                region.merge()

    def touched(self, wires):
        """The pieces of the devices' metal that the wire shapes ``wires`` ({layer: Region}) are on."""
        return {part for part, (shapes, _) in self.parts.items() for layer, region in wires.items()
                if any(n in shapes and not region.interacting(shapes[n]).is_empty()
                       for n in self.cuts.get(layer, (layer,)))}

    def on(self, net, layer):
        return self.own.get(net, {}).get(layer, db.Region())

    def off(self, net, layer):
        """The devices' metal on ``layer`` that is not on ``net``."""
        return self.all.get(layer, db.Region()) - self.on(net, layer)


def _space(table, layer, dbu):
    try:
        return int(round((table.width_space(layer)[1] or 0.0) / dbu))
    except (KeyError, TypeError, ValueError):
        return 0


def _misfit(table, dbu, metal, wires, net, whole, beside, window):
    """What is wrong with the wire shapes ``wires`` ({layer: Region}) of ``net`` over the devices' ``metal`` within
    ``window`` (a Region), or None when they land as they should. ``whole(layer)``: everything their piece of wiring
    has on a layer; ``beside`` ({layer: Region}): the other wires of the net near the devices."""
    def here(edge_pairs):
        return not edge_pairs.polygons(1).interacting(window).is_empty()

    for layer, region in wires.items():
        own, other = metal.on(net, layer).interacting(window), metal.off(net, layer).interacting(window)
        space = _space(table, layer, dbu)
        if layer in metal.cuts:
            for side in metal.cuts[layer]:
                if not region.interacting(metal.off(net, side).interacting(window)).is_empty():
                    return "a %s lands on another net" % layer
                if side in metal.metals and not (region - metal.on(net, side) - whole(side)).is_empty():
                    return "a %s misses its %s" % (layer, side)
            cuts = metal.all.get(layer, db.Region()).interacting(window)
            apart = region.not_inside(cuts)                 # one exactly on a cut of the device is that cut
            if not apart.interacting(cuts).is_empty() or space and apart.separation_check(cuts, space).count():
                return "a %s is too close to the device's" % layer
            continue
        if not region.interacting(other).is_empty():
            return "%s touches another net" % layer
        if not space:
            continue
        if here(region.separation_check(other, space, False, db.Metrics.Euclidian)):
            return "%s is too close to another net" % layer
        there = whole(layer).interacting(window)            # with the metal of the other cells on the same piece
        both = (region + there + own + beside.get(layer, db.Region())).merged()
        alone = {str(e) for r in ((region + there).merged(), own)
                 for e in r.space_check(space, False, db.Metrics.Euclidian).each()}
        gaps = both.space_check(space, False, db.Metrics.Euclidian)
        if here(db.EdgePairs([e for e in gaps.each() if str(e) not in alone])):
            return "%s leaves a gap beside the device's" % layer
    return None


def _near(layout, cell, layers, box):
    """[(layer name, layer index, shape)] of the router's shapes in ``cell`` on ``layers`` that touch ``box``."""
    return [(name, li, shape) for name, li in layers.items() for shape in cell.shapes(li).each_touching(box)
            if ownership(shape) is not None]


def _pieces(layout, cell, table, wiring, metal, boxes):
    """{cluster id: {layer: Region}} of the router's wires near the devices (``boxes``: {name: Box}) on the layers
    they have metal on, and the cuts that land on it."""
    layers = {n: li for n in [*metal.metals, *metal.cuts] if (li := layout.find_layer(*table.layer(n))) is not None}
    found, seen = defaultdict(dict), set()
    for box in boxes.values():
        for name, li, shape in _near(layout, cell, layers, box):
            key = (li, shape.property(props.ROUTE_BRANCH))
            if key in seen:
                continue
            seen.add(key)
            cluster = wiring.of(name, shape)
            region = found[cluster].setdefault(name, db.Region())
            region.insert(shape.polygon)
    return found


def _collision(layout, cell, table, wiring, name, metal):
    """What of another cell the device ``name`` (whose metal is ``metal``) now touches or crowds, as text, or None."""
    box = instances_by_name(cell)[name].bbox()
    # metal on no net that the device's metal ends at, as the rails of a tap cell next to a standard cell: on its net
    ends_at = defaultdict(set)
    for layer in metal.metals:
        for polygon in wiring.placed(layer, box.enlarged(1, 1)).each():
            cluster, piece = wiring.cluster(layer, inside_point(polygon, layout.dbu)), db.Region(polygon)
            for net, own in metal.own.items() if not wiring.nets.get(cluster) else ():
                mine = own.get(layer, db.Region())
                if not piece.interacting(mine).is_empty() and (piece & mine).is_empty():
                    ends_at[cluster].add(net)
    for layer in metal.metals:
        space = _space(table, layer, layout.dbu)
        placed = wiring.placed(layer, box.enlarged(space, space))
        for net, own in metal.own.items() if not placed.is_empty() else ():
            others, same = db.Region(), db.Region()         # on the same net they may touch: an abutted device's strip
            for polygon in placed.each():
                cluster = wiring.cluster(layer, inside_point(polygon, layout.dbu))
                if net not in wiring.nets.get(cluster, ()) and ends_at.get(cluster) != {net}:
                    others.insert(polygon)
                else:
                    same.insert(polygon)
            mine = own.get(layer, db.Region())
            near = others.interacting(mine)
            if near.is_empty() and space:
                errors = mine.separation_check(others, space, False, db.Metrics.Euclidian)
                near = others.interacting(errors.polygons(1))
            if near.is_empty() and space and not same.is_empty():
                def gaps(region):
                    return {str(e) for e in region.space_check(space, False, db.Metrics.Euclidian).each()}
                whole = (mine + same).merged()
                known = gaps(mine.merged()) | gaps(same.merged())
                left = db.EdgePairs([e for e in whole.space_check(space, False, db.Metrics.Euclidian).each()
                                     if str(e) not in known])
                near = same.interacting(left.polygons(1))
            if not near.is_empty():
                at = (near.sized(1) & mine.sized(space)).bbox()
                cell_at = next((i for i in cell.each_touching_inst(at) if instance_name(i) != name), None)
                what = (instance_name(cell_at) or cell_at.cell.name) if cell_at is not None else "another cell"
                return "its %s on %s is too close to %s: make room, then reconnect it" % (layer, net, what)
    return None


def _boxes(layout, cell, table, metal, names):
    """{device: Box} the wires of which are looked at: the device, and the widest spacing of its metals around it."""
    reach = max([_space(table, n, layout.dbu) for n in metal.metals] or [0])
    return {n: i.bbox().enlarged(reach, reach) for n, i in instances_by_name(cell).items() if n in names}


def _faults(layout, cell, table, wiring, metal, boxes, nets=None):
    """({cluster id: why} of the pieces of wiring near the devices that no longer fit them, {cluster id: net or None} of
    those near them). ``nets``: {cluster id: net} known otherwise than from ``wiring``."""
    bad, near, net_of = {}, _pieces(layout, cell, table, wiring, metal, boxes), {}
    window = db.Region(list(boxes.values()))
    for cluster, wires in near.items():
        net_of[cluster] = nets.get(cluster) if nets is not None else wiring.net(cluster)
        if net_of[cluster] is None and not wiring.nets.get(cluster) and cluster not in wiring.rings:
            # only the devices themselves are on it: a strap between two strips of one net may still fit
            under = {net for part in metal.touched(wires) for _, net in metal.parts[part][1]}
            net_of[cluster] = next(iter(under)) if len(under) == 1 else None
            if not under:
                bad[cluster] = "a wire leads nowhere"
    for cluster, wires in near.items():
        net, beside = net_of[cluster], defaultdict(db.Region)
        for other, more in near.items() if net is not None else ():
            if other != cluster and net_of[other] == net:
                for layer, region in more.items():
                    beside[layer] += region
        why = _misfit(table, layout.dbu, metal, wires, net, lambda layer, c=cluster: wiring.metal(c, layer), beside,
                      window)
        if why:
            bad[cluster] = why
    return bad, net_of


def _cut(layout, cell, table, wiring, metal, boxes, bad):
    """Take the wires of the clusters ``bad`` away over the devices, and whole where nothing else is on them.
    Returns (number of shapes cut, [Box])."""
    names, _ = hier.stack(table)
    layers = {n: li for n in names if (li := layout.find_layer(*table.layer(n))) is not None}
    over = {n: li for n, li in layers.items() if n in metal.metals or n in metal.cuts}
    _, cuts = hier.stack(table)
    region = db.Region([b for b in boxes.values()])
    held = hier.holds(hier.above(layout, cell, table), layout, table)
    loose = {c for c in bad if not wiring.nets.get(c) and c not in wiring.rings}
    todo = []
    for name, li in layers.items():
        for shape in cell.shapes(li).each():
            if ownership(shape) is None or (li in held and
                                            not held[li].interacting(db.Region(shape.polygon)).is_empty()):
                continue
            here = name in over and not db.Region(shape.polygon).interacting(region).is_empty()
            if not here and not loose:
                continue
            cluster = wiring.of(name, shape)
            if cluster in loose or (here and cluster in bad):
                todo.append((name, li, shape, cluster in loose or name in cuts))
    gone, where = 0, []
    for name, li, shape, whole in todo:
        polygon, kept = db.Region(shape.polygon), dict(shape.properties() or {})
        shape.delete()
        gone += 1
        where.append(polygon.bbox())
        _pieces_back(layout, cell, table, li, db.Region() if whole else polygon - region, kept)
    return gone, where


def _clear(layout, cell, table, nets, region):
    """Take the router's wires of some nets out of ``region``, but for those wiring in a cell above lands on: metal is
    cut at its edge, a via that touches it goes. ``nets(layer name, shape)`` says whether a shape is on them. Returns
    ([(layer index, PolygonWithProperties)] taken, [the shapes left of them])."""
    names, cuts = hier.stack(table)
    held, taken, left = hier.holds(hier.above(layout, cell, table), layout, table), [], []
    todo = []
    for name in names:
        li = layout.find_layer(*table.layer(name))
        for shape in cell.shapes(li).each_touching(region.bbox()) if li is not None else ():
            polygon = db.Region(shape.polygon) if ownership(shape) is not None else None
            if polygon is None or polygon.interacting(region).is_empty() or not nets(name, shape) or (
                    li in held and not held[li].interacting(polygon).is_empty()):
                continue
            todo.append((name, li, shape))
    for name, li, shape in todo:
        kept = dict(shape.properties() or {})
        taken.append((li, db.PolygonWithProperties(shape.polygon, kept)))
        rest = db.Region() if name in cuts else db.Region(shape.polygon) - region
        shape.delete()
        left += _pieces_back(layout, cell, table, li, rest, kept)
    return taken, left


def _pieces_back(layout, cell, table, li, rest, kept):
    """Insert what is left of a deleted wire shape with the properties ``kept``: one tag per shape, so the pieces after
    the first get the next free members of its branch; its centreline no longer holds. Returns them."""
    now = {key: v for key, v in kept.items() if key != props.ROUTE_PATH}
    if slant.is_slanted(rest):                          # no 45 degree tips where it was cut (RTE-20)
        info = layout.get_info(li)
        width, space = (round(v / layout.dbu) for v in table.width_space(
            table.layer_name((info.layer, info.datatype)))[:2])
        needed = slant.pads(layout, cell, table, rest.bbox(), lambda _, s: (db.Region(s.polygon) - rest).is_empty())
        rest = slant.cut(rest, db.Region(), needed.get(li, db.Region()), width, space,
                         max(round(table.grid / layout.dbu), 1))
    out = []
    for piece in rest.each():
        if out:
            (order, uid), _ = props.route_branch(kept[props.ROUTE_BRANCH])
            branch = Branch.resume(layout, cell, table, (order, uid))
            now[props.ROUTE_BRANCH] = props.route_tag(order, uid, branch.member)
        out.append(cell.shapes(li).insert(db.PolygonWithProperties(piece, now)))
    return out


def _labels(layout, cell, table, ports):
    """[(metal name, text shape, [its pin shapes], a Region at its point)] of the port labels drawn in ``cell``."""
    out = []
    for metal, ld in table.label.items():
        li, pin = layout.find_layer(*ld), table.pin.get(metal)
        li_pin = layout.find_layer(*pin) if pin and tuple(pin) != tuple(ld) else None
        for shape in cell.shapes(li).each() if li is not None else ():
            if not shape.is_text() or shape.text.string not in ports:
                continue
            at = shape.text.trans.disp
            dot = db.Box(at.x - 1, at.y - 1, at.x + 1, at.y + 1)
            pins = [p for p in cell.shapes(li_pin).each_touching(dot) if not p.is_text()] if li_pin is not None else []
            out.append((metal, shape, pins, db.Region(dot)))
    return out


def _stray(layout, cell, table, metal, ports):
    """Delete the labels of ``ports`` that rest on no metal any more, or on the devices' metal of another net (Label
    ports puts one on a device's own gate pad when the net has no wire). Returns their names."""
    names = set()
    for layer, text, pins, dot in _labels(layout, cell, table, ports):
        li = layout.find_layer(*table.layer(layer))
        if li is None:
            continue
        under = db.Region(cell.begin_shapes_rec_touching(li, dot.bbox()))
        wire = db.Region(cell.shapes(li)).interacting(dot)
        if under.interacting(dot).is_empty() or \
                (wire.is_empty() and not metal.off(text.text.string, layer).interacting(dot).is_empty()):
            names.add(text.text.string)
            for shape in [text] + pins:
                shape.delete()
    return names


def refit(layout, cell, sidecar, table, names, width=None, rules=None):
    """Repair the wiring of the devices ``names`` after they were drawn again (the caller wraps it in an undo step).
    ``width``: the wire width (um) for nets that had none of their own;
    ``rules``: the nets' rules (``rules.Rule``). Returns a Report."""
    have = instances_by_name(cell)
    names = {n for n in names if n in have and n in sidecar["instances"]}
    rep = Report(devices=sorted(names))
    if not names:
        return rep
    adopt(layout, cell, table)
    swapped = _swapped(layout, cell, sidecar, table)        # kept while wires are cut and drawn again
    for name in sorted(names):
        why = _collision(layout, cell, table, _Wiring(layout, cell, sidecar, table, {name}, swapped), name,
                         _Metal(layout, cell, sidecar, table, {name}, swapped))
        if why:
            rep.manual.append((name, why))
    names -= {name for name, _ in rep.manual}
    if not names:
        return rep
    metal = _Metal(layout, cell, sidecar, table, names, swapped)
    wiring = _Wiring(layout, cell, sidecar, table, names, swapped)
    boxes = _boxes(layout, cell, table, metal, names)
    bad, near = _faults(layout, cell, table, wiring, metal, boxes)
    widths, wired, loose = _net_widths(layout, cell, table, wiring)
    layers = check.routing_layers(sidecar, table, layout)
    # wires only between the devices: those that stay tell their net, those that go (or that a moved device left
    # behind) could have been any
    strapped = {net for c, net in near.items() if c not in bad and not wiring.nets.get(c)}
    unknown = any(not wiring.nets.get(c) for c in bad) or bool(loose - set(near))
    rep.cut, where = _cut(layout, cell, table, wiring, metal, boxes, bad)
    touched = set(metal.own) | {wiring.net(c) for c in bad}
    ports = _stray(layout, cell, table, metal, touched & set(sidecar.get("ports", ())))

    def ours(net, a, b):
        """Whether a flight line is one to route: opened by the cuts, or a device's terminal on a net with wires. A port
        label on nothing but a device's metal is an end of that device."""
        ends = [(t.instance in names or t.instance is None and _key(t) not in wiring.at, wiring.at.get(_key(t)))
                for t in (a, b)]
        inside = [device for device, _ in ends]
        if all(inside):
            return net in wired or net in strapped or unknown
        if any(inside):
            return next(c for device, c in ends if not device) in wired[net] if net in wired else False
        (_, one), (_, two) = ends
        return one is not None and (one == two or {one, two} <= set(near))

    def route(nets, quick=True, further=False):
        """Route the flight lines of ``nets`` that are ours, each net at its width (``quick``, ``further``: as in
        ``route_opens``). Returns [(net, why)] still open."""
        left, by_width = [], defaultdict(set)
        for net in nets:
            by_width[widths.get(net) or width or None].add(net)
        for w, some in sorted(by_width.items(), key=lambda kv: kv[0] or 0.0):
            done, failed = route_opens(layout, cell, sidecar, table, nets=some, only=ours, width=w, quick=quick,
                                       rules=rules, taper=True, further=further, layers=layers, swapped=swapped)
            rep.routes += done
            left += failed
        return left

    def window():
        """Where the wiring changed, with a margin."""
        whole = db.DBox()
        for box in [*where, *boxes.values(), *(r.bbox() for done in rep.routes for r in done.shapes.values())]:
            whole += box.to_dtype(layout.dbu)
        return whole.enlarged(2.0, 2.0)

    def open_lines():
        """{net: number of its open flight lines that are ours}."""
        res = check.check(layout, cell, sidecar, table, swapped=swapped)
        return {net: n for net, pairs in res.pairs.items() if (n := sum(ours(net, a, b) for a, b in pairs))}

    rep.failed = route(set(open_lines()))
    if rep.failed:                              # ends of cut wires that no route took up are in the way
        rep.stubs += stubs.remove(layout, cell, sidecar, table, window=window(), grow=False)
    for net in sorted({net for net, _ in rep.failed}):
        # wires around the devices with that net may be in the way: this net's, then every net's, taken out there and
        # routed again, in several orders where need be; kept if that leaves less open
        terms = {t.instance for t in net_terminals(layout, cell, sidecar, table, swapped=swapped).get(net, ())} & names
        around = db.Region([boxes[n].enlarged(*[round(REACH / layout.dbu)] * 2) for n in terms or names]).merged()
        for some in ({net}, set(metal.own)):
            before = open_lines()
            if net not in before:
                break
            now = _Wiring(layout, cell, sidecar, table, (), swapped)
            taken, left = _clear(layout, cell, table,
                                 lambda layer, shape: now.net(now.of(layer, shape)) in some, around)
            count = len(rep.routes)
            route(set(open_lines()), quick=len(some) == 1)
            if sum(open_lines().values()) < sum(before.values()):
                ports |= _stray(layout, cell, table, metal, some & set(sidecar.get("ports", ())))
                where += [polygon.bbox() for _, polygon in taken]
                continue
            _take_out(layout, cell, rep.routes[count:])
            del rep.routes[count:]
            for shape in left:
                shape.delete()
            for li, polygon in taken:
                cell.shapes(li).insert(polygon)
    if rep.failed:
        rep.failed = route(set(open_lines()), quick=False, further=True)
    if rep.cut or rep.routes:
        rep.stubs += stubs.remove(layout, cell, sidecar, table, window=window())
        over = db.Region(window().to_itype(layout.dbu))
        fix_min_area(Router(layout, cell, table), near={n: over for n in metal.metals})
    if ports:
        label_ports(Router(layout, cell, table), net_terminals(layout, cell, sidecar, table, swapped=swapped),
                    sorted(ports))
    # what is left over the devices: wiring the router doesn't own, or that a cell above lands on
    wiring = _Wiring(layout, cell, sidecar, table, names, swapped)
    for name in sorted(names):
        one = {name: boxes[name]}
        rest, _ = _faults(layout, cell, table, wiring, metal, one)
        rep.manual += [(name, why) for why in sorted(set(rest.values()))]
    return rep


def changed(layout, cell, sidecar, table):
    """The devices whose wires no longer fit them, sorted.

    A wire on two nets lies on a device that changed: the fewest devices that explain all such wires are taken, first
    those whose parameters differ from the schematic's, then those with the most wires that miss or crowd them. Where
    several sets would do, all their devices are: the wire between two of them is then drawn again, whichever changed.
    Then come the devices with a wire that misses or crowds them, or that leads nowhere from an open terminal."""
    from klayout_tools.schematic.debug import parameter_differences
    work, top = _copy(layout, cell)
    adopt(work, top, table)
    linked = {n for n in instances_by_name(top) if n in sidecar["instances"]}
    swapped = _swapped(work, top, sidecar, table)
    metal = _Metal(work, top, sidecar, table, linked, swapped)
    wiring = _Wiring(work, top, sidecar, table, linked, swapped)
    boxes = _boxes(work, top, table, metal, linked)
    near = _pieces(work, top, table, wiring, metal, boxes)
    parts = {c: metal.touched(wires) for c, wires in near.items()}
    on = {c: {key for part in found for key in metal.parts[part][1]} for c, found in parts.items()}
    differ = {d[0] for d in parameter_differences(layout, cell, sidecar)}
    names = set()

    def nets(cluster, but=()):
        return {net for d, net in on[cluster] if d not in but} | wiring.nets.get(cluster, set())

    def faults(but, devices):
        """The wires that miss or crowd ``devices``, by the nets they have without the devices ``but``."""
        known = {c: next(iter(n)) for c in near if len(n := nets(c, but)) == 1}
        bad, _ = _faults(work, top, table, wiring, metal, {d: boxes[d] for d in devices}, known)
        return {c for c in bad if c in known}

    # a wire shorted without any device (two port labels on it) is no device's doing: leave it to the check
    for split in _groups([c for c in near if len(nets(c)) > 1 and len(wiring.nets.get(c, ())) < 2], on):
        ways = _fewest(split, sorted({d for c in split for d, _ in on[c]}), nets)
        if len(ways) > 1:
            weight = {way: (len(differ & set(way)), len(faults(way, way))) for way in ways}
            ways = [way for way in ways if weight[way] == max(weight.values())]
        names.update(*ways)
    names |= {name for name in linked - names if faults(names, [name])}
    # a wire that ends nowhere, of a net that is open: at the nearest device with that net open that the wire is not on
    opened = defaultdict(set)
    for net, pairs in check.check(work, top, sidecar, table, swapped=swapped).pairs.items():
        opened[net] |= {t.instance for pair in pairs for t in pair} & linked
    window = db.Box()
    for name in set().union(*opened.values()):
        window += boxes[name].enlarged(*[round(REACH / layout.dbu)] * 2)
    dead = set() if window.empty() else set(stubs.dead_ends(work, top, sidecar, table, window.to_dtype(layout.dbu)))
    ends = defaultdict(list)                            # cluster -> the boxes of its shapes that lead nowhere
    for layer in hier.stack(table)[0] if dead else ():
        li = work.find_layer(*table.layer(layer))
        for shape in top.shapes(li).each() if li is not None else ():
            if (li, shape.property(props.ROUTE_BRANCH)) in dead:
                ends[wiring.of(layer, shape)].append(shape.bbox())
    for cluster, wires in near.items():                 # on one terminal and nothing else
        if len(parts[cluster]) + len(wiring.nets.get(cluster, ())) + (cluster in wiring.rings) == 1 and on[cluster]:
            ends[cluster] += [region.bbox() for region in wires.values()]
    for cluster, found in ends.items():
        have = on.get(cluster, set())
        net = {n for _, n in have} | wiring.nets.get(cluster, set())
        where = opened[next(iter(net))] if len(net) == 1 else set() if net else set().union(*opened.values())
        if not where or where & names and net:          # connected, or open at a device that was found
            continue
        at = {d for d, _ in have}
        for box in found:
            names.add(min(sorted(where - at or where), key=lambda d: _distance(box, boxes[d])))
    return sorted(names)


def _distance(a, b):
    """How far the boxes ``a`` and ``b`` are apart (0 when they touch)."""
    return hypot(max(0, b.left - a.right, a.left - b.right), max(0, b.bottom - a.top, a.bottom - b.top))


def _groups(clusters, on):
    """``clusters`` in lists that share no device (``on``: {cluster: {(device, net)}})."""
    groups = []
    for cluster in clusters:
        devices = {d for d, _ in on[cluster]}
        joined = [g for g in groups if g[1] & devices]
        groups = [g for g in groups if g not in joined]
        groups.append(([cluster] + [c for g in joined for c in g[0]], devices.union(*(g[1] for g in joined))))
    return [g[0] for g in groups]


def _fewest(split, devices, nets, most=5000):
    """The smallest sets of ``devices`` without which no wire of ``split`` is on two nets ([tuple]); past ``most`` sets
    tried, one found by taking the device that settles the most wires each time."""
    for size in range(1, len(devices) + 1):
        if comb(len(devices), size) > most:
            break
        ways = [way for way in combinations(devices, size) if all(len(nets(c, way)) < 2 for c in split)]
        if ways:
            return ways
    way = ()
    while any(len(nets(c, way)) > 1 for c in split):
        way += (max((d for d in devices if d not in way), key=lambda d: sum(
            len(nets(c, way)) - len(nets(c, way + (d,))) for c in split)),)
    return [way]


def refit_changed(layout, cell, sidecar, table, width=None, rounds=3, rules=None):
    """``refit`` for the devices ``changed`` finds, again while the repair brings out more of them (in the caller's undo
    step). Returns one Report."""
    whole, seen = Report(), set()
    for _ in range(rounds):
        names = [n for n in changed(layout, cell, sidecar, table) if n not in {name for name, _ in whole.manual}]
        if not names or seen >= set(names):
            break
        seen |= set(names)
        rep = refit(layout, cell, sidecar, table, names, width, rules)
        whole = Report(sorted(set(whole.devices) | set(rep.devices)), whole.cut + rep.cut, whole.routes + rep.routes,
                       whole.stubs + rep.stubs, whole.failed + rep.failed, whole.manual + rep.manual)
    if whole.failed:                                # those a later round didn't close, each net once
        opens = check.check(layout, cell, sidecar, table).opens
        whole.failed = [(net, why) for net, why in dict(whole.failed).items() if net in opens]
    return whole


def _net_widths(layout, cell, table, wiring):
    """({net: the widest of its wires that are wider than the minimum, um}, {net: its clusters with wires}, the clusters
    of wires on no net)."""
    widths, wired, loose = {}, defaultdict(set), set()
    for name in hier.stack(table)[0]:
        li = layout.find_layer(*table.layer(name))
        for shape in cell.shapes(li).each() if li is not None else ():
            if ownership(shape) is None:
                continue
            cluster = wiring.of(name, shape)
            net = wiring.net(cluster)
            if net is None:
                if not wiring.nets.get(cluster) and cluster not in wiring.rings:
                    loose.add(cluster)
                continue
            wired[net].add(cluster)
            if (w := width_of(shape)):
                widths[net] = max(widths.get(net, 0.0), w)
    return widths, dict(wired), loose
