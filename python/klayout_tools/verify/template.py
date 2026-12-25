"""Check a cell against its template (roadmap TPO-3, ``schematic.template``).

    t = template.load("cell.yaml")                            # schematic.template
    found = check(layout, cell, t)                            # [(rule, DPolygon or DBox)], [] when it fits
    write_rdb(found, cell.name, "template.lyrdb")

    python3 -m klayout_tools.verify.template cell.yaml cell.gds [--top CELL] [--rdb template.lyrdb]     # exits 1

What is checked: the cell's name and outline; nothing drawn outside the outline (the tools' overlays apart); the
template's limits, whatever the layout's own are set to; every pin and power pad there, with its metal, pin shape and
label, connected to a device and to no other pin; the pads of one supply joined; nothing above a power pad, where the
chip's straps land; and with ``matched_arrays: true`` every matched group of the constraint file in one CC_ARRAY.
DRC and LVS are not part of it.
"""

import argparse
import os
import sys

import klayout.db as db
from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits, overlays
from klayout_tools.schematic import check as connectivity
from klayout_tools.schematic import constraints, importer, template
from klayout_tools.verify import limits as verify_limits

CLUSTER = 1.0          # um: shapes outside the limits closer than this are one finding


def _region(layout, cell, ld):
    li = layout.find_layer(*ld)
    return db.Region(cell.begin_shapes_rec(li)).merged() if li is not None else db.Region()


def _outline(layout, cell, t, table, out):
    want = db.DBox(0, 0, *t.size)
    li = layout.find_layer(*table.outline)          # the cell's own: Magic's devices have a boundary each
    drawn = db.Region(cell.shapes(li)).merged() if li is not None else db.Region()
    if (drawn ^ db.Region(want.to_itype(layout.dbu))).is_empty():
        return
    if drawn.is_empty():
        out.append(("template: no outline on %d/%d" % table.outline, want))
    else:
        out.append(("template: the outline is not %g x %g um from (0, 0)" % t.size, drawn.bbox().to_dtype(layout.dbu)))


def _outside(layout, cell, t, table, out):
    """One finding per instance that reaches over the outline, and per top-level shape beyond it."""
    inside = db.Region(db.DBox(0, 0, *t.size).to_itype(layout.dbu))
    layers = []
    for li in layout.layer_indexes():
        info = layout.get_info(li)
        if (info.layer, info.datatype) != tuple(table.outline) and not overlays.is_overlay(info.layer, info.datatype):
            layers.append((table.layer_name((info.layer, info.datatype)) or info.to_s(), li))
    for name, li in layers:
        found = (db.Region(cell.shapes(li)) - inside).merged()
        out += [("template: %s outside the outline" % name, p.to_dtype(layout.dbu)) for p in found.each()]
    for inst in cell.each_inst():
        for trans in inst.cell_inst.each_cplx_trans():
            reach = db.Box()
            for _, li in layers:
                it = db.RecursiveShapeIterator(layout, inst.cell, li)
                reach += (db.Region(it, trans) - inside).bbox()
            if not reach.empty():
                name = importer.instance_name(inst) or limits.device_name(inst.cell.basic_name())
                out.append(("template: %s outside the outline" % name, reach.to_dtype(layout.dbu)))


def _limits(layout, cell, t, table, out):
    if not t.limits:
        return
    if limits.get(layout) != t.limits:              # on a copy: the layout keeps its own
        copy = db.Layout()
        copy.assign(layout)
        limits.put(copy, t.limits)
        layout, cell = copy, copy.cell(cell.cell_index())
    rules = {}
    for rule, shape in verify_limits.check(layout, cell, table):
        rules.setdefault(rule, db.Region()).insert(shape.to_itype(layout.dbu))
    half = round(CLUSTER / 2 / layout.dbu)
    for rule, shapes in rules.items():              # one finding for an array of cuts, not one for each
        out += [(rule, (shapes & db.Region(p)).bbox().to_dtype(layout.dbu)) for p in shapes.sized(half).merged().each()]


def _drawn(layout, cell, s, table, out):
    """Whether pin or pad ``s`` has all its metal; findings for the metal, the pin shape and the label."""
    box = db.DBox(*s.box)
    want = db.Region(box.to_itype(layout.dbu))
    metal = (want - _region(layout, cell, table.layer(s.layer))).is_empty()
    if not metal:
        out.append(("template: %s: no %s over its whole box" % (s.name, s.layer), box))
    pin, label = table.pin[s.layer], table.label[s.layer]
    if pin != label and not (want - _region(layout, cell, pin)).is_empty():
        out.append(("template: %s: no %s pin shape over its whole box" % (s.name, s.layer), box))
    texts = {term.name for term in connectivity.port_terminals(layout, cell, {s.name}, table)
             if term.layer == s.layer and box.contains(term.at)}
    if not texts:
        out.append(("template: %s: no label %s on its %s" % (s.name, s.name, s.layer), box))
    return metal


def _above(layout, cell, s, table, out):
    """Metal, cuts and MIM capacitors over a power pad."""
    names = limits.metals(table)
    layers = [layer for layer, (metal, *_) in table.mim_keepout.items() if metal == s.layer]
    for metal, cut, *_ in table.stack[names.index(s.layer):]:
        layers += [metal] if metal != s.layer else []
        layers += [cut] if cut else []
    pad = db.Region(db.DBox(*s.box).to_itype(layout.dbu))
    for name in layers:
        found = _region(layout, cell, table.layer(name)) & pad
        if not found.is_empty():
            out.append(("template: %s: %s over the power pad" % (s.name, name), found.bbox().to_dtype(layout.dbu)))


