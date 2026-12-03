"""Deterministic first-draft placement of new schematic instances."""

from fractions import Fraction
from math import ceil, exp, floor
import random
import re
from statistics import median

import klayout.db as db


def _ceil_grid(value, step):
    return ceil(value / step) * step


def _xschem_to_klayout_trans(rot, flip):
    """Convert xschem ``(rot, flip)`` (screen y downward) to a KLayout ``db.Trans`` (layout y upward)."""
    rot = int(rot) % 4
    flip = bool(flip)
    k_rot = (2 - rot) % 4 if flip else (-rot) % 4
    return db.Trans(k_rot, flip, 0, 0)


def _lookup_symbol(symbols, path):
    """Find ``(x, y, rot, flip)`` for ``path`` (with ``#copy`` fallback per path segment)."""
    entry = symbols.get(path)
    if entry is None and "#" in path:
        stripped = "/".join(part.rsplit("#", 1)[0] for part in path.split("/"))
        entry = symbols.get(stripped)
    if entry is None:
        return None
    if len(entry) >= 4:
        return float(entry[0]), float(entry[1]), int(entry[2]), int(entry[3])
    return float(entry[0]), float(entry[1]), 0, 0


def _place_level(boxes, points, step, gap):
    """Order-preserving 2-axis grid-snapped legaliser for one hierarchy level."""
    pitch = []
    for axis in (0, 1):
        coords = sorted({p[axis] for p in points.values()})
        pitch.append(median(b - a for a, b in zip(coords, coords[1:])) if len(coords) > 1 else 1)
    # Keep the drawn pitch, scaled to a representative cell plus a routing channel on each axis.
    targets = {name: tuple(p[a] / pitch[a] for a in (0, 1)) for name, p in points.items()}
    positions = [{}, {}]
    for axis in (0, 1):
        bounds = {n: (b.left, b.right) if axis == 0 else (b.bottom, b.top) for n, b in boxes.items()}
        scale = median(hi - lo for lo, hi in bounds.values()) + gap
        ordered = sorted(boxes, key=lambda n: (targets[n][axis], targets[n][1 - axis], n))
        origin = targets[ordered[0]][axis]
        offsets = positions[axis]
        for name in ordered:
            lo, hi = bounds[name]
            x, y = targets[name]
            at = (targets[name][axis] - origin) * scale - (lo + hi) / 2
            for other, previous in offsets.items():
                px, py = targets[other]
                separating_axis = 0 if abs(x - px) >= abs(y - py) else 1
                if axis == separating_axis:
                    at = max(at, previous + bounds[other][1] + gap - lo)
            offsets[name] = _ceil_grid(at, step)

    placed = {n: db.Trans(positions[0][n], positions[1][n]) for n in boxes}
    extent = db.Box()
    for name, trans in placed.items():
        extent += trans * boxes[name]
    return placed, extent


# -- connectivity mode -----------------------------------------------------------------------------------------
# Supply and body nets touch most devices and would pull everything to one point: they pull at a tenth.
SUPPLY = re.compile(r"(?i)^(v(dd|ss|cc|ee|pwr|gnd|pb|nb)\w*|d?vdd\w*|a?gnd\w*|0)$")
SUPPLY_WEIGHT = 0.1
QP_START = 0.05        # pull of each device toward its starting position (keeps the spring system well posed)
WELL_PENALTY = 2.0     # per device of one polarity inside the other's outline, in device sizes
AREA_WEIGHT = 0.05     # per unit of the group's half-perimeter (wirelength counts 1)
ANNEAL_MOVES = 400     # per device ...
ANNEAL_CAP = 6000      # ... at most; a level with more devices than ANNEAL_MAX keeps the springs' result
TIDY_SLACK = 1.02      # rows lined up when that costs at most 2 % more
ANNEAL_MAX = 80


def _nets(spec):
    terms = (spec or {}).get("terminals")
    return {n for n in terms.values() if n} if isinstance(terms, dict) else set()


