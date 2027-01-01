"""Where a placed device's terminals are, read from its geometry.

Magic-backed cells carry terminal labels on sky130A (``D0``, ``S1``, ``G0`` ...
on li) but none on gf180mcuD, so MOS terminals are found from the layers,
which works for both: the S/D strips are the gate layer's diffusion minus
poly, ordered across the gates; Magic numbers them from the left (bottom),
strip 0 is a drain and they alternate D, S, D, ... Each gate is a poly
polygon over diffusion. B is the tap inside the cell when it has one, or, on a
PDK without a tap layer, the diffusion that touches no gate (the guard ring);
a tapless unit's body is the substrate or the well: no terminal. A drain-extended
transistor (sky130A's ``g5v0d16v0``, gf180mcuD's ``10v0_asym``) has only sources
beside its gates; its drains are the bars contacted in the drift wells, and B is
the ring round them.

Resistors (``res_terminals``): P and M are the heads, the first metal above
the poly that touches a contact on the resistor's poly outside its body
marker (``Table.cut_out``), P at the far end of the body (Magic's R1, the top
pin in xschem), M at the near end; B as for MOS. Capacitors
(``cap_terminals``): on the metal above a cut that lands on the top plate, P
is the shape over the plate's marker and M the one that is not (the strip
tied down to the bottom plate).

Diodes and bipolar transistors (``ring_terminals``, kind ``rings``): Magic
draws them as concentric pieces (a diode's diffusion inside its well tap ring,
a BJT's emitter inside its base ring inside its collector ring), so the cell's
separately connected pieces, ordered by the size of their outline, are the
terminals the map's ``rings`` names, innermost first; each is probed on its
lowest metal (li on sky130A, metal1 on gf180mcuD). Cells with pin labels (the
sky130A MOM capacitors, kind ``pinlabels``): the label texts anywhere in the
cell that the map's ``labels`` names.

``label_terminals`` reads the sky130A labels; tests use it to check the
geometric ones.
"""

from dataclasses import dataclass

import klayout.db as db
from klayout_tools.core import props


@dataclass
class Terminal:
    instance: str
    name: str          # D, G, S, B
    layer: str         # the conductor to probe: "sd", a gate-poly layer name, or the tap layer
    at: object         # db.DPoint, top coordinates
    box: object        # db.DBox of the terminal shape, top coordinates
    pin: bool = False  # True for explicit pin/port labels (preferred over internal metal)


def inside_point(poly, dbu):
    """A DPoint strictly inside a db.Polygon (or SimplePolygon): the centre of its largest convex piece."""
    if not hasattr(poly, "decompose_convex"):
        poly = db.Polygon(poly)          # a SimplePolygon has neither decomposition
    pieces = poly.decompose_convex()
    best = max(pieces, key=lambda q: q.area())
    if best.is_box():
        return best.bbox().to_dtype(dbu).center()
    corners = list(best.each_point())           # with 45 degree edges the centre of the box can be outside
    return db.DPoint(sum(p.x for p in corners) * dbu / len(corners), sum(p.y for p in corners) * dbu / len(corners))


def _region(layout, cell, ld):
    li = layout.find_layer(*ld)
    return db.Region(cell.begin_shapes_rec(li)) if li is not None else db.Region()


