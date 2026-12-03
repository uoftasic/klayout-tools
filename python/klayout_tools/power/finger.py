"""A metallised multi-finger power FET: the fair baseline for HW_FET
(roadmap Phase 4.1), and the start of the PWR_FINGER generator (4.5).

Magic's own multi-finger device (``sky130_magic``, guard ring, gates joined
on top) gets the usual power-FET metal: the met1 over every source/drain
strip widened to 0.26 um so via1 fits (via.4a 0.055 on the sides, 0.085 at
the ends), a via1 row along it, and a met2 finger over it. Source fingers run
up to a source bus above the device, drain fingers down to a drain bus below;
the buses can be doubled on met3 (via2 array). Everything that carries
current is then extracted with the same network solve as HW_FET
(``ron.solve``: each strip injects an equal share at its licon cuts, the
buses are the pins), so Ron x area compares like with like.

    from klayout_tools.power import finger
    f = finger.build("nfet_01v8", W=188, w_finger=5.0, l=0.15)
    r = finger.ron_metal(f)          # R_S, R_D, R_contacts, R_metal

``draw`` puts the same device into any cell (the ``PWR_FINGER`` PCell uses
it). Magic's met1 bar over the joined gates is extended to the left, across
the guard ring, to a met1 gate pad; the pins are labelled S and D (on the top
bus metal), G (met1) and B (li, on the ring), for LVS.

**Tiles.** The fingers can be split into ``tiles`` copies of Magic's cell
side by side, each shifted so its ring's left side lies on the previous
one's right side: one vertical tap runner between tiles, as if separate
devices were placed with their rings overlapping. The buses run across all
tiles, the gate strap over the shared runners to the one pad. The top and
bottom of the ring keep a finger's diffusion within about half a finger of
a tap; the runners bound the other direction, which matters when fingers are
tall and many (latch-up: sky130's LU.2, diffusion within 15 um of a tap) and
past Magic's cell size (400 fingers). ``tiles=0`` picks the fewest tiles that
keep every diffusion within the PDK's limit (``lu_max``); the result is in
``FingerFET.tap_um``.
"""

import math
from dataclasses import dataclass, field

import klayout.db as db

STRIP_M1 = 0.26          # met1 over a strip, wide enough for via1
VIA1, VIA1_S, VIA1_END = 0.15, 0.17, 0.085
VIA2, VIA2_S, VIA2_ENC = 0.20, 0.20, 0.085
BUS_GAP = 0.40           # from the guard ring (li) to a bus, um
GATE_PAD = 0.50          # the met1 gate pad, square, BUS_GAP left of the ring
LABEL = {"li": (67, 5), "met1": (68, 5), "met2": (69, 5), "met3": (70, 5)}


@dataclass
class FingerFET:
    device: str
    W: float
    l: float
    nf: int
    w_finger: float
    layout: object
    top: object
    regions: dict = field(default_factory=dict)      # layer name -> Region (dbu), the whole FET flat
    strips: dict = field(default_factory=dict)       # "S"/"D" -> [Region of the licon cuts on each strip]
    pins: dict = field(default_factory=dict)         # "S"/"D" -> [(metal, Region)]
    area_um2: float = 0.0
    bbox: object = None
    tiles: int = 1
    tap_um: float = None                             # the farthest any diffusion is from a tap
    gate_pad: object = None                          # DBox of the met1 gate pad (the G pin), None without one


def _box(cell, layer, x0, y0, x1, y1):
    cell.shapes(layer).insert(db.DBox(x0, y0, x1, y1))


def build(device="nfet_01v8", W=100.0, w_finger=5.0, l=0.15, bus_w=2.0, bus_metals=("met2",), pdk="sky130A",
          body_to_source=False, tiles=1):
    """Draw the metallised finger FET of total width ``W`` (fingers of about
    ``w_finger``) into a new layout. Needs klayout_magic_pcells registered."""
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("FINGER")
    return draw(ly, top, device, W, w_finger, l, bus_w, bus_metals, pdk, body_to_source=body_to_source, tiles=tiles)


def tap_distance(ly, cell, table):
    """The farthest any diffusion of ``cell`` is from a tap, um (to 0.01)."""
    diff = db.Region(cell.begin_shapes_rec(ly.layer(*table.layer("diff")))).merged()
    tap = db.Region(cell.begin_shapes_rec(ly.layer(*table.layer("tap")))).merged()
    if diff.is_empty() or tap.is_empty():
        return None
    lo, hi = 0, int(round(1000 / ly.dbu))
    while hi - lo > int(round(0.01 / ly.dbu)):
        mid = (lo + hi) // 2
        if (diff - tap.sized(mid)).is_empty():
            hi = mid
        else:
            lo = mid
    return round(hi * ly.dbu, 2)


