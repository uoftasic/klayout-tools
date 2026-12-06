"""Rooms and RTL pin plans outside the design (roadmap PLT-5, docs/archive/overlays.md part C3).

Rooms (``overlays.ROOM``) and pin plans (``overlays.RTL_PIN_PLAN``) are written by our own tools, so they do not
have to be in the design. Each design layout gets an **overlay layout**: a separate ``db.Layout`` with the same
database unit, holding those two layers in cells named like the design's. A room lives in the overlay cell named
after the design's top, in top coordinates; an RTL block's pin plan lives in the overlay cell named after the
block's anchor cell, in that cell's coordinates, so it is always read with the design instance's transformation
and follows the block when it moves.

* Headless, the overlay layout is made in memory on first use.
* In the GUI the same overlay layout is a second layout in the design's view, so rooms can be selected and
  edited with KLayout's own tools (``attach`` puts the view's layout in place, keeping what was there).
* On disk it is part of the sidecar (``dump``/``load``), written when the design is saved.
* A layout that still has 255/20 or 255/21 shapes (made before PLT-5) has them moved into its overlay the first
  time it is asked for (``migrated`` says which layouts that happened to).

    from klayout_tools.core import overlay_store
    ov = overlay_store.cell(layout, top.name)          # the overlay cell for ``top``
    ov.shapes(overlay_store.layer(layout, overlays.ROOM))
"""

import itertools

import klayout.db as db

from . import overlays

STORED = (overlays.ROOM, overlays.RTL_PIN_PLAN)        # the layers that leave the design
_KEY = "kt_overlay_id"
OWNER_KEY = "kt_overlay_of"             # on an overlay layout: the ``_KEY`` of the design it belongs to
_overlays = {}          # id -> overlay db.Layout
_designs = {}           # id -> design db.Layout (to see whether it is still alive)
_ids = itertools.count(1)
migrated = {}           # id -> {"rooms": n, "pins": n} for layouts whose 255/20 and 255/21 shapes moved here


def _id(layout, create):
    value = layout.meta_info_value(_KEY)
    if value is None and create:
        value = "kt%d" % next(_ids)
        layout.add_meta_info(db.LayoutMetaInfo(_KEY, value, "klayout-tools overlay", False))
    return value


def get(layout, create=True):
    """The overlay layout of the design ``layout`` (made, with the design's old overlay shapes moved in, the first
    time), or None when ``create`` is false and there is none yet."""
    key = _id(layout, create)
    if key is None:
        return None
    ov = _overlays.get(key)
    if ov is None and create:
        ov = db.Layout()
        ov.dbu = layout.dbu
        _overlays[key] = ov
        _designs[key] = layout
        _migrate(layout, ov, key)
    return ov


def attach(layout, overlay):
    """Make ``overlay`` (the view's second layout) the overlay of ``layout``, moving what the old one held."""
    key = _id(layout, True)
    old = _overlays.get(key)
    overlay.dbu = layout.dbu
    overlay.add_meta_info(db.LayoutMetaInfo(OWNER_KEY, key, "klayout-tools overlay of", False))
    if old is not None and old is not overlay:
        load(layout, dump(layout), into=overlay)
    _overlays[key] = overlay
    _designs[key] = layout
    if old is None:
        _migrate(layout, overlay, key)
    return overlay


def forget(layout):
    """Drop the overlay of ``layout`` (its view closed)."""
    key = _id(layout, False)
    _overlays.pop(key, None)
    _designs.pop(key, None)


def is_overlay(layout):
    """Whether ``layout`` is an overlay layout (of some design), not a design."""
    return layout.meta_info_value(OWNER_KEY) is not None


def cellview_index(view, layout):
    """The index of the cellview in ``view`` that shows the overlay of the design ``layout``, or None."""
    key = _id(layout, False)
    if key is None:
        return None
    for i in range(view.cellviews()):
        if view.cellview(i).layout().meta_info_value(OWNER_KEY) == key:
            return i
    return None


def cell(layout, name, create=True):
    """The overlay cell called ``name`` (the design cell of that name), or None."""
    ov = get(layout, create)
    if ov is None:
        return None
    c = ov.cell(name)
    if c is None and create:
        c = ov.create_cell(name)
    return c


def layer(layout, ld):
    """The overlay layout's layer index for ``ld`` ((layer, datatype)), made if needed."""
    return get(layout).layer(*ld)


