"""RES_STRING: strings of equal poly resistors with a tap wherever one is wanted (roadmap MAT-7).

Reference ladders, feedback dividers, trims and resistor DACs: unit resistors side by side, dummies at the ends, a
substrate ring round them, and every node joined on one metal2 track that is also the tap.

    res_string.draw(layout, cell, "ppolyf_u_1k", 1.0, 10.0, "1,2", pdk="gf180mcuD", order="centroid")

``segments`` says how many units lie between two taps: ``1,2`` is a divider of one unit and two units with taps
T0, T1, T2; ``8x1`` a ladder of eight units with taps T0 to T8. Several strings in one block are separated by ``/``
(``2/6``: two matched resistors of 2 and 6 units); their taps are A0, A1, ... B0, B1, ...

A unit joins node k to node k+1 of its string, so even nodes can all be above the row and odd ones below it, in
whatever order the units stand. Nothing crosses the row, and every node has the same kind of connection: metal1 from
the unit's contact to a metal2 track.

``order``: "line" keeps the units in string order; "foldback" sends one string to the far end of the row and back, which
halves what a gradient does to a ladder's taps; "centroid" mixes the segments (one string) or the strings (several) so
that gradients, straight or bowed, cancel (``balance``); ``pattern`` gives the order by hand (``BAB``). ``rows`` folds a
string in line order.

``plan`` works all of this out without drawing.
"""

from dataclasses import dataclass, field
from functools import lru_cache
import math
import re

import klayout.db as db

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import props

from . import balance, rules as rules_mod
from .pattern import PatternError, build

LIBRARY = {"sky130A": "sky130_magic", "gf180mcuD": "gf180mcu_magic"}
# straight poly resistors whose two ends are contacted to metal1; the widths of sky130's are fixed by the model
DEVICES = {"sky130A": ["res_%s_po_%s" % (k, w) for k in ("xhigh", "high") for w in
                       ("0p35", "0p69", "1p41", "2p85", "5p73")],
           "gf180mcuD": ["ppolyf_u_1k", "ppolyf_u_1k_6p0", "ppolyf_u", "npolyf_u", "ppolyf_s", "npolyf_s"]}
ORDERS = ("line", "foldback", "centroid")
# sky130: the mismatch of a resistor's body, as a fraction times um (sigma = this / sqrt(W L)), from the PDK's models
# (body_pelgrom). gf180mcuD's models have none.
MISMATCH = {"res_high_po_0p35": 0.0347, "res_high_po_0p69": 0.0317, "res_high_po_1p41": 0.0354,
            "res_high_po_2p85": 0.0388, "res_high_po_5p73": 0.037, "res_xhigh_po": 0.0347}
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_UNITS = 256
DUMMY = None


class StringError(ValueError):
    """Values that can't be drawn; ``param`` names the parameter to blame."""

    def __init__(self, message, param="segments"):
        super().__init__(message)
        self.param = param


def devices(pdk):
    return list(DEVICES.get(pdk, ()))


def fixed_width(device):
    """The width in um a device name fixes (``res_high_po_0p69``), or None when it is a parameter."""
    found = re.search(r"_(\d+)p(\d+)$", device) if device.startswith("res_") else None
    return float("%s.%s" % found.groups()) if found else None


def parse(text):
    """``"1,2/3x1"`` -> [[1, 2], [1, 1, 1]]: units per segment of each string."""
    out = []
    for part in str(text).split("/"):
        segments = []
        for word in part.replace(",", " ").split():
            found = re.fullmatch(r"(?:(\d+)[xX*])?(\d+)", word)
            if not found or int(found.group(2)) < 1 or found.group(1) and int(found.group(1)) < 1:
                raise StringError("%r: give units per segment, such as 1,2 or 8x1" % word)
            times = int(found.group(1) or 1)
            if times > MAX_UNITS:
                raise StringError("at most %d units" % MAX_UNITS)
            segments += [int(found.group(2))] * times
        if not segments:
            raise StringError("give the units between taps, such as 1,2 or 8x1")
        out.append(segments)
    if len(out) > len(LETTERS):
        raise StringError("at most %d strings" % len(LETTERS))
    if sum(map(sum, out)) > MAX_UNITS:
        raise StringError("%d units: at most %d" % (sum(map(sum, out)), MAX_UNITS))
    return out


