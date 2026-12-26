"""Plan a routed instance move on a copy of the layout before editing the live cell."""

from collections import defaultdict
from dataclasses import dataclass, field, replace

import klayout.db as db

from klayout_tools.schematic import abut
from klayout_tools.schematic.check import port_terminals
from klayout_tools.schematic.importer import instance_name as importer_name
from klayout_tools.schematic.importer import instances_by_name
from klayout_tools.schematic.terminals import Terminal, inside_point

from klayout_tools.core import props

from .branches import UnrouteError, ownership, removable_shapes, widths as branch_widths
from .maze import NoRoute, Router, label_ports, net_terminals


@dataclass
class MovePlan:
    transform: object
    routes: list
    removed: list = field(default_factory=list)
    riding: list = field(default_factory=list)      # port labels and pins on the device's own metal
    delta: object = None
    trimmed: list = field(default_factory=list)     # (layer index, shape, [pieces to keep]) at the old place
    relabel: tuple = ()                             # ([(layer index, label or pin shape)], [port], sidecar)
    companions: list = field(default_factory=list)  # (instance, transform): its guard ring, the rest of a group
    sidecar: dict = field(default_factory=dict)
    names: frozenset = frozenset()                  # the linked devices that move
    snap: object = None                             # the strips they share with others there (snap.Snap)

    def insert(self, layout, cell, table, instance):
        """Edit the live layout, in the open undo step. Returns [(a, b)]: the abutments the move took apart."""
        for shape in self.removed:
            shape.delete()
        for li, shape, pieces in self.trimmed:
            shape.delete()
            for piece in pieces:
                cell.shapes(li).insert(piece)
        for _, shape in self.riding:
            shape.transform(db.Trans(self.delta))
        if self.relabel:
            for _, shape in self.relabel[0]:
                shape.delete()
        instance.cplx_trans = self.transform
        for other, transform in self.companions:
            other.cplx_trans = transform
        gone = _rejoin(layout, cell, self.sidecar, table, self.names, self.snap)
        for route in self.routes:
            route.insert(layout, cell, table)
        if self.relabel:
            _, names, sidecar = self.relabel
            label_ports(Router(layout, cell, table), net_terminals(layout, cell, sidecar, table), names)
        return gone


def _rejoin(layout, cell, sidecar, table, names, snap):
    return abut.rejoin(layout, cell, sidecar, table, names, snap.joins if snap else (), snap.swaps if snap else ())


def _own(instances, li):
    """The metal of ``instances`` on layer ``li``, in the top cell's coordinates."""
    region = db.Region()
    for inst in instances:
        region += db.Region(inst.cell.begin_shapes_rec(li)).transformed(inst.cplx_trans)
    return region


def _cluster(router, term):
    region = router.regions.get(term.layer)
    return router.l2n.probe_net(region, term.at) if region is not None else None


def _cluster_widths(router, wide):
    """{cluster id: width um} of the nets holding a branch routed wider than the minimum (``wide``: branch key ->
    width), from the shapes of those branches in the router's extraction."""
    out = {}
    if not wide:
        return out
    for layer in router.layers:
        li = router.ly.find_layer(*router.T.layer(layer.name))
        region = router.regions.get(layer.name)
        if li is None or region is None:
            continue
        for shape in router.top.shapes(li).each():
            tag = ownership(shape)
            if tag is None or tag[0] not in wide:
                continue
            net = router.l2n.probe_net(region, inside_point(shape.polygon, router.ly.dbu))
            if net is not None:
                out[net.cluster_id] = max(out.get(net.cluster_id, 0.0), wide[tag[0]])
    return out


def _routing_contacts(router, instances, clusters):
    """Find points where the device's terminal clusters meet owned top-level routing."""
    found, owners = defaultdict(dict), defaultdict(set)
    for layer in router.layers:
        li = router.ly.find_layer(*router.T.layer(layer.name))
        if li is None:
            continue
        own_cell = _own(instances, li)
        if own_cell.is_empty():
            continue
        tracked = [(s.polygon, tag[0]) for s in router.top.shapes(li).each_touching(own_cell.bbox())
                   if (tag := ownership(s)) is not None]
        if not tracked:
            continue
        cluster_regions = {cluster_id: router._own([net], layer.name) & own_cell
                           for cluster_id, net in clusters.items()}
        for polygon, key in tracked:
            shape = db.Region(polygon)
            for cluster_id, metal in cluster_regions.items():
                for contact in (metal & shape).each_merged():
                    owners[cluster_id].add(key)
                    at = inside_point(contact, router.ly.dbu)
                    found[cluster_id][(layer.name, at.x, at.y)] = Terminal(
                        None, "existing route", layer.name, at, db.DBox(at, at))
    return found, owners


