"""What a wire keeps away from, box by box, and how to show it while a wire is being drawn (roadmap RTE-1).

``maze.Router.walls`` lists a layer's obstacles as ``Wall`` boxes, each with the distance metal keeps from it. The
router marks its grid from them, and ``halo`` grows the same boxes for the Route tool to shade, so what is shaded is
what the router refuses. ``gap`` measures from the end of a stopped wire to the wall that stopped it.
"""

from dataclasses import dataclass
from math import hypot

import klayout.db as db

from klayout_tools.core.units import um

from . import slant

CORNER_POINTS = 32       # points on a full circle of the round corners


@dataclass
class Wall:
    box: db.Box             # dbu
    space: int              # how far metal stays away from the box, dbu
    square: bool = False    # measured along x and y alone (Magic's growth), else Euclidean
    what: str = ""          # what it is, where it isn't metal of another net
    inside: int = 0         # how far the box reaches past what the rule measures from, dbu
    shape: db.Polygon = None    # the wall itself, convex, where it has 45 degree edges (``box`` is around it)

    def apart(self, box):
        """(distance, x and y of the nearest point of ``box``, x and y of the nearest point of the wall), dbu."""
        if self.shape is not None:
            distance, a, b = slant.apart(db.Polygon(box), self.shape, self.square)
            return distance, (a.x, a.y), (b.x, b.y)
        x0, x1 = _nearest(box.left, box.right, self.box.left, self.box.right)
        y0, y1 = _nearest(box.bottom, box.top, self.box.bottom, self.box.top)
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        return (max(dx, dy) if self.square else hypot(dx, dy)), (x0, y0), (x1, y1)


@dataclass
class Gap:
    edge: db.DEdge          # from the wire to the wall, um
    value: float            # um, as the rule measures
    least: float
    text: str               # "met1 space 0.15 (min 0.14)"


def _nearest(a0, a1, b0, b1):
    """The points of the intervals ``a`` and ``b`` nearest each other; the middle of what they share."""
    if a1 < b0:
        return a1, b0
    if b1 < a0:
        return a0, b1
    middle = (max(a0, b0) + min(a1, b1)) // 2
    return middle, middle


def halo(walls, window):
    """The boxes of ``walls`` grown by their distances, with round corners where the rule is Euclidean, as one merged
    Region (dbu) within ``window``: metal that overlaps it is too close to something."""
    out = db.Region()
    for wall in walls:
        if wall.shape is not None:
            r = db.Box(-wall.space, -wall.space, wall.space, wall.space)
            out.insert(wall.shape.minkowski_sum(r if wall.square else db.Polygon.ellipse(r, CORNER_POINTS), False))
            continue
        grown = wall.box.enlarged(wall.space, wall.space)
        out.insert(grown if wall.square else db.Polygon(grown).round_corners(0, wall.space, CORNER_POINTS))
    return out.merged() & db.Region(window)


def gap(walls, layer, end, ahead, dbu):
    """The Gap between a wire's end (``end``, its last square, dbu Box) and the wall that keeps it from the next square
    (``ahead``); None if no wall does (the edge of the window). ``layer``: the metal's name."""
    stops = [(wall.space - wall.apart(ahead)[0], k) for k, wall in enumerate(walls)]
    short, k = max(stops, default=(0, 0))
    if short <= 0:
        return None
    wall = walls[k]
    distance, a, b = wall.apart(end)
    value, least = (distance + wall.inside) * dbu, (wall.space + wall.inside) * dbu
    what = "to " + wall.what if wall.what else "space"
    return Gap(db.DEdge(a[0] * dbu, a[1] * dbu, b[0] * dbu, b[1] * dbu), value, least,
               "%s %s %s (min %s)" % (layer, what, um(value, below=least), um(least)))
