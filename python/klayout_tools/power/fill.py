"""Empty area filled with decoupling capacitors, which go to the schematic too (roadmap GEN-3, the layout-first part).

    from klayout_tools.power.fill import Fill
    f = Fill(session, layout, cell, path)                  # a cell linked to an xschem sheet
    f.nets(), f.supplies()                                 # the sheet's nets; its supply and ground, guessed
    blocks = f.plan(db.DBox(0, 0, 200, 120), "nfet_01v8")  # looks only; [Block], the largest first
    report = f.apply(blocks, "VDD", "VSS")                 # the sheet, then the layout

``plan`` takes the free part of the area: what a block draws keeps the rule table's spacing from everything there
(``blocked``), wells and devices from a transistor block, only the metals from a MIM block, which may so lie over
devices. The largest rectangle left gets the block that holds the most capacitance in it (``fit``), and so on.

``apply`` adds one device per block to the sheet (``schematic.sheet``: only adds, proven by xschem's netlist before it
is written), then updates the layout from it as any other change, each new device drawn as the planned DECAP and put in
its place. So the decaps are devices of the schematic like all others: in simulation, in the check and in LVS. Their
pins are left to the router.
"""

import functools
import math
import re
from collections import Counter
from dataclasses import dataclass

import klayout.db as db

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits, sidecar

from . import choice, decap

STEP, UNIT_STEP = 0.05, 0.1  # um: W of a finger, sides of a MIM unit (Magic centres its plates: even steps stay exact)
FINGER = (2.0, 15.0)         # um: the fingers used; a longer one has more gate resistance and saves little more area
UNIT = 20.0                  # um: the largest side of a MIM unit
SIDE = 100.0                 # um: the largest side of a block
GAP = 1.0                    # um round a block, past the spacing rules, for wires
L_MOS = 4.0                  # um
LEAST = 0.1                  # pF: no smaller blocks
COUNT = 10                   # blocks at most
CELLS = 300                  # the search grid, along the longer side
WELLS = ("nwell_s", "nwell_s_diff", "nwell_s_hv", "nwell_s_diff_mv")
VDD = re.compile(r"^(a|d|p|v)*(vdd|vcc|vpwr|vin|vdda|vddd|vpb|vp)", re.I)
VSS = re.compile(r"^(0$|(a|d|p|s)*(vss|gnd|vgnd|vnb|vee|vn$))", re.I)


class FillError(ValueError):
    pass


@dataclass(frozen=True)
class Block:
    device: str
    w: float                 # of one finger or unit, um
    l: float
    m: int                   # fingers or units
    rows: int
    C_fF: float
    box: object              # where it goes, um (DBox)

    @property
    def kw(self):
        """The shape, for ``decap.draw``."""
        return {"finger_w": self.w, "rows": self.rows} if self.finger else {"rows": self.rows}

    @property
    def finger(self):
        return "fet_" in self.device

    def text(self):
        return "%d %s of %g × %g µm in %d row%s" % (self.m, "fingers" if self.finger else "units", self.w, self.l,
                                                   self.rows, "" if self.rows == 1 else "s")


# -- the block for a rectangle ------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=64)
def _frame(device, l, pdk):
    """What a block's outline adds to its fingers or units, from drawn ones, um: (x per column, x once, y per row, y
    once); a transistor's columns are a whole pitch wide."""
    if decap.kind_of(device, pdk) == "mos":
        pitch, _, dy = decap._mos_frame(device, l, pdk)
        cols = max(4, math.ceil(8 / pitch))
        b = decap.sized(device, 5.0, l, cols, pdk, finger_w=5.0, rows=1).bbox
        return pitch, b.width() - cols * pitch, dy, b.height() - 5.0 - dy
    one, four = (decap.sized(device, 10.0, 10.0, m, pdk, rows=r).bbox for m, r in ((1, 1), (4, 2)))
    px, py = four.width() - one.width(), four.height() - one.height()
    return px - 10.0, one.width() - px, py - 10.0, one.height() - py