def gates_run_in_y(gates, strips):
    """Whether a transistor's gate stripes run in y: its gates and its diffusion ``strips`` (Regions) then follow each
    other in x. The shape of a gate doesn't tell, a finger can be narrower than it is long."""
    centres = db.Box()
    for region in (gates, strips):
        for p in region.each():
            centres += p.bbox().center()
    return centres.width() >= centres.height()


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
    # only the strips that touch a gate (a guard ring of diffusion, as on gf180mcuD, doesn't)
    strips = sd.interacting(gates.sized(1))
    key = (lambda p: p.bbox().center().x) if gates_run_in_y(gates, strips) else (lambda p: p.bbox().center().y)
    strips = sorted(strips.each(), key=key)
    t = inst.dcplx_trans
    dbu = layout.dbu
    out = []
    # strips alternate drain, source from the left; swapped (PLC-3: abutment on an even-finger device's source)
    first, other = ("S", "D") if str(inst.property(props.MOS_SWAP)) == "1" else ("D", "S")
    # a drain-extended transistor has only its sources beside the gates; its drains are bars in the drift wells
    body = _body(layout, cell, table, sd, gates)
    drains = [q for q in body if not q[0].holes()] if len(strips) < gates.count() + 1 else []
    if drains:
        first = other = "S"
        body = [q for q in body if q[0].holes()]
    for k, p in enumerate(strips):
        b = p.bbox().to_dtype(dbu)
        out.append(Terminal(name, first if k % 2 == 0 else other, "sd", t * inside_point(p, dbu), t * b))
    for p in sorted(gates.each(), key=key):
        # the box is the whole poly shape (contact pad included), the probe point is on the channel
        shape = poly.interacting(db.Region(p))
        b = shape.bbox().to_dtype(dbu)
        out.append(Terminal(name, "G", poly_l, t * inside_point(p, dbu), t * b))
    for p, layer in sorted(drains, key=lambda q: key(q[0])):
        out.append(Terminal(name, "D", layer, t * inside_point(p, dbu), t * p.bbox().to_dtype(dbu)))
    for p, layer in body[:1]:
        b = p.bbox().to_dtype(dbu)
        out.append(Terminal(name, "B", layer, t * inside_point(p, dbu), t * b))   # a ring's centre is a hole
    return out


def _body(layout, cell, table, sd, gates):
    """[(polygon, probe layer)] of the body tie: the tap, or, without a tap layer (gf180mcuD), the diffusion that
    touches no gate (a guard ring)."""
    if "tap" in table.layers:
        return [(p, "tap") for p in _region(layout, cell, table.layer("tap")).merged().each()]
    return [(p, "sd") for p in sd.not_interacting(gates.sized(1)).each()]


def res_terminals(layout, inst, name, table):
    """P, M (the heads) and B of a placed poly-resistor PCell instance, in its parent's coordinates."""
    cell = layout.cell(inst.cell_index)
    diff_l, poly_l = table.gate
    marker = next((m for c, m in table.cut_out if c == poly_l), None)
    poly = _region(layout, cell, table.layer(poly_l)).merged()
    body = _region(layout, cell, table.layer(marker)).merged() if marker else db.Region()
    cut, head_l = next((c, b) for a, c, b in table.connect if a == poly_l)
    contacts = _region(layout, cell, table.layer(cut)) & (poly - body)
    heads = _region(layout, cell, table.layer(head_l)).merged().interacting(contacts)
    if heads.count() < 2:
        return []
    bb = (body if not body.is_empty() else poly).bbox()
    vertical = bb.height() >= bb.width()
    key = (lambda p: p.bbox().center().y) if vertical else (lambda p: p.bbox().center().x)
    ends = sorted(heads.each(), key=key)
    t, dbu = inst.dcplx_trans, layout.dbu
    out = [Terminal(name, "M", head_l, t * inside_point(ends[0], dbu), t * ends[0].bbox().to_dtype(dbu)),
           Terminal(name, "P", head_l, t * inside_point(ends[-1], dbu), t * ends[-1].bbox().to_dtype(dbu))]
    diff = _region(layout, cell, table.layer(diff_l)).merged()
    sd, gates = (diff - poly).merged(), (diff & poly).merged()
    bodies = _body(layout, cell, table, sd, gates)
    if bodies and bodies[0][1] == "sd":
        # no tap layer (gf180mcuD): bare diffusion round the resistor is a body only where a contact lands on it;
        # otherwise the body is the substrate and has no terminal to connect
        diff_cut = next((c for a, c, b in table.connect if a == diff_l), None)
        contacts_d = _region(layout, cell, table.layer(diff_cut)) if diff_cut else db.Region()
        bodies = [(p, layer) for p, layer in bodies if not (db.Region(p) & (contacts_d - poly)).is_empty()]
    for p, layer in bodies[:1]:
        out.append(Terminal(name, "B", layer, t * inside_point(p, dbu), t * p.bbox().to_dtype(dbu)))
    return out


