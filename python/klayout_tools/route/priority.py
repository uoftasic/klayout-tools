"""Routing order (priority groups): which nets Route all routes first.

The link (sidecar) of a cell keeps ``route_priority``: an ordered list of net groups, the first routed first::

    "route_priority": [["VDD", "VSS"], ["VINP", "VINN"], ["OUT"]]

Route all (``maze.route_opens``) routes the flight lines of group 1, then group 2, and so on, then the nets in no
group; within a group the shortest flight line first, as before. A net is in one group at most; names compare
without case, as the schematic's do. The "Routing order..." dialog (``route.ui.routing_order``) edits it like a
layer list: select nets, make them the top priority, and order the other groups below.
"""

KEY = "route_priority"


def nets(sidecar):
    """Every net of the link's instance terminals, sorted."""
    out = set()
    for spec in (sidecar.get("instances") or {}).values():
        terms = spec.get("terminals")
        if isinstance(terms, dict):
            out.update(n for n in terms.values() if n)
    return sorted(out, key=str.upper)


def groups(sidecar):
    """The priority groups [[net, ...], ...], first routed first ([] when none are set)."""
    return [list(g) for g in sidecar.get(KEY) or () if g]


def set_groups(sidecar, value):
    """Store ``value`` (groups of nets; empty groups dropped). ValueError if a net is in two groups."""
    seen, out = {}, []
    for i, g in enumerate(value):
        g = [n for n in dict.fromkeys(g) if n]
        for n in g:
            if n.upper() in seen:
                raise ValueError("%s is in priority groups %d and %d" % (n, seen[n.upper()] + 1, len(out) + 1))
            seen[n.upper()] = len(out)
        if g:
            out.append(g)
    if out:
        sidecar[KEY] = out
    else:
        sidecar.pop(KEY, None)
    return out


def rank(value):
    """net -> its group's index (0 is routed first); nets in no group rank after every group."""
    index = {n.upper(): i for i, g in enumerate(value or ()) for n in g}
    last = len(value or ())
    return lambda net: index.get(net.upper(), last)
