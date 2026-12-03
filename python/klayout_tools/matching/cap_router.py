"""CC_ARRAY routing for MIM capacitor units (roadmap MAT-3).

    info = route(layout, top, unit, units, rules, dummy_tie="S", common="bottom")

Two topologies. ``common="bottom"`` (matched pairs, driven common node) is described first; ``common="top"`` (a
capacitor DAC, the top plates on the comparator) after it.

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

The report (``info["parasitics"]``) gives, per net, its trunk and bus area, the area where its met5 trunks cross
another net's met4 (``over_other_nets_um2``), and the area where its wiring lies over the common net outside the
capacitors themselves (``to_common_um2``, and per unit). The trunks stay off the top plates and their order is
mirrored on alternate columns, so in a balanced pattern the devices' crossings come out alike.

**Common top plate** (``common="top"``), the usual capacitor-DAC topology (docs/design/cap-routing-prior-art.md):

* **Top plates.** Every unit's top plate reaches the one met5 trunk in the channel left of its column on a met4
  tab, as above; the trunks join on a met5 bus above the array: pin ``TOP``. One trunk per channel, so the column
  pitch does not grow with the devices.
* **Bottom plates.** Each unit keeps its own met3 bottom plate. Under the strip of the plate right of the
  capacitor (no via2 under capm: capm.8) a column of via2 cuts drops to the device's met2 trunk; each column has
  one trunk per device in it (four fit under a sky130A unit; more go beside it, on a tab of the bottom plate,
  and the column pitch grows). The trunks run down out of the array to one met3 bus per device below it (pin and
  label at its left end), clear of the capacitors (capm.11).
* Nothing of a device's net runs under the common net's met5 or tabs, except each unit's own tab over its own
  bottom plate, the same for every unit: the coupling to the common net per unit is equal for every device, so it
  adds no ratio error.
* **Dummies** are shorted (top plate bridged to their own bottom-plate strip). ``dummy_tie`` "S": on the common
  net (an even edge for the top plates, at the cost of more capacitance on it; a device trunk that passes under a
  dummy's bottom plate then couples to the common net, which the report counts); "DUM": on their own
  bottom-plate trunks and bus, pin ``DUM``.

**Top plate on the top metal.** sky130A's cap_mim_m3_2 and gf180mcuD's cap_mim_2p0fF have their top plate
contacted on the top metal (met5, metal5): no metal above for per-device top-plate trunks, so a common top plate
only, with its tabs, trunks and bus on that metal and no cuts. The layers go by role (``config`` picks the rules
for the unit's capacitor layer; ``matching.rules._mim_roles``); the names above are cap_mim_m3_1's.

``kpex`` measures the real numbers.
"""

import collections
import math

import klayout.db as db

from .pattern import PatternError
from .placer import DUMMY_NAME as DUMMY

BOTTOM = "BOT"
TOP = "TOP"
COMMON = ("bottom", "top")
SLOT_PITCH_KEY = ("met5_w", "met5_s")


def _li(layout, key):
    return layout.layer(key[0], key[1])


def _boxes(layout, cell, key):
    li = layout.find_layer(key[0], key[1])
    if li is None:
        return []
    return [p.bbox().to_dtype(layout.dbu) for p in db.Region(cell.begin_shapes_rec(li)).merged().each()]


def config(layout, unit, rules):
    """The MIM routing rules (``matching.rules``, a PDK's "mim" or "mim_m4") for the capacitor layer ``unit``
    has: sky130A's cap_mim_m3_1 (capm) or cap_mim_m3_2 (cap2m), gf180mcuD's cap_mim_2p0fF."""
    for key in ("mim", "mim_m4"):
        C = (rules or {}).get(key)
        if C and _boxes(layout, unit, C["r_cap"]):
            return C
    raise PatternError("no MIM routing rules for this unit's capacitor layer in this PDK", "unit")