def _polarity(spec):
    spec = spec or {}
    if spec.get("kind") != "mos":
        return ""
    text = ("%s %s" % (spec.get("cell", ""), spec.get("model", ""))).lower()
    return "p" if "pfet" in text or "pmos" in text else "n"


def net_weights(specs):
    """weight(net): ``SUPPLY_WEIGHT`` for supply-like names and MOS body nets, else 1."""
    bodies = set()
    for spec in specs:
        terms = (spec or {}).get("terminals")
        if (spec or {}).get("kind") == "mos" and isinstance(terms, dict) and terms.get("B"):
            bodies.add(terms["B"])

    def weight(net):
        return SUPPLY_WEIGHT if net in bodies or SUPPLY.match(net.rsplit("/", 1)[-1]) else 1.0
    return weight


def _legalise(boxes, centres, step, gap):
    """Boxes moved toward ``centres`` (dbu) without overlap: each pair is kept apart, by ``gap``, along the axis
    that needs the smaller push, in the order of their centres on it (constraint-graph compaction, longest path).
    Returns ({key: Trans}, extent)."""
    keys = sorted(boxes)
    half = {k: (boxes[k].width() / 2, boxes[k].height() / 2) for k in keys}

    def axis_of(a, b):
        push = [half[a][i] + half[b][i] + gap - abs(centres[a][i] - centres[b][i]) for i in (0, 1)]
        return 0 if push[0] <= push[1] else 1

    pos = [{}, {}]
    for axis in (0, 1):
        lohi = {k: (boxes[k].left, boxes[k].right) if axis == 0 else (boxes[k].bottom, boxes[k].top) for k in keys}
        done = pos[axis]
        for k in sorted(keys, key=lambda k: (centres[k][axis], centres[k][1 - axis], k)):
            lo, hi = lohi[k]
            at = centres[k][axis] - (lo + hi) / 2
            for other, previous in done.items():
                if axis_of(k, other) == axis:
                    at = max(at, previous + lohi[other][1] + gap - lo)
            done[k] = _ceil_grid(at, step)
    placed = {k: db.Trans(int(pos[0][k]), int(pos[1][k])) for k in keys}
    extent = db.Box()
    for k, t in placed.items():
        extent += t * boxes[k]
    return placed, extent


def _start(boxes, points, kinds, step, gap):
    """Starting centres: the schematic arrangement when every key has a symbol position, else rows of pMOS,
    nMOS and the rest (as parking does)."""
    if points and all(k in points for k in boxes):
        placed, _ = _place_level(boxes, points, step, gap)
    else:
        return _rows(boxes, kinds, gap)
    return {k: ((t * boxes[k]).center().x, (t * boxes[k]).center().y) for k, t in placed.items()}


def _rows(boxes, kinds, gap):
    """Centres of rows of pMOS, then nMOS, then the rest, in name order (parking's arrangement)."""
    placed, y = {}, 0
    for kind in ("p", "n", ""):
        row = [k for k in sorted(boxes) if kinds.get(k, "") == kind]
        if not row:
            continue
        x, height = 0, max(boxes[k].height() for k in row)
        for k in row:
            placed[k] = db.Trans(x - boxes[k].left, y - boxes[k].top)
            x += boxes[k].width() + gap
        y -= height + gap
    return {k: ((t * boxes[k]).center().x, (t * boxes[k]).center().y) for k, t in placed.items()}


def _cost(placed, extent, boxes, members, pin_nets, weight, kinds, size):
    centre = {k: (t * boxes[k]).center() for k, t in placed.items()}
    total = 0.0
    for net, keys in members.items():
        pts = [centre[k] for k in keys] + pin_nets.get(net, [])
        if len(pts) > 1:
            xs, ys = [p.x for p in pts], [p.y for p in pts]
            total += weight(net) * (max(xs) - min(xs) + max(ys) - min(ys))
    for pol in ("p", "n"):
        hull = db.Box()
        for k, t in placed.items():
            if kinds.get(k) == pol:
                hull += t * boxes[k]
        if hull.empty():
            continue
        for k, t in placed.items():
            if kinds.get(k) and kinds[k] != pol and (t * boxes[k]).overlaps(hull):
                total += WELL_PENALTY * size
    return total + AREA_WEIGHT * (extent.width() + extent.height())


