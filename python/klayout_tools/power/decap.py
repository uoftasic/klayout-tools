"""DECAP: one decoupling capacitor of the schematic (m copies of a transistor or a MIM capacitor) as one block with
its supply straps (roadmap GEN-3, the schematic-first part).

The schematic draws the decap as usual: a transistor with its gate on one supply and its source, drain and body on
the other, or a MIM capacitor, with ``m`` copies. ``draw`` makes them one cell with two pins, so LVS compares the
same devices as the schematic has and nothing is added to it.

    from klayout_tools.power import decap
    f = decap.draw(layout, cell, "nfet_01v8", w=5, l=4, m=40)          # pins G and S (source, drain and body)
    f = decap.draw(layout, cell, "cap_mim_m3_1", w=10, l=10, m=12)     # pins P (top plate) and M
    f.C_fF, f.rows, f.cols, f.bbox

**Transistors** are Magic's multi-finger cell, ``rows`` of it stacked with each guard ring's bottom side on the top
side of the one below. Both engines add up the W of parallel transistors with one L, so the fingers are cut anew: the
total W (w x m) is kept exactly, L as it is, and the finger width is chosen for the shape asked for (``plan_mos``).
On the first metal every source and drain strip runs down to a bar on the ring's bottom side, and every gate up to a
bar above the fingers; so the second metal only carries a comb: S and G stripes of ``strap_w`` along the fingers,
each dropping vias on its own net's bars in every row, joined by the S bus at the bottom and the G bus at the top.
Nothing is drawn above the second metal: a MIM capacitor or wires can go over the block.

**MIM capacitors** are compared unit by unit in both engines, so the units stay as the schematic has them and only
their arrangement is free (``plan_mim``); the last row may be short. The bottom plates are one sheet, in banks where
the PDK limits the capacitor area on one plate (gf180mcuD: 10 000 um2). On the metal above the capacitor each column's
top plates join into a stripe up to the P bus, and its bottom-plate strips into one down to the M bus.

The capacitance reported is the PDK's typical value (``DECAP`` in the rule table, within 2 % of ngspice): for a
transistor that of its gate with the channel on, at the full supply. Below the threshold it falls to about half: the
standard and high-threshold sky130A pFETs are there at 0.9 V already, the low-threshold ones are not. ``esr`` estimates
the series resistance.
"""

import functools
import math
from dataclasses import dataclass

import klayout.db as db

from klayout_tools import pdk as pdk_rules

from . import finger

LIBRARY = {"sky130A": "sky130_magic", "gf180mcuD": "gf180mcu_magic"}         # the device cells
TOOLS = {"sky130A": "sky130_tools", "gf180mcuD": "gf180mcu_tools"}           # the DECAP PCell
FINGER_W = 10.0          # um, the finger width aimed at when none is given
W_STEP = 0.01            # um: Magic's cells round W to this
MAX_FINGERS = 400        # in one Magic cell
MAX_SIDE = 2000.0        # um: a block larger than this is a mistake in w, l or m
STRAP_W, BUS_W = 1.0, 2.0
EMPTY_W = 10.0           # the widest metal over an empty place of a MIM block: under the PDKs' slotting widths
# what Magic's cell is asked for: a ring all round, the gates contacted at the top only
_MOS = {"sky130A": {"guard": 1, "conn_gates": 1, "topc": 1, "botc": 0},
        "gf180mcuD": {"guard": 1, "full_metal": 0, "topc": 1, "botc": 0, "gtc": 1, "gbc": 1}}


class DecapError(ValueError):
    """``param``: the parameter to blame."""

    def __init__(self, text, param="w"):
        super().__init__(text)
        self.param = param


@dataclass
class Decap:
    device: str
    kind: str                # "mos" or "mim"
    rows: int
    cols: int                # fingers in a row, or units in a row (the last may have fewer)
    unit_w: float            # a finger's W, or the unit's w
    l: float
    C_fF: float
    bbox: object
    pins: tuple              # (the pin on the top plate or the gate, the other)
    empty: int = 0           # places of the last row left empty

    @property
    def area_um2(self):
        return self.bbox.width() * self.bbox.height()


def devices(pdk, kind=None):
    """The device names ``draw`` takes on ``pdk``: transistors, then MIM capacitors."""
    d = pdk_rules.get(pdk).decap
    return [n for k in ("mos", "mim") if kind in (None, k) for n in d.get(k, {})]


def kind_of(device, pdk):
    d = pdk_rules.get(pdk).decap
    return next((k for k in ("mos", "mim") if device in d.get(k, {})), None)


def pins(device, pdk):
    """(the pin on the gate or the top plate, the other pin)."""
    return ("G", "S") if kind_of(device, pdk) == "mos" else ("P", "M")


def capacitance(device, w, l, m=1, pdk="sky130A"):
    """Typical capacitance, fF, of ``m`` copies of w x l um (see the module's notes)."""
    d = pdk_rules.get(pdk).decap
    if device in d["mos"]:
        area, edge = d["mos"][device]
        return (area * w * l + edge * w) * m
    area, edge = d["mim"][device]
    return (area * w * l + edge * 2 * (w + l)) * m


