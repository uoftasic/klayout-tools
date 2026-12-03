"""Generators in the GUI (roadmap GEN): "Metal mesh over selection..." and "Via wall around selection..."
(More tools > Generators).

Via wall: around the selected box or polygon (removed; else the selected instances' outline), a VIA_WALL
PCell from the PDK's library (so it can be edited later: openings, rows, top metal), on a p-tap ring, tied to the
net asked for. One undo step.

Metal mesh: select a box or polygon in the current cell (on any layer: it is the outline, and is removed); one
form asks the net, the layers (``met1 h 1 4, met2 v 1 4``: metal, direction, strip width and pitch in um), the
offset, the slot width and whether to keep away from what is already there. The mesh is drawn as a cell of its
own (``MESH_<net>``, placed once) by ``gen.metal_mesh``: each layer's strips keep that metal's spacing from the
shapes the cell already has on it, and pads between non-neighbouring layers keep theirs. The cell keeps its
parameters (meta info ``kt_metal_mesh``, saved in the GDS): with the mesh selected, the same action opens the form filled in and
draws it again over the same outline (``edit_mesh``). One undo step each. The status bar gives the report.
"""

import pya

from klayout_tools.core import actions as core_actions

ACTION = "gen.metal_mesh"
WALL_ACTION = "gen.via_wall"
DEFAULT_LAYERS = "met1 h 1 4, met2 v 1 4"


def parse_layers(text):
    """``met1 h 1 4, met2 v 1 4`` -> [("met1", "h", 1.0, 4.0), ...]. ValueError with what is wrong."""
    out = []
    for piece in [p for p in text.split(",") if p.strip()]:
        f = piece.split()
        if len(f) != 4:
            raise ValueError("%r: a layer is metal, h or v, width, pitch (as met1 h 1 4)" % piece.strip())
        out.append((f[0], f[1], float(f[2]), float(f[3])))
    if not out:
        raise ValueError("give at least one layer, as met1 h 1 4")
    return out


def _pdk(view):
    from klayout_tools.core import pdk as core_pdk
    cv = view.active_cellview()
    return core_pdk.name(cv.technology) if cv.is_valid() else None


PROP = "kt_metal_mesh"      # the MESH_ cell's meta info (saved in the GDS): what it was drawn with


def _outline_json(outline):
    poly = pya.DPolygon(outline) if isinstance(outline, pya.DBox) else outline
    return [[p.x, p.y] for p in poly.each_point_hull()]


def params_of(cell):
    """The parameters a MESH_ cell was drawn with ({net, layers, offset, slot_above, avoid, outline}), or None."""
    import json
    raw = cell.meta_info_value(PROP) if cell is not None else None
    if not raw:
        return None
    p = json.loads(raw)
    p["layers"] = [tuple(l) for l in p["layers"]]
    p["outline"] = pya.DPolygon([pya.DPoint(x, y) for x, y in p["outline"]])
    return p


def selected_mesh(view):
    """The selected MESH_ instance of the current cell (or the one a selected shape of it belongs to), or None."""
    cv = view.active_cellview()
    for sel in view.each_object_selected():
        if sel.cv_index != cv.index():
            continue
        for el in sel.each_inst():
            inst = el.inst()
            if params_of(inst.cell) is not None:
                return inst
    return None


def _draw_mesh(view, cell, top, p, pdk):
    """Clear ``cell`` and draw the mesh of parameters ``p`` into it (keeping away from the rest of ``top``)."""
    import json
    from klayout_tools.core.busy import working
    from klayout_tools.gen import metal_mesh as mm
    layout = cell.layout()
    skip = [c.cell_index() for c in layout.each_cell() if c.name.startswith("MESH_")]
    keep = mm.existing(layout, top, p["outline"], p["layers"], pdk, skip=skip) if p["avoid"] else ()
    with working("Drawing the metal mesh"):
        regs, rep = mm.mesh(p["outline"], layers=p["layers"], keepouts=keep, offset=p["offset"],
                            slot_above=p["slot_above"], label=p["net"], dbu=layout.dbu, pdk=pdk)
        cell.clear_shapes()
        mm.insert(layout, cell, regs, p["net"], p["layers"], pdk)
    value = json.dumps(dict(p, layers=[list(l) for l in p["layers"]], outline=_outline_json(p["outline"])))
    cell.add_meta_info(pya.LayoutMetaInfo(PROP, value, "klayout-tools metal mesh parameters", True))
    return rep


