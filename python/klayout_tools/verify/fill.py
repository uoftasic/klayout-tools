"""Pattern density and fill for tapeout (roadmap PLT-6; the antenna check is ``verify.antenna``); see
docs/design/tapeout-checks.md.

``density`` follows the PDK's own ``libs.tech/magic/check_density.py`` for sky130A, but in KLayout: the cover of
each layer is measured per 70 um tile from the outline's lower left corner, then averaged over every 700 x 700 um
window stepped by 70 um, and over the whole layout. Tiles cut by the top and right edges count with the fraction
of a tile they cover, as in the script. Layers, fill layers and limits come from the rule table
(``klayout_tools.pdk``), so the check needs no Magic.

    from klayout_tools.verify import fill
    d = fill.density("chip.gds", pdk="sky130A")
    d.ok, d.errors              # every window and the whole-layout average within the limits
    d.global_pct["MET1"]        # whole-layout cover, percent
    d.windows["MET1"]           # [(DBox, percent)] for every 700 um window
    d.write_rdb("density.lyrdb")    # failing windows as markers for KLayout's marker browser

A layout smaller than one window has no windows, so only its whole-layout average is reported, and
``checked_windows`` is False. The limits apply to a whole chip: a block on its own usually fails them, and is
filled as part of the chip.

From the shell (exits 1 if any limit is violated):

    python3 -m klayout_tools.verify.fill chip.gds [--top CELL] [--pdk sky130A] [--rdb density.lyrdb]
    python3 -m klayout_tools.verify.fill chip.gds --fill chip_fill.gds --merge chip_filled.gds

Fill (``generate``) runs Magic's wafflefill over the outline, 700 um tiles at a time, into a GDS of its own (one
cell, ``<top>_FILL``); ``merge`` places it in a copy of the layout for the foundry. The working layout never
carries fill. Keepouts, given as boxes or drawn on the fill-keepout overlay (255/40), are areas no fill
shape may touch.
"""

import argparse
from dataclasses import dataclass, field
import math
import sys

import klayout.db as db

from klayout_tools import pdk as pdk_rules


@dataclass
class Density:
    top: str
    pdk: str
    outline: db.DBox
    tiles: tuple                     # (columns, rows) of tiles
    global_pct: dict                 # {layer: percent over the whole layout}
    windows: dict = field(default_factory=dict)    # {layer: [(DBox, percent)]}
    errors: list = field(default_factory=list)     # [(layer, DBox or None for the whole layout, percent, limit text)]
    checked_windows: bool = True

    @property
    def ok(self):
        return not self.errors

    def summary(self):
        lines = ["%s on %s: %.0f x %.0f um, %d x %d tiles of 70 um%s"
                 % (self.top, self.pdk, self.outline.width(), self.outline.height(), *self.tiles,
                    "" if self.checked_windows else " (smaller than one 700 um window: whole layout only)")]
        limits = pdk_rules.get(self.pdk).density["layers"]
        for layer, pct in self.global_pct.items():
            limit = limits[layer][1]
            values = [v for _, v in self.windows.get(layer, [])]
            span = "  windows %.1f-%.1f %%" % (min(values), max(values)) if values else ""
            lines.append("  %-5s %5.1f %%  (limit %s)%s"
                         % (layer, pct, "%g-%g %%" % limit if limit else "none", span))
        if self.errors:
            lines.append("%d violations:" % len(self.errors))
            lines.extend("  " + _describe(e) for e in self.errors[:20])
            if len(self.errors) > 20:
                lines.append("  ... and %d more" % (len(self.errors) - 20))
        else:
            lines.append("density within limits")
        return "\n".join(lines)

    def write_rdb(self, path):
        """Failing windows (and the outline for a failing whole-layout average) as a KLayout report database."""
        import klayout.rdb as rdb
        report = rdb.ReportDatabase("Density")
        report.description = "Density"            # how the marker browser lists it
        cell = report.create_cell(self.top)
        categories = {}
        for layer, box, pct, limit in self.errors:
            name = "%s density (%s)" % (layer, limit)
            if name not in categories:
                categories[name] = report.create_category(name)
            item = report.create_item(cell.rdb_id(), categories[name].rdb_id())
            item.add_value(box or self.outline)
            item.add_value("%.1f %% %s" % (pct, "over the whole layout" if box is None else "in this 700 um window"))
        report.save(path)
        return path