def cap_terminals(layout, inst, name, table):
    """P (top plate) and M (bottom plate) of a placed MIM-capacitor PCell instance."""
    cell = layout.cell(inst.cell_index)
    cuts = {c: b for a, c, b in table.connect}
    for cut, marker in table.cut_out:
        if cut not in cuts or marker not in table.layers:
            continue
        plate = _region(layout, cell, table.layer(marker)).merged()
        if plate.is_empty():
            continue
        upper_l = cuts[cut]
        upper = _region(layout, cell, table.layer(upper_l)).merged()
        top = upper.interacting(plate)
        bottom = upper.not_interacting(plate).interacting(_region(layout, cell, table.layer(cut)))
        if top.is_empty() or bottom.is_empty():
            continue
        t, dbu = inst.dcplx_trans, layout.dbu
        tp = max(top.each(), key=lambda p: p.area())
        bp = max(bottom.each(), key=lambda p: p.area())
        return [Terminal(name, "P", upper_l, t * inside_point(tp, dbu), t * tp.bbox().to_dtype(dbu)),
                Terminal(name, "M", upper_l, t * inside_point(bp, dbu), t * bp.bbox().to_dtype(dbu))]
    return []


def labelled_terminals(layout, inst, name, table, names=("D", "G", "S", "B", "P", "M")):
    """Terminals from the cell's own pin labels (cells that carry them, e.g. PWR_FINGER, DECAP): a text named like a
    terminal on a metal's label layer, the shape of that metal under it as the box. Only texts in the cell
    itself count, not the labels of the devices inside it (Magic's G, S0, ...)."""
    cell = layout.cell(inst.cell_index)
    t, dbu = inst.dcplx_trans, layout.dbu
    out, seen = [], set()
    for metal, ld in table.label.items():
        li = layout.find_layer(*ld)
        if li is None or metal not in table.layers:
            continue
        conductor = _region(layout, cell, table.layer(metal)).merged()
        for sh in cell.shapes(li).each():
            if sh.is_text() and sh.text.string in names and sh.text.string not in seen:
                p = sh.dtext.position()
                under = conductor.interacting(db.Region(db.DBox(p, p).enlarged(0.001, 0.001).to_itype(dbu)))
                box = under.bbox().to_dtype(dbu) if not under.is_empty() else db.DBox(p, p)
                out.append(Terminal(name, sh.text.string, metal, t * p, t * box, pin=True))
                seen.add(sh.text.string)
    return out


_PIECES = {}          # (layout id, cell index) -> [(DBox, layer, DPoint)] of a ring cell, in its own coordinates


def _pieces(layout, cell_index, table):
    """The separately connected conductor pieces of a cell, smallest outline first: (outline, the lowest metal
    the piece has, a point on it)."""
    key = (id(layout), cell_index, layout.cell(cell_index).name, table.name)
    if key in _PIECES:
        return _PIECES[key]
    from .check import extract
    metals = [m for m, _, _, _ in table.stack]
    tmp = layout.create_cell("__sdl_pieces")
    try:
        tmp.insert(db.CellInstArray(cell_index, db.Trans()))
        l2n, regions = extract(layout, tmp, table)
        circuit = l2n.netlist().circuit_by_name(tmp.name)
        out = []
        for net in (circuit.each_net() if circuit else []):
            outline, probe = db.Box(), None
            for name, reg in regions.items():
                shapes = l2n.shapes_of_net(net, reg, True)
                if shapes.is_empty():
                    continue
                outline += shapes.bbox()
                if name in metals and (probe is None or metals.index(name) < metals.index(probe[0])):
                    probe = (name, shapes)
            if probe is None:
                continue
            poly = max(probe[1].merged().each(), key=lambda q: q.area())
            out.append((outline.to_dtype(layout.dbu), probe[0], inside_point(poly, layout.dbu)))
        out.sort(key=lambda t: t[0].width() * t[0].height())
    finally:
        layout.delete_cell(tmp.cell_index())
    _PIECES[key] = out
    return out