# -- shared helpers ---------------------------------------------------------------------------------------------
def _up(v, grid):
    return round(math.ceil(round(v / grid, 4)) * grid, 6)


def _near(v, grid):
    return round(round(v / grid) * grid, 6)


def _box(cell, layer, x0, y0, x1, y1):
    cell.shapes(layer).insert(db.DBox(x0, y0, x1, y1))


def _cuts(cell, layer, box, size, space, grid, array_space=None):
    """The most cuts that fit in ``box``, centred on the grid; ``array_space``: the spacing of arrays of 4 x 4 and
    more, where the PDK has one. Returns how many."""
    def fit(span, s):
        return max(0, int(math.floor((span + s) / (size + s) + 1e-6)))
    nx, ny = fit(box.width(), space), fit(box.height(), space)
    if array_space and nx >= 4 and ny >= 4:
        space = array_space
        nx, ny = fit(box.width(), space), fit(box.height(), space)
    if not nx or not ny:
        return 0
    x0 = box.left + math.floor((box.width() - nx * size - (nx - 1) * space) / 2 / grid + 1e-6) * grid
    y0 = box.bottom + math.floor((box.height() - ny * size - (ny - 1) * space) / 2 / grid + 1e-6) * grid
    for i in range(nx):
        for j in range(ny):
            x, y = x0 + i * (size + space), y0 + j * (size + space)
            _box(cell, layer, x, y, x + size, y + size)
    return nx * ny


def _boxes(ly, cell, ld):
    return [p.bbox().to_dtype(ly.dbu) for p in db.Region(cell.begin_shapes_rec(ly.layer(*ld))).merged().each()]


def _label(top, ly, T, metal, text, at):
    top.shapes(ly.layer(*T.label[metal])).insert(db.DText(text, db.DTrans(at.x, at.y)))


def _magic(ly, device, pdk, params):
    cell = ly.create_cell(pdk_rules.get(pdk).model_prefix + device, LIBRARY[pdk], params)
    if cell is None:
        raise DecapError("%s is not registered" % LIBRARY[pdk], "device")
    return cell


# -- transistors --------------------------------------------------------------------------------------------------
def _mos_cell(ly, device, wf, l, nf, pdk):
    """Magic's cell of ``nf`` fingers of ``wf`` x ``l``, checked: Magic draws the nearest size it can."""
    T = pdk_rules.get(pdk)
    both = device in T.decap.get("both_ends", ())
    cell = _magic(ly, device, pdk, dict(_MOS[pdk], w=wf, l=l, nf=nf, botc=int(both)))
    diff, poly = T.gate
    gates = (db.Region(cell.begin_shapes_rec(ly.layer(*T.layer(diff))))
             & db.Region(cell.begin_shapes_rec(ly.layer(*T.layer(poly))))).merged()
    got = sorted({(round(g.bbox().width() * ly.dbu, 3), round(g.bbox().height() * ly.dbu, 3)) for g in gates.each()})
    if len(got) == 1 and abs(got[0][0] - l) > 1e-3:
        raise DecapError("L %g um: Magic draws %s at L %g um here" % (l, device, got[0][0]), "l")
    if got != [(round(l, 3), round(wf, 3))] or gates.count() != nf:
        raise DecapError("Magic drew %d gates of %s um for %s, not %d of W %g, L %g" % (
            gates.count(), ", ".join("W %g, L %g" % (h, w) for w, h in got) or "no size", device, nf, wf, l), "l")
    return cell


def _rings(ly, cell, T):
    """(outer box, hole box) of the guard ring's tap."""
    layer = "tap" if "tap" in T.layers else T.gate[0]
    for p in db.Region(cell.begin_shapes_rec(ly.layer(*T.layer(layer)))).merged().each():
        if p.holes():
            return p.bbox().to_dtype(ly.dbu), db.Polygon(list(p.each_point_hole(0))).bbox().to_dtype(ly.dbu)
    raise DecapError("no guard ring in %s" % cell.name, "device")


@functools.lru_cache(maxsize=64)
def _mos_frame(device, l, pdk):
    """(pitch of the fingers, cell width less pitch x fingers, row pitch less the finger's W), um, from one cell."""
    T = pdk_rules.get(pdk)
    ly = db.Layout()
    ly.dbu = 0.001
    outer, hole = zip(*(_rings(ly, _mos_cell(ly, device, 2.0, l, n, pdk), T) for n in (1, 2)))
    pitch = outer[1].width() - outer[0].width()
    return pitch, outer[0].width() - pitch, outer[0].height() - (hole[0].bottom - outer[0].bottom) - 2.0


