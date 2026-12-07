"""METAL_MESH (roadmap GEN-1): a perforated metal plane or a grid of strips over an outline.

    regions, report = mesh(outline, [("met1", "plane", 0.0, 0.0)], keepouts=[...])

In plane mode, zero width and pitch select automatic slotting. Positive width and pitch specify a
fixed pattern measured across staggered slits.
The cuts leave a rim at the outline and around keep-outs. Offset and slot_above apply to strips only.

    regions, report = mesh(outline, [("met1", "h", 1.0, 4.0), ("met2", "v", 1.0, 4.0)], keepouts=[...])

Each layer is a list of strips: direction ``h`` (along x) or ``v``, width and pitch (um), starting at the
outline's lower left corner plus ``offset``. The strips are clipped to the outline minus the keep-outs, which
are kept the layer's spacing away (its wide-metal spacing for strips past the PDK's wide threshold). What is left
narrower than the layer's minimum width, or smaller than its minimum area, is dropped. Where two consecutive
layers cross, a via array joins them: the largest array of the PDK's fixed-size cuts that fits inside the
crossing with both metals' enclosures (gf180mcuD's larger spacing for arrays of 4 x 4 and more), with a pad on
every metal in between when the two layers are not neighbours in the stack (grown to that metal's minimum area,
merged where closer than its spacing; refused when still illegal). An outline notch narrower than a metal's
spacing keeps that metal half its spacing away on each side. Pieces the vias do not join to the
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
    for spec in layers:
        if len(spec) != 4:
            raise MeshError("a layer is (metal, plane/h/v, width, pitch)", "layers")
        metal, d, w, p = spec
        if metal not in order:
            raise MeshError("metals are %s, not %s" % (", ".join(order), metal), "layers")
        if metal in seen:
            raise MeshError("%s is given twice" % metal, "layers")
        seen.add(metal)
        if d not in ("plane", "h", "v"):
            raise MeshError("%s: choose plane, h or v" % metal, "layers")
        if not math.isfinite(w) or not math.isfinite(p):
            raise MeshError("%s: width and pitch must be finite" % metal, "layers")
        wmin = _metal_rule(t, names, metal, "w")
        if not (d == "plane" and w == p == 0) and w < wmin - 1e-9:
            raise MeshError("%s metal must be at least %g um wide" % (metal, wmin), "layers")
        space = _metal_rule(t, names, metal, "s")
        wide = t.rules.get(names[metal] + "_s_wide")
        if wide is not None and (d == "plane" or w > wide.wide - 1e-9):
            space = wide.value
        if d != "plane" and p - w < space - 1e-9:
            raise MeshError("%s: a pitch of %g um leaves %g um between %g um strips; %s needs %g um"
                            % (metal, p, p - w, w, metal, space), "layers")
        out.append((metal, d, w, p, space))
    if not out:
        raise MeshError("no layers", "layers")
    if len(out) > 1 and any(d == "plane" for _, d, *_ in out):
        raise MeshError("a perforated plane uses one metal layer", "layers")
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


def _square(region, h):
    """``region`` sized by ``h`` (dbu) with square corners (Manhattan in, Manhattan out)."""
    return region.sized(h, h, 5)


def _narrow_gaps(region, space, g):
    """Where ``region``'s outline has a notch or gap narrower than ``space`` (dbu): metal on both sides of it
    would be too close. Returned grown by half the spacing, on the grid, to be taken out of ``region``."""
    h = int(_snap((space - 1) / 2.0, g))
    if h <= 0 or region.is_empty():
        return db.Region()
    gaps = _square(_square(region, h), -h) - region
    return _square(gaps, int(_snap(space / 2.0, g))) if not gaps.is_empty() else gaps


def _pads(pads, metal, near, area_out, t, names, g, dbu):
    """The pads on a metal between two mesh layers made legal: grown to the metal's minimum area (inside the
    outline), merged where closer than its spacing (they are all the mesh's net). Raises MeshError when that
    leaves a pad too narrow, too small or too close to a keep-out: the pitches are then too fine for pads."""
    if pads.is_empty():
        return pads
    wmin = round(_metal_rule(t, names, metal, "w") / dbu)
    space = round(_metal_rule(t, names, metal, "s") / dbu)
    amin = (_metal_rule(t, names, metal, "area") or 0) / dbu / dbu
    r = pads.merged()
    for _ in range(4):
        small = r.with_area(None, int(math.ceil(amin)), False) if amin else db.Region()
        if small.is_empty():
            break
        grown = db.Region()
        for p in small.each():
            b = p.bbox()
            # the smallest even growth that makes the pad's box amin
            w, h = b.width(), b.height()
            d = (-(w + h) + math.sqrt((w + h) ** 2 - 4 * (w * h - amin))) / 4
            grown.insert(b.enlarged(int(_snap(max(d, 1), g)), int(_snap(max(d, 1), g))))
        r = ((r - small) + (grown & area_out)).merged()
        h = int(_snap((space - 1) / 2.0, g))
        r = (_square(_square(r, h), -h) & area_out).merged() if h > 0 else r
    bad = []
    if not r.width_check(wmin).is_empty():
        bad.append("width")
    if not r.space_check(space).is_empty():
        bad.append("spacing")
    if amin and not r.with_area(None, int(math.ceil(amin)), False).is_empty():
        bad.append("area")
    if not near.is_empty() and not r.interacting(near.sized(space)).is_empty():
        bad.append("spacing to what is already on %s" % metal)
    if bad:
        raise MeshError("the via pads on %s break its %s: give the layers coarser pitches or wider strips"
                        % (metal, ", ".join(bad)), "layers")
    return r


def _balanced_slots(lo, hi, slit, clear, grid):
    """Place the fewest slits along an axis with at most clear dbu of solid metal between them."""
    span = hi - lo
    count = max(1, (span + slit - 1) // (clear + slit))
    available = span - count * slit
    return [lo + i * slit + int(_snap(available * (i + 1) / (count + 1), grid, up=False))
            for i in range(count)]


def _auto_plane(usable, interior, space, hole_area, limit, g, metal):
    """Try widely spaced minimum-width slits first and verify the remaining solid width."""
    if limit is None:
        return usable
    radius = limit // 2
    wide = usable.sized(-radius)
    if wide.is_empty():
        return usable
    reachable = wide.sized(radius)

    # Use at least a 2:1 slit. Some layers require a longer opening to pass minimum hole area.
    short = space
    long = max(2 * short, (int(hole_area) // (short * g) + 1) * g)
    bb = usable.bbox()
    axes = [(short, long), (long, short)] if bb.height() > bb.width() else [(long, short), (short, long)]
    for fraction in (1.0, 0.875, 0.75, 0.5):
        clear = int(_snap((limit - g) * fraction, g, up=False))
        best = None
        for sx, sy in axes:
            xs = _balanced_slots(bb.left, bb.right, sx, clear, g)
            ys = _balanced_slots(bb.bottom, bb.top, sy, clear, g)
            slits = db.Region([db.Box(x, y, x + sx, y + sy) for x in xs for y in ys])
            # A slit outside the wide region's reach cannot fix a width violation.
            slits = slits.interacting(reachable)
            openings = _open(slits & interior, short, g).merged()
            if hole_area:
                openings = openings.with_area(math.floor(hole_area) + 1, None, False)
            result = usable - openings
            if result.sized(-radius).is_empty() and (best is None or result.area() > best.area()):
                best = result
        if best is not None:
            return best
    raise MeshError("%s: cannot meet the width limit with interior slits around the protected metal" % metal,
                    "shape")


def _plane(usable, protected, m, width, pitch, space, t, names, g, dbu):
    """Subtract a lattice of openings while retaining metal along the usable boundary."""
    wmin = int(_snap(_metal_rule(t, names, m, "w") / dbu, g))
    if usable.is_empty():
        return usable
    smin = int(_snap(space / dbu, g))
    hole_min = (_metal_rule(t, names, m, "hole_area") or 0) / dbu**2
    interior = usable.sized(-wmin) - protected.sized(wmin)
    if width == pitch == 0:
        limit = _metal_rule(t, names, m, "w_max_unslotted")
        return _auto_plane(usable, interior, smin, hole_min, round(limit / dbu) if limit else None, g, m)

    web = int(_snap(width / dbu, g))
    step = int(_snap(pitch / dbu, g))
    gap = step - web
    if gap < smin or 4 * gap**2 <= hole_min:
        raise MeshError("%s: increase the pitch to leave room for legal openings" % m, "layers")
    bb = usable.bbox()
    vertical = bb.height() > bb.width()
    u0, v0, u1, v1 = (bb.bottom, bb.left, bb.top, bb.right) if vertical else (
        bb.left, bb.bottom, bb.right, bb.top)
    rim = max(wmin, int(_snap(web / 2, g)))
    start_u, start_v = (int(_snap(edge + rim, g)) for edge in (u0, v0))
    slits = db.Region()
    for row, v in enumerate(range(start_v, v1, step)):
        start = start_u - 2 * step if row % 2 else start_u
        for u in range(start, u1, 4 * step):
            rect = db.Box(v, u, v + gap, u + 4 * gap) if vertical else db.Box(u, v, u + 4 * gap, v + gap)
            slits.insert(rect)
    openings = _open(slits & interior, smin, g).merged()
    if hole_min:
        openings = openings.with_area(math.floor(hole_min) + 1, None, False)
    return usable - openings


def _cuts(crossing, cut, space, enc, g, array_space=None):
    """(cuts, hit): the Region of cuts (dbu) inside ``crossing``, each enclosed by ``enc`` (per polygon, the largest
    centred array in its bounding box, keeping the cuts whose enclosure lies inside the crossing), and the Region
    of the crossing's polygons that got at least one."""
    out = db.Region()
    hit = []
    boxes = []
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
        if poly.is_box():
            # a rectangle holds the whole centred array (nx and ny were sized to its bounding box): no test needed
            boxes += [db.Box(x0 + i * (cut + sp), y0 + j * (cut + sp), x0 + i * (cut + sp) + cut,
                             y0 + j * (cut + sp) + cut) for i in range(nx) for j in range(ny)]
            hit.append(poly)
            continue
        cand = db.Region([db.Box(x0 + i * (cut + sp) - enc, y0 + j * (cut + sp) - enc,
                                 x0 + i * (cut + sp) + cut + enc, y0 + j * (cut + sp) + cut + enc)
                          for i in range(nx) for j in range(ny)])
        cand.merged_semantics = False
        keep = cand.inside(db.Region(poly))
        # each kept cut on its own (grown, the boxes touch: a merged sizing would join them into bars)
        kept = [db.Box(b.left + enc, b.bottom + enc, b.right - enc, b.top - enc)
                for b in (q.bbox() for q in keep.each())]
        if kept:
            boxes += kept
            hit.append(poly)
    if boxes:
        out.insert(boxes)
    return out, db.Region(hit) if hit else db.Region()


class _Owners:
    """Which of some polygons holds a point: a bucket grid over their bounding boxes, then ``Polygon.inside``."""

    def __init__(self, polys, cells=64):
        self.polys = polys
        self.buckets = {}
        if not polys:
            return
        bb = db.Box()
        for _, poly in polys:
            bb += poly.bbox()
        self.x0, self.y0 = bb.left, bb.bottom
        self.step = max(1, max(bb.width(), bb.height()) // cells + 1)
        for k, (_, poly) in enumerate(polys):
            b = poly.bbox()
            for cx in range((b.left - self.x0) // self.step, (b.right - self.x0) // self.step + 1):
                for cy in range((b.bottom - self.y0) // self.step, (b.top - self.y0) // self.step + 1):
                    self.buckets.setdefault((cx, cy), []).append(k)

    def at(self, p):
        if not self.polys:
            return None
        key = ((p.x - self.x0) // self.step, (p.y - self.y0) // self.step)
        for k in self.buckets.get(key, ()):
            i, poly = self.polys[k]
            if poly.bbox().contains(p) and poly.inside(p):
                return i
        return None


def mesh(outline, layers=(("met1", "h", 1.0, 4.0), ("met2", "v", 1.0, 4.0)), keepouts=(), offset=0.0,
         slot_above=0.0, label="", dbu=0.001, pdk="sky130A", protected=None):
    """({layer name: Region in dbu}, report). ``outline``: DBox/DPolygon (um) or Region (dbu). ``keepouts``: a list
    of those, kept clear on every layer, or {metal: [shapes] or Region} kept clear on that metal only (key None:
    on all), as ``existing`` gives them. In plane mode, ``protected`` is a Region kept solid, e.g. via enclosures."""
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
        clearance = int(_snap(space / dbu, g))
        if d == "plane" and w == p == 0 and pdk == "sky130A" and _metal_rule(t, names, m, "s_wide"):
            # Magic's wide-metal halo rounds outward when it checks attached shapes.
            clearance += g
        usable = area_out - keep_for(m).sized(clearance)
        usable -= _narrow_gaps(usable, clearance, g)
        if d == "plane":
            r = _plane(usable, db.Region() if protected is None else protected, m, w, p, space, t, names, g, dbu)
        else:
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
            c, hit = _cuts(crossing, round(csize / dbu), round(cspace / dbu), enc, g,
                           round(arr.value / dbu) if arr is not None else None)
            cuts[cut_name] = cuts.get(cut_name, db.Region()) + c
            got = hit if got is None else got & hit
        if order.index(hi) - order.index(lo) > 1:
            for k in range(order.index(lo) + 1, order.index(hi)):
                pads[order[k]] = pads.get(order[k], db.Region()) + got
        joins.append((lo, hi, got))
    # cuts only in crossings that are joined all the way up
    for lo, hi, got in joins:
        if order.index(hi) - order.index(lo) == 1 and not got.is_empty():
            continue          # one cut level: every cut was made in a crossing that got it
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
    for lo, hi, got in joins:
        # each joined crossing lies in one piece of each layer: the two pieces holding it are one
        owners = [_Owners([(i, nodes[i][1]) for i in index.get(m, [])]) for m in (lo, hi)]
        for x in got.each():
            p = x.bbox().center()
            if not x.inside(p):
                p = next(x.each_point_hull())
            a, b = owners[0].at(p), owners[1].at(p)
            if a is not None and b is not None:
                parent[find(a)] = find(b)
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
    if dropped:           # cuts of a dropped piece go with it
        for name in list(cuts):
            cuts[name] = cuts[name] & kept_metal.sized(0)
    for m, r in pads.items():
        below = levels[order[order.index(m) - 1]][3]          # the cut layer under the pad
        r = r.interacting(cuts.get(below, db.Region()))         # a pad of a kept, cut crossing
        out[m] = out.get(m, db.Region()) + _pads(r, m, keep_for(m), area_out, t, names, g, dbu)
    for name, r in cuts.items():
        if not r.is_empty():
            out[name] = r

    if spec[0][1] == "plane":
        m = spec[0][0]
        limit = _metal_rule(t, names, m, "w_max_unslotted")
        r = out.get(m)
        if limit and r is not None and not r.sized(-round(limit / (2 * dbu))).is_empty():
            raise MeshError("%s: metal exceeds the %g um width limit after cutting. "
                            "Use a narrower web or adjust the pitch or outline." % (m, limit), "layers")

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


def existing(layout, cell, outline, layers, pdk="sky130A", skip=(), ignore=None):
    """{metal: Region (dbu)} of what ``cell`` already has (all levels) on each metal of the mesh's layers and on
    the metals a pad between them would use, near ``outline``: the keep-outs for a mesh drawn over existing
    layout. ``skip`` lists cell indices to omit, and ``ignore`` is a selected shape being replaced."""
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    order = _stack(pdk)
    spec = _plan(layers, pdk)
    lo, hi = order.index(spec[0][0]), order.index(spec[-1][0])
    area = _region(outline, layout.dbu).bbox().enlarged(2000, 2000)
    out = {}
    for m in order[lo:hi + 1]:
        li = layout.layer(*t.layer(names[m]))
        it = db.RecursiveShapeIterator(layout, cell, li, area)
        if skip:
            it.unselect_cells(list(skip))
        if ignore is None or ignore.layer != li:
            out[m] = db.Region(it).merged()
            continue
        kept = db.Region()
        while not it.at_end():
            shape = it.shape()
            if shape != ignore and (shape.is_box() or shape.is_polygon() or shape.is_path()):
                kept.insert(it.trans() * shape.polygon)
            it.next()
        out[m] = kept.merged()
    return out


def plane_connections(layout, cell, outline, metal, pdk):
    """Metal to preserve around existing via cuts and net labels on the selected layer."""
    table = pdk_rules.get(pdk)
    metal_name = _NAMES[pdk].get(metal)
    if metal not in _stack(pdk):
        raise MeshError("%s is not a metal layer" % metal, "layers")
    area = _region(outline, layout.dbu).bbox().enlarged(2000, 2000)
    protected = db.Region()
    for lower, upper in zip(table.stack, table.stack[1:]):
        name, cut, enc_lo, enc_hi = lower
        if metal_name not in (name, upper[0]):
            continue
        cut_layer = layout.find_layer(*table.layer(cut))
        if cut_layer is None:
            continue
        cuts = db.Region(db.RecursiveShapeIterator(layout, cell, cut_layer, area))
        enc = table.um(enc_lo if metal_name == name else enc_hi)
        protected += cuts.sized(math.ceil(enc / layout.dbu - 1e-9))
    label_layer = layout.find_layer(*table.label[metal_name])
    if label_layer is not None:
        grid = max(1, round(table.grid / layout.dbu))
        labels = db.RecursiveShapeIterator(layout, cell, label_layer, area)
        while not labels.at_end():
            shape = labels.shape()
            if shape.is_text():
                point = labels.trans() * shape.text.position()
                protected.insert(db.Box(int(_snap(point.x, grid, up=False)), int(_snap(point.y, grid, up=False)),
                                        int(_snap(point.x, grid)), int(_snap(point.y, grid))).enlarged(grid, grid))
            labels.next()
    return protected.merged()


def draw(layout, cell, label="", **kw):
    """Draw the mesh into ``cell`` with ``label`` (the net) on every layer of it. Returns the report."""
    layers = tuple(kw.pop("layers", (("met1", "h", 1.0, 4.0), ("met2", "v", 1.0, 4.0))))
    regs, rep = mesh(dbu=layout.dbu, label=label, layers=layers, **kw)
    insert(layout, cell, regs, label, layers, kw.get("pdk", "sky130A"))
    return rep


def insert(layout, cell, regs, label, layers, pdk="sky130A"):
    """Put ``mesh``'s regions into ``cell``, the net's label on each layer of ``layers``."""
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    layers = tuple(layers)
    plane_metals = {m for m, pattern, *_ in layers if pattern == "plane"}
    for name, reg in regs.items():
        # Simple polygons avoid oversized, bridged GDS boundaries on planes with many holes.
        shapes = reg.decompose_trapezoids_to_region() if name in plane_metals else reg
        cell.shapes(layout.layer(*t.layer(names[name]))).insert(shapes)
    if label:
        from klayout_tools.schematic.terminals import inside_point
        for m, *_ in _plan(layers, pdk):
            r = regs.get(m)
            if r is None or r.is_empty() or names[m] not in t.label:
                continue
            poly = max(r.each(), key=lambda q: q.area())
            at = inside_point(poly, layout.dbu)
            cell.shapes(layout.layer(*t.label[names[m]])).insert(db.DText(label, at.x, at.y))
