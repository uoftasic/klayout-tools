"""Guard rings tied to no net (``schematic.check`` reports them, as ``Result.rings``): route each back to the net
it belongs on, the body net of the devices inside it (``schematic.check.ring_net``).

    from klayout_tools.route import rings
    tied, failed = rings.reconnect(layout, cell, sidecar, table)
"""

from klayout_tools.schematic import check

from .maze import NoRoute, Router, fix_min_area, net_terminals


def reconnect(layout, cell, sidecar, table):
    """Tie every floating guard ring to its net with the router (one owned branch each, as a click with the
    Route tool would draw), then remove what the old tie left dangling (``route.stubs``) around each ring and
    grow pieces left under the minimum area.
    Returns ([ring names tied], [(ring name, reason)])."""
    res = check.check(layout, cell, sidecar, table)
    if not res.rings:
        return [], []
    floating = {(box.left, box.bottom, box.right, box.top) for _, box, _ in res.rings}
    terms = net_terminals(layout, cell, sidecar, table)
    tied, failed, windows = [], [], []
    for inst, anchors in check.cell_anchors(layout, cell, sidecar, table):
        b = inst.dbbox()
        if not check.is_ring(inst) or (b.left, b.bottom, b.right, b.top) not in floating:
            continue
        name = "%s at (%.2f, %.2f)" % (inst.cell.basic_name(), b.center().x, b.center().y)
        net = check.ring_net(layout, cell, sidecar, inst)
        if net is None or net not in terms:
            failed.append((name, "no single body net among the devices inside it: tie it by hand"))
            continue
        router = Router(layout, cell, table)
        why = "no anchor"
        for anchor in sorted(anchors, key=lambda a: min(a.at.distance(t.at) for t in terms[net])):
            try:
                router.route_to(anchor, terms[net], net, insert=True)
                tied.append("%s to %s" % (name, net))
                windows.append(b.enlarged(3.0, 3.0))
                break
            except NoRoute as e:
                why = str(e)
        else:
            failed.append((name, why))
    from . import stubs
    for window in windows:
        stubs.remove(layout, cell, sidecar, table, window=window, grow=False)
    if windows:     # a landing the ring moved off can be left under the minimum area (Grow small metal)
        fix_min_area(Router(layout, cell, table))
    return tied, failed
