"""Generators in the GUI (roadmap GEN): "Place cell...", "Metal mesh over selection..." and "Via wall around
selection..." (More tools > Generators).

Place cell: pick one of the PDK library's generator cells (CC_ARRAY, RES_STRING, GUARD_RING, VIA_STACK, METAL_MESH,
VIA_WALL, DECAP, PWR_FINGER, HW_FET); KLayout's Instance tool is armed with it at its default parameters, so the next click
places it and **Q** edits it.

Via wall: around the selected box or polygon (removed; else the selected instances' outline), a VIA_WALL
PCell from the PDK's library (so it can be edited later: openings, rows, top metal), on a p-tap ring, tied to the
net asked for. One undo step.

Metal mesh: select a box or polygon in the current cell (on any layer: it is the outline, and is removed); one
form asks for the net, mesh pattern (such as ``met1 plane``), the
offset, the slot width and whether to keep away from what is already there. The mesh is drawn as a cell of its
own (``MESH_<net>``, placed once) by ``gen.metal_mesh``: each layer's metal keeps its spacing from the
shapes the cell already has on it, and pads between non-neighbouring layers keep theirs. The cell keeps its
parameters (meta info ``kt_metal_mesh``, saved in the GDS): with the mesh selected, the same action opens the form filled in and
draws it again over the same outline (``edit_mesh``). One undo step each. The status bar gives the report.
"""

import pya

from klayout_tools.core import actions as core_actions
from klayout_tools.core import limits

ACTION = "gen.metal_mesh"
WALL_ACTION = "gen.via_wall"
PLACE_ACTION = "gen.place_cell"
DEFAULT_LAYERS = "met1 plane"


def parse_layers(text):
    """Read automatic plane, fixed plane, or strip layer specifications."""
    out = []
    for piece in [p for p in text.split(",") if p.strip()]:
        f = piece.split()
        if len(f) == 2 and f[1] == "plane":
            out.append((f[0], "plane", 0.0, 0.0))
        elif len(f) == 4:
            out.append((f[0], f[1], float(f[2]), float(f[3])))
        else:
            raise ValueError("%r: use met1 plane or give a pattern, width, and pitch" % piece.strip())
    if not out:
        raise ValueError("give at least one layer, as met1 plane")
    return out


def _pdk(view):
    from klayout_tools.core import pdk as core_pdk
    cv = view.active_cellview()
    return core_pdk.name(cv.technology) if cv.is_valid() else None


PROP = "kt_metal_mesh"      # the MESH_ cell's meta info (saved in the GDS): what it was drawn with


def _outline_json(outline):
    poly = pya.DPolygon(outline) if isinstance(outline, pya.DBox) else outline
    return dict(hull=[[p.x, p.y] for p in poly.each_point_hull()],
                holes=[[[p.x, p.y] for p in poly.each_point_hole(i)] for i in range(poly.holes())])


def params_of(cell):
    """The parameters a MESH_ cell was drawn with ({net, layers, offset, slot_above, avoid, outline}), or None."""
    import json
    raw = cell.meta_info_value(PROP) if cell is not None else None
    if not raw:
        return None
    p = json.loads(raw)
    p["layers"] = [tuple(l) for l in p["layers"]]
    saved = p["outline"]
    hull = saved["hull"] if isinstance(saved, dict) else saved
    p["outline"] = pya.DPolygon([pya.DPoint(x, y) for x, y in hull])
    for hole in saved["holes"] if isinstance(saved, dict) else ():
        p["outline"].insert_hole([pya.DPoint(x, y) for x, y in hole])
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


def _within_limits(layout, pdk, metals):
    """ValueError when one of the generators' ``metals`` is above the layout's highest metal (``core.limits``)."""
    from klayout_tools import pdk as pdk_rules
    for metal in metals:
        why = limits.metal_reason(layout, pdk_rules.get(pdk), pdk_rules.GENERIC_LAYERS[pdk].get(metal, metal))
        if why:
            raise ValueError(why)


