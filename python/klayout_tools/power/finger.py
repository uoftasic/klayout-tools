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

**Rows** (sky130A). For a device whose fingers bridge two pads, the poly of one long finger would be fed from its
top end only. ``rows`` stacks that many copies of the cell vertically, each ring's bottom side on the previous
one's top side, so a finger of ``rows`` x ``w_finger`` is cut into poly segments of ``w_finger``, each with its own
gate bar. The met2 fingers run unbroken over the bars and the shared ring sides to the buses; a met1 trunk left of
the ring joins every row's gate bar to the pad.

**Grid** (sky130A). Along a long finger the met2 alone (0.26 um at the 0.48 um strip pitch) sets Ron. ``grid``
adds S and D stripes of ``grid_w`` on met3 across the fingers, each joined by via2 to its own net's met2 fingers
(widened to 0.28 um for via2), and S and D stripes on met4 along the fingers, joined by via3 to their net's met3
stripes and running to the buses, which get met3 and met4 too. The met2 then carries a strip's current only to the
nearest stripe of its net.

**gf180mcuD** (roadmap PWR-7). Magic's gf180 cell differs from sky130's: no li, each gate has its own metal1 pad
(``topc``: on top) and its guard ring is metal1 all round, so nothing can leave it on metal1. ``draw`` takes the
cell without its ring, widens each strip's metal1 over a via1 row (``via1_enc_side`` at the sides, ``via1_enc`` at the ends),
joins the gate pads with a metal1 bar and takes the gate out on metal2 over the ring to a pad on its left. The
ring is ``gen.guard_ring``'s (p-tap for an nfet, n-tap and n-well for a pfet), the body pin B. One tile only.
"""

import functools
import math
from dataclasses import dataclass, field

import klayout.db as db

STRIP_M1 = 0.26          # met1 over a strip, wide enough for via1
BUS_GAP = 0.40           # from the guard ring (li) to a bus, um
GATE_PAD = 0.50          # the met1 gate pad, square, BUS_GAP left of the ring
LABEL = {"li": (67, 5), "met1": (68, 5), "met2": (69, 5), "met3": (70, 5), "met4": (71, 5)}
GRID_W_MAX = 3.0         # grid stripes stay under the wide-metal width (3.005 um) and the slotting limit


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
    pdk: str = "sky130A"
    rows: int = 1
    grid_w: float = 0.0                              # the met3/met4 grid's stripe width, 0 without a grid


def _box(cell, layer, x0, y0, x1, y1):
    cell.shapes(layer).insert(db.DBox(x0, y0, x1, y1))


def build(device="nfet_01v8", W=100.0, w_finger=5.0, l=0.15, bus_w=2.0, bus_metals=("met2",), pdk="sky130A",
          body_to_source=False, tiles=1, rows=1, grid_w=0.0):
    """Draw the metallised finger FET of total width ``W`` (fingers of about
    ``w_finger``, ``rows`` of them along each finger) into a new layout. Needs klayout_magic_pcells registered."""
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("FINGER")
    return draw(ly, top, device, W, w_finger, l, bus_w, bus_metals, pdk, body_to_source=body_to_source, tiles=tiles,
                rows=rows, grid_w=grid_w)


MFG = 0.005             # the manufacturing grid, um


def _snap(v):
    """``v`` rounded up to the manufacturing grid."""
    return math.ceil(round(v / MFG, 6)) * MFG


def _fit(span, size, space):
    """How many cuts of ``size`` at ``space`` fit in ``span`` (um), less one grid step for centring, with a
    tolerance for the float sums."""
    return max(0, int(math.floor((span - MFG + space) / (size + space) + 1e-6)))


def _via_array(cell, layer, box, size, space, enc):
    """The most cuts of ``size`` at ``space`` that fit in ``box`` (DBox) less ``enc`` on every side, centred to
    the manufacturing grid."""
    nx = _fit(box.width() - 2 * enc, size, space)
    ny = _fit(box.height() - 2 * enc, size, space)
    x0 = _snap(box.center().x - (nx * size + (nx - 1) * space) / 2)
    y0 = _snap(box.center().y - (ny * size + (ny - 1) * space) / 2)
    for i in range(nx):
        for j in range(ny):
            x, y = x0 + i * (size + space), y0 + j * (size + space)
            _box(cell, layer, x, y, x + size, y + size)


def _stripes(lo, hi, w, space):
    """[(lo, hi)] of the most stripes of width ``w`` at ``space`` in [lo, hi], centred; at least two (narrower
    when the span is short), or [] when two of the minimum width don't fit."""
    n = _fit(hi - lo, w, space)
    if n < 2:
        n, w = 2, math.floor(round((hi - lo - space - MFG) / 2 / MFG, 6)) * MFG
    x = _snap((lo + hi) / 2 - (n * w + (n - 1) * space) / 2)
    return [(x + k * (w + space), x + k * (w + space) + w) for k in range(n)]