def ring_terminals(layout, inst, name, table, spec):
    """Terminals of a diode or BJT cell: its pieces, smallest outline first, named by ``spec["rings"]``."""
    t = inst.dcplx_trans
    return [Terminal(name, tname, layer, t * at, t * box)
            for tname, (box, layer, at) in zip(spec["rings"], _pieces(layout, inst.cell_index, table)) if tname]


def pinlabel_terminals(layout, inst, name, table, spec):
    """Terminals from pin labels anywhere in the cell (``spec["labels"]``: {label text: terminal}), on the metal of
    the label's layer, probed at the label."""
    cell = layout.cell(inst.cell_index)
    t, dbu = inst.dcplx_trans, layout.dbu
    want = spec.get("labels", {})
    out, seen = [], set()
    for metal, ld in table.label.items():
        li = layout.find_layer(*ld)
        if li is None or metal not in table.layers:
            continue
        conductor = _region(layout, cell, table.layer(metal)).merged()
        it = cell.begin_shapes_rec(li)
        while not it.at_end():
            sh = it.shape()
            if sh.is_text() and sh.text.string in want and want[sh.text.string] not in seen:
                p = it.dtrans() * sh.dtext.position()
                under = conductor.interacting(db.Region(db.DBox(p, p).enlarged(0.001, 0.001).to_itype(dbu)))
                if not under.is_empty():
                    out.append(Terminal(name, want[sh.text.string], metal, t * p, t * under.bbox().to_dtype(dbu),
                                        pin=True))
                    seen.add(want[sh.text.string])
            it.next()
    return out


FINDERS = {"mos": mos_terminals, "res": res_terminals, "cap": cap_terminals, "labels": labelled_terminals}
def block_terminals(layout, inst, name, table, spec):
    """Terminals of an instance of a block cell (``importer`` kind "block"): the block's port labels in its cell."""
    return labelled_terminals(layout, inst, name, table, tuple(spec["terminals"]))


SPEC_FINDERS = {"rings": ring_terminals, "pinlabels": pinlabel_terminals,    # these read the instance's spec
                "block": block_terminals,
                "stdcell": block_terminals,   # a standard cell (SCH-4): its pin labels on metal
                "array": block_terminals}     # a matched CC_ARRAY (matching.arrays): its trunk and ring pin labels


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


def terminals(layout, top, sidecar, table, extracted=None, swapped=None):
    """[Terminal] of every linked instance in ``top`` (MOS, poly resistors, MIM and MOM capacitors, diodes,
    BJTs). A transistor wired with source and drain the other way round (``source_drain.swapped``) has its strips
    named so. ``extracted``: (LayoutToNetlist, {layer: Region}) of ``top`` for that, when the caller has one;
    ``swapped``: the names to take as swapped instead of reading them from the wiring."""
    from . import source_drain
    found = placed(layout, top, sidecar, table)
    if swapped is None:
        swapped = source_drain.swapped(layout, top, sidecar, table, found, extracted)
    return source_drain.turn(found, swapped)


def placed(layout, top, sidecar, table):
    """``terminals`` by their place in the cells alone: strips alternate drain, source, whatever is wired to them."""
    from .importer import instances_by_name
    from . import well_groups
    out = []
    for name, inst in instances_by_name(top).items():
        spec = sidecar["instances"].get(name)
        if not spec:
            continue
        kind = spec.get("kind")
        if "rtl" in spec:
            from . import extensions
            out.extend(extensions.get("rtl").terminals(layout, inst, name, table, spec))
        elif kind in SPEC_FINDERS:
            out.extend(SPEC_FINDERS[kind](layout, inst, name, table, spec))
        elif kind in FINDERS:
            out.extend(FINDERS[kind](layout, inst, name, table))
    return out + well_groups.body_terminals(layout, top, sidecar, table)


def by_net(layout, top, sidecar, table, extracted=None, swapped=None):
    """{net: [Terminal]}: every linked instance terminal, by its schematic net (``terminals``)."""
    out = {}
    for t in terminals(layout, top, sidecar, table, extracted, swapped):
        net = sidecar["instances"][t.instance]["terminals"].get(t.name)
        if net is not None:
            out.setdefault(net, []).append(t)
    return out
