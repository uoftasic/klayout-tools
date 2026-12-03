"""Move hardened RTL blocks that older layouts copied in to their own files (``rtl.externalize``):
``<layout stem>.blocks/<module>.gds`` next to the layout, placed back as a library cell, the link's paths made
relative. The geometry of every top cell is checked unchanged before the layout is written.

    python3 tools/rtl/externalize_blocks.py designs/buck/sky130A/buck_ctrl.gds designs/rtl_box/sky130A/mixed_top.gds
"""

import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path[:0] = [os.path.join(REPO, "python"), os.path.join(KMP, "python")]

import klayout.db as db  # noqa: E402

from klayout_tools.rtl import blocks as rtl  # noqa: E402
from klayout_tools.schematic.session import Session  # noqa: E402


def _flat(layout, cell):
    out = {}
    for li in layout.layer_indexes():
        region = db.Region(cell.begin_shapes_rec(li))
        if not region.is_empty():
            out[layout.get_info(li).to_s()] = (region.merged().area(), region.merged().count())
    return out


def externalize_file(gds):
    gds = os.path.abspath(gds)
    layout = db.Layout()
    layout.read(gds)
    session = Session(write_on_change=False)
    link = session.link(layout, gds)
    if link is None:
        raise SystemExit("%s has no link" % gds)
    before = {c.name: _flat(layout, c) for c in layout.top_cells()}
    moved = []
    for name, sidecar in link["cells"].items():
        top = layout.cell(name)
        if top is None:
            continue
        for path, spec in sidecar["instances"].items():
            if spec.get("rtl"):
                target = rtl.externalize(layout, top, sidecar, path, gds)
                moved.append((name, path, target))
    after = {c.name: _flat(layout, c) for c in layout.top_cells()}
    if after != before:
        raise SystemExit("%s: geometry changed, not written" % gds)
    layout.write(gds)
    session.save(layout, gds)
    return moved


if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(path, externalize_file(path))
