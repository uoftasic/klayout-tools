"""Compare two layouts layer by layer (roadmap PLT-2's regeneration check, and a first piece of PLT-8).

    python3 tools/compare_gds.py old.gds new.gds [--top CELL] [--with-overlays] [--xor-gds diff.gds]

Flattens the top cell's shapes per layer/datatype on both sides and XORs them. Prints one line per layer that
differs (the XOR area in um2 and its bounding box) and exits 1 if any does. Texts are not compared, and the
overlay layers (255/x: rooms, pin plans, labels, PCell errors) are skipped unless asked for, because they are
annotation, not mask. Shapes are compared, not cell names or PCell parameters, so a renamed library or a
different hierarchy with the same geometry counts as equal.
"""

import argparse
import os
from pathlib import Path

import klayout.db as db


def flat(path, top=None):
    ly = db.Layout()
    ly.read(path)
    cell = ly.cell(top) if top else ly.top_cell()
    if cell is None:
        raise SystemExit("%s: no cell %s" % (path, top))
    out = {}
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        reg = db.Region(cell.begin_shapes_rec(li))
        if not reg.is_empty():
            out[(info.layer, info.datatype)] = reg.merged()
    return out, ly.dbu, cell.name


def compare(old, new, top=None, overlays=False, xor_gds=None):
    """{(layer, datatype): (XOR area um2, DBox)} of the layers that differ."""
    a, dbu, name = flat(old, top)
    b, dbu_b, _ = flat(new, top or name)
    if abs(dbu - dbu_b) > 1e-12:
        raise SystemExit("different database units: %g and %g" % (dbu, dbu_b))
    if xor_gds is not None:
        output = Path(xor_gds)
        if output.exists() and any(os.path.samefile(output, source) for source in (old, new)):
            raise ValueError("Choose an XOR output file separate from both inputs")
        xor_layout = db.Layout()
        xor_layout.dbu = dbu
        xor_cell = xor_layout.create_cell(name)
    diffs = {}
    for key in sorted(set(a) | set(b)):
        if key[0] == 255 and not overlays:
            continue
        x = a.get(key, db.Region()) ^ b.get(key, db.Region())
        if not x.is_empty():
            diffs[key] = (x.area() * dbu * dbu, x.bbox().to_dtype(dbu))
            if xor_gds is not None:
                xor_cell.shapes(xor_layout.layer(*key)).insert(x)
    if xor_gds is not None:
        xor_layout.write(str(output))
    return diffs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--top")
    ap.add_argument("--with-overlays", action="store_true")
    ap.add_argument("--xor-gds", metavar="FILE.gds", help="write XOR polygons on their original mask layers")
    a = ap.parse_args(argv)
    try:
        diffs = compare(a.old, a.new, a.top, a.with_overlays, a.xor_gds)
    except ValueError as error:
        ap.error(str(error))
    for (layer, dt), (area, box) in diffs.items():
        print("%d/%d: %.4f um2 differ in %s" % (layer, dt, area, box))
    print("same geometry" if not diffs else "%d layers differ" % len(diffs))
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