def _mesh_geometry(top, p, pdk, picked=None):
    """Calculate the mesh before opening an undo transaction."""
    from klayout_tools.gen import metal_mesh as mm
    layout = top.layout()
    _within_limits(layout, pdk, [l[0] for l in p["layers"]])
    keep = ()
    if p["avoid"]:
        skip = [c.cell_index() for c in layout.each_cell() if c.name.startswith("MESH_")]
        keep = mm.existing(layout, top, p["outline"], p["layers"], pdk, skip=skip, ignore=picked)
    protected = None
    if p["layers"] and p["layers"][0][1] == "plane":
        protected = mm.plane_connections(layout, top, p["outline"], p["layers"][0][0], pdk)
    return mm.mesh(p["outline"], layers=p["layers"], keepouts=keep, offset=p["offset"],
                   slot_above=p["slot_above"], label=p["net"], dbu=layout.dbu, pdk=pdk, protected=protected)


def _install_mesh(cell, regs, p, pdk):
    """Replace the mesh shapes and save their parameters in the same transaction."""
    import json
    from klayout_tools.gen import metal_mesh as mm
    value = json.dumps(dict(p, layers=[list(l) for l in p["layers"]], outline=_outline_json(p["outline"])))
    cell.clear_shapes()
    mm.insert(cell.layout(), cell, regs, p["net"], p["layers"], pdk)
    cell.add_meta_info(pya.LayoutMetaInfo(PROP, value, "klayout-tools metal mesh parameters", True))


def _picked_shape(view):
    cv = view.active_cellview()
    if not cv.is_valid():
        return None
    for sel in view.each_object_selected():
        if sel.is_cell_inst() or sel.cv_index != cv.index() or sel.top != cv.cell_index or sel.path_length() != 0:
            continue
        shape = sel.shape
        if shape.is_box() or shape.is_polygon():
            return shape
    return None


def _mesh_defaults(view):
    from klayout_tools import pdk as pdk_rules

    shape = _picked_shape(view)
    pdk = _pdk(view)
    if shape is not None and pdk in ("sky130A", "gf180mcuD"):
        table = pdk_rules.get(pdk)
        names = pdk_rules.GENERIC_LAYERS[pdk]
        layer = view.active_cellview().layout().get_info(shape.layer)
        metals = {m for m, *_ in table.stack}
        for generic, name in names.items():
            if name in metals and table.layer(name) == (layer.layer, layer.datatype):
                return dict(net="", layers=[(generic, "plane", 0.0, 0.0)], offset=0.0,
                            slot_above=0.0, avoid=False)
    return dict(net="VSS", layers=parse_layers(DEFAULT_LAYERS), offset=0.0, slot_above=0.0, avoid=True)


def mesh_over(view, net, layers, slot_above=0.0, avoid=True, outline=None, offset=0.0, *, picked=None):
    """Draw the mesh over an outline or a shape in the current cell.

    ``picked`` preserves the shape chosen before the dialog opens. Returns (cell, report).
    """
    from klayout_tools.core.busy import working
    cv = view.active_cellview()
    if not cv.is_valid() or cv.cell is None:
        raise ValueError("open a layout first")
    layout, top = cv.layout(), cv.cell
    pdk = _pdk(view)
    if pdk not in ("sky130A", "gf180mcuD"):
        raise ValueError("the layout's technology is not sky130A or gf180mcuD")
    if outline is None and picked is None:
        picked = _picked_shape(view)
        if picked is None:
            raise ValueError("select a box or polygon in this cell: the mesh's outline")
    if picked is not None:
        if not picked.is_valid() or picked.cell != top:
            raise ValueError("the selected outline is no longer in the current cell")
        outline = picked.dbox if picked.is_box() else picked.dpolygon
    p = dict(net=net, layers=list(layers), offset=offset, slot_above=slot_above, avoid=bool(avoid),
             outline=pya.DPolygon(outline) if isinstance(outline, pya.DBox) else outline)
    # working() paints its popup by dispatching Qt events. KLayout can refresh
    # its cell tree during that call, so the undo transaction must stay inside it.
    with working("Drawing the metal mesh"):
        regs, rep = _mesh_geometry(top, p, pdk, picked=picked)
        view.transaction("Metal mesh")
        try:
            name = layout.unique_cell_name("MESH_%s" % (net or "mesh"))
            cell = layout.create_cell(name)
            try:
                _install_mesh(cell, regs, p, pdk)
                top.insert(pya.CellInstArray(cell.cell_index(), pya.Trans()))
            except Exception:
                layout.delete_cell(cell.cell_index())
                raise
            if picked is not None:
                picked.delete()
        finally:
            view.commit()
        if picked is not None:
            view.cancel()
    return cell, rep


