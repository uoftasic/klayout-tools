"""Opens and shorts: the layout's connectivity against the schematic's.

Expected: the sidecar (``importer.sidecar``) gives each instance terminal's net.
Observed: ``LayoutToNetlist`` over the PDK's conductors and cuts
(``pdk_rules``: CONDUCTORS, CONNECT, TOUCH; the gate layer's diffusion is cut by
poly so source and drain stay apart), probed at each terminal.

* **open**: one net's terminals sit in more than one extracted cluster; flight
  lines join the clusters by a minimum spanning tree over their closest
  routing access points (k - 1 lines for k clusters);
* **short**: one cluster holds terminals of two or more nets;
* **floating**: a terminal on no conductor at all.

Top-level texts on a metal's label layer whose string is a port name count as
terminals of that net. Bulk terminals are left out unless the device has a tap.
"""

from dataclasses import dataclass, field

import klayout.db as db

from pdk_rules import ROUTING_LAYERS

from .terminals import Terminal, inside_point, terminals as find_terminals


@dataclass
class Result:
    terminals: int = 0
    nets: int = 0
    opens: dict = field(default_factory=dict)      # net -> [(DPoint, DPoint)] flight lines
    pairs: dict = field(default_factory=dict)      # net -> [(Terminal, Terminal)]: the ends of each flight line
    shorts: list = field(default_factory=list)     # [sorted net names]
    floating: list = field(default_factory=list)   # [Terminal]
    placement: list = field(default_factory=list)  # [(device, message, DBox)]: rooms (sdl.rooms), a warning
    short_regions: list = field(default_factory=list)  # terminal bounds per shorted cluster, parallel to shorts
    unavailable: list = field(default_factory=list)    # [Terminal]: open pieces with no usable routing access

    @property
    def clean(self):
        return not (self.opens or self.shorts or self.floating)

    def summary(self):
        text = "%d terminals on %d nets: %d open (%d flight lines), %d short, %d floating" % (
            self.terminals, self.nets, len(self.opens), sum(len(v) for v in self.opens.values()), len(self.shorts),
            len(self.floating))
        if self.unavailable:
            text += ", %d without routing access" % len(self.unavailable)
        if self.placement:
            text += "; %d devices outside their room or in another" % len(self.placement)
        return text


def extract(layout, top, table):
    """(LayoutToNetlist, {layer name: Region}) over the PDK's conductor stack, flat.

    The regions are not merged up front: LayoutToNetlist joins overlapping shapes itself, booleans merge their
    operands, and merging the device cells' contact and via arrays was a third of the check. Callers that walk
    a region's polygons merge first (``each_merged``, ``.merged()``).

    Flat on purpose: hierarchical (deep) extraction would be faster, but ``probe_net`` then returns the net of
    the device cell, the same one for every copy of that cell, so unconnected copies would look connected."""
    def region(name):
        li = layout.find_layer(*table.layer(name))
        return db.Region(top.begin_shapes_rec(li)) if li is not None else db.Region()

    names = set(table.conductors) | {c for _, c, _ in table.connect}
    regions = {n: region(n) for n in names if n in table.layers}
    for layer, marker in table.cut_out:          # resistor bodies, cuts on a MIM top plate
        if layer in regions and marker in table.layers:
            regions[layer] = regions[layer] - region(marker)
    diff, poly = table.gate
    regions["sd"] = regions[diff] - regions[poly]
    del regions[diff]
    return netlist(top.name, layout.dbu, regions, table), regions


def netlist(name, dbu, regions, table):
    """A LayoutToNetlist extracted over ``regions`` ({layer name: Region}, diffusion as ``sd``), connected by the
    PDK's cuts and touching layers."""
    diff = table.gate[0]
    l2n = db.LayoutToNetlist(name, dbu)
    for n, r in regions.items():
        l2n.register(r, n)
        l2n.connect(r)
    rename = (lambda n: "sd" if n == diff else n)
    for a, cut, b in table.connect:
        a, b = rename(a), rename(b)
        if a in regions and cut in regions and b in regions:
            l2n.connect(regions[a], regions[cut])
            l2n.connect(regions[cut], regions[b])
    for a, b in table.touch:
        a, b = rename(a), rename(b)
        if a in regions and b in regions:
            l2n.connect(regions[a], regions[b])
    l2n.extract_netlist()
    return l2n


def port_terminals(layout, top, ports, table):
    """Top-level texts naming a port, on a metal's label layer, as terminals."""
    out = []
    for metal, ld in table.label.items():
        li = layout.find_layer(*ld)
        if li is None:
            continue
        for sh in top.shapes(li).each():
            if sh.is_text() and sh.text.string in ports:
                p = sh.dtext.position()
                out.append(Terminal(None, sh.text.string, metal, p, db.DBox(p, p), pin=True))
    return out


