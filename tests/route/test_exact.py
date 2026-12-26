"""Wires of the Route tool at the exact spacing beside a wall, between the router's 50 nm nodes (RTE-22), on both PDKs.

    python3 -m unittest tests.route.test_exact
"""

import functools
import os
import random
import unittest

import klayout.db as db
from tests.power._util import REPO

from klayout_tools import pdk
from klayout_tools.core import props
from klayout_tools.route import drag, maze
from klayout_tools.route.interactive import Wiring

METAL = {"sky130A": ("met1", "met2", "met3"), "gf180mcuD": ("metal1", "metal2", "metal3")}
OTA = os.path.join(REPO, "designs", "ota5t")


def both(test):
    """``test`` for each PDK."""
    @functools.wraps(test)
    def run(self):
        for name in METAL:
            with self.subTest(name):
                self.use(name)
                test(self)
    return run


class TestExact(unittest.TestCase):
    def use(self, name):
        self.pdk, self.table = name, pdk.get(name)
        self.space = round(self.table.width_space(METAL[name][0])[1] * 1000)

    def layout(self, *walls, pad=(0, 0, 500, 500)):
        """A layout with a pad to start on and ``walls`` ((metal 1 to 3, left, bottom, right, top), nm)."""
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("top")
        for n, *box in ((1, *pad),) + walls:
            self.top.shapes(self.metal(n)).insert(db.Box(*box))

    def metal(self, n):
        return self.ly.layer(*self.table.layer(METAL[self.pdk][n - 1]))

    def wiring(self, x=0.25, y=0.25, width=None, **kw):
        return Wiring(maze.Router(self.ly, self.top, self.table, width=width), db.DPoint(x, y), **kw)

    def x_first(self, w, dy, dx):
        """Set the bends of ``w`` so that a leg by (dy, dx) goes along x first."""
        w.flipped = False
        w.flipped = w._order(dy, dx) == "v"

    def half(self, w):
        return w.r.layers[w.z].w // 2

    @both
    def test_stops_at_the_spacing(self):
        """For a wall at every offset to the nodes: the gap is the minimum, whatever the wire's width."""
        for width in (None, 0.5):
            for off in range(0, 50, 5):
                left = 3000 + off
                self.layout((1, left, -3000, left + 2000, 3000))
                w = self.wiring(width=width)
                leg = w.preview(db.DPoint(3.5, 0.25))           # the cursor on the wall
                self.assertEqual(leg.corners[-1][1].x, left - self.space - self.half(w))
                self.assertEqual(w.gap(leg).text, "%s space %.2f (min %.2f)" % (
                    METAL[self.pdk][0], self.space / 1000, self.space / 1000))
                w.commit_leg(leg)
                self.assertEqual((w.violations, w.point), ([], leg.corners[-1]))
                again = w.preview(db.DPoint(3.5, 0.25))             # the mouse hasn't moved since the click
                self.assertEqual((again.corners, w.gap(again).text), ([w.point], w.gap(leg).text))

    def test_wide_metal(self):
        """Beside wide metal the wire keeps the wide-metal spacing."""
        self.use("sky130A")
        self.layout((1, 5015, -4000, 10000, 4000))
        w = self.wiring()
        leg = w.preview(db.DPoint(5.2, 0.25))
        self.assertEqual(leg.corners[-1][1].x, 5015 - round(self.table.um("met1_s_wide") * 1000) - 70)

    @both
    def test_only_beside_a_wall(self):
        """In the open the end is on the nodes; near a wall it goes to whichever is nearer the cursor."""
        self.layout((1, 3030, -3000, 5000, 3000))
        w = self.wiring()
        exact = 3030 - self.space - self.half(w)
        node = exact // 50 * 50
        self.assertGreater(exact, node + 5)
        for x, end in ((1513, 1500), (node + 1, node), (exact - 1, exact), (exact + 8, exact)):
            self.assertEqual(w.preview(db.DPoint(x / 1000, 0.25)).corners[-1][1].x, end, x)
        self.assertIsNone(w.gap(w.preview(db.DPoint(1.513, 0.25))))

    @both
    def test_slides_along(self):
        """Up beside the wall: the corner and the whole run are at the spacing, and so is the leg after it."""
        self.layout((1, 3030, -3000, 5000, 9000))
        w = self.wiring()
        exact = 3030 - self.space - self.half(w)
        self.x_first(w, 55, 51)
        leg = w.commit(db.DPoint(3.2, 3))
        self.assertEqual([(p.x, p.y) for _, p in leg.corners], [(w._point(*leg.path[0][1:]).x, leg.corners[0][1].y),
                                                                (exact, leg.corners[0][1].y), (exact, 3000)])
        leg = w.commit(db.DPoint(3.2, 6))
        self.assertEqual([(p.x, p.y) for _, p in leg.corners], [(exact, 3000), (exact, 6000)])
        self.assertEqual(w.violations, [])
        w.commit(db.DPoint(1, 6))                               # and away from it
        self.assertEqual(w.violations, [])
        wall = db.Region(db.Box(3030, -3000, 5000, 9000))
        wire = db.Region(self.top.shapes(self.metal(1))).merged() - wall
        self.assertTrue(wire.separation_check(wall, self.space).is_empty())
        self.assertFalse(wire.separation_check(wall, self.space + 1).is_empty())
        for _ in range(3):
            self.assertTrue(w.back())
        self.assertEqual(w.point[1], w._point(*w._start()))

    @both
    def test_past_a_step_in_the_wall(self):
        """A wall that comes nearer further up: the run keeps the spacing to that, or leaves the first part."""
        for step in (10, 25, 40):
            self.layout((1, 3030, -3000, 5000, 3000), (1, 3030 - step, 3000, 5000, 9000))
            w = self.wiring()
            w.commit(db.DPoint(3.2, 0.25))
            leg = w.commit(db.DPoint(3.2, 6))
            self.assertTrue(leg.ok)
            self.assertEqual(w.violations, [], step)

    @both
    def test_between_two_corners(self):
        """In a corner of two walls the end is at the spacing from both."""
        self.layout((1, 3030, -3000, 5000, 5000), (1, -3000, 3015, 5000, 5000))
        w = self.wiring()
        back = self.space + self.half(w)
        leg = w.preview(db.DPoint(2.9, 2.9))
        self.assertEqual(leg.corners[-1][1], db.Point(3030 - back, 3015 - back))

    @both
    def test_at_45_degrees(self):
        self.layout((1, 6030, -3000, 8000, 9000))
        w = self.wiring(slanted=True)
        exact = 6030 - self.space - self.half(w)
        for first in (False, True):
            w.slant_first = first
            leg = w.preview(db.DPoint(6.2, 3))
            a, b, c = (p for _, p in leg.corners)
            self.assertEqual(c, db.Point(exact, 3000))
            lean = (b - a) if first else (c - b)
            self.assertEqual(abs(lean.x), abs(lean.y))
        w.commit(db.DPoint(6.2, 3))
        leg = w.commit(db.DPoint(3, 6))                         # and from there
        self.assertEqual((leg.corners[0][1], w.violations), (db.Point(exact, 3000), []))
        self.assertTrue(any(p.x != q.x and p.y != q.y for (_, p), (_, q) in zip(leg.corners, leg.corners[1:])))

    @both
    def test_vias_stay_on_the_nodes(self):
        """A via at the wall is where the grid has room for it; one after an exact end is joined to it."""
        self.layout((1, 3015, -3000, 5000, 3000))
        w = self.wiring(width=0.5)                              # as wide as a via's metal
        leg = w.via_leg(db.DPoint(3.2, 0.25), 1)
        self.assertEqual(leg.corners[-1][1], w._point(*leg.path[-1][1:]))
        w.commit(db.DPoint(3.2, 0.25))
        at = w.point[1]
        self.assertEqual(at.x, 3015 - self.space - 250)
        self.assertNotEqual(at.x % 50, 0)
        self.assertTrue(w.layer(1))
        z = w.point[0]
        leg = w.commit(db.DPoint(1, 2))
        self.assertEqual((leg.corners[0], w.violations), ((z, at), []))
        self.assertEqual([layer for layer, _ in leg.corners], [z, z, z + 1, z + 1, z + 1])

    @both
    def test_lands_through_its_vias(self):
        """A leg that ends on another metal has its via there, from the nodes and from a wall, with either bend."""
        cut = "via" if self.pdk == "sky130A" else "via1"
        for slanted in (False, True):
            for at_wall in (False, True):
                self.layout((2, 0, 0, 500, 9000), (2, 0, 8500, 7000, 9000), (2, 6000, 6000, 7000, 9000),
                            (1, 3530, -3000, 3800, 1000), pad=(0, 0, 1500, 500))
                size = round(self.table.um(cut) * 1000)
                self.top.shapes(self.ly.layer(*self.table.layer(cut))).insert(db.Box(150, 150, 150 + size, 150 + size))
                w = self.wiring(1.2, 0.25, slanted=slanted)
                z = w.z
                if at_wall:
                    w.commit(db.DPoint(3.6, 0.25))
                    self.assertNotEqual(w.point[1].x % 50, 0)
                start = w.point
                leg = w.commit(db.DPoint(6.5, 6.5))
                with self.subTest(slanted=slanted, at_wall=at_wall):
                    self.assertTrue(leg.finish and leg.ok)
                    self.assertEqual((leg.corners[0], w.violations), (start, []))
                    self.assertEqual([layer for layer, _ in leg.corners][-2:], [z, z + 1])
                    cuts = db.Region(self.top.shapes(self.ly.layer(*self.table.layer(cut))))
                    self.assertEqual(cuts.count(), 2)

    @both
    def test_maze_from_the_wall(self):
        self.layout((1, 3030, -3000, 5000, 3000))
        w = self.wiring()
        w.commit(db.DPoint(3.2, 0.25))
        at = w.point[1]
        leg = w.commit(db.DPoint(6, 0.25), maze=True)
        self.assertTrue(leg.ok)
        self.assertEqual((leg.corners[0][1], w.violations), (at, []))

    @both
    def test_drag(self):
        """The run along the wall can be dragged: onto the nodes, and back in line with where it was."""
        self.layout((1, 3030, -3000, 5000, 9000))
        w = self.wiring()
        self.x_first(w, 55, 51)
        for x, y in ((3.2, 3), (3.2, 5), (1, 5), (1, 7)):
            w.commit(db.DPoint(x, y))
        exact = 3030 - self.space - self.half(w)
        shape = next(s for s in self.top.shapes(self.metal(1)).each() if s.property(props.ROUTE_PATH))
        self.assertIn(exact, [x for _, x, _ in props.route_path_of(shape.property(props.ROUTE_PATH))[2]])
        chain, run = drag.pick(self.ly, self.top, self.table, db.DPoint(exact / 1000, 2.5))
        self.assertEqual({p.x for _, p in chain.nodes[run:run + 2]}, {exact})
        self.assertEqual(drag.perpendicular(chain, run, db.Vector(-3, 0), 50), db.Vector())
        plan = drag.plan_drag(self.ly, self.top, self.table, chain, run, db.Vector(-510, 0))
        self.assertEqual((plan.violations, plan.nodes[run][1].x % 50), ([], 0))
        drag.commit(self.ly, self.top, self.table, plan)
        chain, run = drag.pick(self.ly, self.top, self.table, db.DPoint(plan.nodes[run][1].x / 1000, 2.5))
        offset = drag.perpendicular(chain, run, db.Vector(1000 - chain.nodes[run][1].x + 8, 0), 50)
        self.assertEqual(chain.nodes[run][1].x + offset.x, 1000)            # in line with the last run

    @unittest.skipUnless(os.path.isdir(OTA), "needs the reference designs")
    @both
    def test_random_legs(self):
        """On the 5T OTA: no leg that leaves the nodes is too close to another net, and at a wall a step further is."""
        random.seed(22)
        ly = db.Layout()
        ly.read(os.path.join(OTA, self.pdk, "ota5t.gds"))
        top = ly.top_cell()
        off = held = 0
        for slanted in (False, True):
            router = maze.Router(ly, top, self.table)
            for box in sorted((s.dbbox() for s in top.shapes(ly.layer(
                    *self.table.layer(METAL[self.pdk][1]))).each()), key=str)[:8]:
                w = Wiring(router, box.center(), slanted=slanted)
                for _ in range(30):
                    cursor = box.center() + db.DVector(random.uniform(-3, 3), random.uniform(-3, 3))
                    leg = w.preview(cursor)
                    if len(leg.path) < 2 or leg.corners[-1][1] == w._point(*leg.path[-1][1:]):
                        continue
                    off += 1
                    layer, (z, end) = w.r.layers[w.z], leg.corners[-1]
                    drawn = w.r._draw(leg.corners)[0][layer.name].merged()
                    self.assertTrue(drawn.separation_check(w.others[z], layer.s, False,
                                                           db.Metrics.Euclidian).is_empty())
                    if leg.ahead[1:] != leg.path[-1][1:]:
                        node, beyond = w._point(*leg.path[-1][1:]), w._point(*leg.ahead[1:])
                        step = db.Vector(*(5 * ((b > a) - (b < a)) for a, b in ((node.x, beyond.x),
                                                                                (node.y, beyond.y))))
                        half = layer.w // 2
                        further = db.Box(end + step, end + step).enlarged(half, half)
                        held += any(wall.apart(further)[0] < wall.space for wall in w.walls())
        self.assertGreater(off, 40)
        self.assertGreater(held, 0.8 * off)


if __name__ == "__main__":
    unittest.main()
