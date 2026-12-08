"""Standard cells in schematic-driven layout (SCH-4): the PDK's standard-cell libraries as devices.

A netlist subcircuit instance whose model starts with a library prefix of the rule table's ``STDCELLS``
(``sky130_fd_sc_hd__inv_4``, ``gf180mcu_fd_sc_mcu7t5v0__nand2_1``) is that cell of the library
(``pdk.stdcells``, which also reads the files):

* its terminals are the subcircuit's ports, in the order of the library's SPICE netlist
  (``$PDK_ROOT/<pdk>/libs.ref/<library>/spice/<library>.spice``), which is the order xschem's symbols write;
* its layout is the library's GDS cell (``.../gds/<library>.gds``), copied into the layout once and placed as an
  ordinary instance, so the layout stays self-contained;
* its pins are the cell's pin labels on metal (``terminals.labelled_terminals``). The well pins (sky130's
  VPB/VNB, gf180mcuD's VNW/VPW) are labelled on the wells, not on metal, so like a MOS body without a tap they
  are not checked.

``place_in_row`` lines cells up in rows with their taps (Rooms > Place standard cells in rows).
"""

import os

from klayout_tools.core import props
from klayout_tools.pdk import stdcells as lib_files

KIND = "stdcell"

_GDS = {}          # gds path -> klayout.db.Layout


def load(layout, pdk, library, cell):
    """The layout's cell ``cell`` of standard-cell library ``library``: copied in from the library's GDS the first
    time, the existing cell of that name afterwards."""
    if layout.has_cell(cell):
        return layout.cell(cell)
    import klayout.db as db
    path = lib_files.gds_path(pdk, library)
    src = _GDS.get(path)
    if src is None:
        if not os.path.isfile(path):
            raise RuntimeError("standard-cell library %s: no GDS at %s" % (library, path))
        src = db.Layout()
        src.read(path)
        _GDS[path] = src
    if not src.has_cell(cell):
        raise RuntimeError("standard-cell library %s has no cell %s" % (library, cell))
    out = layout.create_cell(cell)
    out.copy_tree(src.cell(cell))
    return out


def untapped(layout, top, sidecar, pdk):
    """[(instance name, DBox)] of the linked standard cells of ``top`` whose row has no well-tap cell: the cells
    and taps that abut each other side by side form a row, and a row of a library that has a tap cell
    (``STDCELLS``'s "tap") needs one, or its wells float and LVS fails on the well pins (VPB, VNB) while the
    connectivity check, which does not check wells, says nothing. Rooms > Place standard cells in rows adds the
    taps."""
    from .importer import instances_by_name
    linked = {n: i for n, i in instances_by_name(top).items()
              if (sidecar["instances"].get(n) or {}).get("kind") == KIND}
    if not linked:
        return []
    libs = lib_files.libraries(pdk)
    taps = {conf["tap"] for conf in libs.values() if conf.get("tap")}
    cells = {i.cell.name for i in linked.values()}
    with_tap = {c for c in cells if (lib_files.library_of(pdk, c) or {}).get("tap")}
    if not with_tap:
        return []
    eps = 2 * layout.dbu
    pieces = [(i.dbbox(), i.cell.name in taps) for i in top.each_inst()
              if i.cell.name in taps or i.cell.name in cells or i.property(props.STDCELL_FILL)]

    def beside(a, b):                       # side by side in one row: touching, mostly the same height
        if not a.enlarged(eps, -eps).overlaps(b):
            return False
        return min(a.top, b.top) - max(a.bottom, b.bottom) > 0.5 * min(a.height(), b.height())

    out = []
    for name, inst in sorted(linked.items()):
        if inst.cell.name not in with_tap:
            continue
        row, todo, tapped = {id(inst)}, [inst.dbbox()], False
        seen = set()
        while todo and not tapped:
            box = todo.pop()
            for k, (b, is_tap) in enumerate(pieces):
                if k in seen or not beside(box, b):
                    continue
                seen.add(k)
                tapped = tapped or is_tap
                todo.append(b)
        if not tapped:
            out.append((name, inst.dbbox()))
    return out


# ---- Place in row ------------------------------------------------------------------------------------------------


def _row_split(widths, rows):
    """Cut the cells (their widths, in order) into ``rows`` consecutive runs of about equal width."""
    total = sum(widths)
    out, cur, acc = [], [], 0.0
    for i, w in enumerate(widths):
        left = len(widths) - i                     # cells left, this one included
        need = rows - len(out) - 1                 # rows still to fill after the current one
        if cur and (acc + w / 2 > total * (len(out) + 1) / rows or left <= need) and len(out) < rows - 1:
            out.append(cur)
            cur = []
        cur.append(i)
        acc += w
    out.append(cur)
    return out


