"""CC_ARRAY routing for MIM capacitor units (roadmap MAT-3).

    info = route(layout, top, unit, units, rules, dummy_tie="S")

A MIM unit (Magic's ``cap_mim_m3_1``) has its bottom plate on met3 (terminal C2, also brought up to a met4 strip
at one edge) and its top plate on capm, contacted up to met4 (terminal C1). The router:

* **Common bottom plate.** One met3 sheet under the whole array joins every unit's bottom plate: pin ``BOT``.
* **Top-plate trunks.** Left of each column, in the channel between it and the previous one, one vertical met5
  trunk per device that has units in the column; each of that device's top plates reaches it on a met4 tab,
  with via4 cuts on the tab (not on the plate itself: Magic refuses via4 stacked on the unit's via3 across
  cells). The trunks are 3.2 um apart (sky130A met5), so the column pitch grows with the devices
  (``min_pitch``).
* **Buses.** Above the array, one horizontal met4 bus per device (pin and label at its left end) joins that
  device's trunks: each trunk climbs on met5, over the other buses, to a via4 on its own.
* **Dummies.** ``dummy_tie`` "S": each dummy's top plate is joined to its own bottom-plate strip on met4,
  inside the unit: a shorted capacitor, needing no trunk. "DUM": routed like a device, pin ``DUM``.

The report (``info["parasitics"]``) gives, per net, its trunk and bus area and the area where its met5 trunks
cross another net's met4 (top plates and tabs: the coupling that matters in a capacitor DAC), in um2, for a
parasitic estimate or to compare patterns; ``kpex`` measures the real numbers. The trunks stay off the top plates
and their order is mirrored on alternate columns, so in a balanced pattern the devices' crossings come out
alike.
"""

import collections

import klayout.db as db

from .pattern import PatternError
from .placer import DUMMY_NAME as DUMMY

BOTTOM = "BOT"
SLOT_PITCH_KEY = ("met5_w", "met5_s")


def _li(layout, key):
    return layout.layer(key[0], key[1])


def _boxes(layout, cell, key):
    li = layout.find_layer(key[0], key[1])
    if li is None:
        return []
    return [p.bbox().to_dtype(layout.dbu) for p in db.Region(cell.begin_shapes_rec(li)).merged().each()]


def analyze_unit(layout, unit, C):
    """A MIM unit in its own coordinates: {"plate": DBox (top plate, met4), "strip": [DBox] (bottom plate on
    met4), "bottom": DBox (met3)}."""
    met4 = _boxes(layout, unit, C["met4"])
    met3 = _boxes(layout, unit, C["met3"])
    cap = _boxes(layout, unit, C["capm"])
    if not met4 or not met3 or not cap:
        raise PatternError("MIM routing needs a MIM capacitor unit (met3 bottom plate, capm, met4 contacts)", "unit")
    plate = max((b for b in met4 if any(b.overlaps(c) for c in cap)), key=lambda b: b.area(), default=None)
    if plate is None:
        raise PatternError("the unit's top plate has no met4 contact", "unit")
    bottom = met3[0]
    for b in met3[1:]:
        bottom += b
    return {"plate": plate, "strip": [b for b in met4 if b != plate], "bottom": bottom}


def _channel(u, C):
    """(lo, hi) of the via4 centres in the channel left of a unit, relative to its origin, for a column pitch of
    0 (add the pitch to ``lo``): right of the previous column's bottom-plate strip by the met4 spacing, and left
    of the top plate, the whole trunk off it."""
    edge = max(b.right for b in u["strip"]) if u["strip"] else u["plate"].right
    lo = edge + C["met4_s_wide"] + C["via4"] / 2 + C["via4_enc_lo"]
    # the trunk wholly off the plate: no met5 over a top plate (that would couple it to another device)
    wt = max(C["met5_w"], C["via4"] + 2 * C["via4_enc_hi"])
    hi = u["plate"].left - max(C["via4"] / 2, wt / 2) - C["plate_clear"]
    return lo, hi


def min_pitch(layout, unit, n, rules):
    """The column pitch (um) that fits ``n`` trunks in the channel left of each column."""
    C = rules["mim"]
    lo, hi = _channel(analyze_unit(layout, unit, C), C)
    return (n - 1) * (C["met5_w"] + C["met5_s"]) + lo - hi