def _down(v, step=STEP):
    return round(math.floor(v / step + 1e-6) * step, 6)


def unit_range(device, pdk):
    """(smallest, largest) side of a MIM unit, um, from the device map's limits."""
    lim = _entry(device, pdk)[1].get("limits", {})
    lo, hi = (f(lim[k][i] for k in ("w", "l")) if lim else d for i, f, d in ((0, max, 2.0), (1, min, 30.0)))
    return lo, hi


def fit(device, l, width, height, pdk):
    """(w, l, m, rows, C in fF, block width, block height) of the block with the most capacitance in ``width`` x
    ``height`` um, or None. ``l``: a transistor's L; a MIM unit's largest side."""
    T = pdk_rules.get(pdk)
    if width <= 0 or height <= 0:
        return None
    if decap.kind_of(device, pdk) == "mos":
        pitch, x0, dy, y0 = _frame(device, l, pdk)
        cols = min(decap.MAX_FINGERS, int((width - x0) / pitch + 1e-6))
        lo, hi = decap._finger_range(device, pdk)
        lo, hi = max(lo, FINGER[0]), min(hi, FINGER[1])
        rows = max(1, math.ceil((height - y0) / (hi + dy) - 1e-6))
        wf = min(hi, _down((height - y0) / rows - dy))
        if cols < 2 or wf < lo:
            return None
        while cols > 1 and decap._too_many(device, wf, l, cols, pdk):
            cols -= 1
        m = rows * cols
        return wf, l, m, rows, decap.capacitance(device, wf, l, m, pdk), cols * pitch + x0, rows * (wf + dy) + y0
    ex, x0, ey, y0 = _frame(device, 0, pdk)
    lo, hi = unit_range(device, pdk)
    hi = min(hi, l) if l else min(hi, UNIT)
    cols = max(1, math.ceil((width - x0) / (hi + ex) - 1e-6))
    rows = max(1, math.ceil((height - y0) / (hi + ey) - 1e-6))
    w, h = min(hi, _down((width - x0) / cols - ex, UNIT_STEP)), min(hi, _down((height - y0) / rows - ey, UNIT_STEP))
    if w < lo or h < lo:
        return None
    most = T.decap.get("mim_common")                # one bottom plate: the block's outline grows with a second
    while most and w * h * rows * cols > most:
        rows, cols = (rows - 1, cols) if rows >= cols else (rows, cols - 1)
    m = rows * cols
    while w >= lo and h >= lo:                      # gf180mcuD: the last column's side varies a little with w
        one = decap.sized(device, w, h, 1, pdk, rows=1).bbox
        bw, bh = (cols - 1) * (w + ex) + one.width(), (rows - 1) * (h + ey) + one.height()
        if bw <= width + 1e-6 and bh <= height + 1e-6:
            return w, h, m, rows, decap.capacitance(device, w, h, m, pdk), bw, bh
        w = _down(w - UNIT_STEP, UNIT_STEP) if bw > width + 1e-6 else w
        h = _down(h - UNIT_STEP, UNIT_STEP) if bh > height + 1e-6 else h
    return None


# -- the free space -----------------------------------------------------------------------------------------------
def _metals(table):
    return [s[0] for s in table.stack]