def _describe(error):
    layer, box, pct, limit = error
    where = "whole layout" if box is None else "window (%.0f, %.0f)-(%.0f, %.0f) um" % (
        box.left, box.bottom, box.right, box.top)
    return "%s %.1f %% outside %s: %s" % (layer, pct, limit, where)


def _check(pct, limit):
    lo, hi = limit
    # The script compares the fraction rounded to nothing; compare in percent with a small tolerance.
    if pct < lo - 1e-9:
        return "< %g %%" % lo
    if pct > hi + 1e-9:
        return "> %g %%" % hi
    return None


def _outline(layout, cell, rules):
    """The prBoundary's bounding box (dbu), else the cell's."""
    boundary_layer = layout.find_layer(*rules["boundary"]) if rules.get("boundary") else None
    outline = db.Box()
    if boundary_layer is not None:
        outline = db.Region(cell.begin_shapes_rec(boundary_layer)).bbox()
    if outline.empty():
        outline = cell.bbox()
    if outline.empty():
        raise ValueError("%s is empty" % cell.name)
    return outline


def _read(gds_or_layout, top):
    if isinstance(gds_or_layout, db.Layout):
        layout = gds_or_layout
    else:
        layout = db.Layout()
        layout.read(str(gds_or_layout))
    cell = layout.cell(top) if top else layout.top_cell()
    if cell is None:
        raise ValueError("no cell %r in the layout" % top)
    return layout, cell


def density(gds_or_layout, top=None, pdk="sky130A"):
    """Measure pattern density of ``top`` (a GDS path or a ``db.Layout``; default: its only top cell)."""
    rules = pdk_rules.get(pdk).density
    if not rules:
        raise ValueError("no density rules for %s yet (PLT-6 ports sky130A first)" % pdk)
    layout, cell = _read(gds_or_layout, top)
    dbu = layout.dbu

    outline = _outline(layout, cell, rules)

    step = int(round(rules["step"] / dbu))
    # 10 tiles a side on sky130A; a PDK without windows (gf180mcuD) has its limits over the whole die only
    per_window = int(round(rules["window"] / rules["step"])) if rules.get("window") else None
    nx = int(math.ceil(outline.width() / step))
    ny = int(math.ceil(outline.height() / step))
    xfrac = 1.0 - (nx * step - outline.width()) / step
    yfrac = 1.0 - (ny * step - outline.height()) / step

    def tile(ix, iy):
        x0, y0 = outline.left + ix * step, outline.bottom + iy * step
        return db.Box(x0, y0, min(x0 + step, outline.right), min(y0 + step, outline.top))

    covers = {}
    for name, (sources, _) in rules["layers"].items():
        region = db.Region()
        for ld in sources:
            index = layout.find_layer(*ld)
            if index is not None:
                region.insert(db.RecursiveShapeIterator(layout, cell, index))
        region.merge()
        grid = []
        for iy in range(ny):
            row = []
            for ix in range(nx):
                box = tile(ix, iy)
                row.append(region.area(box) / box.area() if region.count() else 0.0)
            grid.append(row)
        covers[name] = grid

    result = Density(cell.name, pdk, outline.to_dtype(dbu), (nx, ny), {},
                     checked_windows=bool(per_window) and nx >= per_window and ny >= per_window)
    weights = [[(xfrac if ix == nx - 1 else 1.0) * (yfrac if iy == ny - 1 else 1.0) for ix in range(nx)]
               for iy in range(ny)]
    total = sum(map(sum, weights))
    for name, (_, limit) in rules["layers"].items():
        grid = covers[name]
        pct = 100.0 * sum(grid[iy][ix] * weights[iy][ix] for iy in range(ny) for ix in range(nx)) / total
        result.global_pct[name] = pct
        if limit and _check(pct, limit):
            result.errors.append((name, None, pct, _check(pct, limit)))
        if not result.checked_windows:
            continue
        windows = []
        for wy in range(ny - per_window + 1):
            for wx in range(nx - per_window + 1):
                accum = weight = 0.0
                for iy in range(wy, wy + per_window):
                    for ix in range(wx, wx + per_window):
                        accum += grid[iy][ix] * weights[iy][ix]
                        weight += weights[iy][ix]
                box = db.Box(tile(wx, wy).p1, tile(wx + per_window - 1, wy + per_window - 1).p2).to_dtype(dbu)
                windows.append((box, 100.0 * accum / weight))
        result.windows[name] = windows
        if limit:
            result.errors.extend((name, box, pct, _check(pct, limit)) for box, pct in windows if _check(pct, limit))
    return result


