"""VIA_WALL (roadmap GEN-2): a fence of stacked metal and vias along an outline, tied to a quiet net.

    regions, report = wall(outline, top="met4", tap="ptap", openings=[("met2", DBox(...))])

The wall follows any Manhattan outline at ``clearance`` outside it, ``width`` wide (0: the narrowest that holds
every level's cuts, or the tap's contacts). On every metal from the bottom to ``top`` it is a closed ring; on
every via level between them, a row of the PDK's fixed-size cuts along its centre line at the minimum pitch
(``rows`` 2: two rows side by side, for a denser fence). ``tap`` "ptap" or "ntap" puts it on a GUARD_RING
(``guard_ring.ring``: the tap, its contacts, li and met1), so substrate current is collected at its base; the
wall then starts at the ring's metal. Without a tap it starts at ``bottom``.

Openings are where a signal crosses: (metal, box in um) cuts that metal's ring for the box grown by the
metal's spacing, and the cuts of the levels just below and above it there; the other levels stay closed. The
report gives the centre line's length, the cuts per level, and the fraction of each metal level that is closed.
The net's label goes on the bottom and top metals, so LVS sees the wall as a wire of that net.
"""

import klayout.db as db
from klayout_tools import pdk as pdk_rules

from . import guard_ring as gr
from .rules import _NAMES, PDKS


class WallError(ValueError):
    def __init__(self, msg, param=None):
        super().__init__(msg)
        self.param = param


def _u(v, dbu):
    return int(round(v / dbu))


def _levels(pdk, bottom, top):
    stack = PDKS[pdk]["stack"]
    names = [s[0] for s in stack]
    if bottom not in names or top not in names:
        raise WallError("metals are %s" % ", ".join(names), "top")
    i, j = names.index(bottom), names.index(top)
    if j < i:
        raise WallError("the top metal must not be below %s" % bottom, "top")
    return stack[i:j + 1]