def analyze_unit(layout, unit, C):
    """A MIM unit in its own coordinates (layers by role, ``matching.rules._mim_roles``): {"plate": DBox (the
    top plate's contact metal), "strip": [DBox] (the bottom plate brought up on that metal), "bottom": DBox (the
    bottom-plate metal), "capm": DBox (the capacitor), "strip_cuts_left", "strip_cuts_right": the
    extent of the cuts under the strip}."""
    met4 = _boxes(layout, unit, C["r_top"])
    met3 = _boxes(layout, unit, C["r_bot"])
    cap = _boxes(layout, unit, C["r_cap"])
    if not met4 or not met3 or not cap:
        raise PatternError("MIM routing needs a MIM capacitor unit (bottom plate, capacitor, top-plate contact)",
                           "unit")
    plate = max((b for b in met4 if any(b.overlaps(c) for c in cap)), key=lambda b: b.area(), default=None)
    if plate is None:
        raise PatternError("the unit's top plate has no contact", "unit")
    bottom = met3[0]
    for b in met3[1:]:
        bottom += b
    capm = cap[0]
    for b in cap[1:]:
        capm += b
    strip = [b for b in met4 if b != plate]
    cuts = [b for b in _boxes(layout, unit, C["r_bcut"]) if any(b.overlaps(s_) for s_ in strip)]
    return {"plate": plate, "strip": strip, "bottom": bottom, "capm": capm,
            "strip_cuts_left": min((b.left for b in cuts), default=bottom.right),
            "strip_cuts_right": max((b.right for b in cuts), default=bottom.right)}


def _channel(u, C, common="bottom", n_bottom=0):
    """(lo, hi) of the via4 centres in the channel left of a unit, relative to its origin, for a column pitch of
    0 (add the pitch to ``lo``): right of the previous column's bottom-plate strip by the met4 spacing, and left
    of the top plate, the whole trunk off it. With a common top plate the trunk also stays off the unit's bottom
    plate, which is then a device's net."""
    edge = max(b.right for b in u["strip"]) if u["strip"] else u["plate"].right
    wt = _trunk_w(C)
    if C["r_tcut"] is None:
        # trunk and tabs on the top-plate metal itself: its spacing to the strip and to the plates
        lo = edge + C["top_s"] + wt / 2
        hi = u["plate"].left - wt / 2 - C["top_s"]
    else:
        lo = edge + C["top_s"] + C["tcut"] / 2 + C["tcut_enc_lo"]
        # the trunk wholly off the plate: no met5 over a top plate (that would couple it to another device)
        hi = u["plate"].left - max(C["tcut"] / 2, wt / 2) - C["plate_clear"]
    if common == "top":
        hi = min(hi, u["bottom"].left - wt / 2 - C["plate_clear"])
        # and clear of the bottom-plate tabs out to device trunks beside the column
        lo = max(lo, _tab_right(u, C, n_bottom) + C["plate_clear"] + wt / 2)
    return lo, hi


def _tab_right(u, C, n_bottom):
    """The right edge of a unit's bottom-plate tab out to its ``n_bottom``-th trunk, or of the bottom plate when
    the trunk fits under it."""
    if n_bottom <= 0:
        return u["bottom"].right
    slots, _ = _bottom_slots(u, C, n_bottom)
    return max(u["bottom"].right, slots[n_bottom - 1] + C["dcut"] / 2 + C["dcut_enc_bot"])


def _trunk_w(C):
    if C["r_tcut"] is None:
        return C["trunk_w"]
    return max(C["trunk_w"], C["tcut"] + 2 * C["tcut_enc_hi"])


def min_pitch(layout, unit, n, rules, common="bottom", n_bottom=0):
    """The column pitch (um) that fits ``n`` trunks in the channel left of each column; with a common top plate,
    also ``n_bottom`` bottom-plate trunks per column (those that don't fit under a unit go beside it, on tabs of
    the bottom plate kept clear of the next column's capacitor and bottom plate)."""
    C = config(layout, unit, rules)
    u = analyze_unit(layout, unit, C)
    lo, hi = _channel(u, C, common, n_bottom)
    need = (n - 1) * (C["trunk_w"] + C["trunk_s"]) + lo - hi
    if common == "top":
        right = _tab_right(u, C, n_bottom)
        if right > u["bottom"].right:
            need = max(need, right + C["plate_bottom_s"] - u["bottom"].left, right + C["cap_bot_s"] - u["capm"].left)
    return need


