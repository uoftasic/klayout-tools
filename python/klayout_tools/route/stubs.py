"""Dead-end routing: router-drawn metal and vias that connect nothing any more (roadmap RTE-3).

A move with routing reconnects the moved device to where its old wires ended, so the ends of those wires, and
sometimes a leg of the reconnecting wire, can be left hanging. Unroute branch can't take them: a later branch
lands on them. ``dead_ends`` finds the shapes that can go, one at a time, by removing a shape on a copy and
keeping it out only when every schematic terminal and port still sits in the same connected group as before.

    from klayout_tools.route import stubs
    removed = stubs.remove(layout, cell, sidecar, table)              # the whole cell
    removed = stubs.remove(layout, cell, sidecar, table, window=box)  # shapes touching a DBox only

Guard rings and other cells that are not schematic devices count as terminals of the net they are tied to
(``anchors``), so their tie wires stay, and so does routing that wiring drawn in a cell placing this one lands on
(``hier``). Only shapes the router owns (``branches.ownership``) are candidates; device metal, block and hand-drawn
geometry stay. Cuts are tried before metal, and a metal shape under a cut that stays is kept (the cut needs its
enclosure); one whose removal would add a width or spacing error nearby (a notch between two pieces of the net
that stay) is kept too. Afterwards, pieces left under their layer's minimum area are grown as Grow small metal
does.
"""

import klayout.db as db

from klayout_tools.core import props
from klayout_tools.schematic import abstract
from klayout_tools.schematic.check import cell_anchors, port_terminals

from . import hier
from .branches import ownership
from .maze import Router, fix_min_area, net_terminals


def anchors(layout, cell, sidecar, table):
    """Terminals on the metal of every instance that is not a schematic device (``schematic.check.cell_anchors``):
    connectivity checks that only probe schematic terminals would let the routing that ties a guard ring go."""
    return [t for _, found in cell_anchors(layout, cell, sidecar, table) for t in found]


def _probes(layout, cell, sidecar, table):
    terms = net_terminals(layout, cell, sidecar, table)
    for port in port_terminals(layout, cell, set(sidecar.get("ports", ())), table):
        terms.setdefault(port.name, []).append(port)
    return [term for items in terms.values() for term in items] + anchors(layout, cell, sidecar, table)


def _grouping(layout, cell, table, probes):
    """Which probes share a connected group: a frozenset of frozensets of probe indexes, plus the set of probes
    on no conductor. Uses cached cell abstracts (flat-equivalent) so trial removals do not re-flatten devices."""
    l2n, regions = abstract.extract(layout, cell, table)
    groups, floating = {}, set()
    for i, term in enumerate(probes):
        region = regions.get(term.layer)
        net = l2n.probe_net(region, term.at) if region is not None else None
        if net is None:
            floating.add(i)
        else:
            groups.setdefault(net.cluster_id, set()).add(i)
    return frozenset(frozenset(g) for g in groups.values()), frozenset(floating)


def _layers(layout, table):
    """{layer index: (name, is_cut)} of the routing stack, and {cut index: (lower index, upper index)}."""
    names, cuts = {}, {}
    for lower, cut, upper in table.connect:
        ids = [layout.find_layer(*table.layer(n)) for n in (lower, cut, upper)]
        if None in ids:
            continue
        names[ids[0]], names[ids[2]] = (lower, False), (upper, False)
        names[ids[1]] = (cut, True)
        cuts[ids[1]] = (ids[0], ids[2])
    return names, cuts


def _tag(shape):
    return shape.property(props.ROUTE_BRANCH)


def dead_ends(layout, cell, sidecar, table, window=None):
    """[(layer index, branch tag value)] of the owned shapes that can be removed without changing which
    terminals connect. ``window`` (a DBox) limits the candidates to shapes touching it."""
    # a plain copy: layout.dup() keeps the view's undo manager, and the trial removals below would land in the
    # move's open undo transaction
    work = db.Layout()
    work.assign(layout)
    top = work.cell(cell.cell_index())
    probes = _probes(work, top, sidecar, table)
    base = _grouping(work, top, table, probes)
    names, cuts = _layers(work, table)
    box = window.to_itype(work.dbu) if window is not None else None
    # wiring drawn in the cells that place this one may land on its routing: that routing is not a dead end
    held = hier.holds(hier.above(work, top, table, box), work, table)

    def candidates():
        found = []
        for li, (_, is_cut) in names.items():
            for shape in top.shapes(li).each():
                if ownership(shape) is None or (box is not None and not shape.bbox().touches(box)):
                    continue
                if li in held and not held[li].interacting(db.Region(shape.polygon)).is_empty():
                    continue
                found.append((0 if is_cut else 1, shape.bbox().area(), li, shape))
        found.sort(key=lambda c: (c[0], c[1]))
        return [(li, shape) for _, _, li, shape in found]

    def under_a_cut(li, shape):
        region = db.Region(shape.polygon)
        for cut, (lower, upper) in cuts.items():
            if li in (lower, upper) and not db.Region(top.begin_shapes_rec_touching(cut, shape.bbox())) \
                    .interacting(region).is_empty():
                return True
        return False

    def drc(li, bbox):
        """Width and spacing edge pairs of layer ``li`` around ``bbox``, as strings."""
        name = names[li][0]
        w, sp = (int(round(v / work.dbu)) for v in table.width_space(name))
        window = db.Region(bbox.enlarged(3 * sp, 3 * sp))
        metal = (db.Region(top.begin_shapes_rec_touching(li, window.bbox())) & window).merged()
        metric = db.Metrics.Square if (table.name, name) == ("sky130A", "met1") else db.Metrics.Euclidian
        inner = window.sized(-sp)          # edges cut by the window are not errors
        return {str(ep) for ep in list(metal.space_check(sp, False, metric).each())
                + list(metal.width_check(w, False, metric).each()) if inner.bbox().contains(ep.bbox().center())}

    removed, changed = [], True
    while changed:
        changed = False
        for li, shape in candidates():
            if not shape.is_valid():
                continue
            is_cut = names[li][1]
            if not is_cut and under_a_cut(li, shape):
                continue
            polygon, tag, bbox = shape.polygon, _tag(shape), shape.bbox()
            kept = dict(shape.properties() or {})          # the branch tag and the wire width (RTE-11)
            shape.delete()
            keep = _grouping(work, top, table, probes) != base
            if not keep and not is_cut:
                after = drc(li, bbox)
                if after:
                    restored = top.shapes(li).insert(db.PolygonWithProperties(polygon, kept))
                    if after <= drc(li, bbox):
                        restored.delete()
                    else:
                        keep = True
                        continue
            if not keep:
                removed.append((li, tag))
                changed = True
            else:
                top.shapes(li).insert(db.PolygonWithProperties(polygon, kept))
    return removed


def remove(layout, cell, sidecar, table, window=None, grow=True):
    """Delete the dead-end shapes of ``dead_ends`` from ``cell`` (the caller wraps it in an undo transaction) and
    grow what is left under the minimum area. Returns the number of shapes removed."""
    keys = set(dead_ends(layout, cell, sidecar, table, window))
    if not keys:
        return 0
    gone = 0
    for li in {li for li, _ in keys}:
        for shape in list(cell.shapes(li).each()):
            if (li, _tag(shape)) in keys:
                shape.delete()
                gone += 1
    if grow:
        fix_min_area(Router(layout, cell, table))
    return gone
