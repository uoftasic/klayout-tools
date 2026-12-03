"""Seal ring for tapeout (roadmap PLT-6), from the PDK's own generator, as a GDS of its own.

The ring is sized to the layout's outline (prBoundary on sky130A, else the bounding box, grown to an even number
of manufacturing grid steps) and moved so the outline sits where the generator expects the chip:

* sky130A: ``libs.tech/magic/seal_ring_generator/sky130_gen_sealring.py`` (Magic) takes the chip area; the ring
  is 6 um wider on each side, its lower left corner 6 um below and left of the chip's. The generator also draws a
  marker on 81/51 about 150 um beyond the ring.
* gf180mcuD: ``libs.tech/klayout/tech/scripts/sealring.py`` (the LibreLane script, a KLayout PCell) takes the
  die; its opening starts 16 um in, and GR.2 keeps die metal, COMP, Nwell and Poly2 10 um from that edge, so the
  die is the outline grown by 26 um.

The working layout never carries the ring; ``verify.fill.merge`` places its one cell, ``<top>_SEALRING``, in a
copy for the foundry, as it does the fill cell:

    from klayout_tools.verify import sealring, fill
    ring = sealring.generate("chip.gds", "chip", work, pdk="sky130A")
    fill.merge("chip.gds", "chip", ring.path, "chip_sealed.gds")

From the shell:

    python3 -m klayout_tools.verify.sealring chip.gds [--top CELL] [--pdk sky130A] -o chip_ring.gds [--merge out.gds]
"""

import argparse
from dataclasses import dataclass
import os
import subprocess
import sys
import tempfile

import klayout.db as db

from klayout_tools import pdk as pdk_rules

# (how the generator runs, the margin from the outline to the ring's outer edge, um)
GENERATORS = {
    "sky130A": ("magic", 6.0),          # under MIN_CHIP its corners collide (difftap.1_a, diff_OFFGRID, diff_angle)
    "gf180mcuD": ("klayout", 26.0),     # the opening starts 16 um in, and GR.2 keeps die metal 10 um from it
}


MIN_CHIP = {"sky130A": 20.0}      # um, each side: smaller chip areas get a broken ring from the generator


@dataclass
class Ring:
    path: str            # the ring GDS: one cell, ``cell``, in the top's coordinates
    cell: str
    outer: db.DBox       # the ring's outer edge, um
    chip: db.DBox        # the outline it was sized to


def _outline(layout, cell, pdk):
    rules = pdk_rules.get(pdk).density or {}
    boundary = rules.get("boundary")
    li = layout.find_layer(*boundary) if boundary else None
    box = db.Region(cell.begin_shapes_rec(li)).bbox() if li is not None else db.Box()
    if box.empty():
        box = cell.bbox()
    if box.empty():
        raise ValueError("%s is empty" % cell.name)
    return box.to_dtype(layout.dbu)


def _snapped(box, grid):
    """``box`` grown to the manufacturing grid, with a width and height that are whole multiples of twice the grid:
    the generators draw half the ring and mirror it about the centre line, so an odd number of grid steps put the
    mirrored half off grid (diff_OFFGRID on the 5T OTA's 14.785 um height)."""
    import math
    step = 2 * grid
    left = math.floor(box.left / grid + 1e-9) * grid
    bottom = math.floor(box.bottom / grid + 1e-9) * grid
    width = math.ceil((box.right - left) / step - 1e-9) * step
    height = math.ceil((box.top - bottom) / step - 1e-9) * step
    return db.DBox(round(left, 6), round(bottom, 6), round(left + width, 6), round(bottom + height, 6))


def _run(cmd, cwd, env=None, timeout=1800):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if p.returncode:
        raise RuntimeError("seal ring generator failed (status %d): %s" % (p.returncode, (p.stdout + p.stderr)[-500:]))
    return p.stdout + p.stderr


def _sky130(chip, work, root):
    script = os.path.join(root, "sky130A", "libs.tech", "magic", "seal_ring_generator", "sky130_gen_sealring.py")
    _run([sys.executable, script, "%g" % chip.width(), "%g" % chip.height(), work, "-force"], work)
    return os.path.join(work, "advSeal_6um_gen.gds"), "advSeal_6um_gen"