def _connections(layout, cell, t, shapes, table, out):
    """The nets of ``shapes`` (those with their metal): each on a device, one net per name, one name per net."""
    l2n, regions = connectivity.extract(layout, cell, table)
    metals = limits.metals(table)
    device = [n for n in regions if n not in metals and n in set(table.conductors) | {"sd"}]
    mims = db.Region()
    for layer in table.mim_keepout:
        mims += _region(layout, cell, table.layer(layer))
    nets, names = {}, {}
    for s in shapes:
        box = db.DBox(*s.box)
        net = l2n.probe_net(regions[s.layer], box.center())
        if net is None:
            continue
        key = net.cluster_id
        first = nets.setdefault(s.name, key)
        if first != key:
            out.append(("template: %s: its power pads are not connected to each other" % s.name, box))
        for other in names.setdefault(key, []):
            if other != s.name:
                out.append(("template: %s is connected to %s" % (s.name, other), box))
        if s.name not in names[key]:
            names[key].append(s.name)
        if s.role == "unused" or any(not l2n.shapes_of_net(net, regions[n], True).is_empty() for n in device):
            continue
        if not mims.is_empty() and any(not l2n.shapes_of_net(net, regions[n], True).interacting(mims).is_empty()
                                       for n in metals if n in regions):
            continue
        out.append(("template: %s is not connected to a device" % s.name, box))


def _matched(cell, sidecar, layout_path, out):
    """Matched groups of the constraint file that are not in one array."""
    path = constraints.for_layout(sidecar, layout_path) if sidecar else None
    if path is None:
        out.append(("template: matched_arrays needs a linked schematic with a constraint file", cell.dbbox()))
        return
    try:
        cons = constraints.load(path)
    except constraints.ConstraintError as e:
        out += [("template: constraint file: %s" % p, cell.dbbox()) for p in e.problems]
        return
    placed = importer.instances_by_name(cell)
    arrays = [{d.upper() for d in spec["devices"].values()} for name, spec in sidecar["instances"].items()
              if spec.get("kind") == "array" and name in placed]
    for group in cons.match:
        devices = {d.upper() for d in group["devices"]}
        if any(devices <= a for a in arrays):
            continue
        box = db.DBox()
        for name, inst in placed.items():
            if name.split("#")[0].upper() in devices:
                box += inst.dbbox()
        out.append(("template: %s matched but not in one CC_ARRAY" % ", ".join(group["devices"]),
                    cell.dbbox() if box.empty() else box))


def check(layout, cell, t, sidecar=None, layout_path=None):
    """[(rule, DPolygon or DBox)] of what in ``cell`` does not fit the template ``t``. ``sidecar``: the cell's link to
    its schematic, needed only with ``t.matched_arrays``; ``layout_path``: where the link's paths start from."""
    table = pdk_rules.get(t.pdk)
    out = []
    if cell.name != t.name:
        out.append(("template: the cell is %s, not %s" % (cell.name, t.name), cell.dbbox()))
    _outline(layout, cell, t, table, out)
    _outside(layout, cell, t, table, out)
    _limits(layout, cell, t, table, out)
    there = [s for s in t.shapes if _drawn(layout, cell, s, table, out)]
    for s in t.power:
        _above(layout, cell, s, table, out)
    _connections(layout, cell, t, there, table, out)
    if t.matched_arrays:
        _matched(cell, sidecar, layout_path, out)
    return out


def counts(found):
    """{rule: count}, as the DRC runs report theirs."""
    out = {}
    for rule, _ in found:
        out[rule] = out.get(rule, 0) + 1
    return out


def check_file(path, gds, top=None, link=None):
    """(Template, cell name, findings) of a template file and a layout file. ``link``: the layout whose
    sidecar links the cell to its schematic, when ``gds`` is a copy of it."""
    t = template.load(path)
    layout = db.Layout()
    layout.read(gds)
    cell = layout.cell(top or t.name) or (layout.top_cell() if not top and len(layout.top_cells()) == 1 else None)
    if cell is None:
        raise ValueError("no cell %s in %s" % (top or t.name, gds))
    sidecar = None
    if t.matched_arrays:
        try:
            sidecar = importer.read_sidecar((link or gds) + ".kt.json", cell.name)
        except (OSError, KeyError, ValueError):
            pass                                     # _matched says that it needs one
    return t, cell.name, check(layout, cell, t, sidecar, link or gds)


def write_rdb(found, top, path):
    """The findings as a KLayout report database."""
    import klayout.rdb as rdb
    report = rdb.ReportDatabase("Template")
    report.description = "Template"                  # how the marker browser lists it
    cell = report.create_cell(top)
    categories = {}
    for rule, shape in found:
        name = rule.replace("template: ", "", 1).replace(".", "_")          # a dot would start a sub-category
        if name not in categories:
            categories[name] = report.create_category(name)
        report.create_item(cell.rdb_id(), categories[name].rdb_id()).add_value(shape)
    report.save(path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.verify.template",
                                 description="Check a layout against a cell template")
    ap.add_argument("template")
    ap.add_argument("gds")
    ap.add_argument("--top", help="the cell to check (default: the template's name, else the only top cell)")
    ap.add_argument("--rdb", help="write the findings for KLayout's marker browser")
    a = ap.parse_args(argv)
    try:
        t, top, found = check_file(a.template, a.gds, a.top)
    except (template.TemplateError, OSError, RuntimeError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    if a.rdb:
        write_rdb(found, top, a.rdb)
    for rule, shape in found:
        print("%s at %s" % (rule, shape if isinstance(shape, db.DBox) else shape.bbox()))
    print("%s: %s" % (os.path.basename(a.gds), "%d findings" % len(found) if found else "fits " + t.name))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