# Magic's fill generator, as the PDK's libs.tech/magic/generate_fill.py drives it, over the outline given in um:
# the PDK script takes the cell's bounding box and caps each tile at the layout's width and height rather than its
# right and top edges, so a layout away from the origin got clipped tiles. It paints the tile on "COMMENT",
# which Magic 8.3.706 does not know (the type is "comment"): the tiled style fills only where that layer is, so
# the script wrote an empty fill. Tiles are 700 um, flattened with a 1.6 um margin so fill keeps its spacing to
# the design across tile edges, and written one GDS per tile; ``generate`` clips each to its tile.
MAGIC_FILL = r"""
drc off
crashbackups stop
locking disable
tech unlock *
scalegrid 1 2
snap internal
gds rescale false
gds drccheck no
gds read {gds}
load {top} -dereference
select top cell
expand
cif ostyle wafflefill(tiled)
box values 0 0 0 0
box size {tile}um {tile}um
set sw [lindex [box values] 2]
set sh [lindex [box values] 3]
box values {x0}um {y0}um {x1}um {y1}um
set full [box values]
set x0 [lindex $full 0]; set y0 [lindex $full 1]; set x1 [lindex $full 2]; set y1 [lindex $full 3]
puts stdout "FILL_SCALE [cif scale out]"
set nx [expr {{int(ceil(($x1 - $x0 + 0.0) / $sw))}}]
set ny [expr {{int(ceil(($y1 - $y0 + 0.0) / $sh))}}]
for {{set j 0}} {{$j < $ny}} {{incr j}} {{
  for {{set i 0}} {{$i < $nx}} {{incr i}} {{
    set xl [expr {{$x0 + $i * $sw}}]; set yl [expr {{$y0 + $j * $sh}}]
    set xh [expr {{min($xl + $sw, $x1)}}]; set yh [expr {{min($yl + $sh, $y1)}}]
    box values $xl $yl $xh $yh
    box grow c 1.6um
    flatten -dobox -nolabels fill_${{i}}_$j
    load fill_${{i}}_$j
    property GDS_FILE ""
    select top cell
    erase comment
    box values $xl $yl $xh $yh
    paint comment
    gds write fill_${{i}}_$j.gds
    puts stdout "FILL_TILE fill_${{i}}_$j.gds $xl $yl $xh $yh"
    load {top}
    cellname delete fill_${{i}}_$j
  }}
}}
puts stdout "FILL_DONE"
quit -noprompt
"""


def _owns(tile, c):
    """``c`` in ``tile`` with the left and bottom edges in and the right and top out (the last tiles end on the
    outline, so a centre on it is in)."""
    return tile.left <= c.x < tile.right and tile.bottom <= c.y < tile.top


@dataclass
class Fill:
    path: str                 # the fill GDS: one cell, ``cell``, with the fill shapes only
    cell: str
    shapes: dict              # {(layer, datatype): count}
    dropped: int = 0          # fill shapes left out for touching a keepout
    trimmed: int = 0          # fill shapes taken out to keep a tile under its layer's maximum


MARGIN = 5.0     # percent: trimmed fill aims this far under each layer's maximum density


