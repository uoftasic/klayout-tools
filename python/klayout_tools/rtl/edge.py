"""Live DRC at an RTL box's edge (roadmap RTL-5): the analog layout must stay out of the box.

Before hardening, an RTL box is an empty room with its planned pins, so an analog wire or device drawn across it
passes DRC and then collides with the standard cells and routing LibreLane puts there. ``keepout`` reports every
piece of layout from outside the block's cell that lies inside the box on the layers the block uses (li to met4
on sky130A) and touches none of the block's pins: a wire landing on a pin, or a strap on the block's supply pin, is a
connection and passes. Touching the block's other metal is not: after hardening, a wire left where a pin used to be
(the pins moved and the block was hardened again) runs into the block's own routing, and is flagged. The PDK deck
checks spacing to the real block; this check catches what runs into or over it.

Live DRC runs it with its quick checks (``verify.engine.EXTRA_CHECKS``, filled by the workbench).
"""

import klayout.db as db
from klayout_tools import pdk as pdk_rules
from klayout_tools.core import props
from klayout_tools.schematic import rooms

from .blocks import planned_pins

RULE = "RTL box keep-out"
# the layers a hardened block uses, from the bottom (LibreLane's default RT_MAX_LAYER here is met4)
LAYERS = {"sky130A": ("li", "met1", "met2", "met3", "met4")}


def _rtl_instances(top):
    return [inst for inst in top.each_inst() if inst.property(props.RTL_INSTANCE) == "sdl:rtl"]


def keepout(layout, top, pdk, window=None, paths=None):
    """[(rule, DPolygon)]: pieces of layout inside an RTL box (a room whose outline belongs to an RTL block) on the
    block's layers that come from outside the block's own cell and touch none of the block's pins on that layer.

    A piece is a connected part of the analog shapes inside the box. One that touches a pin of the block (its
    planned pins; after hardening also its pin shapes, supply pins included) is a connection, and LVS judges it; one
    that touches no pin is an intrusion, also when it overlaps the hardened block's own metal. Pieces are found over
    the whole box, so ``window`` (DBox) only picks and clips the markers. ``paths``: only these rooms."""
    if pdk not in LAYERS:
        return []
    table = pdk_rules.get(pdk)
    boxes = [r["box"] for p, r in rooms.read(layout, top).items()
             if r["shape"].property(props.ROOM_OUTLINE) is not None and (paths is None or p in paths)]
    if window is not None:
        boxes = [b for b in boxes if b.overlaps(window)]
    if not boxes:
        return []
    blocks = _rtl_instances(top)
    dbu = layout.dbu
    area = db.Region()
    for b in boxes:
        area.insert(b.to_itype(dbu))
    clip = db.Region(window.to_itype(dbu)) if window is not None else None
    planned = {}                                # metal -> Region of the planned pins, in top's coordinates
    for inst in blocks:
        for metal, rect, _ in planned_pins(layout, inst).values():
            planned.setdefault(metal, db.Region()).insert((inst.dcplx_trans * rect).to_itype(dbu))
    out = []
    for name in LAYERS[pdk]:
        drawn = layout.find_layer(*table.layer(name))
        pin_index = layout.find_layer(*table.pin[name]) if name in table.pin else None
        analog = db.Region()
        for li in (drawn, pin_index):           # pin shapes too: a port marker left on a moved pin is drawn so
            if li is None:
                continue
            it = db.RecursiveShapeIterator(layout, top, li, area.bbox())
            if blocks:
                it.unselect_cells([inst.cell_index for inst in blocks])
            analog += db.Region(it)
        analog = (analog & area).merged()
        if analog.is_empty():
            continue
        block = planned.get(name, db.Region()).dup()
        if pin_index is not None:
            for inst in blocks:
                block += db.Region(inst.cell.begin_shapes_rec(pin_index)).transformed(inst.cplx_trans)
        loose = analog.not_interacting(block)
        if clip is not None:
            loose = loose & clip
        for poly in loose.merged().each():
            out.append(("%s: %s" % (RULE, name), poly.to_dtype(dbu)))
    return out


def left_behind(layout, top, pdk, path):
    """How many pieces of layout inside the room ``path`` touch none of its block's pins, as a sentence for the
    status bar after pins move or a block is hardened again ("" when there are none)."""
    hits = keepout(layout, top, pdk, paths={path})
    if not hits:
        return ""
    return (" %d piece%s of layout inside %s touch%s no pin (wires to pins that moved?): turn on Live DRC to see "
            "them." % (len(hits), "s" if len(hits) != 1 else "", path, "" if len(hits) != 1 else "es"))


def live_check(layout, cell, window, pdk):
    """The hook for ``verify.engine.EXTRA_CHECKS``."""
    return keepout(layout, cell, pdk, window)
