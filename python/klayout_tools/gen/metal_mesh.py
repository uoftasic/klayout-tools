"""METAL_MESH (roadmap GEN-1): a mesh of metal strips over an outline, tied to one net.

    regions, report = mesh(outline, [("met1", "h", 1.0, 4.0), ("met2", "v", 1.0, 4.0)], keepouts=[...])

Each layer is a list of strips: direction ``h`` (along x) or ``v``, width and pitch (um), starting at the
outline's lower left corner plus ``offset``. The strips are clipped to the outline minus the keep-outs, which
are kept the layer's spacing away (its wide-metal spacing for strips past the PDK's wide threshold). What is left
narrower than the layer's minimum width, or smaller than its minimum area, is dropped. Where two consecutive
layers cross, a via array joins them: the largest array of the PDK's fixed-size cuts that fits inside the
crossing with both metals' enclosures (gf180mcuD's larger spacing for arrays of 4 x 4 and more), with a pad on
every metal in between when the two layers are not neighbours in the stack. Pieces the vias do not join to the
rest (cut off by a keep-out, or with no crossing large enough for a cut) would float: they are dropped and
counted. ``slot_above`` (um): a strip wider than this is drawn as parallel strips, ``slot_above`` wide at most,
the layer's wide spacing apart (slots), so no piece of the mesh is wide metal.

The net's label goes on every layer of the mesh, inside its largest piece. Report: per layer the strips drawn,
area and density over the outline, the pieces dropped; per cut layer the cuts. A layer denser than the PDK's
maximum density (sky130A 60 %, met5 76 %; gf180mcuD has a minimum only) is flagged: fill cannot lower it.

Layer names are the generators' generic ones (``met1`` ... ``met5``; ``li`` on sky130A), as VIA_STACK takes them.
"""

import math

import klayout.db as db
from klayout_tools import pdk as pdk_rules

from .rules import _NAMES, PDKS


class MeshError(ValueError):
    def __init__(self, msg, param=None):
        super().__init__(msg)
        self.param = param


def _metal_rule(t, names, metal, key):
    k = "%s_%s" % (names[metal], key)
    return t.um(k) if k in t.rules else None


def _stack(pdk):
    return [s[0] for s in PDKS[pdk]["stack"]]


def _plan(layers, pdk):
    """Checked layer specs, bottom to top: [(metal, dir, width, pitch, space)]."""
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    order = _stack(pdk)
    out, seen = [], set()
    for i, spec in enumerate(layers):
        if len(spec) != 4:
            raise MeshError("a layer is (metal, h or v, width, pitch)", "layers")
        metal, d, w, p = spec
        if metal not in order:
            raise MeshError("metals are %s, not %s" % (", ".join(order), metal), "layers")
        if metal in seen:
            raise MeshError("%s is given twice" % metal, "layers")
        seen.add(metal)
        if d not in ("h", "v"):
            raise MeshError("%s: the direction is h or v, not %r" % (metal, d), "layers")
        wmin = _metal_rule(t, names, metal, "w")
        if w < wmin - 1e-9:
            raise MeshError("%s strips must be at least %g um wide" % (metal, wmin), "layers")
        space = _metal_rule(t, names, metal, "s")
        wide = t.rules.get(names[metal] + "_s_wide")
        if wide is not None and w > wide.wide - 1e-9:
            space = wide.value
        if p - w < space - 1e-9:
            raise MeshError("%s: a pitch of %g um leaves %g um between %g um strips; %s needs %g um"
                            % (metal, p, p - w, w, metal, space), "layers")
        out.append((metal, d, w, p, space))
    if not out:
        raise MeshError("no layers", "layers")
    out.sort(key=lambda s: order.index(s[0]))
    return out


def _region(shape, dbu):
    if isinstance(shape, db.Region):
        return shape.dup()
    if isinstance(shape, (db.DBox, db.DPolygon, db.DSimplePolygon)):
        return db.Region(shape.to_itype(dbu) if not isinstance(shape, db.DBox) else
                         db.Polygon(shape.to_itype(dbu)))
    if isinstance(shape, (db.Box, db.Polygon)):
        return db.Region(shape)
    raise MeshError("the outline is a box or a polygon", "shape")