def _spring_level(boxes, points, nets, kinds, weight, pins, step, gap, rng):
    """One hierarchy level by its nets. Springs: every net a clique of its devices (and the anchors on it),
    weighted ``weight(net) / (pins - 1)``, plus a weak pull to the starting arrangement; solved once
    (quadratic placement). Then legalised and refined by simulated annealing (swap two, or shift one) on the
    weighted half-perimeter wirelength of the legal placement, the well mixing and the area."""
    import numpy as np
    keys = sorted(boxes)
    index = {k: i for i, k in enumerate(keys)}
    start = _start(boxes, points, kinds, step, gap)
    members = {}
    for k in keys:
        for net in sorted(nets.get(k, ())):
            members.setdefault(net, []).append(k)
    pin_nets = {}
    for at, on in pins:
        for net in on:
            if net in members:
                pin_nets.setdefault(net, []).append(at)

    n = len(keys)
    a = np.zeros((n, n))
    bx, by = np.zeros(n), np.zeros(n)
    for k, i in index.items():
        a[i, i] += QP_START
        bx[i] += QP_START * start[k][0]
        by[i] += QP_START * start[k][1]
    for net, ks in members.items():
        anchors = pin_nets.get(net, [])
        count = len(ks) + len(anchors)
        if count < 2:
            continue
        w = weight(net) / (count - 1)
        for u, ku in enumerate(ks):
            i = index[ku]
            for kv in ks[u + 1:]:
                j = index[kv]
                a[i, i] += w
                a[j, j] += w
                a[i, j] -= w
                a[j, i] -= w
            for p in anchors:
                a[i, i] += w
                bx[i] += w * p.x
                by[i] += w * p.y
    xs, ys = np.linalg.solve(a, bx), np.linalg.solve(a, by)
    centres = {k: (float(xs[i]), float(ys[i])) for k, i in index.items()}

    size = median(max(b.width(), b.height()) for b in boxes.values()) + gap

    def evaluate(c):
        placed, extent = _legalise(boxes, c, step, gap)
        return _cost(placed, extent, boxes, members, pin_nets, weight, kinds, size), placed, extent

    # anneal from the better of the springs' result and the starting arrangement
    starts = [centres, start] + ([_rows(boxes, kinds, gap)] if points else [])
    runs = [(evaluate(c), c) for c in starts]
    (cur_cost, placed, extent), current = min(runs, key=lambda r: r[0][0])
    best = (cur_cost, placed, extent)
    moves = min(ANNEAL_CAP, ANNEAL_MOVES * n) if 2 <= n <= ANNEAL_MAX else 0
    t0 = 0.05 * cur_cost + 1.0
    for it in range(moves):
        temperature = t0 * 1e-3 ** (it / moves)
        trial = dict(current)
        if rng.random() < 0.5:
            u, v = rng.sample(keys, 2)
            trial[u], trial[v] = trial[v], trial[u]
        else:
            k = rng.choice(keys)
            trial[k] = (trial[k][0] + rng.uniform(-1, 1) * size, trial[k][1] + rng.uniform(-1, 1) * size)
        cost, t_placed, t_extent = evaluate(trial)
        if cost <= cur_cost or rng.random() < exp((cur_cost - cost) / temperature):
            current, cur_cost = trial, cost
            if cost < best[0]:
                best = (cost, t_placed, t_extent)
    tidy = evaluate(_aligned(best[1], boxes))
    if tidy[0] <= TIDY_SLACK * best[0]:
        best = tidy
    return best[1], best[2]


def _aligned(placed, boxes):
    """Centres with the devices of each row (vertical spans overlapping, transitively) on the row's median
    centre line."""
    centre = {k: (t * boxes[k]).center() for k, t in placed.items()}
    spans = sorted(((t * boxes[k]).bottom, (t * boxes[k]).top, k) for k, t in placed.items())
    rows, top = [], None
    for bottom, upper, k in spans:
        if top is None or bottom >= top:
            rows.append([])
            top = upper
        rows[-1].append(k)
        top = max(top, upper)
    out = {}
    for row in rows:
        y = median(centre[k].y for k in row)
        out.update({k: (centre[k].x, y) for k in row})
    return out


