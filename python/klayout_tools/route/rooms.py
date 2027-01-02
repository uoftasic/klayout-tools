"""Room reconnect (SCH-5): after a room was moved with its wires, the nets that cross its edge routed again.

``schematic.rooms.reconnect`` reaches this through ``schematic.extensions`` ("reconnect_room"), so ``schematic``
does not import ``route``.
"""

import klayout.db as db

from klayout_tools.schematic import extensions, rooms
from klayout_tools.schematic.check import check

from . import maze, stubs


def reconnect(layout, top, sidecar, table, path, width=None, nets=None, rules=None):
    """``schematic.rooms.reconnect``: route each flight line between room ``path`` and the rest of the cell,
    shortest first, then remove the router's wires left hanging near the room.
    Returns {"nets": [...], "routes": n, "failed": [(net, why)], "removed": n}."""
    room = rooms.read(layout, top)[path]
    ours = rooms.in_room(path)

    def crossing(res):
        return sorted((p.distance(q), net, a, b, p, q) for net, pairs in res.pairs.items()
                      if nets is None or net in nets
                      for (a, b), (p, q) in zip(pairs, res.opens[net]) if ours(a) != ours(b))
    todo = crossing(check(layout, top, sidecar, table))
    out = {"nets": sorted({t[1] for t in todo}), "routes": 0, "failed": [], "removed": 0}
    if not todo:
        return out
    # the flight lines between the room and the rest of the cell, shortest first, checking again after each
    router = maze.router_of(layout, top, sidecar, table, width=width, rules=rules, taper=True)
    routes, tried = [], set()
    while todo:
        _, net, a, b, p, q = todo[0]
        tried.add((net, str(a.at), str(b.at)))
        try:
            routes.append(router.route(a, b, net, insert=True, focus=(p, q)))
        except maze.NoRoute as e:
            out["failed"].append((net, str(e)))
        todo = [t for t in crossing(check(layout, top, sidecar, table))
                if (t[1], str(t[2].at), str(t[3].at)) not in tried]
    out["routes"] = len(routes)
    # the old wires' loose ends lie between the room's old place and the far terminals: within the room's size of
    # the room or of a new route
    window = db.DBox(room["box"])
    for r in routes:
        for region in r.shapes.values():
            window += region.bbox().to_dtype(layout.dbu)
    grow = max(room["box"].width(), room["box"].height())
    out["removed"] = stubs.remove(layout, top, sidecar, table, window=window.enlarged(grow, grow))
    return out


extensions.register("reconnect_room", reconnect)
