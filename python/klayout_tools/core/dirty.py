"""Dirty areas: what changed in a view since the last look.

``fingerprint`` is the cheap first question (did anything change at all?), asked
on every poll; ``snapshot`` and ``changed``/``difference`` flatten and merge the
geometry to say where, and are worth their cost only once the fingerprint moved.
"""

import klayout.db as db

FULL_HASH_TOP = 20000     # the polled cell: every shape hashed up to this many
FULL_HASH_CHILD = 500     # called cells: hashed up to this many, else per-layer counts and bounds


def cell_print(layout, cell, layers, limit):
    """A cell's own shapes and instances. Every shape counts unless the cell has more than ``limit``; then
    per-layer counts and bounds. Big called cells are generated devices: a parameter change makes a new cell,
    so their content seldom changes, and an edit inside one that keeps its counts and bounds goes unseen."""
    total = sum(cell.shapes(li).size() for li in layers)
    if total <= limit:
        shapes = hash(tuple((li, hash(tuple(sorted(sh.to_s() for sh in cell.shapes(li).each()))))
                            for li in layers if not cell.shapes(li).is_empty()))
    else:
        shapes = tuple((li, cell.shapes(li).size(), cell.bbox(li).to_s()) for li in layers)
    insts = hash(tuple(sorted(inst.to_s() for inst in cell.each_inst())))
    return shapes, insts


def fingerprint(layout, cell):
    """A value that changes whenever the geometry under ``cell`` does: its own shapes and instances, and those of
    every cell it calls. Comparing two is ~1000x cheaper than comparing two snapshots on a large layout."""
    layers = layout.layer_indexes()
    cells = [cell.cell_index()] + sorted(cell.called_cells())
    return tuple((ci, cell_print(layout, layout.cell(ci), layers, FULL_HASH_CHILD if i else FULL_HASH_TOP))
                 for i, ci in enumerate(cells))


def snapshot(layout, cell, box):
    """{(layer, datatype): merged Region} of ``cell`` inside DBox ``box``."""
    ibox = box.to_itype(layout.dbu)
    snap = {}
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        reg = db.Region(cell.begin_shapes_rec_touching(li, ibox)) & db.Region(ibox)
        if not reg.is_empty():
            snap[(info.layer, info.datatype)] = reg.merged()
    return snap


def _differences(before, after):
    for key in set(before) | set(after):
        a = before.get(key, db.Region())
        b = after.get(key, db.Region())
        yield a ^ b


def changed(before, after, dbu):
    """DBox around everything that differs between two snapshots, or None."""
    bb = db.Box()
    for shapes in _differences(before, after):
        bb += shapes.bbox()
    return None if bb.empty() else bb.to_dtype(dbu)


def difference(before, after):
    """The changed geometry of all layers, a Region."""
    area = db.Region()
    for shapes in _differences(before, after):
        area += shapes
    return area


def affected(edit, halo, dbu):
    """Changed geometry (``difference``) plus its DRC halo, preserving gaps between edit locations."""
    return edit.sized(int(round(halo / dbu)))
