"""LVS debug aids on the connectivity check's extraction (roadmap VER-3).

``short_path``: where a short is. The connectivity check reports two schematic nets on one extracted net and the
bounds of their terminals; this walks the shorted net's metal from a terminal of one net to a terminal of the
other and returns the shapes on the shortest way (joined where they touch on one layer, and by the PDK's cuts
and touching layers, as the extraction joins them). The bridge is somewhere on that path, usually where it
changes from one net's wiring to the other's. Shapes are taken as drawn, not merged, so a bridge stays a step of
its own.

    found = debug.short_path(layout, cell, sidecar, table)          # the first short, or nets=("VDD", "OUT")
    found.nets, found.path      # ("OUT", "VDD"), [(layer name, DPolygon), ...] from OUT's terminal to VDD's

``open_pieces``: where an open is. The pieces a schematic net is split into, each with its own terminals and
shapes, so every piece can be outlined in a colour of its own.

``parameter_differences``: placed devices whose PCell parameters differ from what the schematic asks for (the
sidecar keeps the parameters each device was placed with), e.g. a W changed by hand in the PCell dialog.
"""

import heapq
from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.core import props


@dataclass
class ShortPath:
    nets: tuple                                   # the two schematic nets joined
    path: list = field(default_factory=list)      # [(layer name, DPolygon)], from a terminal of nets[0] to nets[1]
    length_um: float = 0.0                        # along the path, centre to centre

    def bbox(self):
        box = db.DBox()
        for _, poly in self.path:
            box += poly.bbox()
        return box


def open_pieces(layout, top, sidecar, table, net):
    """[(terminal names, [(layer name, DPolygon)])]: one entry per separately connected piece of schematic ``net``,
    largest first; one entry means the net is connected. Terminals are ``instance.terminal`` (ports by name)."""
    _, (l2n, regions, placed) = shorts(layout, top, sidecar, table)
    clusters = {}
    for t, n, got in placed:
        if n == net:
            entry = clusters.setdefault(got.cluster_id, (got, []))
            entry[1].append("%s.%s" % (t.instance, t.name) if t.instance else t.name)
    out = []
    for got, names in clusters.values():
        shapes = [(name, poly.to_dtype(layout.dbu)) for name, reg in regions.items()
                  for poly in l2n.shapes_of_net(got, reg, True).merged().each()]
        out.append((sorted(names), shapes))
    return sorted(out, key=lambda p: (-len(p[1]), p[0]))


ARRAY_PINS = ("devices", "source", "gate", "diode", "dummy_tie", "array_ring", "route",     # CC_ARRAY
              "device", "w", "l", "segments")                                               # RES_STRING


def parameter_differences(layout, top, sidecar):
    """[(instance name, {parameter: (drawn, schematic)}, DBox)] of the linked PCell instances whose parameters
    differ from the sidecar's. Blocks, RTL boxes and devices not placed are left out."""
    from klayout_tools import pdk
    from . import fold
    from .importer import _differs, instances_by_name
    out = []
    have = instances_by_name(top)
    for name, spec in sorted(sidecar.get("instances", {}).items()):
        inst = have.get(name)
        if inst is None or spec.get("kind") == "block" or "rtl" in spec or not inst.is_pcell():
            continue
        cur = inst.pcell_parameters_by_name()
        keys = spec.get("params", {})
        if fold.fingers(inst) is not None:
            keys = fold.drawn_params(inst, spec, pdk.get(sidecar["pdk"]).grid)
        if spec.get("kind") == "array":
            # a matched array's look (pattern, gaps, unit fingers) is free to edit; what sets its pins is not
            keys = {k: v for k, v in keys.items() if k in ARRAY_PINS}
        diff = {k: (cur.get(k), v) for k, v in keys.items() if k in cur and _differs(cur[k], v)}
        if inst.property(props.WELL_MEMBER):
            diff.pop("guard", None)
        if diff:
            out.append((name, diff, inst.dbbox()))
    return out


def _rename(table):
    diff = table.gate[0]
    return lambda n: "sd" if n == diff else n


