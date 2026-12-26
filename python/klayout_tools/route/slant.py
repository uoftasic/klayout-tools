"""45 degree stretches of a wire (roadmap RTE-20): their shape, and what goes with one that a right-angled wire has not.

The Route tool draws them (``interactive.Wiring``); the router reads them as metal like any other. In dbu:

* a stretch between two grid points is a strip at least the wire's width across (``half``), cut off square at both ends
  (``strip``), so where it meets a straight run the bend is mitred. All its corners are on the manufacturing grid. A
  strip that ends there is too narrow at its tip: the router puts the wire's end square on it;
* where a strip leaves the side of other metal, one of the two corners is a 45 degree notch, which the spacing rule
  forbids however wide the metal is. ``notches`` finds them, with the triangle that fills each one;
* a strip that was cut has a 45 degree tip, which the width rule forbids: ``trimmed`` cuts it back square;
* ``apart`` and ``near`` measure from a convex shape, for the grid of free nodes and the halos; ``beside`` finds the 45
  degree edges that run closer side by side than Magic allows, which is a fifth more than the rule.
"""

from math import ceil, hypot, isqrt

import klayout.db as db
import numpy as np

ROUNDS = 12         # ``trimmed`` cuts a wire back this often before it gives a piece up
SLACK = 4           # dbu
PADS = 5.0          # um from a cut within which vias are looked for
PARALLEL = (1 + 2 ** 0.5) / 2      # Magic lets two 45 degree edges side by side no closer than this times the spacing


def is_slanted(shape):
    """Whether a Region or polygon has a 45 degree edge (or any other that is not along x or y)."""
    if isinstance(shape, db.Region):
        return any(not poly.is_rectilinear() for poly in shape.each())
    return not shape.is_rectilinear()


def slanted(edge):
    return edge.p1.x != edge.p2.x and edge.p1.y != edge.p2.y


