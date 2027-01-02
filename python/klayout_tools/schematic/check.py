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

A transistor wired with source and drain the other way round is neither (``source_drain``).

Top-level texts on a metal's label layer whose string is a port name count as
terminals of that net. Bulk terminals are left out unless the device has a tap.
"""

from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.core import limits
from klayout_tools.pdk import ROUTING_LAYERS

from .terminals import Terminal, inside_point, placed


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
    missing_rooms: list = field(default_factory=list)  # room paths in the sidecar but not in the layout, a warning
    parameters: list = field(default_factory=list)     # [(instance, {param: (drawn, schematic)}, DBox)], a warning
    constraints: list = field(default_factory=list)    # [(group, message, DBox or None)]: the constraint file (MAT-2)
    rings: list = field(default_factory=list)          # [(cell name, DBox, net or None)]: guard rings tied to no net
    well_groups: list = field(default_factory=list)    # [(name, reason, DBox)]: stale shared wells and taps
    abutments: list = field(default_factory=list)      # [(a, b, reason, DBox)]: recorded abutments that no longer
    #                                                    hold (schematic.abut, PLC-3), a warning
    untapped: list = field(default_factory=list)        # [(instance, DBox)]: standard cells in a row with no well tap
    #                                                    (schematic.stdcells.untapped): their wells float
    swapped: list = field(default_factory=list)         # [(instance, DBox)]: transistors wired with source and drain
    #                                                    the other way round (schematic.source_drain), no error
    blocks: list = field(default_factory=list)          # [(block cell, its Result)]: placed blocks whose own check
    #                                                    is not clean (Session.check), which the top's check can't
    #                                                    see: it takes a block by its port labels

    @property
    def clean(self):
        return not (self.opens or self.shorts or self.floating or self.rings or self.well_groups or self.untapped
                    or self.blocks)

    def summary(self):
        text = "%d terminals on %d nets: %d open (%d flight lines), %d short, %d floating" % (
            self.terminals, self.nets, len(self.opens), sum(len(v) for v in self.opens.values()), len(self.shorts),
            len(self.floating))
        if self.unavailable:
            text += ", %d without routing access" % len(self.unavailable)
        if self.rings:
            text += ", %d floating guard ring%s" % (len(self.rings), "s" if len(self.rings) > 1 else "")
        if self.well_groups:
            text += ", %d stale shared well or tap findings" % len(self.well_groups)
        if self.untapped:
            text += ", %d standard cell%s in a row without a well tap" % (len(self.untapped),
                                                                          "s" if len(self.untapped) > 1 else "")
        for name, res in self.blocks:
            text += "; block %s: %s" % (name, res.summary())
        if self.placement:
            text += "; %d devices outside their room or in another" % len(self.placement)
        if self.abutments:
            text += "; %d abutments broken" % len(self.abutments)
        if self.parameters:
            text += "; %d devices drawn with other parameters than the schematic's" % len(self.parameters)
        if self.swapped:
            names = [n for n, _ in self.swapped]
            text += "; %s wired with source and drain swapped, which LVS accepts" % (
                ", ".join(names) if len(names) < 4 else "%d devices" % len(names))
        if self.constraints:
            text += "; %d constraint findings" % len(self.constraints)
        if self.missing_rooms:
            text += ("; rooms %s missing from the layout (the sidecar lists them without an outline: an older layout"
                     " saved by Magic, or an edited sidecar. Update from the schematic to redraw them)"
                     % ", ".join(self.missing_rooms))
        return text


def conductors(layout, top, table):
    """{layer name: Region} of the PDK's conductors and cuts, flat, without the device bodies that are not wires."""
    def region(name):
        li = layout.find_layer(*table.layer(name))
        return db.Region(top.begin_shapes_rec(li)) if li is not None else db.Region()

    names = set(table.conductors) | {c for _, c, _ in table.connect}
    regions = {n: region(n) for n in names if n in table.layers}
    for layer, marker in table.cut_out:          # resistor bodies, cuts on a MIM top plate
        if layer in regions and marker in table.layers:
            regions[layer] = regions[layer] - region(marker)
    return regions


