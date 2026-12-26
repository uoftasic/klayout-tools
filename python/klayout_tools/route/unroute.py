"""Unroute a connection (roadmap RTE-12): click a routed wire, and the stretch of routing between the two nearest
junctions goes, whatever order the branches were drawn in.

Unroute branch removes a whole branch, so it refuses (or takes too much) when a later branch landed on the one
clicked. This works on the routing's geometry instead of its branch tags:

1. The routing the clicked wire belongs to: the router-owned shapes (``branches.ownership``) connected to it, on
   the routing metals and the cuts between them. Device, block and hand-drawn metal is not taken, only noted.
2. Its metal is cut into pieces: the merged metal of each layer split into rectangles, and each rectangle split
   again wherever other metal touches it (a tee, a via pad, a pin), so a junction is a piece of its own.
3. The pieces and the cuts form a graph: pieces that touch on a layer, and a cut with the pieces it sits on above
   and below. The cuts of one layer change (a via array on a wide wire) are one node.
4. A **junction** is a piece with three or more neighbours (a tee, a via onto a trunk that runs both ways) or an
   **anchor**: touching metal that isn't the router's (a device or block pin, a hand-drawn wire) or carrying a
   port label. The clicked piece goes, then every piece left with one neighbour or none, repeatedly, except
   junctions and anchors: the stretch on both sides of the click, through layer changes along the way, back to
   the junctions.

The shapes are then cut to what is left (their branch and width properties kept), the cuts that went are deleted,
and the pieces it left behind that are under the minimum area grown as Grow small metal does (never metal drawn in
an instance, such as a device pad). One undo step in the GUI. Wiring with 45 degree stretches (RTE-20) is refused, as
the pieces are rectangles.

    from klayout_tools.route import unroute
    removed = unroute.connection(layout, cell, table, at)       # {layer name: um2 removed}
"""

from collections import defaultdict

import klayout.db as db

from klayout_tools.core import props

from .branches import ownership
from .maze import DEFAULT_LAYERS, Router, fix_min_area


class NoConnection(ValueError):
    pass


def _stack(layout, table, sidecar=None):
    """[(metal name, layer index)] bottom up, and [(cut name, layer index, lower k, upper k)] between them: the
    router's metals for this link (met4 too with an RTL block, ``schematic.check.routing_layers``)."""
    from klayout_tools.schematic.check import routing_layers
    names = routing_layers(sidecar, table) if sidecar else DEFAULT_LAYERS[table.name]
    metals = [(n, layout.find_layer(*table.layer(n))) for n in names]
    metals = [(n, li) for n, li in metals if li is not None]
    cut_of = {m: c for m, c, _, _ in table.stack}
    cuts = []
    for k, (name, _) in enumerate(metals[:-1]):
        cut = cut_of.get(name)
        li = layout.find_layer(*table.layer(cut)) if cut else None
        if li is not None:
            cuts.append((cut, li, k, k + 1))
    return metals, cuts


def _owned_component(cell, metals, cuts, seed_li, seed_shape):
    """The owned shapes connected to ``seed_shape`` through owned shapes: {layer index: [shape]}."""
    level = {li: 2 * k for k, (_, li) in enumerate(metals)}
    level.update({li: 2 * lo + 1 for _, li, lo, _ in cuts})
    found, todo, seen = defaultdict(list), [(seed_li, seed_shape)], set()
    while todo:
        li, shape = todo.pop()
        key = (li, str(shape.polygon), shape.property(props.ROUTE_BRANCH))
        if key in seen:
            continue
        seen.add(key)
        found[li].append(shape)
        box = shape.bbox()
        region = db.Region(shape.polygon)
        for other in level:
            if abs(level[other] - level[li]) > 1:
                continue
            for s in cell.shapes(other).each_touching(box):
                if ownership(s) is None or (other, str(s.polygon), s.property(props.ROUTE_BRANCH)) in seen:
                    continue
                r = db.Region(s.polygon)
                same = other == li
                if (same and not r.interacting(region).is_empty()) or (not same and not (r & region).is_empty()):
                    todo.append((other, s))
    return found


def _split(box, others):
    """``box`` cut across wherever one of ``others`` (Boxes) starts or ends touching it, along its long axis."""
    horizontal = box.width() >= box.height()
    lo, hi = (box.left, box.right) if horizontal else (box.bottom, box.top)
    cuts = {lo, hi}
    for o in others:
        if not o.touches(box):
            continue
        for v in ((o.left, o.right) if horizontal else (o.bottom, o.top)):
            if lo < v < hi:
                cuts.add(v)
    cuts = sorted(cuts)
    return [db.Box(a, box.bottom, b, box.top) if horizontal else db.Box(box.left, a, box.right, b)
            for a, b in zip(cuts, cuts[1:])]


