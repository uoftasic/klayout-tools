"""PLC-1 initial placement on the real import path and with overlapping rectangles."""

from itertools import combinations
from pathlib import Path
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO, db, needs_klayout

from klayout_tools import pdk
from klayout_tools.core import props
from klayout_tools.schematic import importer, rooms, xschem
from klayout_tools.schematic.session import Session


def _clear(a, b, gap_dbu):
    return max(a.left - b.right, b.left - a.right, a.bottom - b.top, b.bottom - a.top) >= gap_dbu


@needs_klayout
class TestLegalizer(unittest.TestCase):
    def test_clearance_order_and_grid(self):
        from klayout_tools.schematic import placement

        layout = db.Layout()
        layout.dbu = 0.002  # the sky130 0.005 µm grid is representable every 5 DBU
        table = pdk.get("sky130A")
        shapes = {"left": db.Box(-11, -7, 189, 93), "right": db.Box(36, 4, 503, 128),
                  "upper": db.Box(29, -9, 315, 195), "upper#2": db.Box(29, -9, 315, 195)}
        cells = []
        for name, shape in shapes.items():
            cell = layout.create_cell(name)
            cell.shapes(layout.layer(1, 0)).insert(shape)
            cells.append((name, cell, {}))
        anchors = {"left": (0, 0), "right": (10, 0), "upper": (0, -10)}
        existing = db.Box(3, 21, 201, 207)
        offsets, extent = placement.schematic(layout, table, cells, anchors, existing, 2)
        reversed_offsets, _ = placement.schematic(layout, table, reversed(cells), anchors, existing, 2)
        self.assertEqual(offsets, reversed_offsets)
        self.assertTrue(existing.inside(extent))
        boxes = {name: offset.to_itype(layout.dbu) * shapes[name] for name, offset in offsets.items()}
        self.assertGreater(boxes["right"].left, boxes["left"].right)
        self.assertGreater(boxes["upper"].bottom, boxes["left"].top)
        self.assertGreater(boxes["upper#2"].left, boxes["upper"].right)
        for offset in offsets.values():
            shift = offset.to_itype(layout.dbu).disp
            self.assertEqual((shift.x % 5, shift.y % 5), (0, 0))
        for a, b in combinations(list(boxes.values()) + [existing], 2):
            self.assertTrue(_clear(a, b, 1000))

    def test_hierarchical_rooms_and_block_orientation(self):
        from klayout_tools.schematic import placement

        layout = db.Layout()
        layout.dbu = 0.001
        table = pdk.get("sky130A")
        shapes = {
            "x1/XM1": db.Box(0, 0, 1200, 800),
            "x1/XM2": db.Box(0, 0, 1400, 1000),
            "x2/a/XM1": db.Box(0, 0, 1000, 800),
            "x2/a/XM2": db.Box(0, 0, 1000, 800),
            "x2/b/XM1": db.Box(0, 0, 1500, 900),
            "x3#1/XM1": db.Box(0, 0, 1000, 800),
            "x3#2/XM1": db.Box(0, 0, 1000, 800),
            "XCC": db.Box(0, 0, 3000, 3000),
            "blk": db.Box(0, 0, 4000, 2000),
        }
        cells = []
        for name, shape in shapes.items():
            cell = layout.create_cell(name)
            cell.shapes(layout.layer(1, 0)).insert(shape)
            spec = {"kind": "block"} if name == "blk" else {"kind": "mos"}
            cells.append((name, cell, spec))

        # x1 at (0, 0) unflipped; x2 at (200, 0) flipped; blk rotated 90 deg CW (rot=1, flip=0).
        symbols = {
            "x1": (0, 0, 0, 0),
            "x1/XM1": (0, 0, 0, 0),
            "x1/XM2": (200, 0, 0, 0),
            "x2": (200, 0, 0, 1),
            "x2/a": (200, 0, 0, 1),
            "x2/a/XM1": (200, 0, 0, 1),
            "x2/a/XM2": (100, 0, 0, 1),  # mirrored left of a/XM1 inside flipped x2
            "x2/b": (0, 0, 0, 1),        # mirrored left of x2/a inside flipped x2
            "x2/b/XM1": (0, 0, 0, 1),
            "x3": (400, 0, 0, 0),
            "x3/XM1": (400, 0, 0, 0),
            "XCC": (200, 200, 0, 0),
            "blk": (400, 200, 1, 0),
        }
        offsets, _ = placement.schematic(layout, table, cells, symbols, db.Box(), 2.0, room_margin=1.0)
        placed_boxes = {n: offsets[n].to_itype(layout.dbu) * shapes[n] for n in shapes}

        # Every pair keeps at least 2 µm (2000 DBU) clearance and snaps to the 5 nm (5 DBU) grid.
        for n, t in offsets.items():
            disp = t.to_itype(layout.dbu).disp
            self.assertEqual((disp.x % 5, disp.y % 5), (0, 0), n)
        for a, b in combinations(placed_boxes.values(), 2):
            self.assertTrue(_clear(a, b, 2000))

        # Block x1: XM1 left of XM2. Block x2 (flipped): x2/b left of x2/a, and a/XM2 left of a/XM1.
        self.assertLess(placed_boxes["x1/XM1"].right, placed_boxes["x1/XM2"].left)
        self.assertLess(placed_boxes["x2/b/XM1"].right, placed_boxes["x2/a/XM2"].left)
        self.assertLess(placed_boxes["x2/a/XM2"].right, placed_boxes["x2/a/XM1"].left)

        # Kept block cell ``blk`` took rot=1 CW (KLayout R270: rot=3), swapping its 4x2 box to 2x4.
        blk_t = offsets["blk"].to_itype(layout.dbu)
        self.assertEqual((blk_t.rot, blk_t.is_mirror()), (3, False))
        self.assertEqual((placed_boxes["blk"].width(), placed_boxes["blk"].height()), (2000, 4000))

        # Top-level room bounding boxes (enlarged by 1 µm margin) are disjoint from each other and XCC.
        room_boxes = {
            "x1": (placed_boxes["x1/XM1"] + placed_boxes["x1/XM2"]).enlarged(1000, 1000),
            "x2": (placed_boxes["x2/a/XM1"] + placed_boxes["x2/a/XM2"] + placed_boxes["x2/b/XM1"]).enlarged(1000, 1000),
            "x3#1": placed_boxes["x3#1/XM1"].enlarged(1000, 1000),
            "x3#2": placed_boxes["x3#2/XM1"].enlarged(1000, 1000),
            "XCC": placed_boxes["XCC"],
            "blk": placed_boxes["blk"],
        }
        for a, b in combinations(room_boxes.values(), 2):
            self.assertTrue(_clear(a, b, 2000))


