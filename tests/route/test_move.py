"""Route-aware device movement against a small layout with labelled contacts."""

import unittest

from tests.power._util import needs_klayout
from tests.route.test_maze import T, _box, _cell


@needs_klayout
class TestMove(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools.route import Router, net_terminals
        from klayout_tools.core import props
        from klayout_tools.schematic import importer

        self.db = db
        self.layout, self.top = _cell()
        pad = self.layout.create_cell("pad")
        _box(self.layout, pad, "met1", 0, 0, 0.5, 0.5)
        labels = self.layout.layer(*T.label["met1"])
        pad.shapes(labels).insert(db.DText("P", 0.25, 0.25))
        self.sidecar = {"instances": {}, "ports": []}
        for name, x in (("a", 0), ("b", 5000)):
            inst = self.top.insert(db.CellInstArray(pad.cell_index(), db.Trans(x, 0)))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            self.sidecar["instances"][name] = {"kind": "block", "terminals": {"P": "N"}}
        self.instance = importer.instances_by_name(self.top)["a"]
        a, b = net_terminals(self.layout, self.top, self.sidecar, T)["N"]
        self.trunk = Router(self.layout, self.top, T).route(a, b, "N")

    def test_move_extends_owned_wire(self):
        from klayout_tools.route.move import plan_move
        from klayout_tools.schematic.check import check

        self.trunk.insert(self.layout, self.top, T)
        li = self.layout.find_layer(*T.layer("met1"))
        baseline = self.db.Region(self.top.shapes(li))
        old = self.instance.cplx_trans
        plan = plan_move(self.layout, self.top, self.sidecar, T, "a", self.db.Vector(0, 1800))
        self.assertTrue(plan.routes)
        self.assertEqual(self.instance.cplx_trans, old)
        self.assertTrue((self.db.Region(self.top.shapes(li)) ^ baseline).is_empty())
        plan.insert(self.layout, self.top, T, self.instance)
        self.assertEqual(self.instance.cplx_trans.disp.y, 1800)
        self.assertTrue((baseline - self.db.Region(self.top.shapes(li))).is_empty())
        self.assertTrue(check(self.layout, self.top, self.sidecar, T).clean)

    def test_failed_move_is_atomic_and_explicit_open_is_possible(self):
        from klayout_tools.route import NoRoute
        from klayout_tools.route.move import plan_move

        for name, region in self.trunk.shapes.items():
            self.top.shapes(self.layout.layer(*T.layer(name))).insert(region)
        original = self.instance.cplx_trans
        with self.assertRaisesRegex(NoRoute, "open an existing connection"):
            plan_move(self.layout, self.top, self.sidecar, T, "a", self.db.Vector(0, 1800))
        self.assertEqual(self.instance.cplx_trans, original)
        self.assertFalse(plan_move(self.layout, self.top, self.sidecar, T, "a",
                                   self.db.Vector(0, 1800), leave_open=True).routes)
        with self.assertRaisesRegex(NoRoute, "overlap"):
            plan_move(self.layout, self.top, self.sidecar, T, "a", self.db.Vector(5000, 0))
        self.assertEqual(self.instance.cplx_trans, original)

    def test_blocked_placement_preserves_spacing_even_when_leaving_open(self):
        from klayout_tools.route import NoRoute
        from klayout_tools.route.move import plan_move

        self.trunk.insert(self.layout, self.top, T)
        _box(self.layout, self.top, "met1", 0.55, 1.8, 1.15, 2.3)
        original = self.instance.cplx_trans
        with self.assertRaisesRegex(NoRoute, "spacing"):
            plan_move(self.layout, self.top, self.sidecar, T, "a", self.db.Vector(0, 1800), leave_open=True)
        self.assertEqual(self.instance.cplx_trans, original)

    def test_replaces_safe_leaf_wires_when_the_old_landing_would_short(self):
        import klayout.db as db
        from klayout_tools.route import Router, net_terminals
        from klayout_tools.route.move import plan_move
        from klayout_tools.core import props
        from klayout_tools.schematic import check, importer

        layout, top = _cell()
        pad = layout.create_cell("two_contacts")
        labels = layout.layer(*T.label["met1"])
        for name, y in (("P", 0), ("Q", 1)):
            _box(layout, pad, "met1", 0, y, 0.5, y + 0.5)
            pad.shapes(labels).insert(db.DText(name, 0.25, y + 0.25))
        for name, x in (("a", 0), ("b", 5000)):
            inst = top.insert(db.CellInstArray(pad.cell_index(), db.Trans(x, 0)))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
        sidecar = {"ports": [], "instances": {
            name: {"kind": "block", "terminals": {"P": "P", "Q": "Q"}} for name in ("a", "b")}}
        router = Router(layout, top, T)
        for net, (a, b) in net_terminals(layout, top, sidecar, T).items():
            router.route(a, b, net, insert=True)
        instance = importer.instances_by_name(top)["a"]
        plan = plan_move(layout, top, sidecar, T, "a", db.Vector(0, 900))
        self.assertTrue(plan.removed)
        self.assertTrue(plan.routes)
        self.assertEqual(instance.cplx_trans.disp.y, 0)
        self.assertTrue(all(shape.is_valid() for shape in plan.removed))
        plan.insert(layout, top, T, instance)
        self.assertEqual(instance.cplx_trans.disp.y, 900)
        self.assertTrue(check.check(layout, top, sidecar, T).clean)


@needs_klayout
class TestMoveInsideABlock(unittest.TestCase):
    """A device inside a block whose metal carries wiring or port labels drawn in the cell placing the block
    (the Miller OTA's ota_miller over miller_output and miller_input): Move with routing edits only the block,
    so such a move is refused rather than leaving the parent open; a device nothing above lands on still moves.
    Remove stubs keeps block routing that the parent's wiring lands on."""

    def setUp(self):
        import os
        import klayout.db as db
        from klayout_tools.core import sidecar
        from tests.power._util import REPO
        self.db = db
        gds = os.path.join(REPO, "designs", "ota_miller", "sky130A", "ota_miller.gds")
        self.layout = db.Layout()
        self.layout.read(gds)
        self.sidecars = sidecar.read(sidecar.path(gds))["cells"]

    def test_wiring_above_refuses_the_move(self):
        from klayout_tools.route.move import AboveError, plan_move
        from klayout_tools.schematic import importer
        cell = self.layout.cell("miller_output")
        before = importer.instances_by_name(cell)["XM6"].cplx_trans
        with self.assertRaisesRegex(AboveError, r"in ota_miller land on XM6 \(VDD, VOUT, VX\)"):
            plan_move(self.layout, cell, self.sidecars["miller_output"], T, "XM6", self.db.Vector(2000, 0))
        with self.assertRaisesRegex(AboveError, r"VINN"):        # the top-level port label on XM1's gate
            plan_move(self.layout, self.layout.cell("miller_input"), self.sidecars["miller_input"], T, "XM1",
                      self.db.Vector(2000, 0))
        self.assertEqual(importer.instances_by_name(cell)["XM6"].cplx_trans, before)

    def test_a_device_nothing_lands_on_moves_and_the_parent_stays_clean(self):
        from klayout_tools.route.move import plan_move
        from klayout_tools.schematic import check, importer
        cell = self.layout.cell("miller_input")
        plan = plan_move(self.layout, cell, self.sidecars["miller_input"], T, "XM3", self.db.Vector(2000, 0))
        plan.insert(self.layout, cell, T, importer.instances_by_name(cell)["XM3"])
        self.assertTrue(check.check(self.layout, cell, self.sidecars["miller_input"], T).clean)
        self.assertTrue(check.check(self.layout, self.layout.cell("ota_miller"), self.sidecars["ota_miller"],
                                    T).clean)

    def test_stubs_keep_routing_the_parent_lands_on(self):
        from klayout_tools.route import hier, stubs
        from klayout_tools.route.branches import Branch
        db, ly = self.db, self.layout
        cell, top = ly.cell("miller_output"), ly.cell("ota_miller")
        # a router-owned met2 piece in the block that connects nothing there: a dead end
        box = db.Box(-6000, 20000, -5000, 20400)
        Branch(ly, cell, T).insert({"met2": db.Region(box)})
        li = ly.find_layer(*T.layer("met2"))
        self.assertEqual(len(stubs.dead_ends(ly, cell, self.sidecars["miller_output"], T)), 1)
        # a met2 wire in ota_miller landing on it (the block sits at x 37 um there)
        trans = next(p.child_inst().cplx_trans for p in cell.each_parent_inst())
        top.shapes(li).insert(box.transformed(trans).enlarged(0, 100).moved(db.Vector(500, 0)))
        self.assertTrue(hier.above(ly, cell, T))
        self.assertEqual(stubs.dead_ends(ly, cell, self.sidecars["miller_output"], T), [])


class TestTrim(unittest.TestCase):
    """The last resort of a move: the wiring at the old place cut away and drawn again."""

    def test_what_stays_is_legal(self):
        """A wire with a via, cut by a box edge at every height: the via's metal and the minimum width hold."""
        import klayout.db as db
        from klayout_tools import pdk
        from klayout_tools.route.branches import Branch
        from klayout_tools.route.move import _trim
        from klayout_tools.verify import tier0
        for name, metal, cut, upper in (("sky130A", "met2", "via2", "met3"), ("gf180mcuD", "metal2", "via2", "metal3")):
            t = pdk.get(name)
            half = round(500 * t.um(cut))
            for edge in range(-300, 320, 20):
                ly = db.Layout()
                ly.dbu = 0.001
                top = ly.create_cell("top")
                Branch(ly, top, t).insert({metal: db.Region(db.Box(-3000, -200, 3000, 200)),
                                           upper: db.Region(db.Box(-3000, -200, 3000, 200)),
                                           cut: db.Region(db.Box(-half, -half, half, half))})
                for li, shape, kept in _trim(ly, top, t, db.Box(-1000, -5000, 5000, edge), []):
                    top.shapes(li).erase(shape)
                    for piece in kept:
                        top.shapes(li).insert(piece)
                self.assertEqual([r for r, _ in tier0.check(ly, top, name)], [], (name, edge))
                gone = top.shapes(ly.layer(*t.layer(cut))).is_empty()
                self.assertEqual(gone, edge >= -half, (name, edge))
                near = db.Box(-half, -half, half, half).enlarged(50, 50)
                for m in (metal, upper):
                    drawn = db.Region(top.begin_shapes_rec(ly.layer(*t.layer(m))))
                    self.assertTrue(gone or (db.Region(near) - drawn).is_empty(), (name, m, edge))

    @needs_klayout
    def test_amplifier_moves_are_clean(self):
        """Moves of the 5T OTA's input device that need it, by the deck and the connectivity check."""
        import os
        import klayout.db as db
        from klayout_tools import pdk
        from klayout_tools.core import sidecar
        from klayout_tools.route.move import plan_move
        from klayout_tools.schematic import check, importer
        from klayout_tools.verify import engine
        from tests.power._util import REPO
        gds, t = os.path.join(REPO, "designs/ota5t/sky130A/ota5t.gds"), pdk.get("sky130A")
        for delta in ((0, -500), (1000, 0), (-2600, 0)):
            ly = db.Layout()
            ly.read(gds)
            top = ly.top_cell()
            link = importer.read_sidecar(sidecar.path(gds), top.name)
            plan = plan_move(ly, top, link, t, "XM1", db.Vector(*delta))
            self.assertTrue(plan.trimmed, delta)
            plan.insert(ly, top, t, importer.instances_by_name(top)["XM1"])
            found = engine.check_area(ly, top, top.dbbox().enlarged(1, 1), "sky130A")
            self.assertEqual({r for tier in (0, 1) for r, _ in found[tier]}, set(), delta)
            self.assertTrue(check.check(ly, top, link, t).clean, delta)
