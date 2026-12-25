"""Wiring drawn above the active cell: in the cells that place it, at any level up.

Move with routing and Remove stubs edit one cell, but a block's devices and wires can also carry wiring drawn in
the cell that places the block (a top-level wire landing on a device's drain inside ``miller_output``). That
wiring is not in the block's extraction, so a move or a stub removal in the block could open it without the
block's own check noticing. ``above`` collects it in the active cell's coordinates; ``landing`` tells what of it
touches given geometry.

    from klayout_tools.route import hier
    wiring = hier.above(layout, cell, table, box)          # {layer name: Region}, box in cell dbu
    held = hier.landing(wiring, {"met1": region}, table)   # {layer name: Region of the wiring touching it}
"""

import klayout.db as db


def _ancestors(layout, cell, trans=None, limit=64):
    """(ancestor cell, ICplxTrans from ``cell`` to it) for every placement path up the hierarchy (at most
    ``limit`` of them: a block arrayed many times is checked at its first placements)."""
    trans = trans or db.ICplxTrans()
    out = []
    for parent in cell.each_parent_inst():
        up = layout.cell(parent.parent_cell_index())
        for t in parent.child_inst().cell_inst.each_cplx_trans():    # inst() is the inverse (parent from child)
            whole = t * trans
            out.append((up, whole))
            if len(out) >= limit:
                return out
            out += _ancestors(layout, up, whole, limit - len(out))
            if len(out) >= limit:
                return out[:limit]
    return out


def stack(table):
    """The conductor and cut layer names of ``table.connect``, and {cut: (lower, upper)}."""
    names, cuts = [], {}
    for lower, cut, upper in table.connect:
        for n in (lower, cut, upper):
            if n not in names:
                names.append(n)
        cuts[cut] = (lower, upper)
    return names, cuts


def collect(shapes, region, box=None, back=None):
    """The metal of ``shapes`` (those touching ``box`` when given) added to ``region``, moved by ``back`` (an
    ICplxTrans). A label counts as a 2 dbu square at its point: it joins a net there as a wire does."""
    back = back or db.ICplxTrans()
    for shape in shapes.each_touching(box) if box is not None else shapes.each():
        if shape.is_text():
            at = back * (db.Point() + shape.text.trans.disp)
            region.insert(db.Box(at.x - 1, at.y - 1, at.x + 1, at.y + 1))
        elif shape.is_box() or shape.is_polygon() or shape.is_path():
            region.insert(shape.polygon.transformed(back))


def _metal_layers(layout, table, name):
    """The layer indexes that carry the conductor or cut ``name``: its own, its labels' and its pins'."""
    layers = [table.layer(name)] + [ld for ld in (table.label.get(name), table.pin.get(name)) if ld]
    found = (layout.find_layer(*ld) for ld in dict.fromkeys(tuple(ld) for ld in layers))
    return [li for li in found if li is not None]


def drawn(layout, cell, table, box):
    """{layer name: Region} of the wiring and labels drawn in ``cell`` itself that touch ``box`` (dbu)."""
    found = {}
    for name in stack(table)[0]:
        region = db.Region()
        for li in _metal_layers(layout, table, name):
            collect(cell.shapes(li), region, box)
        if not region.is_empty():
            found[name] = region
    return found


def above(layout, cell, table, box=None):
    """{layer name: Region} of the shapes drawn in the cells that place ``cell`` (each one's own shapes, not
    its other instances), in ``cell``'s coordinates; only those touching ``box`` (a Box in ``cell``'s dbu)
    when given. A port label or pin shape on a metal counts as that metal (``collect``). Empty for a top cell."""
    found = {}
    ancestors = _ancestors(layout, cell)
    if not ancestors:
        return found
    names, _ = stack(table)
    for name in names:
        region = db.Region()
        for li in _metal_layers(layout, table, name):
            for up, trans in ancestors:
                collect(up.shapes(li), region, box.transformed(trans) if box is not None else None, trans.inverted())
        if not region.is_empty():
            found[name] = region
    return found


def landing(wiring, own, table):
    """{layer name: Region} of the shapes of ``wiring`` (from ``above``) that connect to ``own`` ({layer name:
    Region}): on the same layer, or a cut of one on the metal of the other."""
    _, cuts = stack(table)
    hit = {}

    def add(name, region):
        if not region.is_empty():
            hit[name] = hit.get(name, db.Region()) + region

    for name, region in wiring.items():
        mine = own.get(name)
        if mine is not None:
            add(name, region.interacting(mine))
        if name in cuts:                                   # a via above on the block's metal
            for metal in cuts[name]:
                if metal in own:
                    add(name, region.interacting(own[metal]))
    for cut, (lower, upper) in cuts.items():               # the block's via under metal above
        if cut in own:
            for metal in (lower, upper):
                if metal in wiring:
                    add(metal, wiring[metal].interacting(own[cut]))
    return {name: region.merged() for name, region in hit.items()}


def touched(wiring, own, table):
    """{layer name: Region} of the shapes of ``own`` that the shapes of ``wiring`` connect to (the other side of
    ``landing``)."""
    _, cuts = stack(table)
    hit = {}

    def add(name, region):
        if not region.is_empty():
            hit[name] = hit.get(name, db.Region()) + region

    for name, region in own.items():
        if name in wiring:
            add(name, region.interacting(wiring[name]))
        if name in cuts:                                   # the block's via under metal above
            for metal in cuts[name]:
                if metal in wiring:
                    add(name, region.interacting(wiring[metal]))
    for cut, (lower, upper) in cuts.items():               # a via above on the block's metal
        if cut in wiring:
            for metal in (lower, upper):
                if metal in own:
                    add(metal, own[metal].interacting(wiring[cut]))
    return hit


def holds(wiring, layout, table):
    """{layer index: Region} that a shape of the active cell on that layer must not touch for its removal to be
    safe: the wiring above on the same layer, and the cuts above on it (or the metal above on a cut)."""
    _, cuts = stack(table)
    out = {}

    def add(name, region):
        li = layout.find_layer(*table.layer(name))
        if li is not None and region is not None and not region.is_empty():
            out[li] = out.get(li, db.Region()) + region

    for name, region in wiring.items():
        add(name, region)
    for cut, (lower, upper) in cuts.items():
        for metal in (lower, upper):
            add(metal, wiring.get(cut))
            add(cut, wiring.get(metal))
    return out