@needs_klayout
def _cells(layout, shapes):
    cells = {}
    for name, (box, spec) in shapes.items():
        cell = layout.create_cell(name.replace("/", "_"))
        cell.shapes(layout.layer(1, 0)).insert(box)
        cells[name] = (name, cell, spec)
    return cells


def _hpwl(boxes, specs):
    nets = {}
    for name, box in boxes.items():
        for net in specs[name].get("terminals", {}).values():
            nets.setdefault(net, []).append(box.center())
    return sum(max(p.x for p in ps) - min(p.x for p in ps) + max(p.y for p in ps) - min(p.y for p in ps)
               for net, ps in nets.items() if len(ps) > 1 and net != "VDD")


@needs_klayout
class TestConnectivity(unittest.TestCase):
    """Springs and annealing on plain boxes: a chain drawn out of name order, supplies, wells, anchors."""

    def setUp(self):
        self.layout = db.Layout()
        self.layout.dbu = 0.001
        self.table = pdk.get("sky130A")
        # a chain a-d-b-f-c-e (parking's name order puts its neighbours apart), everything on VDD
        chain = ["a", "d", "b", "f", "c", "e"]
        self.specs = {}
        for i, name in enumerate(chain):
            terms = {"VDD": "VDD"}
            if i:
                terms["L"] = "n%d" % i
            if i < len(chain) - 1:
                terms["R"] = "n%d" % (i + 1)
            self.specs[name] = {"kind": "res", "terminals": terms}
        self.shapes = {n: (db.Box(0, 0, 3000, 2000), spec) for n, spec in self.specs.items()}

    def _place(self, mode, cells, **kw):
        from klayout_tools.schematic import placement
        if mode == "connectivity":
            return placement.connectivity(self.layout, self.table, cells, db.Box(), 2.0, **kw)
        placed, extent, ctx = placement.solve(self.layout, self.table, cells, 2.0, mode=mode)
        return placement._below(self.layout, placed, extent, ctx.base_transforms, db.Box(), ctx.step, ctx.gap)

    def _boxes(self, offsets, shapes):
        return {n: t.to_itype(self.layout.dbu) * shapes[n][0] for n, t in offsets.items()}

    def test_shorter_than_parking_legal_and_deterministic(self):
        cells = _cells(self.layout, self.shapes)
        offsets, _ = self._place("connectivity", list(cells.values()))
        again, _ = self._place("connectivity", list(reversed(list(cells.values()))))
        self.assertEqual(offsets, again)
        boxes = self._boxes(offsets, self.shapes)
        for a, b in combinations(boxes.values(), 2):
            self.assertTrue(_clear(a, b, 2000))
        for t in offsets.values():
            disp = t.to_itype(self.layout.dbu).disp
            self.assertEqual((disp.x % 5, disp.y % 5), (0, 0))
        parked, _ = self._place("park", list(cells.values()))
        self.assertLess(_hpwl(boxes, self.specs), 0.7 * _hpwl(self._boxes(parked, self.shapes), self.specs))

    def test_wells_kept_apart(self):
        # p and n devices tied in a ring of nets: the p devices' outline holds no n device
        shapes = {}
        for i in range(8):
            kind = "pfet" if i % 2 else "nfet"
            shapes["m%d" % i] = (db.Box(0, 0, 2500, 1500), {"kind": "mos", "cell": "sky130_fd_pr__%s_01v8" % kind,
                                 "terminals": {"D": "n%d" % i, "G": "n%d" % ((i + 1) % 8), "S": "VSS",
                                               "B": "VDD" if i % 2 else "VSS"}})
        cells = _cells(self.layout, shapes)
        offsets, _ = self._place("connectivity", list(cells.values()))
        boxes = self._boxes(offsets, shapes)
        for pol, other in (("pfet", "nfet"), ("nfet", "pfet")):
            hull = db.Box()
            for n, b in boxes.items():
                if pol in shapes[n][1]["cell"]:
                    hull += b
            self.assertFalse([n for n, b in boxes.items() if other in shapes[n][1]["cell"] and b.overlaps(hull)])

    def test_anchor_pulls_along_x(self):
        cells = _cells(self.layout, self.shapes)
        anchors = [(db.DPoint(200, 0), {"n5"})]        # beside the last device of the chain, far right
        offsets, _ = self._place("connectivity", list(cells.values()), anchors=anchors)
        boxes = self._boxes(offsets, self.shapes)
        self.assertEqual(max(boxes, key=lambda n: boxes[n].center().x), "e")

    def test_hierarchy_groups_blocks(self):
        shapes = {}
        for block in ("x1", "x2"):
            for dev in ("XA", "XB", "XC"):
                shapes[f"{block}/{dev}"] = (db.Box(0, 0, 2000, 2000), {"kind": "res", "terminals": {
                    "P": f"{block}/mid", "N": "out" if dev == "XC" else f"{block}/{dev.lower()}"}})
        cells = _cells(self.layout, shapes)
        offsets, _ = self._place("connectivity", list(cells.values()), room_margin=1.0)
        boxes = self._boxes(offsets, shapes)
        rooms_ = {b: sum((boxes[n] for n in boxes if n.startswith(b + "/")), db.Box()).enlarged(1000, 1000)
                  for b in ("x1", "x2")}
        self.assertTrue(_clear(rooms_["x1"], rooms_["x2"], 2000))

    def test_matched_groups_one_row(self):
        # a and e sit at the two ends of the chain: matched, they still end up side by side, tops aligned
        cells = _cells(self.layout, self.shapes)
        for mode in ("connectivity", "schematic"):
            kw = {"groups": [["a", "e"]]}
            if mode == "schematic":
                from klayout_tools.schematic import placement
                symbols = {n: (i * 400, 0, 0, 0) for i, n in enumerate(["a", "d", "b", "f", "c", "e"])}
                offsets, _ = placement.schematic(self.layout, self.table, list(cells.values()), symbols, db.Box(),
                                                 2.0, **kw)
            else:
                offsets, _ = self._place(mode, list(cells.values()), **kw)
            boxes = self._boxes(offsets, self.shapes)
            a, e = boxes["a"], boxes["e"]
            self.assertEqual(a.top, e.top, mode)
            self.assertEqual(min(abs(a.left - e.right), abs(e.left - a.right)), 2000, mode)
            for x, y in combinations(boxes.values(), 2):
                self.assertTrue(_clear(x, y, 2000))

    def test_matched_copies_interleave_in_blocks(self):
        shapes = {}
        for block in ("x1", "x2"):
            for dev in ("XA", "XB"):
                for k in (1, 2):
                    shapes[f"{block}/{dev}#{k}"] = (db.Box(0, 0, 2000, 3000), {"kind": "res", "terminals": {
                        "P": f"{block}/{dev.lower()}", "N": "out"}})
            shapes[f"{block}/XC"] = (db.Box(0, 0, 2000, 3000), {"kind": "res", "terminals": {"P": f"{block}/xa"}})
        cells = _cells(self.layout, shapes)
        offsets, _ = self._place("connectivity", list(cells.values()), groups=[["x1/XA", "x1/XB"]])
        boxes = self._boxes(offsets, shapes)
        row = sorted((n for n in boxes if n.startswith("x1/X") and not n.endswith("XC")),
                     key=lambda n: boxes[n].left)
        self.assertEqual(row, ["x1/XA#1", "x1/XB#1", "x1/XB#2", "x1/XA#2"])   # A B B A
        self.assertEqual(len({boxes[n].top for n in row}), 1)
        rooms_ = {b: sum((boxes[n] for n in boxes if n.startswith(b + "/")), db.Box()) for b in ("x1", "x2")}
        self.assertTrue(_clear(rooms_["x1"], rooms_["x2"], 2000))