def grid_w_min(T):
    """The narrowest grid stripe (um) that takes a via2 in its met3 and a via3 between its met3 and met4, each
    with its enclosure, centred on the manufacturing grid: 0.385 on sky130A."""
    via2 = T.um("via2") + 2 * T.um("via2_enc_hi")
    via3 = T.um("via3") + 2 * max(T.um("via3_enc_lo"), T.um("via3_enc_hi"))
    return _snap(max(via2, via3, T.um("met3_w"), T.um("met4_w")) + MFG)


def _grid(top, L, T, ring, s_bus, d_bus, fingers, w):
    """The met3/met4 grid over a finger FET (sky130A): met3 stripes across the fingers and met4 stripes along them,
    S and D alternating, each joined by vias to its own net's met2 fingers or met3 stripes; met4 S stripes run up
    to the S bus, D stripes down to the D bus."""
    s3, s4 = T.um("met3_s_wide"), T.um("met4_s_wide")
    VIA2, VIA2_S, E2 = T.um("via2"), T.um("via2_s"), T.um("via2_enc_hi")
    VIA3, VIA3_S, E3 = T.um("via3"), T.um("via3_s"), max(T.um("via3_enc_lo"), T.um("via3_enc_hi"))
    rows3 = _stripes(ring.bottom, ring.top, w, s3)
    cols4 = _stripes(ring.left, ring.right, w, s4)
    if min(b - a for a, b in rows3 + cols4) < grid_w_min(T) - 1e-6:
        raise ValueError("the device is too small for a grid of two stripes a side (each at least %.3f um)"
                         % grid_w_min(T))
    nets3 = [("S" if k % 2 == 0 else "D") for k in range(len(rows3))][::-1]     # S at the top, next to its bus
    nets4 = [("S" if k % 2 == 0 else "D") for k in range(len(cols4))]
    for (y0, y1), net in zip(rows3, nets3):
        _box(top, L["met3"], ring.left, y0, ring.right, y1)
        for cx, (fnet, lo, hi) in fingers.items():
            if fnet != net:
                continue
            a, b = max(y0, lo) + E2, min(y1, hi) - E2
            n = _fit(b - a, VIA2, VIA2_S)
            yv = _snap((a + b) / 2 - (n * VIA2 + (n - 1) * VIA2_S) / 2)
            for k in range(n):
                _box(top, L["via2"], cx - VIA2 / 2, yv + k * (VIA2 + VIA2_S), cx + VIA2 / 2,
                     yv + k * (VIA2 + VIA2_S) + VIA2)
    for (x0, x1), net in zip(cols4, nets4):
        y0, y1 = (ring.bottom, s_bus.top) if net == "S" else (d_bus.bottom, ring.top)
        _box(top, L["met4"], x0, y0, x1, y1)
        for (r0, r1), n3 in zip(rows3, nets3):
            if n3 == net:
                _via_array(top, L["via3"], db.DBox(x0, r0, x1, r1), VIA3, VIA3_S, E3)


def w_finger_min(device, pdk="sky130A"):
    """A finger's smallest W, um: the rule table's ``fet_w_min`` (``fet_w_min_hv`` for a 5 V device where the PDK
    has one), or ``finger_w_min`` where the drawing needs more (gf180mcuD: room for a via1 row on each strip)."""
    from klayout_tools import pdk as pdk_rules
    T = pdk_rules.get(pdk)
    hv = T.devices.get(device, {}).get("hv") and "fet_w_min_hv" in T.rules
    w = T.um("fet_w_min_hv" if hv else "fet_w_min")
    return max(w, T.um("finger_w_min")) if "finger_w_min" in T.rules else w