def min_width(pdk, bottom, top, rows=1, tap=None):
    """The narrowest wall (um) that holds each level's cuts (``rows`` of them) and every metal's width."""
    R = PDKS[pdk]
    lv = _levels(pdk, bottom, top)
    w = max(l[1] for l in lv)
    for l in lv[:-1]:
        cut, space, enc = l[4], l[5], max(l[6], l[7])
        w = max(w, rows * cut + (rows - 1) * (space + 2 * R["grid"]) + 2 * enc)
    if tap:
        w = max(w, gr.min_width(R))
    g = R["grid"]
    return round(-(-w // (2 * g)) * 2 * g, 6)          # an even number of grid steps: the centre on the grid


def wall(shape, dbu=0.001, top="met4", bottom="met1", tap="ptap", width=0.0, clearance=0.3, rows=1, openings=(),
         deep_nwell=False, pdk="sky130A"):
    """({layer name: Region in dbu}, report)."""
    R = PDKS[pdk]
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    if tap not in (None, "", "none", "ptap", "ntap"):
        raise WallError("tap: none, ptap or ntap", "tap")
    tap = tap if tap in ("ptap", "ntap") else None
    if rows not in (1, 2):
        raise WallError("one or two rows of cuts", "rows")
    if tap:
        bottom = R["contact_to"]
    levels = _levels(pdk, bottom, top)
    wmin = min_width(pdk, bottom, top, rows, tap)
    w = width if width > 0 else wmin
    if w < wmin - 1e-9:
        raise WallError("a wall from %s to %s with %d row(s) needs %.3f um" % (bottom, top, rows, wmin), "width")
    g = _u(R["grid"], dbu)
    wu = (_u(w, dbu) + 2 * g - 1) // (2 * g) * (2 * g)
    src = gr._region_of(shape, dbu).merged()
    if src.is_empty():
        raise WallError("the outline is empty", "shape")
    for poly in src.each():
        if not poly.is_box() and any(e.dx() and e.dy() for e in poly.each_edge()):
            raise WallError("the outline must be Manhattan", "shape")
    inner = src.sized(_u(clearance, dbu)) if clearance > 0 else src
    ring = inner.sized(wu) - inner
    out = {}
    if tap:
        try:
            out.update(gr.ring(shape, dbu, kind=tap, width=wu * dbu, clearance=clearance, met1=True,
                               deep_nwell=deep_nwell, pdk=pdk))
        except gr.RingError as e:
            raise WallError(str(e), "tap") from None
    for k, l in enumerate(levels):
        metal = l[0]
        out[metal] = (out.get(metal, db.Region()) + ring).merged()
        if k == len(levels) - 1:
            break
        cut = l[3]
        if cut in out:                      # the tap ring's mcon (sky130A, li to met1): already there
            continue
        size, space, enc = _u(l[4], dbu), _u(l[5], dbu), _u(max(l[6], l[7]), dbu)
        if rows == 1:
            lines = [inner.sized(wu // 2)]
        else:
            # the rows a grid step further apart than the cut spacing: Magic reads cuts by growing them half
            # the spacing and shrinking back, which would join two staggered rows at the minimum into one
            # ragged contact (gf180mcuD's V1.1)
            off = (size + space + g + 1) // 2
            off = (off + g - 1) // g * g
            lines = [inner.sized(wu // 2 - off), inner.sized(wu // 2 + off)]
        cuts = db.Region()
        for line in lines:
            cuts += gr._contacts(line, ring, size, space, enc, g)
        if cuts.is_empty():
            raise WallError("no %s cut fits in a %.3f um wall" % (cut, wu * dbu), "width")
        out[cut] = cuts

    # openings: the metal cut for the box grown by its spacing, and the cuts touching that metal there
    order = [s[0] for s in R["stack"]]
    below_cut = {s[0]: prev[3] for prev, s in zip(R["stack"], R["stack"][1:])}
    above_cut = {s[0]: s[3] for s in R["stack"]}
    if tap and R["contact_to"] == "li":
        below_cut["li"] = "licon"
    opened = {}
    for metal, box in openings:
        if metal not in order:
            raise WallError("an opening's metal is one of %s, not %s" % (", ".join(order), metal), "openings")
        if metal not in out:
            raise WallError("the wall has no %s to open" % metal, "openings")
        key = "%s_s" % names[metal]
        sp = _u(t.um(key), dbu) if key in t.rules else 0
        hole = db.Region((box if isinstance(box, db.DBox) else db.DBox(*box)).to_itype(dbu)).sized(sp)
        before = out[metal].area()
        out[metal] = out[metal] - hole
        opened.setdefault(metal, db.Region()).insert(hole)
        for c in (below_cut.get(metal), above_cut.get(metal)):
            if c and c in out:
                out[c] = out[c].not_interacting(hole.sized(_u(0.2, dbu)))
        # what the opening leaves narrower than the metal's width goes
        wk = "%s_w" % names[metal]
        h = _u(t.um(wk), dbu) // 2 if wk in t.rules else 0
        if h:
            out[metal] = out[metal].sized(-h + 1).sized(h - 1) & out[metal]
        if out[metal].area() == before:
            raise WallError("the opening on %s does not cross the wall" % metal, "openings")

    centre = inner.sized(wu // 2)
    length = sum(e.length() for p in centre.each() for e in p.each_edge()) * dbu
    closed = {}
    for l in levels:
        metal = l[0]
        gone = (centre.edges() & opened[metal]).length() * dbu if metal in opened else 0.0
        closed[metal] = 1.0 - (gone / length if length else 0.0)
    rep = {"width": wu * dbu, "length_um": length, "levels": [l[0] for l in levels], "tap": tap,
           "cuts": {c: r.count() for c, r in out.items() if c not in order and c not in ("tap", "psdm", "nsdm",
                                                                                     "nwell", "dnwell")},
           "closed": closed}
    return out, rep


def draw(layout, cell, label="", **kw):
    """Draw the wall into ``cell``, the net's label on its bottom and top metals. Returns the report."""
    pdk = kw.get("pdk", "sky130A")
    R = PDKS[pdk]
    t = pdk_rules.get(pdk)
    names = _NAMES[pdk]
    regs, rep = wall(dbu=layout.dbu, **kw)
    for name, reg in regs.items():
        cell.shapes(layout.layer(*R["layers"][name])).insert(reg)
    if label:
        from klayout_tools.schematic.terminals import inside_point
        for metal in dict.fromkeys((rep["levels"][0], rep["levels"][-1])):
            r = regs.get(metal)
            if r is None or r.is_empty() or names[metal] not in t.label:
                continue
            poly = max(r.each(), key=lambda q: q.area())
            at = inside_point(poly, layout.dbu)
            cell.shapes(layout.layer(*t.label[names[metal]])).insert(db.DText(label, at.x, at.y))
    return rep
