"""Route the poly resistors in a CC_ARRAY into separate series strings or parallel banks."""

from collections import defaultdict
import math

import klayout.db as db

from klayout_tools import pdk as pdk_rules

from .pattern import PatternError
from .placer import DUMMY_NAME


def _region(layout, cell, layer):
    index = layout.find_layer(*layer)
    return db.Region() if index is None else db.Region(cell.begin_shapes_rec(index)).merged()


def _unit_sites(layout, unit, table, snap):
    """Find the two metal1 contacts and a landing on the left rail of the substrate guard."""
    sky = table.name == "sky130A"
    poly = _region(layout, unit, table.layer("poly" if sky else "poly2"))
    body = poly & _region(layout, unit, table.layer("poly_res" if sky else "res_mk"))
    metal1 = _region(layout, unit, table.layer("met1" if sky else "metal1"))
    pads = sorted((p.bbox() for p in metal1.interacting(poly).each()), key=lambda b: b.center().y)
    if body.merged().count() != 1 or len(pads) != 2:
        raise PatternError("Resistor routing needs one straight poly resistor with two metal1 contacts.", "unit")
    bottom, top = pads
    body_box = body.bbox()
    if bottom.top >= top.bottom or not (bottom.center().y < body_box.bottom < body_box.top < top.center().y):
        raise PatternError("Resistor routing needs contacts at the top and bottom of the unit.", "unit")
    guard = _region(layout, unit, table.layer("tap" if sky else "comp"))
    guard_metal = _region(layout, unit, table.layer("li")) if sky else metal1
    # Slice the side rails through the middle of the resistor, away from its contacts.
    bb = unit.bbox()
    mid = snap(body_box.center().y)
    rails = (guard & guard_metal & db.Region(db.Box(bb.left, mid, bb.right, mid + 1))).merged()
    sites = {"P": top.center(), "N": bottom.center()}
    if rails.count() == 2 and rails.bbox().left < body_box.left:
        left = min((p.bbox() for p in rails.each()), key=lambda b: b.left)
        sites["B"] = db.Point(left.center().x, mid)
    elif not guard.is_empty():
        raise PatternError("The unit needs a contacted guard rail on each side of the resistor.", "unit_params")
    return sites


def _netlist(units, series, tie):
    """(unit, pin nets) in row-major order, with one common body net."""
    by_device = defaultdict(list)
    for unit in sorted(units, key=lambda u: (u["row"], u["col"])):
        by_device[unit["device"]].append(unit)
    pins, result = [], []
    for device, group in sorted(by_device.items()):
        if device == DUMMY_NAME:
            if tie == "DUM":
                pins.append("DUM")
            result.extend((u, tie, tie) for u in group)
            continue
        plus, minus = device + "_P", device + "_N"
        pins.extend((plus, minus))
        if series:
            chain = [plus] + ["%s_%d" % (device, i) for i in range(1, len(group))] + [minus]
            result.extend(zip(group, chain, chain[1:]))
        else:
            result.extend((u, plus, minus) for u in group)
    return pins + ["B"], result


def _stack(table, dbu):
    levels = table.stack[1:5] if table.name == "sky130A" else table.stack[:4]
    grid = round(table.grid / dbu)

    def up(value):
        return math.ceil(value / dbu / grid - 1e-9) * grid

    cuts = [(table.layer(cut), round(table.um(cut) / dbu / 2)) for _, cut, _, _ in levels[:3]]
    half = []
    for i, (metal, cut, enc_lo, _) in enumerate(levels):
        extent = max(table.um(metal + "_w"), math.sqrt(table.um(metal + "_area"))) / 2
        if i:
            _, prev_cut, _, prev_enc_hi = levels[i - 1]
            extent = max(extent, table.um(prev_cut) / 2 + table.um(prev_enc_hi))
        if i < 3:
            extent = max(extent, table.um(cut) / 2 + table.um(enc_lo))
        half.append(up(extent))
    space = [up(table.um(m + "_s_wide" if m + "_s_wide" in table.rules else m + "_s"))
             for m, *_ in levels]
    track_pitch = max(2 * half[2] + space[2],
                      2 * cuts[1][1] + up(table.um(levels[1][1] + "_s")),
                      2 * cuts[2][1] + up(table.um(levels[2][1] + "_s")))
    trunk_pitch = max(track_pitch, 2 * half[3] + space[3])
    return [m for m, *_ in levels], cuts, half, track_pitch, trunk_pitch, space[1]


def minimum_gaps(layout, unit, pdk, columns, gap_x):
    """Reserve metal escape spacing and bus channels between rows."""
    table = pdk_rules.get(pdk)
    _, _, half, pitch, _, space = _stack(table, layout.dbu)
    width = unit.dbbox().width()
    gap_x = max(gap_x, (2 * half[1] + space) * layout.dbu - width)
    if pdk == "sky130A":
        for name in ("rpm", "urpm"):
            implant = _region(layout, unit, table.layer(name))
            if implant.is_empty():
                continue
            implant_width = implant.bbox().width() * layout.dbu
            if implant_width >= table.um(name + "_w"):
                continue
            # Narrow high-value units share an implant between neighbours, including in Magic.
            if not _region(layout, unit, table.layer("tap")).is_empty():
                raise PatternError("Narrow SKY130 poly resistors need guard=0 so the row shares an implant.",
                                   "unit_params")
            if columns < 2 or width + gap_x - implant_width >= table.um(name + "_s") - 1e-9:
                raise PatternError("Use adjacent columns with a smaller gap x, or add dummy columns, "
                                   "to share the narrow resistor implant.", "gap_x")
    return gap_x, (2 * columns + 2) * pitch * layout.dbu