def plan(W, w_finger, rows=1, tiles=1):
    """(fingers per tile and row, nf, the finger's W) for ``W`` in fingers of about ``w_finger``: every row gets
    round(W / rows / w_finger) fingers, rounded up to a multiple of ``tiles``."""
    rows, tiles = max(1, int(rows)), max(1, int(tiles))
    per = max(1, -(-int(round(W / rows / w_finger)) // tiles))
    nf = per * tiles * rows
    return per, nf, W / nf


def check_w_finger(device, wf, pdk="sky130A", tiles=1):
    """The reason a finger of ``wf`` (after rounding to whole fingers and tiles) can't be drawn, or None."""
    wmin = w_finger_min(device, pdk)
    if wf < wmin - 1e-9:
        return ("fingers of %.4f um after rounding to whole fingers%s: at least %.3f (raise W or w_finger%s)"
                % (wf, " in %d tiles" % tiles if tiles > 1 else "", wmin, ", or use fewer tiles" if tiles > 1 else ""))
    return None


def gf180_max_nf(wf, l, table):
    """The most fingers of ``wf`` at ``l`` Magic's gf180 MOS cell draws (m = 1): it cuts nf while both its x
    extent and its y extent are over ``magic_fet_extent`` (gf180mcu.tcl). None: no limit."""
    span = table.um("magic_fet_extent")
    if wf + table.um("magic_fet_y_add") <= span + 1e-9:
        return None
    return max(1, int(math.floor((span - table.um("magic_fet_x_end")) / (l + table.um("magic_fet_x_add")) + 1e-9)))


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
    tiles = _tiles(nf, vertical, diff.width() / nf, diff.left - hole.left, limit)
    if tiles > 1 and one.parent_cells() == 0:
        ly.delete_cell(one.cell_index())             # only measured, not used
    return tiles


def _tiles(nf, vertical, pitch, margin, limit):
    """``auto_tiles``' count from the untiled cell's measures (um): its diffusion's farthest point from the top and
    bottom runners, the finger pitch, and the margin from the diffusion to the side runners."""
    if vertical <= limit and nf <= 400:
        return 1
    per_tile = max(1, min(400, int((limit - margin) * 2 / pitch) if vertical > limit else 400))
    return max(1, -(-nf // per_tile))


@functools.lru_cache(maxsize=256)
def _sample(device, wf, l, bus_w):
    """What ``size`` scales from: a 4-finger FET of this finger drawn whole, and the untiled cell of 4 and 5 fingers
    for what one more finger, tile and row adds. Every number in um."""
    from klayout_tools import pdk as pdk_rules
    T = pdk_rules.get("sky130A")
    f = build(device, 4 * wf, wf, l, bus_w)
    got = []
    for n in (4, 5):
        ly = db.Layout()
        ly.dbu = 0.001
        cell = _magic(ly, device, wf, l, n)
        outer, hole = _ring_li(ly, cell, ly.layer(*T.layer("li")))
        diff = db.Region(cell.begin_shapes_rec(ly.layer(*T.layer("diff")))).merged().bbox().to_dtype(ly.dbu)
        got.append((outer, hole, diff))
    (outer, hole, diff), (wider, _, more) = got
    return {"bbox": (f.bbox.width(), f.bbox.height()), "ring": outer.width(), "finger": wider.width() - outer.width(),
            "side": hole.left - outer.left, "row": outer.height() - (hole.bottom - outer.bottom),
            "diff": diff.width(), "diff_finger": more.width() - diff.width(), "margin": diff.left - hole.left,
            "vertical": diff.height() / 2 + (diff.bottom - hole.bottom)}


def size(device, W, w_finger=5.0, l=0.5, rows=1, tiles=0, bus_w=2.0):
    """What ``draw`` makes of these values, without drawing it (sky130A): {"nf", "w_finger", "tiles", "rows",
    "bbox_um": (width, height)}. A 4-finger sample gives the pitches, so a device of thousands of fingers takes no
    longer than a small one. A met3/met4 grid changes none of it. ValueError for fingers ``draw`` refuses."""
    from klayout_tools import pdk as pdk_rules
    T = pdk_rules.get("sky130A")
    rows = max(1, int(rows))
    per, nf, wf = plan(W, w_finger, rows, max(1, int(tiles)))
    why = check_w_finger(device, wf, tiles=max(1, int(tiles)))
    if why:
        raise ValueError(why)
    s = _sample(device, round(wf, 6), l, bus_w)
    if not tiles:
        n = max(1, int(round(W / rows / w_finger)))
        tiles = _tiles(n, s["vertical"], (s["diff"] + (n - 4) * s["diff_finger"]) / n, s["margin"], T.um("lu_max"))
        per, nf, wf = plan(W, w_finger, rows, tiles)
        why = check_w_finger(device, wf, tiles=tiles)
        if why:
            raise ValueError(why)
        s = _sample(device, round(wf, 6), l, bus_w)
    ring = s["ring"] + (per - 4) * s["finger"]
    across = tiles * ring - (tiles - 1) * s["side"]
    return {"nf": nf, "w_finger": wf, "tiles": tiles, "rows": rows,
            "bbox_um": (round(s["bbox"][0] - s["ring"] + across, 3), round(s["bbox"][1] + (rows - 1) * s["row"], 3))}


def draw(ly, top, device="nfet_01v8", W=100.0, w_finger=5.0, l=0.15, bus_w=2.0, bus_metals=("met2",), pdk="sky130A",
         gate_pin=True, labels=True, body_to_source=False, tiles=1, rows=1, grid_w=0.0):
    """Draw the finger FET into ``top`` of ``ly``; returns its FingerFET. ``body_to_source``: the guard ring
    (the body) tied to the source fingers where they cross its top side (mcon, met1 pad, via1), so the device
    has no B pin. ``tiles``: the fingers split into that many Magic cells sharing their side runners (0: the
    fewest that meet the PDK's latch-up distance, ``auto_tiles``). ``rows``: that many cells stacked along the
    fingers (sky130A), each with poly fingers of ``w_finger`` and its own gate bar. ``grid_w``: the met3/met4
    grid's stripe width (sky130A; 0: no grid)."""
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.schematic import terminals
    T = pdk_rules.get(pdk)
    rows = max(1, int(rows))
    if pdk == "gf180mcuD":
        if rows > 1 or grid_w:
            raise ValueError("rows and grid: sky130A only")
        return _draw_gf180(ly, top, device, W, w_finger, l, bus_w, bus_metals, gate_pin, labels, body_to_source,
                           tiles)
    VIA1, VIA1_S, VIA1_END = T.um("via"), T.um("via_s"), T.um("via_enc1")
    VIA2, VIA2_S, VIA2_ENC = T.um("via2"), T.um("via2_s"), T.um("via2_enc_hi")
    if grid_w:
        if not grid_w_min(T) - 1e-6 <= grid_w <= GRID_W_MAX + 1e-6:
            raise ValueError("grid_w %.3f um: between %.3f (a via3 with its enclosure) and %.1f"
                             % (grid_w, grid_w_min(T), GRID_W_MAX))
        bus_metals = ("met2", "met3", "met4")
    m2w = VIA2 + 2 * T.um("via2_enc_side") if grid_w else STRIP_M1   # the met2 finger, wide enough for via2
    if tiles == 0:
        tiles = auto_tiles(ly, device, W / rows, w_finger, l, T)
    tiles = max(1, int(tiles))
    per, nf, wf = plan(W, w_finger, rows, tiles)     # fingers per tile and row
    why = check_w_finger(device, wf, pdk, tiles)
    if why:
        raise ValueError(why)
    dev = _magic(ly, device, wf, l, per)
    L = {n: ly.layer(*T.layer(n))
         for n in ("li", "licon", "mcon", "met1", "via", "met2", "via2", "met3", "via3", "met4", "diff", "tap",
                   "poly")}
    outer, hole_local = _ring_li(ly, dev, L["li"])
    step = outer.width() - (hole_local.left - outer.left)       # the next tile's ring starts on this one's right side
    step_y = outer.height() - (hole_local.bottom - outer.bottom)  # the next row's ring starts on this one's top side
    insts = [top.insert(db.CellInstArray(dev.cell_index(),
                                         db.Trans(db.DVector(k * step, r * step_y).to_itype(ly.dbu))))
             for r in range(rows) for k in range(tiles)]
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
    fingers = {}                                     # x of a met2 finger -> [net, bottom, top]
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
        lo, hi = (y0, s_bus.top) if t.name == "S" else (d_bus.bottom, y1)
        _box(top, L["met2"], cx - m2w / 2, lo, cx + m2w / 2, hi)
        k = round(cx, 3)
        f2 = fingers.setdefault(k, [t.name, lo, hi])
        f2[1], f2[2] = min(f2[1], lo), max(f2[2], hi)
        strips[t.name].append(lic & db.Region(t.box.to_itype(ly.dbu)))
    if body_to_source:
        # the ring's top side (li) under each source finger: an mcon, a met1 pad, a via1 into the met2 finger
        yc = (hole_local.top + outer.top) / 2 + (rows - 1) * step_y   # the top row's ring
        mc, m1h, vh = T.um("mcon") / 2, 0.16, VIA1 / 2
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
            _via_array(top, L["via2"], bus, VIA2, VIA2_S, VIA2_ENC)
        if "met4" in bus_metals:
            _via_array(top, L["via3"], bus, T.um("via3"), T.um("via3_s"), T.um("via3_enc_lo"))
        pins[net].append((bus_metals[-1], db.Region(bus.to_itype(ly.dbu))))
    if grid_w:
        _grid(top, L, T, ring, s_bus, d_bus, fingers, grid_w)
    gate_pad = None
    if gate_pin:
        # Magic's met1 bar over the joined gates (above the strips' met1), out across the ring to a pad: found in
        # the cell itself, then repeated for every row
        dev_m1 = db.Region(dev.begin_shapes_rec(L["met1"])).merged()
        strip_top = db.Region(dev.begin_shapes_rec(L["diff"])).bbox().top * ly.dbu
        bars = [p.bbox().to_dtype(ly.dbu) for p in dev_m1.each() if p.bbox().to_dtype(ly.dbu).bottom > strip_top]
        if not bars:
            raise RuntimeError("no met1 gate bar above the strips")
        bar = max(bars, key=lambda b: b.width())
        right = max(b.right for b in bars if abs(b.center().y - bar.center().y) < 1e-6) + (tiles - 1) * step
        top_bar = bar.moved(db.DVector(0, (rows - 1) * step_y))
        gate_pad = db.DBox(ring.left - BUS_GAP - GATE_PAD, top_bar.center().y - GATE_PAD / 2,
                           ring.left - BUS_GAP, top_bar.center().y + GATE_PAD / 2)
        # one full-height strap over every tile's bar, across the shared runners (li: met1 crosses freely):
        # Magic's bar is thinner between its mcon pads, and a strap ending there leaves a notch (m1.2)
        for r in range(rows):
            _box(top, L["met1"], gate_pad.right - 0.01, bar.bottom + r * step_y, right, bar.top + r * step_y)
        _box(top, L["met1"], gate_pad.left, gate_pad.bottom, gate_pad.right, gate_pad.top)
        if rows > 1:                                 # the trunk down the left joins every row's strap
            _box(top, L["met1"], gate_pad.left, bar.bottom, gate_pad.right, gate_pad.top)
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
                     tap_distance(ly, top, T), gate_pad, rows=rows, grid_w=grid_w)


_GF_METAL = {"met1": "metal1", "met2": "metal2", "met3": "metal3", "metal1": "metal1", "metal2": "metal2",
             "metal3": "metal3"}


def _far(diff, tap, dbu, limit_um=1000):
    """The farthest any of ``diff`` is from ``tap`` (Regions, dbu), um to 0.01."""
    if diff.is_empty() or tap.is_empty():
        return None
    lo, hi = 0, int(round(limit_um / dbu))
    while hi - lo > int(round(0.01 / dbu)):
        mid = (lo + hi) // 2
        if (diff - tap.sized(mid)).is_empty():
            hi = mid
        else:
            lo = mid
    return round(hi * dbu, 2)


def _draw_gf180(ly, top, device, W, w_finger, l, bus_w, bus_metals, gate_pin, labels, body_to_source, tiles):
    """``draw`` for gf180mcuD (see the module's notes): Magic's cell without its ring, the strips' metal1 widened
    for a via1 row, metal2 fingers out to the S bus above and the D bus below, the gate pads joined by a metal1
    bar that leaves on metal2 over ``gen.guard_ring``'s ring to a pad on its left."""
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.gen import guard_ring
    from klayout_tools.schematic import terminals
    T = pdk_rules.get("gf180mcuD")
    if tiles not in (0, 1):
        raise ValueError("tiles: gf180mcuD has one tile (its ring's top and bottom keep every diffusion near a tap)")
    metals = tuple(_GF_METAL[m] for m in bus_metals)
    if metals not in (("metal2",), ("metal2", "metal3")):
        raise ValueError("bus_metals: metal2 or metal2,metal3 on gf180mcuD")
    _, nf, wf = plan(W, w_finger)
    why = check_w_finger(device, wf, "gf180mcuD")
    if why:
        raise ValueError(why)
    most = gf180_max_nf(wf, l, T)
    if most is not None and nf > most:
        raise ValueError(_gf180_too_many(nf, wf, l, most))
    dev = ly.create_cell(device, "gf180mcu_magic",
                         {"w": wf, "l": l, "nf": nf, "guard": False, "glc": False, "grc": False, "gtc": False,
                          "gbc": False, "topc": True, "botc": False})
    if dev is None:
        raise RuntimeError("gf180mcu_magic is not registered")
    # what Magic drew: one gate (poly2 over comp) per finger, each wf tall; never report a device that isn't drawn
    drawn, heights = _gates(ly, dev, T)
    if drawn != nf or heights != {round(wf, 2)}:
        ly.delete_cell(dev.cell_index())
        raise ValueError("Magic drew %d fingers of %s um, not %d of %.3f um%s" % (
            drawn, "/".join("%g" % h for h in sorted(heights)) or "-", nf, wf,
            ": " + _gf180_too_many(nf, wf, l, drawn) if 0 < drawn < nf else ""))
    inst = top.insert(db.CellInstArray(dev.cell_index(), db.Trans()))
    L = {n: ly.layer(*T.layer(n)) for n in ("comp", "poly2", "contact", "metal1", "via1", "metal2", "via2", "metal3",
                                             "nplus", "pplus", "nwell", "dualgate")}
    dbu = ly.dbu
    grid = T.grid

    def _box(cell, layer, x0, y0, x1, y1):
        g = lambda v: round(round(v / grid) * grid, 6)  # noqa: E731
        w, h = g(x1 - x0), g(y1 - y0)                        # corner and size on the grid: a via1 stays 0.26
        x0, y0 = g(x0), g(y0)
        cell.shapes(layer).insert(db.DBox(x0, y0, round(x0 + w, 6), round(y0 + h, 6)))

    V, VS, END, SIDE = T.um("via1"), T.um("via1_s"), T.um("via1_enc"), T.um("via1_enc_side")
    WIDE = V + 2 * SIDE                                      # metal1 and metal2 over a via1 row (0.28)
    PAD = V / 2 + END                                        # half of a via1 pad with its ends kept (0.19)
    CO_END = T.um("metal1_contact_enc")
    M1S, M1W = T.um("metal1_s"), T.um("metal1_w")
    terms = terminals.mos_terminals(ly, inst, "M", T)
    top.flatten(-1, True)                                    # the device's shapes are now the finger's own
    m1 = db.Region(top.begin_shapes_rec(L["metal1"])).merged()
    m1_boxes = [p.bbox().to_dtype(dbu) for p in m1.each()]
    strips_top = max(t.box.top for t in terms if t.name in ("S", "D"))
    pads = [b for b in m1_boxes if b.bottom > strips_top]
    if not pads:
        raise RuntimeError("no metal1 gate pads above the strips")
    # Magic's strips run 0.245 um past their last contact; at L 0.28 the corner of a strip's end is then 0.209 um
    # from the gate pad beside it (metal1.2a, 0.23): trim each strip to its last contact plus 0.06 (co.6a). The
    # strip's end, widened for the via1 row, may come no closer to a gate pad than metal1.2a (euclidean, as the
    # deck measures corners). Where Magic's last contact sits too near the end of the diffusion for that, the
    # contact is dropped and the strip runs up to the highest legal end, so the via1 row still fits.
    cont0 = db.Region(top.begin_shapes_rec(L["contact"]))
    diff0 = db.Region(top.begin_shapes_rec(L["comp"])).merged()          # the device's, before the ring
    strip_m1, dropped = [], db.Region()
    for t in terms:
        if t.name in ("S", "D"):
            hit = [b for b in m1_boxes if b.contains(t.box.center()) and b.height() > b.width()]
            if not hit:
                raise RuntimeError("no metal1 over the %s strip at x=%.3f" % (t.name, t.box.center().x))
            b = hit[0]
            cx = t.box.center().x
            xl, xr = min(b.left, cx - WIDE / 2), max(b.right, cx + WIDE / 2)
            limit = b.top
            for p in pads:
                dx = max(p.left - xr, xl - p.right, 0.0)
                if dx < M1S:
                    limit = min(limit, p.bottom - math.sqrt(M1S * M1S - dx * dx))
            limit = math.floor(limit / grid + 1e-6) * grid
            col = cont0 & db.Region(db.DBox(b.left, b.bottom, b.right, b.top).to_itype(dbu))
            tops = sorted(c.bbox().to_dtype(dbu).top for c in col.each())
            y = min(b.top, tops[-1] + CO_END)
            if y > limit + 1e-9:
                while tops and tops[-1] + CO_END > limit + 1e-9:
                    tops.pop()
                if not tops:
                    raise RuntimeError("no contact of the %s strip at x=%.3f keeps metal1.2a from the gate pads"
                                       % (t.name, cx))
                dropped += col & db.Region(db.DBox(b.left, tops[-1] + dbu, b.right, b.top).to_itype(dbu))
                y = limit
            strip_m1.append((t, db.DBox(b.left, b.bottom, b.right, y)))
    if not dropped.is_empty():
        # delete the dropped cuts themselves; every other contact keeps its own box
        doomed = [sh for sh in top.shapes(L["contact"]).each()
                  if not dropped.interacting(db.Region(sh.bbox()).sized(-1)).is_empty()]
        for sh in doomed:
            top.shapes(L["contact"]).erase(sh)
    cut = db.Region()
    for t, b in strip_m1:
        old = [x for x in m1_boxes if x.contains(t.box.center()) and x.height() > x.width()][0]
        cut.insert(db.DBox(old.left - 0.01, b.top, old.right + 0.01, old.top + 0.01).to_itype(dbu))
    top.shapes(L["metal1"]).clear()
    top.shapes(L["metal1"]).insert(m1 - cut)
    y1_max = max(b.top for _, b in strip_m1)
    bar_bot = y1_max + M1S                                   # the bar keeps metal1.2a from the strips' ends
    gate_top = bar_bot + WIDE
    # the device's outline for the ring and the buses: diffusion, poly, implants, well, metal1 and the gate bar
    outline = db.DBox()
    for n in ("comp", "poly2", "nplus", "pplus", "nwell", "dualgate", "metal1"):
        outline += db.Region(top.begin_shapes_rec(L[n])).bbox().to_dtype(dbu)
    # each strip's via1 row, centred on the trimmed strip and on the grid
    rows = []
    for t, b in strip_m1:
        n = int((b.top - b.bottom - 2 * END + VS) // (V + VS))
        if n < 1:
            raise RuntimeError("strip too short for a via1")
        span = n * V + (n - 1) * VS
        yv = round(((b.bottom + b.top) / 2 - span / 2) / grid) * grid           # on the grid, so every cut is
        rows.append((t, b, t.box.center().x, n, yv, yv - END, yv + span + END))
    # the gate's via1 left of the pads; its metal2 jumper (at the bar, out to the left) keeps metal2.2a from every
    # finger's metal2: a drain finger runs up to its via row, a source finger up past the bar to the bus
    M2S = T.um("metal2_s")
    yc = (bar_bot + gate_top) / 2
    xv = min(b.left for b in pads) - T.um("finger_gate_via_x")
    for t, b, cx, n, yv, yv0, yv1 in rows:
        hi = yv1 if t.name == "D" else float("inf")
        if hi > yc - WIDE / 2 - M2S + 1e-6 and yv0 < yc + WIDE / 2 + M2S:
            xv = min(xv, cx - WIDE / 2 - M2S - (V / 2 + END))
    outline += db.DBox(min(outline.left - T.um("finger_gate_via_x"), xv) - PAD - 2 * grid, bar_bot, outline.right,
                       gate_top)
    outline += db.DBox(xv - PAD, bar_bot, xv + PAD, gate_top)
    # the ring (p-tap round an nfet, n-tap and n-well round a pfet) and the buses outside it
    kind = "ntap" if device.startswith("pfet") else "ptap"
    regs = guard_ring.draw(ly, top, outline, label=None if body_to_source else "B", kind=kind,
                           clearance=T.um("finger_ring_clear"), pdk="gf180mcuD")
    ring = regs["tap"].bbox().to_dtype(dbu)
    if kind == "ntap":
        # the ring's n-well is a donut and the device's own n-well an island in its hole, closer than NW.2a/NW.2b
        # allow: one solid n-well under the whole finger
        top.shapes(L["nwell"]).insert(regs["nwell"].bbox())
    s_bus = db.DBox(ring.left, ring.top + BUS_GAP, ring.right, ring.top + BUS_GAP + bus_w)
    d_bus = db.DBox(ring.left, ring.bottom - BUS_GAP - bus_w, ring.right, ring.bottom - BUS_GAP)
    strips = {"S": [], "D": []}
    cont = db.Region(top.begin_shapes_rec(L["contact"])) & db.Region(top.begin_shapes_rec(L["comp"]))
    for t, b, cx, n, yv, yv0, yv1 in rows:
        _box(top, L["metal1"], cx - WIDE / 2, b.bottom, cx + WIDE / 2, b.top)     # no step beside the via1 row (V1.3d)
        for k in range(n):
            y = yv + k * (V + VS)
            _box(top, L["via1"], cx - V / 2, y, cx + V / 2, y + V)
        if t.name == "S":
            _box(top, L["metal2"], cx - WIDE / 2, yv0, cx + WIDE / 2, s_bus.top)
        else:
            _box(top, L["metal2"], cx - WIDE / 2, d_bus.bottom, cx + WIDE / 2, yv1)
        strips[t.name].append(cont & db.Region(t.box.to_itype(dbu)))
    if body_to_source:
        # the ring's top side tied to the source bus: a via1 on the ring's metal1 between two source fingers (or
        # left of the first), a metal2 jumper up to the bus
        xs = sorted(t.box.center().x for t, _ in strip_m1 if t.name == "S")
        xt = (xs[0] + xs[1]) / 2 if len(xs) > 1 else xs[0] - 1.0
        band = (regs["tap"] & db.Region(db.DBox(xt - 1.0, ring.top - 1.0, xt + 1.0, ring.top).to_itype(dbu))).bbox()
        yt = (band.to_dtype(dbu).center().y)
        _box(top, L["via1"], xt - V / 2, yt - V / 2, xt + V / 2, yt + V / 2)
        _box(top, L["metal2"], xt - WIDE / 2, yt - V / 2 - END, xt + WIDE / 2, s_bus.bottom + 0.01)
    pins = {"S": [], "D": []}
    for net, bus in (("S", s_bus), ("D", d_bus)):
        for metal in metals:
            _box(top, L[metal], bus.left, bus.bottom, bus.right, bus.top)
        if "metal3" in metals:
            V2, V2S, V2END, sp = T.um("via2"), T.um("via2_s"), T.um("via2_enc"), T.um("via2_s_array")
            for step in (V2S, sp):                           # a 4 x 4 array or more needs the wider spacing
                nx = int((bus.width() - 2 * V2END + step) // (V2 + step))
                ny = int((bus.height() - 2 * V2END + step) // (V2 + step))
                if (nx >= 4 and ny >= 4) == (step == sp):
                    break
            x0 = bus.center().x - (nx * V2 + (nx - 1) * step) / 2
            y0 = bus.center().y - (ny * V2 + (ny - 1) * step) / 2
            for i in range(nx):
                for j in range(ny):
                    x, y = x0 + i * (V2 + step), y0 + j * (V2 + step)
                    _box(top, L["via2"], x, y, x + V2, y + V2)
        pins[net].append((metals[-1], db.Region(bus.to_itype(dbu))))
    gate_pad = None
    if gate_pin:
        # the pads joined by a bar (0.23 high, above the strips' ends), out to a via pad left of the first pad;
        # a metal2 jumper over the ring to a square pad
        _box(top, L["metal1"], xv - PAD, bar_bot, max(b.right for b in pads), bar_bot + M1W)
        _box(top, L["metal1"], xv - PAD, bar_bot, xv + PAD, gate_top)
        _box(top, L["via1"], xv - V / 2, yc - V / 2, xv + V / 2, yc + V / 2)
        gate_pad = db.DBox(ring.left - BUS_GAP - GATE_PAD, yc - GATE_PAD / 2, ring.left - BUS_GAP, yc + GATE_PAD / 2)
        _box(top, L["metal2"], gate_pad.left, yc - WIDE / 2, xv + V / 2 + END, yc + WIDE / 2)
        _box(top, L["metal2"], gate_pad.left, gate_pad.bottom, gate_pad.right, gate_pad.top)
    if labels:
        lab = T.label
        for net, bus in (("S", s_bus), ("D", d_bus)):
            top.shapes(ly.layer(*lab[metals[-1]])).insert(db.DText(net, db.DTrans(bus.center())))
        if gate_pad is not None:
            top.shapes(ly.layer(*lab["metal2"])).insert(db.DText("G", db.DTrans(gate_pad.center())))
    regions = {n: db.Region(top.begin_shapes_rec(li)).merged() for n, li in L.items()}
    tap_um = _far(diff0, regs["tap"], dbu)
    bb = top.dbbox()
    return FingerFET(device, W, l, nf, wf, ly, top, regions, strips, pins, bb.width() * bb.height(), bb, 1, tap_um,
                     gate_pad, pdk="gf180mcuD")


def _gates(ly, cell, table):
    """(the number of gates of ``cell``, {their heights in um, to 0.01}): poly over diffusion, merged."""
    d, p = table.gate
    gates = (db.Region(cell.begin_shapes_rec(ly.layer(*table.layer(p))))
             & db.Region(cell.begin_shapes_rec(ly.layer(*table.layer(d))))).merged()
    return gates.count(), {round(g.bbox().height() * ly.dbu, 2) for g in gates.each()}


def _gf180_too_many(nf, wf, l, most):
    return ("Magic's gf180 cell draws at most %d fingers of %.3f um at L %.3f um (it keeps the cell within the tap "
            "distance), %d asked: W at most %.1f um, or shorter fingers" % (most, wf, l, nf, most * wf))


def ron_metal(f, pixel=0.1):
    """Metal resistance of a FingerFET, as ``ron.ron_metal`` gives it for HW_FET:
    {"R_S", "R_D", "R_contacts", "R_metal", "strips": (n_S, n_D), "nodes", "pixel"}. The sheet and contact
    resistances are the FET's PDK's (``ron.tech``); each strip's current enters at the metal its S/D contacts land
    on (li on sky130A, metal1 on gf180mcuD)."""
    from .analysis.ron import solve, tech
    tc = tech(f.pdk)
    metals = {m for m, _ in tc["metals"]}
    cuts = {c[0] for c in tc["cuts"]}
    regions = {k: v for k, v in f.regions.items() if k in metals | cuts}
    sd = tc["sd_contact"]
    inj = {net: [(sd["inject"], reg) for reg in f.strips[net]] for net in ("S", "D")}
    res = solve(regions, inj, f.pins, pixel=pixel, tech=tc)
    kind = "p" if f.device.startswith("pfet") else "n"
    rc = sd[kind]
    cut_area = (sd["size"] * 1000) ** 2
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
    ``ron.ron_sd`` gives it for HW_FET: {"R_S", "R_D", "R_total", "nodes", "pixel"}. sky130A only (the diffusion
    model is sky130's)."""
    from .analysis.ron import solve_with_diffusion
    if f.pdk != "sky130A":
        raise ValueError("ron_sd: the diffusion model is sky130A's; use ron_metal on %s" % f.pdk)
    lic = {net: sum(f.strips[net], db.Region()) for net in ("S", "D")}
    kind = "p" if f.device.startswith("pfet") else "n"
    res = solve_with_diffusion(f.regions, lic, f.pins, kind, pixel)
    return {"R_S": res["R"]["S"], "R_D": res["R"]["D"], "R_total": res["R"]["S"] + res["R"]["D"],
            "nodes": res["nodes"], "pixel": pixel}


def point(device="nfet_01v8", W=100.0, w_finger=5.0, l=0.15, bus_w=2.0, bus_metals=("met2",), pixel=0.1,
          pdk="sky130A", wiring=False, rows=1, grid_w=0.0, tiles=1):
    """Ron, area and the figures of merit of the metallised finger FET, as ``sweep.point`` gives them for HW_FET.
    Ron and Qg are at the device's gate drive (``sweep.gate_drive``: 1.8 V on sky130A, 3.3 or 5 V on gf180mcuD).
    ``wiring``: Qg also counts the gate wiring's capacitance, extracted with kpex (``qg.add_wiring``)."""
    from .analysis.sweep import channel, gate_drive
    f = build(device, W, w_finger, l, bus_w, bus_metals, pdk, tiles=tiles, rows=rows, grid_w=grid_w)
    r_ch, q = channel(device, l, pdk=pdk)
    rm = ron_metal(f, pixel)
    ron = r_ch / f.W + rm["R_metal"] + rm["R_contacts"]
    qg = q * f.W * 1e-6
    row = {"W_um": f.W, "nf": f.nf, "w_finger": f.w_finger, "area_um2": f.area_um2, "W_per_area": f.W / f.area_um2,
           "R_ch": r_ch / f.W, "R_metal": rm["R_metal"], "R_contacts": rm["R_contacts"], "Ron": ron, "Qg_nC": qg,
           "Ron_area_mohm_mm2": ron * 1e3 * f.area_um2 * 1e-6, "Ron_Qg_mohm_nC": ron * 1e3 * qg,
           "bus_w": bus_w, "bus_metals": ",".join(bus_metals), "pdk": pdk, "rows": f.rows, "vgs": gate_drive(device, pdk)}
    if wiring:
        from .analysis.qg import add_wiring
        add_wiring(row, f.layout, pdk, row["vgs"])
    return row