def _wire_fits(metal, width, centre):
    """Test the wire's full square end in integer coordinates at twice layout resolution."""
    x, y = round(2 * centre.x), round(2 * centre.y)
    end = db.Region(db.Box(x - width, y - width, x + width, y + width))
    return (end - metal.transformed(db.ICplxTrans(2, 0, False, 0, 0))).is_empty()


def _wire_fit_boxes(metal, width, dbu):
    """Candidate wire centres on pads and tracks. Compact dimensions use their midpoint."""
    boxes = []
    half = width / 2
    for poly in metal.each_merged():
        for part in poly.decompose_trapezoids():
            if part.is_box():
                b = part.bbox()
                if min(b.width(), b.height()) < width:
                    continue
                x0, x1 = b.left + half, b.right - half
                y0, y1 = b.bottom + half, b.top - half
                if x1 - x0 <= 4 * width:
                    x0 = x1 = (x0 + x1) / 2
                if y1 - y0 <= 4 * width:
                    y0 = y1 = (y0 + y1) / 2
                boxes.append(db.DBox(x0 * dbu, y0 * dbu, x1 * dbu, y1 * dbu))
            else:
                p = inside_point(part, 1)
                if _wire_fits(db.Region(part), width, p):
                    p = db.DPoint(p.x * dbu, p.y * dbu)
                    boxes.append(db.DBox(p, p))
    return boxes


def _closest_between_boxes(a, b):
    """Closest points (p in a, q in b) and squared distance, centring overlapping intervals."""
    if a.right < b.left:
        ax, bx = a.right, b.left
    elif b.right < a.left:
        ax, bx = a.left, b.right
    else:
        ax = bx = (max(a.left, b.left) + min(a.right, b.right)) / 2
    if a.top < b.bottom:
        ay, by = a.top, b.bottom
    elif b.top < a.bottom:
        ay, by = a.bottom, b.top
    else:
        ay = by = (max(a.bottom, b.bottom) + min(a.top, b.top)) / 2
    dx, dy = ax - bx, ay - by
    return dx * dx + dy * dy, db.DPoint(ax, ay), db.DPoint(bx, by)


def _closest_pair(boxes_a, boxes_b):
    """Best (dist_sq, DPoint p on a, DPoint q on b) with deterministic tie-break."""
    best = None
    for a in boxes_a:
        for b in boxes_b:
            d2, p, q = _closest_between_boxes(a, b)
            cand = (d2, p.x, p.y, q.x, q.y)
            if best is None or cand < best[0]:
                best = (cand, p, q)
    return best[0][0], best[1], best[2]


def _term_key(t):
    return (t.instance or "", t.name, round(t.at.x, 6), round(t.at.y, 6))


def _mst(clusters):
    """Flight lines joining clusters [(terms, boxes)]: Prim's algorithm using accessible endpoint distances.
    Returns [(Terminal a, Terminal b, DPoint p, DPoint q)]."""
    def gap(ca, cb):
        ta, ba = ca
        tb, bb = cb
        d2, p, q = _closest_pair(ba, bb)
        sa = min(ta, key=lambda t: (t.at.distance(p),) + _term_key(t))
        sb = min(tb, key=lambda t: (t.at.distance(q),) + _term_key(t))
        return (d2, p.x, p.y, q.x, q.y, _term_key(sa), _term_key(sb)), sa, sb, p, q

    frontier = {i: gap(clusters[0], cluster) for i, cluster in enumerate(clusters[1:], 1)}
    lines = []
    while frontier:
        i = min(frontier, key=lambda j: frontier[j][0])
        _, sa, sb, p, q = frontier.pop(i)
        lines.append((sa, sb, p, q))
        for j in frontier:
            candidate = gap(clusters[i], clusters[j])
            if candidate[0] < frontier[j][0]:
                frontier[j] = candidate
    return lines


