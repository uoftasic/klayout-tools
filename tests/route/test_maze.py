"""route.maze on small hand-drawn cells (sky130A rules, no PDK files needed):
a connection around an obstacle keeps spacing, lands inside the metal it
joins, changes layer with legal vias, and reports what it cannot route.

    python3 -m unittest tests.route.test_maze
"""

import unittest

from tests.power._util import needs_klayout

from klayout_tools import pdk as pdk_rules  # noqa: E402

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
    from klayout_tools.schematic.terminals import Terminal
    p = db.DPoint(x, y)
    return Terminal("t", "T", layer, p, db.DBox(p, p))


def _space(region, s):
    import klayout.db as db
    return region.merged().space_check(int(round(s * 1000)), False, db.Metrics.Euclidian).count()


def _branch_keys(layout, cell):
    from klayout_tools.route.branches import ownership

    return sorted({tag[0] for li in layout.layer_indexes() for shape in cell.shapes(li).each()
                   if (tag := ownership(shape)) is not None})


@needs_klayout
class TestMaze(unittest.TestCase):
    def test_area_growth_avoids_foreign_via(self):
        import klayout.db as db
        from klayout_tools import route

        ly, top = _cell()
        table = pdk_rules.get("gf180mcuD")
        metal = top.shapes(ly.layer(*table.layer("metal1")))
        pad = db.DBox(0, 0, 0.23, 0.23)
        metal.insert(pad)
        for box in (db.DBox(-1, -1, -0.23, 0.23), db.DBox(0.46, -1, 1, 0.23),
                    db.DBox(-0.23, -1, 0.46, -0.23)):
            metal.insert(box)
        fixed, left = route.fix_min_area(route.Router(ly, top, table), insert=False)
        self.assertEqual(len(fixed), 1)
        self.assertFalse(left)
        top.shapes(ly.layer(*table.layer("via1"))).insert(db.DBox(-0.015, 0.4, 0.245, 0.66))
        self.assertEqual(route.fix_min_area(route.Router(ly, top, table)), ([], [("metal1", pad)]))

    def test_straight(self):
        from klayout_tools import route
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
        from klayout_tools import route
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
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met3", 0, 3, 3, 3.6)
        r = route.Router(ly, top, T).route(_term("met1", 0.25, 0.25), _term("met3", 1.5, 3.3), "A")
        self.assertEqual(r.violations, [])
        self.assertIn("via", r.shapes)
        self.assertIn("via2", r.shapes)
        self.assertEqual(r.vias, 2)

    def test_unroute_after_save_and_reopen(self):
        import tempfile
        from pathlib import Path

        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route.branches import removable_shapes

        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met3", 0, 3, 3, 3.6)
        a, b = _term("met1", 0.25, 0.25), _term("met3", 1.5, 3.3)
        routed = route.Router(ly, top, T).route(a, b, "A", insert=True)

        with tempfile.TemporaryDirectory() as directory:
            for extension in ("gds", "oas"):
                with self.subTest(extension=extension):
                    path = str(Path(directory) / ("branch." + extension))
                    ly.write(path)
                    reopened = db.Layout()
                    reopened.read(path)
                    cell = reopened.top_cell()
                    keys = _branch_keys(reopened, cell)
                    self.assertEqual(keys, _branch_keys(ly, top))
                    self.assertEqual(len(keys), 1)
                    members = removable_shapes(reopened, cell, keys[0])
                    self.assertEqual(len(members), sum(region.size() for region in routed.shapes.values()))
                    for shape in members:
                        shape.delete()
                    self.assertEqual(sum(cell.shapes(li).size() for li in reopened.layer_indexes()), 2)
                    router = route.Router(reopened, cell, T)
                    self.assertNotEqual(router._net(a).cluster_id, router._net(b).cluster_id)

    def test_unroute_leaf_preserves_shared_trunk(self):
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route.branches import UnrouteError, removable_shapes

        ly, top = _cell()
        for x, y in ((0, 0), (4, 0), (2, 3)):
            _box(ly, top, "met1", x, y, x + 0.5, y + 0.5)
        a, b, c = [_term("met1", x, y) for x, y in ((0.25, 0.25), (4.25, 0.25), (2.25, 3.25))]
        router = route.Router(ly, top, T)
        trunk = router.route(a, b, "A", insert=True)
        leaf = db.DBox(2.18, trunk.landings[0].y, 2.32, 3.25).to_itype(ly.dbu)
        route.Route("A", shapes={"met1": db.Region(leaf)}).insert(ly, top, T)
        router.extract()
        self.assertEqual(router._net(a).cluster_id, router._net(c).cluster_id)
        trunk_key, leaf_key = _branch_keys(ly, top)
        with self.assertRaisesRegex(UnrouteError, "attached branch first"):
            removable_shapes(ly, top, trunk_key)
        for shape in removable_shapes(ly, top, leaf_key):
            shape.delete()
        router.extract()
        self.assertEqual(router._net(a).cluster_id, router._net(b).cluster_id)
        self.assertNotEqual(router._net(a).cluster_id, router._net(c).cluster_id)
        self.assertTrue(removable_shapes(ly, top, trunk_key))

    def test_unroute_branches_sharing_a_device_pad(self):
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route.branches import removable_shapes

        ly, top = _cell()
        pad = ly.create_cell("pad")
        _box(ly, pad, "met1", 0, 0, 1, 1)
        top.insert(db.CellInstArray(pad.cell_index(), db.Trans(3000, 3000)))
        for box in (db.Box(0, 3250, 3500, 3450), db.Box(3250, 3250, 3450, 6000)):
            route.Route("A", shapes={"met1": db.Region(box)}).insert(ly, top, T)
        self.assertEqual(len(removable_shapes(ly, top, _branch_keys(ly, top)[0])), 1)

    def test_lands_inside(self):
        """On a strip wider than the wire, the wire ends inside it: no neck where they meet."""
        import klayout.db as db
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.23, 1.0)              # a Magic S/D strip
        _box(ly, top, "met1", 3, 0.4, 3.5, 0.9)
        r = route.Router(ly, top, T).route(_term("met1", 0.115, 0.5), _term("met1", 3.25, 0.65), "A", insert=True)
        u = db.Region(top.begin_shapes_rec(ly.layer(*T.layer("met1")))).merged()
        self.assertEqual(u.width_check(140, False, db.Metrics.Euclidian).count(), 0)
        self.assertEqual(_space(u, 0.14), 0)
        self.assertEqual(r.violations, [])

    def test_already_connected(self):
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 3, 0.5)
        with self.assertRaises(route.NoRoute):
            route.Router(ly, top, T).route(_term("met1", 0.25, 0.25), _term("met1", 2.75, 0.25))

    def test_no_path(self):
        """A piece walled in on every routing layer can't be reached."""
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 4, 0, 4.5, 0.5)
        for name in ("li", "met1", "met2", "met3"):          # a closed ring of another net round the first piece
            for xy in ((-1, -1, 1.5, -0.6), (-1, 1.1, 1.5, 1.5), (-1, -1, -0.6, 1.5), (1.1, -1, 1.5, 1.5)):
                _box(ly, top, name, *xy)
        with self.assertRaises(route.NoRoute):
            route.Router(ly, top, T, margin=1.0).route(_term("met1", 0.25, 0.25), _term("met1", 4.25, 0.25))

    def test_blocked_pad_uses_other_landing_on_same_piece(self):
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        # Two pads tied on met4, above the router's layer range.
        for x in (2, 4.5):
            for layer in ("met1", "via", "met2", "via2", "met3", "via3"):
                _box(ly, top, layer, x, 0, x + 0.5, 0.5)
        _box(ly, top, "met4", 2, 0, 5, 0.5)
        for layer in ("li", "met1", "met2", "met3"):
            for box in ((1.4, -0.6, 3.1, -0.4), (1.4, 0.9, 3.1, 1.1),
                        (1.4, -0.6, 1.6, 1.1), (2.9, -0.6, 3.1, 1.1)):
                _box(ly, top, layer, *box)
        router = route.Router(ly, top, T, margin=1.0)
        a, b = _term("met1", 0.25, 0.25), _term("met1", 2.25, 0.25)
        r = router.route(a, b, "A", focus=(a.at, b.at))
        self.assertEqual(r.violations, [])
        self.assertTrue(4.5 <= r.landings[1].x <= 5)

    def test_route_to_nearest(self):
        """route_to: to the nearest of several pieces of the net."""
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 2, 0, 2.5, 0.5)
        _box(ly, top, "met1", 9, 0, 9.5, 0.5)
        r = route.Router(ly, top, T).route_to(_term("met1", 0.25, 0.25),
                                              [_term("met1", 2.25, 0.25), _term("met1", 9.25, 0.25)], "A")
        self.assertLess(r.shapes["met1"].bbox().right, 2600)

    def test_window_size_cap_rejects_huge_span(self):
        """Oversized spans fail fast with NoRoute instead of allocating a multi-GB grid."""
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 250, 250, 250.5, 250.5)
        rt = route.Router(ly, top, T)
        a, b = _term("met1", 0.25, 0.25), _term("met1", 250.25, 250.25)
        for max_cells in (route.maze.MAX_CELLS, None):
            with self.subTest(max_cells=max_cells):
                with self.assertRaisesRegex(route.NoRoute, "window too large"):
                    rt.route(a, b, "A", max_cells=max_cells)

    def test_search_limit_bounds_blocked_route(self):
        """Blocked routes stop at the shared A* expansion budget instead of escalating windows."""
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 30, 30, 30.5, 30.5)
        for name in ("li", "met1", "met2", "met3"):
            for xy in ((29, 29, 31.5, 29.4), (29, 31.1, 31.5, 31.5),
                       (29, 29, 29.4, 31.5), (31.1, 29, 31.5, 31.5)):
                _box(ly, top, name, *xy)
        rt = route.Router(ly, top, T)
        a, b = _term("met1", 0.25, 0.25), _term("met1", 30.25, 30.25)
        calls = []
        orig = rt._search

        def counting(*args, **kw):
            calls.append(kw.get("limit"))
            return orig(*args, **kw)

        rt._search = counting
        with self.assertRaisesRegex(route.NoRoute, "search limit reached"):
            rt.route(a, b, "A", limit=500)
        # Shared budget is exhausted on the first window; k=3 and k=8 are never searched.
        self.assertEqual(len(calls), 1)

    def test_long_open_diagonal_routes_within_default_budget(self):
        """The exact 3D layer-tour heuristic routes a 60x60 um open diagonal well within MAX_EXPAND."""
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 60, 60, 60.5, 60.5)
        r = route.Router(ly, top, T).route(_term("met1", 0.25, 0.25), _term("met1", 60.25, 60.25), "A")
        self.assertEqual(r.violations, [])
        self.assertGreater(r.length, 110.0)

    def test_clean_neck_respects_neighbor_clearance(self):
        """Neck-closing boxes in _clean never encroach on an adjacent net's spacing keep-out."""
        import klayout.db as db
        from klayout_tools import route
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.14, 1.0)
        _box(ly, top, "met1", 0.28, 0, 0.80, 0.81)
        rt = route.Router(ly, top, T)
        own = [db.Region() for _ in rt.layers]
        others = [db.Region() for _ in rt.layers]
        z1 = next(z for z, layer in enumerate(rt.layers) if layer.name == "met1")
        own[z1].insert(db.DBox(0, 0, 0.14, 1.0).to_itype(ly.dbu))
        others[z1].insert(db.DBox(0.28, 0, 0.80, 0.81).to_itype(ly.dbu))
        # Legal initial overhang (0.143 um from neighbor), whose unguarded neck patch drops to 0.135 um.
        shapes = {"met1": db.Region(db.DBox(0.08, 0.94, 0.22, 1.08).to_itype(ly.dbu))}
        s = int(round(T.width_space("met1")[1] / ly.dbu))
        self.assertEqual(shapes["met1"].separation_check(others[z1], s, False, db.Metrics.Euclidian).count(), 0)
        rt._clean(shapes, own, others)
        self.assertTrue((shapes["met1"] & others[z1]).is_empty())
        self.assertEqual(shapes["met1"].separation_check(others[z1], s, False, db.Metrics.Euclidian).count(), 0)


if __name__ == "__main__":
    unittest.main()
