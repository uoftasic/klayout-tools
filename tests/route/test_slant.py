"""45 degree bends of wires drawn by hand (RTE-20, route.slant and route.interactive): the stretch's shape, how close it
may get, the notch where it leaves other metal, layers that allow none, and what the other tools do with one. Both PDKs;
the drawn wires against each PDK's KLayout deck.

    python3 -m unittest tests.route.test_slant
"""

import functools
import os
import random
import shutil
import tempfile
import unittest
from unittest import mock

import klayout.db as db
import numpy as np

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import props
from klayout_tools.route import branches, drag, guides, interactive, maze, move, refit, slant, unroute
from klayout_tools.route.interactive import Wiring
from klayout_tools.schematic import check, importer
from klayout_tools.schematic.terminals import Terminal, inside_point
from klayout_tools.verify import engine, signoff, tier0
from klayout_tools.verify import pdk as verify_pdk
from tests.route import test_wiring
from tests.route.test_halo import _differences

METALS = {"sky130A": ("met1", "met2", "met3"), "gf180mcuD": ("metal1", "metal2", "metal3")}
EUCLIDEAN = db.Metrics.Euclidian


def _strip(x0, y0, x1, y1, width):
    """A 45 degree wire with its end squares, as the router draws one (um)."""
    a, b, half = (db.DPoint(x0, y0).to_itype(0.001), db.DPoint(x1, y1).to_itype(0.001), round(width * 500))
    return db.Region([slant.strip(a, b, half, slant.half(2 * half, 5))]
                     + [db.Polygon(db.Box(p, p).enlarged(half, half)) for p in (a, b)]).merged()


def _slanted(path):
    return [n for n, (a, b) in enumerate(zip(path, path[1:])) if a[1] != b[1] and a[2] != b[2]]


class _Case(unittest.TestCase):
    def layout(self, pdk, *shapes):
        """A 1 um pad on metal 1 at the origin to start from, and ``shapes``: (metal number, x0, y0, x1, y1) or (metal
        number, Region)."""
        self.pdk, self.table, self.metals = pdk, pdk_rules.get(pdk), METALS[pdk]
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("top")
        for n, *shape in ((1, 0, 0, 1, 1),) + shapes:
            self.top.shapes(self.metal(n)).insert(shape[0] if len(shape) == 1 else db.DBox(*shape))

    def metal(self, n):
        return self.ly.layer(*self.table.layer(self.metals[n - 1]))

    def router(self, width=None):
        return maze.Router(self.ly, self.top, self.table, width=width)

    def wiring(self, width=None, at=(0.5, 0.5), terms=None):
        return Wiring(self.router(width), db.DPoint(*at), terms, slanted=True)

    def wires(self, n=1):
        """The routed metal, without the shapes' properties (which would keep the pieces apart)."""
        return db.Region([s.polygon for s in self.top.shapes(self.metal(n)).each()
                          if branches.ownership(s) is not None]).merged()

    def deck_errors(self):
        """The deck's findings, but for areas under the minimum: a wire in progress ends in a bare pad."""
        if not verify_pdk.deck(self.pdk):
            return set()
        found = engine.check_area(self.ly, self.top, self.top.dbbox().enlarged(1, 1), self.pdk)
        return {r for tier in (0, 1) for r, _ in found[tier] if "area" not in r}

    def drawn_right(self, region, n=1):
        """The angles and the grid of a Region."""
        for e in region.edges().each():
            self.assertIn(0, (e.d().x, e.d().y, abs(e.d().x) - abs(e.d().y)), e)
        self.assertEqual(region.grid_check(5, 5).count(), 0)
        width = round(self.table.width_space(self.metals[n - 1])[0] * 1000)
        self.assertEqual(region.width_check(width, False, EUCLIDEAN).count(), 0)


