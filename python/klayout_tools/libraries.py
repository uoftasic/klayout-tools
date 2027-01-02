"""One KLayout library per PDK with every cell klayout-tools draws (roadmap PLT-2).

    sky130_tools     GUARD_RING, VIA_STACK, CC_ARRAY, RES_STRING, METAL_MESH, VIA_WALL, DECAP, HW_FET, PWR_FINGER
    gf180mcu_tools   GUARD_RING, VIA_STACK, CC_ARRAY, RES_STRING, METAL_MESH, VIA_WALL, DECAP, PWR_FINGER

The names follow the device libraries' (``sky130_magic``, ``gf180mcu_magic``). CC_ARRAY offers the unit cells of
its own PDK's ``*_magic`` library only. ``register()`` is idempotent: a library is made again only when its
PDK's ``*_magic`` library appeared since (so that CC_ARRAY's unit list fills in).

    from klayout_tools import libraries
    libraries.register()                      # every PDK
    layout.create_cell("CC_ARRAY", libraries.NAMES["gf180mcuD"], {...})
"""

import logging

import klayout.db as db

NAMES = {"sky130A": "sky130_tools", "gf180mcuD": "gf180mcu_tools"}
MAGIC = {"sky130A": "sky130_magic", "gf180mcuD": "gf180mcu_magic"}

log = logging.getLogger("klayout_tools.libraries")

_made = {}          # pdk -> (Library, whether its *_magic library was registered then)


def name_of(pdk):
    """The library of ``pdk`` (a PDK or a KLayout technology name), or None."""
    from .core import pdk as core_pdk
    return NAMES.get(core_pdk.name(pdk) or pdk)


def cells(pdk):
    """[(PCell name, declaration)] of ``pdk``'s library. A family that can't be set up (the power PCells need
    their disk cache) is left out with one logged error."""
    from .gen.pcell import GuardRingPCell, MetalMeshPCell, ViaStackPCell, ViaWallPCell
    from .matching.pcell import CCArrayPCell
    from .matching.res_string_pcell import ResStringPCell
    out = [("GUARD_RING", GuardRingPCell(pdk)), ("VIA_STACK", ViaStackPCell(pdk)), ("CC_ARRAY", CCArrayPCell(pdk)),
           ("RES_STRING", ResStringPCell(pdk)), ("METAL_MESH", MetalMeshPCell(pdk)),
           ("VIA_WALL", ViaWallPCell(pdk))]
    from .power import decap_pcell
    out.append((decap_pcell.PCELL_NAME, decap_pcell.DecapPCell(pdk)))
    if pdk == "sky130A":
        from .power import pcell as power_pcell
        try:
            out += power_pcell.declarations()
        except Exception as e:      # noqa: BLE001 - the other cells still register
            log.error("klayout_tools: HW_FET and PWR_FINGER not registered: %s", e)
    elif pdk == "gf180mcuD":
        try:
            from .power.finger_pcell import PCELL_NAME, FingerPCell
            out.append((PCELL_NAME, FingerPCell(pdk)))
        except Exception as e:      # noqa: BLE001 - the other cells still register
            log.error("klayout_tools: PWR_FINGER not registered: %s", e)
    return out


class ToolsLibrary(db.Library):
    def __init__(self, pdk):
        super().__init__()
        self.pdk = pdk
        decls = cells(pdk)
        self.description = "klayout-tools for %s: %s" % (pdk, ", ".join(n for n, _ in decls))
        self.layout().dbu = 0.001
        for name, decl in decls:
            self.layout().register_pcell(name, decl)
        self.register(NAMES[pdk])


def register(pdks=None):
    """Register the library of each of ``pdks`` (default: all) and return {pdk: Library}."""
    for pdk in pdks or NAMES:
        has_magic = db.Library.library_by_name(MAGIC[pdk]) is not None
        got = _made.get(pdk)
        if got is not None and db.Library.library_by_name(NAMES[pdk]) is not None and got[1] == has_magic:
            continue
        try:
            _made[pdk] = (ToolsLibrary(pdk), has_magic)
        except Exception as e:      # noqa: BLE001
            log.error("klayout_tools: %s not registered: %s", NAMES[pdk], e)
    return {pdk: lib for pdk, (lib, _) in _made.items()}
