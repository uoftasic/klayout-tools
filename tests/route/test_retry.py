"""Route all's second try (``maze.route_opens``): nets whose search reached the limit are searched further once
the others are routed. The connectivity check and the router are stand-ins: what is tested is who is tried when.

    python3 -m unittest tests.route.test_retry
"""

import unittest
from types import SimpleNamespace
from unittest import mock

import klayout.db as db

from klayout_tools.route import maze
from klayout_tools.schematic import check


class _End:
    def __init__(self, x, y):
        self.at = db.DPoint(x, y)
        self.box = db.DBox(x, y, x, y)


class TestRetry(unittest.TestCase):
    def route(self, needs, **kw):
        """Route all over one flight line per net of ``needs`` {net: the limit it routes with, or a reason it never
        does}, the first the shortest. Returns (nets routed, failed, [(net, limit)] as tried)."""
        lines = {n: (_End(0, 10 * i), _End(i + 1, 10 * i)) for i, n in enumerate(needs)}
        still_open, tried = dict(lines), []

        def checked(*_, **__):
            res = check.Result()
            for n, (a, b) in still_open.items():
                res.pairs[n], res.opens[n] = [(a, b)], [(a.at, b.at)]
            return res

        def route(a, b, net, insert, focus, max_cells, limit):
            tried.append((net, limit))
            need = needs[net]
            if isinstance(need, str):
                raise maze.NoRoute(need)
            if (maze.MAX_EXPAND if limit is None else limit) < need:
                raise maze.NoRoute(maze.LIMIT_REACHED)
            del still_open[net]
            return SimpleNamespace(net=net, shapes={})        # nothing around any end: no net to route again

        with mock.patch.object(check, "check", checked), mock.patch.object(maze, "Router") as router:
            router.return_value.route = route
            router.return_value.reach.return_value = 0
            done, failed = maze.route_opens(SimpleNamespace(dbu=0.001), None, {}, None, **kw)
        return [r.net for r in done], failed, tried

    def test_searches_further_after_the_others(self):
        far = 100 * maze.RETRY_FACTOR
        done, failed, tried = self.route({"A": 200, "B": 50}, limit=100)
        self.assertEqual((done, failed), (["B", "A"], []))
        self.assertEqual(tried, [("A", 100), ("B", 100), ("A", far)])

    def test_default_limit(self):
        for limit in ({}, {"limit": None}):
            done, failed, tried = self.route({"A": 2 * maze.MAX_EXPAND}, **limit)
            self.assertEqual((done, failed), (["A"], []))
            self.assertEqual(tried[-1], ("A", maze.MAX_EXPAND * maze.RETRY_FACTOR))

    def test_no_path_is_not_tried_again(self):
        done, failed, tried = self.route({"A": "no path", "B": 50}, limit=100)
        self.assertEqual((done, failed), (["B"], [("A", "no path")]))
        self.assertEqual(len(tried), 2)

    def test_one_retry_each_and_only_so_many(self):
        nets = {"N%d" % i: 10 ** 9 for i in range(maze.RETRY_FAILURES + 2)}
        done, failed, tried = self.route(nets, limit=100)
        self.assertEqual(done, [])
        self.assertEqual(sorted(failed), [(n, maze.LIMIT_REACHED) for n in sorted(nets)])
        self.assertEqual(len(tried), len(nets) + maze.RETRY_FAILURES)


if __name__ == "__main__":
    unittest.main()