def spacings(device, pdk):
    """{layer name: um}: how far the outline of a block of ``device`` stays from the shapes of each layer of the rule
    table."""
    T = pdk_rules.get(pdk)
    metals = _metals(T)

    def space(m):
        return max(T.um(k) for k in (m + "_s", m + "_s_wide") if k in T.rules)
    if decap.kind_of(device, pdk) == "mim":
        cap = next(c for c in T.mim_keepout if T.mim_keepout[c][0] == _plate(device, T))
        lower, rule, *_ = T.mim_keepout[cap]
        upper = metals[metals.index(lower) + 1]
        out = {upper: space(upper), lower: max([space(lower), T.um(rule)] + [
            T.um(k) for k in (cap + "_bottom_s",) if k in T.rules]), cap: T.um(rule)}
        for other, (plate, r, *_) in T.mim_keepout.items():      # another capacitor's plate is this one's metal
            if other != cap and plate in (upper, lower):
                out[other] = T.um(r)
        return out
    top = metals.index(pdk_rules.GENERIC_LAYERS[pdk]["met2"])
    well = max(T.um(k) for k in WELLS if k in T.rules)
    out = {n: space(n) for n in metals[:top + 1]}
    above = set(metals[top + 1:]) | {s[1] for s in T.stack[top:] if s[1]} | set(T.mim_keepout)
    for name in T.layers:
        if name not in above and name not in out:
            out[name] = well
    out["dnwell"] = max(well, T.um("dnwell_s")) if "dnwell_s" in T.rules else 2 * well
    return out


@functools.lru_cache(maxsize=64)
def apart(device, pdk):
    """um between two blocks of ``device``: the largest spacing of the layers one draws."""
    T = pdk_rules.get(pdk)
    far = spacings(device, pdk)
    if decap.kind_of(device, pdk) == "mim":
        return max(far.values())
    ly, top, _ = decap.build(device, 5.0, L_MOS, 4, pdk)
    out = 0.0
    for name in far:
        li = ly.find_layer(*T.layer(name))
        if li is not None and not top.bbox(li).empty():
            own = T.width_space(name)[1] or max((T.um(k) for k in ("nsdm_s", "nplus_s") if k in T.rules), default=0.4)
            out = max(out, far[name] if name == "nwell" or name in _metals(T) else own)
    return out


def _plate(device, T):
    """The metal of the bottom plate."""
    metals = _metals(T)
    return metals[metals.index(T.mim_top[T.model_prefix + device]) - 1]


def blocked(layout, top, window, device, pdk):
    """What a block of ``device`` may not overlap in ``window`` (DBox), a merged Region in dbu: every shape of the cell
    grown by its layer's spacing."""
    T = pdk_rules.get(pdk)
    out = db.Region()
    for name, um in spacings(device, pdk).items():
        grow = int(math.ceil(um / layout.dbu - 1e-6))
        for ld in {T.layer(name), T.pin.get(name, T.layer(name))}:
            li = layout.find_layer(*ld)
            if li is None:
                continue
            search = window.to_itype(layout.dbu).enlarged(grow, grow)
            out += db.Region(db.RecursiveShapeIterator(layout, top, li, search, True)).merged().sized(grow, 2)
    return out.merged()


def _largest(free, nx, ny, score):
    """(score, column, row, columns, rows) of the best rectangle of free cells (``free[row][column]``)."""
    best = None
    high = [0] * nx
    for row in range(ny):
        line = free[row]
        for c in range(nx):
            high[c] = high[c] + 1 if line[c] else 0
        stack = []                                  # columns of rising height
        for c in range(nx + 1):
            h = high[c] if c < nx else 0
            start = c
            while stack and stack[-1][1] >= h:
                start, was = stack.pop()
                s = score(c - start, was)
                if s > 0 and (best is None or s > best[0]):
                    best = (s, start, row - was + 1, c - start, was)
            stack.append((start, h))
    return best


def _parts(length, most, gap):
    """A side of ``length`` as even parts of ``most`` at the most, ``gap`` between them: the length of one."""
    n = max(1, math.ceil((length + gap) / (most + gap) - 1e-9))
    return (length - (n - 1) * gap) / n