def half(width, grid):
    """Half the size along x (and y) of a strip that is at least ``width`` across, on the grid."""
    exact = width * width // 2 + width % 2               # (width / sqrt 2) squared, rounded up
    h = isqrt(exact)
    h += h * h < exact
    return -(-h // grid) * grid


def strip(a, b, hw, h):
    """The Polygon of the stretch from ``a`` to ``b`` (Points on one 45 degree line, or the same point twice for a
    stretch along (1, 1)) of a wire ``2 * hw`` wide, ``h`` being its ``half``."""
    if a.x > b.x:
        a, b = b, a
    s = -1 if b.y < a.y else 1
    points = [(a.x - hw, a.y - s * hw), (a.x - hw, a.y + s * (h - hw)), (b.x + hw - h, b.y + s * hw),
              (b.x + hw, b.y + s * hw), (b.x + hw, b.y + s * (hw - h)), (a.x + h - hw, a.y - s * hw)]
    return db.Polygon([db.Point(x, y) for x, y in points])


def pieces(region):
    """The convex pieces (Polygons) of a Region."""
    for poly in region.each():
        for piece in poly.decompose_trapezoids():
            yield db.Polygon(piece)


# ---------------------------------------------------------------------------------------- distances
def _edges(polygon):
    e = np.array([(e.x1, e.y1, e.x2, e.y2) for e in polygon.each_edge()], float)
    return e[:, 0], e[:, 1], e[:, 2] - e[:, 0], e[:, 3] - e[:, 1]


def distance(polygon, xs, ys):
    """Distances (array) from the points ``xs``, ``ys`` (arrays) to a convex Polygon; 0 inside it."""
    x0, y0, dx, dy = _edges(polygon)
    px, py = np.asarray(xs, float)[..., None] - x0, np.asarray(ys, float)[..., None] - y0
    t = np.clip((px * dx + py * dy) / (dx * dx + dy * dy), 0, 1)
    out = np.hypot(px - t * dx, py - t * dy).min(axis=-1)
    side = dx * py - dy * px                             # polygons run clockwise: inside is on the right
    return np.where((side <= 0).all(axis=-1), 0.0, out)


def near(polygon, shape, xs, ys, space, square=False):
    """Whether (array of bool) the convex Polygon ``shape`` centred on the points ``xs``, ``ys`` comes closer than
    ``space`` to the convex Polygon ``polygon``; ``square``: measured along x and y alone. ``shape`` has to be the same
    turned by 180 degrees."""
    grown = polygon.minkowski_sum(shape, False)
    if square:
        x0, y0, dx, dy = _edges(grown.minkowski_sum(db.Box(-space, -space, space, space), False))
        px, py = np.asarray(xs, float)[..., None] - x0, np.asarray(ys, float)[..., None] - y0
        return (dx * py - dy * px < 0).all(axis=-1)
    return distance(grown, xs, ys) < space


def apart(a, b, square=False):
    """(distance, Point of ``a``, Point of ``b``) where the convex Polygons ``a`` and ``b`` are nearest each other;
    ``square``: the larger of the distances along x and y."""
    if not (db.Region(a) & db.Region(b)).is_empty():
        p = (db.Region(a) & db.Region(b)).bbox().center()
        return 0.0, p, p
    best = None
    for one, other, swap in ((a, b, False), (b, a, True)):
        for p in one.each_point_hull():
            for e in other.each_edge():
                d = e.d()
                t = min(max(((p.x - e.x1) * d.x + (p.y - e.y1) * d.y) / d.sq_length(), 0), 1)
                q = db.Point(round(e.x1 + t * d.x), round(e.y1 + t * d.y))
                dx, dy = abs(p.x - e.x1 - t * d.x), abs(p.y - e.y1 - t * d.y)
                way = max(dx, dy) if square else hypot(dx, dy)
                if best is None or way < best[0]:
                    best = (way, q, p) if swap else (way, p, q)
    return best


def _lean(region):
    return db.Edges([e for e in region.edges().each() if slanted(e)])


def beside(region, space, others=None):
    """EdgePairs of the 45 degree edges of a merged Region that face one another (or those of the Region ``others``)
    side by side with less than ``PARALLEL`` times ``space`` between them."""
    edges, least = _lean(region), ceil(space * PARALLEL - SLACK / 4)
    if others is None:
        return edges.space_check(least, False, db.Metrics.Projection)
    return edges.separation_check(_lean(others), least, False, db.Metrics.Projection)


# ---------------------------------------------------------------------------------------- corners
def _corners(polygon):
    """(corner, unit vector back along the edge before it, that edge's length along x or y, the same for the edge after
    it, whether the metal is inside the corner) of the corners sharper than a right angle."""
    rings = [list(polygon.each_point_hull())] + [list(polygon.each_point_hole(n)) for n in range(polygon.holes())]
    for ring in rings:
        for before, at, after in zip(ring[-1:] + ring[:-1], ring, ring[1:] + ring[:1]):
            u, v = before - at, after - at
            if u.x * v.x + u.y * v.y <= 0:
                continue
            sizes = max(abs(u.x), abs(u.y)), max(abs(v.x), abs(v.y))
            if any(w.x and w.y and abs(w.x) != abs(w.y) for w in (u, v)):
                continue                                 # not at 45 degrees
            units = [db.Vector(w.x // n, w.y // n) for w, n in zip((u, v), sizes)]
            yield at, units[0], sizes[0], units[1], sizes[1], u.x * v.y - u.y * v.x > 0


def notches(region, space, grid):
    """[Polygon]: the triangles that fill the 45 degree notches of a merged Region so far out that ``space`` is kept."""
    out, reach = [], -(-space // grid) * grid
    for poly in region.each():
        if poly.is_rectilinear():
            continue
        for at, u, m, v, n, inside in _corners(poly):
            if not inside:
                t = min(reach, m, n)                     # no further than the shorter side: flush with what follows
                out.append(db.Polygon([at, at + u * t, at + v * t]))
    return out


def _across(box, edges, grid):
    """The Polygon that takes ``box`` out of a strip with the slanted ``edges`` along a cut square across it, whose
    corners are on the grid."""
    s = 1 if (edges[0].d().x > 0) == (edges[0].d().y > 0) else -1
    side = edges[0].x1 - s * edges[0].y1                 # x - s y is the same all along the edge
    corners = [(x, y) for x in (box.left, box.right) for y in (box.bottom, box.top)]

    def around(values):                                  # as far from ``side`` as the grid of the strip's corners goes
        step = 2 * grid
        return side + (min(values) - side) // step * step, side - (side - max(values)) // step * step
    low, high = around([x + s * y for x, y in corners])
    first, last = around([x - s * y for x, y in corners] + [e.x1 - s * e.y1 for e in edges])
    first, last = first - 2 * grid, last + 2 * grid
    return db.Polygon([db.Point((k + a) // 2, s * (k - a) // 2)
                       for k, a in ((low, first), (low, last), (high, last), (high, first))])


def _sides(left, box, width):
    """The two sides of the slanted strip of ``left`` (Region) that ``box`` is on; none where there is no strip."""
    groups = {}
    for e in left.edges().interacting(db.Region(box.enlarged(width, width))).each():
        if slanted(e) and e.length() > width:
            groups.setdefault((e.d().x > 0) == (e.d().y > 0), []).append(e)
    for group in groups.values():
        if {e.d().x > 0 for e in group} == {True, False} and any(e.clipped(box.enlarged(1, 1)) for e in group):
            return group
    return []


def _narrow(left, width):
    """[Box] around what of the Region ``left`` is narrower than ``width``."""
    bad = left.width_check(width, False, db.Metrics.Euclidian).polygons(1)
    if bad.is_empty():
        return []
    thin = width // 2 - SLACK                            # sizing rounds 45 degree edges to the dbu
    off = (left - left.sized(-thin).sized(thin)).sized(-SLACK).sized(SLACK).merged().interacting(bad)
    return [p.bbox() for p in (off if not off.is_empty() else bad).each()]


def _tip(at, straight, m, slant, n, grid):
    """The Polygon that cuts a 45 degree tip at ``at`` back: square across the strip whose end was cut along the
    ``straight`` edge (``m`` long), or square across the straight run cut along the ``slant`` edge (``n`` along x)."""
    if m * m < 2 * n * n:
        return db.Polygon([at, at + straight * m, at + slant * (-(-m // (2 * grid)) * grid)])
    return db.Polygon([at, at + slant * n, at + straight * n])


def trimmed(region, width, grid):
    """What is left of a wire with 45 degree stretches that was cut (Region): its tips cut back square, and what is
    narrower than ``width`` taken off."""
    left = region.merged()
    for k in range(ROUNDS):
        off = db.Region()
        for piece in left.each():
            for at, u, m, v, n, inside in _corners(piece):
                if inside:
                    off.insert(_tip(at, *((u, m, v, n) if not (u.x and u.y) else (v, n, u, m)), grid))
        if off.is_empty():
            for box in _narrow(left, width):
                edges = _sides(left, box, width)
                if edges:
                    off.insert(_across(box, edges, grid))
                if not edges:                            # on a straight run: past what is left of the bend
                    box = box.enlarged(k * width // 4, k * width // 4)
                off.insert(db.Box(box.left // grid * grid, box.bottom // grid * grid, -(-box.right // grid) * grid,
                                  -(-box.top // grid) * grid))
        if off.is_empty():
            return left
        left = (left - off).merged()
    bad = left.width_check(width, False, db.Metrics.Euclidian).polygons(1)      # it does not get wide enough
    return left.not_interacting(bad)


def pads(layout, cell, table, box, stays):
    """{layer index: Region}: the metal that the vias of ``cell`` need which are near ``box`` (as far as ``trimmed`` may
    reach) and stay: ``stays(layer index, shape)``."""
    out, reach = {}, round(PADS / layout.dbu)
    for k, (lower, cut_, below, above) in enumerate(table.stack[:-1]):
        li = layout.find_layer(*table.layer(cut_))
        if li is None:
            continue
        kept = db.Region([s.polygon for s in cell.shapes(li).each_touching(box.enlarged(reach, reach)) if stays(li, s)])
        for metal, enclosure in ((lower, below), (table.stack[k + 1][0], above)):
            index = layout.find_layer(*table.layer(metal))
            out[index] = out.get(index, db.Region()) + kept.sized(round(table.um(enclosure) / layout.dbu))
    return out


def cut(wire, region, needed, width, space, grid):
    """What is left of ``wire`` (Region) with ``region`` taken out of it but for ``needed``, the metal round its vias
    that stay: ``trimmed``, and a little more kept round those where the two would be too close to each other."""
    euclidean = db.Metrics.Euclidian
    for more in range(0, width + 1, 10 * grid):
        keep = needed.sized(more) & wire
        left = (trimmed(wire - (region - keep), width, grid) + keep).merged()
        if keep.is_empty() or left.width_check(width, False, euclidean).is_empty() and left.space_check(
                space, False, euclidean).is_empty():
            break
    return left