def _magic(ly, device, wf, l, nf):
    dev = ly.create_cell("sky130_fd_pr__" + device, "sky130_magic",
                         {"w": wf, "l": l, "nf": nf, "guard": 1, "conn_gates": 1, "topc": 1, "botc": 0})
    if dev is None:
        raise RuntimeError("sky130_magic is not registered")
    return dev


def _ring_li(ly, cell, li):
    """(outer box, hole box) of the li guard ring of a Magic device cell, in its coordinates."""
    for p in db.Region(cell.begin_shapes_rec(li)).merged().each():
        if p.holes():
            return (p.bbox().to_dtype(ly.dbu),
                    db.Polygon(list(p.each_point_hole(0))).bbox().to_dtype(ly.dbu))
    raise RuntimeError("no li guard ring in %s" % cell.name)


def auto_tiles(ly, device, W, w_finger, l, table, limit=None):
    """The fewest tiles that keep every diffusion within ``limit`` (the PDK's ``lu_max``) of a tap: from one
    untiled cell, the finger pitch and the margin from the diffusion to the ring's inner side; a tile of k fingers
    keeps its middle finger (k x pitch / 2 + margin) from its side runners. 1 when the top and bottom runners are
    enough already (short fingers)."""
    limit = limit if limit is not None else table.um("lu_max")
    nf = max(1, int(round(W / w_finger)))
    one = _magic(ly, device, W / nf, l, nf)
    diff = db.Region(one.begin_shapes_rec(ly.layer(*table.layer("diff")))).merged().bbox().to_dtype(ly.dbu)
    outer, hole = _ring_li(ly, one, ly.layer(*table.layer("li")))
    vertical = diff.height() / 2 + (diff.bottom - hole.bottom)
    if vertical <= limit and nf <= 400:
        return 1
    pitch = diff.width() / nf
    margin = diff.left - hole.left
    per_tile = max(1, min(400, int((limit - margin) * 2 / pitch) if vertical > limit else 400))
    tiles = max(1, -(-nf // per_tile))
    if tiles > 1 and one.parent_cells() == 0:
        ly.delete_cell(one.cell_index())             # only measured, not used
    return tiles


def draw(ly, top, device="nfet_01v8", W=100.0, w_finger=5.0, l=0.15, bus_w=2.0, bus_metals=("met2",), pdk="sky130A",
         gate_pin=True, labels=True, body_to_source=False, tiles=1):
    """Draw the finger FET into ``top`` of ``ly``; returns its FingerFET. ``body_to_source``: the guard ring
    (the body) tied to the source fingers where they cross its top side (mcon, met1 pad, via1), so the device
    has no B pin. ``tiles``: the fingers split into that many Magic cells sharing their side runners (0: the
    fewest that meet the PDK's latch-up distance, ``auto_tiles``)."""
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.schematic import terminals
    T = pdk_rules.get(pdk)
    if tiles == 0:
        tiles = auto_tiles(ly, device, W, w_finger, l, T)
    tiles = max(1, int(tiles))
    per = max(1, -(-int(round(W / w_finger)) // tiles))        # fingers per tile
    nf = per * tiles
    wf = W / nf
    dev = _magic(ly, device, wf, l, per)
    L = {n: ly.layer(*T.layer(n))
         for n in ("li", "licon", "mcon", "met1", "via", "met2", "via2", "met3", "diff", "tap", "poly")}
    outer, hole_local = _ring_li(ly, dev, L["li"])
    step = outer.width() - (hole_local.left - outer.left)       # the next tile's ring starts on this one's right side
    insts = [top.insert(db.CellInstArray(dev.cell_index(), db.Trans(db.DVector(k * step, 0).to_itype(ly.dbu))))
             for k in range(tiles)]
    terms = [t for inst in insts for t in terminals.mos_terminals(ly, inst, "M", T)]
    ring = db.DBox()
    for t in terms:
        if t.name == "B":
            ring += t.box
    m1 = db.Region(top.begin_shapes_rec(L["met1"])).merged()
    lic = db.Region(top.begin_shapes_rec(L["licon"])) & db.Region(top.begin_shapes_rec(L["diff"]))
    s_bus = db.DBox(ring.left, ring.top + BUS_GAP, ring.right, ring.top + BUS_GAP + bus_w)
    d_bus = db.DBox(ring.left, ring.bottom - BUS_GAP - bus_w, ring.right, ring.bottom - BUS_GAP)
    strips = {"S": [], "D": []}
    for t in terms:
        if t.name not in ("S", "D"):
            continue
        cx = t.box.center().x
        # the strip's met1 (Magic's, 0.23 wide), widened; via1 in a row along it
        m1s = [p.bbox().to_dtype(ly.dbu) for p in m1.each() if p.bbox().to_dtype(ly.dbu).contains(t.box.center())]
        if not m1s:
            raise RuntimeError("no met1 over the %s strip at x=%.3f" % (t.name, cx))
        y0, y1 = m1s[0].bottom, m1s[0].top
        _box(top, L["met1"], cx - STRIP_M1 / 2, y0, cx + STRIP_M1 / 2, y1)
        n = int((y1 - y0 - 2 * VIA1_END + VIA1_S) // (VIA1 + VIA1_S))
        span = n * VIA1 + (n - 1) * VIA1_S
        yv = (y0 + y1) / 2 - span / 2
        for k in range(n):
            y = yv + k * (VIA1 + VIA1_S)
            _box(top, L["via"], cx - VIA1 / 2, y, cx + VIA1 / 2, y + VIA1)
        # the met2 finger, out to its bus
        if t.name == "S":
            _box(top, L["met2"], cx - STRIP_M1 / 2, y0, cx + STRIP_M1 / 2, s_bus.top)
        else:
            _box(top, L["met2"], cx - STRIP_M1 / 2, d_bus.bottom, cx + STRIP_M1 / 2, y1)
        strips[t.name].append(lic & db.Region(t.box.to_itype(ly.dbu)))
    if body_to_source:
        # the ring's top side (li) under each source finger: an mcon, a met1 pad, a via1 into the met2 finger
        yc = (hole_local.top + outer.top) / 2
        mc, m1h, vh = 0.17 / 2, 0.16, VIA1 / 2
        for t in terms:
            if t.name == "S":
                cx = t.box.center().x
                _box(top, L["mcon"], cx - mc, yc - mc, cx + mc, yc + mc)
                _box(top, L["met1"], cx - m1h, yc - m1h, cx + m1h, yc + m1h)
                _box(top, L["via"], cx - vh, yc - vh, cx + vh, yc + vh)
    pins = {"S": [], "D": []}
    for net, bus in (("S", s_bus), ("D", d_bus)):
        for metal in bus_metals:
            _box(top, L[metal], bus.left, bus.bottom, bus.right, bus.top)
        if "met3" in bus_metals:
            nx = int((bus.width() - 2 * VIA2_ENC + VIA2_S) // (VIA2 + VIA2_S))
            ny = int((bus.height() - 2 * VIA2_ENC + VIA2_S) // (VIA2 + VIA2_S))
            x0 = bus.center().x - (nx * VIA2 + (nx - 1) * VIA2_S) / 2
            y0 = bus.center().y - (ny * VIA2 + (ny - 1) * VIA2_S) / 2
            for i in range(nx):
                for j in range(ny):
                    x, y = x0 + i * (VIA2 + VIA2_S), y0 + j * (VIA2 + VIA2_S)
                    _box(top, L["via2"], x, y, x + VIA2, y + VIA2)
        pins[net].append((bus_metals[-1], db.Region(bus.to_itype(ly.dbu))))
    gate_pad = None
    if gate_pin:
        # Magic's met1 bar over the joined gates (above the strips' met1), out across the ring to a pad
        top_y = max(t.box.top for t in terms if t.name in ("S", "D"))
        bars = [p.bbox().to_dtype(ly.dbu) for p in m1.each() if p.bbox().to_dtype(ly.dbu).bottom > top_y]
        if not bars:
            raise RuntimeError("no met1 gate bar above the strips")
        bar = max(bars, key=lambda b: b.width())
        right = max(b.right for b in bars if abs(b.center().y - bar.center().y) < 1e-6)   # the last tile's bar
        gate_pad = db.DBox(ring.left - BUS_GAP - GATE_PAD, bar.center().y - GATE_PAD / 2,
                           ring.left - BUS_GAP, bar.center().y + GATE_PAD / 2)
        # one full-height strap over every tile's bar, across the shared runners (li: met1 crosses freely):
        # Magic's bar is thinner between its mcon pads, and a strap ending there leaves a notch (m1.2)
        _box(top, L["met1"], gate_pad.right - 0.01, bar.bottom, right, bar.top)
        _box(top, L["met1"], gate_pad.left, gate_pad.bottom, gate_pad.right, gate_pad.top)
    if labels:
        for net, bus in (("S", s_bus), ("D", d_bus)):
            top.shapes(ly.layer(*LABEL[bus_metals[-1]])).insert(db.DText(net, db.DTrans(bus.center())))
        if gate_pad is not None:
            top.shapes(ly.layer(*LABEL["met1"])).insert(db.DText("G", db.DTrans(gate_pad.center())))
        if not body_to_source:
            top.shapes(ly.layer(*LABEL["li"])).insert(
                db.DText("B", db.DTrans(db.DPoint(ring.center().x, ring.bottom + 0.085))))
    regions = {n: db.Region(top.begin_shapes_rec(li)).merged() for n, li in L.items()}
    bb = top.dbbox()
    return FingerFET(device, W, l, nf, wf, ly, top, regions, strips, pins, bb.width() * bb.height(), bb, tiles,
                     tap_distance(ly, top, T), gate_pad)


def ron_metal(f, pixel=0.1):
    """Metal resistance of a FingerFET, as ``ron.ron_metal`` gives it for HW_FET:
    {"R_S", "R_D", "R_contacts", "R_metal", "strips": (n_S, n_D), "nodes", "pixel"}."""
    from .analysis.ron import SKY130A, solve
    metals = {m for m, _ in SKY130A["metals"]}
    cuts = {c[0] for c in SKY130A["cuts"]}
    regions = {k: v for k, v in f.regions.items() if k in metals | cuts}
    inj = {net: [("li", reg) for reg in f.strips[net]] for net in ("S", "D")}
    res = solve(regions, inj, f.pins, pixel=pixel)
    kind = "p" if f.device.startswith("pfet") else "n"
    rc = SKY130A["licon"][kind]
    cut_area = (SKY130A["licon"]["size"] * 1000) ** 2
    contacts = 0.0
    for net in ("S", "D"):
        k = len(f.strips[net])
        for reg in f.strips[net]:
            contacts += (1.0 / k) ** 2 * rc / (reg.area() / cut_area)
    return {"R_S": res["R"]["S"], "R_D": res["R"]["D"], "R_contacts": contacts,
            "R_metal": res["R"]["S"] + res["R"]["D"], "strips": (len(f.strips["S"]), len(f.strips["D"])),
            "nodes": res["nodes"], "pixel": pixel}


def ron_sd(f, pixel=0.05):
    """The full S/D resistance of a FingerFET from the gate edges (``ron.solve_with_diffusion``), as
    ``ron.ron_sd`` gives it for HW_FET: {"R_S", "R_D", "R_total", "nodes", "pixel"}."""
    from .analysis.ron import solve_with_diffusion
    lic = {net: sum(f.strips[net], db.Region()) for net in ("S", "D")}
    kind = "p" if f.device.startswith("pfet") else "n"
    res = solve_with_diffusion(f.regions, lic, f.pins, kind, pixel)
    return {"R_S": res["R"]["S"], "R_D": res["R"]["D"], "R_total": res["R"]["S"] + res["R"]["D"],
            "nodes": res["nodes"], "pixel": pixel}


def point(device="nfet_01v8", W=100.0, w_finger=5.0, l=0.15, bus_w=2.0, bus_metals=("met2",), pixel=0.1):
    """Ron, area and the figures of merit of the metallised finger FET, as ``sweep.point`` gives them for HW_FET."""
    from .analysis.sweep import channel
    f = build(device, W, w_finger, l, bus_w, bus_metals)
    r_ch, q = channel(device, l)
    rm = ron_metal(f, pixel)
    ron = r_ch / f.W + rm["R_metal"] + rm["R_contacts"]
    qg = q * f.W * 1e-6
    return {"W_um": f.W, "nf": f.nf, "w_finger": f.w_finger, "area_um2": f.area_um2, "W_per_area": f.W / f.area_um2,
            "R_ch": r_ch / f.W, "R_metal": rm["R_metal"], "R_contacts": rm["R_contacts"], "Ron": ron, "Qg_nC": qg,
            "Ron_area_mohm_mm2": ron * 1e3 * f.area_um2 * 1e-6, "Ron_Qg_mohm_nC": ron * 1e3 * qg,
            "bus_w": bus_w, "bus_metals": ",".join(bus_metals)}
