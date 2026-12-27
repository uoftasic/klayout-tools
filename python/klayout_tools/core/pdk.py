"""The PDK a layout is drawn in.

    from klayout_tools.core import pdk
    pdk.current(cellview)          # "sky130A", from the layout's technology, else $PDK; None if neither is known
    pdk.current("gf180mcu")        # "gf180mcuD": KLayout's technology name for it
    pdk.name("sky130")             # "sky130A": a technology name only, no $PDK
"""

import os

# The PDKs the tools support, by their PDK_ROOT folder name (also pdk_rules' table names)
NAMES = ("sky130A", "gf180mcuD")

# KLayout technology names (the .lyt <name>) that differ from the PDK's
TECH_ALIASES = {"sky130": "sky130A", "gf180mcu": "gf180mcuD"}


def name(technology):
    """The supported PDK a technology or PDK name stands for, else None."""
    pdk = TECH_ALIASES.get(technology or "", technology)
    return pdk if pdk in NAMES else None


def technology(pdk, names):
    """The one of KLayout's technology ``names`` that stands for ``pdk`` ("gf180mcu" for gf180mcuD), else ``pdk``."""
    return next((n for n in names if name(n) == pdk), pdk)


def technology_of(obj):
    """The technology name of a string, a CellView, a Layout or a LayoutView (its active cell view); None if it
    has none."""
    if obj is None or isinstance(obj, str):
        return obj or None
    if hasattr(obj, "active_cellview"):           # LayoutView
        obj = obj.active_cellview()
    tech = getattr(obj, "technology", None)        # CellView
    if tech is None:
        tech = getattr(obj, "technology_name", None)   # Layout
    if callable(tech):
        tech = tech()
    return tech or None


def current(obj=None):
    """The PDK of ``obj`` (a technology name, CellView, Layout or LayoutView) when it is a supported one, else
    $PDK when that is, else None."""
    for candidate in (technology_of(obj), os.environ.get("PDK")):
        pdk = name(candidate)
        if pdk:
            return pdk
    return None


def root():
    """$PDK_ROOT, the folder holding the PDKs (``/foss/pdks`` in the container when unset)."""
    return os.environ.get("PDK_ROOT", "/foss/pdks")