def _base(name):
    """``XM1`` for ``XM1#3`` (a copy of an m > 1 device), the name otherwise."""
    return name.rsplit("#", 1)[0] if "#" in name.rsplit("/", 1)[-1] else name


def _copy(name):
    tail = name.rsplit("/", 1)[-1]
    return int(tail.rsplit("#", 1)[1]) if "#" in tail and tail.rsplit("#", 1)[1].isdigit() else 0


def _cluster_order(rels, group, full):
    """The order of a matched group's leaves in its row: devices in ``group`` order, the copies of a pair
    interleaved A B B A A B ... (common centroid along the row); otherwise each device's copies in turn."""
    by_dev = {}
    for rel in rels:
        by_dev.setdefault(_base(full[rel]).upper(), []).append(rel)
    for v in by_dev.values():
        v.sort(key=lambda r: _copy(full[r]))
    devs = [d.upper() for d in group if d.upper() in by_dev]
    if len(devs) == 2 and len(by_dev[devs[0]]) == len(by_dev[devs[1]]):
        a, b = by_dev[devs[0]], by_dev[devs[1]]
        out = []
        for i in range(len(a)):
            out += [a[i], b[i]] if i % 2 == 0 else [b[i], a[i]]
        return out
    return [r for d in devs for r in by_dev[d]]


def _clusters(boxes, points, nets, kinds, children_trans, full, ctx, prefix):
    """Merge the leaves of each matched group (``ctx.groups``, schematic device names) present at this level into
    one leaf: its devices side by side in one row, tops aligned, ``ctx.gap`` apart (PLC-1 keeps pairs
    together)."""
    for gi, group in enumerate(ctx.groups):
        want = {d.upper() for d in group}
        rels = [rel for rel in boxes if rel in full and _base(full[rel]).upper() in want]
        if len({_base(full[r]).upper() for r in rels}) < 2:
            continue
        order = _cluster_order(rels, group, full)
        key = f"<match{gi}>"
        trans, box, x = {}, db.Box(), 0
        for rel in order:
            b = boxes[rel]
            t = db.Trans(x - b.left, -b.top)
            trans[full[rel]] = t
            box += t * b
            x += b.width() + ctx.gap
        boxes[key] = box
        pts = [points[r] for r in order if r in points]
        if pts:
            points[key] = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        nets[key] = set().union(*(nets[r] for r in order))
        pols = {kinds[r] for r in order}
        kinds[key] = pols.pop() if len(pols) == 1 else ""
        children_trans[key] = trans
        for r in order:
            for d in (boxes, points, nets, kinds, children_trans):
                d.pop(r, None)