@dataclass
class Unit:
    """One resistor: its number in string order, its string and segment, and the nodes it joins."""
    index: int
    string: int
    segment: int
    nodes: tuple            # ((string, k), (string, k + 1))
    group: str = "A"        # its letter in the centroid pattern


@dataclass
class Plan:
    strings: list
    units: list
    taps: dict              # {(string, k): pin name}, in string order
    rows: list              # rows of Unit or None (a dummy), bottom row first, left to right
    sides: list             # per row {node: +1 above, -1 below}
    groups: dict            # {letter: [Unit]}
    offsets: dict = field(default_factory=dict)     # {letter: centre from the row's centre, in units}

    @property
    def left_over(self):
        """(straight, bowed): what a gradient of 1 % across the row leaves, in percent (``balance.left_over``)."""
        columns = {}
        for row in self.rows:
            real = [i for i, u in enumerate(row) if u is not DUMMY]
            columns.update((u.index, i - real[0]) for i, u in enumerate(row) if u is not DUMMY)
        return balance.left_over([columns[u.index] for u in self.units], self.strings)

    @property
    def pattern(self):
        return "".join(u.group if u else "." for u in self.rows[0]) if len(self.rows) == 1 else ""


def _units(strings):
    units, taps = [], {}
    for s, segments in enumerate(strings):
        letter = LETTERS[s] if len(strings) > 1 else "T"
        k = 0
        taps[s, 0] = letter + "0"
        for g, count in enumerate(segments):
            for _ in range(count):
                units.append(Unit(len(units), s, g, ((s, k), (s, k + 1))))
                k += 1
            taps[s, k] = "%s%d" % (letter, g + 1)
    by = (lambda u: u.string) if len(strings) > 1 else (lambda u: u.segment)
    for u in units:
        n = by(u)
        u.group = LETTERS[n] if n < len(LETTERS) else "?"
    return units, taps


def _in_pattern(units, groups, text):
    """The units in the order of a pattern of group letters."""
    left = {letter: list(us) for letter, us in groups.items()}
    out = []
    for letter in text:
        if not left.get(letter):
            raise StringError("pattern %s: %s" % (text, "no group %s" % letter if letter not in groups else
                                                  "group %s has %d units" % (letter, len(groups[letter]))), "pattern")
        out.append(left[letter].pop(0))
    missing = [letter for letter, us in left.items() if us]
    if missing:
        raise StringError("pattern %s: %s missing" % (text, ", ".join(
            "%d of %s" % (len(left[letter]), letter) for letter in missing)), "pattern")
    return out


def _centroid(groups):
    """The pattern of one row that brings the groups' centres together, and their spread about it."""
    counts = tuple((letter, len(us)) for letter, us in groups.items())
    if len(counts) < 2:
        return "".join(letter * n for letter, n in counts)
    if "?" in groups:
        raise StringError("common centroid: at most %d segments" % len(LETTERS), "order")
    return _balanced(counts)


@lru_cache(maxsize=64)
def _balanced(counts):
    try:
        start = build(list(counts), rows=1, cols=sum(c for _, c in counts), style="optimized").grid[0]
    except PatternError as e:
        raise StringError(str(e), "order") from e
    return balance.order(counts, "".join(start))


def plan(segments, order="line", rows=1, dummies=1, pattern=""):
    """Where every unit stands and on which side of its row each node is, as a ``Plan``."""
    strings = parse(segments) if isinstance(segments, str) else segments
    if order not in ORDERS:
        raise StringError("order %r: one of %s" % (order, ", ".join(ORDERS)), "order")
    if not 0 <= dummies <= 8:
        raise StringError("0 to 8 dummies at each end", "dummies")
    units, taps = _units(strings)
    groups = {}
    for u in units:
        groups.setdefault(u.group, []).append(u)
    pattern = "".join(str(pattern or "").upper().split())
    mixed = bool(pattern) or order == "centroid"
    if not 0 <= rows <= len(units):
        raise StringError("rows: 1 to %d" % len(units), "rows")
    back = order == "foldback" and not pattern
    if back and len(strings) > 1:
        raise StringError("out and back is for one string", "order")
    if (mixed or back) and rows > 1:
        raise StringError("only units in string order go over several rows", "rows")
    if mixed or back:
        placed = [units[i] for i in balance.fold_back(len(units))] if back else _in_pattern(
            units, groups, pattern or _centroid(groups))
        side = {}
        for u in units:
            for s, k in u.nodes:
                side[s, k] = 1 if k % 2 else -1
        grid, sides = [placed], [side]
        centre = (len(placed) - 1) / 2
        offsets = {} if back else {
            letter: sum(placed.index(u) for u in us) / len(us) - centre for letter, us in groups.items()}
    else:
        grid, sides = _fold(units, max(rows, 1))
        offsets = {}
    grid = [[DUMMY] * dummies + row + [DUMMY] * dummies for row in grid]
    return Plan(strings, units, taps, grid, sides, groups, offsets)