def _snap(v, g, up=True):
    return (math.ceil(v / g - 1e-9) if up else math.floor(v / g + 1e-9)) * g


def _strips(bbox, usable, metal, d, w, p, space, offset, slot_above, g, dbu):
    """Region of one layer's strips (dbu)."""
    wd, pd = int(_snap(w / dbu, g)), int(_snap(p / dbu, g))
    pieces = [(0, wd)]
    if slot_above and w > slot_above + 1e-9:
        sd = round(space / dbu)
        n = int(math.ceil((wd + sd) / (round(slot_above / dbu) + sd) - 1e-9))
        sub = int(_snap((wd - (n - 1) * sd) / n, g, up=False))
        if sub <= 0:
            raise MeshError("%s: no room for slots in a %g um strip" % (metal, w), "slot_above")
        pieces = [(k * (sub + sd), k * (sub + sd) + sub) for k in range(n)]
    off = int(_snap(offset / dbu, g))
    boxes = []
    if d == "h":
        y = bbox.bottom + off
        while y < bbox.top:
            boxes += [db.Box(bbox.left, y + a, bbox.right, y + b) for a, b in pieces]
            y += pd
    else:
        x = bbox.left + off
        while x < bbox.right:
            boxes += [db.Box(x + a, bbox.bottom, x + b, bbox.top) for a, b in pieces]
            x += pd
    return db.Region(boxes) & usable


def _open(region, wmin, g):
    """``region`` without the parts narrower than ``wmin`` (dbu), on the grid."""
    h = int(_snap(wmin / 2.0, g))
    return region.sized(-h + 1).sized(h - 1) & region if h > 1 else region


