"""Markers: keep those that belong to the window, name what they measure, put them in a report."""

from math import floor, hypot

import klayout.db as db

from klayout_tools.core.units import um

RUST_TIER = 2


def _bbox(shape):
    return shape.bbox()


def keep(markers, window, cbox, band):
    """Markers that touch ``window`` and stay ``band`` away from the clip
    box's edges (those come from cutting the layout, not from it). Edges
    of the clip box that are the layout's own extent don't count."""
    inner = cbox.enlarged(-band, -band)
    out = []
    for rule, shape in markers:
        b = _bbox(shape)
        if not b.touches(window):
            continue
        if not inner.contains(b.p1) or not inner.contains(b.p2):
            continue
        out.append((rule, shape))
    return out


def in_scope(shape, scope, dbu):
    """Whether the marker belongs to one of the affected parts of a live check."""
    if scope is None:
        return True
    # Edge-pair markers may have a zero-width or zero-height bounding box.
    box = shape.bbox().to_itype(dbu).enlarged(1, 1)
    return not scope.interacting(db.Region(box)).is_empty()


def _to_edge(p, e):
    """The distance of the point ``p`` from the edge ``e`` (a DEdge, a single point too)."""
    dx, dy = e.p2.x - e.p1.x, e.p2.y - e.p1.y
    along = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p.x - e.p1.x) * dx + (p.y - e.p1.y) * dy) / along)) if along else 0.0
    return hypot(p.x - e.p1.x - t * dx, p.y - e.p1.y - t * dy)


def measured(shape):
    """How far the two edges of a width or space marker (a DEdgePair) are apart, um; else None."""
    if not isinstance(shape, db.DEdgePair):
        return None
    a, b = shape.first, shape.second
    return min(_to_edge(a.p1, b), _to_edge(a.p2, b), _to_edge(b.p1, a), _to_edge(b.p2, a))


def describe(rule, shape):
    """A tier-0 marker in words, "met1 space 0.10 (min 0.14)" for the rule "met1 space < 0.14"; other rules as they
    are."""
    what, _, least = rule.partition(" < ")
    value = measured(shape)
    try:
        least = float(least)
    except ValueError:
        return rule
    return rule if value is None else "%s %s (min %s)" % (what, um(value, below=least), um(least))


def short(rule, shape):
    """A deck marker's label: its rule's name and, for two edges that are apart, how far: "m1.2 0.10"."""
    name, value = rule.split()[0].rstrip(":"), measured(shape)
    return "%s %s" % (name, um(floor(value * 1000 + 1e-3) / 1000)) if value else name


def to_rdb(rdb, cell_name, results, title="Live DRC"):
    """Fill ``rdb`` (a klayout.rdb.ReportDatabase) with {tier: markers}, a category per rule. A tier-0 entry also says
    what was measured (``describe``); its category doesn't, so that it stays the same from check to check."""
    rdb.description = title
    rdb.top_cell_name = cell_name
    cell = rdb.create_cell(cell_name)
    cats = {}
    for tier, markers in sorted(results.items()):
        for rule, shape in markers:
            name = f"RustDRC {rule}" if tier == RUST_TIER else "T%d %s" % (tier, rule)
            if name not in cats:
                cats[name] = rdb.create_category(name)
            item = rdb.create_item(cell.rdb_id(), cats[name].rdb_id())
            item.add_value(shape)
            if tier == 0 and (text := describe(rule, shape)) != rule:
                item.add_value(text)
    return rdb
