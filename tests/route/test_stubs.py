"""Move with routing on a 5T OTA routed by Route all (RTE-3): no dead-end stubs are left (``route.stubs``), a port
label resting on the moved device's own metal moves with it, and the result is DRC-clean and LVS-matched. On
gf180mcuD (the OTA placed by its layout.py inside GUARD_RINGs, routed by click-and-route): the ring ties survive
stub removal, and moves that need the old landings cut away still sign off.

    python3 -m unittest tests.route.test_stubs
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

SPICE = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice")
# the tutorial's placement (docs/guide/tutorial-ota5t.md), centres in um
PLACE = {"XM3": (-4, 8), "XM4": (4, 8), "XM1": (-4, 0), "XM2": (4, 0), "XM5": (0, -8)}


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestStubs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import maze
        from klayout_tools.schematic import importer
        kmp.register("sky130A")
        cls.work = tempfile.mkdtemp(prefix="kt_stubs_")
        cls.T = pdk_rules.get("sky130A")
        ly = db.Layout()
        top = ly.create_cell("ota5t")
        _, sc = importer.import_file(ly, top, SPICE, "sky130A")
        for inst in top.each_inst():
            x, y = PLACE[importer.instance_name(inst)]
            b = inst.dbbox()
            inst.transform(db.DTrans(round((x - b.center().x) / 0.005) * 0.005,
                                     round((y - b.center().y) / 0.005) * 0.005))
        routes, failed = maze.route_opens(ly, top, sc, cls.T)
        assert not failed, failed
        maze.fix_min_area(maze.Router(ly, top, cls.T))
        maze.label_ports(maze.Router(ly, top, cls.T), maze.net_terminals(ly, top, sc, cls.T), sc["ports"])
        cls.gds = os.path.join(cls.work, "routed.gds")
        ly.write(cls.gds)
        cls.sidecar = sc

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _load(self):
        import klayout.db as db
        ly = db.Layout()
        ly.read(self.gds)
        return ly, ly.cell("ota5t")

    def _move(self, name, dx, dy):
        import klayout.db as db
        from klayout_tools.route import move
        from klayout_tools.schematic import importer
        ly, top = self._load()
        inst = importer.instances_by_name(top)[name]
        before = inst.dbbox()
        plan = move.plan_move(ly, top, self.sidecar, self.T, name, db.Vector(int(dx * 1000), int(dy * 1000)))
        plan.insert(ly, top, self.T, inst)
        window = before + inst.dbbox()
        for route in plan.routes:
            for region in route.shapes.values():
                window += region.bbox().to_dtype(ly.dbu)
        return ly, top, plan, window.enlarged(2.0, 2.0)

    def test_routed_layout_has_no_dead_ends(self):
        from klayout_tools.route import stubs
        ly, top = self._load()
        self.assertEqual(stubs.dead_ends(ly, top, self.sidecar, self.T), [])

    def test_move_leaves_no_stubs(self):
        from klayout_tools.route import stubs
        from klayout_tools.schematic import check
        ly, top, plan, window = self._move("XM2", 0, 1.5)
        self.assertTrue(stubs.dead_ends(ly, top, self.sidecar, self.T))       # what the move alone leaves
        self.assertGreater(stubs.remove(ly, top, self.sidecar, self.T, window=window), 0)
        self.assertEqual(stubs.dead_ends(ly, top, self.sidecar, self.T), [])
        self.assertTrue(check.check(ly, top, self.sidecar, self.T).clean)

    def test_port_label_on_the_device_moves_with_it(self):
        from klayout_tools.schematic import check
        # Label ports put VBIAS on XM5's own gate metal (its net needs no wire)
        ly, top, plan, _ = self._move("XM5", 1, 0)
        texts = [shape for _, shape in plan.riding if shape.is_text()]
        self.assertEqual([t.text.string for t in texts], ["VBIAS"])
        self.assertTrue(check.check(ly, top, self.sidecar, self.T).clean)

    @unittest.skipUnless(shutil.which("klayout"), "needs the klayout binary for the PDK decks")
    def test_moved_and_pruned_layout_signs_off(self):
        from klayout_tools.route import stubs
        from klayout_tools.verify import signoff
        for name, dx, dy in (("XM3", -2, 0), ("XM5", 0, -1.5)):
            ly, top, plan, window = self._move(name, dx, dy)
            stubs.remove(ly, top, self.sidecar, self.T, window=window)
            gds = os.path.join(self.work, "%s.gds" % name)
            ly.write(gds)
            work = os.path.join(self.work, name)
            os.makedirs(work)
            self.assertEqual(signoff.klayout_drc(gds, "ota5t", work), {}, name)
            matched, info = signoff.klayout_lvs(gds, "ota5t", SPICE, work)
            self.assertTrue(matched, (name, info["circuits"]))


PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


@unittest.skipUnless(HAVE_GF and shutil.which("klayout"), "needs klayout, Magic and gf180mcuD")
class TestStubsGf180(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from klayout_tools import pdk as pdk_rules
        from tests.route.test_designs import route_from_placement
        cls.work = tempfile.mkdtemp(prefix="kt_stubs_gf_")
        cls.T = pdk_rules.get("gf180mcuD")
        cls.gds = os.path.join(cls.work, "routed.gds")
        ly, top, cls.sidecar, _, failed = route_from_placement("ota5t", "gf180mcuD", cls.gds)
        assert not failed, failed
        cls.top = top.name

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_ring_ties_are_not_stubs(self):
        import klayout.db as db
        from klayout_tools.route import stubs
        ly = db.Layout()
        ly.read(self.gds)
        self.assertEqual(stubs.dead_ends(ly, ly.cell(self.top), self.sidecar, self.T), [])

    def test_moves_sign_off(self):
        import klayout.db as db
        from klayout_tools.route import move, stubs
        from klayout_tools.schematic import importer
        from klayout_tools.verify import signoff
        spice = os.path.join(REPO, "designs", "ota5t", "gf180mcuD", "ota5t.spice")
        # M1 and M3 need their old landings cut away on gf180mcuD (metal1 is the devices' contact layer)
        for name, dx, dy in (("M1", 300, 0), ("M3", 0, -300), ("M4", 0, 300)):
            ly = db.Layout()
            ly.read(self.gds)
            top = ly.cell(self.top)
            inst = importer.instances_by_name(top)[name]
            before = inst.dbbox()
            plan = move.plan_move(ly, top, self.sidecar, self.T, name, db.Vector(dx, dy))
            plan.insert(ly, top, self.T, inst)
            stubs.remove(ly, top, self.sidecar, self.T, window=(before + inst.dbbox()).enlarged(3.0, 3.0))
            gds = os.path.join(self.work, "%s.gds" % name)
            ly.write(gds)
            work = os.path.join(self.work, name)
            os.makedirs(work)
            self.assertEqual(signoff.klayout_drc(gds, self.top, work, "gf180mcuD"), {}, name)
            self.assertEqual(signoff.magic_drc(gds, self.top, work, "gf180mcuD"), {}, name)
            matched, info = signoff.klayout_lvs(gds, self.top, spice, work, "gf180mcuD")
            self.assertTrue(matched, (name, info["circuits"]))

    def test_a_device_moves_with_its_guard_ring(self):
        """Clicking M5 (alone in its ring) picks it with the ring; clicking the ring round M1 and M2, outside
        them, picks the ring with both; clicking M1, which shares that ring, picks M1 alone."""
        import klayout.db as db
        from klayout_tools.route import move, stubs
        from klayout_tools.schematic import importer
        from klayout_tools.verify import signoff
        spice = os.path.join(REPO, "designs", "ota5t", "gf180mcuD", "ota5t.spice")
        ly = db.Layout()
        ly.read(self.gds)
        top = ly.cell(self.top)
        m5 = importer.instances_by_name(top)["M5"].dbbox().center()
        name, rings, _ = move.group_at(top, self.sidecar, m5)
        self.assertEqual(name, "M5")
        self.assertEqual([r.cell.basic_name() for r in rings], ["GUARD_RING"])     # the PCell, resizable
        m1 = importer.instances_by_name(top)["M1"].dbbox()
        self.assertEqual(move.group_at(top, self.sidecar, m1.center())[:2], ("M1", []))
        ring_1 = next(i for i in top.each_inst() if i.cell.basic_name() == "GUARD_RING"
                      and i.dbbox().contains(m1.center())).dbbox()
        name, group, _ = move.group_at(top, self.sidecar, db.DPoint(ring_1.left + 0.05, ring_1.center().y))
        self.assertEqual((name, sorted(importer.instance_name(i) or i.cell.basic_name() for i in group)),
                         ("M1", ["GUARD_RING", "M2"]))
        for click, dx, dy in ((m5, 0, -1000), (db.DPoint(ring_1.left + 0.05, ring_1.center().y), -1000, 0)):
            ly = db.Layout()
            ly.read(self.gds)
            top = ly.cell(self.top)
            name, companions, _ = move.group_at(top, self.sidecar, click)
            inst = importer.instances_by_name(top)[name]
            box = inst.dbbox()
            for c in companions:
                box += c.dbbox()
            plan = move.plan_move(ly, top, self.sidecar, self.T, name, db.Vector(dx, dy), companions=companions)
            plan.insert(ly, top, self.T, inst)
            stubs.remove(ly, top, self.sidecar, self.T,
                         window=(box + box.moved(db.DVector(dx * ly.dbu, dy * ly.dbu))).enlarged(3.0, 3.0))
            gds = os.path.join(self.work, "group_%s.gds" % name)
            ly.write(gds)
            work = os.path.join(self.work, "group_" + name)
            os.makedirs(work)
            self.assertEqual(signoff.klayout_drc(gds, self.top, work, "gf180mcuD"), {}, name)
            self.assertEqual(signoff.magic_drc(gds, self.top, work, "gf180mcuD"), {}, name)
            matched, info = signoff.klayout_lvs(gds, self.top, spice, work, "gf180mcuD")
            self.assertTrue(matched, (name, info["circuits"]))


if __name__ == "__main__":
    unittest.main()
