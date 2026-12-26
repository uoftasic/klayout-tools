"""Tier 0: width and space of each layer, in process, on a clipped cell; and the PCells that failed to draw."""

import klayout.db as db
from klayout_tools.core import overlays

from .pdk import TIER0

PCELL_RULE = "PCell failed"


def pcell_failures(layout, cell):
    """[(rule, DBox)]: one marker over each placed PCell that could not draw (its error text on
    ``core.overlays.PCELL_ERROR``, which no deck reads), the rule naming its message."""
    li = layout.find_layer(*overlays.PCELL_ERROR)
    if li is None:
        return []
    boxes = db.Region(cell.begin_shapes_rec(li))        # the error boxes the PCells draw next to their text
    it = db.RecursiveShapeIterator(layout, cell, li)
    it.shape_flags = db.Shapes.STexts
    out = []
    while not it.at_end():
        at = it.trans() * it.shape().text.position()
        near = boxes.interacting(db.Region(db.Box(at, at).enlarged(1, 1)))
        box = (near.bbox() if not near.is_empty() else db.Box(at, at).enlarged(int(0.5 / layout.dbu))).to_dtype(
            layout.dbu)
        message = it.shape().text_string
        out.append(("%s: %s" % (PCELL_RULE, message if len(message) <= 80 else message[:77] + "..."), box))
        it.next()
    return out


def check(layout, cell, pdk):
    """[(rule, DEdgePair)] for every width/space violation in ``cell``, then ``pcell_failures``. Euclidian, as both
    PDKs' decks measure these layers: corner to corner too, across a diagonal gap and across the neck between two inner
    corners."""
    table = TIER0.get(pdk, {})
    out = []
    for (l, d), (name, w, s) in table.items():
        li = layout.find_layer(l, d)
        if li is None:
            continue
        reg = db.Region(cell.begin_shapes_rec(li)).merged()
        if reg.is_empty():
            continue
        wu, su = int(round(w / layout.dbu)), int(round(s / layout.dbu))
        for ep in reg.width_check(wu, False, db.Metrics.Euclidian).each():
            out.append(("%s width < %g" % (name, w), ep.to_dtype(layout.dbu)))
        for ep in reg.space_check(su, False, db.Metrics.Euclidian).each():
            out.append(("%s space < %g" % (name, s), ep.to_dtype(layout.dbu)))
    return out + pcell_failures(layout, cell)
