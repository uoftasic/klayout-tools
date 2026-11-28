"""Plan a routed instance move on a copy of the layout before editing the live cell."""

from collections import defaultdict
from dataclasses import dataclass, field, replace

import klayout.db as db

from sdl.check import port_terminals
from sdl.importer import instances_by_name
from sdl.terminals import Terminal, inside_point

from .branches import UnrouteError, ownership, removable_shapes
from .maze import NoRoute, Router, net_terminals


@dataclass
class MovePlan:
    transform: object
    routes: list
    removed: list = field(default_factory=list)

    def insert(self, layout, cell, table, instance):
        for shape in self.removed:
            shape.delete()
        instance.cplx_trans = self.transform
        for route in self.routes:
            route.insert(layout, cell, table)


def _cluster(router, term):
    region = router.regions.get(term.layer)
    return router.l2n.probe_net(region, term.at) if region is not None else None


def _routing_contacts(router, instance, clusters):
    """Find points where the device's terminal clusters meet owned top-level routing."""
    found, owners = defaultdict(dict), defaultdict(set)
    for layer in router.layers:
        li = router.ly.find_layer(*router.T.layer(layer.name))
        if li is None:
            continue
        own_cell = db.Region(instance.cell.begin_shapes_rec(li)).transformed(instance.cplx_trans)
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
        if any(str(ep) not in known for ep in new.space_check(layer.s, False, metric).each()):
            raise NoRoute("the placement would introduce a %s spacing violation" % layer.name)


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


def plan_move(layout, cell, sidecar, table, instance_name, delta, leave_open=False):
    """Plan a translation in database units. A failure leaves the live layout untouched."""
    instances = instances_by_name(cell)
    instance = instances.get(instance_name)
    if instance is None or instance_name not in sidecar["instances"]:
        raise NoRoute("pick a linked device in the active cell")
    transform = db.ICplxTrans(db.Trans(delta)) * instance.cplx_trans
    if delta == db.Vector():
        return MovePlan(transform, [])
    square_metals = ("met1",) if table.name == "sky130A" else ()
    before = Router(layout, cell, table, square_metals=square_metals)
    old_box, new_box = instance.bbox(), instance.bbox().moved(delta)
    for other in cell.each_inst():
        if other != instance and (new_box & other.bbox()).area() > (old_box & other.bbox()).area():
            raise NoRoute("the device would overlap another instance")

    terms = net_terminals(layout, cell, sidecar, table)
    for port in port_terminals(layout, cell, set(sidecar.get("ports", ())), table):
        terms.setdefault(port.name, []).append(port)
    probes = [(name, term) for name, items in terms.items() for term in items]
    moved = [i for i, (_, term) in enumerate(probes) if term.instance == instance_name]
    if not moved:
        raise NoRoute("the device has no schematic terminals to check")
    before_groups, moving_clusters = defaultdict(list), {}
    for i, (_, term) in enumerate(probes):
        cluster = _cluster(before, term)
        if cluster is not None:
            before_groups[cluster.cluster_id].append(i)
            if term.instance == instance_name:
                moving_clusters[cluster.cluster_id] = cluster
    contacts, owners = _routing_contacts(before, instance, moving_clusters) if not leave_open else ({}, {})
    translated = delta.to_dtype(layout.dbu)
    moved_probes = [replace(term, at=term.at + translated) if term.instance == instance_name else term
                    for _, term in probes]
    old_shorts = _shorts(before_groups, probes)

    def solve(remove=()):
        scratch = layout.dup()
        top = scratch.cell(cell.cell_index())
        affected = old_box + new_box
        for key in remove:
            for shape in removable_shapes(scratch, top, key):
                affected += shape.bbox()
                shape.delete()
        instances_by_name(top)[instance_name].cplx_trans = transform
        router = Router(scratch, top, table, square_metals=square_metals)
        routes = []
        for cluster_id, anchors in contacts.items():
            members = before_groups[cluster_id]
            names = {probes[i][0] for i in members}
            if len(names) != 1:
                raise NoRoute("resolve the short on the device before moving it")
            name = names.pop()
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

        after_groups, after_ids = defaultdict(list), {}
        for i, term in enumerate(moved_probes):
            cluster = _cluster(router, term)
            if cluster is not None:
                after_groups[cluster.cluster_id].append(i)
                after_ids[i] = cluster.cluster_id
        if _shorts(after_groups, probes) - old_shorts:
            raise NoRoute("the placement would short two schematic nets")
        if not leave_open:
            for members in before_groups.values():
                if len(members) > 1 and (len({after_ids.get(i) for i in members}) > 1 or members[0] not in after_ids):
                    raise NoRoute("the move would open an existing connection on " + probes[members[0]][0])
        for route in routes:
            for region in route.shapes.values():
                affected += region.bbox()
        _check_spacing(before, router, old_box, affected, delta)
        return routes

    try:
        return MovePlan(transform, solve())
    except NoRoute:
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
        if not removable:
            raise
        return MovePlan(transform, solve(removable), [shape for shapes in removable.values() for shape in shapes])