def _slots(u, n, pitch, C):
    """x (relative to a column's origin) of ``n`` trunks in the channel left of it."""
    p5 = C["met5_w"] + C["met5_s"]
    lo, hi = _channel(u, C)
    lo -= pitch
    if hi - lo < (n - 1) * p5 - 1e-9:
        raise PatternError("a column with %d devices needs %d met5 trunks beside it: the column pitch must be at "
                           "least %.2f um" % (n, n, (n - 1) * p5 + (lo + pitch) - hi), "gap_x")
    g = 0.005
    return [round((hi - (n - 1 - k) * p5) / g) * g for k in range(n)]


def _via_column(shapes_via, x, y0, y1, C):
    """via4 cuts at x between y0 and y1 (their centres kept inside), at the minimum pitch; their count."""
    v, s = C["via4"], C["via4_s"]
    pitch = v + s
    n = max(1, int((y1 - y0) / pitch + 1e-9) + 1)
    start = (y0 + y1) / 2.0 - (n - 1) * pitch / 2.0
    for k in range(n):
        y = start + k * pitch
        shapes_via.insert(db.DBox(x - v / 2, y - v / 2, x + v / 2, y + v / 2))
    return n


def route(layout, top, unit, units, rules, dummy_tie="S"):
    """Draw the routing into ``top``. Returns {"nets", "netlist": [(device, top net)], "vias4", "parasitics"}."""
    if not rules or "mim" not in rules:
        raise PatternError("no MIM routing rules for this PDK yet", "route")
    if dummy_tie not in ("S", "DUM"):
        raise PatternError("dummies: S (tied to the bottom plate) or DUM", "dummy_tie")
    C = rules["mim"]
    u = analyze_unit(layout, unit, C)
    L = {k: _li(layout, C[k]) for k in ("met3", "met4", "met5", "met3_pin", "met3_label", "met4_pin",
                                        "met4_label")}
    L["via3"], L["via4"] = _li(layout, C["via3_layer"]), _li(layout, C["via4_layer"])
    dummy_net = "DUM"

    def net_of(dev):
        return dummy_net if dev == DUMMY else dev

    if dummy_tie == "S" and u["strip"]:
        # dummies shorted where they are: a met4 bridge from the top-plate contact to the unit's own bottom-plate
        # strip, so they need no trunk
        strip = min(u["strip"], key=lambda b: abs(b.center().x - u["plate"].center().x))
        p_ = u["plate"]
        x0, x1 = (p_.right - 0.1, strip.left + 0.1) if strip.left > p_.right else (strip.right - 0.1, p_.left + 0.1)
        h = min(p_.height(), strip.height())
        bridge = db.DBox(x0, p_.center().y - h / 2, x1, p_.center().y + h / 2)
        for x in units:
            if x["device"] == DUMMY:
                top.shapes(L["met4"]).insert(bridge.moved(x["origin"]))
        units_routed = [x for x in units if x["device"] != DUMMY]
    else:
        units_routed = units

    plate, ub = u["plate"], unit.dbbox()
    # 1. the common bottom plate: one met3 sheet under every unit
    xs0 = min(x["origin"].x + ub.left for x in units)
    xs1 = max(x["origin"].x + ub.right for x in units)
    ys0 = min(x["origin"].y + ub.bottom for x in units)
    ys1 = max(x["origin"].y + ub.top for x in units)
    sheet = db.DBox(xs0, ys0, xs1, ys1)

    # 2. trunk slots per column
    by_col = collections.defaultdict(list)
    for x in units_routed:
        by_col[x["col"]].append(x)
    nets_all = []
    for x in sorted(units_routed, key=lambda x: (x["row"], x["col"])):
        n = net_of(x["device"])
        if n not in nets_all:
            nets_all.append(n)
    nets_all.sort(key=lambda n: (n == dummy_net, n))
    trunks = collections.defaultdict(list)          # net -> [(x, y_low)]
    tabs = collections.defaultdict(db.Region)        # net -> its met4 tabs
    n_via4 = 0
    vias = top.shapes(L["via4"])
    cols = sorted({x["col"] for x in units})
    xs_by_col = {}
    for x in units:
        xs_by_col.setdefault(x["col"], x["origin"].x)
    pitch = (xs_by_col[cols[1]] - xs_by_col[cols[0]]) if len(cols) > 1 else unit.dbbox().width() * 2
    tab_h = plate.height()
    for col, members in sorted(by_col.items()):
        nets = [n for n in nets_all if any(net_of(m["device"]) == n for m in members)]
        xs = _slots(u, len(nets), pitch, C)
        if cols.index(col) % 2:
            xs = xs[::-1]                   # mirrored on alternate columns: each device's tabs cross as many trunks
        ox = members[0]["origin"].x
        for n, sx in zip(nets, xs):
            x = ox + sx
            lows = []
            for m in members:
                if net_of(m["device"]) != n:
                    continue
                o = m["origin"]
                # a met4 tab from the top plate out to the trunk, the via4 cuts on it, clear of the via3 field
                y0, y1 = o.y + plate.center().y - tab_h / 2, o.y + plate.center().y + tab_h / 2
                tab = db.DBox(x - C["via4"] / 2 - C["via4_enc_lo"], y0, o.x + plate.left + C["tab_overlap"], y1)
                top.shapes(L["met4"]).insert(tab)
                tabs[n].insert(tab.to_itype(layout.dbu))
                n_via4 += _via_column(vias, x, y0 + C["via4"] / 2 + C["via4_enc_lo"],
                                      y1 - C["via4"] / 2 - C["via4_enc_lo"], C)
                lows.append(y0 + C["via4_enc_lo"] - C["via4_enc_hi"])
            trunks[n].append((x, min(lows)))

    # 3. buses above the array, one per net
    order = sorted(trunks, key=lambda n: (n != dummy_net, n))
    wb = C["via4"] + 2 * C["via4_enc_lo"]
    wb = max(wb, C["met4_w"])
    gap = C["met4_s_wide"]
    y = ys1 + C["bus_margin"]
    bus_y = {}
    for n in order:
        bus_y[n] = y + wb / 2
        y += wb + gap
    wt = max(C["met5_w"], C["via4"] + 2 * C["via4_enc_hi"])
    para = {}
    plates_of = collections.defaultdict(db.Region)
    for x in units:
        plates_of[net_of(x["device"])].insert(plate.moved(x["origin"]).to_itype(layout.dbu))
    for n, r in tabs.items():
        plates_of[n] += r
    met4_pin_h = wb
    for n in order:
        xs = [t[0] for t in trunks[n]]
        by = bus_y[n]
        bus = db.DBox(min(xs) - wt / 2, by - wb / 2, max(xs) + wt / 2, by + wb / 2)
        top.shapes(L["met4"]).insert(bus)
        met5 = db.Region()
        for x, y0 in trunks[n]:
            t = db.DBox(x - wt / 2, y0, x + wt / 2, by + C["via4"] / 2 + C["via4_enc_hi"])
            top.shapes(L["met5"]).insert(t)
            met5.insert(t.to_itype(layout.dbu))
            vias.insert(db.DBox(x - C["via4"] / 2, by - C["via4"] / 2, x + C["via4"] / 2, by + C["via4"] / 2))
            n_via4 += 1
        pin = db.DBox(bus.left, bus.bottom, bus.left + met4_pin_h, bus.top)
        top.shapes(L["met4_pin"]).insert(pin)
        top.shapes(L["met4_label"]).insert(db.DText(n, db.DTrans(db.DVector(pin.center().x, pin.center().y))))
        others = db.Region()
        for m, r in plates_of.items():
            if m != n:
                others += r
        para[n] = {
            "trunks": len(trunks[n]),
            "trunk_area_um2": met5.merged().area() * layout.dbu ** 2,
            "bus_area_um2": bus.area(),
            "over_other_nets_um2": (met5.merged() & others.merged()).area() * layout.dbu ** 2,
        }
    top.shapes(L["met3"]).insert(sheet)
    pin = db.DBox(sheet.left, sheet.bottom, sheet.left + 1.0, sheet.bottom + 1.0)
    top.shapes(L["met3_pin"]).insert(pin)
    top.shapes(L["met3_label"]).insert(db.DText(BOTTOM, db.DTrans(db.DVector(pin.center().x, pin.center().y))))
    netlist = [(x["device"], BOTTOM if (x["device"] == DUMMY and dummy_tie == "S") else net_of(x["device"]))
               for x in units]
    nets = list(order) + [BOTTOM]
    return {"nets": nets, "netlist": netlist, "vias4": n_via4, "parasitics": para, "kind": "mim"}


def reference_spice(name, route_info, model, w, l):
    """A SPICE subcircuit with one capacitor per unit (netgen sums the parallel ones)."""
    lines = [".subckt %s %s" % (name, " ".join(route_info["nets"]))]
    for k, (_, net) in enumerate(route_info["netlist"]):
        lines.append("XC%d %s %s %s W=%g L=%g MF=1" % (k, net, BOTTOM, model, w, l))
    lines.append(".ends")
    return "\n".join(lines) + "\n"