def plan(layout, cell, table, at, sidecar=None, layer=None):
    """What ``connection`` would remove: ({metal layer index: Region}, [cut shapes]) for the wire at ``at`` (a
    DPoint) on ``layer`` (a metal name; default the highest routing metal with an owned shape there)."""
    metals, cuts = _stack(layout, table, sidecar)
    p = at.to_itype(layout.dbu)
    probe = db.Box(p, p)
    seed = None
    for name, li in reversed(metals):
        if layer is not None and name != layer:
            continue
        for s in cell.shapes(li).each_touching(probe):
            if ownership(s) is not None and s.polygon.inside(p):
                seed = (li, s)
                break
        if seed:
            break
    if seed is None:
        raise NoConnection("click a routed wire (one the Route tool drew, or made editable)")
    comp = _owned_component(cell, metals, cuts, *seed)
    if any(not s.polygon.is_rectilinear() for _, li in metals for s in comp.get(li, [])):
        raise NoConnection("this wiring has 45 degree stretches, which can't be taken out by connection: use Unroute "
                           "branch")
    dbu = layout.dbu
    regions = {li: db.Region([s.polygon for s in comp.get(li, [])]).merged() for _, li in metals}
    foreign = {}                                            # metal that isn't the router's: pins, devices, hand-drawn
    for _, li in metals:
        foreign[li] = []
        if regions[li].is_empty():
            continue
        it = cell.begin_shapes_rec_touching(li, regions[li].bbox().enlarged(1, 1))
        while not it.at_end():
            s = it.shape()
            if (s.is_box() or s.is_polygon() or s.is_path()) and not (
                    it.cell_index() == cell.cell_index() and ownership(s) is not None):
                foreign[li].append(s.polygon.transformed(it.trans()).bbox())
            it.next()
    # via sites: the cuts of one layer change together, with their pad footprint on the metal below and above
    sites = []                                              # (cut layer index, cut Region, {metal li: footprint Box})
    stack = {m: (lo, hi) for m, _, lo, hi in table.stack}
    for name, cli, lo, hi in cuts:
        cut_region = db.Region([s.polygon for s in comp.get(cli, [])]).merged()
        if cut_region.is_empty():
            continue
        space = int(round(table.um(name + "_s") / dbu)) if (name + "_s") in table.rules else 0
        e_lo, e_hi = stack[metals[lo][0]]
        enc = {metals[lo][1]: int(round(table.um(e_lo) / dbu)) if e_lo else 0,
               metals[hi][1]: int(round(table.um(e_hi) / dbu)) if e_hi else 0}
        for cluster in cut_region.sized(space // 2 + 1).merged().each():
            members = cut_region & db.Region(cluster)
            if members.is_empty():
                continue
            b = members.bbox()
            sites.append((cli, members, {li: b.enlarged(e + 1, e + 1) for li, e in enc.items()}))

    # metal pieces: the merged metal as rectangles, split where other metal or a pad footprint starts or ends
    pieces = []                                              # (metal li, Box)
    for _, li in metals:
        boxes = []
        for poly in regions[li].each():
            boxes += [tz.bbox() for tz in poly.decompose_trapezoids()]
        marks = list(foreign[li]) + [fp[li] for _, _, fp in sites if li in fp]
        for b in boxes:
            for piece in _split(b, boxes + marks):
                pieces.append((li, piece))
    # nodes: each via site (its cuts and the pieces inside its footprints), and every other piece
    node_of = {}
    nodes = []                                               # [{"pieces": [...], "cuts": Region or None}]
    for cli, members, fp in sites:
        nodes.append({"pieces": [], "cuts": (cli, members)})
    for idx, (li, box) in enumerate(pieces):
        home = next((k for k, (_, _, fp) in enumerate(sites) if li in fp and box.inside(fp[li])), None)
        if home is None:
            node_of[idx] = len(nodes)
            nodes.append({"pieces": [idx], "cuts": None})
        else:
            node_of[idx] = home
            nodes[home]["pieces"].append(idx)
    n = len(nodes)
    neigh = [set() for _ in range(n)]
    by_layer = defaultdict(list)
    for idx, (li, box) in enumerate(pieces):
        by_layer[li].append(idx)
    for li, members in by_layer.items():
        for a_i, a in enumerate(members):
            for b in members[a_i + 1:]:
                na, nb = node_of[a], node_of[b]
                if na != nb and _shares_edge(pieces[a][1], pieces[b][1]):
                    neigh[na].add(nb)
                    neigh[nb].add(na)

    # anchors: touching metal that isn't this routing's, or holding a port label
    labels = _port_label_points(layout, cell, table, sidecar)
    anchor = [False] * n
    for li, boxes in foreign.items():
        for f in boxes:                 # the pieces the routing lands with on it; else the ones that only abut it
            over = [idx for idx in by_layer.get(li, ()) if (pieces[idx][1] & f).area() > 0]
            for idx in over or [idx for idx in by_layer.get(li, ()) if _shares_edge(pieces[idx][1], f)]:
                anchor[node_of[idx]] = True
    for idx, (li, box) in enumerate(pieces):
        if any(box.contains(q) for q in labels.get(li, ())):
            anchor[node_of[idx]] = True
    junction = [anchor[j] or len(neigh[j]) >= 3 for j in range(n)]

    start = next((node_of[idx] for idx, (li, box) in enumerate(pieces) if li == seed[0] and box.contains(p)), None)
    if start is None:
        raise NoConnection("no routing piece at the click")
    if anchor[start]:
        raise NoConnection("that is where the wire lands on a pin: click the wire away from it")
    gone = {start}
    live = [set(s) for s in neigh]
    for m in live[start]:
        live[m].discard(start)
    changed = True
    while changed:
        changed = False
        for j in range(n):
            if j in gone or junction[j] or len(live[j]) > 1 or not any(m in gone for m in neigh[j]):
                continue                        # a dead end elsewhere, untouched by this cut, stays (Remove stubs)
            gone.add(j)
            for m in live[j]:
                live[m].discard(j)
            live[j] = set()
            changed = True
    # a via site left joining routing on one layer only (the stretch came down onto a trunk through it): its cuts
    # and its pad on the other layer serve nothing now, so they go too; its pad on the trunk's layer stays
    partial = {}
    for j, node in enumerate(nodes):
        if node["cuts"] is None or j in gone or anchor[j] or not any(m in gone for m in neigh[j]):
            continue
        layers = {pieces[nodes[m]["pieces"][0]][0] for m in live[j] if nodes[m]["pieces"]}
        if len(layers) <= 1:
            partial[j] = layers
    removed = defaultdict(db.Region)
    cut_shapes = []
    for j, keep in partial.items():
        for idx in nodes[j]["pieces"]:
            li, box = pieces[idx]
            if li not in keep:
                removed[li].insert(box)
        cli, members = nodes[j]["cuts"]
        cut_shapes += [(cli, s) for s in comp.get(cli, []) if not (db.Region(s.polygon) & members).is_empty()]
    for j in gone:
        for idx in nodes[j]["pieces"]:
            li, box = pieces[idx]
            removed[li].insert(box)
        if nodes[j]["cuts"] is not None:
            cli, members = nodes[j]["cuts"]
            cut_shapes += [(cli, s) for s in comp.get(cli, []) if not (db.Region(s.polygon) & members).is_empty()]
    return {li: r.merged() for li, r in removed.items()}, cut_shapes


def _shares_edge(a, b):
    """Two boxes that touch along a stretch of edge (not only at a corner)."""
    x = min(a.right, b.right) - max(a.left, b.left)
    y = min(a.top, b.top) - max(a.bottom, b.bottom)
    return (x > 0 and y >= 0) or (y > 0 and x >= 0)


def _port_label_points(layout, cell, table, sidecar):
    """{metal layer index: [Point]} of the schematic ports' labels in ``cell``."""
    ports = set((sidecar or {}).get("ports") or ())
    out = defaultdict(list)
    if not ports:
        return out
    for metal, ld in table.label.items():
        li = layout.find_layer(*ld)
        mi = layout.find_layer(*table.layer(metal))
        if li is None or mi is None:
            continue
        for s in cell.shapes(li).each():
            if s.is_text() and s.text.string in ports:
                out[mi].append(db.Point(s.text.trans.disp.x, s.text.trans.disp.y))
    return out


def connection(layout, cell, table, at, sidecar=None, layer=None, grow=True):
    """Remove the stretch of routing at ``at`` between its two nearest junctions (``plan``) from ``cell``; the
    caller wraps it in an undo transaction. Returns {metal name: um2 removed}."""
    removed, cut_shapes = plan(layout, cell, table, at, sidecar, layer)
    names = {li: n for n, li in _stack(layout, table, sidecar)[0]}
    out = {}
    for li, region in removed.items():
        if region.is_empty():
            continue
        out[names[li]] = region.area() * layout.dbu ** 2
        for s in list(cell.shapes(li).each_touching(region.bbox())):
            if ownership(s) is None:
                continue
            mine = db.Region(s.polygon)
            if (mine & region).is_empty():
                continue
            props = dict(s.properties() or {})
            left = mine - region
            s.delete()
            for poly in left.each():
                cell.shapes(li).insert(db.PolygonWithProperties(poly, props))
    # where the stretch was: removed metal on its own layer, removed cuts on every metal (they leave pads behind)
    seed = db.Region()
    for _, s in cut_shapes:
        if s.is_valid():
            seed.insert(s.polygon)
            s.delete()
    if grow and out:
        near = {names[li]: (region + seed).sized(1) for li, region in removed.items() if li in names}
        for name in names.values():
            near.setdefault(name, seed.sized(1))
        fix_min_area(Router(layout, cell, table), near=near)
    return out
