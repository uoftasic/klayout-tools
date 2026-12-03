"""Make the reference designs' script-drawn wiring editable (``route.branches.adopt``): every cell a design's
link (<layout>.kt.json) names gets branch tags on its untagged routing, the rest of the file unchanged.
Run after regenerating a design with its layout.py:

    python3 tools/route/adopt_designs.py                       # every designs/*/<pdk>/*.gds with a link
    python3 tools/route/adopt_designs.py designs/ldo/sky130A/ldo.gds

Each file is checked before it is written: the same geometry on every layer of every cell, the same PCell and
library references.
"""

import glob
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path[:0] = [os.path.join(REPO, "python"), os.path.join(KMP, "python")]

import klayout.db as db  # noqa: E402

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.route import branches  # noqa: E402
from klayout_tools.schematic import importer  # noqa: E402


def _fingerprint(ly):
    out = {}
    for cell in ly.each_cell():
        key = (cell.name, cell.is_proxy(), cell.library() and cell.library().name(), cell.is_pcell_variant())
        layers = {}
        for li in ly.layer_indexes():
            if cell.shapes(li).is_empty():
                continue
            # geometry only: a Region keeps shapes with different properties (the branch tags) apart
            region = db.Region()
            texts = []
            for shape in cell.shapes(li).each():
                if shape.is_text():
                    texts.append((shape.text.string, str(shape.text.trans)))
                elif shape.is_box() or shape.is_polygon() or shape.is_path():
                    region.insert(shape.polygon)
            layers[ly.get_info(li).to_s()] = (region.merged().area(), region.merged().count(), sorted(texts))
        out[key] = layers
    return out


def adopt_file(gds):
    link = gds + ".kt.json"
    cells = importer.read_link(link)
    pdk = next(iter(cells.values())).get("pdk")
    T = pdk_rules.get(pdk)
    ly = db.Layout()
    ly.read(gds)
    before = _fingerprint(ly)
    made = {}
    for name in cells:
        if ly.has_cell(name):
            made[name] = branches.adopt(ly, ly.cell(name), T)
    if not any(made.values()):
        return made
    if _fingerprint(ly) != before:
        raise RuntimeError("%s: geometry or cell references changed, not written" % gds)
    tmp = gds + ".adopt.gds"
    ly.write(tmp)
    check = db.Layout()
    check.read(tmp)
    if _fingerprint(check) != before:
        os.remove(tmp)
        raise RuntimeError("%s: the written file differs, not replaced" % gds)
    os.replace(tmp, gds)
    return made


def main(paths):
    paths = paths or sorted(g for g in glob.glob(os.path.join(REPO, "designs", "*", "*", "*.gds"))
                            if os.path.isfile(g + ".kt.json"))
    for gds in paths:
        print(os.path.relpath(gds, REPO), adopt_file(gds))


if __name__ == "__main__":
    main(sys.argv[1:])