def _finger_range(device, pdk):
    """(narrowest, widest) finger, um: the PDK's smallest W, and twice its tap distance less the way to the ring."""
    T = pdk_rules.get(pdk)
    hv = "g5v0" in device or "06v0" in device
    lu = T.um("lu_max_mv") if hv and "lu_max_mv" in T.rules else T.um("lu_max")
    return finger.w_finger_min(device, pdk), 2 * (lu - 1.0)


def plan_mos(device, w, l, m, pdk="sky130A", finger_w=0.0, rows=0, aspect=1.0):
    """(rows, fingers per row, finger W) that keep the total W (w x m) exactly, every finger on Magic's ``W_STEP``.
    ``finger_w``: about this (0: about ``FINGER_W``); ``rows``: exactly this many (0: the number that brings the
    block's width over height closest to ``aspect``)."""
    total = int(round(w * m / W_STEP))
    if abs(total * W_STEP - w * m) > 1e-6:
        raise DecapError("W %g um x %d is not a multiple of %g um" % (w, m, W_STEP), "w")
    lo, hi = _finger_range(device, pdk)
    if finger_w and not lo - 1e-9 <= finger_w <= hi + 1e-9:
        raise DecapError("fingers of %g um: %g to %g for %s (a tap must be near all of the diffusion)" % (
            finger_w, lo, hi, device), "finger_w")
    pitch, dx, dy = _mos_frame(device, l, pdk)
    aim = finger_w or min(FINGER_W, max(lo, total * W_STEP))
    best = None
    fingers = range(max(1, math.ceil(total * W_STEP / hi - 1e-9)), int(total * W_STEP / lo + 1e-9) + 1)
    for n in fingers:
        if total % n:
            continue
        wf = total // n * W_STEP
        for r in ((rows,) if rows else _divisors(n)):
            cols = n // r
            if n % r or cols > MAX_FINGERS or _too_many(device, wf, l, cols, pdk):
                continue
            shape = (cols * pitch + dx) / (r * (wf + dy))
            # the shape when it is free, and the finger width: 2x off in either costs the same
            cost = (0 if rows else abs(math.log(shape / aspect))) + abs(math.log(wf / aim))
            if best is None or cost < best[0] - 1e-9:
                best = (cost, r, cols, round(wf, 6))
    if best is None:
        raise DecapError("no fingers of %g to %g um in steps of %g um make W %g um%s" % (
            lo, hi, W_STEP, w * m, " in %d rows" % rows if rows else ""), "rows" if rows else "w")
    return best[1:]