def _solve_tree(items, prefix, ctx):
    """Recursively place ``items`` bottom-up, keeping each flattened block's devices grouped. ``ctx`` supplies the
    symbol lookup (``point``), each leaf's orientation (``base``) and the solver of one level (``level``)."""
    leaves = {}
    groups = {}
    for name, cell, spec in items:
        rel = name[len(prefix):] if prefix else name
        if "/" in rel:
            head = rel.split("/", 1)[0]
            groups.setdefault(head, []).append((name, cell, spec))
        else:
            leaves[rel] = (name, cell, spec)

    boxes, points, nets, kinds = {}, {}, {}, {}
    children_trans = {}

    for rel, (name, cell, spec) in leaves.items():
        at = ctx.point(name)
        box = cell.bbox()
        if box.empty() or (at is None and ctx.needs_points):
            continue
        base = ctx.base(name, spec, at)
        ctx.base_transforms[name] = base
        boxes[rel] = base * box
        if at is not None:
            points[rel] = (at[0], -at[1])  # xschem's y increases down the screen
        nets[rel] = _nets(spec)
        kinds[rel] = _polarity(spec)
        children_trans[rel] = {name: db.Trans()}
    if ctx.groups:
        _clusters(boxes, points, nets, kinds, children_trans, {rel: v[0] for rel, v in leaves.items()}, ctx, prefix)

    for head, sub_items in sorted(groups.items()):
        block_path = prefix + head
        sub_trans, sub_extent = _solve_tree(sub_items, block_path + "/", ctx)
        if not sub_trans:
            continue
        at = ctx.point(block_path)
        if at is not None:
            pts = (at[0], -at[1])
        else:
            coords = [c for c in (ctx.point(n) for n in sub_trans) if c is not None]
            pts = (sum(c[0] for c in coords) / len(coords), -sum(c[1] for c in coords) / len(coords)) \
                if coords else None
        if pts is None and ctx.needs_points:
            continue
        # Top-level flattened blocks become rooms with ``room_margin`` around their devices.
        margin = ctx.room_margin
        block_box = sub_extent.enlarged(margin, margin) if not prefix and margin > 0 else sub_extent
        boxes[head] = block_box
        if pts is not None:
            points[head] = pts
        nets[head] = set().union(*(_nets(spec) for _, _, spec in sub_items))
        kinds[head] = ""
        children_trans[head] = sub_trans

    if not boxes:
        return {}, db.Box()

    placed, extent = ctx.level(boxes, points, nets, kinds, prefix)
    out = {}
    for key, trans in placed.items():
        for name, sub_trans in children_trans[key].items():
            out[name] = trans * sub_trans
    return out, extent


class _Context:
    def __init__(self, symbols, step, gap, room_margin, needs_points, level, orientations=None, groups=()):
        self.symbols = symbols or {}
        self.groups = [list(g) for g in groups or ()]
        self.step, self.gap, self.room_margin = step, gap, room_margin
        self.needs_points = needs_points
        self.level = level
        self.orientations = orientations or {}
        self.base_transforms = {}

    def point(self, path):
        return _lookup_symbol(self.symbols, path)

    def base(self, name, spec, at):
        if name in self.orientations:
            return self.orientations[name]
        if at is not None and (spec or {}).get("kind") == "block":
            return _xschem_to_klayout_trans(at[2], at[3])
        return db.Trans()


def _grid(layout, pdk):
    return (Fraction(str(pdk.grid)) / Fraction(str(layout.dbu))).numerator


def _below(layout, placed, extent, base_transforms, occupied, step, gap, keep_x=False):
    """``placed`` moved as one below ``occupied`` (left-aligned with it unless ``keep_x``); returns the DCplxTrans
    of each cell and the new union bounds."""
    left = occupied.left if not occupied.empty() else 0
    bottom = occupied.bottom if not occupied.empty() else 0
    dx = 0 if keep_x else _ceil_grid(left - extent.left, step)
    offset = db.Trans(dx, floor((bottom - extent.top - gap) / step) * step)
    placements = {name: (offset * trans * base_transforms[name]).to_dtype(layout.dbu)
                  for name, trans in placed.items()}
    return placements, occupied + offset * extent


def schematic(layout, pdk, cells, symbols, occupied, channel, *, room_margin=1.0, groups=()):
    """Place cells with symbol coordinates below ``occupied``. Return their transforms and union bounds.

    A pair keeps its schematic order on the axis where the symbols are further apart in pitch units.
    Each axis is solved in that order using the cells' actual bounding boxes. Flattened blocks are solved
    bottom-up inside non-overlapping room bounds; kept block cells take their block symbol's orientation,
    while leaf PCells keep their native orientation. Unmatched cells are left for the caller to park.
    """
    placed, extent, ctx = solve(layout, pdk, cells, channel, mode="schematic", symbols=symbols,
                                room_margin=room_margin, groups=groups)
    if not placed:
        return {}, occupied
    return _below(layout, placed, extent, ctx.base_transforms, occupied, ctx.step, ctx.gap)


