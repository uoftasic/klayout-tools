"""Render the reference designs' layouts for designs/README.md (docs/img/designs/*.png), headless.

    python3 tools/screenshots/designs_shots.py            # every picture
    python3 tools/screenshots/designs_shots.py ota5t_cc   # the ones whose name starts so

Each picture is the GDS as checked in, with the PDK's layer colours, every hierarchy level shown, on white. The
trunks picture draws the matched OTA's input-pair array twice, its met3 trunks left of the units and over them.
Needs klayout (the Python module) and, for the trunks picture, klayout-magic-pcells and Magic.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path[:0] = [os.path.join(REPO, "python"), os.path.join(KMP, "python")]

import klayout.db as db  # noqa: E402
import klayout.lay as lay  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
LYP = {"sky130A": os.path.join(PDK_ROOT, "sky130A", "libs.tech", "klayout", "tech", "sky130A.lyp"),
       "gf180mcuD": os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "klayout", "tech", "gf180mcu.lyp")}
OUT = os.path.join(REPO, "docs", "img", "designs")

# picture name: (GDS under designs/, PDK, width, height in pixels)
SHOTS = {
    "ota5t_cc": ("ota5t_cc/sky130A/ota5t_cc.gds", "sky130A", 700, 800),
    "ota5t_sky130A": ("ota5t/sky130A/ota5t.gds", "sky130A", 700, 600),
    "ota5t_gf180mcuD": ("ota5t/gf180mcuD/ota5t.gds", "gf180mcuD", 700, 600),
    "ldo": ("ldo/sky130A/ldo.gds", "sky130A", 800, 720),
    "buck": ("buck/sky130A/buck.gds", "sky130A", 1400, 260),
    "buck_hw": ("buck/sky130A/buck_hw.gds", "sky130A", 1400, 300),
    "buck_ctrl": ("buck/sky130A/buck_ctrl.gds", "sky130A", 1400, 420),
    "ota_miller": ("ota_miller/sky130A/ota_miller.gds", "sky130A", 900, 800),
    "bandgap": ("bandgap/sky130A/bandgap.gds", "sky130A", 1000, 800),
    "mixed_top": ("rtl_box/sky130A/mixed_top.gds", "sky130A", 900, 800),
    "cdac6": ("cdac6/sky130A/cdac6.gds", "sky130A", 700, 900),
    "twophase": ("twophase/sky130A/twophase.gds", "sky130A", 1000, 460),
}


def render(layout_or_path, pdk, path, width, height):
    view = lay.LayoutView()
    view.set_config("background-color", "#ffffff")
    view.set_config("grid-visible", "false")
    if isinstance(layout_or_path, str):
        view.load_layout(layout_or_path, True)
    else:
        view.show_layout(layout_or_path, True)
    if os.path.isfile(LYP.get(pdk, "")):
        view.load_layer_props(LYP[pdk])
    view.max_hier()
    view.zoom_fit()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    view.save_image(path, width, height)
    print(os.path.relpath(path, REPO))


def trunks(path):
    """The matched OTA's pair array with its trunks left of the units, and over them."""
    import klayout_magic_pcells as kmp
    from klayout_tools import libraries
    from klayout_tools.schematic.importer import read_sidecar
    kmp.register("sky130A")
    libraries.register()
    spec = read_sidecar(os.path.join(REPO, "designs", "ota5t_cc", "sky130A", "ota5t_cc.gds.kt.json"))
    params = spec["instances"]["XM1+XM2"]["params"]
    ly = db.Layout()
    top = ly.create_cell("trunks")
    x = 0.0
    for trunk in ("left", "over"):
        cell = ly.create_cell("CC_ARRAY", libraries.NAMES["sky130A"], dict(params, trunks=trunk))
        b = cell.dbbox()
        top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(db.DVector(x - b.left, -b.bottom))))
        print("trunks %s: %.2f x %.2f um" % (trunk, b.width(), b.height()))
        x += b.width() + 4.0
    render(ly, "sky130A", path, 1200, 560)


def main(argv):
    want = argv or list(SHOTS) + ["trunks"]
    for name, (gds, pdk, w, h) in SHOTS.items():
        if any(name.startswith(p) for p in want):
            render(os.path.join(REPO, "designs", gds), pdk, os.path.join(OUT, name + ".png"), w, h)
    if any("trunks".startswith(p) or p.startswith("trunks") for p in want):
        trunks(os.path.join(OUT, "cc_trunks.png"))


if __name__ == "__main__":
    main(sys.argv[1:])