def edit_mesh(view, inst, **changes):
    """Draw the mesh of instance ``inst`` again with ``changes`` (net, layers, offset, slot_above, avoid) over its
    stored outline: one undo step. Returns (cell, report)."""
    from klayout_tools.core.busy import working
    cv = view.active_cellview()
    p = params_of(inst.cell)
    if p is None:
        raise ValueError("%s is not a metal mesh drawn by klayout-tools" % inst.cell.name)
    unknown = set(changes) - {"net", "layers", "offset", "slot_above", "avoid"}
    if unknown:
        raise ValueError("unknown mesh parameters: %s" % ", ".join(sorted(unknown)))
    p.update(changes)
    p["layers"] = list(p["layers"])
    pdk = _pdk(view)
    with working("Drawing the metal mesh"):
        regs, rep = _mesh_geometry(cv.cell, p, pdk)
        view.transaction("Edit metal mesh")
        try:
            _install_mesh(inst.cell, regs, p, pdk)
        finally:
            view.commit()
    return inst.cell, rep


def summary(rep):
    text = "; ".join("%s %d pieces, %.0f%%" % (m, r["pieces"], 100 * r["density"]) for m, r in rep["layers"].items())
    if rep["cuts"]:
        text += "; vias: " + ", ".join("%s %d" % kv for kv in rep["cuts"].items())
    if rep["dropped"]:
        text += "; dropped (would float): " + ", ".join("%s %d" % kv for kv in rep["dropped"].items())
    if not rep["density_ok"]:
        text += "; outline density above the PDK maximum"
    return text


def mesh_dialog(p, title="Metal mesh", exec_dialog=True):
    """A form for the mesh parameters ``p`` (net, layers, offset, slot_above, avoid). Returns the new values, or
    None when cancelled. ``exec_dialog`` False returns (dialog, read) for tests."""
    mw = pya.Application.instance().main_window()
    dlg = pya.QDialog(mw)
    dlg.windowTitle = title
    form = pya.QFormLayout(dlg)
    net = pya.QLineEdit(p["net"], dlg)
    layer_text = [f"{m} plane" if d == "plane" and w == pitch == 0 else f"{m} {d} {w:g} {pitch:g}"
                  for m, d, w, pitch in p["layers"]]
    layers = pya.QLineEdit(", ".join(layer_text), dlg)
    layers.toolTip = ("Use met1 plane for automatic slotting, or met1 plane 0.4 1.2 for a fixed web and pitch. "
                      "Strips: met1 h 1 4, met2 v 1 4.")
    offset = pya.QDoubleSpinBox(dlg)
    offset.setRange(0, 1000)
    offset.decimals = 3
    offset.value = p["offset"]
    offset.toolTip = "the strips' start from the outline's lower left corner (um)"
    slot = pya.QDoubleSpinBox(dlg)
    slot.setRange(0, 1000)
    slot.decimals = 3
    slot.value = p["slot_above"]
    slot.toolTip = "split wide strips into parallel rails (0: disabled). Applies to strip patterns."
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
        b.clicked = lambda *_, action=slot_: action()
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
        picked = _picked_shape(view)
        if picked is None:
            pya.MessageBox.warning("Metal mesh", "Select a box or polygon in the current cell.", pya.MessageBox.Ok)
            return None
        values = mesh_dialog(_mesh_defaults(view))
        if values is None:
            return None
        try:
            cell, rep = mesh_over(view, picked=picked, **values)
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
    if top_metal is None:                # the usual top, or the layout's highest metal when that is lower
        from klayout_tools import pdk as pdk_rules
        names = pdk_rules.GENERIC_LAYERS[pdk]
        usual = ("met1", "met2", "met3", "met4") if pdk == "sky130A" else ("met1", "met2", "met3")
        top_metal = next((m for m in reversed(usual)
                          if limits.metal_reason(layout, pdk_rules.get(pdk), names[m]) is None), "met1")
    _within_limits(layout, pdk, [top_metal])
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


