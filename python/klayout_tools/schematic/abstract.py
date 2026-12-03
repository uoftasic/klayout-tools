"""Connectivity abstracts of placed cells: the connectivity check's extraction without the via arrays.

``extract`` gives what ``sdl.check.extract`` gives (a LayoutToNetlist and its regions by layer name, flat), but
each cell placed in the top is replaced by a cached abstract of it:

* every conductor layer (diffusion as ``sd``, poly, li, metals) as its exact merged outline, so whatever
  touches a device's metal anywhere still connects to it, and a wire across another net's pad is still a short;
* every cut layer reduced to **one cut per pair of connected pieces** (lower piece, upper piece) it joins. A
  cut is dropped only if it lies wholly inside both pieces and touches no other layer that cut connects:
  then the kept one already joins those pieces, and anything touching the dropped cut touches the pieces too.

The top cell's own shapes (the wiring) are taken as they are. Gates and cut-outs are applied once for the
whole layout (``sd = diff - poly``, ``layer - marker``), which is exactly the flat result because the
abstracts keep poly and the markers exactly. If a top-level shape or another cell's poly or marker overlaps
an abstract's pieces (it would split them, and one kept cut per pair might no longer do), the layout is
extracted flat instead.

On the buck converter the check's extraction drops from about 44k shapes to about 5k. An abstract is built
once per cell and kept while the cell's content fingerprint (``live_verify.dirty.cell_print`` over the cell
and everything it calls) stays the same.

Flat semantics on purpose (see ``sdl.check.extract``): the router and ``rooms`` keep using the flat
extraction, which also keeps every via for their spacing checks.
"""

from collections import OrderedDict

import klayout.db as db

from klayout_tools.verify.dirty import cell_print

VALIDATE_LIMIT = 5000      # cells up to this many shapes are hashed in full to validate a cached abstract
MAX_CACHED = 256
GRID = 1000                # dbu: bucket size of the piece lookup
_CACHE = OrderedDict()     # (id(layout), cell index, PDK) -> (fingerprint, _Abstract)
_SHARED = {}               # id(copy) -> id(layout it was assigned from): a planning copy uses the original's abstracts


class _Abstract:
    def __init__(self, cond, cuts, full, markers):
        self.cond = cond         # {conductor name or "sd": merged Region}
        self.cuts = cuts         # {cut name: reduced Region}
        self.full = full         # {cut name: every cut}
        self.markers = markers   # {cut_out marker name: merged Region}


def _names(table):
    cuts = {c for _, c, _ in table.connect if c in table.layers}
    conductors = (set(table.conductors) | {a for a, _, _ in table.connect} | {b for _, _, b in table.connect})
    return {n for n in conductors if n in table.layers} - cuts, cuts


def _rename(table):
    diff = table.gate[0]
    return lambda n: "sd" if n == diff else n


def _layer(layout, cell, table, name, recursive):
    li = layout.find_layer(*table.layer(name)) if name in table.layers else None
    if li is None:
        return db.Region()
    it = cell.begin_shapes_rec(li)
    if not recursive:
        # the cell's own shapes, through the iterator as the flat extraction reads them: Region(cell.shapes())
        # keeps shape properties, and then the router's branch tags keep touching wires apart in merged()
        it.max_depth = 0
    return db.Region(it)


def _markers(table):
    return sorted({m for _, m in table.cut_out if m in table.layers})


