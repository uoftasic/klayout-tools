"""Dragging a run of a routed wire sideways (RTE-10), on small hand-drawn cells with sky130A rules: the router records
each leg's centreline, a run between two bends moves with its neighbours stretching, a run that ends where the wire
lands gets a jog there, a run can be split, a corner can be flipped, port labels stay on their wire, the result is
checked like a routed leg, and what can't be dragged is refused with a reason.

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

    def test_a_record_that_no_longer_fits(self):
        """A wire cut down to its first run is read from its shapes again; metal that is no wire's, and a wire with a
        branch, are refused."""
        import klayout.db as db
        from klayout_tools.route import drag
        chain, _ = self._pick_run(horizontal=False, side=-1)
        a, b = chain.nodes[0][1], chain.nodes[1][1]
        middle = db.DPoint((a.x + b.x) / 2000, (a.y + b.y) / 2000)
        with self.assertRaisesRegex(drag.DragError, "Make wiring editable"):
            drag.pick(self.layout, self.top, T, db.DPoint(3.15, 0))            # the wall
        with self.assertRaisesRegex(drag.DragError, "click a routed wire"):
            drag.pick(self.layout, self.top, T, db.DPoint(1.5, -1.5))          # nothing
        (li, shape), = chain.shapes
        values = shape.properties()
        shape.delete()
        run = db.Region(db.Box(a, b).enlarged(70, 70))
        made = self.top.shapes(li).insert(db.PolygonWithProperties(next(run.each()), values))
        got, run_index = drag.pick(self.layout, self.top, T, middle)
        self.assertEqual({p for _, p in got.nodes[run_index:run_index + 2]}, {a, b})
        made.delete()
        run.insert(db.Box(middle.to_itype(.001), middle.to_itype(.001) + db.Vector(1000, 1000)))
        self.top.shapes(li).insert(db.PolygonWithProperties(next(run.merged().each()), values))
        with self.assertRaisesRegex(drag.DragError, "branches or changes its width"):
            drag.pick(self.layout, self.top, T, middle)

    def test_a_wire_landing_on_the_run_goes_along(self):
        """Another branch (a met2 wire with a via down) lands on the run: its last run gets shorter, one undo step."""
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
        branch = Branch(self.layout, self.top, T)
        branch.insert(shapes)
        chain, run = drag.pick(self.layout, self.top, T, self.db.DPoint(x / 1000, 1.6))
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(-500, 0))
        self.assertEqual(plan.violations, [])
        (other, nodes, _), = plan.others
        self.assertEqual(other.key, (branch.order, branch.uid))
        self.assertEqual({name: at.x for name, at in nodes if at.x != 1000}, {"met1": x - 500, "met2": x - 500})
        drag.commit(self.layout, self.top, T, plan)
        self.assertEqual(_net_of(self.layout, self.top, self.db.DPoint(1, y / 1000), "met2"),
                         _net_of(self.layout, self.top, self.db.DPoint(0.25, 0.25)))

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


@needs_klayout
class TestEdits(unittest.TestCase):
    """Jogs, splits, flipped corners, snapping and labels, on one wire of met1 and met2 drawn node by node."""

    #        a met1 pad at (0, 0), up, right on met2, down and into a met1 pad at (6, 0)
    WIRE = [("met1", 0, 0), ("met1", 0, 2000), ("met2", 0, 2000), ("met2", 6000, 2000), ("met1", 6000, 2000),
            ("met1", 6000, 0)]

    def setUp(self):
        import klayout.db as db
        self.db = db

    def branch(self, nodes, record=True, width=None):
        """Another routed wire along ``nodes``, ``width`` um wide; its key. ``record``: with its centreline."""
        from klayout_tools import route
        from klayout_tools.route.branches import Branch
        r = route.Router(self.layout, self.top, T, width=width)
        r.x0 = r.y0 = 0
        z = {layer.name: k for k, layer in enumerate(r.layers)}
        shapes, _ = r._draw([(z[name], self.db.Point(x, y)) for name, x, y in nodes])
        branch = Branch(self.layout, self.top, T)
        branch.insert(shapes, centreline=nodes if record else None, width=width)
        return branch.order, branch.uid

    def wire(self, nodes, *more, pads=True):
        """A layout with ``nodes`` as a routed wire between pads at its ends (``pads``), and the boxes ``more``."""
        self.layout, self.top = _cell()
        for name, x, y in (nodes[0], nodes[-1]) if pads else ():
            _box(self.layout, self.top, name, x / 1000 - .25, y / 1000 - .25, x / 1000 + .25, y / 1000 + .25)
        for name, *box in more:
            _box(self.layout, self.top, name, *box)
        self.branch(nodes)
        self.ends = [(name, self.db.DPoint(x / 1000, y / 1000)) for name, x, y in (nodes[0], nodes[-1])]

    def pick(self, x, y, marks=()):
        from klayout_tools.route import drag
        return drag.pick(self.layout, self.top, T, self.db.DPoint(x, y), marks=marks)

    def place(self, plan):
        """Commit ``plan``: clean, and the pads are still joined. The new centreline as [(layer, x, y)]."""
        from klayout_tools.route import drag
        self.assertEqual(plan.violations, [])
        drag.commit(self.layout, self.top, T, plan)
        (la, a), (lb, b) = self.ends
        net = _net_of(self.layout, self.top, a, la)
        self.assertIsNotNone(net)
        self.assertEqual(net, _net_of(self.layout, self.top, b, lb))
        chain, = drag.chains(self.layout, self.top, T, plan.chain.key)
        self.assertEqual(chain.nodes, plan.nodes)
        return [(name, p.x, p.y) for name, p in plan.nodes]

    def drag(self, at, by, marks=()):
        from klayout_tools.route import drag
        return self.place(drag.plan_drag(self.layout, self.top, T, *self.pick(*at, marks), self.db.Vector(*by)))

    def test_an_end_run_gets_a_jog(self):
        """The end stays on the pad; the bend at the run's other end moves with it, via included."""
        self.wire(self.WIRE)
        self.assertEqual(self.drag((0, 1), (-500, 0)),
                         [("met1", 0, 0), ("met1", -500, 0), ("met1", -500, 2000), ("met2", -500, 2000)]
                         + self.WIRE[3:])

    def test_a_straight_wire_gets_two_jogs(self):
        self.wire([("met1", 0, 0), ("met1", 6000, 0)])
        self.assertEqual(self.drag((3, 0), (0, 1000)),
                         [("met1", 0, 0), ("met1", 0, 1000), ("met1", 6000, 1000), ("met1", 6000, 0)])
        # dragged back onto the line through its ends, the jogs go and it is one run again
        self.assertEqual(self.drag((3, 1), (0, -1000)), [("met1", 0, 0), ("met1", 6000, 0)])

    def test_straight_on_through_a_via(self):
        """The wire goes on in the same direction on another layer: the via stays and the jog is on the run's layer."""
        self.wire([("met1", 0, 0), ("met1", 3000, 0), ("met2", 3000, 0), ("met2", 6000, 0)])
        self.assertEqual(self.drag((1.5, 0), (0, 600)),
                         [("met1", 0, 0), ("met1", 0, 600), ("met1", 3000, 600), ("met1", 3000, 0),
                          ("met2", 3000, 0), ("met2", 6000, 0)])

    def test_split(self):
        """One mark: the part beside it moves alone. Two marks: a bump."""
        point = self.db.Point
        self.wire(self.WIRE)
        chain, run = self.pick(1, 2, [("met2", point(2000, 2000))])
        self.assertEqual([p.x for _, p in chain.nodes[run:run + 2]], [0, 2000])
        self.assertEqual(self.drag((3, 2), (0, -800), [("met2", point(2000, 2000)), ("met2", point(4000, 2000))]),
                         self.WIRE[:3] + [("met2", 2000, 2000), ("met2", 2000, 1200), ("met2", 4000, 1200),
                                          ("met2", 4000, 2000)] + self.WIRE[3:])
        self.wire(self.WIRE)
        self.assertEqual(self.drag((1, 2), (0, 700), [("met2", point(2000, 2000))]),
                         [("met1", 0, 0), ("met1", 0, 2700), ("met2", 0, 2700), ("met2", 2000, 2700),
                          ("met2", 2000, 2000)] + self.WIRE[3:])
        # marks on another layer, off the run or at its end split nothing
        self.wire(self.WIRE)
        marks = [("met1", point(2000, 2000)), ("met2", point(2000, 2050)), ("met2", point(6000, 2000))]
        self.assertEqual(self.pick(1, 2, marks)[0].nodes, self.pick(1, 2)[0].nodes)

    def test_flip_a_corner(self):
        from klayout_tools.route import drag
        self.wire([("met1", 0, 0), ("met1", 0, 2000), ("met1", 3000, 2000), ("met1", 3000, 4000), ("met1", 6000, 4000)])

        def flip(x, y):
            return drag.plan_flip(self.layout, self.top, T, *drag.pick_corner(self.layout, self.top, T,
                                                                              self.db.DPoint(x, y), 0.1))
        with self.assertRaisesRegex(drag.DragError, "no corner"):
            flip(1.5, 2)
        with self.assertRaisesRegex(drag.DragError, "no corner"):
            flip(0, 1.85)
        # the run right and the run up change places; the run up is then one with the first
        self.assertEqual(self.place(flip(3.05, 2)), [("met1", 0, 0), ("met1", 0, 4000), ("met1", 6000, 4000)])
        self.assertEqual(self.place(flip(0, 4)), [("met1", 0, 0), ("met1", 6000, 0), ("met1", 6000, 4000)])

    def test_flip_a_corner_with_a_via(self):
        """Each run keeps its layer, so the via goes to the other corner."""
        from klayout_tools.route import drag
        self.wire([("met1", 0, 0), ("met1", 0, 2000), ("met2", 0, 2000), ("met2", 3000, 2000)])
        chain, first, last = drag.pick_corner(self.layout, self.top, T, self.db.DPoint(0, 2), 0.1)
        self.assertEqual((first, last), (1, 2))
        self.assertEqual(self.place(drag.plan_flip(self.layout, self.top, T, chain, first, last)),
                         [("met1", 0, 0), ("met1", 3000, 0), ("met2", 3000, 0), ("met2", 3000, 2000)])

    def test_a_loop_goes(self):
        """The corner of a U flipped: the wire then comes to the other end first, and the rest of it goes."""
        from klayout_tools.route import drag
        self.wire(self.WIRE)
        chain, first, last = drag.pick_corner(self.layout, self.top, T, self.db.DPoint(0, 2), 0.1)
        self.assertEqual(self.place(drag.plan_flip(self.layout, self.top, T, chain, first, last)),
                         [("met1", 0, 0), ("met1", 6000, 0)])

    def test_flip_into_other_metal_is_reported(self):
        from klayout_tools.route import drag
        self.wire([("met1", 0, 0), ("met1", 0, 2000), ("met1", 3000, 2000)], ("met1", 1, -1, 1.5, 1))
        plan = drag.plan_flip(self.layout, self.top, T, *drag.pick_corner(self.layout, self.top, T,
                                                                          self.db.DPoint(0, 2), 0.1))
        self.assertTrue(any("short" in text for text, _ in plan.violations), plan.violations)

    def test_snap_into_line(self):
        """Within reach, a line through another corner or an end goes before the grid; ``in_line`` says which."""
        from klayout_tools.route import drag
        point, vector = self.db.Point, self.db.Vector
        chain = drag.Chain(None, [("met1", point(*p)) for p in ((0, 0), (0, 2000), (3000, 2000), (3000, 4010),
                                                                (6000, 4010))], [])
        self.assertEqual(drag.perpendicular(chain, 1, vector(0, 1850), 50), vector(0, 1850))
        self.assertEqual(drag.perpendicular(chain, 1, vector(0, 1850), 50, 200), vector(0, 2010))
        self.assertEqual(drag.perpendicular(chain, 1, vector(0, -1900), 50, 200), vector(0, -2000))
        self.assertEqual(drag.perpendicular(chain, 1, vector(0, 1700), 50, 200), vector(0, 1700))
        self.assertEqual(drag.perpendicular(chain, 1, vector(0, 120), 50, 200), vector())
        self.assertEqual(drag.in_line(chain, 1, vector(0, 2010)), point(3000, 4010))
        self.assertEqual(drag.in_line(chain, 1, vector(0, -2000)), point(0, 0))
        self.assertIsNone(drag.in_line(chain, 1, vector(0, 500)))
        # in line with the next run they become one
        self.assertEqual(drag.moved(chain, 1, vector(0, 2010)),
                         [("met1", point(0, 0)), ("met1", point(0, 4010)), ("met1", point(6000, 4010))])

    def test_labels_stay_on_the_wire(self):
        """A port's label goes with the metal under it, its pin shape is drawn again, and properties are kept; a label
        that still lies on the wire, and another wire's, don't move."""
        db = self.db
        self.wire(self.WIRE, ("met2", 2, 4, 5, 4.2))
        labels, pins = (self.top.shapes(self.layout.layer(*ld["met2"])) for ld in (T.label, T.pin))
        made = labels.insert(db.Text("OUT", db.Trans(3000, 2050)))
        made.set_property("note", "kept")
        labels.insert(db.Text("OTHER", db.Trans(3000, 4100)))
        self.top.shapes(self.layout.layer(*T.label["met1"])).insert(db.Text("LOW", db.Trans(0, 500)))
        pins.insert(db.Box(0, 1930, 6000, 2070))
        self.drag((3, 2), (0, 1000))
        self.assertEqual({s.text.string: (s.text.position().x, s.text.position().y) for s in labels.each()
                          if s.is_text()}, {"OUT": (3000, 3000), "OTHER": (3000, 4100)})
        self.assertEqual([s.property("note") for s in labels.each() if s.is_text() and s.text.string == "OUT"],
                         ["kept"])
        low, = self.top.shapes(self.layout.layer(*T.label["met1"])).each()
        self.assertEqual((low.text.position().x, low.text.position().y), (0, 500))
        pin = db.Region([s.polygon for s in pins.each() if not s.is_text()])
        metal = db.Region(self.top.shapes(self.layout.layer(*T.layer("met2"))))
        self.assertFalse(pin.is_empty())
        self.assertTrue((pin - metal).is_empty())
        self.assertTrue(pin.bbox().contains(db.Point(3000, 3000)))

    def test_a_label_on_a_layer_the_wire_leaves(self):
        """Flipped, the wire has no met2 left: its label and pin go to met1."""
        db = self.db
        from klayout_tools.route import drag
        self.wire(self.WIRE)
        self.top.shapes(self.layout.layer(*T.label["met2"])).insert(db.Text("OUT", db.Trans(3000, 2000)))
        self.top.shapes(self.layout.layer(*T.pin["met2"])).insert(db.Box(0, 1930, 6000, 2070))
        self.place(drag.plan_flip(self.layout, self.top, T, *drag.pick_corner(self.layout, self.top, T,
                                                                              db.DPoint(0, 2), 0.1)))
        for name, texts, pins in (("met1", [("OUT", 3000, 0)], 1), ("met2", [], 0)):
            shapes = [s for ld in {T.label[name], T.pin[name]} for s in self.top.shapes(self.layout.layer(*ld)).each()]
            self.assertEqual([(s.text.string, s.text.position().x, s.text.position().y) for s in shapes if s.is_text()],
                             texts)
            self.assertEqual(len([s for s in shapes if not s.is_text()]), pins)

    def others(self, plan):
        """{key: [(layer, x, y)]} of the wires that go along; the plan is clean and placed."""
        out = {chain.key: [(name, p.x, p.y) for name, p in nodes] for chain, nodes, _ in plan.others}
        self.place(plan)
        return out

    def test_wires_that_land_on_the_run_go_along(self):
        """One across the run gets shorter or longer; one along it moves with its last run; one on that one follows; one
        that lands beside the moved part, and one that only crosses, stay."""
        from klayout_tools.route import drag
        for record in (True, False):                            # with a centreline, or read from the shapes
            for by in (-600, 400):
                with self.subTest(record=record, by=by):
                    self.wire(self.WIRE)
                    across = self.branch([("met2", 1000, 2000), ("met2", 1000, 5000)], record)
                    along = self.branch([("met2", 3000, 2000), ("met3", 3000, 2000), ("met3", 5000, 2000),
                                         ("met2", 5000, 2000), ("met2", 5000, 5000)], record)
                    onto = self.branch([("met3", 4000, 2000), ("met3", 4000, 6000)], record)
                    self.branch([("met1", 0, 1000), ("met1", -3000, 1000)], record)
                    self.branch([("met3", 2000, 0), ("met3", 2000, 4000)], record)
                    plan = drag.plan_drag(self.layout, self.top, T, *self.pick(2.5, 2), self.db.Vector(0, by))
                    y = 2000 + by
                    self.assertEqual({key: sorted(nodes) for key, nodes in self.others(plan).items()}, {
                        across: [("met2", 1000, y), ("met2", 1000, 5000)],
                        along: [("met2", 3000, y), ("met2", 5000, y), ("met2", 5000, 5000), ("met3", 3000, y),
                                ("met3", 5000, y)],
                        onto: [("met3", 4000, y), ("met3", 4000, 6000)]})

    def test_a_wire_with_both_ends_on_the_run(self):
        from klayout_tools.route import drag
        self.wire(self.WIRE)
        loop = self.branch([("met2", 2000, 2000), ("met2", 2000, 4000), ("met2", 4000, 4000), ("met2", 4000, 2000)])
        plan = drag.plan_drag(self.layout, self.top, T, *self.pick(3, 2), self.db.Vector(0, -500))
        self.assertEqual(self.others(plan), {loop: [("met2", 2000, 1500), ("met2", 2000, 4000), ("met2", 4000, 4000),
                                                    ("met2", 4000, 1500)]})

    def test_a_via_on_the_run_goes_along_once(self):
        """A wire that is only a via has its two ends at one place: it moves by the offset, not twice."""
        from klayout_tools.route import drag
        self.wire(self.WIRE)
        via = self.branch([("met2", 3000, 2000), ("met3", 3000, 2000)])
        plan = drag.plan_drag(self.layout, self.top, T, *self.pick(1.5, 2), self.db.Vector(0, 1000))
        self.assertEqual({c.key: [(n, p.x, p.y) for n, p in nodes] for c, nodes, _ in plan.others},
                         {via: [("met2", 3000, 3000), ("met3", 3000, 3000)]})
        self.assertFalse([rule for rule, _ in plan.violations if "no longer join" in rule], plan.violations)

    def test_an_end_that_only_holds_wires_that_go_along_moves(self):
        """A run between two wires' vias moves whole, wherever on its ends they land; an end on a pad, or on a wire
        that only passes there, stays, with a jog."""
        from klayout_tools.route import drag
        run = [("met3", 0, 0), ("met3", 6000, 0)]
        for beside in (0, 100):
            for more, ends in (((), (0, 6000)), ((("met3", 5.8, -0.2, 6.2, 0.2),), (0,)),
                               ((("met3", -0.2, -0.2, 0.2, 0.2), ("met3", 5.8, -0.2, 6.2, 0.2)), ())):
                with self.subTest(beside=beside, more=more):
                    self.wire(run, *more, pads=False)
                    self.ends = [("met2", self.db.DPoint(beside / 1000, -3.9)),
                                 ("met2", self.db.DPoint(6 - beside / 1000, 3.9))]
                    up = self.branch([("met2", beside, -4000), ("met2", beside, 0), ("met3", beside, 0)])
                    down = self.branch([("met2", 6000 - beside, 4000), ("met2", 6000 - beside, 0),
                                        ("met3", 6000 - beside, 0)])
                    plan = drag.plan_drag(self.layout, self.top, T, *self.pick(3, 0), self.db.Vector(0, 1000))
                    self.assertEqual({p.x for _, p in plan.nodes if p.y == 0}, {0, 6000} - set(ends))
                    self.assertEqual({p.x for _, p in plan.nodes if p.y == 1000}, {0, 6000})
                    going = {chain.key for chain, _, _ in plan.others}
                    self.assertTrue(going >= {key for key, x in ((up, 0), (down, 6000)) if x in ends})
                    self.place(plan)

    def test_a_pad_that_stays_keeps_its_shape(self):
        """A via's pad drawn slimmer than the router's, to fit between its neighbours, where the via does not move."""
        from klayout_tools.route import drag
        slim = self.db.Box(-160, -105, 160, 105)
        self.wire([("met1", 0, 0), ("met2", 0, 0), ("met2", 0, 4000), ("met2", 3000, 4000)], pads=False)
        _box(self.layout, self.top, "met1", -1, -.07, 1, .07)
        _box(self.layout, self.top, "met2", 2.75, 3.75, 3.25, 4.25)
        self.ends = [("met1", self.db.DPoint(-.9, 0)), ("met2", self.db.DPoint(3, 4))]
        chain, run = self.pick(1.5, 4)
        li = self.layout.layer(*T.layer("met1"))
        max((shape for at, shape in chain.shapes if at == li), key=lambda shape: shape.area()).box = slim
        chain, run = self.pick(1.5, 4)
        drawn, _ = drag.redraw(self.layout, self.top, T, chain, chain.nodes)
        self.assertNotEqual(drawn["met1"].bbox(), slim)                         # what the router draws there
        plan = drag.plan_drag(self.layout, self.top, T, chain, run, self.db.Vector(0, 500))
        self.assertEqual(plan.shapes["met1"].bbox(), slim)
        self.place(plan)

    def test_a_wider_wire_goes_along(self):
        """A stub at the end of a wider trunk: the trunk's end goes along, and the stub's pad on the trunk's layer, too
        small alone, is checked with the trunk in place."""
        from klayout_tools.route import drag
        for by in (-500, 500):
            with self.subTest(by=by):
                self.wire([("met2", 0, 0), ("met2", 0, 4000), ("met3", 0, 4000)], pads=False)
                _box(self.layout, self.top, "met2", -1, -.25, 1, .25)
                _box(self.layout, self.top, "met3", 5.75, 3.75, 6.25, 4.25)
                self.ends = [("met2", self.db.DPoint(0, 0)), ("met3", self.db.DPoint(6, 4))]
                trunk = self.branch([("met3", 0, 4000), ("met3", 6000, 4000)], width=0.4)
                plan = drag.plan_drag(self.layout, self.top, T, *self.pick(0, 2), self.db.Vector(by, 0))
                self.assertEqual(plan.nodes[-1][1], self.db.Point(by, 4000))
                self.assertEqual(self.others(plan), {trunk: [("met3", by, 4000), ("met3", 6000, 4000)]})

    def test_a_gap_beside_wide_metal_is_filled(self):
        """A run next to a wide plate of its own net, closer than the plate's spacing: the gap goes."""
        from klayout_tools.route import drag
        wire = [("met3", 0, 0), ("met3", 0, 2000), ("met3", 4000, 2000), ("met3", 4000, -2000)]
        gap = self.db.Region(self.db.Box(500, -100, 2500, 150))
        for by, filled in ((-1000, False), (-1650, True)):      # 0.99 um from the plate's top edge; 0.34 um
            with self.subTest(by=by):
                self.wire(wire, ("met3", -5, -5, 0.15, 0.15), ("met3", 0.15, -5, 3.0, -0.14))
                plan = drag.plan_drag(self.layout, self.top, T, *self.pick(2, 2), self.db.Vector(0, by))
                self.assertEqual((gap - plan.shapes["met3"]).is_empty(), filled)
                self.place(plan)

    def test_a_wire_s_own_vias_must_not_overlap(self):
        from klayout_tools.route import drag
        self.wire([("met1", 0, -2000), ("met1", 0, 0), ("met2", 0, 0), ("met2", 1000, 0), ("met1", 1000, 0),
                   ("met1", 1000, 2000)])
        plan = drag.plan_drag(self.layout, self.top, T, *self.pick(1, 1), self.db.Vector(-900, 0))
        self.assertIn("via: would overlap another cut", [text for text, _ in plan.violations])

    def test_a_hole_too_small_is_filled(self):
        """A run that closes a loop with metal of its own net: the hole left between them needs a minimum area."""
        from klayout_tools.route import drag
        wire = [("met1", 0, 0), ("met1", 0, 3000), ("met1", 800, 3000), ("met1", 800, 0)]
        for by, holes in ((-2500, 1), (-2600, 0)):              # a hole 0.66 um wide and 0.29 or 0.19 um high
            with self.subTest(by=by):
                self.wire(wire, ("met1", -.07, -.07, .87, .14), pads=False)
                self.ends = [("met1", self.db.DPoint(0, 0)), ("met1", self.db.DPoint(.8, 0))]
                self.place(drag.plan_drag(self.layout, self.top, T, *self.pick(.4, 3), self.db.Vector(0, by)))
                metal = self.db.Region(self.top.begin_shapes_rec(self.layout.layer(*T.layer("met1")))).merged()
                self.assertEqual(metal.holes().count(), holes)

    def test_a_via_that_stays_must_be_covered(self):
        """A via of metal that can't go along: a move that leaves it partly covered is reported, one that a wide wire
        covers all the same is not."""
        from klayout_tools.route import drag
        via = (("met3", 2.83, 1.83, 3.17, 4), ("via2", 2.9, 1.9, 3.1, 2.1))
        for width, by, clean in ((140, 50, False), (600, 50, True), (600, 300, False)):
            with self.subTest(width=width, by=by):
                self.wire(self.WIRE)
                (chain,) = drag.chains(self.layout, self.top, T, self.pick(3, 2)[0].key)
                chain.width = width / 1000
                shapes, _ = drag.redraw(self.layout, self.top, T, chain, chain.nodes)
                drag.commit(self.layout, self.top, T, drag.DragPlan(chain, None, self.db.Vector(), chain.nodes, shapes))
                for name, *box in via:
                    _box(self.layout, self.top, name, *box)
                plan = drag.plan_drag(self.layout, self.top, T, *self.pick(3, 2), self.db.Vector(0, by))
                self.assertEqual([text for text, _ in plan.violations if "covered" in text],
                                 [] if clean else ["met2: a via2 of another wire would be covered by less than 0.085"])

    def test_a_cut_partly_on_another_is_reported(self):
        """Moved by less than a cut, the wire's via would lie half on one that stays: a cut of the wrong size."""
        from klayout_tools.route import drag
        self.wire(self.WIRE, ("met1", -.4, 1.75, .25, 2.25), ("met2", -.4, 1.75, .25, 2.25),
                  ("via", -.175, 1.925, -.025, 2.075))
        plan = drag.plan_drag(self.layout, self.top, T, *self.pick(3, 2), self.db.Vector(0, 50))
        self.assertTrue(any("overlap another cut" in text for text, _ in plan.violations), plan.violations)


if __name__ == "__main__":
    unittest.main()