def extract(layout, top, table):
    """(LayoutToNetlist, {layer name: Region}) over the PDK's conductor stack, flat.

    The regions are not merged up front: LayoutToNetlist joins overlapping shapes itself, booleans merge their
    operands, and merging the device cells' contact and via arrays was a third of the check. Callers that walk
    a region's polygons merge first (``each_merged``, ``.merged()``).

    Flat on purpose: hierarchical (deep) extraction would be faster, but ``probe_net`` then returns the net of
    the device cell, the same one for every copy of that cell, so unconnected copies would look connected."""
    regions = conductors(layout, top, table)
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

    def add(x0, x1, y0, y1):
        if x1 - x0 <= 4 * width:
            x0 = x1 = (x0 + x1) / 2
        if y1 - y0 <= 4 * width:
            y0 = y1 = (y0 + y1) / 2
        boxes.append(db.DBox(x0 * dbu, y0 * dbu, x1 * dbu, y1 * dbu))

    for poly in metal.each_merged():
        if not poly.is_rectilinear():               # a wire with 45 degree stretches: wherever its end square fits
            inner = width // 2 - 1
            outside = db.Region(poly.bbox().enlarged(width, width)) - db.Region(poly)
            fits = db.Region(poly) - outside.minkowski_sum(db.Box(-inner, -inner, inner, inner))
            for part in (part for p in fits.each() for part in p.decompose_trapezoids()):
                b = part.bbox()
                add(b.left, b.right, b.bottom, b.top)
            continue
        for part in poly.decompose_trapezoids():
            b = part.bbox()
            if min(b.width(), b.height()) >= width:
                add(b.left + half, b.right - half, b.bottom + half, b.top - half)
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


def anchor_key(inst):
    """A name for a non-device instance: its cell and placement."""
    d = inst.cplx_trans.disp
    return "~%s@%d,%d" % (inst.cell.name, d.x, d.y)


def cell_anchors(layout, top, sidecar, table):
    """[(instance, [Terminal])]: for every instance that is not a schematic device (a GUARD_RING, a hand-placed
    cell), a terminal on each piece of its metal, its instance ``anchor_key``. Such a cell is tied to a net by
    routing the schematic doesn't show (a ring's tie to VDD)."""
    from .importer import instance_name
    out = []
    metals = [m for m in table.label if layout.find_layer(*table.layer(m)) is not None]
    for inst in top.each_inst():
        name = instance_name(inst)
        if name and name in sidecar.get("instances", {}):
            continue
        found = []
        for metal in metals:
            li = layout.find_layer(*table.layer(metal))
            region = db.Region(inst.cell.begin_shapes_rec(li)).transformed(inst.cplx_trans).merged()
            for poly in region.each():
                at = inside_point(poly, layout.dbu)
                found.append(Terminal(anchor_key(inst), "anchor", metal, at, db.DBox(at, at)))
        if found:
            out.append((inst, found))
    return out


def is_ring(inst):
    """A guard ring: a GUARD_RING PCell, or a plain cell named like one (older layouts drew ring_0, res_ring)."""
    return inst.cell.basic_name() == "GUARD_RING" or "ring" in inst.cell.name.lower()


def ring_net(layout, top, sidecar, inst):
    """The net a ring should be on: the body net of the schematic devices inside it, when they agree."""
    from .importer import instances_by_name
    box = inst.dbbox()
    nets = {sidecar["instances"][n]["terminals"].get("B") for n, i in instances_by_name(top).items()
            if n in sidecar["instances"] and box.contains(i.dbbox().p1) and box.contains(i.dbbox().p2)}
    nets.discard(None)
    return nets.pop() if len(nets) == 1 else None