def _slots(u, n, pitch, C, common="bottom", n_bottom=0):
    """x (relative to a column's origin) of ``n`` trunks in the channel left of it."""
    p5 = C["trunk_w"] + C["trunk_s"]
    lo, hi = _channel(u, C, common, n_bottom)
    lo -= pitch
    if hi - lo < (n - 1) * p5 - 1e-9:
        raise PatternError("a column with %d devices needs %d trunks beside it: the column pitch must be at "
                           "least %.2f um" % (n, n, (n - 1) * p5 + (lo + pitch) - hi), "gap_x")
    g = 0.005
    return [round((hi - (n - 1 - k) * p5) / g) * g for k in range(n)]


def _via_column(shapes_via, x, y0, y1, C):
    """via4 cuts at x between y0 and y1 (their centres kept inside), at the minimum pitch; their count."""
    v, s = C["tcut"], C["tcut_s"]
    pitch = v + s
    n = max(1, int((y1 - y0) / pitch + 1e-9) + 1)
    start = (y0 + y1) / 2.0 - (n - 1) * pitch / 2.0
    for k in range(n):
        y = start + k * pitch
        shapes_via.insert(db.DBox(x - v / 2, y - v / 2, x + v / 2, y + v / 2))
    return n


def _coupling(layout, dev, common, capm):
    """um2 of ``dev`` (Region) under or over ``common`` (Region), outside the capacitors ``capm`` (Region)."""
    return ((dev.merged() & common.merged()) - capm).area() * layout.dbu ** 2


def route(layout, top, unit, units, rules, dummy_tie="S", common="bottom"):
    """Draw the routing into ``top``. Returns {"nets", "netlist": [(device, top-plate net, bottom-plate net)],
    "vias4", "parasitics", "common"}."""
    if dummy_tie not in ("S", "DUM"):
        raise PatternError("dummies: S (tied to the bottom plate) or DUM", "dummy_tie")
    if common not in COMMON:
        raise PatternError("the common plate: bottom or top", "route")
    C = config(layout, unit, rules)
    if common == "top":
        return _route_top(layout, top, unit, units, C, dummy_tie)
    if C["r_tcut"] is None:
        raise PatternError("this capacitor's top plate is contacted on the top metal: no metal above it for "
                           "per-device top-plate trunks; use the common top plate", "route")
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
    sheet_r = db.Region(sheet.to_itype(layout.dbu))
    capm_r = db.Region()
    for x in units:
        capm_r.insert(u["capm"].moved(x["origin"]).to_itype(layout.dbu))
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
        own = plates_of[n] + met5 + db.Region(bus.to_itype(layout.dbu))
        n_units = sum(1 for x in units if net_of(x["device"]) == n)
        coupling = _coupling(layout, own, sheet_r, capm_r)
        para[n] = {
            "units": n_units,
            "trunks": len(trunks[n]),
            "trunk_area_um2": met5.merged().area() * layout.dbu ** 2,
            "bus_area_um2": bus.area(),
            "over_other_nets_um2": (met5.merged() & others.merged()).area() * layout.dbu ** 2,
            "to_common_um2": coupling,
            "to_common_per_unit_um2": coupling / n_units if n_units else 0.0,
        }
    top.shapes(L["met3"]).insert(sheet)
    pin = db.DBox(sheet.left, sheet.bottom, sheet.left + 1.0, sheet.bottom + 1.0)
    top.shapes(L["met3_pin"]).insert(pin)
    top.shapes(L["met3_label"]).insert(db.DText(BOTTOM, db.DTrans(db.DVector(pin.center().x, pin.center().y))))
    netlist = [(x["device"], BOTTOM if (x["device"] == DUMMY and dummy_tie == "S") else net_of(x["device"]), BOTTOM)
               for x in units]
    nets = list(order) + [BOTTOM]
    return {"nets": nets, "netlist": netlist, "vias4": n_via4, "parasitics": para, "kind": "mim",
            "common": "bottom"}