def check(layout, top, sidecar, table):
    terms = find_terminals(layout, top, sidecar, table)
    ports = set(sidecar.get("ports", []))
    nets_of = {}
    for t in terms:
        spec = sidecar["instances"][t.instance]
        net = spec["terminals"].get(t.name)
        if net is not None:
            nets_of[id(t)] = net
    terms = [t for t in terms if id(t) in nets_of]
    for t in port_terminals(layout, top, ports, table):
        nets_of[id(t)] = t.name
        terms.append(t)
    from . import abstract
    l2n, regions = abstract.extract(layout, top, table)       # placed cells as cached abstracts (sdl.abstract)
    res = Result(terminals=len(terms))
    extracted = {}
    cluster_of = {}
    for t in terms:
        reg = regions.get(t.layer)
        net = l2n.probe_net(reg, t.at) if reg is not None else None
        if net is None:
            res.floating.append(t)
            continue
        cluster_of[id(t)] = net.cluster_id
        extracted[net.cluster_id] = net
    by_net, by_cluster = {}, {}
    for t in terms:
        if id(t) not in cluster_of:
            continue
        by_net.setdefault(nets_of[id(t)], {}).setdefault(cluster_of[id(t)], []).append(t)
        by_cluster.setdefault(cluster_of[id(t)], set()).add(nets_of[id(t)])
    res.nets = len(by_net)
    dbu = layout.dbu
    routing_widths = {layer: round(table.width_space(layer)[0] / dbu)
                      for layer in ROUTING_LAYERS.get(table.name, ()) if layer in regions}
    top_regions = {}
    cluster_metals = {}

    def endpoints(cid, cluster_terms):
        if cid not in cluster_metals:
            cluster_metals[cid] = {layer: l2n.shapes_of_net(extracted[cid], regions[layer], True)
                                   for layer in routing_widths}
        metals = cluster_metals[cid]
        boxes = []
        for t in cluster_terms:
            if not t.pin or t.layer not in metals:
                continue
            metal, width = metals[t.layer], routing_widths[t.layer]
            if _wire_fits(metal, width, db.DPoint(t.at.x / dbu, t.at.y / dbu)):
                boxes.append(db.DBox(t.at, t.at))
            elif t.instance:
                boxes.extend(_wire_fit_boxes(metal & db.Region(t.box.to_itype(dbu)), width, dbu))

        # Unlabelled devices expose all of their extracted metal. For a piece with
        # explicit instance pins, expose the pins and any routes in the parent.
        use_parent = any(t.pin and t.instance for t in cluster_terms) or all(t.pin for t in cluster_terms)
        for layer, metal in metals.items():
            if metal.is_empty():
                continue
            if use_parent:
                if layer not in top_regions:
                    li = layout.find_layer(*table.layer(layer))
                    top_regions[layer] = db.Region(top.shapes(li)) if li is not None else db.Region()
                metal = metal & top_regions[layer]
            boxes.extend(_wire_fit_boxes(metal, routing_widths[layer], dbu))
        return boxes

    for net, clusters in sorted(by_net.items()):
        if len(clusters) > 1:
            items = []
            for cid, cterms in sorted(clusters.items(), key=lambda kv: min(_term_key(t) for t in kv[1])):
                boxes = endpoints(cid, cterms)
                if not boxes:
                    res.unavailable.extend(cterms)
                    boxes = [db.DBox(t.at, t.at) for t in cterms]
                items.append((cterms, boxes))
            mst = _mst(items)
            res.pairs[net] = [(sa, sb) for sa, sb, _, _ in mst]
            res.opens[net] = [(p, q) for _, _, p, q in mst]
    shorted = {cid: db.DBox() for cid, nets in by_cluster.items() if len(nets) > 1}
    for t in terms:
        cid = cluster_of.get(id(t))
        if cid in shorted:
            shorted[cid] += t.box
    for names, cid in sorted((sorted(by_cluster[cid]), cid) for cid in shorted):
        res.shorts.append(names)
        res.short_regions.append(shorted[cid])
    if sidecar.get("rooms"):
        from . import rooms
        res.placement = rooms.placement(layout, top, sidecar)
    return res


def to_rdb(res, top_name, dbu=0.001, r=None):
    """A ReportDatabase (``r``, or a new one) with one category per open net, short and floating terminal."""
    if r is None:
        import klayout.rdb as rdb
        r = rdb.ReportDatabase("SDL connectivity")
    r.description = "SDL connectivity"
    cell = r.create_cell(top_name)
    for net, lines in res.opens.items():
        cat = r.create_category("open %s" % net)
        for p, q in lines:
            r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(db.DEdge(p, q))
    for nets, box in zip(res.shorts, res.short_regions):
        cat = r.create_category("short %s" % " / ".join(nets))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for t in res.floating:
        cat = r.create_category("floating %s.%s" % (t.instance, t.name))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(t.box)
    for t in res.unavailable:
        name = "%s.%s" % (t.instance, t.name) if t.instance else t.name
        cat = r.create_category("no routing access " + name)
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(db.DBox(t.at, t.at).enlarged(0.15, 0.15))
    for name, msg, box in res.placement:
        cat = r.create_category("placement %s %s" % (name, msg))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    return r