def _cuts(crossing, cut, space, enc, g, array_space=None):
    """Region of cuts (dbu) inside ``crossing``, each enclosed by ``enc``: per polygon, the largest centred array in
    its bounding box, keeping the cuts whose enclosure lies inside the crossing."""
    out = db.Region()
    for poly in crossing.each():
        bb = poly.bbox()
        sp = space
        for _ in range(2):
            nx = max(0, (bb.width() - 2 * enc - cut) // (cut + sp) + 1) if bb.width() >= cut + 2 * enc else 0
            ny = max(0, (bb.height() - 2 * enc - cut) // (cut + sp) + 1) if bb.height() >= cut + 2 * enc else 0
            if array_space and nx >= 4 and ny >= 4 and sp != array_space:
                sp = array_space
                continue
            break
        if not nx or not ny:
            continue
        x0 = bb.left + int(_snap((bb.width() - (nx * cut + (nx - 1) * sp)) / 2.0, g, up=False))
        y0 = bb.bottom + int(_snap((bb.height() - (ny * cut + (ny - 1) * sp)) / 2.0, g, up=False))
        cand = db.Region([db.Box(x0 + i * (cut + sp) - enc, y0 + j * (cut + sp) - enc,
                                 x0 + i * (cut + sp) + cut + enc, y0 + j * (cut + sp) + cut + enc)
                          for i in range(nx) for j in range(ny)])
        cand.merged_semantics = False
        keep = cand.inside(db.Region(poly))
        # each kept cut on its own (grown, the boxes touch: a merged sizing would join them into bars)
        out.insert([db.Box(b.left + enc, b.bottom + enc, b.right - enc, b.top - enc)
                    for b in (q.bbox() for q in keep.each())])
    return out


def mesh(outline, layers=(("met1", "h", 1.0, 4.0), ("met2", "v", 1.0, 4.0)), keepouts=(), offset=0.0,
         slot_above=0.0, label="", dbu=0.001, pdk="sky130A"):
    """({layer name: Region in dbu}, report). ``outline``: DBox/DPolygon (um) or Region (dbu). ``keepouts``: a list
    of those, kept clear on every layer, or {metal: [shapes] or Region} kept clear on that metal only (key None:
    on all), as ``existing`` gives them."""
    R = PDKS[pdk]
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    g = max(1, round(R["grid"] / dbu))
    spec = _plan(layers, pdk)
    area_out = _region(outline, dbu).merged()
    if area_out.is_empty():
        raise MeshError("the outline is empty", "shape")
    bbox = area_out.bbox()
    by_layer = keepouts if isinstance(keepouts, dict) else {None: keepouts}
    keeps = {}
    for key, shapes in by_layer.items():
        r = db.Region()
        for k in ([shapes] if isinstance(shapes, db.Region) else shapes):
            r += _region(k, dbu)
        keeps[key] = r.merged()

    def keep_for(m):
        return keeps.get(None, db.Region()) + keeps.get(m, db.Region())

    metal = {}
    for m, d, w, p, space in spec:
        usable = area_out - keep_for(m).sized(round(space / dbu))
        r = _strips(bbox, usable, m, d, w, p, space, offset, slot_above, g, dbu)
        r = _open(r, round(_metal_rule(t, names, m, "w") / dbu), g)
        amin = (_metal_rule(t, names, m, "area") or 0) / dbu / dbu
        metal[m] = r.merged().with_area(int(amin), None, False) if amin else r.merged()

    # via arrays where consecutive layers cross, pads on the metals in between
    order = _stack(pdk)
    levels = {s[0]: s for s in R["stack"]}
    cuts = {}
    pads = {}
    joins = []           # (lower metal, upper metal, region of crossings that got cuts)
    for (lo, *_), (hi, *_) in zip(spec, spec[1:]):
        crossing = metal[lo] & metal[hi]
        for k in range(order.index(lo) + 1, order.index(hi)):
            # a pad on a metal in between keeps that metal's spacing from what is there
            mid = order[k]
            near = keep_for(mid)
            if not near.is_empty():
                crossing = crossing.not_interacting(near.sized(round(_metal_rule(t, names, mid, "s") / dbu)))
        got = None
        for k in range(order.index(lo), order.index(hi)):
            below, above = order[k], order[k + 1]
            lv = levels[below]
            cut_name, csize, cspace = lv[3], lv[4], lv[5]
            enc = round(max(lv[6], lv[7]) / dbu)
            arr = t.rules.get(names[cut_name] + "_s_array") if cut_name in names else None
            c = _cuts(crossing, round(csize / dbu), round(cspace / dbu), enc, g,
                      round(arr.value / dbu) if arr is not None else None)
            cuts[cut_name] = cuts.get(cut_name, db.Region()) + c
            hit = crossing.interacting(c)
            got = hit if got is None else got & hit
        if order.index(hi) - order.index(lo) > 1:
            for k in range(order.index(lo) + 1, order.index(hi)):
                pads[order[k]] = pads.get(order[k], db.Region()) + got
        joins.append((lo, hi, got))
    # cuts only in crossings that are joined all the way up
    for lo, hi, got in joins:
        for k in range(order.index(lo), order.index(hi)):
            name = levels[order[k]][3]
            cuts[name] = cuts[name].inside(got.sized(1)) if not got.is_empty() else db.Region()

    # keep the largest connected piece (pieces joined by the via'd crossings); the rest would float
    nodes = []
    for m, *_ in spec:
        nodes += [(m, poly) for poly in metal[m].each()]
    parent = list(range(len(nodes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    index = {}
    for i, (m, poly) in enumerate(nodes):
        index.setdefault(m, []).append(i)
    for k, (lo, hi, got) in enumerate(joins):
        # each joined crossing lies in one piece of each layer: pieces sharing a crossing are one
        owner = {}
        for i in index.get(lo, []) + index.get(hi, []):
            for x in (got & db.Region(nodes[i][1])).each():
                key = (k, str(x.bbox()))
                if key in owner:
                    parent[find(i)] = find(owner[key])
                else:
                    owner[key] = i
    comp = {}
    for i, (m, poly) in enumerate(nodes):
        comp.setdefault(find(i), []).append(i)
    dropped = {}
    out = {}
    if comp:
        main = max(comp.values(), key=lambda ids: sum(nodes[i][1].area() for i in ids))
        keep_ids = set(main)
        for i, (m, poly) in enumerate(nodes):
            if i in keep_ids:
                out.setdefault(m, db.Region()).insert(poly)
            else:
                dropped[m] = dropped.get(m, 0) + 1
    kept_metal = db.Region()
    for m in out:
        kept_metal += out[m]
    for name in list(cuts):
        cuts[name] = cuts[name] & kept_metal.sized(0)
    for m, r in pads.items():
        out[m] = out.get(m, db.Region()) + (r & kept_metal)
    for name, r in cuts.items():
        if not r.is_empty():
            out[name] = r

    area = area_out.area() * dbu * dbu
    rep = {"layers": {}, "cuts": {n: r.count() for n, r in cuts.items()}, "area_um2": area, "label": label,
           "dropped": dropped, "density_ok": True}
    dens_rules = (t.density or {}).get("layers", {})
    for m, *_ in spec:
        r = out.get(m, db.Region())
        dens = r.area() * dbu * dbu / area if area else 0.0
        rep["layers"][m] = {"pieces": r.count(), "area_um2": r.area() * dbu * dbu, "density": dens}
        for key, (_, limits) in dens_rules.items():
            generic = {"LI1": "li", "METALTOP": order[-1]}.get(key, key.lower().replace("metal", "met"))
            if generic == m and limits and 100 * dens > limits[1]:
                # a fill only raises the density: a mesh above the maximum stays above it
                rep["density_ok"] = False
                rep["layers"][m]["density_max"] = limits[1]
    if not out or all(out.get(m, db.Region()).is_empty() for m, *_ in spec):
        raise MeshError("nothing of the mesh fits in the outline", "shape")
    return out, rep


def existing(layout, cell, outline, layers, pdk="sky130A", skip=()):
    """{metal: Region (dbu)} of what ``cell`` already has (all levels) on each metal of the mesh's layers and on
    the metals a pad between them would use, near ``outline``: the keep-outs for a mesh drawn over existing
    layout. Instances of cells in ``skip`` (cell indices: an older mesh) are left out."""
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    order = _stack(pdk)
    spec = _plan(layers, pdk)
    lo, hi = order.index(spec[0][0]), order.index(spec[-1][0])
    area = _region(outline, layout.dbu).bbox().enlarged(2000, 2000)
    out = {}
    for m in order[lo:hi + 1]:
        it = db.RecursiveShapeIterator(layout, cell, layout.layer(*t.layer(names[m])), area)
        if skip:
            it.unselect_cells(list(skip))
        out[m] = db.Region(it).merged()
    return out


def draw(layout, cell, label="", **kw):
    """Draw the mesh into ``cell`` with ``label`` (the net) on every layer of it. Returns the report."""
    regs, rep = mesh(dbu=layout.dbu, label=label, **kw)
    insert(layout, cell, regs, label, kw.get("layers", (("met1", "h", 1.0, 4.0), ("met2", "v", 1.0, 4.0))),
           kw.get("pdk", "sky130A"))
    return rep


def insert(layout, cell, regs, label, layers, pdk="sky130A"):
    """Put ``mesh``'s regions into ``cell``, the net's label on each layer of ``layers``."""
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    for name, reg in regs.items():
        cell.shapes(layout.layer(*t.layer(names[name]))).insert(reg)
    if label:
        from klayout_tools.schematic.terminals import inside_point
        for m, *_ in _plan(layers, pdk):
            r = regs.get(m)
            if r is None or r.is_empty() or names[m] not in t.label:
                continue
            poly = max(r.each(), key=lambda q: q.area())
            at = inside_point(poly, layout.dbu)
            cell.shapes(layout.layer(*t.label[names[m]])).insert(db.DText(label, at.x, at.y))