def mesh_over(view, net, layers, slot_above=0.0, avoid=True, outline=None, offset=0.0):
    """Draw the mesh over the selected shape (or ``outline``, a DBox/DPolygon in um) of the current cell. Returns
    (cell, report). ValueError when there is no outline or the mesh cannot be drawn."""
    from klayout_tools.gen import metal_mesh as mm
    cv = view.active_cellview()
    if not cv.is_valid() or cv.cell is None:
        raise ValueError("open a layout first")
    layout, top = cv.layout(), cv.cell
    pdk = _pdk(view)
    if pdk not in ("sky130A", "gf180mcuD"):
        raise ValueError("the layout's technology is not sky130A or gf180mcuD")
    picked = None
    if outline is None:
        for sel in view.each_object_selected():
            if sel.is_cell_inst() or sel.cv_index != cv.index():
                continue
            shape = sel.shape
            if shape.is_box() or shape.is_polygon():
                picked = shape
                outline = shape.dbox if shape.is_box() else shape.dpolygon
                break
        if outline is None:
            raise ValueError("select a box or polygon in this cell: the mesh's outline")
    p = dict(net=net, layers=list(layers), offset=offset, slot_above=slot_above, avoid=bool(avoid),
             outline=pya.DPolygon(outline) if isinstance(outline, pya.DBox) else outline)
    view.transaction("Metal mesh")
    try:
        name = layout.unique_cell_name("MESH_%s" % (net or "mesh"))
        cell = layout.create_cell(name)
        try:
            rep = _draw_mesh(view, cell, top, p, pdk)
        except mm.MeshError:
            layout.delete_cell(cell.cell_index())
            raise
        if picked is not None:
            picked.delete()
            view.cancel()
        top.insert(pya.CellInstArray(cell.cell_index(), pya.Trans()))
    finally:
        view.commit()
    return cell, rep


def edit_mesh(view, inst, **changes):
    """Draw the mesh of instance ``inst`` again with ``changes`` (net, layers, offset, slot_above, avoid) over its
    stored outline: one undo step. Returns (cell, report)."""
    cv = view.active_cellview()
    p = params_of(inst.cell)
    if p is None:
        raise ValueError("%s is not a metal mesh drawn by klayout-tools" % inst.cell.name)
    unknown = set(changes) - {"net", "layers", "offset", "slot_above", "avoid"}
    if unknown:
        raise ValueError("unknown mesh parameters: %s" % ", ".join(sorted(unknown)))
    p.update(changes)
    p["layers"] = list(p["layers"])
    view.transaction("Edit metal mesh")
    try:
        rep = _draw_mesh(view, inst.cell, cv.cell, p, _pdk(view))
    finally:
        view.commit()
    return inst.cell, rep


def summary(rep):
    text = "; ".join("%s %d pieces, %.0f%%" % (m, r["pieces"], 100 * r["density"]) for m, r in rep["layers"].items())
    text += "; cuts: " + ", ".join("%s %d" % kv for kv in rep["cuts"].items())
    if rep["dropped"]:
        text += "; dropped (would float): " + ", ".join("%s %d" % kv for kv in rep["dropped"].items())
    if not rep["density_ok"]:
        text += "; above the PDK's maximum density"
    return text


def mesh_dialog(p, title="Metal mesh", exec_dialog=True):
    """A form for the mesh parameters ``p`` (net, layers, offset, slot_above, avoid). Returns the new values, or
    None when cancelled. ``exec_dialog`` False returns (dialog, read) for tests."""
    mw = pya.Application.instance().main_window()
    dlg = pya.QDialog(mw)
    dlg.windowTitle = title
    form = pya.QFormLayout(dlg)
    net = pya.QLineEdit(p["net"], dlg)
    layers = pya.QLineEdit(", ".join("%s %s %g %g" % tuple(l) for l in p["layers"]), dlg)
    layers.toolTip = "metal, h or v, strip width and pitch (um), comma separated: met1 h 1 4, met2 v 1 4"
    offset = pya.QDoubleSpinBox(dlg)
    offset.setRange(0, 1000)
    offset.decimals = 3
    offset.value = p["offset"]
    offset.toolTip = "the strips' start from the outline's lower left corner (um)"
    slot = pya.QDoubleSpinBox(dlg)
    slot.setRange(0, 1000)
    slot.decimals = 3
    slot.value = p["slot_above"]
    slot.toolTip = "strips wider than this are drawn as parallel slots (0: never)"
    avoid = pya.QCheckBox("Keep away from the metal already in the cell", dlg)
    avoid.checked = p["avoid"]
    form.addRow("Net", net)
    form.addRow("Layers", layers)
    form.addRow("Offset (um)", offset)
    form.addRow("Slot strips wider than (um)", slot)
    form.addRow(avoid)
    row = pya.QHBoxLayout()
    row.addStretch(1)
    for label, slot_ in (("Cancel", dlg.reject), ("OK", dlg.accept)):
        b = pya.QPushButton(label, dlg)
        b.clicked = slot_
        b.default = label == "OK"
        row.addWidget(b)
    form.addRow(row)

    def read():
        return dict(net=net.text.strip(), layers=parse_layers(layers.text), offset=offset.value,
                    slot_above=slot.value, avoid=avoid.checked)
    widgets = dict(net=net, layers=layers, offset=offset, slot=slot, avoid=avoid)
    if not exec_dialog:
        return dlg, read, widgets
    while dlg.exec_():
        try:
            return read()
        except ValueError as e:
            pya.MessageBox.warning(title, str(e), pya.MessageBox.Ok)
    return None


