"""Shapes and devices outside the layout's limits (roadmap TPO-1, ``core.limits``).

    found = limits.check(layout, cell, table)          # [(rule, DPolygon or DBox)], the whole cell
    found = limits.check(layout, cell, table, window)  # what lies in the window, cut to it

Live DRC and DRC visible area run it with their quick checks (``engine.EXTRA_CHECKS``, filled by the workbench).
"""

import klayout.db as db
from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits


def _devices(layout, cell, table, window, trans, out):
    """Forbidden cells placed under ``cell`` that touch the window; a forbidden cell is not searched further."""
    for inst in cell.each_inst():
        name = inst.cell.basic_name()
        why = limits.device_reason(layout, table, name)
        for t in inst.cell_inst.each_cplx_trans():
            at = trans * t
            box = inst.cell.bbox().transformed(at).to_dtype(layout.dbu)
            if box.empty() or (window is not None and not box.touches(window)):
                continue
            if why is None:
                _devices(layout, inst.cell, table, window, at, out)
            else:
                out.append(("limits: " + why, box & window if window is not None else box))


def check(layout, cell, table, window=None):
    if not limits.get(layout):
        return []
    try:
        layers = limits.forbidden_layers(layout, table)
    except ValueError as e:                        # a sidecar of another PDK, or edited by hand
        return [("limits: %s" % e, window or cell.dbbox())]
    out = []
    ibox = window.to_itype(layout.dbu) if window is not None else None
    top = limits.get(layout).get("top_metal")
    for name in layers:
        li = layout.find_layer(*table.layer(name))
        if li is None:
            continue
        if ibox is None:
            found = db.Region(cell.begin_shapes_rec(li)).merged()
        else:
            found = (db.Region(cell.begin_shapes_rec_touching(li, ibox)) & db.Region(ibox)).merged()
        out += [("limits: %s above %s" % (name, top), p.to_dtype(layout.dbu)) for p in found.each()]
    _devices(layout, cell, table, window, db.ICplxTrans(), out)
    return out


def live_check(layout, cell, window, pdk):
    """The hook for ``engine.EXTRA_CHECKS``."""
    return check(layout, cell, pdk_rules.get(pdk), window) if pdk in pdk_rules.NAMES else []
