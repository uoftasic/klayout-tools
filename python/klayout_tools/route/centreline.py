"""The centreline of a wire that has no record of one (RTE-10): wiring a design script drew, drawn by hand and made
editable, or changed since it was routed.

``recover`` reads it from the wire's shapes: the merged metal on each layer (a piece), the vias between the pieces, and
in each piece the shortest way along which a square as wide as the wire fits, from via to via or to the far end. It
takes a wire that is one line from end to end, at right angles and as wide everywhere as the router would draw it (the
minimum of each layer, or one width on all of them). Small metal beside that line is a landing pad or an area patch,
which the router draws again its own way; anything longer than ``PATCH`` is a branch or another width, and the wire is
refused."""

import heapq

import klayout.db as db

from .branches import width_of

PATCH = 0.5                 # um: the longest metal beside the line that is not a branch
NEAR_VIA = 0.2              # um: a piece that reaches no farther than this from its via is the via's pad
MOST_POINTS = 4000          # of the grid in one piece: more corners than a wire has


class NotAWire(Exception):
    """The shapes are not one line; the message says what they are."""


def _grid(region, width, points):
    """(xs, ys, {(i, j): neighbours}): the lines along which a square of side ``width`` (dbu) fits in ``region``, at the
    corners of the area its centre can take and at ``points``. None if it fits nowhere."""
    half = width // 2
    room = region.sized(-(half - 1)).merged()
    if room.is_empty():
        return None
    xs, ys = {p.x for p in points}, {p.y for p in points}
    for poly in room.each():
        for p in poly.each_point_hull():
            xs |= {p.x - 1, p.x + 1}
            ys |= {p.y - 1, p.y + 1}
    if len(xs) * len(ys) > MOST_POINTS:
        raise NotAWire("it has too many corners")
    xs, ys, metal = sorted(xs), sorted(ys), region.merged()

    def fits(a, b):
        return (db.Region(db.Box(a, b).enlarged(half, half)) - metal).is_empty()

    near = {(i, j): [] for i, x in enumerate(xs) for j, y in enumerate(ys) if fits(db.Point(x, y), db.Point(x, y))}
    for i, j in near:
        for n in ((i + 1, j), (i, j + 1)):
            if n in near and fits(db.Point(xs[i], ys[j]), db.Point(xs[n[0]], ys[n[1]])):
                near[i, j].append(n)
                near[n].append((i, j))
    return xs, ys, near


def _walk(grid, start):
    """{(place, direction): (length, bends, the one before)} of the shortest ways from ``start`` to every place, those
    with the fewest bends."""
    xs, ys, near = grid
    best, length = {}, {}
    heap = [(0, 0, start, "", None)]
    while heap:
        d, bends, at, way, before = heapq.heappop(heap)
        if (at, way) in best or d > length.setdefault(at, d):
            continue
        best[at, way] = d, bends, before
        for n in near[at]:
            turn = "v" if n[0] == at[0] else "h"
            step = abs(xs[n[0]] - xs[at[0]]) + abs(ys[n[1]] - ys[at[1]])
            heapq.heappush(heap, (d + step, bends + (way not in ("", turn)), n, turn, (at, way)))
    return best


def _farthest(best):
    return max(best, key=lambda end: (best[end][0], -best[end][1], end))


def _line(poly, width, vias, dbu):
    """[Point]: the line of the piece ``poly`` drawn ``width`` (dbu) wide, between its ``vias`` (none, one or two
    Points) and its ends; None if it isn't such a line."""
    half = width // 2
    region = db.Region(poly)
    for p in vias:
        region.insert(db.Box(p, p).enlarged(half, half))        # a wire may end short of its via's far side
    grid = _grid(region, width, vias)
    if grid is None:
        return None
    xs, ys, near = grid

    def place(p):
        return xs.index(p.x), ys.index(p.y)

    if len(vias) == 2 and vias[0] != vias[1]:
        best = _walk(grid, place(vias[0]))
        end = min((e for e in best if e[0] == place(vias[1])), key=lambda e: best[e][:2], default=None)
        if end is None:
            return None
    elif vias:
        best = _walk(grid, place(vias[0]))
        end = _farthest(best) if len(vias) == 1 else (place(vias[0]), "")
    else:                                                       # from end to end of the longest stretch
        left, found = set(near), []
        while left:
            best = _walk(grid, min(left))
            left -= {at for at, _ in best}
            best = _walk(grid, _farthest(best)[0])
            found.append((best[_farthest(best)][0], -len(found), best))
        best = max(found, key=lambda f: f[:2])[2]
        end = _farthest(best)
    line = []
    while end is not None:
        (i, j), _ = end
        p, end = db.Point(xs[i], ys[j]), best[end][2]
        if len(line) > 1 and (line[-2].x == line[-1].x == p.x or line[-2].y == line[-1].y == p.y):
            line.pop()                                          # the middle of a straight stretch
        line.append(p)
    line.reverse()
    pad = int(round(NEAR_VIA / dbu))
    if len(vias) == 1 and max(abs(line[-1].x - line[0].x), abs(line[-1].y - line[0].y)) <= max(width, pad):
        line = line[:1]
    drawn = db.Region([db.Box(p, p).enlarged(pad, pad) for p in vias])
    for a, b in zip(line, line[1:] or line):
        drawn.insert(db.Box(a, b).enlarged(half, half))
    rest = (db.Region(poly) - drawn).sized(-2).merged()
    longest = max((max(p.bbox().width(), p.bbox().height()) for p in rest.each()), default=0)
    return line if longest <= PATCH / dbu else None