def _fold(units, rows):
    """The units in string order, back and forth over ``rows``. An odd number per row makes each row start below and end
    above, where the next one starts: the node between two rows is one straight wire."""
    per = math.ceil(len(units) / rows)
    if rows > 1 and per % 2 == 0:
        per += 1
    grid, sides = [], []
    for r in range(math.ceil(len(units) / per)):
        part = units[r * per:(r + 1) * per]
        side = {}
        for i, u in enumerate(part):
            # below first; u and its left neighbour in the string share a node on one side
            side[u.nodes[0]], side[u.nodes[1]] = (-1, 1) if i % 2 == 0 else (1, -1)
        row = part + [DUMMY] * (per - len(part))
        grid.append(row if r % 2 == 0 else row[::-1])
        sides.append(side)
    return grid, sides


def _tracks(spans, space):
    """{net: track number} of ``spans`` {net: (left, right)}, as few tracks as they need (left edge first)."""
    ends, out = [], {}
    for net, (left, right) in sorted(spans.items(), key=lambda item: (item[1], str(item[0]))):
        for i, end in enumerate(ends):
            if left - end >= space:
                break
        else:
            i = len(ends)
            ends.append(0)
        ends[i], out[net] = right, i
    return out


def unit_cell(layout, device, w, l, pdk):
    """Magic's cell of one unit, without a ring of its own, checked to be the size asked for."""
    T = pdk_rules.get(pdk)
    if device not in devices(pdk):
        raise StringError("%s: no resistor string of this device on %s" % (device, pdk), "device")
    fixed = fixed_width(device)
    if l <= 0:
        raise StringError("L must be more than 0", "l")
    params = {"l": l, "guard": 0}
    if fixed is None:
        if w <= 0:
            raise StringError("W must be more than 0", "w")
        params["w"] = w
    cell = layout.create_cell(T.model_prefix + device, LIBRARY[pdk], params)
    if cell is None:
        raise StringError("%s is not registered" % LIBRARY[pdk], "device")
    body = resistor_body(layout, cell, T).bbox().to_dtype(layout.dbu)
    want = (fixed or w, l)
    for name, drawn, wanted in (("w", body.width(), want[0]), ("l", body.height(), want[1])):
        if body.empty() or abs(drawn - wanted) > 1e-3:
            raise StringError("%s %g um: Magic draws %s at %g um here" % (name.upper(), wanted, device, drawn), name)
    return cell


def resistor_body(layout, cell, table):
    """The poly between a resistor's contacts, in the cell's coordinates."""
    def region(name):
        index = layout.find_layer(*table.layer(name))
        return db.Region() if index is None else db.Region(cell.begin_shapes_rec(index))
    poly = "poly" if table.name == "sky130A" else "poly2"
    marker = next(m for conductor, m in table.cut_out if conductor == poly)
    return (region(poly) & region(marker)).merged()


def ring_clearance(table):
    """From a unit to the substrate ring: the ring's implant stays an implant space from the units', and on gf180mcuD
    its diffusion clear of a high-value resistor (HRES.6, and Magic's 0.7 um round the resistor's poly)."""
    if table.name == "sky130A":
        return table.um("psdm_s") + table.um("sdm_enc")
    return max(table.um("comp_s"), table.um("pplus_s") + table.um("sdm_enc"), table.um("hres_comp_s"),
               table.um("hres_diff_s"))