def place_in_row(layout, top, instances, pdk, rows=None, origin=None):
    """Line up standard-cell instances of ``top`` (all of one library) on the library's site grid: ``rows`` rows
    (default: about square), every other row flipped so neighbouring rows share a power rail and a well, in the
    cells' present order (top row first, left to right). Each row starts and ends with the library's end cap
    when it has one, and gets its well-tap cell at both ends and wherever a cell would otherwise be more than the
    rule table's latch-up distance from a tap (``lu_max``, or the library's
    ``lu_rule``). Taps and end caps placed here before, where the cells were, are removed
    first. ``origin`` (x, y um): the lower left corner of the first row, default the cells' lower left corner
    snapped down to the site grid. Returns {"library", "rows", "taps", "endcaps", "box" (DBox)}."""
    import math

    import klayout.db as db

    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import props
    cells = [i for i in instances if not i.property(props.STDCELL_FILL)]
    if not cells:
        raise ValueError("no standard cells to place")
    libs = set()
    for inst in cells:
        e = lib_files.entry(pdk, inst.cell.name)
        if e is None or e["cell"] != inst.cell.name:
            raise ValueError("%s is not a standard cell of the PDK's libraries" % inst.cell.name)
        libs.add(e["library"])
    if len(libs) > 1:
        raise ValueError("cells of several libraries (%s): place each library's cells on its own" %
                         ", ".join(sorted(libs)))
    library = libs.pop()
    conf = lib_files.library_of(pdk, library + "__")
    sizes, (sw, h) = lib_files.lef(pdk, library)
    lu = pdk_rules.get(pdk).um(conf.get("lu_rule", "lu_max"))

    def width(name):
        if name in sizes:
            return sizes[name][0]
        return math.ceil(layout.cell(name).dbbox().width() / sw - 1e-6) * sw

    def outline(inst):                          # the cell's boundary (its LEF SIZE), placed
        return inst.dcplx_trans * db.DBox(0, 0, width(inst.cell.name), h)

    was = db.DBox()
    for inst in cells:
        was += outline(inst)
    # taps and end caps of an earlier Place in row over these cells: those touching them, and so on along the row
    fills = [(i, outline(i)) for i in top.each_inst() if i.property(props.STDCELL_FILL)]
    boxes, gone = [outline(i) for i in cells], set()
    grew = True
    while grew:
        grew = False
        for k, (inst, box) in enumerate(fills):
            side = box.enlarged(2 * layout.dbu, -2 * layout.dbu)
            if k not in gone and any(side.overlaps(b) for b in boxes):     # a neighbour in the row
                gone.add(k)
                boxes.append(box)
                grew = True
    doomed = {(round(fills[k][1].left, 4), round(fills[k][1].bottom, 4), fills[k][0].cell.name) for k in gone}
    while doomed:                               # one at a time: deleting an instance can move the others
        for inst in top.each_inst():
            o = outline(inst)
            key = (round(o.left, 4), round(o.bottom, 4), inst.cell.name)
            if key in doomed and inst.property(props.STDCELL_FILL):
                doomed.discard(key)
                inst.delete()
                break
        else:
            break
    for box in boxes:                           # the old row, its taps and end caps included
        was += box
    cells.sort(key=lambda i: (-round(outline(i).bottom / h), outline(i).left))
    widths = [width(i.cell.name) for i in cells]
    if rows is None:
        rows = max(1, int(round(math.sqrt(sum(widths) / h))))
    rows = max(1, min(int(rows), len(cells)))
    if origin is None:
        origin = (math.floor(was.left / sw + 1e-6) * sw, math.floor(was.bottom / h + 1e-6) * h)
    x0, y0 = origin

    tap, endcap = conf.get("tap"), conf.get("endcap")
    tap_w = width(load(layout, pdk, library, tap).name) if tap else 0.0
    end_w = width(load(layout, pdk, library, endcap).name) if endcap else 0.0
    report = {"library": library, "rows": rows, "taps": 0, "endcaps": 0, "box": db.DBox()}

    def put(inst_or_cell, x, w, y, flipped, mirrored=False, fill=None):
        if flipped:
            t = db.DTrans(db.DTrans.R180 if mirrored else db.DTrans.M0, db.DVector(x + (w if mirrored else 0), y + h))
        else:
            t = db.DTrans(db.DTrans.M90 if mirrored else db.DTrans.R0, db.DVector(x + (w if mirrored else 0), y))
        if fill is None:
            inst_or_cell.dcplx_trans = db.DCplxTrans(t)
        else:
            inst = top.insert(db.DCellInstArray(layout.cell(inst_or_cell).cell_index(), t))
            inst.set_property(props.STDCELL_FILL, fill)
            report["taps" if fill == "tap" else "endcaps"] += 1
        report["box"] += db.DBox(x, y, x + w, y + h)

    split = _row_split(widths, rows)
    for k, members in enumerate(split):
        y, x = y0 + (len(split) - 1 - k) * h, x0          # the first cells (the top ones) in the top row
        flipped = int(round(y / h)) % 2 == 1               # by the row's place on the site grid
        if endcap:
            put(endcap, x, end_w, y, flipped, fill="endcap")
            x += end_w
        last_tap = None
        if tap:
            put(tap, x, tap_w, y, flipped, fill="tap")
            x += tap_w
            last_tap = x
        for k in members:
            w = widths[k]
            if tap and x + w - last_tap > 2 * lu:
                put(tap, x, tap_w, y, flipped, fill="tap")
                x += tap_w
                last_tap = x
            put(cells[k], x, w, y, flipped)
            x += w
        if tap and x > last_tap:
            put(tap, x, tap_w, y, flipped, fill="tap")
            x += tap_w
        if endcap:
            put(endcap, x, end_w, y, flipped, mirrored=True, fill="endcap")
    return report