def _riding(layout, cell, table, instances, ports):
    """[(layer index, shape)] of the port labels (with their pin shapes) that rest on the device's own metal and
    on no top-level metal: Label ports puts a port there when its net needs no wire (a bias gate with only its
    port), and they move with the device."""
    out = []
    for metal, ld in table.label.items():
        li_label, li_metal = layout.find_layer(*ld), layout.find_layer(*table.layer(metal))
        if li_label is None or li_metal is None:
            continue
        own = _own(instances, li_metal)
        pin = table.pin.get(metal)
        li_pin = layout.find_layer(*pin) if pin and tuple(pin) != tuple(ld) else None
        for shape in cell.shapes(li_label).each():
            if not (shape.is_text() and shape.text.string in ports):
                continue
            d = shape.text.trans.disp
            at = db.Box(d.x - 1, d.y - 1, d.x + 1, d.y + 1)
            if own.interacting(db.Region(at)).is_empty() or any(True for _ in cell.shapes(li_metal).each_touching(at)):
                continue
            out.append((li_label, shape))
            if li_pin is not None:
                out.extend((li_pin, p) for p in cell.shapes(li_pin).each_touching(at) if not p.is_text())
    return out


def _trim(layout, cell, table, box, keep_points, mine=lambda li, shape: True):
    """[(layer index, shape, [PolygonWithProperties])]: the router-owned metal and cuts at the device's old
    place (``box``, dbu) cut away, what lies outside kept as pieces. On gf180mcuD a device's metal1 is its
    contact layer, so the old landings sit right on it and short or crowd its other terminals once it moves.
    Shapes holding a port label (``keep_points``: [(layer index, Point)]) are left whole, and only shapes
    ``mine(layer index, shape)`` accepts (the moved device's nets) are cut. The metal around a cut that stays is kept,
    and no strip under the minimum width is left along the edge of ``box``."""
    out, cuts = [], {layout.find_layer(*table.layer(c)) for _, c, _ in table.connect}

    def goes(li, shape):
        return ownership(shape) is not None and mine(li, shape) \
            and not any(k == li and shape.polygon.inside(at) for k, at in keep_points)

    around = {}                                 # layer index -> the metal the cuts that stay need
    for k, (lower, cut, below, above) in enumerate(table.stack[:-1]):
        li = layout.find_layer(*table.layer(cut))
        if li is None:
            continue
        for metal, enclosure in ((lower, below), (table.stack[k + 1][0], above)):
            grow = round(table.um(enclosure) / layout.dbu)
            stay = db.Region([s.polygon for s in cell.shapes(li).each_touching(box.enlarged(grow, grow))
                              if not s.bbox().touches(box) or not goes(li, s)])
            index = layout.find_layer(*table.layer(metal))
            around[index] = around.get(index, db.Region()) + stay.sized(grow)
    region = db.Region(box)
    seen = set()
    for lower, cut, upper in table.connect:
        for name in (lower, cut, upper):
            li = layout.find_layer(*table.layer(name))
            if li is None or li in seen:
                continue
            seen.add(li)
            for shape in cell.shapes(li).each_touching(box):
                if not goes(li, shape):
                    continue
                tag = ownership(shape)
                value = shape.property(props.ROUTE_BRANCH)
                pieces = []
                if li not in cuts:
                    thin = max(0, round((table.width_space(name)[0] or 0) / layout.dbu) // 2 - 1)
                    left = db.Region(shape.polygon) - (region - around.get(li, db.Region()))
                    pieces = list(left.sized(-thin).sized(thin).each())
                kept = []
                for k, polygon in enumerate(pieces):
                    # one tag per shape: the pieces after the first get members of their own
                    v = value if k == 0 else "%s:%d" % (value.rsplit(":", 1)[0], 1_000_000 + 1000 * tag[1] + k)
                    kept.append(db.PolygonWithProperties(polygon, {props.ROUTE_BRANCH: v}))
                out.append((li, shape, kept))
    return out


def _labels_on_device(layout, cell, table, instances, box, ports):
    """[(layer index, text)]: port labels inside ``box`` that sit over the device's own metal of their layer (a
    gate pad under the routing the label is on): they move with the device when its old landings are trimmed,
    and stay on the same terminal."""
    out = []
    for metal, ld in table.label.items():
        li_label, li_metal = layout.find_layer(*ld), layout.find_layer(*table.layer(metal))
        if li_label is None or li_metal is None:
            continue
        own = _own(instances, li_metal)
        for shape in cell.shapes(li_label).each_touching(box):
            if shape.is_text() and shape.text.string in ports:
                d = shape.text.trans.disp
                if not own.interacting(db.Region(db.Box(d.x - 1, d.y - 1, d.x + 1, d.y + 1))).is_empty():
                    out.append((li_label, shape))
    return out


def _same(scratch_cell, riding):
    """The scratch copy's shapes equal to ``riding``'s."""
    out = []
    for li, shape in riding:
        for other in scratch_cell.shapes(li).each_touching(shape.bbox()):
            if (other.is_text() and shape.is_text() and other.text == shape.text) or \
                    (not other.is_text() and not shape.is_text() and other.polygon == shape.polygon):
                out.append((li, other))
                break
    return out


def _shorts(groups, probes):
    """Pairs of previously identifiable terminals connected across schematic nets."""
    shorts = set()
    for members in groups.values():
        if len({probes[i][0] for i in members}) < 2:
            continue
        for k, a in enumerate(members):
            for b in members[k + 1:]:
                if probes[a][0] != probes[b][0]:
                    shorts.add((a, b))
    return shorts


def _check_spacing(before, after, old_box, affected, delta):
    """Check for new spacing errors around the moved device and its original site."""
    shift = db.Trans(delta)
    for layer in before.layers:
        window = db.Region(affected.enlarged(2 * layer.s_wide, 2 * layer.s_wide))
        old = (before._region(layer.name) & window).merged()
        new = (after._region(layer.name) & window).merged()
        if (old ^ new).is_empty():
            continue
        # Magic's sky130A met1 spacing check also flags close diagonal corners.
        metric = db.Metrics.Square if layer.name in before.square_metals else db.Metrics.Euclidian
        errors = old.space_check(layer.s, False, metric)
        known = {str(ep) for ep in errors.each()}
        known.update(str(ep.transformed(shift)) for ep in errors.each()
                     if old_box.contains(ep.bbox().p1) and old_box.contains(ep.bbox().p2))
        bad = [ep for ep in new.space_check(layer.s, False, metric).each() if str(ep) not in known]
        if bad:
            raise NoRoute("the placement would introduce a %s spacing violation (at %s)"
                          % (layer.name, bad[0].bbox().center().to_dtype(after.ly.dbu)))

    def mim(router, box):
        """{rule and place: (rule, box)} of the wiring too close to a MIM capacitor around ``box``."""
        near = db.Region(box)
        shapes = {}
        for m in router.mims:
            for name in (m.metal, *m.cuts):
                shapes[name] = router._region(name).interacting(near).merged()
        return {(rule, str(b.to_itype(router.ly.dbu))): (rule, b) for rule, b in router.mim_errors(shapes, shapes)}

    if after.mims and not after.no_capacitors():
        box = affected.enlarged(*[max(m.space for m in after.mims)] * 2)
        errors = mim(before, box)
        known = set(errors)
        known.update((rule, str(b.to_itype(before.ly.dbu).transformed(shift))) for rule, b in errors.values())
        for key, (rule, b) in mim(after, box).items():
            if key not in known:
                raise NoRoute("the placement would bring %s (at %s)" % (rule, b.center()))


IMPLANTS = {"sky130A": ("nsdm", "psdm"), "gf180mcuD": ("nplus", "pplus")}


def _check_base_layers(table, before_layout, after_layout, cell_index, window, old_box, delta, skip):
    """No new spacing error on any layer with a spacing rule that the routing check doesn't cover (diffusion,
    taps, implants, wells, poly: a device moved against its guard ring's tap), and no new overlap of the two
    source/drain implants, around ``window`` (dbu)."""
    shift = db.Trans(delta)
    region = db.Region(window)

    def layer(ly, name):
        li = ly.find_layer(*table.layer(name))
        return (db.Region(ly.cell(cell_index).begin_shapes_rec_touching(li, window)) & region).merged() \
            if li is not None else db.Region()

    for name in table.layers:
        if name in skip:
            continue
        try:
            space = table.width_space(name)[1]
        except (KeyError, TypeError, ValueError):
            continue
        if not space:
            continue
        s = int(round(space / before_layout.dbu))
        old, new = layer(before_layout, name), layer(after_layout, name)
        if (old ^ new).is_empty():
            continue
        errors = list(old.space_check(s).each())
        known = {str(ep) for ep in errors}
        known.update(str(ep.transformed(shift)) for ep in errors
                     if old_box.contains(ep.bbox().p1) and old_box.contains(ep.bbox().p2))
        bad = [ep for ep in new.space_check(s).each() if str(ep) not in known]
        if bad:
            raise NoRoute("the placement would introduce a %s spacing violation (at %s)"
                          % (name, bad[0].bbox().center().to_dtype(before_layout.dbu)))
    pair = IMPLANTS.get(table.name)
    if pair and all(n in table.layers for n in pair):
        before_overlap = (layer(before_layout, pair[0]) & layer(before_layout, pair[1])).area()
        if (layer(after_layout, pair[0]) & layer(after_layout, pair[1])).area() > before_overlap:
            raise NoRoute("the placement would overlap %s and %s" % pair)


def _check_cuts(table, before_layout, after_layout, cell_index, window):
    """No cut (contact, via) around ``window`` (dbu) that sat on its metals before and no longer does: a body
    contact left behind half off the li of a device that moved."""
    names = [m for m, _, _, _ in table.stack]
    region = db.Region(window)

    def layer(ly, name):
        li = ly.find_layer(*table.layer(name))
        return (db.Region(ly.cell(cell_index).begin_shapes_rec_touching(li, window)) & region).merged() \
            if li is not None else db.Region()

    for k, (lower, cut, _, _) in enumerate(table.stack):
        if not cut or k + 1 >= len(names):
            continue
        upper = names[k + 1]
        counts = []
        for ly in (before_layout, after_layout):
            cuts = layer(ly, cut)
            if cuts.is_empty():
                counts.append(0)
                continue
            counts.append((cuts - layer(ly, lower)).count() + (cuts - layer(ly, upper)).count())
        if counts[1] > counts[0]:
            raise NoRoute("a %s cut would no longer sit on %s and %s" % (cut, lower, upper))


def _connect(router, a, b, name):
    route = router.route(a, b, name, focus=(a.at, b.at), max_cells=1_000_000)
    if route.violations:
        raise NoRoute(route.violations[0][0])
    route.insert(router.ly, router.top, router.T)
    router.extract()
    if router._net(a).cluster_id != router._net(b).cluster_id:
        raise NoRoute("the added wire did not reconnect " + name)
    return route


def _reconnect(router, probes, members, name, routes):
    while True:
        pieces = {}
        for i in members:
            net = _cluster(router, probes[i])
            if net is None:
                raise NoRoute("no contact on the moved connection " + name)
            pieces.setdefault(net.cluster_id, []).append(probes[i])
        if len(pieces) == 1:
            return
        start, *targets = pieces.values()
        a, b = min(((a, b) for a in start for piece in targets for b in piece),
                   key=lambda points: points[0].at.distance(points[1].at))
        routes.append(_connect(router, a, b, name))


class AboveError(NoRoute):
    """A move refused because of wiring drawn in a cell that places the active one."""


def _above(layout, cell, table, movers, what, delta, before, names_at):
    """A check against wiring drawn in the cells that place ``cell`` (a top-level wire landing on a device or a
    wire inside a block): the plan reconnects only the active cell's routing, so such wiring would be left open,
    or land on something else, with no flight line in the block to show it. Returns check(plan), which raises
    NoRoute when the plan changes geometry that wiring lands on, or None when nothing is drawn above."""
    from . import hier
    margin = int(round(5.0 / layout.dbu))           # what a move can touch: the cell, and routes just past it
    wiring = hier.above(layout, cell, table, cell.bbox().enlarged(margin, margin))
    if not wiring:
        return None
    names, cuts = hier.stack(table)
    layer_ids = {name: li for name in names if (li := layout.find_layer(*table.layer(name))) is not None}
    parents = sorted({layout.cell(p.parent_cell_index()).name for p in cell.each_parent_inst()})

    def refuse(own, on):
        nets = set()
        for name, region in hier.touched(wiring, own, table).items():
            for polygon in region.each():
                for layer in cuts.get(name, (name,)):
                    reg = before.regions.get(layer)
                    net = before.l2n.probe_net(reg, inside_point(polygon, layout.dbu)) if reg is not None else None
                    if net is not None:
                        nets |= names_at.get(net.cluster_id, set())
        raise AboveError("wiring or port labels in %s land on %s%s: moving %s inside %s would leave them "
                         "unconnected. Unroute or move them in %s first" % (
                             " and ".join(parents), on, " (%s)" % ", ".join(sorted(nets)) if nets else "", what,
                             cell.name, parents[0]))

    moved_old, moved_new = {}, {}
    for name, li in layer_ids.items():
        region = _own(movers, li)
        if not region.is_empty():
            moved_old[name], moved_new[name] = region, region.moved(delta)
    old = hier.landing(wiring, moved_old, table)
    new = hier.landing(wiring, moved_new, table)
    if any(not (old.get(n, db.Region()) ^ new.get(n, db.Region())).is_empty() for n in set(old) | set(new)):
        refuse(moved_old, what)
    by_index = {li: name for name, li in layer_ids.items()}

    def check(plan):
        changed = {}

        def add(li, region):
            name = by_index.get(li)
            if name is not None and not region.is_empty():
                changed[name] = changed.get(name, db.Region()) + region
        for shape in plan.removed:
            add(shape.layer, db.Region(shape.polygon))
        for li, shape, pieces in plan.trimmed:
            add(li, db.Region(shape.polygon) - db.Region(pieces))
        if any(hier.landing(wiring, changed, table).values()):
            refuse(changed, "routing this move replaces")
        for route in plan.routes:
            new_metal = {name: region for name, region in route.shapes.items() if name in layer_ids}
            if any(hier.landing(wiring, new_metal, table).values()):
                raise AboveError("the new routing would touch wiring or port labels in %s: unroute or move them "
                                 "there first, or move %s elsewhere" % (" and ".join(parents), what))
        return plan
    return check


def _parted(records, moved, probes, groups):
    """The clusters (of ``groups``: {cluster id: [index into ``probes``]}) that hold both sides of an abutment
    between a device of ``moved`` and one that stays."""
    out = set()
    for a, ta, b, tb in records:
        if (a in moved) == (b in moved):
            continue
        for cluster_id, members in groups.items():
            ends = {(probes[i][1].instance, probes[i][1].name) for i in members}
            if (a, ta) in ends and (b, tb) in ends:
                out.add(cluster_id)
    return out


def _swapped_terms(terms, sidecar, swaps):
    """``terms`` ({net: [Terminal]}) with source and drain of the devices ``swaps`` exchanged."""
    other, out = {"D": "S", "S": "D"}, {}
    for net, items in terms.items():
        for term in items:
            if term.instance in swaps and term.name in other:
                term = replace(term, name=other[term.name])
                out.setdefault(sidecar["instances"][term.instance]["terminals"].get(term.name), []).append(term)
            else:
                out.setdefault(net, []).append(term)
    return out


def plan_move(layout, cell, sidecar, table, instance_name, delta, leave_open=False, companions=(), snap=None):
    """Plan a translation in database units. A failure leaves the live layout untouched. ``companions``: other
    instances of ``cell`` that move with the device (its guard ring; the other devices and rings of a group).
    ``snap``: the snap.Snap at ``delta``, whose devices may lie on each other there and share a strip."""
    from klayout_tools.schematic.check import anchor_key
    instances = instances_by_name(cell)
    instance = instances.get(instance_name)
    if instance is None or instance_name not in sidecar["instances"]:
        raise NoRoute("pick a linked device in the active cell")
    transform = db.ICplxTrans(db.Trans(delta)) * instance.cplx_trans
    companions = [c for c in companions if c != instance]
    linked = {n for c in companions if (n := importer_name(c)) in sidecar["instances"]}
    moved_names = {instance_name} | linked
    moved_keys = {anchor_key(c) for c in companions if importer_name(c) not in sidecar["instances"]}
    movers = [instance] + companions
    together = [(c, db.ICplxTrans(db.Trans(delta)) * c.cplx_trans) for c in companions]
    common = dict(delta=delta, companions=together, sidecar=sidecar, names=frozenset(moved_names), snap=snap)
    if delta == db.Vector():
        return MovePlan(transform, [], **common)
    square_metals = ("met1",) if table.name == "sky130A" else ()
    before = Router(layout, cell, table, square_metals=square_metals)
    old_box = db.Box()
    for m in movers:
        old_box += m.bbox()
    new_box = old_box.moved(delta)
    partners = {join[0] for join in snap.joins} if snap else set()
    for other in cell.each_inst():
        if importer_name(other) in partners or other.cell.name.startswith(abut.FILL):
            continue
        if other not in movers and (new_box & other.bbox()).area() > (old_box & other.bbox()).area():
            raise NoRoute("the device would overlap another instance")

    def is_moved(term):
        return term.instance in moved_names or term.instance in moved_keys

    terms = net_terminals(layout, cell, sidecar, table)
    if snap and snap.swaps:
        terms = _swapped_terms(terms, sidecar, snap.swaps)
    for port in port_terminals(layout, cell, set(sidecar.get("ports", ())), table):
        terms.setdefault(port.name, []).append(port)
    probes = [(name, term) for name, items in terms.items() for term in items]
    # guard rings and other non-device cells, as members of the net their routing ties them to
    from .stubs import anchors as ring_anchors
    names_at = defaultdict(set)
    for name, term in probes:
        c = _cluster(before, term)
        if c is not None:
            names_at[c.cluster_id].add(name)
    for term in ring_anchors(layout, cell, sidecar, table):
        c = _cluster(before, term)
        if c is not None and len(names_at.get(c.cluster_id, ())) == 1:
            probes.append((next(iter(names_at[c.cluster_id])), term))
    above = _above(layout, cell, table, movers, instance_name, delta, before, names_at) or (lambda plan: plan)
    moved = [i for i, (_, term) in enumerate(probes) if is_moved(term)]
    if not moved:
        raise NoRoute("the device has no schematic terminals to check")
    before_groups, moving_clusters = defaultdict(list), {}
    for i, (_, term) in enumerate(probes):
        cluster = _cluster(before, term)
        if cluster is not None:
            before_groups[cluster.cluster_id].append(i)
            if is_moved(term):
                moving_clusters[cluster.cluster_id] = cluster
    contacts, owners = _routing_contacts(before, movers, moving_clusters) if not leave_open else ({}, {})
    # connections made by a strip shared with a device that stays: a device with wires gets one there, as its other
    # nets keep theirs; one without any leaves the net open again, as before the two were abutted
    parted = _parted(abut.records(cell, sidecar), moved_names, probes, before_groups)
    # RTE-11: a net's wires are joined again at the widest width its branches were routed at
    cluster_width = _cluster_widths(before, branch_widths(layout, cell))
    translated = delta.to_dtype(layout.dbu)
    riding = _riding(layout, cell, table, movers, set(sidecar.get("ports", ())))

    def probes_after(riders):
        at = {(shape.text.string, shape.text.trans.disp.x, shape.text.trans.disp.y)
              for _, shape in riders if shape.is_text()}

        def rides(term):
            p = term.at.to_itype(layout.dbu)
            return term.instance is None and (term.name, p.x, p.y) in at
        return [replace(term, at=term.at + translated) if is_moved(term) or rides(term)
                else term for _, term in probes]

    old_shorts = _shorts(before_groups, probes)

    def solve(*args, **kw):
        from klayout_tools.schematic import abstract
        # a plain copy: layout.dup() keeps the view's undo manager, and edits to the copy outside a transaction
        # wipe the undo history (only the last move could be undone)
        scratch = db.Layout()
        scratch.assign(layout)
        with abstract.shared(scratch, layout):
            return _solve(scratch, *args, **kw)

    def _solve(scratch, remove=(), trim=(), riders=None, relabel=((), ())):
        riders = riding if riders is None else riders
        moved_probes = probes_after(riders)
        top = scratch.cell(cell.cell_index())
        affected = old_box + new_box
        for _, shape in _same(top, relabel[0]):
            shape.delete()
        for li, shape, pieces in trim:
            value = shape.property(props.ROUTE_BRANCH)
            twin = next(o for o in top.shapes(li).each_touching(shape.bbox())
                        if o.property(props.ROUTE_BRANCH) == value)
            affected += twin.bbox()
            twin.delete()
            for piece in pieces:
                top.shapes(li).insert(piece)
        for key in remove:
            for shape in removable_shapes(scratch, top, key):
                affected += shape.bbox()
                shape.delete()
        scratch_named = instances_by_name(top)
        for name in moved_names:
            scratch_named[name].cplx_trans = db.ICplxTrans(db.Trans(delta)) * scratch_named[name].cplx_trans
        for c in companions:
            if importer_name(c) in sidecar["instances"]:
                continue
            twin = next(o for o in top.each_inst()
                        if o.cell_index == c.cell_index and o.cplx_trans == c.cplx_trans)
            twin.cplx_trans = db.ICplxTrans(db.Trans(delta)) * twin.cplx_trans
        for _, shape in _same(top, riders):
            shape.transform(db.Trans(delta))
        _rejoin(scratch, top, sidecar, table, moved_names, snap)
        router = Router(scratch, top, table, square_metals=square_metals)
        routes = []
        for cluster_id, anchors in (contacts.items() if not trim else ()):
            members = before_groups[cluster_id]
            names = {probes[i][0] for i in members}
            if len(names) != 1:
                raise NoRoute("resolve the short on the device before moving it")
            name = names.pop()
            router.set_width(cluster_width.get(cluster_id))
            if not owners[cluster_id].intersection(remove):
                pins = [moved_probes[i] for i in members if i in moved]
                for anchor in anchors.values():
                    target = _cluster(router, anchor)
                    if target is None:
                        raise NoRoute("the existing route lost its attachment point")
                    candidates = [(pin, _cluster(router, pin)) for pin in pins]
                    if any(net is not None and net.cluster_id == target.cluster_id for _, net in candidates):
                        continue
                    valid_pins = [pin for pin, net in candidates if net is not None]
                    if not valid_pins:
                        raise NoRoute("the moved device has no contact for its route")
                    terminal = min(valid_pins, key=lambda pin: pin.at.distance(anchor.at))
                    routes.append(_connect(router, terminal, anchor, name))
            if len(members) > 1:
                _reconnect(router, moved_probes, members, name, routes)
        for cluster_id in (sorted(parted - set(contacts)) if contacts and not trim else ()):
            members = before_groups[cluster_id]
            router.set_width(cluster_width.get(cluster_id))
            _reconnect(router, moved_probes, members, probes[members[0]][0], routes)
        if trim:          # the landings at the old place are gone: join every net's pieces again
            relabelled = {i for i, (_, term) in enumerate(probes) if term.instance is None and term.name in relabel[1]}
            for cluster_id, members in before_groups.items():
                names = {probes[i][0] for i in members}
                joined = [i for i in members if i not in relabelled]
                if len(joined) > 1 and len(names) == 1 and any(i in moved for i in joined):
                    router.set_width(cluster_width.get(cluster_id))
                    _reconnect(router, moved_probes, joined, names.pop(), routes)
        if relabel[1]:    # the ports whose labels were on the trimmed routing: labelled again, as Label ports does
            label_ports(Router(scratch, top, table), net_terminals(scratch, top, sidecar, table), relabel[1])
            new_at = {term.name: term for term in port_terminals(scratch, top, set(relabel[1]), table)}
            moved_probes = [new_at.get(term.name, term) if term.instance is None and term.name in relabel[1] else term
                            for term in moved_probes]

        after_groups, after_ids = defaultdict(list), {}
        for i, term in enumerate(moved_probes):
            cluster = _cluster(router, term)
            if cluster is not None:
                after_groups[cluster.cluster_id].append(i)
                after_ids[i] = cluster.cluster_id
        if _shorts(after_groups, probes) - old_shorts:
            raise NoRoute("the placement would short two schematic nets")
        if not leave_open:
            for cluster_id, group in before_groups.items():
                pieces = [group]
                if cluster_id in parted and not contacts:
                    pieces = [[i for i in group if i in moved], [i for i in group if i not in moved]]
                for members in pieces:
                    if len(members) > 1 and (len({after_ids.get(i) for i in members}) > 1 or
                                             members[0] not in after_ids):
                        raise NoRoute("the move would open an existing connection on " + probes[members[0]][0])
        for route in routes:
            for region in route.shapes.values():
                affected += region.bbox()
        _check_spacing(before, router, old_box, affected, delta)
        halo = int(round(2.0 / layout.dbu))
        _check_base_layers(table, layout, scratch, cell.cell_index(), (old_box + new_box).enlarged(halo, halo),
                           old_box, delta, {layer.name for layer in before.layers})
        _check_cuts(table, layout, scratch, cell.cell_index(), (old_box + new_box).enlarged(halo, halo))
        return routes

    try:
        return above(MovePlan(transform, solve(), riding=riding, **common))
    except NoRoute as first:
        failure = first
    keys = {key for group, branch_keys in owners.items()
            if any(i not in moved for i in before_groups[group]) for key in branch_keys}
    keys -= {key for group, branch_keys in owners.items()
             if all(i in moved for i in before_groups[group]) for key in branch_keys}
    removable = {}
    ports = [(layout.find_layer(*table.layer(term.layer)), term.at.to_itype(layout.dbu))
             for _, term in probes if term.instance is None]
    for key in sorted(keys):
        try:
            shapes = removable_shapes(layout, cell, key)
        except UnrouteError:
            continue
        if not any(shape.layer == li and shape.polygon.inside(at) for shape in shapes for li, at in ports):
            removable[key] = shapes
    if removable:
        try:
            return above(MovePlan(transform, solve(removable),
                                  [shape for shapes in removable.values() for shape in shapes],
                                  riding=riding, **common))
        except NoRoute as error:
            if isinstance(error, AboveError):
                failure = error
    # last: cut the routing away at the old place and join every net of the device again (dead ends left over
    # are for route.stubs)
    # port labels on the routing at the old place go with the device when they land on its metal of that net
    riders = list(riding)
    for li, shape in _labels_on_device(layout, cell, table, movers, old_box, set(sidecar.get("ports", ()))):
        if not any(li == k and o.is_text() and o.text == shape.text for k, o in riders):
            riders.append((li, shape))
    keep = [(li, at) for li, at in ports
            if not any(s.is_text() and s.text.trans.disp == db.Vector(at.x, at.y) for _, s in riders)]
    names_by_layer = {layout.find_layer(*table.layer(n)): n for c in table.connect for n in (c[0], c[2])}
    mine_ids = set(moving_clusters)

    def mine(li, shape):
        name = names_by_layer.get(li)
        if name is None:                       # a cut: whose pads it joins is decided by the metal around it
            return True
        region = before.regions.get(name)
        net = before.l2n.probe_net(region, inside_point(shape.polygon, layout.dbu)) if region is not None else None
        return net is not None and net.cluster_id in mine_ids

    space = max((table.width_space(n)[1] or 0.0) for n in set(names_by_layer.values()))
    reach = int(round(space / layout.dbu))
    trim_box = (old_box + new_box).enlarged(reach, reach)
    # port labels on the device's routing there: removed with it, and placed again by Label ports
    relabel_shapes, relabel_names = [], []
    for _, term in probes:
        if term.instance is not None or term.layer not in table.label:
            continue
        at = term.at.to_itype(layout.dbu)
        li_metal = layout.find_layer(*table.layer(term.layer))
        if not trim_box.contains(at) or (li_metal, at) not in keep:
            continue
        under = [sh for sh in cell.shapes(li_metal).each_touching(db.Box(at, at)) if sh.polygon.inside(at)]
        if not any(ownership(sh) is not None and mine(li_metal, sh) for sh in under):
            continue
        li_label = layout.find_layer(*table.label[term.layer])
        relabel_shapes += [(li_label, sh) for sh in cell.shapes(li_label).each_touching(db.Box(at, at))
                           if sh.is_text() and sh.text.string == term.name]
        pin = table.pin.get(term.layer)
        li_pin = layout.find_layer(*pin) if pin and tuple(pin) != tuple(table.label[term.layer]) else None
        if li_pin is not None:
            relabel_shapes += [(li_pin, sh) for sh in cell.shapes(li_pin).each_touching(db.Box(at, at))
                               if not sh.is_text() and sh.polygon.inside(at)]
        relabel_names.append(term.name)
        keep.remove((li_metal, at))
    trim = _trim(layout, cell, table, trim_box, keep, mine)
    if trim and not leave_open:
        try:
            return above(MovePlan(transform, solve(trim=trim, riders=riders, relabel=(relabel_shapes, relabel_names)),
                                  riding=riders, trimmed=trim,
                                  relabel=(relabel_shapes, relabel_names, sidecar) if relabel_names else (), **common))
        except NoRoute as error:
            if isinstance(error, AboveError):
                failure = error
    raise failure


def group_at(cell, sidecar, at, table=None, alone=False):
    """What Move with routing picks up at ``at`` (a DPoint): (device name, [companion instances], what) or None.

    * a device abutted to others (``table`` given, ``alone`` not set): the whole row, with its implant fills;
    * a device or row whose own guard ring (a non-device cell around it and no other device) goes with it;
    * on a ring, or other non-device cell, holding several devices, outside them: the ring, every device and
      cell inside it;
    * a device sharing its ring with others: the device alone (click the ring to move the group).
    """
    linked = {n: i for n, i in instances_by_name(cell).items() if n in sidecar["instances"]}
    others = [i for i in cell.each_inst() if importer_name(i) not in sidecar["instances"]]

    def inside(inner, outer):
        return outer.dbbox().contains(inner.dbbox().p1) and outer.dbbox().contains(inner.dbbox().p2)

    hits = sorted(((i.dbbox().area(), n) for n, i in linked.items() if i.dbbox().contains(at)))
    if hits:
        name = hits[0][1]
        layout = cell.layout()
        row = [name] if table is None or alone else abut.row_of(layout, cell, sidecar, table, name)
        rings = [o for o in others if all(inside(linked[n], o) for n in row)
                 and not any(inside(d, o) for n, d in linked.items() if n not in row)]
        rest = [n for n in row if n != name]
        what = name
        if rest:
            rings += [f for f in abut.fills_of(layout, cell, sidecar, set(row)) if f not in rings]
            what = "%s with the row it is abutted in (%s)" % (name, ", ".join(rest))
        elif rings:
            what = "%s with its guard ring" % name
        return name, rings + [linked[n] for n in rest], what
    holders = sorted((o for o in others if o.dbbox().contains(at)), key=lambda o: o.dbbox().area())
    for ring in holders:
        held = sorted(n for n, d in linked.items() if inside(d, ring))
        if held:
            cells = [o for o in others if o != ring and inside(o, ring)]
            companions = [ring] + cells + [linked[n] for n in held[1:]]
            return held[0], companions, "%s and %s" % (ring.cell.name, ", ".join(held))
    return None