def route(layout, cell, unit, units, pdk, series, dummy_tie):
    """Draw met2 escapes, met3 row buses and met4 trunks. Internal links have no port labels."""
    table = pdk_rules.get(pdk)
    grid = round(table.grid / layout.dbu)

    def snap(value):
        return round(value / grid) * grid

    sites = _unit_sites(layout, unit, table, snap)
    metals, cuts, half, track_pitch, trunk_pitch, escape_space = _stack(table, layout.dbu)
    if "B" in sites and abs(snap(sites["B"].x) - snap(sites["P"].x)) < 2 * half[1] + escape_space:
        raise PatternError("The resistor guard is too close to the upper contact for met2 routing.", "unit_params")
    pin_names, wiring = _netlist(units, series, "DUM" if dummy_tie == "DUM" else "B")
    layers = [layout.layer(*table.layer(m)) for m in metals]
    cut_layers = [layout.layer(*layer) for layer, _ in cuts]
    bb = unit.bbox()
    row_buses = defaultdict(lambda: defaultdict(list))
    left = min(u["origin"].to_itype(layout.dbu).x + bb.left for u in units)
    body_cut = layout.layer(*table.layer("mcon")) if pdk == "sky130A" else None
    if "B" not in sites:
        from klayout_tools.gen import guard_ring

        # The ring's implant, grown sdm_enc past its tap, stays an implant space from the units' implant. On
        # gf180mcuD the tap is also diffusion near a high-value resistor (HRES.6, and Magic's 0.7 um round the
        # whole resistor poly).
        if pdk == "sky130A":
            clearance = table.um("psdm_s") + table.um("sdm_enc")
        else:
            clearance = max(table.um("comp_s"), table.um("pplus_s") + table.um("sdm_enc"),
                            table.um("hres_comp_s"), table.um("hres_diff_s"))
        ring = guard_ring.draw(layout, cell, cell.dbbox(), kind="ptap", label="", clearance=clearance,
                               pdk=pdk, met1=True)["met1"]
        ring_metal = ring.bbox()
        slice_y = snap(ring_metal.center().y)
        rails = ring & db.Region(db.Box(ring_metal.left, slice_y, ring_metal.right, slice_y + 1))
        rail = min((shape.bbox() for shape in rails.each()), key=lambda box: box.left)
        x = snap(rail.center().x)
        left = x - half[1]
        body_landing = (x, slice_y)
    else:
        body_landing = None

    def square(layer, x, y, radius):
        cell.shapes(layer).insert(db.Box(x - radius, y - radius, x + radius, y + radius))

    for u, p, n in wiring:
        o = u["origin"].to_itype(layout.dbu)
        nets = {"P": p, "N": n, "B": "B"}
        for terminal, pt in sites.items():
            net = nets[terminal]
            side = -1 if terminal == "N" else 1
            x, y = snap(o.x + pt.x), snap(o.y + pt.y)
            if terminal == "B" and body_cut is not None:
                square(body_cut, x, y, round(table.um("mcon") / layout.dbu / 2))
            square(layers[0], x, y, half[0])
            square(cut_layers[0], x, y, cuts[0][1])
            edge = snap(o.y + (bb.top if side == 1 else bb.bottom))
            row_buses[edge, side][net].append((x, y))

    if body_landing:
        x, y = body_landing
        square(layers[0], x, y, half[0])
        square(cut_layers[0], x, y, cuts[0][1])
        # The body escape stays left of the signal escapes. Its bus goes below the lowest row.
        lower_edge = min(edge for edge, side in row_buses if side == -1)
        edge = lower_edge - len(row_buses[lower_edge, -1]) * track_pitch
        row_buses[edge, -1]["B"].append((x, y))

    tracks = defaultdict(list)
    order = list(dict.fromkeys(pin_names + [net for _, p, n in wiring for net in (p, n)]))
    trunks = {net: snap(left) - (i + 1) * trunk_pitch for i, net in enumerate(order)}
    for (edge, side), nets in sorted(row_buses.items()):
        for i, (net, sites_on_bus) in enumerate(sorted(nets.items()), start=1):
            bus = edge + side * i * track_pitch
            trunk = trunks[net]
            tracks[net].append(bus)
            for x, y in sites_on_bus:
                h = half[1]
                cell.shapes(layers[1]).insert(db.Box(x - h, min(y, bus) - h, x + h, max(y, bus) + h))
                square(cut_layers[1], x, bus, cuts[1][1])
            h = half[2]
            cell.shapes(layers[2]).insert(db.Box(trunk - h, bus - h, max(x for x, _ in sites_on_bus) + h, bus + h))
            square(cut_layers[2], trunk, bus, cuts[2][1])

    label = layout.layer(*table.label[metals[-1]])
    pin = layout.layer(*table.pin[metals[-1]])
    for net, buses in tracks.items():
        x, y, h = trunks[net], min(buses), half[3]
        cell.shapes(layers[3]).insert(db.Box(x - h, y - h, x + h, max(buses) + h))
        if net in pin_names:
            square(pin, x, y, h)
            cell.shapes(label).insert(db.Text(net, db.Trans(x, y)))
    return {"nets": pin_names, "netlist": [(u["device"], p, n, "B") for u, p, n in wiring]}