def draw(layout, cell, device, w, l, segments, pdk="sky130A", order="line", rows=1, dummies=1, pattern="",
         labels=True):
    """Draw the block into ``cell``. Returns {"plan", "pins": [names], "netlist": [(unit, net, net)], "box"}."""
    from klayout_tools.gen import guard_ring

    from .placer import auto_gaps, fill_merge_layers
    from .res_router import _stack, _unit_sites
    table = pdk_rules.get(pdk)
    if table.name not in LIBRARY:
        raise StringError("no resistor strings on %s yet" % pdk, "device")
    p = plan(segments, order, rows, dummies, pattern)
    unit = unit_cell(layout, device, w, l, pdk)
    dbu = layout.dbu
    grid = round(table.grid / dbu)

    def up(v):
        return math.ceil(v / grid - 1e-9) * grid

    def snap(v):
        return round(v / grid) * grid

    # the contacts' centres on the grid: in some of sky130's units they are half a step off it
    sites = {name: db.Point(snap(at.x), snap(at.y)) for name, at in _unit_sites(layout, unit, table, snap).items()}
    metals, cuts, half, *_ = _stack(table, dbu)
    space = [up(table.um(m + ("_s_wide" if m + "_s_wide" in table.rules else "_s")) / dbu) for m in metals[:2]]
    rules = rules_mod.for_library(LIBRARY[pdk])
    gap_x, gap_y = (up(g / dbu) for g in auto_gaps(layout, unit, rules))
    _check_implant(layout, unit, table, p, gap_x * dbu)
    box = unit.bbox()
    # taps at two neighbouring units' ends on one track, and their metal1, stay apart
    pitch_x = up(max(box.width() + gap_x, 2 * half[0] + space[0], 2 * half[1] + space[1]))
    track = up(max(2 * half[1] + space[1], 2 * half[0] + space[0], 2 * cuts[0][1] + table.um(
        table.stack[1 if pdk == "sky130A" else 0][1] + "_s") / dbu))
    met1, met2 = (layout.layer(*table.layer(m)) for m in metals[:2])
    via = layout.layer(*cuts[0][0])
    columns = len(p.rows[0])
    at_x = [i * pitch_x - snap(box.left) for i in range(columns)]
    top, bottom = sites["P"], sites["N"]
    off = {1: top.x, -1: bottom.x}

    # the nodes' tracks: each side of each row by itself
    numbers, spans, places = [], [], []
    for row, side in zip(p.rows, p.sides):
        pads = {}
        for i, u in enumerate(row):
            for node in u.nodes if u else ():
                pads.setdefault((side[node], node), []).append(at_x[i] + off[side[node]])
        span = {key: (min(xs) - half[1], max(xs) + half[1]) for key, xs in pads.items()}
        tr = {}
        for s in (1, -1):
            tr.update(_tracks({key: v for key, v in span.items() if key[0] == s}, space[1]))
        numbers.append(tr)
        spans.append(span)
        places.append(pads)

    def depth(r, s):
        """How far row ``r``'s tracks reach past the contact on side ``s``."""
        return max((n for (side, _), n in numbers[r].items() if side == s), default=0) * track

    y, origins = 0, []
    for r in range(len(p.rows)):
        if r:
            between = top.y + depth(r - 1, 1) + track + depth(r, -1) - bottom.y
            y += up(max(box.height() + gap_y, between))
        origins.append(y)

    for r, row in enumerate(p.rows):
        for i, u in enumerate(row):
            inst = cell.insert(db.CellInstArray(unit.cell_index(), db.Trans(at_x[i], origins[r])))
            inst.set_property(props.CC_UNIT, "device=%s;row=%d;col=%d" % (u.index + 1 if u else "dummy", r, i))

    pin, text = layout.layer(*table.pin[metals[1]]), layout.layer(*table.label[metals[1]])

    def square(layer, x, yy, radius):
        cell.shapes(layer).insert(db.Box(x - radius, yy - radius, x + radius, yy + radius))

    done = {}           # node -> its track's height, for the row above
    named = set()
    for r, pads in enumerate(places):
        for (s, node), xs in pads.items():
            pad_y = origins[r] + (top.y if s == 1 else bottom.y)
            if s == -1 and node in done:
                # the row below ends on this node in the same column: straight down onto its track
                for x in xs:
                    cell.shapes(met1).insert(db.Box(x - half[0], done[node] - half[0], x + half[0], pad_y + half[0]))
                continue
            yy = pad_y + s * numbers[r][s, node] * track
            left, right = spans[r][s, node]
            cell.shapes(met2).insert(db.Box(left, yy - half[1], right, yy + half[1]))
            for x in xs:
                cell.shapes(met1).insert(db.Box(x - half[0], min(yy, pad_y) - half[0], x + half[0],
                                                max(yy, pad_y) + half[0]))
                square(via, x, yy, cuts[0][1])
            if s == 1:
                done[node] = yy
            if labels and node in p.taps and node not in named:
                named.add(node)
                x = xs[0]
                square(pin, x, yy, half[1])
                cell.shapes(text).insert(db.Text(p.taps[node], db.Trans(x, yy)))

    fill_merge_layers(layout, cell, rules)
    ring = guard_ring.draw(layout, cell, cell.dbbox(), kind="ptap", label="B" if labels else "",
                           clearance=ring_clearance(table), pdk=pdk, met1=True)["met1"].merged()
    _tie_dummies(cell, p, at_x, origins, sites, ring.bbox(), met1, half[0])
    tied = [(u.index + 1,) + tuple(p.taps.get(n) or "%s%d_%d" % ("n", n[0], n[1]) for n in u.nodes) for u in p.units]
    return {"plan": p, "pins": list(p.taps.values()) + ["B"], "netlist": tied, "unit": unit,
            "dummies": sum(u is DUMMY for row in p.rows for u in row), "box": cell.dbbox()}