class TestShapes(unittest.TestCase):
    def test_width_and_grid(self):
        for width in range(140, 6000, 10):
            half = slant.half(width, 5)
            self.assertTrue(half % 5 == 0 and 2 * half * half >= width * width > 2 * (half - 5) ** 2)

    def test_distances(self):
        """Against the exact distance between the polygons, at random places."""
        rnd = random.Random(1)
        for _ in range(300):
            half = rnd.choice((70, 115, 150, 500))
            h, end, up = slant.half(2 * half, 5), rnd.randrange(1, 40) * 50, rnd.choice((1, -1))
            wall = slant.strip(db.Point(0, 0), db.Point(end, up * end), half, h)
            square = db.Polygon(db.Box(-half, -half, half, half))
            x, y = rnd.randrange(-900, 2900), up * rnd.randrange(-900, 2900)
            gap, a, b = slant.apart(wall, square.moved(x, y))
            self.assertAlmostEqual(a.distance(b), gap, delta=1)
            for space in (140, 280, 600):
                near = slant.near(wall, square, np.array([x]), np.array([y]), space)
                self.assertEqual(bool(near[0]), gap < space)
                apart = db.Region(wall).separation_check(db.Region(square.moved(x, y)), space, False, EUCLIDEAN).count()
                if gap >= space:
                    self.assertEqual(apart, 0)

    def test_a_cut_wire_stays_legal(self):
        """Whatever a box takes out of a wire: no 45 degree tip, nothing under the width, on the grid, and nothing that
        was not there before."""
        rnd, lost, cuts = random.Random(3), 0, 0
        for width in (140, 230, 300, 1000):
            half = width // 2
            for _ in range(60):
                end, up = rnd.randrange(10, 60) * 50, rnd.choice((1, -1))
                wire = (_strip(0, 0, end / 1000, up * end / 1000, width / 1000)
                        + db.Region(db.Box(-1500, -half, 0, half))).merged()
                x, y = (rnd.randrange(-100, 600) * 5 for _ in "xy")
                box = db.Region(db.Box(x, up * y, x + rnd.randrange(10, 300) * 5, up * y + rnd.randrange(10, 300) * 5))
                if (wire & box).is_empty():
                    continue
                left = slant.trimmed(wire - box, width, 5)
                cuts += 1
                lost += (wire - box - left).area() > 6 * width * width
                self.assertTrue((left - (wire - box)).is_empty())
                self.assertEqual((left.width_check(width, False, EUCLIDEAN).count(), left.grid_check(5, 5).count()),
                                 (0, 0))
        self.assertGreater(cuts, 60)
        self.assertLess(lost, cuts / 20)

    def test_points_inside(self):
        """The point a net is looked up at is on the metal."""
        for end in range(100, 3000, 150):
            for up in (1, -1):
                wire = _strip(0, 0, end / 1000, up * end / 1000, 0.14) + db.Region(db.Box(-1500, -70, 0, 70))
                poly = next(wire.each_merged())
                self.assertTrue(poly.inside(inside_point(poly, 0.001).to_itype(0.001)))