def find(area, walls, device, pdk, dbu=0.001, l=0.0, gap=GAP, side=SIDE, target=0.0, count=COUNT, least=LEAST):
    """[Block] in the Region ``area`` outside the Region ``walls`` (dbu). ``target``: pF, no more than it takes (0: as
    much as fits)."""
    grid = pdk_rules.get(pdk).grid
    window = area.bbox()
    if window.empty():
        return []
    l = l or (L_MOS if decap.kind_of(device, pdk) == "mos" else 0.0)
    _, x0, _, y0 = _frame(device, l if decap.kind_of(device, pdk) == "mos" else 0, pdk)
    extra, between = int(round(gap / dbu)), gap + apart(device, pdk)
    shut = (db.Region(window) - area + walls.sized(extra, 2)) & window
    cell = max(int(round(0.25 / dbu)), -(-max(window.width(), window.height()) // CELLS))
    out, left = [], target * 1000
    while len(out) < count:
        nx, ny = window.width() // cell, window.height() // cell
        if not nx or not ny:
            break
        cover = shut.merged().rasterize(window.p1, db.Vector(cell, cell), nx, ny)
        free = [[not v for v in row] for row in cover]
        most = side / (cell * dbu)

        def score(c, r):
            w, h = min(c, most) * cell * dbu - x0, min(r, most) * cell * dbu - y0
            return w * h * (1 + 1e-3 * min(1, c * r / (nx * ny))) if w > 0 and h > 0 else 0
        best = _largest(free, nx, ny, score)
        if best is None:
            break
        _, c, r, nc, nr = best
        box = db.Box(window.left + c * cell, window.bottom + r * cell, window.left + (c + nc) * cell,
                     window.bottom + (r + nr) * cell)
        box = _stretched(box, shut, window, cell)
        wide, high = (_parts(v * dbu, side, between) for v in (box.width(), box.height()))
        got = fit(device, l, wide, high, pdk)
        if got is None or got[4] < 1000 * least:
            break
        if target and got[4] > left:                # the last one: as small as will do
            lo, hi = 0.0, 1.0
            for _ in range(12):
                mid = (lo + hi) / 2
                f = fit(device, l, wide * mid, high * mid, pdk)
                lo, hi, got = (lo, mid, f) if f and f[4] >= left else (mid, hi, got)
        w, h, m, rows, c_ff, bw, bh = got
        x, y = (math.ceil(v * dbu / grid - 1e-6) * grid for v in (box.left, box.bottom))
        block = Block(device, w, h, m, rows, c_ff, db.DBox(x, y, x + bw, y + bh))
        out.append(block)
        shut += block.box.to_itype(dbu).enlarged(round(between / dbu), round(between / dbu))
        left -= c_ff
        if target and left <= 0:
            break
    return out


def _stretched(box, shut, window, cell):
    """``box`` grown by up to a cell on each side, as far as ``shut`` and the window let it."""
    for side in ("left", "right", "bottom", "top"):
        b = db.Box(box.left, box.bottom, box.right, box.top)
        sign = -1 if side in ("left", "bottom") else 1
        edge = getattr(b, side)
        limit = edge + sign * cell
        limit = max(limit, getattr(window, side)) if sign < 0 else min(limit, getattr(window, side))
        strip = db.Box(b.left, b.bottom, b.right, b.top)
        if side in ("left", "right"):
            strip.left, strip.right = sorted((edge, limit))
        else:
            strip.bottom, strip.top = sorted((edge, limit))
        for p in (shut & strip).each():
            near = getattr(p.bbox(), {"left": "right", "right": "left", "bottom": "top", "top": "bottom"}[side])
            limit = max(limit, near) if sign < 0 else min(limit, near)
        setattr(box, side, limit)
    return box


# -- from the schematic and back ----------------------------------------------------------------------------------
def _entry(device, pdk):
    """(model, entry) of the device map for a device of ``decap.devices``."""
    from klayout_tools.schematic.devmap import DeviceMap
    cell = pdk_rules.get(pdk).model_prefix + device
    for model, entry in DeviceMap.load(pdk).entries.items():
        if entry.get("cell") == cell:
            return model, entry
    raise FillError("the device map has no %s" % device)


class Fill:
    """The decaps of one cell linked to an xschem sheet. ValueError, LookupError or OSError, with the reason, when the
    sheet can't be added to."""

    def __init__(self, session, layout, cell, path=None):
        from klayout_tools.schematic import xschem
        self.session, self.layout, self.cell, self.path = session, layout, cell, path
        link = session.link(layout, path, cell)
        if link is None:
            raise LookupError("this cell has no schematic link: import its xschem schematic first")
        self.pdk, self.sidecar = link["pdk"], link["sidecar"]
        self.sheet = session.schematic(layout, path, cell)
        if not self.sheet or not xschem.is_schematic(self.sheet):
            raise LookupError("this cell is linked to a netlist (%s), and the decaps go to the schematic too: link it "
                              "to the .sch with Update from schematic" % (self.sheet or "none"))
        if session.stale(layout, path, cell) is not False:
            raise LookupError("%s changed since the layout was made or updated from it, or is missing: Update from "
                              "schematic first" % self.sheet)
        self.circuit = session.circuit(layout, cell, path)
        self.table = pdk_rules.get(self.pdk)

    # -- what there is to choose from
    def devices(self):
        """{device: why it may not be used here, or ""}, by the layout's limits."""
        out = {}
        for d in decap.devices(self.pdk):
            why = limits.device_reason(self.layout, self.table, "DECAP", {"device": d}) or limits.device_reason(
                self.layout, self.table, self.table.model_prefix + d)
            try:
                _entry(d, self.pdk)
            except FillError as e:
                why = str(e)
            out[d] = why or ""
        return out

    def kind(self, device):
        """"mos" or "mim"."""
        return decap.kind_of(device, self.pdk)

    def nets(self):
        """The nets of the sheet itself that have a name, its ports first."""
        from klayout_tools.schematic.sheet import AUTO_NET
        names = list(self.circuit.ports)
        names += sorted({n for d in self.circuit.devices for n in d.nodes})
        return [n for n in dict.fromkeys(names) if "/" not in n and not AUTO_NET.match(n)]

    def _bodies(self, kind):
        """The body nets of the sheet's n or p transistors, the most common first."""
        found = Counter(d.nodes[3] for d in self.circuit.devices
                        if len(d.nodes) == 4 and choice.model_name(d.model).startswith(kind))
        nets = set(self.nets())
        return [n for n, _ in found.most_common() if n in nets]

    def supplies(self):
        """(supply, ground) to start from: where most pFETs and nFETs have their bodies, else by name; "" for none."""
        nets = self.nets()
        low = (self._bodies("nfet") + [n for n in nets if VSS.match(n)] + [""])[0]
        high = [n for n in self._bodies("pfet") + [n for n in nets if VDD.match(n)] if n != low]
        return (high + [""])[0], low

    def problem(self, device, high, low):
        """Why ``device`` between ``high`` and ``low`` is wrong, or ""."""
        nets = self.nets()
        for n in (high, low):
            if n not in nets:
                return "%s is no named net of the schematic" % (n or "(none)")
        if high == low:
            return "both plates are on %s" % low
        body = self._bodies("nfet")
        if device.startswith("nfet") and body and low not in body:
            return "the body of an %s is the substrate, which is %s here, not %s" % (device, body[0], low)
        return ""

    def room(self, path):
        """The box of room ``path``."""
        from klayout_tools.schematic import rooms
        return rooms.read(self.layout, self.cell)[path]["box"]

    # -- the two steps
    def plan(self, area, device, l=0.0, gap=GAP, side=SIDE, target=0.0, count=COUNT, least=LEAST):
        """[Block] in ``area`` (um: a DBox or DPolygon, or a list of them): see ``find``. Nothing is changed."""
        why = self.devices().get(device, "no decap of %s on %s" % (device, self.pdk))
        if why:
            raise FillError(why)
        for name, v, lo, hi in (("spacing", gap, 0, 50), ("largest side", side, 5, 500),
                                ("capacitance", target, 0, 1e6), ("number of blocks", count, 1, 50)):
            if not lo <= v <= hi:
                raise FillError("%s of %g: %g to %g" % (name, v, lo, hi))
        dbu = self.layout.dbu
        region = db.Region()
        for a in area if isinstance(area, (list, tuple)) else [area]:
            region.insert((db.DPolygon(a) if isinstance(a, db.DBox) else a).to_itype(dbu))
        region.merge()
        window = region.bbox().to_dtype(dbu)
        walls = blocked(self.layout, self.cell, window.enlarged(gap, gap), device, self.pdk)
        try:
            return find(region, walls, device, self.pdk, dbu, l, gap, side, target, count, least)
        except decap.DecapError as e:
            raise FillError(str(e)) from e

    def addition(self, blocks, high, low):
        """The sheet's new devices (``schematic.sheet.Addition``), not written yet."""
        from klayout_tools.schematic import sheet
        devices = []
        for b in blocks:
            model, entry = _entry(b.device, self.pdk)
            on_low = "G" if b.device.startswith("pfet") else ("DSB" if b.finger else "M")
            nets = tuple(low if t in on_low else high for t in entry["terminals"])
            devices.append(sheet.Device(model, {"W": b.w, "L": b.l, "m": b.m}, nets))
        return sheet.Addition(self.sheet, self.pdk, devices, title="Decoupling capacitors (layout fill)")

    def apply(self, blocks, high, low):
        """Add ``blocks`` between the nets ``high`` and ``low`` to the sheet and to the layout: {"added": the devices,
        "C_fF", "backup": a copy of the sheet as it was, "reloaded", "update": the update's report}. When anything is
        wrong nothing is changed, in the sheet or the layout."""
        from klayout_tools.schematic import importer
        if not blocks:
            raise FillError("no blocks to add")
        why = self.problem(blocks[0].device, high, low)
        if why:
            raise FillError(why)
        for b in blocks:                            # drawn once before anything is written
            try:
                got = decap.sized(b.device, b.w, b.l, b.m, self.pdk, **b.kw)
            except decap.DecapError as e:
                raise FillError("%s: %s" % (b.text(), e)) from e
            if got.rows != b.rows or abs(got.bbox.width() - b.box.width()) > 0.02 or \
                    abs(got.bbox.height() - b.box.height()) > 0.02:
                raise FillError("%s comes out %.2f x %.2f um, not %.2f x %.2f" % (
                    b.text(), got.bbox.width(), got.bbox.height(), b.box.width(), b.box.height()))
        work = sidecar.work_dir(self.path)
        add = self.addition(blocks, high, low)
        circuit = add.verify(work)
        nodes = {d.name: d.nodes for d in circuit.devices}
        before = self.session.overrides(self.layout, self.cell, self.path)
        overrides = dict(before)
        for name, b in zip(add.names, blocks):
            entry = decap.override(_entry(b.device, self.pdk)[1], nodes[name], self.pdk)
            shape = {"w_finger": b.w if b.finger else None, "rows": b.rows}
            overrides[name] = choice.with_shape(entry, shape)
        # the update, tried without the layout: what it would refuse is refused before the sheet is written
        want, unmapped = importer.plan(circuit, self.pdk, overrides={n: overrides[n] for n in add.names})
        bad = [u for u in unmapped if u.split(" ")[0] in add.names]
        if bad or any(want[n]["cell"] != "DECAP" for n in add.names):
            raise FillError("the layout can't take %s" % ", ".join(bad or add.names))
        written = add.write(work)
        try:
            report = self.session.set_overrides(self.layout, self.cell, overrides, self.path)
        except Exception:
            self.session.link(self.layout, self.path, self.cell)["sidecar"]["overrides"] = before
            add.undo()
            raise
        placed = importer.instances_by_name(self.cell)
        for name, b in zip(add.names, blocks):
            at = placed[name].dbbox()
            placed[name].transform(db.DTrans(db.DVector(b.box.left - at.left, b.box.bottom - at.bottom)))
        return dict(written, added=list(add.names), C_fF=sum(b.C_fF for b in blocks), update=report)


def _register():
    import sys

    from klayout_tools.schematic import extensions
    extensions.register("decap_fill", sys.modules[__name__])


_register()