def _gf180(chip, margin, work, root):
    script = os.path.join(root, "gf180mcuD", "libs.tech", "klayout", "tech", "scripts", "sealring.py")
    empty = db.Layout()
    empty.dbu = 0.001
    empty.create_cell("die")
    src = os.path.join(work, "die.gds")
    empty.write(src)
    out = os.path.join(work, "sealring_gen.gds")
    env = dict(os.environ, PDK_ROOT=root, PDK="gf180mcuD")
    _run([sys.executable, script, "--input", src, "--output", out,
          "--die-width", "%g" % (chip.width() + 2 * margin), "--die-height", "%g" % (chip.height() + 2 * margin)],
         work, env)
    return out, "sealring"


def generate(gds, top=None, work=None, pdk="sky130A", out=None):
    """The seal ring around ``top`` of ``gds``, written to ``out`` (default ``<work>/<top>_sealring.gds``)."""
    from .signoff import PDK_ROOT
    if pdk not in GENERATORS:
        raise ValueError("no seal ring generator for %s yet (PLT-6)" % pdk)
    layout = db.Layout()
    layout.read(gds)
    cell = layout.cell(top) if top else layout.top_cell()
    if cell is None:
        raise ValueError("no cell %r in %s" % (top, gds))
    top = cell.name
    if work is None:
        with tempfile.TemporaryDirectory(prefix="sealring_") as tmp:
            return generate(gds, top, tmp, pdk, out or os.path.abspath(top + "_sealring.gds"))
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    chip = _snapped(_outline(layout, cell, pdk), pdk_rules.get(pdk).grid)
    least = MIN_CHIP.get(pdk)
    if least and min(chip.width(), chip.height()) < least:
        raise ValueError("%s is %.1f x %.1f um: the %s seal ring generator needs at least %g um a side"
                         % (top, chip.width(), chip.height(), pdk, least))
    engine, margin = GENERATORS[pdk]
    path, name = _sky130(chip, work, PDK_ROOT) if engine == "magic" else _gf180(chip, margin, work, PDK_ROOT)
    gen = db.Layout()
    gen.read(path)
    source = gen.cell(name)
    if source is None:
        raise RuntimeError("the %s seal ring generator wrote no cell %s" % (pdk, name))
    result = db.Layout()
    result.dbu = layout.dbu
    ring = result.create_cell(top + "_SEALRING")
    body = result.create_cell(source.name)
    if gen.dbu != result.dbu:
        gen.dbu = result.dbu            # same micron values on the result's grid (both PDKs draw in 1 nm)
    body.copy_tree(source)
    # the generator's ring starts at (0, 0), the outline ``margin`` inside it
    shift = db.DVector(chip.left - margin, chip.bottom - margin)
    ring.insert(db.DCellInstArray(body.cell_index(), db.DTrans(shift)))
    out = out or os.path.join(work, top + "_sealring.gds")
    result.write(out)
    outer = db.DBox(chip.left - margin, chip.bottom - margin, chip.right + margin, chip.top + margin)
    return Ring(out, ring.name, outer, chip)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Seal ring from the PDK's generator (roadmap PLT-6)")
    ap.add_argument("gds")
    ap.add_argument("--top")
    ap.add_argument("--pdk", default=os.environ.get("PDK", "sky130A"))
    ap.add_argument("-o", "--out", required=True, metavar="RING.gds")
    ap.add_argument("--merge", metavar="OUT.gds", help="the layout with the ring placed in it")
    a = ap.parse_args(argv)
    ring = generate(a.gds, a.top, pdk=a.pdk, out=a.out)
    print("seal ring: %s, cell %s, outer edge %s um" % (ring.path, ring.cell, ring.outer))
    if a.merge:
        from .fill import merge
        top = a.top or ring.cell[:-len("_SEALRING")]
        print("merged: %s" % merge(a.gds, top, ring.path, a.merge))
    return 0


if __name__ == "__main__":
    sys.exit(main())
