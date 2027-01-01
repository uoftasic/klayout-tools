"""Antenna ratios of every gate, metal by metal (roadmap PLT-6, RTE-14).

While a layer is etched, all of it that is already joined to a gate collects charge, and a diffusion on the same net
drains it. For each layer from poly up, the shapes drawn so far are connected (nothing above the layer exists yet), and
for each group of shapes with a gate the metal's sidewall (perimeter x thickness) or the cuts' area is divided by the
group's gate area. The limits are the rule table's (``Table.antenna``), the ones Magic's ``antennacheck`` uses.

Magic checks a net once, from one of its gates: a second gate that only a higher metal joins to the first has its lower
metals left out. Here every gate is measured.

    for a in violations(layout, cell, table):
        a.layer, a.ratio, a.limit, a.gates          # gates: [DBox], um
"""

from dataclasses import dataclass, field

import klayout.db as db

from . import check
from .terminals import inside_point


@dataclass
class Antenna:
    layer: str               # the rule table's name of the layer whose ratio is too high
    ratio: float
    limit: float
    gates: list              # [DBox] um: the gates of the group
    box: object              # DBox um: the layer's metal (or cuts) joined to them
    regions: dict = field(default_factory=dict, repr=False)      # {layer name: Region}: the whole group, dbu

    def describe(self):
        c = self.gates[0].center()
        return "%s: ratio %.0f > %.0f at the gate at (%.2f, %.2f) um" % (self.layer, self.ratio, self.limit, c.x, c.y)


def levels(table):
    """[(layer, names of the conductors and cuts drawn up to it)]: poly, then each cut and metal in the order drawn."""
    diff, poly = table.gate
    first = next(cut for a, cut, _ in table.connect if a == poly)
    drawn = {diff, poly} | {n for pair in table.touch for n in pair}
    out = [(poly, set(drawn))]
    drawn = drawn | {first}
    out.append((first, set(drawn)))
    for metal, cut, _, _ in table.stack:
        drawn = drawn | {metal}
        out.append((metal, set(drawn)))
        if cut:
            drawn = drawn | {cut}
            out.append((cut, set(drawn)))
    return out


def split(regions, table):
    """``check.conductors``' regions with the diffusion as ``gate`` (under poly) and ``sd`` (the rest)."""
    diff, poly = table.gate
    out = {n: r for n, r in regions.items() if n != diff}
    out["gate"] = regions[diff] & regions[poly]
    out["sd"] = regions[diff] - regions[poly]
    return out


def netlist(dbu, regions, table, names):
    """A LayoutToNetlist of the layers ``names`` of ``regions``. A cut whose upper metal is not drawn yet belongs to
    the metal under it."""
    diff, poly = table.gate
    rename = (lambda n: "sd" if n == diff else n)
    used = {rename(n): regions[rename(n)] for n in names if rename(n) in regions}
    used["gate"] = regions["gate"]
    l2n = db.LayoutToNetlist("antenna", dbu)
    for n, r in used.items():
        l2n.register(r, n)
        l2n.connect(r)
    l2n.connect(used["gate"], used[poly])
    for a, cut, b in table.connect:
        for n in (rename(a), rename(b)):
            if cut in used and n in used:
                l2n.connect(used[n], used[cut])
    for a, b in table.touch:
        if rename(a) in used and rename(b) in used:
            l2n.connect(used[rename(a)], used[rename(b)])
    l2n.extract_netlist()
    return l2n


def _diffusions(regions, table):
    return [n for n in dict.fromkeys(["sd"] + [n for pair in table.touch for n in pair]) if n in regions]


def ratio_of(table, layer, regions, dbu):
    """(ratio, limit) of one connected group ``regions`` at ``layer``; limit None: a diffusion drains it."""
    how, thick, limit, const, per_um2 = table.antenna[layer]
    metal, gate = regions[layer].merged(), regions["gate"].merged().area() * dbu * dbu
    size = metal.perimeter() * dbu * thick if how == "sidewall" else metal.area() * dbu * dbu
    drain = sum(regions[n].merged().area() for n in _diffusions(regions, table)) * dbu * dbu
    if drain > 0 and table.antenna_diode:
        return (size / (gate + table.antenna_diode * drain) if gate else 0.0), limit
    if drain > 0:
        limit = None if const is None else limit + const + per_um2 * drain
    return size / gate if gate else 0.0, limit


def group(l2n, regions, table, names, net):
    """{layer name: Region}: the shapes of ``net``, on the layers ``names`` that are extracted."""
    diff = table.gate[0]
    wanted = {"sd" if n == diff else n for n in names} | {"gate"}
    return {n: l2n.shapes_of_net(net, r, True) for n, r in regions.items() if n in wanted}


def violations(layout, cell, table):
    """[Antenna]: every group of gates over a layer's limit, from poly up."""
    return measure(split(check.conductors(layout, cell, table), table), table, layout.dbu)


def measure(regions, table, dbu):
    """``violations`` of ``split`` regions."""
    out = []
    if regions["gate"].is_empty():
        return out
    for layer, names in levels(table):
        if layer not in table.antenna or layer not in regions or regions[layer].is_empty():
            continue
        how, thick, limit, const, per_um2 = table.antenna[layer]
        l2n = netlist(dbu, regions, table, names)
        # KLayout's check knows a limit that grows with the diffusion, not the constant: its findings are measured again
        drains = [] if table.antenna_diode else [  # with antenna_diode: every candidate, measured again below
            regions[n] if const is None else [regions[n], float(per_um2)] for n in _diffusions(regions, table)
            if n in {"sd" if x == table.gate[0] else x for x in names}]
        side = how == "sidewall"
        found = l2n.antenna_check(regions["gate"], 1.0, 0.0, regions[layer], 0.0 if side else 1.0,
                                  thick if side else 0.0, float(limit), drains)
        seen = set()
        for poly in found.each():                    # the layer's shapes on the nets over the limit, not their gates
            net = l2n.probe_net(regions[layer], inside_point(poly, dbu))
            if net is None:
                raise RuntimeError("antenna measurement: no net at a %s shape KLayout found over the limit" % layer)
            if net.cluster_id in seen:
                continue
            seen.add(net.cluster_id)
            shapes = group(l2n, regions, table, names, net)
            ratio, most = ratio_of(table, layer, shapes, dbu)
            if most is not None and ratio > most:
                gates = [p.bbox().to_dtype(dbu) for p in shapes["gate"].each_merged()]
                out.append(Antenna(layer, ratio, most, gates, shapes[layer].bbox().to_dtype(dbu), shapes))
    return out