def routing_layers(sidecar, table, layout=None):
    """The metals the router and the flight lines use: the PDK's ``ROUTING_LAYERS``, then up the stack to the
    highest metal a linked device's terminal needs: the next metal up when the link holds an RTL block, whose
    supply pins and power straps are on it (met4 on sky130A, RTL-6), and a MIM capacitor's top-plate metal
    (the table's ``mim_top``: met4 for sky130A's cap_mim_m3_1). With ``layout``, only up to its highest allowed
    metal (``core.limits``); the router applies that limit itself."""
    layers = list(ROUTING_LAYERS.get(table.name, ()))
    if not layers:
        return layers
    metals = [entry[0] for entry in table.stack]
    if layers[-1] not in metals:
        return layers
    top = metals.index(layers[-1])
    for spec in (sidecar.get("instances") or {}).values():
        spec = spec or {}
        if "rtl" in spec:
            top = max(top, min(metals.index(layers[-1]) + 1, len(metals) - 1))
        metal = table.mim_metal(spec.get("cell"), spec.get("params"))
        if metal in metals:
            top = max(top, metals.index(metal))
    layers += metals[metals.index(layers[-1]) + 1:top + 1]
    return layers if layout is None else limits.allowed(layout, table, layers)


def check(layout, top, sidecar, table, constraints=None, swapped=None, extracted=None, known=None):
    """Opens, shorts, floating terminals and the rest of ``Result`` of ``top`` against its schematic link; with
    ``constraints`` (``schematic.constraints.Constraints``) also the constraint checker's findings (MAT-2,
    ``matching.checker`` through ``extensions``). ``swapped``: the transistors to take as wired with source and drain
    swapped, instead of reading them from the wiring (``source_drain``).

    ``extracted``: (LayoutToNetlist, {layer: Region}) of ``top`` as it is, when the caller has one. ``known``: a dict the
    caller keeps while it only adds wires to ``top`` (Route all): only the terminals, opens and flight lines are filled
    in, and those of a net without a new wire are taken from the last call."""
    from . import abstract, source_drain
    l2n, regions = extracted or abstract.extract(layout, top, table)    # placed cells as cached abstracts (sdl.abstract)
    terms = known.get("placed") if known is not None else None
    if terms is None:
        terms = placed(layout, top, sidecar, table)
        if known is not None:
            known["placed"] = terms
    if swapped is None:
        swapped = source_drain.swapped(layout, top, sidecar, table, terms, (l2n, regions))
    terms = source_drain.turn(terms, swapped)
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
    res = Result(terminals=len(terms))
    if swapped:
        from .importer import instances_by_name
        res.swapped = sorted((n, i.dbbox()) for n, i in instances_by_name(top).items() if n in swapped)
    found = {}
    cluster_of = {}
    for t in terms:
        reg = regions.get(t.layer)
        net = l2n.probe_net(reg, t.at) if reg is not None else None
        if net is None:
            res.floating.append(t)
            continue
        cluster_of[id(t)] = net.cluster_id
        found[net.cluster_id] = net
    by_net, by_cluster = {}, {}
    for t in terms:
        if id(t) not in cluster_of:
            continue
        by_net.setdefault(nets_of[id(t)], {}).setdefault(cluster_of[id(t)], []).append(t)
        by_cluster.setdefault(cluster_of[id(t)], set()).add(nets_of[id(t)])
    res.nets = len(by_net)
    dbu = layout.dbu
    routing_widths = {layer: round(table.width_space(layer)[0] / dbu)
                      for layer in routing_layers(sidecar, table, layout) if layer in regions}
    top_regions = {}
    cluster_metals = {}

    def endpoints(cid, cluster_terms):
        if cid not in cluster_metals:
            cluster_metals[cid] = {layer: l2n.shapes_of_net(found[cid], regions[layer], True)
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
            pieces = None
            if known is not None:
                pieces = swapped, frozenset((cid, getattr(l2n, "wires", lambda _: 0)(found[cid])) for cid in clusters)
                before = known.get(("lines", net))
                if before is not None and before[0] == pieces:
                    _, res.pairs[net], res.opens[net], lost = before
                    res.unavailable.extend(lost)
                    continue
            lost = len(res.unavailable)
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
            if known is not None:
                known["lines", net] = pieces, res.pairs[net], res.opens[net], res.unavailable[lost:]
    if known is not None:
        return res
    shorted = {cid: db.DBox() for cid, nets in by_cluster.items() if len(nets) > 1}
    for t in terms:
        cid = cluster_of.get(id(t))
        if cid in shorted:
            shorted[cid] += t.box
    for names, cid in sorted((sorted(by_cluster[cid]), cid) for cid in shorted):
        res.shorts.append(names)
        res.short_regions.append(shorted[cid])
    # a guard ring whose metal reaches no schematic net (its tie lost in a resize or a move)
    tied = {cid for cid, nets in by_cluster.items() if nets}
    for inst, anchors in cell_anchors(layout, top, sidecar, table):
        if not is_ring(inst):
            continue
        clusters = set()
        for t in anchors:
            reg = regions.get(t.layer)
            net = l2n.probe_net(reg, t.at) if reg is not None else None
            if net is not None:
                clusters.add(net.cluster_id)
        if not clusters & tied:
            res.rings.append((inst.cell.basic_name(), inst.dbbox(), ring_net(layout, top, sidecar, inst)))
    from . import stdcells
    res.untapped = stdcells.untapped(layout, top, sidecar, table.name)
    from .debug import parameter_differences
    from . import well_groups
    _, res.well_groups = well_groups.state(top, sidecar)
    res.parameters = parameter_differences(layout, top, sidecar)
    if sidecar.get("rooms"):
        from . import rooms
        res.placement = rooms.placement(layout, top, sidecar)
        res.missing_rooms = rooms.missing(layout, top, sidecar)
    from . import abut
    if abut.records(top, sidecar):
        from .importer import instances_by_name
        insts = instances_by_name(top)
        for a, b, why in abut.broken(layout, top, sidecar, table):
            box = db.DBox()
            for n in (a, b):
                if n in insts:
                    box += insts[n].dbbox()
            res.abutments.append((a, b, why, box))
    if constraints is not None:
        from . import extensions
        res.constraints = extensions.get("constraints")(layout, top, sidecar, table, constraints)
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
    for name, box, net in res.rings:
        cat = r.create_category("floating guard ring %s%s" % (name, " (should be on %s)" % net if net else ""))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for name, reason, box in res.well_groups:
        cat = r.create_category("shared well or tap %s: %s" % (name, reason))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for t in res.unavailable:
        name = "%s.%s" % (t.instance, t.name) if t.instance else t.name
        cat = r.create_category("no routing access " + name)
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(db.DBox(t.at, t.at).enlarged(0.15, 0.15))
    for name, msg, box in res.placement:
        cat = r.create_category("placement %s %s" % (name, msg))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for a, b, why, box in res.abutments:
        cat = r.create_category("abutment %s-%s broken: %s" % (a, b, why))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for name, diff, box in res.parameters:
        text = ", ".join("%s %s (schematic %s)" % (k, drawn, want) for k, (drawn, want) in sorted(diff.items()))
        cat = r.create_category("parameter %s: %s" % (name, text))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for group, msg, box in res.constraints:
        cat = r.create_category("constraint %s: %s" % (group, msg))
        item = r.create_item(cell.rdb_id(), cat.rdb_id())
        item.add_value(box if box is not None else msg)
    for name, box in res.untapped:
        cat = r.create_category("standard cell %s: no well tap in its row (Place standard cells in rows)" % name)
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(box)
    for name, sub in res.blocks:
        cat = r.create_category("block %s: %s" % (name, sub.summary()))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value("check the block's own cell")
    for path in res.missing_rooms:
        cat = r.create_category("missing room %s" % path)
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value("room %s is in the sidecar but not in the layout" % path)
    return r