def _divisors(n):
    out = set()
    for k in range(1, int(math.isqrt(n)) + 1):
        if n % k == 0:
            out |= {k, n // k}
    return sorted(out)


def _too_many(device, wf, l, nf, pdk):
    """Whether Magic's cell would draw fewer fingers than asked (gf180mcuD)."""
    if pdk != "gf180mcuD":
        return False
    most = finger.gf180_max_nf(wf, l, pdk_rules.get(pdk))
    return most is not None and nf > most


def _draw_mos(ly, top, device, w, l, m, pdk, finger_w, rows, aspect, strap_w, bus_w, labels):
    T = pdk_rules.get(pdk)
    grid = T.grid
    G = pdk_rules.GENERIC_LAYERS[pdk]
    m1, v1, m2 = G["met1"], G["via"], G["met2"]
    L = {n: ly.layer(*T.layer(n)) for n in (m1, v1, m2)}
    rows, cols, wf = plan_mos(device, w, l, m, pdk, finger_w, rows, aspect)
    row = ly.create_cell("DECAP_ROW")
    row.insert(db.CellInstArray(_mos_cell(ly, device, wf, l, cols, pdk).cell_index(), db.Trans()))
    row.flatten(-1, True)
    outer, hole = _rings(ly, row, T)
    side = hole.bottom - outer.bottom
    diff = (db.Region(row.begin_shapes_rec(ly.layer(*T.layer(T.gate[0])))) & db.Region(hole.to_itype(ly.dbu))).bbox()
    diff = diff.to_dtype(ly.dbu)
    metal = _boxes(ly, row, T.layer(m1))
    lower = [b for b in metal if b.inside(hole) and b.top < diff.bottom]
    if lower:                           # gate pads at the bottom end: their poly stays, the S strips pass there
        _erase(ly, row, T, (m1, "contact"), lower)
        metal = [b for b in metal if b not in lower]
    strips = [b for b in metal if b.inside(hole) and b.center().y < diff.top]
    pads = [b for b in metal if b.inside(hole) and b.bottom > diff.center().y and b not in strips]
    if len(strips) != cols + 1 or not pads:
        raise DecapError("Magic's %s has %d source/drain strips and %d gate pads for %d fingers" % (
            device, len(strips), len(pads), cols), "device")

    # bars on the first metal, high enough for a via: S on the ring's bottom side, G above the fingers, as high as
    # the spacing to the next row's S bar allows
    cut, enc = T.um(v1), T.um(v1 + "_enc")
    enc_end = T.um(v1 + "_enc1") if v1 + "_enc1" in T.rules else enc
    if v1 + "_enc_side" in T.rules:
        enc = T.um(v1 + "_enc_side")                 # a bar runs on past its cuts
    space = T.um(m1 + "_s")
    high = _up(cut + 2 * enc, 2 * grid)
    step = _near(outer.height() - side, grid)
    y = max(_near(outer.bottom + side / 2 - high / 2, grid), _up(max(b.top for b in pads) + space - step, grid))
    bar = db.DBox(outer.left, y, outer.right, _near(y + high, grid))
    y = _near(bar.bottom + step - space, grid)
    gate = db.DBox(min([_up(hole.left + space, grid)] + [b.left for b in pads]),
                   min(_near(y - high, grid), min(b.bottom for b in pads)),
                   max([_near(hole.right - space - grid / 2, grid)] + [b.right for b in pads]), y)
    limit = math.floor((gate.bottom - space) / grid + 1e-6) * grid
    _trim(ly, row, T, m1, strips, limit)
    for b in strips:
        _box(row, L[m1], b.left, bar.bottom, b.right, min(b.top, limit) - 0.01)
    _box(row, L[m1], bar.left, bar.bottom, bar.right, bar.top)
    _box(row, L[m1], gate.left, gate.bottom, gate.right, gate.top)
    if "li" in T.layers:                # the ring's metal is li: contacts to the bar along its bottom side
        _cuts(row, ly.layer(*T.layer("mcon")),
              db.DBox(hole.left, outer.bottom + side / 2 - T.um("mcon") / 2, hole.right,
                      outer.bottom + side / 2 + T.um("mcon") / 2), T.um("mcon"), T.um("mcon_s"), grid)
    else:                               # its sides' metal joined to this bar and the next row's
        for b in metal:
            if not b.inside(hole) and b.height() > hole.height() / 2:
                _box(row, L[m1], b.left, bar.bottom, b.right, max(b.top, bar.bottom + step))

    # the second metal's comb
    gap = T.um(m2 + "_s_wide")
    lo, hi = gate.left, gate.right
    n = max(2, int((hi - lo + gap) / (strap_w + gap) + 1e-6))
    sw = strap_w
    if n * sw + (n - 1) * gap > hi - lo + 1e-6:
        sw = math.floor((hi - lo - gap) / 2 / grid + 1e-6) * grid
        least = _up(max(T.um(m2 + "_w"), cut + 2 * enc_end), grid)
        if sw < least - 1e-9:
            raise DecapError("the block is %g um wide: no room for two straps of %g um" % (hi - lo, least), "rows")
    x = _near((lo + hi) / 2 - (n * sw + (n - 1) * gap) / 2, grid)
    stripes = [(("S", "G")[k % 2], _near(x + k * (sw + gap), grid)) for k in range(n)]
    for net, x0 in stripes:
        b = bar if net == "S" else gate
        y = _near(b.center().y - cut / 2, grid)
        _cuts(row, L[v1], db.DBox(x0 + enc_end, y, x0 + sw - enc_end, y + cut), cut, T.um(v1 + "_s"), grid)
    top.insert(db.CellInstArray(row.cell_index(), db.Trans(), db.Vector(0, int(round(step / ly.dbu))), db.Vector(),
                                rows, 1))
    y_top = (rows - 1) * step
    past = cut / 2 + enc_end                 # a stripe's end past its last via row's centre
    s_end, g_end = _up(bar.center().y + y_top + past, grid), _near(gate.center().y - past - grid, grid)
    low = min(outer.bottom, math.floor((bar.center().y - past) / grid + 1e-6) * grid)     # below the first via row
    y = min(_near(low + bus_w, grid), _near(g_end - gap, grid))
    s_bus = db.DBox(outer.left, y - bus_w, outer.right, y)
    y = max(_near(outer.top + y_top - bus_w, grid), _up(max(s_end, s_bus.top) + gap, grid))
    g_bus = db.DBox(outer.left, y, outer.right, y + bus_w)
    for net, x0 in stripes:
        y0, y1 = (s_bus.bottom, s_end) if net == "S" else (g_end, g_bus.top)
        _box(top, L[m2], x0, y0, x0 + sw, y1)
    for net, bus in (("S", s_bus), ("G", g_bus)):
        _box(top, L[m2], bus.left, bus.bottom, bus.right, bus.top)
        if labels:
            _label(top, ly, T, m2, net, bus.center())
    return Decap(device, "mos", rows, cols, wf, l, capacitance(device, w, l, m, pdk), top.dbbox(), ("G", "S"))


def _erase(ly, row, T, layers, boxes):
    """Remove the shapes of ``layers`` in ``boxes``."""
    area = db.Region()
    for b in boxes:
        area.insert(b.to_itype(ly.dbu))
    for n in layers:
        layer = ly.layer(*T.layer(n))
        rest = db.Region(row.begin_shapes_rec(layer)) - area
        row.shapes(layer).clear()
        row.shapes(layer).insert(rest)


def _trim(ly, row, T, m1, strips, limit):
    """Strips that come too close to the gate bar end at ``limit``, and a contact that would no longer be enclosed
    goes."""
    if all(b.top <= limit + 1e-9 for b in strips):
        return
    layer = ly.layer(*T.layer(m1))
    over = db.Region()
    for b in strips:
        over.insert(db.DBox(b.left - 0.01, limit, b.right + 0.01, b.top + 0.01).to_itype(ly.dbu))
    rest = db.Region(row.begin_shapes_rec(layer)) - over
    row.shapes(layer).clear()
    row.shapes(layer).insert(rest)
    contact = ly.layer(*T.layer("contact"))
    last = limit - T.um(m1 + "_contact_enc")
    for b in strips:
        mine = [s for s in row.shapes(contact).each() if b.contains(s.dbbox().center())]
        gone = [s for s in mine if s.dbbox().top > last + 1e-9]
        if len(gone) == len(mine):
            raise DecapError("fingers of %g um are too short for a source/drain contact here" % b.height(),
                             "finger_w")
        for s in gone:
            row.shapes(contact).erase(s)


# -- MIM capacitors -----------------------------------------------------------------------------------------------
@dataclass
class _Mim:
    """A MIM unit's parts, um, in its cell's coordinates."""
    cap: object              # the capacitor layer
    plate: object            # the bottom plate (lower metal)
    top: object              # the top plate's upper metal
    strip: object            # the bottom plate's strip on the upper metal
    cuts: object             # the cuts of that strip, all together
    lower: str
    cut: str
    upper: str
    layer: str               # the capacitor layer's name


def _mim_unit(ly, cell, T):
    for cut, layer in T.cut_out:
        if layer not in T.mim_keepout or layer not in T.layers:
            continue
        caps = _boxes(ly, cell, T.layer(layer))
        if len(caps) != 1:
            continue
        lower, upper = next((a, b) for a, c, b in T.connect if c == cut)
        plate, = _boxes(ly, cell, T.layer(lower))
        up = _boxes(ly, cell, T.layer(upper))
        top = next(b for b in up if b.overlaps(caps[0]))
        strip = next(b for b in up if not b.overlaps(caps[0]))
        cuts = db.DBox()
        for b in _boxes(ly, cell, T.layer(cut)):
            if b.inside(strip):
                cuts += b
        return _Mim(caps[0], plate, top, strip, cuts, lower, cut, upper, layer)
    raise DecapError("%s has no single MIM capacitor" % cell.name, "device")


def _mim_cell(ly, device, w, l, pdk):
    T = pdk_rules.get(pdk)
    cell = _magic(ly, device, pdk, {"w": w, "l": l})
    u = _mim_unit(ly, cell, T)
    if abs(u.cap.width() - w) > 1e-6 or abs(u.cap.height() - l) > 1e-6:
        raise DecapError("Magic draws %s at %g x %g um, not %g x %g" % (device, u.cap.width(), u.cap.height(), w, l),
                         "w" if abs(u.cap.width() - w) > 1e-6 else "l")
    return cell, u


def _mim_pitch(u, T):
    """(column pitch, row pitch) of units on one bottom plate; a plate never ends up under the next capacitor."""
    wide = T.um(u.upper + "_s_wide") if u.upper + "_s_wide" in T.rules else T.um(u.upper + "_s")
    cap_s = T.um({"capm": "capm_s", "cap2m": "cap2m_s", "fusetop": "fusetop_s"}[u.layer])
    px = max(u.plate.width(), u.strip.right - u.top.left + wide, u.cap.width() + cap_s)
    return _up(px, T.grid), _up(max(u.plate.height(), u.cap.height() + cap_s), T.grid)


def plan_mim(device, w, l, m, pdk="sky130A", rows=0, aspect=1.0):
    """(rows, units per row): ``rows`` as given, or the number that brings the block's width over height closest to
    ``aspect``; the last row may be short."""
    T = pdk_rules.get(pdk)
    ly = db.Layout()
    ly.dbu = 0.001
    px, py = _mim_pitch(_mim_cell(ly, device, w, l, pdk)[1], T)
    if rows > m:
        raise DecapError("%d rows for %d units" % (rows, m), "rows")
    if rows:
        cols = -(-m // rows)
        if (rows - 1) * cols >= m:
            raise DecapError("%d units don't fill %d rows: %d rows of %d" % (m, rows, -(-m // cols), cols), "rows")
        return rows, cols

    def cost(cols):
        r = -(-m // cols)
        return abs(math.log(cols * px / (r * py) / aspect)) + (r * cols - m) / m, r * cols
    cols = min(range(1, m + 1), key=cost) if m < 2000 else max(1, round(math.sqrt(m * aspect * py / px)))
    return -(-m // cols), cols


def _banks(count, per):
    """The bank each of ``count`` columns (rows) belongs to, ``per`` in a bank."""
    return [k // per for k in range(count)]


def _draw_mim(ly, top, device, w, l, m, pdk, rows, aspect, bus_w, labels):
    T = pdk_rules.get(pdk)
    grid = T.grid
    rows, cols = plan_mim(device, w, l, m, pdk, rows, aspect)
    cell, u = _mim_cell(ly, device, w, l, pdk)
    px, py = _mim_pitch(u, T)
    # banks of units on one bottom plate: whole columns when a column is within the PDK's limit
    limit = T.decap.get("mim_common")
    bank_rows, bank_cols = rows, cols
    if limit and w * l * m > limit:
        most = max(1, int(limit / (w * l) + 1e-9))
        bank_rows = rows if rows <= most else most
        bank_cols = max(1, most // bank_rows)
    # the shared plates a little larger where the cuts of one unit's strip are near the next unit's capacitor
    near = T.um("fusetop_via4_enc") if u.layer == "fusetop" else 0.0
    grow = _up(max(0.0, near - min(u.plate.right - u.cuts.right, u.plate.top - u.cuts.top,
                                   u.cuts.bottom - u.plate.bottom)), grid)
    plate = u.plate.enlarged(grow, grow)
    gap = T.um("fusetop_bottom_s") + 2 * grow if limit else 0.0
    bx, by = _banks(cols, bank_cols), _banks(rows, bank_rows)
    xs = [_near(k * px + bx[k] * gap, grid) for k in range(cols)]
    ys = [_near(k * py + by[k] * gap, grid) for k in range(rows)]
    last = m - (rows - 1) * cols                         # units in the top row
    L = {n: ly.layer(*T.layer(n)) for n in (u.lower, u.cut, u.upper)}
    for r, y in enumerate(ys):
        for x in xs[:last if r == rows - 1 else cols]:
            top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(x, y)))

    wide = T.um(u.upper + "_s_wide") if u.upper + "_s_wide" in T.rules else T.um(u.upper + "_s")
    left, right = xs[0] + min(plate.left, u.top.left), xs[-1] + max(plate.right, u.strip.right)
    height = ys[-1]
    # the M bus under the first row, the P bus over the last one
    m_top = math.floor((min(u.top.bottom, u.strip.bottom) - wide) / grid + 1e-6) * grid
    p_bot = _up(height + max(u.top.top, u.strip.top) + wide, grid)
    m_bus, p_bus = db.DBox(left, m_top - bus_w, right, m_top), db.DBox(left, p_bot, right, p_bot + bus_w)
    for k, x in enumerate(xs):
        up = ys[-1 if k < last or rows == 1 else -2]
        _box(top, L[u.upper], x + u.top.left, u.top.bottom, x + u.top.right, up + u.top.top)
        half = u.top.width() / 2 if up == ys[-1] else min(u.top.width() / 2, EMPTY_W / 2)
        c = _near(x + u.top.center().x, grid)            # on to the bus, narrower over an empty place
        _box(top, L[u.upper], _up(c - half, grid), up + u.top.bottom, _near(c + half, grid), p_bus.top)
        _box(top, L[u.upper], x + u.strip.left, m_bus.bottom, x + u.strip.right, up + u.strip.top)
    for bus in (m_bus, p_bus):
        _box(top, L[u.upper], bus.left, bus.bottom, bus.right, bus.top)
    # the bottom plates: one sheet per bank; the lowest reach under the M bus and take cuts from it
    enc = max(T.um(e) for lo, c, *es in T.stack if c == u.cut for e in es)
    enc = max(enc, near)
    clear = T.um({"capm": "capm_via3_s", "cap2m": "cap2m_via4_s", "fusetop": "fusetop_via4_s"}[u.layer])
    cut_top = min(m_bus.top - enc, u.cap.bottom - clear)
    for bc in range(bx[-1] + 1):
        cs = [k for k in range(cols) if bx[k] == bc]
        for br in range(by[-1] + 1):
            rs = [k for k in range(rows) if by[k] == br]
            short = [k for k in cs if k < last] if rs[-1] == rows - 1 else cs
            if len(short) < len(cs):                     # no plate under the last row's empty places
                if short:
                    _box(top, L[u.lower], xs[short[0]] + plate.left, ys[rs[0]] + plate.bottom,
                         xs[short[-1]] + plate.right, ys[-1] + plate.top)
                rs = rs[:-1]
            if not rs:
                continue
            x0, x1 = xs[cs[0]] + plate.left, xs[cs[-1]] + plate.right
            y0, y1 = ys[rs[0]] + plate.bottom, ys[rs[-1]] + plate.top
            if br == 0:
                y0 = min(y0, m_bus.bottom)
                _cuts(top, L[u.cut], db.DBox(x0 + enc, m_bus.bottom + enc, min(x1, m_bus.right) - enc, cut_top),
                      T.um(u.cut), T.um(u.cut + "_s"), grid,
                      T.um(u.cut + "_s_array") if u.cut + "_s_array" in T.rules else None)
            _box(top, L[u.lower], x0, y0, x1, y1)
    if labels:
        _label(top, ly, T, u.upper, "P", p_bus.center())
        _label(top, ly, T, u.upper, "M", m_bus.center())
    return Decap(device, "mim", rows, cols, w, l, capacitance(device, w, l, m, pdk), top.dbbox(), ("P", "M"),
                 rows * cols - m)


# -- the block ----------------------------------------------------------------------------------------------------
def check(device, w, l, m, pdk="sky130A", finger_w=0.0, rows=0, aspect=1.0, strap_w=STRAP_W, bus_w=BUS_W):
    """Raise DecapError for values out of range, without drawing."""
    T = pdk_rules.get(pdk)
    kind = kind_of(device, pdk)
    if kind is None:
        raise DecapError("%s: no decap of this device on %s (%s)" % (device, pdk, ", ".join(devices(pdk))), "device")
    for name, v in (("w", w), ("l", l)):
        if v <= 0:
            raise DecapError("%s must be more than 0" % name, name)
    if m < 1:
        raise DecapError("m must be at least 1", "m")
    if rows < 0:
        raise DecapError("rows must be 0 (automatic) or more", "rows")
    if not 0.05 <= aspect <= 20:
        raise DecapError("width over height must be 0.05 to 20", "aspect")
    if w * l * m > MAX_SIDE ** 2:
        raise DecapError("%d x %g x %g um is over %g um a side" % (m, w, l, MAX_SIDE), "m")
    G = pdk_rules.GENERIC_LAYERS[pdk]
    metal = G["met2"] if kind == "mos" else T.mim_top[T.model_prefix + device]
    least = T.um(metal + "_w")
    if kind == "mim":
        cut = next(c for a, c, b in T.connect if b == metal)
        least = T.um(cut) + 2 * max(T.um(e) for lo, c, *es in T.stack if c == cut for e in es)
    least = _up(max(least, T.um(metal + "_w"), 0.5), 0.1)
    most = 10.0 if kind == "mim" else 4.0
    if not least - 1e-9 <= bus_w <= most + 1e-9:
        raise DecapError("buses of %g um: %g to %g on %s" % (bus_w, least, most, metal), "bus_w")
    if kind == "mos" and not 0.4 - 1e-9 <= strap_w <= 4.0 + 1e-9:
        raise DecapError("straps of %g um: 0.4 to 4" % strap_w, "strap_w")


def refusal(entry, nodes, pdk):
    """Why the schematic device of device map entry ``entry`` on ``nodes`` (its nets, in the entry's terminal order)
    is not drawn as a DECAP, or ""."""
    device = entry["cell"][len(pdk_rules.get(pdk).model_prefix):]
    kind = kind_of(device, pdk)
    if kind is None:
        return "no decap of %s (%s)" % (device, ", ".join(devices(pdk)))
    if kind == "mos":
        nets = dict(zip(entry["terminals"], nodes))
        if len({nets[t].lower() for t in "DSB"}) > 1:
            return "its source, drain and body are not one net (%s)" % ", ".join("%s %s" % (t, nets[t]) for t in "SDB")
        if nets["G"].lower() == nets["S"].lower():
            return "its gate is on its source, drain and body's net"
    return ""


def override(entry, nodes, pdk):
    """The sidecar override (``schematic.importer.plan``) that draws a schematic device as one DECAP, its m copies
    inside. ``entry``, ``nodes``: as for ``refusal``, whose reason is raised as DecapError."""
    why = refusal(entry, nodes, pdk)
    if why:
        raise DecapError(why, "device")
    device = entry["cell"][len(pdk_rules.get(pdk).model_prefix):]
    out = {"library": TOOLS[pdk], "cell": "DECAP", "kind": "labels", "fixed": {"device": device}}
    if kind_of(device, pdk) == "mos":
        return dict(out, terminals=["S" if t in "DSB" else t for t in entry["terminals"]],
                    params={"w": "W", "l": "L", "m": "m"})
    return dict(out, terminals=list(entry["terminals"]), params=dict(entry["params"], m="m"),
                limits=entry["limits"])


def draw(ly, top, device="nfet_01v8", w=5.0, l=4.0, m=4, pdk="sky130A", finger_w=0.0, rows=0, aspect=1.0,
         strap_w=STRAP_W, bus_w=BUS_W, labels=True):
    """Draw the decap into ``top``; returns its ``Decap``. ``w``, ``l``, ``m`` as in the schematic (a transistor's
    ``w`` over all its fingers). ``rows``, ``aspect`` (width over height) and, for transistors, ``finger_w`` set the
    shape; ``strap_w`` (transistors) and ``bus_w`` the metal. DecapError when it can't be drawn."""
    check(device, w, l, m, pdk, finger_w, rows, aspect, strap_w, bus_w)
    if kind_of(device, pdk) == "mos":
        return _draw_mos(ly, top, device, w, l, m, pdk, finger_w, rows, aspect, strap_w, bus_w, labels)
    return _draw_mim(ly, top, device, w, l, m, pdk, rows, aspect, bus_w, labels)


def build(device="nfet_01v8", w=5.0, l=4.0, m=4, pdk="sky130A", **kw):
    """``draw`` into a new layout: (layout, cell, Decap). Needs klayout_magic_pcells registered."""
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("DECAP")
    return ly, top, draw(ly, top, device, w, l, m, pdk, **kw)


def esr(ly, top, f, pdk="sky130A", pixel=None):
    """The series resistance of a drawn decap ``f`` (in ``top``) at low frequency, ohm, between the middles of its
    two buses: {"R_metal", "R_contacts", "R_channel", "R_gate", "ESR"}. The straps and plates (the network solve of
    ``power.analysis.ron``, the current taken evenly over the contacts or the plates), the source and drain contacts,
    the channel (each finger's L between two strips: 1/12 of its resistance, from ngspice) and the gate poly
    (contacted at one end: 1/3). An estimate: nothing for the wires to the block. ``pixel``: of the solve, um (default
    0.1 for a transistor block, 0.25 for a MIM block, whose metal is wider); the time grows with the block's area in
    pixels."""
    from .analysis import ron
    T = pdk_rules.get(pdk)
    tech = ron.tech(pdk)
    pixel = pixel or (0.1 if f.kind == "mos" else 0.25)
    region = lambda n: db.Region(top.begin_shapes_rec(ly.layer(*T.layer(n)))).merged()  # noqa: E731
    regions = {n: region(n) for n, _ in tech["metals"] if n in T.layers}
    regions.update({c[0]: region(c[0]) for c in tech["cuts"]})
    regions = {n: r for n, r in regions.items() if not r.is_empty()}
    out = {"R_contacts": 0.0, "R_channel": 0.0, "R_gate": 0.0}
    if f.kind == "mos":
        sd = tech["sd_contact"]
        contact = region(sd["layer"])
        on_diff = contact & (region(T.gate[0]) - region(T.gate[1]))
        ring = region("tap") if "tap" in T.layers else region(T.gate[0]).with_holes(1, None)
        sites = {"S": on_diff - ring, "G": contact & region(T.gate[1])}
        sites = {net: [(sd["inject"], r)] for net, r in sites.items()}
        metal = pdk_rules.GENERIC_LAYERS[pdk]["met2"]
        from .analysis.sweep import channel_resistance
        hv = "g5v0" in f.device or "06v0" in f.device
        r_ch = channel_resistance(f.device, f.l, 5.0 if hv else None, pdk=pdk,
                                  element="X" if pdk == "gf180mcuD" else None)
        n = f.rows * f.cols
        kind = "p" if f.device.startswith("pfet") else "n"
        out["R_contacts"] = sd[kind] / sites["S"][0][1].count()
        out["R_channel"] = r_ch / (n * f.unit_w) / 12
        out["R_gate"] = T.decap["poly"] * f.unit_w / f.l / 3 / n
    else:
        cut, layer = next((c, k) for c, k in T.cut_out if k in T.mim_keepout and not region(k).is_empty())
        lower, metal = next((a, b) for a, c, b in T.connect if c == cut)
        cap = region(layer)
        sites = {"P": [(metal, regions[cut] & cap)], "M": [(lower, cap)]}
        regions[cut] = regions[cut] - cap                # these land on the capacitor, not on the plate below
    ends = {}
    for sh in top.shapes(ly.layer(*T.label[metal])).each():
        if sh.is_text() and sh.text.string in f.pins:    # the pin: a small square at the label
            x, y = sh.dtext.x, sh.dtext.y
            pad = db.DBox(x - 0.25, y - 0.25, x + 0.25, y + 0.25).to_itype(ly.dbu)
            ends[sh.text.string] = [(metal, db.Region(pad))]
    res = ron.solve(regions, sites, ends, pixel=pixel, dbu=ly.dbu, tech=tech)
    out["R_metal"] = sum(res["R"].values())
    out["ESR"] = sum(out.values())
    return out


def summary(f):
    """One line: what was drawn, its size and capacitance."""
    what = ("%d rows of %d fingers, %g x %g um each" if f.kind == "mos" else "%d rows of %d units of %g x %g um") % (
        f.rows, f.cols, f.unit_w, f.l)
    if f.empty:
        what += " (%d place%s empty)" % (f.empty, "" if f.empty == 1 else "s")
    return "%s, %.1f x %.1f um, %.3g pF (%.2f fF/um2)" % (what, f.bbox.width(), f.bbox.height(), f.C_fF / 1000,
                                                         f.C_fF / f.area_um2)


@functools.lru_cache(maxsize=64)
def sized(device, w, l, m, pdk="sky130A", **kw):
    """The ``Decap`` these values draw (drawn once, in a scratch layout); DecapError when they can't."""
    return build(device, w, l, m, pdk, **kw)[2]


def described(device, w, l, m, pdk="sky130A", **kw):
    """``summary`` of ``sized``."""
    return summary(sized(device, w, l, m, pdk, **kw))