def shorts(layout, top, sidecar, table):
    """[(sorted net names, extracted Net)] of every extracted net that holds terminals of several schematic nets;
    also (l2n, regions, [(Terminal, net name, Net)]) for ``short_path``."""
    from . import abstract, check
    from .terminals import terminals
    l2n, regions = abstract.extract(layout, top, table)
    placed = []
    for t in terminals(layout, top, sidecar, table, (l2n, regions)):
        net = sidecar["instances"][t.instance]["terminals"].get(t.name)
        reg = regions.get(t.layer)
        got = l2n.probe_net(reg, t.at) if net is not None and reg is not None else None
        if got is not None:
            placed.append((t, net, got))
    for t in check.port_terminals(layout, top, set(sidecar.get("ports", [])), table):
        reg = regions.get(t.layer)
        got = l2n.probe_net(reg, t.at) if reg is not None else None
        if got is not None:
            placed.append((t, t.name, got))
    by_cluster = {}
    for t, net, got in placed:
        by_cluster.setdefault(got.cluster_id, (got, set()))[1].add(net)
    found = [(sorted(names), got) for got, names in by_cluster.values() if len(names) > 1]
    return sorted(found, key=lambda f: f[0]), (l2n, regions, placed)


def short_path(layout, top, sidecar, table, nets=None):
    """The ``ShortPath`` of the first short (or of the one joining both of ``nets``), None without one."""
    found, (l2n, regions, placed) = shorts(layout, top, sidecar, table)
    if nets:
        found = [f for f in found if set(nets) <= set(f[0])]
    if not found:
        return None
    names, net = found[0]
    a, b = (nets[0], nets[1]) if nets else (names[0], names[1])
    dbu = layout.dbu

    # the shorted net's pieces: its shapes as drawn (not merged, so a bridge on one layer stays a piece of its own)
    pieces = []                                           # (layer name, Polygon)
    by_layer = {}
    for name, reg in regions.items():
        mine = l2n.shapes_of_net(net, reg, True)
        for poly in mine.each():
            by_layer.setdefault(name, []).append(len(pieces))
            pieces.append((name, poly))
    regions_of = {name: [db.Region(pieces[i][1]) for i in ids] for name, ids in by_layer.items()}

    # pieces join through a cut or by touching, as the extraction joins them
    edges = {i: set() for i in range(len(pieces))}

    def join(x, y):
        for i, ri in zip(by_layer.get(x, []), regions_of.get(x, [])):
            bi = pieces[i][1].bbox()
            for j, rj in zip(by_layer.get(y, []), regions_of.get(y, [])):
                if j != i and bi.touches(pieces[j][1].bbox()) and not ri.interacting(rj).is_empty():
                    edges[i].add(j)
                    edges[j].add(i)

    for name in by_layer:                                 # shapes on one layer that touch or overlap
        join(name, name)

    rename = _rename(table)
    for x, cut, y in table.connect:
        join(rename(x), cut)
        join(cut, rename(y))
    for x, y in table.touch:
        join(rename(x), rename(y))

    def start(net_name):
        out = set()
        for t, n, got in placed:
            if n == net_name and got.cluster_id == net.cluster_id:
                p = t.at.to_itype(dbu)
                for i in by_layer.get(t.layer, []):
                    if pieces[i][1].inside(p) or pieces[i][1].bbox().contains(p):
                        out.add(i)
        return out

    src, dst = start(a), start(b)
    if not src or not dst:
        return ShortPath((a, b))
    centre = [p.bbox().center() for _, p in pieces]
    dist = {i: 0.0 for i in src}
    prev = {}
    heap = [(0.0, i) for i in src]
    heapq.heapify(heap)
    end = None
    while heap:
        d, i = heapq.heappop(heap)
        if d > dist.get(i, float("inf")):
            continue
        if i in dst:
            end = i
            break
        for j in edges[i]:
            nd = d + centre[i].distance(centre[j]) * dbu
            if nd < dist.get(j, float("inf")):
                dist[j] = nd
                prev[j] = i
                heapq.heappush(heap, (nd, j))
    if end is None:
        return ShortPath((a, b))
    chain = [end]
    while chain[-1] in prev:
        chain.append(prev[chain[-1]])
    chain.reverse()
    return ShortPath((a, b), [(pieces[i][0], pieces[i][1].to_dtype(dbu)) for i in chain], dist[end])