def find_layer(layout, ld):
    ov = get(layout, False)
    return None if ov is None else ov.find_layer(*ld)


def _migrate(layout, ov, key):
    counts = {"rooms": 0, "pins": 0}
    for ld, what in ((overlays.ROOM, "rooms"), (overlays.RTL_PIN_PLAN, "pins")):
        li = layout.find_layer(*ld)
        if li is None:
            continue
        target = ov.layer(*ld)
        for c in layout.each_cell():
            shapes = c.shapes(li)
            if shapes.is_empty():
                continue
            oc = ov.cell(c.name) or ov.create_cell(c.name)
            for sh in shapes.each():
                oc.shapes(target).insert(sh)
                counts[what] += 1 if not sh.is_text() else 0
            shapes.clear()
        layout.delete_layer(li)
    if counts["rooms"] or counts["pins"]:
        migrated[key] = counts


def was_migrated(layout):
    """{"rooms": n, "pins": n} when this layout's old 255/20 and 255/21 shapes were moved out of it, else None."""
    key = _id(layout, False)
    return migrated.get(key) if key else None


# -- on disk -----------------------------------------------------------------------------------------------
def _props(sh):
    p = sh.properties()
    return {str(k): v for k, v in p.items()} if p else {}


def dump(layout):
    """{cell name: {"L/D": [shape]}} of the overlay: boxes as {"box": [l, b, r, t]}, polygons as {"polygon":
    [[x, y], ...]}, texts as {"text", "at"}; each with "props" when it has properties (key → value). µm."""
    ov = get(layout, False)
    out = {}
    if ov is None:
        return out
    for c in ov.each_cell():
        layers = {}
        for ld in STORED:
            li = ov.find_layer(*ld)
            if li is None:
                continue
            items = []
            for sh in c.shapes(li).each():
                if sh.is_text():
                    t = sh.dtext
                    item = {"text": t.string, "at": [round(t.x, 6), round(t.y, 6)]}
                elif sh.is_box():
                    b = sh.dbox
                    item = {"box": [round(v, 6) for v in (b.left, b.bottom, b.right, b.top)]}
                else:
                    item = {"polygon": [[round(p.x, 6), round(p.y, 6)] for p in sh.dpolygon.each_point_hull()]}
                props = _props(sh)
                if props:
                    item["props"] = props
                items.append(item)
            if items:
                items.sort(key=lambda i: (i.get("text", ""), str(i.get("props", "")), str(i)))
                layers["%d/%d" % ld] = items
        if layers:
            out[c.name] = layers
    return out


def load(layout, data, into=None):
    """Fill the overlay of ``layout`` (or ``into``) from ``dump``'s output, replacing those cells' shapes."""
    ov = into if into is not None else get(layout)
    for name, layers in (data or {}).items():
        c = ov.cell(name) or ov.create_cell(name)
        for key, items in layers.items():
            l, d = map(int, key.split("/"))
            li = ov.layer(l, d)
            c.shapes(li).clear()
            for item in items:
                if "text" in item:
                    sh = c.shapes(li).insert(db.DText(item["text"], db.DTrans(*item["at"])))
                elif "box" in item:
                    sh = c.shapes(li).insert(db.DBox(*item["box"]))
                else:
                    sh = c.shapes(li).insert(db.DPolygon([db.DPoint(x, y) for x, y in item["polygon"]]))
                for k, v in (item.get("props") or {}).items():
                    sh.set_property(int(k), v)
    return ov


def sync_instances(layout, top):
    """Place each overlay cell that has a design instance under ``top`` at that instance's position in the
    overlay's ``top``, so pin plans show where their blocks are (the GUI calls this; reading never needs it)."""
    ov = get(layout, False)
    if ov is None:
        return
    otop = ov.cell(top.name)
    if otop is None:
        return
    want = []
    for inst in top.each_inst():
        oc = ov.cell(inst.cell.name)
        if oc is not None and oc.cell_index() != otop.cell_index() and not oc.bbox().empty():
            t = db.DCplxTrans(inst.dcplx_trans)      # a copy: the iterator reuses its Instance
            want.append((oc.cell_index(), str(t), t))
    have = sorted((i.cell_index, str(i.dcplx_trans)) for i in otop.each_inst())
    if have == sorted((c, s) for c, s, _ in want):
        return
    for i in list(otop.each_inst()):
        i.delete()
    for c, _, t in want:
        otop.insert(db.DCellInstArray(c, t))
