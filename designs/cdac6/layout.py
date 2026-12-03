"""The 6-bit capacitor DAC (sky130A, roadmap REF-3): one common-centroid MIM array with a common top plate.

    python3 designs/cdac6/layout.py [out.gds]     # default: designs/cdac6/sky130A/cdac6.gds

Bit k has 2**k units of a 5 x 5 um cap_mim_m3_1 (63 units, no termination unit). The array is CC_ARRAY with
Routing "common top plate" (``matching/cap_router.py``) in the block-chessboard style: the bits' units spread in
a 7 x 9 grid with every centroid at the centre and at most four bits in a column. Each bit's bottom plates go to
its own met3 bus below the array, the top plates to one met5 bus above (TOP). CC_ARRAY names its devices with one
letter, so the buses A to F are renamed to the schematic's pins B0 to B5. Drawn flat into the top cell (the
units stay Magic's cells), as ``matching.pcell.draw``; Make matched array from a schematic takes MOS devices only.
Needs klayout-magic-pcells and Magic.
"""

import argparse
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
KMP = Path(os.environ.get("KMP_REPO", REPO.parent / "klayout-magic-pcells"))
sys.path[:0] = [str(REPO / "python"), str(KMP / "python")]

import klayout.db as db  # noqa: E402

import klayout_magic_pcells as kmp  # noqa: E402
from klayout_tools import matching  # noqa: E402
from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.matching import pcell  # noqa: E402

UNIT = "sky130_magic/sky130_fd_pr__cap_mim_m3_1"
BITS = "ABCDEF"                       # CC_ARRAY's device names, bit 0 first
PARAMS = {"unit": UNIT, "unit_params": "w=5 l=5",
          "devices": ",".join("%s:%d" % (n, 2 ** k) for k, n in enumerate(BITS)),
          "style": "block", "dummies": "none", "route": "mim_top"}


def build(output):
    output = output.resolve()
    if kmp.register("sky130A") is None:
        raise RuntimeError("sky130A Magic PCells are unavailable")
    matching.register()
    layout = db.Layout()
    layout.dbu = 0.001
    top = layout.create_cell("cdac6")
    v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
    v.update(PARAMS)
    info = pcell.draw(layout, top, v)
    rename = {n: "B%d" % k for k, n in enumerate(BITS)}
    table = pdk_rules.get("sky130A")
    li = layout.layer(*table.label["met3"])
    renamed = 0
    for sh in top.shapes(li).each():
        if sh.is_text() and sh.text_string in rename:
            sh.text_string = rename[sh.text_string]
            renamed += 1
    if renamed != len(BITS):
        raise RuntimeError("expected %d bit buses, renamed %d" % (len(BITS), renamed))
    layout.write(str(output))
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("output", nargs="?", default=str(HERE / "sky130A" / "cdac6.gds"))
    a = ap.parse_args(argv)
    info = build(Path(a.output))
    print("\n".join(" ".join(r) for r in info["pattern"].grid))
    for net, p in info["route"]["parasitics"].items():
        print(net, {k: round(x, 3) for k, x in p.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