def placeable(view):
    """["<library>: <cell>"] of the generator cells for the view's PDK (its link's, else its technology's), or of
    every klayout-tools library when the PDK is not known. Cells the layout's limits forbid (``core.limits``) are left
    out."""
    from klayout_tools import libraries
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import pdk as core_pdk
    cv = view.active_cellview() if view is not None else None
    pdk = None
    if cv is not None and cv.is_valid():
        from klayout_tools.schematic import ui as sdl_ui
        sdl = sdl_ui._instance
        link = sdl.session.link(cv.layout(), cv.filename() or None, cv.cell) if sdl and cv.cell else None
        pdk = (link or {}).get("pdk") or core_pdk.name(cv.technology)
    names = [libraries.NAMES[pdk]] if pdk in libraries.NAMES else sorted(libraries.NAMES.values())
    table = pdk_rules.get(pdk) if pdk in pdk_rules.NAMES else None
    out = []
    for lib_name in names:
        lib = pya.Library.library_by_name(lib_name)
        if lib is not None:
            out += ["%s: %s" % (lib_name, cell) for cell in sorted(lib.layout().pcell_names())
                    if table is None or limits.device_reason(cv.layout(), table, cell) is None]
    return out


def place_cell(view, choice=None):
    """Pick a generator cell and arm KLayout's Instance tool with it (its default parameters): the next click
    places it, and **Q** on the placed cell edits it. Returns (library, cell), or None."""
    mw = pya.Application.instance().main_window()
    if view is None or view.active_cellview() is None or view.active_cellview().cell is None:
        mw.message("Place cell: open a layout cell first", 5000)
        return None
    items = placeable(view)
    if not items:
        mw.message("Place cell: no klayout-tools library is registered for this layout's PDK", 8000)
        return None
    if choice is None:
        choice = pya.InputDialog.ask_item("Place cell", "Generator cell (click in the layout to place it; Q edits "
                                                        "it afterwards):", items, 0)
        if choice is None:
            return None
    lib_name, cell = [p.strip() for p in choice.split(":", 1)]
    mw.set_config("edit-inst-lib-name", lib_name)
    mw.set_config("edit-inst-cell-name", cell)
    mw.set_config("edit-inst-pcell-parameters", "")
    view.switch_mode("instance")
    mw.message("Place cell: click to place %s (%s); Esc to stop" % (cell, lib_name), 10000)
    return lib_name, cell


def install():
    mw = pya.Application.instance().main_window()
    a = pya.Action()
    a.title = "Metal mesh over selection (or edit selected mesh)..."
    a.on_triggered = lambda: ask_mesh(mw.current_view()) if mw.current_view() else mw.message("Metal mesh: open a layout first", 5000)
    core_actions.register(ACTION, a)
    b = pya.Action()
    b.title = "Via wall around selection..."
    b.on_triggered = lambda: ask_wall(mw.current_view()) if mw.current_view() else mw.message("Via wall: open a layout first", 5000)
    core_actions.register(WALL_ACTION, b)
    c = pya.Action()
    c.title = "Place cell (CC_ARRAY, RES_STRING, GUARD_RING, VIA_STACK...)..."
    c.on_triggered = lambda: place_cell(mw.current_view())
    core_actions.register(PLACE_ACTION, c)
    return a