def _bottom_slots(u, C, n=0):
    """(x of the bottom-plate trunks relative to a unit's origin, trunk width): cut columns in the strip of the
    bottom plate right of the capacitor, clear of it (capm.8; gf180mcuD in Magic: none within 0.6 um, MIMTM.3) and
    not under the cuts of the bottom-plate strip, at the trunk pitch. At least ``n``: those past the bottom plate's
    edge are reached on a tab of it (``_tab_right``)."""
    v = C["dcut"]
    w = max(C["dmet_w"], v + 2 * C["dcut_enc_side"])
    p = w + C["dmet_s"]
    inner = u["bottom"].right - C["dcut_enc_bot"] - v / 2
    cut_lo, cut_hi = u["strip_cuts_left"] - v / 2, u["strip_cuts_right"] + v / 2
    g = 0.005
    out = []
    x = u["capm"].right + C["cap_dcut_s"] + v / 2
    while True:
        if cut_lo < x < cut_hi:
            x = math.ceil(round(cut_hi / g, 6)) * g
        if x > inner + 1e-9 and len(out) >= n:
            break
        out.append(round(x / g) * g)
        x += p
    return out, w


def _route_top(layout, top, unit, units, C, dummy_tie):
    """The common-top-plate topology (module docstring)."""
    u = analyze_unit(layout, unit, C)
    # layers by role: met2/via2/met3 the device trunks, their cuts and buses (the bottom-plate metal); met4 the
    # top-plate contact metal, via4/met5 the cut up to the trunk metal (sky130A cap_mim_m3_1's names)
    L = {k: _li(layout, C[r]) for k, r in (("met2", "r_dmet"), ("via2", "r_dcut"), ("met3", "r_bot"),
                                            ("met4", "r_top"), ("met5", "r_trunk"), ("met3_pin", "r_bot_pin"),
                                            ("met3_label", "r_bot_label"), ("met5_pin", "r_trunk_pin"),
                                            ("met5_label", "r_trunk_label"))}
    tcut = C["r_tcut"] is not None
    L["via4"] = _li(layout, C["r_tcut"]) if tcut else None
    dbu = layout.dbu
    plate, bottom, capm = u["plate"], u["bottom"], u["capm"]
    # dummies shorted in place: top plate bridged to the unit's own bottom-plate strip
    dummies = [x for x in units if x["device"] == DUMMY]
    if dummies:
        if not u["strip"]:
            raise PatternError("the unit has no bottom-plate strip on met4 to short its dummies to", "dummy_tie")
        strip = min(u["strip"], key=lambda b: abs(b.center().x - plate.center().x))
        x0, x1 = ((plate.right - 0.1, strip.left + 0.1) if strip.left > plate.right
                  else (strip.right - 0.1, plate.left + 0.1))
        h = min(plate.height(), strip.height())
        bridge = db.DBox(x0, plate.center().y - h / 2, x1, plate.center().y + h / 2)
        for x in dummies:
            top.shapes(L["met4"]).insert(bridge.moved(x["origin"]))

    def bottom_net(x):
        if x["device"] != DUMMY:
            return x["device"]
        return "DUM" if dummy_tie == "DUM" else None          # None: on TOP through the bridge

    on_top = [x for x in units if x["device"] != DUMMY or dummy_tie == "S"]
    cols = sorted({x["col"] for x in units})
    xs_by_col = {}
    for x in units:
        xs_by_col.setdefault(x["col"], x["origin"].x)
    pitch = (xs_by_col[cols[1]] - xs_by_col[cols[0]]) if len(cols) > 1 else unit.dbbox().width() * 2
    ub = unit.dbbox()
    ys0 = min(x["origin"].y + ub.bottom for x in units)
    ys1 = max(x["origin"].y + ub.top for x in units)
    n_via4 = 0
    vias4 = top.shapes(L["via4"]) if tcut else None
    common_r = db.Region()          # the TOP net's routing: tabs, trunks, bus
    plates_r = db.Region()
    capm_r = db.Region()
    for x in units:
        capm_r.insert(capm.moved(x["origin"]).to_itype(dbu))
        if x in on_top:
            plates_r.insert(plate.moved(x["origin"]).to_itype(dbu))
        if x["device"] == DUMMY and dummy_tie == "S":
            plates_r.insert(bottom.moved(x["origin"]).to_itype(dbu))      # shorted: its bottom plate is on TOP

    # the devices' bottom-plate trunks per column, which set how far the channel's trunk keeps from the column
    routed = [x for x in units if bottom_net(x) is not None]
    nets_all = []
    for x in sorted(routed, key=lambda x: (x["row"], x["col"])):
        if bottom_net(x) not in nets_all:
            nets_all.append(bottom_net(x))
    nets_all.sort(key=lambda n: (n == "DUM", n))
    col_nets = {col: [n for n in nets_all if any(bottom_net(m) == n and m["col"] == col for m in routed)]
                for col in cols}
    n_bottom = max((len(v_) for v_ in col_nets.values()), default=0)

    # 1. top plates: one met5 trunk in the channel left of each column, met4 tabs, a met5 bus above
    wt = _trunk_w(C)
    # on the top-plate metal, the bus clears the units' strips by its spacing
    bus_y0 = ys1 + max(C["bus_margin"], 0 if tcut else C["top_s"])
    bus_y1 = bus_y0 + wt
    trunk_x = []
    by_col = collections.defaultdict(list)
    for x in on_top:
        by_col[x["col"]].append(x)
    for col, members in sorted(by_col.items()):
        sx = _slots(u, 1, pitch, C, "top", n_bottom)[0]
        tx = members[0]["origin"].x + sx
        lows = []
        for m in members:
            o = m["origin"]
            y0, y1 = o.y + plate.center().y - plate.height() / 2, o.y + plate.center().y + plate.height() / 2
            if not tcut:
                tab = db.DBox(tx, y0, o.x + plate.left + C["tab_overlap"], y1)
                top.shapes(L["met4"]).insert(tab)
                common_r.insert(tab.to_itype(dbu))
                lows.append(y0)
                continue
            tab = db.DBox(tx - C["tcut"] / 2 - C["tcut_enc_lo"], y0, o.x + plate.left + C["tab_overlap"], y1)
            top.shapes(L["met4"]).insert(tab)
            common_r.insert(tab.to_itype(dbu))
            n_via4 += _via_column(vias4, tx, y0 + C["tcut"] / 2 + C["tcut_enc_lo"],
                                  y1 - C["tcut"] / 2 - C["tcut_enc_lo"], C)
            lows.append(y0 + C["tcut_enc_lo"] - C["tcut_enc_hi"])
        t = db.DBox(tx - wt / 2, min(lows), tx + wt / 2, bus_y1)
        top.shapes(L["met5"]).insert(t)
        common_r.insert(t.to_itype(dbu))
        trunk_x.append(tx)
    if not trunk_x:
        raise PatternError("no unit's top plate is on the common net", "devices")
    bus5 = db.DBox(min(trunk_x) - wt / 2, bus_y0, max(trunk_x) + wt / 2, bus_y1)
    top.shapes(L["met5"]).insert(bus5)
    common_r.insert(bus5.to_itype(dbu))
    pin = db.DBox(bus5.left, bus5.bottom, bus5.left + wt, bus5.top)
    top.shapes(L["met5_pin"]).insert(pin)
    top.shapes(L["met5_label"]).insert(db.DText(TOP, db.DTrans(db.DVector(pin.center().x, pin.center().y))))

    # 2. bottom plates: a met2 trunk per device and column under the plates' strip, via2 columns onto it
    slots, w2 = _bottom_slots(u, C, n_bottom)
    v = C["dcut"]
    vp = v + C["dcut_s"]
    eb = C["dcut_enc_bot"]
    hb = max(C["bot_w"], v + 2 * eb)
    # the buses below the array: clear of every capacitor (capm.11) and of every bottom plate (capm.2b)
    bus_top = min(min(x["origin"].y + capm.bottom for x in units) - C["cap_bot_s"],
                  min(x["origin"].y + bottom.bottom for x in units) - C["plate_bottom_s"])
    bus_y = {n: bus_top - hb / 2 - k * (hb + C["bot_s"]) for k, n in enumerate(nets_all)}
    trunks2 = collections.defaultdict(list)           # net -> [x]
    dev_r = collections.defaultdict(db.Region)
    vias2 = top.shapes(L["via2"])
    n_via2 = 0
    by_col = collections.defaultdict(list)
    for x in routed:
        by_col[x["col"]].append(x)
    for col, members in sorted(by_col.items()):
        nets = col_nets[col]
        ox = members[0]["origin"].x
        for n, sx in zip(nets, slots):
            x = ox + sx
            ys = []
            for m in members:
                if bottom_net(m) != n:
                    continue
                o = m["origin"]
                if sx + v / 2 + eb > bottom.right:
                    # past the plate: a tab of it out to the trunk
                    tab = db.DBox(bottom.right - C["tab_overlap"], bottom.bottom, sx + v / 2 + eb,
                                  bottom.top).moved(o)
                    top.shapes(L["met3"]).insert(tab)
                    dev_r[n].insert(tab.to_itype(dbu))
                y0 = o.y + bottom.bottom + eb + v / 2
                y1 = o.y + bottom.top - eb - v / 2
                k = max(1, int((y1 - y0) / vp + 1e-9) + 1)
                start = (y0 + y1) / 2 - (k - 1) * vp / 2
                for i in range(k):
                    y = start + i * vp
                    vias2.insert(db.DBox(x - v / 2, y - v / 2, x + v / 2, y + v / 2))
                n_via2 += k
                ys.append(start + (k - 1) * vp + v / 2 + eb)
            t = db.DBox(x - w2 / 2, bus_y[n] - v / 2 - eb, x + w2 / 2, max(ys))
            top.shapes(L["met2"]).insert(t)
            dev_r[n].insert(t.to_itype(dbu))
            vias2.insert(db.DBox(x - v / 2, bus_y[n] - v / 2, x + v / 2, bus_y[n] + v / 2))
            n_via2 += 1
            trunks2[n].append(x)
    para = {}
    common_all = common_r + plates_r
    for n in nets_all:
        xs = trunks2[n]
        end = max(w2 / 2, v / 2 + eb)
        # the pin end left of the first trunk, long enough for the metal's minimum area
        x0 = min(min(xs) - end - hb, math.floor((max(xs) + end - C["bot_area"] / hb) / 0.005 - 1e-6) * 0.005)
        bus = db.DBox(x0, bus_y[n] - hb / 2, max(xs) + end, bus_y[n] + hb / 2)
        top.shapes(L["met3"]).insert(bus)
        dev_r[n].insert(bus.to_itype(dbu))
        pin = db.DBox(bus.left, bus.bottom, bus.left + hb, bus.top)
        top.shapes(L["met3_pin"]).insert(pin)
        top.shapes(L["met3_label"]).insert(db.DText(n, db.DTrans(db.DVector(pin.center().x, pin.center().y))))
        mine = [x for x in units if bottom_net(x) == n]
        for x in mine:
            dev_r[n].insert(bottom.moved(x["origin"]).to_itype(dbu))
        coupling = _coupling(layout, dev_r[n], common_all, capm_r)
        para[n] = {"units": len(mine), "trunks": len(xs), "bus_area_um2": bus.area(),
                   "to_common_um2": coupling, "to_common_per_unit_um2": coupling / len(mine)}
    para[TOP] = {"units": len(on_top), "routing_area_um2": common_r.merged().area() * dbu ** 2}
    netlist = [(x["device"], TOP if x in on_top else "DUM", bottom_net(x) or TOP) for x in units]
    nets = [TOP] + nets_all
    return {"nets": nets, "netlist": netlist, "vias4": n_via4, "vias2": n_via2, "parasitics": para, "kind": "mim",
            "common": "top"}


def reference_spice(name, route_info, model, w, l, size="W=%g L=%g MF=1"):
    """A SPICE subcircuit with one capacitor per unit (netgen sums the parallel ones): top plate (C1) first.
    ``size``: the instance parameters, formatted with (w, l); gf180mcuD's extracted MIM is
    ``cap_mim_2f0_m4m5_noshield c_width=%gu c_length=%gu``."""
    lines = [".subckt %s %s" % (name, " ".join(route_info["nets"]))]
    for k, (_, top_net, bottom_net) in enumerate(route_info["netlist"]):
        lines.append("XC%d %s %s %s %s" % (k, top_net, bottom_net, model, size % (w, l)))
    lines.append(".ends")
    return "\n".join(lines) + "\n"