@needs_klayout
class TestPlaceAgain(unittest.TestCase):
    def setUp(self):
        self.layout = db.Layout()
        self.layout.dbu = 0.001
        self.table = pdk.get("sky130A")
        self.top = self.layout.create_cell("top")
        self.sidecar = {"instances": {}}
        self.insts = {}
        chain = ["a", "d", "b", "f"]
        for i, name in enumerate(chain):
            cell = self.layout.create_cell("dev_" + name)
            cell.shapes(self.layout.layer(1, 0)).insert(db.Box(0, 0, 3000, 2000))
            terms = {"L": "n%d" % i, "R": "n%d" % (i + 1)}
            self.sidecar["instances"][name] = {"kind": "res", "terminals": terms}
            inst = self.top.insert(db.CellInstArray(cell.cell_index(), db.Trans(1, False, i * 10000, 0)))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            self.insts[name] = inst

    def test_selection_stays_put_and_keeps_orientation(self):
        from klayout_tools.schematic import placement
        before = sum((i.bbox() for i in self.insts.values()), db.Box())
        rep = placement.place_again(self.layout, self.top, self.sidecar, self.table, list(self.insts))
        self.assertEqual(sorted(rep["moved"]), sorted(self.insts))
        self.assertFalse(rep["below"])
        boxes = {n: i.bbox() for n, i in importer.instances_by_name(self.top).items()}
        after = sum(boxes.values(), db.Box())
        self.assertEqual((after.left, after.top), (before.left, before.top))
        for inst in importer.instances_by_name(self.top).values():
            self.assertEqual(inst.trans.rot, 1)
        for a, b in combinations(boxes.values(), 2):
            self.assertTrue(_clear(a, b, 2000))

    def test_blocked_goes_below_and_room(self):
        from klayout_tools.schematic import placement
        blocker = self.layout.create_cell("blocker")
        blocker.shapes(self.layout.layer(1, 0)).insert(db.Box(0, 0, 1000, 1000))
        # right beside "a", inside where a re-placed group anchored at the selection would need room
        self.top.insert(db.CellInstArray(blocker.cell_index(), db.Trans(-1500, 2500)))
        rep = placement.place_again(self.layout, self.top, self.sidecar, self.table, ["a", "d"])
        self.assertTrue(rep["below"])
        self.assertLess(self.insts["a"].bbox().top, -1999)

        rooms._draw(self.layout, self.top, "r1", "blk", db.DBox(100, 100, 130, 120))
        rep = placement.place_again(self.layout, self.top, self.sidecar, self.table, ["b", "f"], room="r1")
        self.assertFalse(rep["overflow"])
        room = db.DBox(100, 100, 130, 120).to_itype(self.layout.dbu)
        for n in ("b", "f"):
            self.assertTrue(self.insts[n].bbox().inside(room), n)

    def test_errors(self):
        from klayout_tools.schematic import placement
        with self.assertRaisesRegex(ValueError, "Not linked"):
            placement.place_again(self.layout, self.top, self.sidecar, self.table, ["zz"])
        with self.assertRaisesRegex(ValueError, "symbol positions"):
            placement.place_again(self.layout, self.top, self.sidecar, self.table, ["a"], "schematic")