def _trim(layout, cell, fill_region, sources, limit, outline, step):
    """``fill_region`` with fill shapes removed, evenly, from every ``step`` tile where the design's cover on
    ``sources`` plus the fill's is above ``limit``'s maximum less MARGIN. Each window averages its tiles, so no
    window ends above that either. Returns (Region, number removed)."""
    target = (limit[1] - MARGIN) / 100.0
    design = db.Region()
    for ld in sources:
        index = layout.find_layer(*ld)
        if index is not None:
            design.insert(db.RecursiveShapeIterator(layout, cell, index))
    design.merge()
    tiles = {}
    for q in fill_region.each():
        c = q.bbox().center()
        key = ((c.x - outline.left) // step, (c.y - outline.bottom) // step)
        tiles.setdefault(key, []).append(q)
    kept, removed = db.Region(), 0
    for (ix, iy), polys in tiles.items():
        box = db.Box(outline.left + ix * step, outline.bottom + iy * step,
                     min(outline.left + (ix + 1) * step, outline.right), min(outline.bottom + (iy + 1) * step, outline.top))
        area = box.area()
        have = sum(q.area() for q in polys)
        excess = design.area(box) + have - target * area
        if excess <= 0 or have == 0:
            kept.insert(polys)
            continue
        r = min(1.0, excess / have)
        polys.sort(key=lambda q: (q.bbox().bottom, q.bbox().left))
        for i, q in enumerate(polys):          # drop a share r, spread evenly over the tile
            if int((i + 1) * r) > int(i * r):
                removed += 1
            else:
                kept.insert(q)
    return kept, removed


def drawn_keepouts(layout, cell):
    """The fill keepouts drawn in ``cell`` and below (``core.overlays.FILL_KEEPOUT``, 255/40): [DPolygon], in the
    cell's coordinates."""
    from klayout_tools.core import overlays
    li = layout.find_layer(*overlays.FILL_KEEPOUT)
    if li is None:
        return []
    return [p.to_dtype(layout.dbu) for p in db.Region(cell.begin_shapes_rec(li)).merged().each()]


def _magic_pieces(log, work, dbu):
    """[(Region of fill shapes, (layer, datatype))] from a Magic wafflefill run's log and tile files."""
    import os
    import re
    from .signoff import magic_failure
    line = magic_failure(log)
    if line or "FILL_DONE" not in log:
        raise RuntimeError("Magic fill did not finish: %s" % (line or log[-500:]))
    scale = float(re.search(r"FILL_SCALE ([\d.eE+-]+)", log).group(1))
    out = []
    for name, *box in re.findall(r"FILL_TILE (\S+) (-?\d+) (-?\d+) (-?\d+) (-?\d+)", log):
        tile = db.DBox(*(int(v) * scale for v in box)).to_itype(dbu)
        piece = db.Layout()
        piece.read(os.path.join(work, name))
        ptop = piece.top_cell()
        factor = piece.dbu / dbu
        for li in piece.layer_indexes():
            info = piece.get_info(li)
            shapes = db.Region(ptop.begin_shapes_rec(li))
            if factor != 1:
                shapes.transform(db.ICplxTrans(factor))
            # each whole fill shape once: in the tile that holds its centre (the tiles overlap by their margin)
            out.append((db.Region([q for q in shapes.each() if _owns(tile, q.bbox().center())]),
                        (info.layer, info.datatype)))
    return out


def _klayout_pieces(filled, spec, dbu):
    """[(Region of fill shapes, (layer, datatype))]: the shapes under the fill cells the PDK's KLayout fill script
    (gf180mcuD's fill_all.rb) added to the top of ``filled``."""
    ly = db.Layout()
    ly.read(filled)
    factor = ly.dbu / dbu
    out = []
    for name in spec["cells"]:
        c = ly.cell(name)
        if c is None:
            continue
        for li in ly.layer_indexes():
            region = db.Region()
            # copied in, not Region(iterator): that one keeps reading ``ly``, which is gone once this returns
            region.insert(c.begin_shapes_rec(li))           # each fill cell sits at the top's origin
            if region.is_empty():
                continue
            if factor != 1:
                region.transform(db.ICplxTrans(factor))
            info = ly.get_info(li)
            out.append((region, (info.layer, info.datatype)))
    return out


def job(gds, top, work, pdk="sky130A", out=None, keepouts=(), trim=True):
    """The fill run for ``top`` in ``gds``, split for a background process: {"cmd", "cwd", "finish"}. Run ``cmd``
    in ``cwd``, then ``finish(output, exit code)`` assembles the fill GDS and returns a ``Fill``. ``generate``
    does both here."""
    import os
    import re
    from .signoff import PDK_ROOT, _rc, tcl_word
    rules = pdk_rules.get(pdk).density
    if not rules or not rules.get("fill"):
        raise ValueError("no fill for %s yet (PLT-6)" % pdk)
    layout, cell = _read(gds, top)
    top = cell.name
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    out = out or os.path.join(work, top + "_fill.gds")
    outline = _outline(layout, cell, rules)
    # keepouts: those given, and those drawn in the layout on the fill-keepout overlay
    keep_shapes = [k if isinstance(k, (db.DBox, db.DPolygon)) else db.DBox(*k) for k in keepouts]
    keep_shapes += drawn_keepouts(layout, cell)
    spec = rules["fill"]
    if spec["engine"] == "magic":
        o = outline.to_dtype(layout.dbu)
        tcl = os.path.join(work, "fill.tcl")
        for name in os.listdir(work):          # tiles left from an earlier run must not read as this run's
            if re.fullmatch(r"fill_\d+_\d+\.gds", name):
                os.remove(os.path.join(work, name))
        with open(tcl, "w") as f:
            f.write(MAGIC_FILL.format(gds=tcl_word(os.path.abspath(gds)), top=tcl_word(top), tile=rules["window"],
                                      x0=o.left, y0=o.bottom, x1=o.right, y1=o.top))
        cmd = ["magic", "-dnull", "-noconsole", "-rcfile", _rc(pdk), tcl]

        def pieces(log, code):
            return _magic_pieces(log, work, layout.dbu)
    else:
        src = db.Layout()
        src.read(gds)
        opts = db.SaveLayoutOptions()
        opts.select_cell(src.cell(top).cell_index())        # the script fills the layout's one top cell
        marker = spec.get("keepout_layer")
        if marker and keep_shapes:
            li = src.layer(*marker)
            for k in keep_shapes:
                src.cell(top).shapes(li).insert(k)
        alone = os.path.join(work, top + "_in.gds")
        src.write(alone, opts)
        filled = os.path.join(work, top + "_filled.gds")
        if os.path.isfile(filled):
            os.remove(filled)
        cmd = ["klayout", "-b", "-r", os.path.join(PDK_ROOT, pdk, spec["script"]),
               "-rd", "input=" + alone, "-rd", "output=" + filled]      # threads: all (a -rd value is a string)

        def pieces(log, code):
            if code or not os.path.isfile(filled):
                raise RuntimeError("the %s fill script did not finish (status %d): %s" % (pdk, code, log[-500:]))
            return _klayout_pieces(filled, spec, layout.dbu)

    def finish(log, code=0):
        found = pieces(log, code)
        fill_layers = {sources[-1] for sources, _ in rules["layers"].values()}
        result = db.Layout()
        result.dbu = layout.dbu
        fcell = result.create_cell(top + "_FILL")
        keep = db.Region()
        for k in keep_shapes:
            keep.insert(k.to_itype(layout.dbu))
        marker = spec.get("keepout_layer")
        if marker and keep_shapes:             # the PDK's DRC excepts a marked keepout from its fill rules
            for k in keep_shapes:
                fcell.shapes(result.layer(*marker)).insert(k)
        counts, dropped, collected = {}, 0, {}
        for region, ld in found:
            if ld not in fill_layers:
                continue
            if not keep.is_empty():
                hit = region.interacting(keep)
                dropped += hit.count()
                region -= hit
            collected.setdefault(ld, db.Region()).insert(region)
        step = int(round(rules["step"] / layout.dbu))
        trimmed = 0
        for name, (sources, limit) in rules["layers"].items():
            ld = sources[-1]
            region = collected.get(ld)
            if region is None:
                continue
            if trim and limit and limit[1] < 100.0:
                region, n = _trim(layout, cell, region, sources[:-1], limit, outline, step)
                trimmed += n
            fcell.shapes(result.layer(*ld)).insert(region)
            counts[ld] = region.count()
        result.write(out)
        return Fill(out, fcell.name, counts, dropped, trimmed)

    return {"cmd": cmd, "cwd": work, "finish": finish, "top": top, "out": out}


def generate(gds, top=None, work=None, pdk="sky130A", out=None, keepouts=(), timeout=3600, trim=True):
    """Fill for ``top`` in ``gds`` as a GDS of its own (``out``, default ``<work>/<top>_fill.gds``) holding one
    cell ``<top>_FILL`` in the top's coordinates, so the working layout never carries it (``merge`` puts the two
    together). The PDK's rule table names the engine: on sky130A Magic's wafflefill over the prBoundary (else the
    bounding box), 700 um tiles at a time; on gf180mcuD the PDK's KLayout script over the bounding box.
    ``keepouts``: DBoxes or DPolygons (um) no fill shape may touch, besides those drawn on the fill-keepout
    overlay (255/40, ``drawn_keepouts``); on gf180mcuD they are also drawn on NDMY in the fill cell. ``trim``: the
    fill engines fill every gap whatever the design's own density, so on a layer with a maximum, fill is thinned
    per 70 um tile to MARGIN under it. Needs the PDK, and magic for sky130A."""
    import os
    import subprocess
    import tempfile
    if work is None:
        layout, cell = _read(gds, top)          # keep the layout: its cell dies with it
        top = cell.name
        del cell, layout
        with tempfile.TemporaryDirectory(prefix="fill_") as tmp:
            return generate(gds, top, tmp, pdk, out or os.path.abspath(top + "_fill.gds"), keepouts, timeout, trim)
    j = job(gds, top, work, pdk, out, keepouts, trim)
    p = subprocess.run(j["cmd"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                       cwd=j["cwd"])
    return j["finish"](p.stdout + "\n" + p.stderr, p.returncode)


def merge(gds, top, fill_gds, out):
    """``gds`` with the fill of ``fill_gds`` (from ``generate``) placed in ``top``, written to ``out``: the GDS
    that goes to the foundry, while the working layout stays without fill."""
    layout, cell = _read(gds, top)
    fill = db.Layout()
    fill.read(fill_gds)
    source = fill.top_cell()
    if layout.cell(source.name) is not None:
        raise ValueError("%s already has a cell %s" % (gds, source.name))
    target = layout.create_cell(source.name)
    target.copy_tree(source)
    cell.insert(db.CellInstArray(target.cell_index(), db.Trans()))
    opts = db.SaveLayoutOptions()
    opts.select_cell(cell.cell_index())
    layout.write(out, opts)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pattern density per 700 um window (roadmap PLT-6)")
    ap.add_argument("gds")
    ap.add_argument("--top")
    ap.add_argument("--pdk", default="sky130A")
    ap.add_argument("--rdb", metavar="FILE.lyrdb", help="write failing windows as markers")
    ap.add_argument("--fill", metavar="FILL.gds", help="generate fill with Magic into this GDS (one cell)")
    ap.add_argument("--merge", metavar="OUT.gds", help="with --fill: the layout with its fill, density checked on it")
    a = ap.parse_args(argv)
    gds = a.gds
    if a.fill:
        f = generate(a.gds, a.top, pdk=a.pdk, out=a.fill)
        print("fill: %s, cell %s, %d shapes" % (f.path, f.cell, sum(f.shapes.values())))
        if a.merge:
            gds = merge(a.gds, a.top, f.path, a.merge)
            print("merged: %s" % gds)
    d = density(gds, a.top, a.pdk)
    print(d.summary())
    if a.rdb:
        d.write_rdb(a.rdb)
    return 0 if d.ok else 1


if __name__ == "__main__":
    sys.exit(main())
