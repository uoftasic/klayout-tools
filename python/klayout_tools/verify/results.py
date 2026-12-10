"""Markers: keep those that belong to the window, put them in a report."""

import klayout.db as db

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


def to_rdb(rdb, cell_name, results, title="Live DRC"):
    """Fill ``rdb`` (a klayout.rdb.ReportDatabase) with {tier: markers}."""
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
    return rdb