class TestXschemPositions(unittest.TestCase):
    def test_repo_hierarchical_schematics(self):
        hier = Path(REPO) / "designs" / "hier_inv" / "sky130A" / "top.sch"
        pos = xschem.schematic_positions(str(hier))
        self.assertIn("x1", pos)
        self.assertIn("x2", pos)
        self.assertIn("x1/XM1", pos)
        self.assertIn("x2/XM2", pos)
        self.assertLess(pos["x1"][0], pos["x2"][0])
        self.assertLess(pos["x1/XM1"][0], pos["x1/XM2"][0])
        self.assertLess(pos["x2/XM1"][0], pos["x2/XM2"][0])
        self.assertEqual(pos["x2/XM1"][0] - pos["x1/XM1"][0], 200.0)

        bg = Path(REPO) / "designs" / "bandgap" / "sky130A" / "bandgap.sch"
        bg_pos = xschem.schematic_positions(str(bg))
        self.assertIn("xbandgap_core/XMP1", bg_pos)
        self.assertIn("xota5t/XM1", bg_pos)
        self.assertIn("XCC", bg_pos)

    def test_transforms_multiline_and_rooms_integration(self):
        from klayout_tools.schematic import placement

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "leaf.sym").write_text(
                "v {xschem version=3.4.4 file_version=1.2}\n"
                "K {type=subcircuit\n"
                "template=\"name=x1\"\n"
                "}\n"
            )
            (root / "leaf.sch").write_text(
                "v {xschem version=3.4.4 file_version=1.2}\n"
                "K {multiline\nC {ignored.sym} 99 99 0 0 {name=BAD}\n}\n"
                "C {nfet.sym} 0 0 0 0 {name=M1\nW=1\nspiceprefix=X}\n"
                "C {pfet.sym} 100 0 0 0 {name=M2\nW=2\nspiceprefix=X}\n"
            )
            (root / "top.sch").write_text(
                "v {xschem version=3.4.4 file_version=1.2}\n"
                "C {leaf.sym} 0 0 0 0 {name=x1}\n"
                "C {leaf.sym} 300 0 0 1 {name=x2}\n"
                "C {leaf.sym} 0 200 1 0 {name=x3}\n"
                "C {cap.sym} 150 100 0 0 {name=C[1:0] spiceprefix=X}\n"
            )
            pos = xschem.schematic_positions(str(root / "top.sch"))
            self.assertNotIn("BAD", pos)
            self.assertEqual(pos["x1/XM1"], (0.0, 0.0, 0, 0))
            self.assertEqual(pos["x1/XM2"], (100.0, 0.0, 0, 0))
            # x2 is flipped horizontally at (300, 0): XM2 moves to x=200, left of XM1 at x=300.
            self.assertEqual(pos["x2/XM1"], (300.0, 0.0, 0, 1))
            self.assertEqual(pos["x2/XM2"], (200.0, 0.0, 0, 1))
            # x3 is rotated 90 deg CW at (0, 200): screen (100, 0) becomes (0, 300).
            self.assertEqual(pos["x3/XM1"], (0.0, 200.0, 1, 0))
            self.assertEqual(pos["x3/XM2"], (0.0, 300.0, 1, 0))
            self.assertEqual(pos["XC[1]"][:2], (150.0, 100.0))
            self.assertEqual(pos["XC[0]"][:2], (150.0, 100.0))
            # a name that already starts with the prefix gets it again, as xschem netlists it (contract messages.md)
            (root / "dup.sch").write_text(
                "v {xschem version=3.4.4 file_version=1.2}\n"
                "C {nfet.sym} 40 60 0 0 {name=XM9 spiceprefix=X}\n")
            dup = xschem.schematic_positions(str(root / "dup.sch"))
            self.assertEqual(dup["XXM9"], (40.0, 60.0, 0, 0))
            self.assertEqual(dup["XM9"], (40.0, 60.0, 0, 0))

            # Drive placement.schematic + rooms.create + rooms.placement end-to-end on synthetic cells.
            layout = db.Layout()
            layout.dbu = 0.001
            top = layout.create_cell("top")
            table = pdk.get("sky130A")
            names = ["x1/XM1", "x1/XM2", "x2/XM1", "x2/XM2", "x3/XM1", "x3/XM2", "XC[1]", "XC[0]"]
            cells = []
            sc_insts = {}
            for name in names:
                c = layout.create_cell(name)
                c.shapes(layout.layer(1, 0)).insert(db.Box(0, 0, 1200, 900))
                cells.append((name, c, {"kind": "mos"}))
                sc_insts[name] = {"model": "nfet", "library": "", "cell": name, "kind": "mos", "params": {},
                                  "terminals": {}}
            placed, _ = placement.schematic(layout, table, cells, pos, db.Box(), 2.0, room_margin=rooms.MARGIN)
            for name, c, _ in cells:
                inst = top.insert(db.DCellInstArray(c.cell_index(), placed[name]))
                inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            sc = {"hierarchy": {"x1": "leaf", "x2": "leaf", "x3": "leaf"}, "instances": sc_insts}
            made = rooms.create(layout, top, sc)
            self.assertEqual(sorted(made), ["x1", "x2", "x3"])
            self.assertEqual(rooms.placement(layout, top, sc), [])


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xschem"), "needs KLayout, Magic and xschem")
class TestImportPlacement(unittest.TestCase):
    def test_ota_on_both_pdks(self):
        import klayout_magic_pcells as kmp
        from klayout_tools import route

        for name in ("sky130A", "gf180mcuD"):
            with self.subTest(pdk=name), tempfile.TemporaryDirectory() as work:
                if not Path(xschem.xschemrc(name)).is_file():
                    self.skipTest(f"needs the {name} xschemrc")
                kmp.register(name)
                layout = db.Layout()
                layout.dbu = 0.001
                top = layout.create_cell("ota5t")
                shape = top.shapes(layout.layer(1, 0)).insert(db.Box(1001, 1001, 8001, 5001))
                before = shape.box
                session = Session()
                source = Path(REPO) / "designs" / "ota5t" / name / "ota5t.sch"
                path = str(Path(work) / "placed.gds")
                report = session.import_netlist(layout, top, source, path, pdk=name, placement="schematic")
                self.assertEqual(report.get("placement_parked", []), [])
                self.assertEqual(report["unmapped"], [])
                instances = importer.instances_by_name(top)
                boxes = [instances[n].dbbox() for n in sorted(instances)]
                self.assertEqual(len(boxes), 5)
                self.assertLess(max(b.top for b in boxes), before.bottom * layout.dbu - 1.999)
                self.assertLess(max(b.center().y for b in boxes) - min(b.center().y for b in boxes), 0.0051)
                for a, b in zip(boxes, boxes[1:]):
                    self.assertGreaterEqual(b.left - a.right, 1.999)
                self.assertEqual(shape.box, before)

                data = session.link(layout, path, top)["sidecar"]
                routes, failures = route.route_opens(layout, top, data, pdk.get(name))
                result = session.check(layout, top, path)
                self.assertTrue(routes)
                self.assertFalse(failures)
                self.assertTrue(result.clean, result.summary())

                first = min(instances)
                instances[first].dtrans = db.DTrans(42, 36)
                report = session.import_netlist(layout, top, source, path, pdk=name, placement="schematic")
                self.assertEqual(report["added"], [])
                self.assertEqual(importer.instances_by_name(top)[first].dtrans, db.DTrans(42, 36))

    def test_connectivity_routes_and_place_again(self):
        """Connectivity placement of the 5T OTA (from its netlist on gf180mcuD, so no symbol positions) routes
        clean on both PDKs; Place again of a room keeps the hierarchical inverter's rooms apart."""
        import klayout_magic_pcells as kmp
        from klayout_tools import route

        for name, source in (("sky130A", "ota5t.sch"), ("gf180mcuD", "ota5t.spice")):
            with self.subTest(pdk=name), tempfile.TemporaryDirectory() as work:
                kmp.register(name)
                layout = db.Layout()
                layout.dbu = 0.001
                top = layout.create_cell("ota5t")
                session = Session()
                path = str(Path(work) / "placed.gds")
                src = Path(REPO) / "designs" / "ota5t" / name / source
                report = session.import_netlist(layout, top, src, path, pdk=name, placement="connectivity")
                self.assertEqual(len(report["added"]), 5)
                insts = importer.instances_by_name(top)
                boxes = [i.bbox() for i in insts.values()]
                for a, b in combinations(boxes, 2):
                    self.assertTrue(_clear(a, b, 1999))
                # no constraint file: the detected differential pair (and mirror) each sit side by side in a row
                groups = importer.match_groups(str(src), None, session.circuit(layout, top, path))
                self.assertGreaterEqual(len(groups), 2)
                for group in groups:
                    row = sorted((insts[d].bbox() for d in group), key=lambda b: b.left)
                    self.assertEqual(len({b.top for b in row}), 1, group)
                    for a, b in zip(row, row[1:]):
                        self.assertLess(b.left - a.right, 2500, group)
                data = session.link(layout, path, top)["sidecar"]
                routes, failures = route.route_opens(layout, top, data, pdk.get(name))
                self.assertTrue(routes)
                self.assertFalse(failures)
                self.assertTrue(session.check(layout, top, path).clean)

        kmp.register("sky130A")
        with tempfile.TemporaryDirectory() as work:
            layout = db.Layout()
            layout.dbu = 0.001
            top = layout.create_cell("top")
            session = Session()
            path = str(Path(work) / "hier.gds")
            source = Path(REPO) / "designs" / "hier_inv" / "sky130A" / "top.sch"
            session.import_netlist(layout, top, source, path, pdk="sky130A", placement="connectivity")
            sc = session.link(layout, path, top)["sidecar"]
            self.assertEqual(rooms.placement(layout, top, sc), [])
            room = rooms.read(layout, top)["x1"]["box"]
            for mode in ("connectivity", "schematic", "park"):
                rep = session.place_again(layout, top, room="x1", mode=mode, path=path)
                self.assertEqual(sorted(rep["moved"]), sorted(rooms.members(sc, "x1")))
                placed = sum((importer.instances_by_name(top)[n].dbbox() for n in rep["moved"]), db.DBox())
                # at the room's top left corner, inside its margin
                self.assertAlmostEqual(placed.left, room.left + rooms.MARGIN, delta=0.006)
                self.assertAlmostEqual(placed.top, room.top - rooms.MARGIN, delta=0.006)
                # parking stacks the pMOS over the nMOS: taller than the room the side-by-side import made
                self.assertEqual(rep["overflow"], mode == "park", mode)
                if mode != "park":
                    self.assertEqual(rooms.placement(layout, top, sc), [], mode)
            # the park overflowed x1: fitting it puts its devices back inside, the margin round them
            self.assertTrue(rooms.placement(layout, top, sc))
            fitted = rooms.fit(layout, top, sc, ["x1"])
            self.assertEqual(fitted["fitted"], ["x1"])
            self.assertEqual([p for p in rooms.placement(layout, top, sc) if "outside its room" in p[1]], [])
            box = rooms.read(layout, top)["x1"]["box"]
            devices = sum((importer.instances_by_name(top)[n].dbbox() for n in rooms.members(sc, "x1")), db.DBox())
            self.assertAlmostEqual(box.top, devices.top + rooms.MARGIN, delta=0.006)
            self.assertAlmostEqual(box.left, devices.left + -rooms.MARGIN, delta=0.006)
            with self.assertRaises(ValueError):
                rooms.fit(layout, top, sc, ["x9"])

    def test_hierarchical_and_unsupported_sources(self):
        import klayout_magic_pcells as kmp

        with tempfile.TemporaryDirectory() as work:
            layout = db.Layout()
            cell = layout.create_cell("test")
            source = Path(REPO) / "designs" / "hier_inv" / "sky130A" / "top.sch"
            with self.assertRaisesRegex(ValueError, "requires the top sheet"):
                importer.import_file(layout, cell, source.with_suffix(".spice"), "sky130A", placement="schematic")
            self.assertEqual(layout.cells(), 1)
            self.assertEqual(cell.child_instances(), 0)

            kmp.register("sky130A")
            layout.dbu = 0.001
            report, sc = importer.import_file(layout, cell, source, "sky130A", work=work, placement="schematic")
            self.assertEqual(report.get("placement_parked", []), [])
            self.assertEqual(sorted(report["rooms"]), ["x1", "x2"])
            self.assertEqual(rooms.placement(layout, cell, sc), [])
