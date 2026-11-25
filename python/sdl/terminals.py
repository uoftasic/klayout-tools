"""Where a placed device's terminals are, read from its geometry.

Magic-backed cells carry terminal labels on sky130A (``D0``, ``S1``, ``G0`` ...
on li) but none on gf180mcuD, so MOS terminals are found from the layers,
which works for both: the S/D strips are the gate layer's diffusion minus
poly, ordered across the gates; Magic numbers them from the left (bottom),
strip 0 is a drain and they alternate D, S, D, ... Each gate is a poly
polygon over diffusion. B is the tap inside the cell when it has one, or, on a
PDK without a tap layer, the diffusion that touches no gate (the guard ring);
a tapless unit's body is the substrate or the well: no terminal.

``label_terminals`` reads the sky130A labels; tests use it to check the
geometric ones.
"""

from dataclasses import dataclass

import klayout.db as db


@dataclass
class Terminal:
    instance: str
    name: str          # D, G, S, B
    layer: str         # the conductor to probe: "sd", a gate-poly layer name, or the tap layer
    at: object         # db.DPoint, top coordinates
    box: object        # db.DBox of the terminal shape, top coordinates


def inside_point(poly, dbu):
    """A DPoint strictly inside a db.Polygon: the centre of its largest convex piece."""
    pieces = poly.decompose_convex() if hasattr(poly, "decompose_convex") else poly.decompose_trapezoids()
    best = max(pieces, key=lambda q: q.area())
    return best.bbox().to_dtype(dbu).center()


def _region(layout, cell, ld):
    li = layout.find_layer(*ld)
    return db.Region(cell.begin_shapes_rec(li)) if li is not None else db.Region()


def mos_terminals(layout, inst, name, table):
    """Terminals of a placed MOS PCell instance, in the coordinates of its parent."""
    cell = layout.cell(inst.cell_index)
    diff_l, poly_l = table.gate
    diff = _region(layout, cell, table.layer(diff_l)).merged()
    poly = _region(layout, cell, table.layer(poly_l)).merged()
    gates = (diff & poly).merged()
    sd = (diff - poly).merged()
    if gates.is_empty() or sd.is_empty():
        return []
    vertical = all(p.bbox().height() >= p.bbox().width() for p in gates.each())   # gate stripes run in y
    key = (lambda p: p.bbox().center().x) if vertical else (lambda p: p.bbox().center().y)
    # only the strips that touch a gate (a guard ring of diffusion, as on gf180mcuD, doesn't)
    strips = sorted(sd.interacting(gates.sized(1)).each(), key=key)
    t = inst.dcplx_trans
    dbu = layout.dbu
    out = []
    for k, p in enumerate(strips):
        b = p.bbox().to_dtype(dbu)
        out.append(Terminal(name, "D" if k % 2 == 0 else "S", "sd", t * inside_point(p, dbu), t * b))
    for p in sorted(gates.each(), key=key):
        # the box is the whole poly shape (contact pad included), the probe point is on the channel
        shape = poly.interacting(db.Region(p))
        b = shape.bbox().to_dtype(dbu)
        out.append(Terminal(name, "G", poly_l, t * inside_point(p, dbu), t * b))
    if "tap" in table.layers:
        body = [(p, "tap") for p in _region(layout, cell, table.layer("tap")).merged().each()]
    else:
        # no tap layer (gf180mcuD): the body tie is diffusion too, the part that touches no gate (a guard ring)
        body = [(p, "sd") for p in sd.not_interacting(gates.sized(1)).each()]
    for p, layer in body[:1]:
        b = p.bbox().to_dtype(dbu)
        out.append(Terminal(name, "B", layer, t * inside_point(p, dbu), t * b))   # a ring's centre is a hole
    return out


def label_terminals(layout, inst, name, label_ld):
    """{label text: DPoint in parent coordinates} of the texts on ``label_ld`` in the instance's cell."""
    cell = layout.cell(inst.cell_index)
    li = layout.find_layer(*label_ld)
    out = {}
    if li is None:
        return out
    it = cell.begin_shapes_rec(li)
    t = inst.dcplx_trans
    while not it.at_end():
        sh = it.shape()
        if sh.is_text():
            out[sh.text.string] = t * (it.dtrans() * sh.dtext.position())
        it.next()
    return out


def terminals(layout, top, sidecar, table):
    """[Terminal] of every linked instance in ``top`` (MOS only for now)."""
    from .importer import instances_by_name
    out = []
    for name, inst in instances_by_name(top).items():
        spec = sidecar["instances"].get(name)
        if spec is None or spec.get("kind") != "mos":
            continue
        out.extend(mos_terminals(layout, inst, name, table))
    return out
