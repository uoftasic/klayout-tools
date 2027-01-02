"""The router's shortcuts on large cells (RTE-6): the map of the way round obstacles for long searches (``route.guide``),
obstacles marked all at once, and wires added to the extraction instead of extracting again (``route.joined``).

    python3 -m unittest tests.route.test_guide
"""

import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from klayout_tools.route import maze
from tests.route.test_width import HAVE_GF, HAVE_MAGIC


class TestSearch(unittest.TestCase):
    """Long searches with the map against the same searches without it, on mazes of four layers."""

    def setUp(self):
        self.r = maze.Router.__new__(maze.Router)
        self.r.p, self.r.ly, self.r.crowding = 50, SimpleNamespace(dbu=0.001), 0
        self.r.layers = [SimpleNamespace(cost=c) for c in ((4.0, 4.0), (1.5, 1.5), (3.0, 1.0), (1.0, 3.0))]

    def cost(self, path):
        out = 0
        for a, b in zip(path, path[1:]):
            out += maze.VIA_COST if a[0] != b[0] else 0.05 * self.r.layers[a[0]].cost[0 if a[1] == b[1] else 1]
        return out

    def search(self, grid, after):
        """(cost or None, steps) with the map used after so many steps."""
        budget = [1 << 30]
        with mock.patch.object(maze, "GUIDE_AFTER", after):
            try:
                cost = self.cost(self.r._search(*grid, limit=1 << 30, _budget=budget))
            except maze.NoRoute as e:
                self.assertEqual(str(e), "no path")
                cost = None
        return cost, (1 << 30) - budget[0]

    @staticmethod
    def maze(rng):
        shape = (4, int(rng.integers(60, 160)), int(rng.integers(60, 160)))
        wire, via = np.zeros(shape, bool), np.zeros((3,) + shape[1:], bool)
        for z in range(4):
            for _ in range(int(rng.integers(10, 60))):
                y, x = int(rng.integers(0, shape[1])), int(rng.integers(0, shape[2]))
                h, w = (int(rng.integers(3, 90)), int(rng.integers(3, 9)))[::int(rng.choice([1, -1]))]
                wire[z, y:y + h, x:x + w] = True
                for k in (z - 1, z):
                    if 0 <= k < 3:
                        via[k, max(y - 2, 0):y + h + 2, max(x - 2, 0):x + w + 2] = True
        start, goal = np.zeros(shape, bool), np.zeros(shape, bool)
        start[1, 2:6, 2:6] = goal[int(rng.integers(0, 4)), -6:-2, -6:-2] = True
        return wire, via, start & ~wire, goal & ~wire

    def test_as_good_as_without(self):
        """It finds a way exactly when there is one, as short within a few blocks, in far fewer steps."""
        rng = np.random.default_rng(3)
        found, steps, lengths = 0, [0, 0], [0, 0]
        for k in range(40):
            grid = self.maze(rng)
            if not grid[2].any() or not grid[3].any():
                continue
            plain, guided = (self.search(grid, after) for after in (1 << 40, 200))
            self.assertEqual(plain[0] is None, guided[0] is None, k)
            steps = [steps[0] + plain[1], steps[1] + guided[1]]
            if plain[0]:
                found += 1
                self.assertLessEqual(guided[0], plain[0] + 1.0, k)
                lengths = [lengths[0] + plain[0], lengths[1] + guided[0]]
        self.assertGreater(found, 15)
        self.assertLess(lengths[1], 1.01 * lengths[0])
        self.assertLess(steps[1], steps[0] / 3)

    def test_closed_in(self):
        """A goal behind a closed wall is given up at once, not after the whole grid."""
        wire = np.zeros((2, 200, 200), bool)
        wire[:, 150:155, :] = True
        start, goal = np.zeros(wire.shape, bool), np.zeros(wire.shape, bool)
        start[0, 5, 5] = goal[0, 190, 190] = True
        self.r.layers = self.r.layers[1:3]
        grid = wire, np.zeros((1, 200, 200), bool), start, goal
        self.assertEqual(self.search(grid, 500), (None, 501))

    def test_marks(self):
        """Obstacles marked at once are those marked one by one."""
        import klayout.db as db
        rng = np.random.default_rng(5)
        for _ in range(60):
            shape = tuple(int(n) for n in rng.integers(5, 120, 2))
            self.r.x0, self.r.y0 = (int(n) * 50 for n in rng.integers(-500, 500, 2))
            inner = int(rng.choice([70, 85, 100, 163]))
            boxes = []
            for x, y, w, h in rng.integers((-400, -400, 1, 1), (1400, 1400, 600, 600), (20, 4)) * 5:
                x, y = int(x) + self.r.x0, int(y) + self.r.y0
                boxes.append((db.Box(x, y, x + int(w), y + int(h)), int(rng.choice([5, 140, 170, 280, 300]))))
            for square in (True, False):
                one, all_ = np.zeros(shape, bool), np.zeros(shape, bool)
                for box, space in boxes:
                    if square:
                        self.r._mark(one, box, inner + space)
                    else:
                        self.r._keep_away(one, box, inner, space)
                self.r._mark_all(all_, boxes, inner, square)
                self.assertTrue((one == all_).all())


class _Joined:
    """Route all's record of the wires against a real extraction after each one."""

    def test_joined(self):
        from klayout_tools.route.joined import Joined
        from klayout_tools.schematic import check
        from tests.route.test_trunk import _Trunk

        class Case(_Trunk, unittest.TestCase):
            PDK = self.PDK

        Case.setUpClass()
        self.addClassCleanup(Case.tearDownClass)
        ly, top, sc = Case.placed
        seen = []
        real = check.check

        def compared(layout, cell, sidecar, table, **kw):
            res = real(layout, cell, sidecar, table, **kw)
            if kw.get("known") is not None and isinstance(kw["extracted"][0], Joined):
                fresh = real(layout, cell, sidecar, table)
                lines = [{net: [(a.instance, a.name, b.instance, b.name, str(p), str(q))
                                for (a, b), (p, q) in zip(pairs, r.opens[net])] for net, pairs in r.pairs.items()}
                         for r in (res, fresh)]
                self.assertEqual(*lines)
                seen.append(len(lines[0]))
            return res

        with mock.patch.object(check, "check", compared):
            done, failed = maze.route_opens(ly, top, sc, Case.T)
        self.assertEqual(failed, [])
        self.assertGreaterEqual(len(seen), len(done))
        self.assertEqual(seen[-1], 0)


@unittest.skipUnless(HAVE_MAGIC, "needs Magic and sky130A")
class TestJoinedSky130(_Joined, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF, "needs Magic and gf180mcuD")
class TestJoinedGf180(_Joined, unittest.TestCase):
    PDK = "gf180mcuD"


if __name__ == "__main__":
    unittest.main()