def connectivity(layout, pdk, cells, occupied, channel, *, symbols=None, anchors=(), room_margin=1.0, seed=0,
                 groups=()):
    """Place cells by their nets below ``occupied``: springs along the nets, then a short annealing run on the
    legalised wirelength (see ``_spring_level``). ``symbols`` (as for ``schematic``) give the starting
    arrangement where present; ``anchors`` [(DPoint, nets)] are devices already placed, which pull new devices
    toward them along x (the result keeps its x and goes below ``occupied``). Returns transforms and bounds."""
    placed, extent, ctx = solve(layout, pdk, cells, channel, mode="connectivity", symbols=symbols,
                                anchors=anchors, room_margin=room_margin, seed=seed, groups=groups)
    if not placed:
        return {}, occupied
    return _below(layout, placed, extent, ctx.base_transforms, occupied, ctx.step, ctx.gap, keep_x=bool(anchors))


def solve(layout, pdk, cells, channel, *, mode, symbols=None, anchors=(), room_margin=1.0, seed=0,
          orientations=None, groups=()):
    """(placed {name: Trans in dbu, without each cell's own orientation}, extent, context) of ``cells`` in a
    frame of their own. ``mode``: "schematic" (symbol positions; cells without one are left out),
    "connectivity", or "park" (rows of pMOS, nMOS and the rest). ``orientations`` {name: Trans} fixes a cell's
    rotation/mirror (Place again keeps them). ``groups`` [[device, ...]] (schematic names, with their instance
    path) are matched groups: in the schematic and connectivity modes each is placed as one row of its devices."""
    cells = list(cells)
    step = _grid(layout, pdk)
    gap = _ceil_grid(channel / layout.dbu, step)
    margin = _ceil_grid(room_margin / layout.dbu, step) if room_margin else 0
    if mode == "schematic":
        def level(boxes, points, nets, kinds, prefix):
            return _place_level(boxes, points, step, gap)
        ctx = _Context(symbols, step, gap, margin, True, level, orientations, groups)
    elif mode == "park":
        def level(boxes, points, nets, kinds, prefix):
            return _legalise(boxes, _start(boxes, {}, kinds, step, gap), step, gap)
        ctx = _Context(None, step, gap, margin, False, level, orientations)
    elif mode == "connectivity":
        weights = net_weights([spec for _, _, spec in cells])
        pins = [(db.Point(round(p.x / layout.dbu), round(p.y / layout.dbu)), set(n)) for p, n in anchors]

        def level(boxes, points, nets, kinds, prefix):
            # one generator per level, seeded by its path: the result does not depend on the order levels run
            rng = random.Random(f"{seed}:{prefix}")
            return _spring_level(boxes, points, nets, kinds, weights, () if prefix else pins, step, gap, rng)
        ctx = _Context(symbols, step, gap, margin, False, level, orientations, groups)
    else:
        raise ValueError(f"Unknown placement mode {mode!r}")
    if not cells:
        return {}, db.Box(), ctx
    placed, extent = _solve_tree(cells, "", ctx)
    return placed, extent, ctx