def _wide(poly):
    """The width (dbu) most of the outline of ``poly`` is apart."""
    box = poly.bbox()
    least = min(box.width(), box.height())
    if poly.is_box():
        return least
    lengths = {}
    for pair in db.Region(poly).width_check(least + 1, False, db.Region.Projection, None, None, None).each():
        lengths[pair.distance()] = lengths.get(pair.distance(), 0) + pair.first.length()
    return max(lengths, key=lengths.get, default=least)


def recover(layout, table, shapes):
    """([(layer name, Point)], width in um or None for the minimum) of the wire made of ``shapes`` [(layer index,
    Shape)]. A via onto metal that is not the wire's own ends on that metal's layer. Raises NotAWire."""
    dbu = layout.dbu
    metals = [metal for metal, _, _, _ in table.stack]
    if any(not s.polygon.is_rectilinear() for _, s in shapes):
        raise NotAWire("it is not all at right angles")

    def on(name):
        li = layout.find_layer(*table.layer(name)) if name in table.layers else None
        return db.Region([s.polygon for at, s in shapes if li is not None and at == li]).merged()

    pieces = [(level, poly) for level, metal in enumerate(metals) for poly in on(metal).each()]
    if any(poly.holes() for _, poly in pieces):
        raise NotAWire("it is a ring")
    vias = []                                       # ((piece below or None, piece above or None), level below, Point)
    for level, (_, cut, _, _) in enumerate(table.stack[:-1]):
        cuts = on(cut) if cut else db.Region()
        if cuts.is_empty():
            continue
        space = max(rule.value for key in ("_s", "_s_array") if (rule := table.rules.get(cut + key)) is not None)
        for array in cuts.sized(int(round(space / dbu / 2)) + 1).merged().each():       # one via, or an array of them
            p = array.bbox().center()
            found = [{next((i for i, (at, metal) in enumerate(pieces) if at == want and metal.inside(q)), None)
                      for one in cuts.interacting(db.Region(array)).each() for q in [one.bbox().center()]}
                     for want in (level, level + 1)]
            if any(len(names) > 1 for names in found):
                raise NotAWire("one of its vias joins several pieces")
            vias.append((tuple(names.pop() for names in found), level, p))
    of = [[v for v, (pair, _, _) in enumerate(vias) if i in pair] for i in range(len(pieces))]
    if any(len(v) > 2 for v in of):
        raise NotAWire("more than two vias land on one piece of it")

    given = max((w for _, s in shapes if (w := width_of(s))), default=None)
    lines, widths = [], []
    for (level, poly), here in zip(pieces, of):
        least = int(round(table.width_space(metals[level])[0] / dbu))
        tries = [least, max(least, _wide(poly) // 2 * 2)] if given is None else [max(least, int(round(given / dbu)))]
        line = None
        for width in dict.fromkeys(tries):
            line = _line(poly, width, [vias[v][2] for v in here], dbu)
            if line is not None:
                break
        if line is None:
            raise NotAWire("it branches or changes its width")
        lines.append(line)
        if len(line) > 1:
            widths.append((width, least))
    wide = max((width for width, least in widths if width > least), default=0)
    if any(width != max(least, wide) for width, least in widths):
        raise NotAWire("it changes its width")
    nodes = _joined(metals, pieces, vias, of, lines)
    return nodes, given or (wide * dbu if wide else None)


def _joined(metals, pieces, vias, of, lines):
    """The lines of the pieces and the vias between them as one list of nodes, from end to end."""
    inner = [[v for v in here if None not in vias[v][0]] for here in of]
    i = next((i for i in range(len(pieces)) if len(inner[i]) < 2), None)
    if i is None:
        raise NotAWire("it is a ring")

    def outside(v):
        """The node of via ``v`` on the metal that is not the wire's own."""
        (below, _), level, p = vias[v]
        return metals[level if below is None else level + 1], p

    nodes, seen, entry = [], set(), None
    while True:
        seen.add(i)
        leave = next((v for v in inner[i] if v != entry), None)
        if entry is None:
            entry = next((v for v in of[i] if v != leave), None)
            if entry is not None:
                nodes.append(outside(entry))
        line = lines[i]
        if (entry is not None and line[0] != vias[entry][2]) or (
                entry is None and leave is not None and line[-1] != vias[leave][2]):
            line = line[::-1]
        nodes += [(metals[pieces[i][0]], p) for p in line]
        if leave is None:
            last = next((v for v in of[i] if v != entry), None)
            if last is not None:
                nodes.append(outside(last))
            break
        below, above = vias[leave][0]
        i, entry = (above if below == i else below), leave
        if i in seen:
            raise NotAWire("it is a ring")
    if len(seen) != len(pieces):
        raise NotAWire("it is in several parts")
    return nodes