def _check_implant(layout, unit, table, p, gap):
    """sky130's narrow units share one resistor implant along the row: alone it would be too narrow (rpm.1a)."""
    if table.name != "sky130A":
        return
    for name in ("rpm", "urpm"):
        index = layout.find_layer(*table.layer(name))
        box = unit.dbbox_per_layer(index) if index is not None else db.DBox()
        if box.empty() or box.width() >= table.um(name + "_w") - 1e-9:
            continue
        pitch = unit.dbbox().width() + gap
        if box.width() + (len(p.rows[0]) - 1) * pitch < table.um(name + "_w") - 1e-9:
            raise StringError("so few narrow resistors can't share an implant: add dummies", "dummies")


def _tie_dummies(cell, p, at_x, origins, sites, ring, met1, half):
    """Both ends of the dummies on the ring (the substrate), straight out to its nearer side."""
    for r, row in enumerate(p.rows):
        real = [i for i, u in enumerate(row) if u is not DUMMY]
        for s in ("P", "N"):
            y = origins[r] + sites[s].y
            if real[0] > 0:
                last = at_x[real[0] - 1] + sites[s].x
                cell.shapes(met1).insert(db.Box(ring.left + half, y - half, last + half, y + half))
            if real[-1] < len(row) - 1:
                first = at_x[real[-1] + 1] + sites[s].x
                cell.shapes(met1).insert(db.Box(first - half, y - half, ring.right - half, y + half))


def unit_sigma(device, w, l):
    """The random mismatch of one unit (1 sigma, a fraction) by the PDK's model, or None where it has none."""
    factor = MISMATCH.get(device) or (MISMATCH["res_xhigh_po"] if device.startswith("res_xhigh_po") else None)
    return factor / math.sqrt((fixed_width(device) or w) * l) if factor else None


def summary(p, device, w, l, box=None):
    """The block in a line: units, taps, dummies, how well the centres coincide, what a gradient leaves, the units' random
    mismatch, and its size."""
    dummies = sum(u is DUMMY for row in p.rows for u in row)
    parts = ["%d units of %s %g x %g" % (len(p.units), device, fixed_width(device) or w, l), "%d taps" % len(p.taps),
             "%d dummies" % dummies]
    if p.offsets:
        worst = max(abs(v) for v in p.offsets.values())
        parts.append("pattern %s, centres %s" % (p.pattern.strip("."), "coincide" if worst < 1e-9 else
                                                 "up to %.2g units apart" % (max(p.offsets.values())
                                                                             - min(p.offsets.values()))))
    if len(p.strings) > 1 or len(p.strings[0]) > 1:
        parts.append("a 1 %% gradient leaves %.2g %% (bowed: %.2g %%)" % tuple(
            0 if v < 5e-5 else v for v in p.left_over))
    sigma = unit_sigma(device, w, l)
    if sigma:
        parts.append("a unit matches to %.2g %% (1 sigma)" % (100 * sigma))
    if box is not None:
        parts.append("%.1f x %.1f um" % (box.width(), box.height()))
    return ", ".join(parts)


def described(device, w, l, segments, pdk="sky130A", **kw):
    """``summary`` of the values, drawn in a scratch layout; raises StringError when they can't be."""
    ly = db.Layout()
    ly.dbu = 0.001
    out = draw(ly, ly.create_cell("RES_STRING"), device, w, l, segments, pdk, **kw)
    return summary(out["plan"], device, w, l, out["box"])
