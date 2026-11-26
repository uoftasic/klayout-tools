"""Opens and shorts: the layout's connectivity against the schematic's.

Expected: the sidecar (``importer.sidecar``) gives each instance terminal's net.
Observed: ``LayoutToNetlist`` over the PDK's conductors and cuts
(``pdk_rules``: CONDUCTORS, CONNECT, TOUCH; the gate layer's diffusion is cut by
poly so source and drain stay apart), probed at each terminal.

* **open**: one net's terminals sit in more than one extracted cluster; flight
  lines join the clusters by a minimum spanning tree over their closest
  terminals (k - 1 lines for k clusters);
* **short**: one cluster holds terminals of two or more nets;
* **floating**: a terminal on no conductor at all.

Top-level texts on a metal's label layer whose string is a port name count as
terminals of that net. Bulk terminals are left out unless the device has a tap.
"""

from dataclasses import dataclass, field

import klayout.db as db

from .terminals import Terminal, terminals as find_terminals


@dataclass
class Result:
    terminals: int = 0
    nets: int = 0
    opens: dict = field(default_factory=dict)      # net -> [(DPoint, DPoint)] flight lines
    pairs: dict = field(default_factory=dict)      # net -> [(Terminal, Terminal)]: the ends of each flight line
    shorts: list = field(default_factory=list)     # [sorted net names]
    floating: list = field(default_factory=list)   # [Terminal]

    @property
    def clean(self):
        return not (self.opens or self.shorts or self.floating)

    def summary(self):
        return "%d terminals on %d nets: %d open (%d flight lines), %d short, %d floating" % (
            self.terminals, self.nets, len(self.opens), sum(len(v) for v in self.opens.values()), len(self.shorts),
            len(self.floating))


def extract(layout, top, table):
    """(LayoutToNetlist, {layer name: Region}) over the PDK's conductor stack, flat."""
    def region(name):
        li = layout.find_layer(*table.layer(name))
        return db.Region(top.begin_shapes_rec(li)).merged() if li is not None else db.Region()

    names = set(table.conductors) | {c for _, c, _ in table.connect}
    regions = {n: region(n) for n in names if n in table.layers}
    for layer, marker in table.cut_out:          # resistor bodies, cuts on a MIM top plate
        if layer in regions and marker in table.layers:
            regions[layer] = regions[layer] - region(marker)
    diff, poly = table.gate
    regions["sd"] = regions[diff] - regions[poly]
    del regions[diff]
    l2n = db.LayoutToNetlist(top.name, layout.dbu)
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
    return l2n, regions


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
                out.append(Terminal(None, sh.text.string, metal, p, db.DBox(p, p)))
    return out


def _mst(clusters):
    """Flight lines joining clusters (lists of Terminals): Prim's algorithm on the
    distance between the closest terminals of two clusters. [(Terminal, Terminal)]."""
    def gap(a, b):
        return min(((s.at.distance(t.at), s, t) for s in a for t in b), key=lambda x: x[0])

    done, rest, lines = [clusters[0]], list(clusters[1:]), []
    while rest:
        best = min(((gap(c, r), i) for c in done for i, r in enumerate(rest)), key=lambda x: x[0][0])
        (_, p, q), i = best
        lines.append((p, q))
        done.append(rest.pop(i))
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
    l2n, regions = extract(layout, top, table)
    res = Result(terminals=len(terms))
    cluster_of = {}
    for i, t in enumerate(terms):
        reg = regions.get(t.layer)
        net = l2n.probe_net(reg, t.at) if reg is not None else None
        if net is None:
            res.floating.append(t)
            continue
        cluster_of[id(t)] = net.cluster_id
    by_net, by_cluster = {}, {}
    for t in terms:
        if id(t) not in cluster_of:
            continue
        by_net.setdefault(nets_of[id(t)], {}).setdefault(cluster_of[id(t)], []).append(t)
        by_cluster.setdefault(cluster_of[id(t)], set()).add(nets_of[id(t)])
    res.nets = len(by_net)
    for net, clusters in sorted(by_net.items()):
        if len(clusters) > 1:
            res.pairs[net] = _mst(sorted(clusters.values(), key=lambda c: (c[0].at.x, c[0].at.y)))
            res.opens[net] = [(a.at, b.at) for a, b in res.pairs[net]]
    res.shorts = sorted(sorted(n) for n in by_cluster.values() if len(n) > 1)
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
    for nets in res.shorts:
        r.create_category("short %s" % " / ".join(nets))
    for t in res.floating:
        cat = r.create_category("floating %s.%s" % (t.instance, t.name))
        r.create_item(cell.rdb_id(), cat.rdb_id()).add_value(t.box)
    return r
