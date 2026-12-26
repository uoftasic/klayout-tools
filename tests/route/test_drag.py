"""Dragging a run of a routed wire sideways (RTE-10, phase A), on a small hand-drawn cell with sky130A rules: the
router records each leg's centreline, a run between two bends moves with its neighbours stretching, the result
is checked like a routed leg, and what can't be dragged is refused with a reason.

    python3 -m unittest tests.route.test_drag
"""

import unittest

from tests.power._util import needs_klayout
from tests.route.test_maze import T, _box, _cell, _space, _term


def _net_of(layout, top, at, layer="met1"):
    from klayout_tools import route
    r = route.Router(layout, top, T)
    net = r.l2n.probe_net(r.regions[layer], at)
    return net.cluster_id if net is not None else None


@needs_klayout
class TestDrag(unittest.TestCase):
    def setUp(self):
        """Two pads joined round a wall of another net, on met1 only: the wire goes up, over and down."""
        import klayout.db as db
        from klayout_tools import route

        self.db = db
        self.layout, self.top = _cell()
        _box(self.layout, self.top, "met1", 0, 0, 0.5, 0.5)
        _box(self.layout, self.top, "met1", 6, 0, 6.5, 0.5)
        _box(self.layout, self.top, "met1", 3, -2, 3.3, 2)                   # the wall
        self.route = route.Router(self.layout, self.top, T, layers=["met1"]).route(
            _term("met1", 0.25, 0.25), _term("met1", 6.25, 0.25), "A", insert=True)
        self.assertEqual(self.route.violations, [])

    def _shapes(self):
        return {(li, str(s.polygon), str(s.properties())) for li in self.layout.layer_indexes()
                for s in self.top.shapes(li).each()}

    def _pick_run(self, horizontal, side):
        """(chain, run) of the longest interior run that is horizontal or not, left (-1) or right (+1) of the
        wall."""
        from klayout_tools.route import drag
        from klayout_tools.route.branches import ownership
        key = next(t[0] for li in self.layout.layer_indexes() for s in self.top.shapes(li).each()
                   if (t := ownership(s)) is not None)
        chain = drag.chains(self.layout, self.top, T, key)[0]
        best = None
        for i in chain.runs()[1:-1]:
            a, b = chain.nodes[i][1], chain.nodes[i + 1][1]
            if (a.y == b.y) != horizontal or (side and (a.x - 3150) * side < 0):
                continue
            if best is None or a.distance(b) > best[0]:
                best = (a.distance(b), i, a, b)
        _, i, a, b = best
        at = self.db.DPoint((a.x + b.x) / 2000, (a.y + b.y) / 2000)
        picked = drag.pick(self.layout, self.top, T, at)
        self.assertEqual(picked[1], i)
        return picked

    def test_route_records_its_centreline(self):
        from klayout_tools.core import props
        records = [props.route_path_of(s.property(props.ROUTE_PATH)) for li in self.layout.layer_indexes()
                   for s in self.top.shapes(li).each() if s.property(props.ROUTE_PATH)]
        self.assertEqual(len(records), 1)
        first, last, nodes = records[0]
        self.assertEqual(nodes, self.route.centreline)
        self.assertEqual(first, 0)
        self.assertEqual(last + 1, sum(1 for r in self.route.shapes.values() for _ in r.each()))
        self.assertEqual(props.route_path_of(props.route_path(first, last, nodes)), (first, last, nodes))
        self.assertIsNone(props.route_path_of("3-1;met1,0,0;met1,5,0"))

    def test_drag_away_from_the_wall(self):
        """The vertical run left of the wall moves 0.5 um further left: its neighbours stretch, the pads stay
        joined, the wire keeps its branch and records the new centreline, and it can be dragged again."""
        from klayout_tools.route import drag
        from klayout_tools.route.branches import ownership
        chain, run = self._pick_run(horizontal=False, side=-1)
        x = chain.nodes[run][1].x
        before = self._shapes()
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(-480, 300))
        self.assertEqual(plan.offset, self.db.Vector(-500, 0))              # across the run, on the grid
        self.assertEqual(plan.violations, [])
        self.assertEqual(self._shapes(), before)                            # planning leaves the layout alone
        self.assertIn(x - 500, {p.x for _, p in plan.nodes})
        self.assertEqual(plan.nodes[0], chain.nodes[0])
        self.assertEqual(plan.nodes[-1], chain.nodes[-1])
        drag.commit(self.layout, self.top, T, plan)
        keys = {t[0] for li in self.layout.layer_indexes() for s in self.top.shapes(li).each()
                if (t := ownership(s)) is not None}
        self.assertEqual(keys, {chain.key})
        a = _net_of(self.layout, self.top, self.db.DPoint(0.25, 0.25))
        self.assertIsNotNone(a)
        self.assertEqual(a, _net_of(self.layout, self.top, self.db.DPoint(6.25, 0.25)))
        metal = self.db.Region(self.top.shapes(self.layout.layer(*T.layer("met1"))))
        self.assertEqual(_space(metal, 0.14), 0)
        again, run2 = self._pick_run(horizontal=False, side=-1)
        self.assertEqual(again.nodes, plan.nodes)
        self.assertEqual(again.nodes[run2][1].x, x - 500)

    def test_drag_into_the_wall_is_reported(self):
        from klayout_tools.route import drag
        chain, run = self._pick_run(horizontal=False, side=-1)
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(500, 0))
        rules = " ".join(text for text, _ in plan.violations)
        self.assertIn("short", rules)
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(100, 0))
        self.assertTrue(any("space" in text for text, _ in plan.violations))

    def test_top_run_moves_up(self):
        from klayout_tools.route import drag
        chain, run = self._pick_run(horizontal=True, side=0)
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(0, 1000))
        self.assertEqual(plan.violations, [])
        drag.commit(self.layout, self.top, T, plan)
        self.assertEqual(_net_of(self.layout, self.top, self.db.DPoint(0.25, 0.25)),
                         _net_of(self.layout, self.top, self.db.DPoint(6.25, 0.25)))

    def test_end_runs_and_bare_wires_are_refused(self):
        from klayout_tools.route import drag
        chain, _ = self._pick_run(horizontal=False, side=-1)
        a, b = chain.nodes[0][1], chain.nodes[1][1]
        first, run = drag.pick(self.layout, self.top, T, self.db.DPoint((a.x + b.x) / 2000, (a.y + b.y) / 2000))
        self.assertEqual(run, 0)
        with self.assertRaisesRegex(drag.DragError, "lands"):
            drag.plan_drag(self.layout, self.top, T, first, run, self.db.Vector(0, 500))
        with self.assertRaisesRegex(drag.DragError, "routed wire"):
            drag.pick(self.layout, self.top, T, self.db.DPoint(3.15, 0))       # the wall: not routed
        # a wire whose record no longer matches its shapes (cut down to its first run) has nothing to drag
        import klayout.db as db
        (li, shape), = chain.shapes
        values = shape.properties()
        shape.delete()
        self.top.shapes(li).insert(db.PolygonWithProperties(db.Polygon(db.Box(a, b).enlarged(70, 70)), values))
        with self.assertRaisesRegex(drag.DragError, "no centreline"):
            drag.pick(self.layout, self.top, T, self.db.DPoint((a.x + b.x) / 2000, (a.y + b.y) / 2000))

    def test_a_wire_landing_on_the_run_keeps_it_from_moving(self):
        """Another branch (a met2 wire with a via down) lands on the run: moving the run would leave it hanging."""
        from klayout_tools import route
        from klayout_tools.route import drag
        from klayout_tools.route.branches import Branch
        chain, run = self._pick_run(horizontal=False, side=-1)
        x, y = chain.nodes[run][1].x, 1200
        r = route.Router(self.layout, self.top, T)
        r.x0 = r.y0 = 0
        z = {layer.name: k for k, layer in enumerate(r.layers)}
        shapes, _ = r._draw([(z["met2"], self.db.Point(1000, y)), (z["met2"], self.db.Point(x, y)),
                             (z["met1"], self.db.Point(x, y))])
        Branch(self.layout, self.top, T).insert(shapes)
        chain, run = drag.pick(self.layout, self.top, T, self.db.DPoint(x / 1000, 1.6))
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(-500, 0))
        self.assertTrue(any("join" in text for text, _ in plan.violations))

    def test_interactive_legs_join_into_one_chain(self):
        """Wires drawn click by click are one leg per click; runs across those clicks can be dragged."""
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route import drag
        from klayout_tools.route.interactive import Wiring
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 6, 0, 6.5, 0.5)
        terms = {"A": [_term("met1", 0.25, 0.25), _term("met1", 6.25, 0.25)]}
        w = Wiring(route.Router(ly, top, T), db.DPoint(0.25, 0.25), terms)
        for x, y in ((0.25, 2.0), (3.0, 2.0), (3.0, 3.0), (6.25, 3.0), (6.25, 0.25)):
            w.commit(db.DPoint(x, y))
        self.assertTrue(w.done)
        chain, run = drag.pick(ly, top, T, db.DPoint(1.5, 2.0))
        self.assertEqual(len(drag.chains(ly, top, T, chain.key)), 1)
        plan = drag.plan_drag(ly, top, T, chain, run, db.Vector(0, 500))
        self.assertEqual(plan.violations, [])
        # dragged up to the next horizontal run, the step between them goes and the two become one run
        plan = drag.plan_drag(ly, top, T, chain, run, db.Vector(0, 1000))
        self.assertEqual(plan.violations, [])
        drag.commit(ly, top, T, plan)
        self.assertEqual(_net_of(ly, top, db.DPoint(0.25, 0.25)), _net_of(ly, top, db.DPoint(6.25, 0.25)))
        chain, run = drag.pick(ly, top, T, db.DPoint(1.5, 3.0))
        a, b = chain.nodes[run][1], chain.nodes[run + 1][1]
        self.assertEqual((a.y, b.y, a.x, b.x), (3000, 3000, 250, 6250))

    def test_a_short_backtrack_at_a_corner_is_folded(self):
        """A hand-routed leg can end 50 nm past its corner (snapped to a pin's centre) while the next leg starts
        on the track: (3, 2) -> (3, 1.95), then (3, 1.95) up. The run up from there is still a run between two
        bends; before, it was refused as going on straight through a via."""
        import klayout.db as db
        from klayout_tools.route import drag
        from klayout_tools.route.branches import Branch
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 6, 0, 6.5, 0.5)
        hw = 70

        def leg(branch, points):
            region = db.Region()
            for a, b in zip(points, points[1:]):
                region.insert(db.Box(db.Point(*a), db.Point(*b)).enlarged(hw, hw))
            branch.insert({"met1": region.merged()}, centreline=[("met1", x, y) for x, y in points])

        branch = Branch(ly, top, T)
        leg(branch, [(250, 250), (250, 2000), (3000, 2000), (3000, 1950)])
        leg(branch, [(3000, 1950), (3000, 4000), (6250, 4000), (6250, 250)])
        chain, run = drag.pick(ly, top, T, db.DPoint(3.0, 3.0))
        self.assertNotIn((("met1", db.Point(3000, 1950))), chain.nodes)
        plan = drag.plan_drag(ly, top, T, chain, run, db.Vector(500, 0))
        self.assertEqual(plan.violations, [])
        drag.commit(ly, top, T, plan)
        self.assertEqual(_net_of(ly, top, db.DPoint(0.25, 0.25)), _net_of(ly, top, db.DPoint(6.25, 0.25)))
        # a longer turn back is not folded, and the refusal says what is there
        with self.assertRaisesRegex(drag.DragError, "turns back"):
            drag.moved(drag.Chain(None, [("met1", db.Point(*p)) for p in
                                         ((0, 0), (0, 2000), (3000, 2000), (3000, 1500), (3000, 4000),
                                          (6000, 4000), (6000, 0))], []), 3, db.Vector(500, 0))


if __name__ == "__main__":
    unittest.main()
