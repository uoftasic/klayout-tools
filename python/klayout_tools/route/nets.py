"""Whole-net unrouting and the rip-up after an ECO (roadmap RTE-5).

A route branch's tag (``branches``) names the branch, not its net, and layouts already carry that format. The
net comes from connectivity instead: one extraction (the connectivity check's own, ``sdl.abstract.extract``)
puts every branch and every schematic terminal on an extracted net, so the branches of schematic net N are the
ones on an extracted net that holds one of N's terminals. A short joins two nets into one extracted net, so the
branches of a shorted net include the other net's.

Branches are removed newest first, each with ``branches.removable_shapes``' check, so one landed on by a later
branch of another net stays (and is reported).

    unrouted, kept = nets.unroute_nets(layout, cell, sidecar, table, ["VOUT"])
    unrouted, kept = nets.unroute_nets(layout, cell, sidecar, table, nets.shorted_nets(check_result))
"""

from klayout_tools.schematic.terminals import inside_point, terminals

from . import branches


def branch_nets(layout, cell, table, l2n=None, regions=None):
    """{branch key: extracted net cluster id} of every route branch in ``cell``."""
    if l2n is None:
        from klayout_tools.schematic import abstract
        l2n, regions = abstract.extract(layout, cell, table)
    name_of = {ld: name for name, ld in table.layers.items()}
    out = {}
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        name = name_of.get((info.layer, info.datatype))
        reg = regions.get(name) if name else None
        if reg is None:
            continue
        for shape in cell.shapes(li).each():
            tag = branches.ownership(shape)
            if tag is None or tag[0] in out:
                continue
            net = l2n.probe_net(reg, inside_point(shape.polygon, layout.dbu))
            if net is not None:
                out[tag[0]] = net.cluster_id
    return out


def terminal_nets(layout, cell, sidecar, table, l2n=None, regions=None):
    """{schematic net: {extracted net cluster ids of its terminals}}, ports included."""
    from klayout_tools.schematic import abstract, check
    if l2n is None:
        l2n, regions = abstract.extract(layout, cell, table)
    out = {}
    for t in terminals(layout, cell, sidecar, table, (l2n, regions)):
        net = sidecar["instances"][t.instance]["terminals"].get(t.name)
        reg = regions.get(t.layer)
        got = l2n.probe_net(reg, t.at) if net is not None and reg is not None else None
        if got is not None:
            out.setdefault(net, set()).add(got.cluster_id)
    for t in check.port_terminals(layout, cell, set(sidecar.get("ports", [])), table):
        reg = regions.get(t.layer)
        got = l2n.probe_net(reg, t.at) if reg is not None else None
        if got is not None:
            out.setdefault(t.name, set()).add(got.cluster_id)
    return out


def net_branches(layout, cell, sidecar, table, nets):
    """The branch keys on the schematic ``nets``, newest first."""
    from klayout_tools.schematic import abstract
    l2n, regions = abstract.extract(layout, cell, table)
    clusters = set()
    for net, ids in terminal_nets(layout, cell, sidecar, table, l2n, regions).items():
        if net in nets:
            clusters |= ids
    found = [b for b, cid in branch_nets(layout, cell, table, l2n, regions).items() if cid in clusters]
    return sorted(found, reverse=True)


def nets_at(layout, cell, sidecar, table, branch):
    """The schematic nets on the same extracted net as ``branch`` (several when it is shorted)."""
    from klayout_tools.schematic import abstract
    l2n, regions = abstract.extract(layout, cell, table)
    cid = branch_nets(layout, cell, table, l2n, regions).get(branch)
    return sorted(n for n, ids in terminal_nets(layout, cell, sidecar, table, l2n, regions).items() if cid in ids)


def nets_at_point(layout, cell, sidecar, table, layer, at):
    """The schematic nets on the extracted net of the conductor ``layer`` (a table layer name) at ``at`` (a DPoint
    in ``cell``): what a selected wire carries (several when it is shorted, none when it reaches no terminal)."""
    import klayout.db as db
    from klayout_tools.schematic import abstract
    l2n, regions = abstract.extract(layout, cell, table)
    reg = regions.get("sd" if layer == table.gate[0] else layer)
    got = l2n.probe_net(reg, db.Point.from_dpoint(at * (1 / layout.dbu))) if reg is not None else None
    if got is None:
        return []
    return sorted(n for n, ids in terminal_nets(layout, cell, sidecar, table, l2n, regions).items()
                  if got.cluster_id in ids)


def unroute_nets(layout, cell, sidecar, table, nets):
    """Remove every route branch on ``nets``, newest first. Returns (removed branch keys, [(branch key, why it
    stayed)])."""
    removed, kept = [], []
    for b in net_branches(layout, cell, sidecar, table, set(nets)):
        try:
            shapes = branches.removable_shapes(layout, cell, b)
        except branches.UnrouteError as e:
            kept.append((b, str(e)))
            continue
        for s in shapes:
            s.delete()
        removed.append(b)
    return removed, kept


def shorted_nets(result):
    """The schematic nets in the shorts of an ``sdl.check`` result: what an ECO's changed wiring broke."""
    return sorted({n for names in result.shorts for n in names})


# schematic (xprobe) reaches this module through its extension registry: route builds on schematic
def _register():
    import sys
    from klayout_tools.schematic import extensions
    extensions.register("route_nets", sys.modules[__name__])


_register()