class TestLegs(_Case):
    def test_order_and_flip(self):
        """The straight run first, the stretch first after a flip; each its own flip, as the right-angled bend has."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk)
                w = self.wiring()
                at = db.DPoint(6.5, 3.5)
                leg = w.preview(at)
                self.assertEqual((leg.ok, _slanted(leg.path)), (True, list(range(60, 120))))      # 3 um, then 3 um up
                w.flip()
                leg = w.preview(at)
                self.assertEqual(_slanted(leg.path), list(range(60)))
                w.slanted = False
                right = w.preview(at)
                self.assertEqual(_slanted(right.path), [])
                w.slanted = True
                self.assertEqual(_slanted(w.preview(at).path), list(range(60)))
                for x, y in ((6.5, 0.5), (0.5, 6.5)):                       # nothing to slant
                    self.assertEqual(_slanted(w.preview(db.DPoint(x, y)).path), [])
                self.assertEqual(len(_slanted(w.preview(db.DPoint(-4.5, 5.5)).path)), 100)       # nothing straight

    def test_drawn_and_taken_back(self):
        """Several legs, thin and wide, with a layer change: legal in the deck, one leg each, and Backspace."""
        for pdk in METALS:
            for width in (None, 0.5, 1.0):
                with self.subTest(pdk=pdk, width=width):
                    self.layout(pdk)
                    w = self.wiring(width)
                    for x, y in ((8, 3), (4, 9), (10, 14)):
                        leg = w.commit(db.DPoint(x, y))
                        self.assertTrue(leg.ok and _slanted(leg.path))
                        self.assertEqual(w.violations, [])
                    leg = w.commit_leg(w.via_leg(db.DPoint(18, 11), 1))
                    self.assertTrue(_slanted(leg.path))
                    w.commit(db.DPoint(24, 18))
                    self.assertEqual((w.layer_name(), w.violations, len(w.legs)), (self.metals[1], [], 5))
                    self.drawn_right(self.wires(1) + self.wires(2))
                    self.assertEqual(self.deck_errors(), set())
                    across = width or self.table.width_space(self.metals[0])[0]
                    self.assertEqual(self.wires(1).width_check(round(across * 1000), False, EUCLIDEAN).count(), 0)
                    while w.back():
                        pass
                    self.assertEqual(self.wires(1).count() + self.wires(2).count(), 0)

    def test_notches_are_filled(self):
        """Out of a pad's side, onto another's, and a sharp turn: each leaves a 45 degree notch, filled so far that the
        spacing is kept."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk, (1, 8, 6, 12, 9))
                w = self.wiring(terms={"A": [Terminal("a", "T", METALS[pdk][0], db.DPoint(*at), db.DBox())
                                             for at in ((0.5, 0.5), (10, 8))]})
                w.flip()                                                    # the stretch first, through the pad's side
                self.assertTrue(_slanted(w.commit(db.DPoint(5.5, 3)).path))
                w.commit(db.DPoint(1.5, 5.5))                               # back at 45 degrees
                w.flip()
                leg = w.commit(db.DPoint(10, 8.45))
                self.assertTrue(leg.finish and _slanted(leg.path))
                self.assertEqual(w.violations, [])
                metal = db.Region([s.polygon for s in self.top.shapes(self.metal(1)).each()]).merged()
                self.assertEqual(metal.count(), 1)
                self.assertEqual(slant.notches(metal, 100, 5), [])
                self.drawn_right(metal)
                self.assertEqual(self.deck_errors(), set())

    def test_beside_another_stretch(self):
        """Along another net's slanted wire: the nearest grid line that keeps Magic's distance is drawn on, the next one
        is not; both decks accept the first."""
        for pdk, (metal, *_) in METALS.items():
            for width in (None, 1.0):
                with self.subTest(pdk=pdk, width=width):
                    w_min, space = pdk_rules.get(pdk).width_space(metal)
                    other = _strip(3, 3, 9, 9, w_min)
                    self.layout(pdk, (1, other))
                    w = self.wiring(width)
                    halves = sum(slant.half(round(v * 1000), 5) for v in (width or w_min, w_min))
                    least = space * 1000 * slant.PARALLEL * 2 ** 0.5 + halves                    # apart along x
                    for x, free in ((-(-least // 50) * 50, True), (least // 50 * 50, False)):
                        z, row, col = (w.z, *w._index(db.DPoint(4.5 + x / 1000, 4.5)))
                        self.assertEqual(w._clear(z, [(z, row + k, col + k) for k in range(40)], 1), free, x)
                    x = -(-least // 50) * 50 / 1000
                    self.layout(pdk, (1, other), (1, _strip(x + 2, 2, x + 13, 13, width or w_min)))
                    self.assertEqual(self.deck_errors(), set())
                    if shutil.which("magic"):
                        with tempfile.TemporaryDirectory() as work:
                            gds = os.path.join(work, "top.gds")
                            self.ly.write(gds)
                            self.assertEqual({r: n for r, n in signoff.magic_drc(gds, "top", work, pdk=pdk).items()
                                              if "area" not in r.lower()}, {})

    def test_beside_its_own_stretch(self):
        """Back along the wire itself: the same distance, by right angles or a report."""
        self.layout("sky130A")
        w = self.wiring()
        w.commit(db.DPoint(6.5, 6.5))
        for x in (6.8, 6.85, 6.9, 7.0):
            w.commit(db.DPoint(x, 6.5))
            leg = w.commit(db.DPoint(x - 3, 3.5))
            reported = [v for v in w.violations if "area" not in v[0]]
            self.assertEqual(slant.beside(self.wires(1), 140).count() > 0, any("at 45" in v[0] for v in reported))
            self.assertFalse(_slanted(leg.path) and reported)
            w.back()
            w.back()

    def test_walls(self):
        """Where neither order fits the wire has right angles, round a wall too, and still stops at one."""
        self.layout("sky130A", (1, 3, -0.5, 3.5, 2))
        w = self.wiring()
        leg = w.preview(db.DPoint(6, 1))
        self.assertEqual((leg.ok, _slanted(leg.path)), (True, []))
        leg = w.preview(db.DPoint(3.2, 1.6))                                # the cursor on the wall
        self.assertTrue(leg.ok and _slanted(leg.path))
        gap = w.gap(leg)
        self.assertTrue(gap.text.startswith("met1 space 0.1"), gap.text)
        self.assertGreaterEqual(gap.value, 0.14)

    def test_flip_where_neither_order_fits(self):
        """A wall on the diagonal: the leg falls back to right angles, and / still turns that bend round."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk, (1, 2.4, 2.4, 3.6, 3.6))
                w = self.wiring()
                at = db.DPoint(6, 6)
                leg = w.preview(at)
                w.flip()
                other = w.preview(at)
                self.assertEqual((_slanted(leg.path), _slanted(other.path)), ([], []))
                self.assertNotEqual(leg.path, other.path)

    def test_layers_with_right_angles_only(self):
        """Magic's sky130A deck allows no 45 degree edge on li; gf180mcuD's metals all do."""
        self.assertEqual([pdk_rules.get("sky130A").allows_45(n) for n in ("li", "met1", "met4")], [False, True, True])
        self.assertTrue(pdk_rules.get("gf180mcuD").allows_45("metal1"))
        self.layout("sky130A")
        w = self.wiring()
        self.assertTrue(w.layer(-1))
        self.assertEqual((w.layer_name(), w.can_slant()), ("li", False))
        leg = w.preview(db.DPoint(6, 4))
        w.flip()                                                            # the right-angled bend's
        other = w.preview(db.DPoint(6, 4))
        self.assertEqual((_slanted(leg.path), _slanted(other.path)), ([], []))
        self.assertNotEqual(leg.path, other.path)
        self.assertTrue(w.flipped and not w.slant_first)

    def test_random_wires(self):
        """Among other nets' boxes and slanted wires, at several widths: never a short, the spacing kept (also from wide
        metal), and whatever else the wires break is reported. Slanted legs break nothing."""
        for pdk, metals in METALS.items():
            rnd, table, slanted = random.Random(11), pdk_rules.get(pdk), 0
            for k in range(40):
                n = rnd.randrange(3)
                space = round(table.width_space(metals[n])[1] * 1000)
                wide = table.rules.get(metals[n] + "_s_wide")
                clear = round(wide.value * 1000) if wide else space
                self.layout(pdk)
                self.top.shapes(self.metal(1)).clear()
                self.top.shapes(self.metal(n + 1)).insert(db.Box(0, 0, 1000, 1000))
                others = db.Region()
                for _ in range(6):
                    x, y = (rnd.randrange(-120, 120) * 50 for _ in "xy")
                    size, up = rnd.randrange(10, 80) * 50, rnd.choice((1, -1))
                    ends, width = (v / 1000 for v in (x, y, x + size, y + up * size)), rnd.choice((0.3, 0.8))
                    metal = _strip(*ends, width) if rnd.random() < 0.5 else db.Region(
                        db.Box(x, y, x + size, y + rnd.randrange(10, 60) * 50))
                    if metal.sized(clear).interacting(others + db.Region(db.Box(0, 0, 1000, 1000))).is_empty():
                        others += metal
                self.top.shapes(self.metal(n + 1)).insert(others)
                w, reported = self.wiring(rnd.choice((None, None, 0.3, 0.5, 1.0))), 0
                for _ in range(3):
                    if rnd.random() < 0.3:
                        w.flip()
                    leg = w.commit(db.DPoint(rnd.uniform(-6, 7), rnd.uniform(-6, 7)))
                    if len(leg.path) > 1:
                        lean = bool(_slanted(leg.path))
                        slanted += lean
                        found = [v for v in w.violations if "area" not in v[0]]
                        self.assertFalse(lean and found, found)
                        reported += len(found)
                mine = (self.wires(n + 1) + db.Region(db.Box(0, 0, 1000, 1000))).merged()
                with self.subTest(pdk=pdk, case=k):
                    self.assertTrue((mine & others).is_empty())
                    self.assertEqual(mine.separation_check(others, space, False, EUCLIDEAN).count(), 0)
                    if not reported:
                        self.drawn_right(mine, n + 1)
                        self.assertEqual(mine.space_check(space, False, EUCLIDEAN).count(), 0)
            self.assertGreater(slanted, 50)


class TestOtherTools(_Case):
    def test_router_and_halo_measure_from_the_stretch(self):
        """Another net's slanted wire keeps the router off by its spacing, not off the whole box around it; the shading
        says the same."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk, (1, _strip(3, 1, 11, 9, 0.3)), (1, _strip(-3, 1, -9, 7, 4.0)))
                w = self.wiring()
                n, wrong = _differences(w, w.z)
                self.assertEqual(wrong, (0, 0), "of %d nodes" % n)
                self.assertGreater(n, 200)
                row, col = w._index(db.DPoint(9, 3))                        # inside the box, 4 um from the wire
                self.assertTrue(w.wire_free[w.z, row, col])

    def test_landing_on_a_stretch(self):
        """A wire that ends on a slanted wire of its net ends on its metal, and what it joins stays legal."""
        for pdk in METALS:
            with self.subTest(pdk=pdk):
                self.layout(pdk)
                w = self.wiring()
                w.commit(db.DPoint(9, 9))
                w.slanted = False
                w.commit(db.DPoint(9, 1))
                leg = w.commit(db.DPoint(5, 5))
                self.assertTrue(leg.finish)
                at = w._point(*leg.path[-1][1:])
                self.assertEqual(at.x, at.y)
                self.assertEqual(w.violations, [])
                self.drawn_right(self.wires(1))
                self.assertEqual(self.deck_errors(), set())

    def test_route_to_a_stretch(self):
        """The router joins a pad to a slanted wire on the net."""
        for pdk, (metal, *_) in METALS.items():
            with self.subTest(pdk=pdk):
                self.layout(pdk, (1, 7, 0, 8, 1))
                self.wiring().commit(db.DPoint(6, 6))
                ends = [Terminal("t", "T", metal, db.DPoint(*at), db.DBox(*at, *at)) for at in ((4, 4), (7.5, 0.5))]
                route = self.router().route(*ends, "A", insert=True)
                self.assertEqual(route.violations, [])
                r = self.router()
                self.assertEqual(r._net(ends[0]).cluster_id, r._net(ends[1]).cluster_id)
                self.drawn_right(self.wires(1))
                self.assertEqual(self.deck_errors(), set())

    def test_drag_segment(self):
        """A run between two right-angled bends still drags on a wire that has a stretch elsewhere; the stretch and the
        run before it say why they don't."""
        self.layout("sky130A")
        w = self.wiring()
        w.commit(db.DPoint(6, 3))                                           # right to x 3.5, then up at 45 degrees
        w.slanted = False
        w.commit(db.DPoint(10, 8))                                          # right and up, or up and right
        w.commit(db.DPoint(14, 4))
        key = branches.ownership(next(self.top.shapes(self.metal(1)).each_touching(db.Box(6000, 3000, 6000, 3000))))[0]
        chain, = drag.chains(self.ly, self.top, self.table, key)
        runs = [i for i in chain.runs() if i > 1 and i < len(chain.nodes) - 3]
        self.assertTrue(runs)
        for i in runs:
            a, b = chain.nodes[i][1], chain.nodes[i + 1][1]
            at = db.DPoint((a.x + b.x) / 2000, (a.y + b.y) / 2000)
            chain_, run = drag.pick(self.ly, self.top, self.table, at)
            across = db.Vector(0, 500) if a.y == b.y else db.Vector(500, 0)
            if i > 2:
                plan = drag.plan_drag(self.ly, self.top, self.table, chain_, run, across)
                self.assertEqual(plan.violations, [])
        with self.assertRaisesRegex(drag.DragError, "45 degree stretch"):
            drag.pick(self.ly, self.top, self.table, db.DPoint(4.5, 1.5))
        with self.assertRaisesRegex(drag.DragError, "click a routed wire"):
            drag.pick(self.ly, self.top, self.table, db.DPoint(5.5, 1))      # inside the stretch's box, off its metal
        chain_, run = drag.pick(self.ly, self.top, self.table, db.DPoint(2, 0.5))
        with self.assertRaisesRegex(drag.DragError, "."):
            drag.plan_drag(self.ly, self.top, self.table, chain_, run, db.Vector(0, 500))
        shapes, violations = drag.redraw(self.ly, self.top, self.table, chain, list(chain.nodes))
        # drawn again as it was, but for the corner of the first leg's end: the bend is mitred
        self.assertEqual(violations, [])
        self.assertTrue((shapes["met1"] - self.wires(1)).is_empty())
        self.assertTrue((self.wires(1) - shapes["met1"]).bbox().inside(db.Box(5930, 2930, 6070, 3070)))

    def test_cut_by_a_move(self):
        """What Move with routing and Reconnect changed devices leave of a wire they cut at a box, at every height:
        whole on one side, nothing under the width and no sharp tip, and the metal round a via that stays."""
        for pdk, metals in METALS.items():
            table = pdk_rules.get(pdk)
            half, pad = round(500 * table.um("via2")), db.Region(db.Box(-250, -250, 250, 250))
            wires = {metals[1]: _strip(-4, -4, 4, 4, 0.4) + db.Region(db.Box(3800, 3800, 8000, 4200)) + pad,
                     metals[2]: _strip(-4, 4, 4, -4, 0.4) + pad}
            for metal, wire in wires.items():
                wires[metal] = (wire + db.Region(slant.notches(wire.merged(), 300, 5))).merged()
            for name in ("move", "refit"):
                for edge in range(-2000, 2100, 130):
                    self.layout(pdk)
                    self.top.shapes(self.metal(1)).clear()
                    branches.Branch(self.ly, self.top, table).insert(
                        {**wires, "via2": db.Region(db.Box(-half, -half, half, half))})
                    before = {n: self.wires(n) for n in (2, 3)}
                    box = db.Box(-9000, -9000, 9000, edge)
                    if name == "move":
                        for li, shape, kept in move._trim(self.ly, self.top, table, box, []):
                            self.top.shapes(li).erase(shape)
                            for piece in kept:
                                self.top.shapes(li).insert(piece)
                    else:
                        refit._clear(self.ly, self.top, table, lambda *_: True, db.Region(box))
                    with self.subTest(pdk=pdk, by=name, edge=edge):
                        found = tier0.check(self.ly, self.top, pdk)
                        self.assertEqual([r for r, _ in found if "area" not in r and "enclos" not in r], [])
                        for n in (2, 3):
                            left = self.wires(n)
                            self.drawn_right(left, n)
                            self.assertTrue((left - before[n]).is_empty())
                            whole = before[n] - db.Region(box.enlarged(0, 1500))
                            self.assertTrue((whole - left).is_empty())
                        via = db.Region(self.top.shapes(self.ly.layer(*table.layer("via2"))))
                        self.assertEqual(via.is_empty(), edge >= -half)
                        self.assertTrue((via.sized(50) - self.wires(2)).is_empty())

    def test_move_with_routing(self):
        """A device whose wire has a 45 degree stretch moves with it: connected again, and legal, wherever it goes."""
        for pdk, (metal, *_) in METALS.items():
            for by in ((0, 1800), (2000, -1500), (-3000, 500), (1000, 5000)):
                with self.subTest(pdk=pdk, by=by):
                    self.layout(pdk)
                    self.top.shapes(self.metal(1)).clear()
                    link = {"instances": {}, "ports": []}
                    pad = self.ly.create_cell("pad")
                    pad.shapes(self.metal(1)).insert(db.DBox(0, 0, 1, 1))
                    pad.shapes(self.ly.layer(*self.table.label[metal])).insert(db.DText("P", 0.5, 0.5))
                    for name, x, y in (("a", 0, 0), ("b", 9000, 6000)):
                        inst = self.top.insert(db.CellInstArray(pad.cell_index(), db.Trans(x, y)))
                        inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
                        link["instances"][name] = {"kind": "block", "terminals": {"P": "N"}}
                    w = self.wiring(terms=maze.net_terminals(self.ly, self.top, link, self.table))
                    leg = w.commit(db.DPoint(9.5, 6.5))
                    self.assertTrue(leg.finish and _slanted(leg.path))
                    self.assertTrue(check.check(self.ly, self.top, link, self.table).clean)
                    plan = move.plan_move(self.ly, self.top, link, self.table, "a", db.Vector(*by))
                    plan.insert(self.ly, self.top, self.table, importer.instances_by_name(self.top)["a"])
                    self.assertTrue(check.check(self.ly, self.top, link, self.table).clean)
                    self.drawn_right(self.wires(1))
                    self.assertEqual(self.deck_errors(), set())

    def test_unroute(self):
        """By branch as ever; by connection it says that it can't."""
        self.layout("sky130A")
        self.wiring().commit(db.DPoint(6, 3))
        with self.assertRaisesRegex(unroute.NoConnection, "Unroute branch"):
            unroute.connection(self.ly, self.top, self.table, db.DPoint(2, 0.5))
        key = next(t[0] for s in self.top.shapes(self.metal(1)).each() if (t := branches.ownership(s)) is not None)
        self.assertEqual(len(branches.removable_shapes(self.ly, self.top, key)), 1)

    def test_flight_line_from_an_unfinished_wire(self):
        """The end of a wire that stops in the open is where a wire can go on."""
        for pdk, (metal, *_) in METALS.items():
            self.layout(pdk)
            self.wiring().commit(db.DPoint(6, 3))
            width = round(self.table.width_space(metal)[0] * 1000)
            boxes = check._wire_fit_boxes(self.wires(1), width, 0.001)
            self.assertTrue(any(b.enlarged(0.002, 0.002).contains(db.DPoint(6, 3)) for b in boxes), boxes)
            for b in boxes:
                centre = b.center().to_itype(0.001)
                square = db.Region(db.Box(centre, centre).enlarged(width // 2 - 2, width // 2 - 2))
                self.assertTrue((square - self.wires(1)).is_empty())

    def test_guides_follow_the_stretch(self):
        """What a dragged device keeps its distance from is the stretch, in steps, not the box around it."""
        wire = _strip(0, 0, 5, 5, 0.14)
        cover = db.Region(guides._boxes(wire))
        self.assertTrue((wire - cover).is_empty())
        self.assertTrue((cover - wire.sized(guides.STEP)).is_empty())

    def test_record_of_the_wire(self):
        """The recorded centreline has the bends' corners."""
        self.layout("sky130A")
        self.wiring().commit(db.DPoint(6, 3))
        shape = next(s for s in self.top.shapes(self.metal(1)).each() if s.property(props.ROUTE_PATH))
        self.assertEqual(props.route_path_of(shape.property(props.ROUTE_PATH))[2],
                         [("met1", 500, 500), ("met1", 3500, 500), ("met1", 6000, 3000)])


class _ByClicks:
    """test_wiring's 5T OTA, every flight line wired by clicks, with 45 degree bends switched on."""

    @classmethod
    def setUpClass(cls):
        with mock.patch.object(interactive, "Wiring", functools.partial(Wiring, slanted=True)):
            super().setUpClass()

    def test_has_stretches(self):
        self.assertEqual((len(self.wired), self.left), (17, []))
        shapes = [s.polygon for li in self.lay.ly.layer_indexes() for s in self.lay.top.shapes(li).each()
                  if branches.ownership(s) is not None]
        self.assertGreater(sum(not p.is_rectilinear() for p in shapes), 3)


class TestOtaSky130(_ByClicks, test_wiring.TestOtaSky130ByClicks):
    """Clean in both decks, and both LVS engines match."""


class TestOtaGf180(_ByClicks, test_wiring.TestOtaGf180ByClicks):
    """Clean in both decks."""


if __name__ == "__main__":
    unittest.main()