def ask_mesh(view):
    """A selected mesh: its parameters to edit, drawn again. Otherwise a new mesh over the selected shape."""
    mw = pya.Application.instance().main_window()
    inst = selected_mesh(view)
    if inst is not None:
        values = mesh_dialog(params_of(inst.cell), "Edit metal mesh %s" % inst.cell.name)
        if values is None:
            return None
        try:
            cell, rep = edit_mesh(view, inst, **values)
        except ValueError as e:
            pya.MessageBox.warning("Metal mesh", str(e), pya.MessageBox.Ok)
            return None
    else:
        values = mesh_dialog(dict(net="VSS", layers=parse_layers(DEFAULT_LAYERS), offset=0.0, slot_above=0.0,
                                  avoid=True))
        if values is None:
            return None
        try:
            cell, rep = mesh_over(view, **values)
        except ValueError as e:
            pya.MessageBox.warning("Metal mesh", str(e), pya.MessageBox.Ok)
            return None
    mw.message("Metal mesh %s: %s" % (cell.name, summary(rep)), 15000)
    return cell


def wall_around(view, net, top_metal=None, tap="ptap", outline=None, **params):
    """A VIA_WALL instance around the selected shape (removed), or around the selected instances' outline, or
    ``outline`` (um). Returns (instance, report)."""
    import importlib
    from klayout_tools.gen import via_wall as vw
    cv = view.active_cellview()
    if not cv.is_valid() or cv.cell is None:
        raise ValueError("open a layout first")
    layout, top = cv.layout(), cv.cell
    pdk = _pdk(view)
    if pdk not in ("sky130A", "gf180mcuD"):
        raise ValueError("the layout's technology is not sky130A or gf180mcuD")
    picked = None
    if outline is None:
        insts = pya.DBox()
        for sel in view.each_object_selected():
            if sel.cv_index != cv.index():
                continue
            if sel.is_cell_inst():
                insts += sel.inst().dbbox()
            elif picked is None and (sel.shape.is_box() or sel.shape.is_polygon()):
                picked = sel.shape
                outline = sel.shape.dbox if sel.shape.is_box() else sel.shape.dpolygon
        if outline is None and not insts.empty():
            outline = insts
        if outline is None:
            raise ValueError("select a box, polygon or instances: the wall goes round them")
    top_metal = top_metal or ("met4" if pdk == "sky130A" else "met3")
    kw = dict(top=top_metal, tap=tap, pdk=pdk, **params)
    _, rep = vw.wall(outline, layout.dbu, **{k: v for k, v in kw.items() if k != "label"})
    libraries = importlib.import_module("klayout_tools.libraries")
    libraries.register([pdk])
    pcell = dict(shape=outline, top=top_metal, tap=tap, label=net, **params)
    view.transaction("Via wall")
    try:
        if picked is not None:
            picked.delete()
            view.cancel()
        variant = layout.create_cell("VIA_WALL", libraries.name_of(pdk), pcell)
        inst = top.insert(pya.CellInstArray(variant.cell_index(), pya.Trans()))
    finally:
        view.commit()
    return inst, rep


def ask_wall(view):
    mw = pya.Application.instance().main_window()
    net = pya.InputDialog.ask_string("Via wall", "Net the wall ties to (a quiet ground)", "VSS")
    if net is None:
        return None
    try:
        inst, rep = wall_around(view, net.strip())
    except ValueError as e:
        pya.MessageBox.warning("Via wall", str(e), pya.MessageBox.Ok)
        return None
    mw.message("Via wall: %.3f um wide, %.1f um long, %s to %s; edit it with Q (openings, rows, top metal)"
               % (rep["width"], rep["length_um"], rep["levels"][0], rep["levels"][-1]), 15000)
    return inst


def install():
    mw = pya.Application.instance().main_window()
    a = pya.Action()
    a.title = "Metal mesh over selection (or edit selected mesh)..."
    a.on_triggered = lambda: ask_mesh(mw.current_view()) if mw.current_view() else None
    core_actions.register(ACTION, a)
    b = pya.Action()
    b.title = "Via wall around selection..."
    b.on_triggered = lambda: ask_wall(mw.current_view()) if mw.current_view() else None
    core_actions.register(WALL_ACTION, b)
    return a