# -- building one abstract ----------------------------------------------------------------------------------
class _Pieces:
    """Which merged polygon of a region holds a point, by a grid of buckets."""

    def __init__(self, region):
        self.polys = list(region.each())
        self.buckets = {}
        for i, p in enumerate(self.polys):
            b = p.bbox()
            for gx in range(b.left // GRID, b.right // GRID + 1):
                for gy in range(b.bottom // GRID, b.top // GRID + 1):
                    self.buckets.setdefault((gx, gy), []).append(i)

    def find(self, pt):
        for i in self.buckets.get((pt.x // GRID, pt.y // GRID), ()):
            if self.polys[i].inside(pt):
                return i
        return None


def _probe_point(poly):
    c = poly.bbox().center()
    return c if poly.inside(c) else next(poly.each_point_hull())


def _one_per_part(covered, overlap):
    """One cut of ``covered`` per connected part of ``overlap`` (lower & upper). Each part lies in exactly one
    lower piece and one upper piece, so one cut per part joins every pair the cuts joined."""
    parts = _Pieces(overlap)
    seen, out = set(), db.Region()
    for cut in covered.each():
        part = parts.find(_probe_point(cut))
        if part is None:
            out.insert(cut)          # not expected for a covered cut: keep it rather than guess
        elif part not in seen:
            seen.add(part)
            out.insert(cut)
    return out


def _reduce(cut, cs, cond, table):
    rename = _rename(table)
    rules = [(rename(a), rename(b)) for a, c, b in table.connect
             if c == cut and rename(a) in cond and rename(b) in cond]
    if not rules or cs.is_empty():
        return cs
    ends = {x for rule in rules for x in rule}
    others = {x for a, b in rules for x in ends - {a, b}}
    touching = {x: cs.interacting(cond[x]) for x in others}
    dropped, kept = db.Region(), db.Region()
    for a, b in rules:
        overlap = (cond[a] & cond[b]).merged()
        covered = cs.inside(overlap)
        for x in ends - {a, b}:
            covered -= touching[x]          # also joins a layer outside this rule: keep it whole
        if covered.is_empty():
            continue
        dropped += covered
        kept += _one_per_part(covered, overlap)
    return (cs - dropped) + kept


def _build(layout, cell, table):
    names, cuts = _names(table)
    regs = {n: _layer(layout, cell, table, n, True) for n in names | cuts}
    markers = {m: _layer(layout, cell, table, m, True).merged() for m in _markers(table)}
    for layer, m in table.cut_out:
        if layer in regs and m in markers:
            regs[layer] = regs[layer] - markers[m]
    diff, poly = table.gate
    regs["sd"] = regs.pop(diff) - regs[poly]
    cond = {n: r.merged() for n, r in regs.items() if n not in cuts}
    full = {c: regs[c].merged() for c in cuts}      # merged once: every query below would merge it again
    reduced = {c: _reduce(c, full[c], cond, table) for c in cuts}
    return _Abstract(cond, reduced, full, markers)


def _print(layout, cell, layers):
    """What validates a cached abstract. PCell variants and library cells can't be edited in place, only
    regenerated (a new variant, or new content on a library refresh): per-layer counts and bounds do. Other
    cells (blocks, hand-drawn cells) are hashed shape by shape up to VALIDATE_LIMIT shapes, about 5 us a shape;
    a larger one edited in place without changing any layer's shape count or bounds would go unseen."""
    return cell_print(layout, cell, layers, 0 if cell.is_proxy() else VALIDATE_LIMIT)


def abstract(layout, cell_index, table):
    """The cached abstract of a cell, rebuilt when its content (or that of a cell it calls) changed."""
    cell = layout.cell(cell_index)
    layers = layout.layer_indexes()
    fp = tuple((ci, _print(layout, layout.cell(ci), layers)) for ci in [cell_index] + sorted(cell.called_cells()))
    key = (_SHARED.get(id(layout), id(layout)), cell_index, table.name)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == fp:
        _CACHE.move_to_end(key)
        return hit[1]
    built = _build(layout, cell, table)
    _CACHE[key] = (fp, built)
    _CACHE.move_to_end(key)
    while len(_CACHE) > MAX_CACHED:
        _CACHE.popitem(last=False)
    return built


def clear():
    _CACHE.clear()


class shared:
    """``with shared(copy, layout):`` the abstracts of ``copy`` (made by ``copy.assign(layout)``, same cell
    indices) come from and go to ``layout``'s cache entries. Each is still checked against the copy's own cell
    content, so a cell changed in the copy gets an abstract of its own. Move Routed plans on such copies; without
    this every plan built every placed cell's abstract again (0.9 s on the buck)."""

    def __init__(self, copy, layout):
        self.copy, self.layout = copy, layout

    def __enter__(self):
        _SHARED[id(self.copy)] = _SHARED.get(id(self.layout), id(self.layout))
        return self.copy

    def __exit__(self, *exc):
        _SHARED.pop(id(self.copy), None)
        return False


# -- the layout from abstracts --------------------------------------------------------------------------------
def regions(layout, top, table):
    """{layer name: Region} like ``sdl.check.extract``'s: the top's own shapes plus its placed cells' abstracts."""
    names, cuts = _names(table)
    diff, poly = table.gate
    own = {n: _layer(layout, top, table, n, False) for n in names | cuts}
    cond = {("sd" if n == diff else n): r for n, r in own.items() if n not in cuts}
    markers = {m: _layer(layout, top, table, m, False) for m in _markers(table)}
    placed = []
    for inst in top.each_inst():
        ab = abstract(layout, inst.cell_index, table)
        for t in inst.cell_inst.each_cplx_trans():
            placed.append((ab, t))
            for n, r in ab.cond.items():
                cond[n] += r.transformed(t)
            for m, r in ab.markers.items():
                markers[m] += r.transformed(t)

    # Gates and cut-outs apply once to the whole layout below. That equals the flat result as long as nothing
    # cuts into an abstract's pieces from outside it (each abstract has its own gates and cut-outs applied
    # already, so any overlap left here comes from the top or another cell). If something does, a kept cut
    # might no longer join what the dropped ones did: give up on abstracts for this layout.
    sd = cond.pop("sd")
    if not (sd & cond[poly]).is_empty():
        return None
    for layer, m in table.cut_out:
        if m not in markers:
            continue
        key = "sd" if layer == diff else layer
        target = sd if key == "sd" else cond.get(key)
        if target is None:                       # a cut layer: the abstracts' every cut, and the top's
            target = own.get(layer, db.Region())
            for ab, t in placed:
                if layer in ab.full:
                    target += ab.full[layer].transformed(t)
        if not (target & markers[m]).is_empty():
            return None

    out = dict(cond)
    for c in cuts:
        r = own[c]
        for ab, t in placed:
            r += ab.cuts[c].transformed(t)
        out[c] = r
    for layer, m in table.cut_out:
        if m not in markers:
            continue
        if layer == diff:
            sd = sd - markers[m]
        elif layer in out:
            out[layer] = out[layer] - markers[m]
    out["sd"] = sd - out[poly]
    return out


def extract(layout, top, table):
    """(LayoutToNetlist, {layer name: Region}): ``sdl.check.extract`` over the abstracts, or the flat
    extraction itself when something outside a placed cell cuts into its pieces."""
    from . import check
    regs = regions(layout, top, table)
    if regs is None:
        return check.extract(layout, top, table)
    return check.netlist(top.name, layout.dbu, regs, table), regs