def place_again(layout, top, sidecar, table, names, mode="connectivity", *, room=None, symbols=None, seed=0,
                groups=()):
    """Place the linked instances ``names`` of ``top`` again (PLC-1), as one group, by ``mode`` ("connectivity",
    "schematic" with ``symbols`` from the linked sheet, or "park"). Each keeps its orientation; the other linked
    instances anchor the connectivity mode.

    With ``room`` (a room path) the group goes into that room's top left corner; ``overflow`` in the report says
    it is larger than the room. Without, it stays where the selection was (its top left corner), unless that
    would overlap other instances: then it goes below the cell. Wires stay where they are: run the check to see
    what they no longer reach. Shared well groups whose members all moved are generated again.

    Returns {"moved", "unplaced" (no symbol position), "overflow", "below", "well_groups",
    "well_groups_refused"}."""
    from klayout_tools.core import props
    from . import rooms as rooms_mod
    from .importer import PLACEMENTS, channel, instances_by_name

    if mode not in PLACEMENTS:
        raise ValueError(f"Unknown placement mode {mode!r}")
    if mode == "schematic" and not symbols:
        raise ValueError("Schematic placement needs the linked xschem sheet's symbol positions")
    insts = instances_by_name(top)
    names = sorted(set(names))
    if not names:
        raise ValueError("Select linked instances, or a room, to place again")
    unknown = [n for n in names if n not in insts]
    if unknown:
        raise ValueError("Not linked instances of %s: %s" % (top.name, ", ".join(unknown)))
    for n in names:
        if insts[n].is_complex() or insts[n].is_regular_array():
            raise ValueError(f"{n} has a magnified, angled or arrayed placement; place it by hand")
    specs = sidecar.get("instances", {})
    cells = [(n, insts[n].cell, specs.get(n, {})) for n in names]
    orientations = {n: db.Trans(insts[n].trans.rot, insts[n].trans.is_mirror(), 0, 0) for n in names}
    anchors = []
    for n, inst in sorted(insts.items()):
        terms = specs.get(n, {}).get("terminals")
        if n not in names and isinstance(terms, dict):
            anchors.append((inst.dbbox().center(), {v for v in terms.values() if v}))
    gap_um = channel(layout, top, cells, table)
    placed, extent, ctx = solve(layout, table, cells, gap_um, mode=mode, symbols=symbols,
                                anchors=anchors if mode == "connectivity" else (), room_margin=rooms_mod.MARGIN,
                                seed=seed, orientations=orientations, groups=groups)
    if not placed:
        raise ValueError("None of the selected instances has a symbol position in the schematic")
    step, gap = ctx.step, ctx.gap
    moving = [n for n in names if n in placed]

    # shared well groups that move as a whole are rebuilt; their ring is no obstacle meanwhile
    group_of = {n: insts[n].property(props.WELL_MEMBER) for n in moving if insts[n].property(props.WELL_MEMBER)}
    whole = {g for g in set(group_of.values())
             if {m for m, i in insts.items() if i.property(props.WELL_MEMBER) == g} <= set(moving)}
    others = []
    for inst in top.each_inst():
        ident = inst.property(props.WELL_GROUP)
        if isinstance(ident, str) and ident.split(":", 1)[0] in whole:
            continue
        if any(inst == insts[n] for n in moving):
            continue
        others.append(inst.bbox())

    # the devices' own outline (the solver's extent also holds the room margin round a block's devices)
    extent = db.Box()
    for n, t in placed.items():
        extent += t * ctx.base_transforms[n] * insts[n].cell.bbox()
    report = {"moved": moving, "unplaced": [n for n in names if n not in placed], "overflow": False,
              "below": False, "well_groups": [], "well_groups_refused": []}
    if room is not None:
        have = rooms_mod.read(layout, top)
        if room not in have:
            raise ValueError(f"No room {room} in {top.name}")
        box = have[room]["box"].to_itype(layout.dbu)
        inner = box.enlarged(-ctx.room_margin, -ctx.room_margin)
        report["overflow"] = extent.width() > inner.width() or extent.height() > inner.height()
        corner = (inner.left, inner.top)
    else:
        old = db.Box()
        for n in moving:
            old += insts[n].bbox()
        corner = (old.left, old.top)
    offset = db.Trans(_ceil_grid(corner[0] - extent.left, step), floor((corner[1] - extent.top) / step) * step)
    if room is None and any((offset * extent).enlarged(gap, gap).overlaps(b) for b in others):
        report["below"] = True
        occupied = db.Box()
        for b in others:
            occupied += b
        result, _ = _below(layout, placed, extent, ctx.base_transforms, occupied, step, gap)
    else:
        result = {n: (offset * t * ctx.base_transforms[n]).to_dtype(layout.dbu) for n, t in placed.items()}
    for n, t in result.items():
        insts[n].dcplx_trans = t

    if whole:
        from . import well_groups
        for g in sorted(whole):
            members = sorted(m for m, i in instances_by_name(top).items() if i.property(props.WELL_MEMBER) == g)
            try:
                well_groups.make(layout, top, sidecar, table, members)
                report["well_groups"].append(members)
            except ValueError as error:
                report["well_groups_refused"].append((members, str(error)))
    return report
