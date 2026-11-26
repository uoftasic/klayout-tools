"""route.maze on small hand-drawn cells (sky130A rules, no PDK files needed):
a connection around an obstacle keeps spacing, lands inside the metal it
joins, changes layer with legal vias, and reports what it cannot route.

    python3 -m unittest tests.route.test_maze
"""

import unittest

from tests.power._util import needs_klayout

import pdk_rules  # noqa: E402

T = pdk_rules.get("sky130A")


def _cell():
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = 0.001
    return ly, ly.create_cell("top")


def _box(ly, cell, layer, *xy):
    import klayout.db as db
    cell.shapes(ly.layer(*T.layer(layer))).insert(db.DBox(*xy))


def _term(layer, x, y):
    import klayout.db as db
    from sdl.terminals import Terminal
    p = db.DPoint(x, y)
    return Terminal("t", "T", layer, p, db.DBox(p, p))


def _space(region, s):
    import klayout.db as db
    return region.merged().space_check(int(round(s * 1000)), False, db.Metrics.Euclidian).count()


@needs_klayout
class TestMaze(unittest.TestCase):
    def test_straight(self):
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 4, 0, 4.5, 0.5)
        r = route.Router(ly, top, T).route(_term("met1", 0.25, 0.25), _term("met1", 4.25, 0.25), "A", insert=True)
        self.assertEqual(r.violations, [])
        self.assertEqual(r.vias, 0)                          # met1 is cheapest along x here
        self.assertEqual(sorted(r.shapes), ["met1"])

    def test_around_obstacle(self):
        """A wall of another net between the two pieces: the route goes round it, and keeps the spacing."""
        import klayout.db as db
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 4, 0, 4.5, 0.5)
        for name in ("met1", "met2", "met3"):            # a wall on every routing metal, open at the top
            _box(ly, top, name, 2, -3, 2.5, 1.5)
        rt = route.Router(ly, top, T)
        r = rt.route(_term("met1", 0.25, 0.25), _term("met1", 4.25, 0.25), "A", insert=True)
        self.assertEqual(r.violations, [])
        for name in ("met1", "met2", "met3"):
            mine = r.shapes.get(name, db.Region())
            wall = db.Region(db.Box(2000, -3000, 2500, 1500))
            self.assertTrue((mine & wall).is_empty(), name)
            if not mine.is_empty():
                s = T.width_space(name)[1]
                self.assertEqual(mine.separation_check(wall, int(round(s * 1000))).count(), 0, name)
        # the two pieces are one net now
        rt.extract()
        a = rt._net(_term("met1", 0.25, 0.25))
        b = rt._net(_term("met1", 4.25, 0.25))
        self.assertEqual(a.cluster_id, b.cluster_id)

    def test_layer_change(self):
        """From met1 to a met3 piece: one via1 and one via2, each with its pads."""
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met3", 0, 3, 3, 3.6)
        r = route.Router(ly, top, T).route(_term("met1", 0.25, 0.25), _term("met3", 1.5, 3.3), "A")
        self.assertEqual(r.violations, [])
        self.assertIn("via", r.shapes)
        self.assertIn("via2", r.shapes)
        self.assertEqual(r.vias, 2)

    def test_lands_inside(self):
        """On a strip wider than the wire, the wire ends inside it: no neck where they meet."""
        import klayout.db as db
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.23, 1.0)              # a Magic S/D strip
        _box(ly, top, "met1", 3, 0.4, 3.5, 0.9)
        r = route.Router(ly, top, T).route(_term("met1", 0.115, 0.5), _term("met1", 3.25, 0.65), "A", insert=True)
        u = db.Region(top.begin_shapes_rec(ly.layer(*T.layer("met1")))).merged()
        self.assertEqual(u.width_check(140, False, db.Metrics.Euclidian).count(), 0)
        self.assertEqual(_space(u, 0.14), 0)
        self.assertEqual(r.violations, [])

    def test_already_connected(self):
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 3, 0.5)
        with self.assertRaises(route.NoRoute):
            route.Router(ly, top, T).route(_term("met1", 0.25, 0.25), _term("met1", 2.75, 0.25))

    def test_no_path(self):
        """A piece walled in on every routing layer can't be reached."""
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 4, 0, 4.5, 0.5)
        for name in ("li", "met1", "met2", "met3"):          # a closed ring of another net round the first piece
            for xy in ((-1, -1, 1.5, -0.6), (-1, 1.1, 1.5, 1.5), (-1, -1, -0.6, 1.5), (1.1, -1, 1.5, 1.5)):
                _box(ly, top, name, *xy)
        with self.assertRaises(route.NoRoute):
            route.Router(ly, top, T, margin=1.0).route(_term("met1", 0.25, 0.25), _term("met1", 4.25, 0.25))

    def test_route_to_nearest(self):
        """route_to: to the nearest of several pieces of the net."""
        import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 2, 0, 2.5, 0.5)
        _box(ly, top, "met1", 9, 0, 9.5, 0.5)
        r = route.Router(ly, top, T).route_to(_term("met1", 0.25, 0.25),
                                              [_term("met1", 2.25, 0.25), _term("met1", 9.25, 0.25)], "A")
        self.assertLess(r.shapes["met1"].bbox().right, 2600)


if __name__ == "__main__":
    unittest.main()
