"""Headless tests: klayout -b -r tests/verify/run.py  (or python3 tests/verify/run.py
with the klayout module installed). Needs the sky130A deck for tier 1."""

import glob
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "python"))
sys.path.insert(0, HERE)

import klayout.db as db  # noqa: E402

from klayout_tools.verify import dirty, engine, pdk  # noqa: E402

HAVE_DECK = pdk.deck("sky130A") is not None
M1 = (68, 20)


def layout_with_violations():
    """met1: a 0.10 um gap at x 0..1 (inside the window) and another at
    x 50 (outside); a 2 um-wide wire that the clip cuts through."""
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("TOP")
    m1 = ly.layer(*M1)
    s = top.shapes(m1)
    s.insert(db.DBox(0, 0, 1, 1))
    s.insert(db.DBox(1.1, 0, 2, 1))           # 0.10 um from the first: m1 space
    s.insert(db.DBox(50, 0, 51, 1))
    s.insert(db.DBox(51.1, 0, 52, 1))
    s.insert(db.DBox(-20, 5, 20, 7))          # long wire crossing the clip box
    return ly, top


class TestTier0(unittest.TestCase):
    def test_window_and_clip_edges(self):
        ly, top = layout_with_violations()
        res = engine.check_area(ly, top, db.DBox(-2, -2, 4, 8), "sky130A", tiers=(0,))
        rules = [r for r, _ in res[0]]
        self.assertEqual(rules, ["met1 space < 0.14"])          # not the far one, no clip artefact
        b = res[0][0][1].bbox()
        self.assertTrue(b.inside(db.DBox(0.9, -0.1, 1.2, 1.1)))

    def corner_to_corner(self, pdk_name, layer, distance, neck=False):
        """The tier-0 rules on two squares whose nearest corners are ``distance`` um apart in x and in y, or with
        ``neck`` overlap by that much."""
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("TOP")
        shapes, d = top.shapes(ly.layer(*layer)), -distance if neck else distance
        shapes.insert(db.DBox(0, 0, 2, 2))
        shapes.insert(db.DBox(2 + d, 2 + d, 4 + d, 4 + d))
        res = engine.check_area(ly, top, db.DBox(-1, -1, 5, 5), pdk_name, tiers=(0,))
        return [r for r, _ in res[0]]

    def test_corner_to_corner(self):
        """A diagonal gap, and the neck where two squares overlap at a corner, just under and just over the rule."""
        for pdk_name, layer, name, rule, under, over in (("sky130A", M1, "met1", 0.14, 0.095, 0.1),
                                                         ("gf180mcuD", (34, 0), "Metal1", 0.23, 0.16, 0.165)):
            self.assertLess(under * 2 ** 0.5, rule)
            self.assertGreater(over * 2 ** 0.5, rule)
            for neck, kind in ((False, "space"), (True, "width")):
                with self.subTest(pdk=pdk_name, kind=kind):
                    self.assertEqual(set(self.corner_to_corner(pdk_name, layer, under, neck)),
                                     {"%s %s < %g" % (name, kind, rule)})
                    self.assertEqual(self.corner_to_corner(pdk_name, layer, over, neck), [])

    def test_reference_designs_have_no_markers(self):
        from klayout_tools.verify import tier0
        designs = os.path.join(os.path.dirname(os.path.dirname(HERE)), "designs")
        checked = 0
        for path in sorted(glob.glob(os.path.join(designs, "*", "*", "*.gds"))):
            pdk_name = os.path.basename(os.path.dirname(path))
            if pdk_name not in pdk.TIER0:
                continue
            with self.subTest(os.path.basename(path), pdk=pdk_name):
                ly = db.Layout()
                ly.read(path)
                self.assertEqual([r for top in ly.top_cells() for r, _ in tier0.check(ly, top, pdk_name)], [])
                checked += 1
        self.assertGreater(checked, 10)

    def test_clean_area(self):
        ly, top = layout_with_violations()
        res = engine.check_area(ly, top, db.DBox(10, -2, 20, 8), "sky130A", tiers=(0,))
        self.assertEqual(res[0], [])


@unittest.skipUnless(HAVE_DECK, "no sky130A KLayout deck")
class TestTier1(unittest.TestCase):
    def test_deck_on_clip(self):
        ly, top = layout_with_violations()
        res = engine.check_area(ly, top, db.DBox(-2, -2, 4, 8), "sky130A")
        rules = sorted(set(r for r, _ in res[1]))
        self.assertIn("m1.2", [r.split()[0].split(":")[0] for r in rules])
        far = [s for _, s in res[1] if s.bbox().left > 40]
        self.assertEqual(far, [])


@unittest.skipUnless(pdk.deck("gf180mcuD") is not None, "no gf180mcuD KLayout deck")
class TestGf180(unittest.TestCase):
    def test_metal1_gap(self):
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("TOP")
        m1 = ly.layer(34, 0)
        top.shapes(m1).insert(db.DBox(0, 0, 1, 1))
        top.shapes(m1).insert(db.DBox(1.1, 0, 2, 1))
        res = engine.check_area(ly, top, db.DBox(-2, -2, 4, 3), "gf180mcuD")
        self.assertEqual([r for r, _ in res[0]], ["Metal1 space < 0.23"])
        self.assertIn("M1.2a", [r.split()[0] for r, _ in res[1]])


class TestDirty(unittest.TestCase):
    def test_changed_area(self):
        ly, top = layout_with_violations()
        view = db.DBox(-30, -10, 60, 10)
        a = dirty.snapshot(ly, top, view)
        self.assertIsNone(dirty.changed(a, dirty.snapshot(ly, top, view), ly.dbu))
        top.shapes(ly.layer(*M1)).insert(db.DBox(30, 0, 31, 2))
        box = dirty.changed(a, dirty.snapshot(ly, top, view), ly.dbu)
        self.assertEqual(box, db.DBox(30, 0, 31, 2))

    def test_fingerprint(self):
        ly, top = layout_with_violations()
        child = ly.create_cell("CHILD")
        child.shapes(ly.layer(*M1)).insert(db.DBox(0, 0, 1, 1))
        inst = top.insert(db.DCellInstArray(child.cell_index(), db.DTrans(10, 10)))
        steps = []
        before = dirty.fingerprint(ly, top)
        self.assertEqual(before, dirty.fingerprint(ly, top))
        # a shape moved inside the top: same count, same bounds of the layer
        moved = next(top.shapes(ly.layer(*M1)).each())
        moved.dbox = moved.dbox.moved(0.0, 0.05)
        steps.append(dirty.fingerprint(ly, top))
        top.shapes(ly.layer(*M1)).insert(db.DText("VDD", db.DTrans(0.5, 0.5)))
        steps.append(dirty.fingerprint(ly, top))
        inst.transform(db.DTrans(1, 0))
        steps.append(dirty.fingerprint(ly, top))
        child.shapes(ly.layer(*M1)).insert(db.DBox(2, 0, 3, 1))
        steps.append(dirty.fingerprint(ly, top))
        for i, fp in enumerate(steps):
            self.assertNotEqual(fp, ([before] + steps)[i], "step %d not seen" % i)

    def test_fingerprint_big_child_summarised(self):
        ly, top = layout_with_violations()
        child = ly.create_cell("BIG")
        for i in range(dirty.FULL_HASH_CHILD + 1):
            child.shapes(ly.layer(*M1)).insert(db.DBox(i, 0, i + 0.5, 1))
        top.insert(db.DCellInstArray(child.cell_index(), db.DTrans(0, 20)))
        before = dirty.fingerprint(ly, top)
        child.shapes(ly.layer(*M1)).insert(db.DBox(1000, 0, 1001, 1))
        self.assertNotEqual(before, dirty.fingerprint(ly, top))

    def test_move_preserves_space_between_affected_areas(self):
        from klayout_tools.verify import results
        left = db.Region(db.Box(-8000, 0, -7000, 1000))
        right = db.Region(db.Box(8000, 0, 9000, 1000))
        scope = dirty.affected(dirty.difference({M1: left}, {M1: right}), 2, 0.001)
        self.assertTrue(results.in_scope(db.DBox(-6, 0, -6, 1), scope, 0.001))
        self.assertTrue(results.in_scope(db.DBox(8, 0, 9, 1), scope, 0.001))
        self.assertFalse(results.in_scope(db.DBox(0, 0, 0.2, 0.2), scope, 0.001))


class TestReport(unittest.TestCase):
    def test_rdb(self):
        import klayout.rdb as rdb
        from klayout_tools.verify import results
        ly, top = layout_with_violations()
        res = engine.check_area(ly, top, db.DBox(-2, -2, 4, 8), "sky130A", tiers=(0,))
        r = results.to_rdb(rdb.ReportDatabase("live"), "TOP", res)
        self.assertEqual([c.name() for c in r.each_category()], ["T0 met1 space < 0.14"])
        self.assertEqual(r.num_items(), 1)
        item = next(r.each_item())                              # the measured value is in the entry, not the category
        self.assertEqual([v.string() for v in item.each_value() if v.is_string()], ["met1 space 0.10 (min 0.14)"])

    def test_deck_entries_stay_as_they_are(self):
        import klayout.rdb as rdb
        from klayout_tools.verify import results
        marker = db.DEdgePair(db.DEdge(0, 0, 0, 1), db.DEdge(0.1, 1, 0.1, 0))
        for tier, name in ((1, "T1 m1.2"), (results.RUST_TIER, "RustDRC m1.2")):
            r = results.to_rdb(rdb.ReportDatabase("live"), "TOP", {tier: [("m1.2", marker)]})
            self.assertEqual([c.name() for c in r.each_category()], [name])
            self.assertFalse([v for v in next(r.each_item()).each_value() if v.is_string()])

    def test_measured(self):
        """The distance the check measured: straight across, corner to corner, and never the minimum itself."""
        from klayout_tools.verify import results

        def pair(*c):
            return db.DEdgePair(db.DEdge(*c[:4]), db.DEdge(*c[4:]))

        side, corner = pair(0, 0, 0, 1, 0.1, 1, 0.1, 0), pair(1, 0.949, 1, 1, 1.07, 1.121, 1.07, 1.07)
        offset = pair(0, 0, 0, 1, 0.1, 3, 0.1, 0.9)             # facing each other over 0.1 um only
        point = pair(1, 1, 1, 1, 1.12, 1.12, 1.12, 1.12)        # what the check leaves just under the rule: two points
        for rule, shape, text in (
                ("met1 space < 0.14", side, "met1 space 0.10 (min 0.14)"),
                ("met1 space < 0.14", corner, "met1 space 0.099 (min 0.14)"),
                ("Metal1 width < 0.23", offset, "Metal1 width 0.10 (min 0.23)"),
                ("li space < 0.17", point, "li space 0.169 (min 0.17)"),            # 0.1697, not "0.17 (min 0.17)"
                ("met5 width < 1.6", side, "met5 width 0.10 (min 1.60)"),
                ("PCell failed: no PCell x", db.DBox(0, 0, 1, 1), "PCell failed: no PCell x"),
                ("PCell failed: a < b", db.DBox(0, 0, 1, 1), "PCell failed: a < b"),
                ("PCell failed: a < 2", db.DBox(0, 0, 1, 1), "PCell failed: a < 2")):
            self.assertEqual(results.describe(rule, shape), text)


    def test_short(self):
        """A deck marker's label: the rule's name, and how far its two edges are apart."""
        from klayout_tools.verify import results

        def across(x):
            return db.DEdgePair(db.DEdge(0, 0, 0, 1), db.DEdge(x, 1, x, 0))

        for shape, text in ((across(0.1), "m1.2 0.10"), (across(0.1697), "m1.2 0.169"), (across(0), "m1.2"),
                            (db.DBox(0, 0, 1, 1), "m1.2")):
            self.assertEqual(results.short("m1.2 : min. m1 spacing : 0.14um", shape), text)


class TestMarks(unittest.TestCase):
    """What live DRC draws of a violation (verify.marks)."""

    RULE = "met1 space < 0.14"
    SIDE = db.DEdgePair(db.DEdge(0, 0, 0, 1), db.DEdge(0.1, 1.5, 0.1, 0.5))

    def test_edges(self):
        from klayout_tools.verify import marks
        box = db.DBox(0, 0, 1, 1)
        self.assertEqual(marks.edges(self.SIDE), [self.SIDE.first, self.SIDE.second])
        self.assertEqual(marks.edges(box), [box])

    def test_target_is_the_smallest_legal_place(self):
        from klayout_tools.verify import marks
        self.assertEqual(marks.target(self.RULE, self.SIDE), db.DEdge(0.14, 1.5, 0.14, 0.5))
        turned = db.DEdgePair(db.DEdge(0, 0, 1, 1), db.DEdge(1.1, 1, 0.1, 0))       # 45 degrees: 0.0707 apart
        moved = marks.target(self.RULE, turned)
        self.assertAlmostEqual(moved.distance_abs(turned.first.p1), 0.14, places=6)
        self.assertAlmostEqual(moved.distance_abs(turned.second.p1), 0.14 - 0.1 / 2 ** 0.5, places=6)

    def test_target_is_beside_the_edited_edge(self):
        from klayout_tools.verify import marks
        left, right = db.Region(db.Box(-1000, 0, 0, 1000)), db.Region(db.Box(100, 500, 1000, 1500))
        self.assertEqual(marks.target(self.RULE, self.SIDE, left), db.DEdge(-0.04, 0, -0.04, 1))
        for edit in (right, left + right, db.Region()):
            self.assertEqual(marks.target(self.RULE, self.SIDE, edit), db.DEdge(0.14, 1.5, 0.14, 0.5))

    def test_no_target(self):
        from klayout_tools.verify import marks

        def pair(*c):
            return db.DEdgePair(db.DEdge(*c[:4]), db.DEdge(*c[4:]))

        for rule, shape in ((self.RULE, pair(0, 0, 0, 1, 0.1, 1.05, 0.1, 1.01)),            # corner to corner
                            (self.RULE, pair(0, 0, 0, 1, 0.05, 1, 0.5, 1)),                 # not parallel
                            (self.RULE, pair(1, 1, 1, 1, 1.1, 1.1, 1.1, 1.1)),              # two points
                            (self.RULE, db.DBox(0, 0, 1, 1)), ("m1.2", self.SIDE)):         # a box, a deck rule
            self.assertIsNone(marks.target(rule, shape), (rule, shape))

    def test_checked_violations_are_legal_at_the_target(self):
        """On both PDKs, for spaces and widths: with the edge at the target, the quick check finds nothing."""
        from klayout_tools.verify import marks, tier0
        for name, layer in (("sky130A", M1), ("gf180mcuD", (34, 0))):
            for gap, wide in ((0.1, 1.0), (1.0, 0.1)):                  # too close, too narrow
                with self.subTest(name, gap=gap):
                    ly = db.Layout()
                    ly.dbu = 0.001
                    top = ly.create_cell("TOP")
                    shapes = top.shapes(ly.layer(*layer))
                    shapes.insert(db.DBox(0, 0, 2, 2))
                    last = shapes.insert(db.DBox(2 + gap, 0, 2 + gap + wide, 2))
                    (rule, shape), = tier0.check(ly, top, name)
                    edge = marks.target(rule, shape, db.Region(last.bbox()))
                    self.assertIsNotNone(edge)
                    box = last.dbox
                    if gap < wide:
                        last.dbox = db.DBox(edge.x1, 0, box.right, 2)
                    else:
                        last.dbox = box + edge.p1 + edge.p2
                    self.assertEqual(tier0.check(ly, top, name), [])

    def test_brought(self):
        from klayout_tools.verify import marks
        self.assertFalse(marks.brought(self.SIDE, None, 0.001))
        self.assertFalse(marks.brought(self.SIDE, db.Region(), 0.001))
        self.assertTrue(marks.brought(self.SIDE, db.Region(db.Box(100, 0, 1000, 1500)), 0.001))
        self.assertFalse(marks.brought(self.SIDE, db.Region(db.Box(300, 0, 1000, 1500)), 0.001))

    def test_brought_of(self):
        """The same answer for many markers at once, points and overlapping ones too."""
        from klayout_tools.verify import marks
        point = db.DEdgePair(db.DEdge(3, 3, 3, 3), db.DEdge(3, 3, 3, 3))
        found = [(self.RULE, self.SIDE.transformed(db.DTrans(k * 0.25, 0))) for k in range(20)] + [(self.RULE, point)]
        found += [found[3], ("m1.2", db.DBox(0, 0, 9, 9))]
        for edit in (db.Region(db.Box(400, 0, 900, 700)), db.Region(db.Box(3000, 3000, 3100, 3100)),
                     db.Region([db.Box(0, 0, 10, 10), db.Box(4000, 0, 4010, 900)]), db.Region(), None):
            self.assertEqual(marks.brought_of(found, edit, 0.001),
                             [m for m in found if marks.brought(m[1], edit, 0.001)])


class TestPcellFailures(unittest.TestCase):
    def test_tier0_marks_failed_pcells(self):
        """A failed PCell (its error text on 255/0) is a tier-0 marker over the cell, in the checked window only."""
        ly, top = layout_with_violations()
        bad = ly.create_cell("BAD")
        bad.shapes(ly.layer(255, 0)).insert(db.DBox(0, 0, 1, 1))
        bad.shapes(ly.layer(255, 0)).insert(db.DText("CC_ERROR: no PCell x", db.DTrans()))
        top.insert(db.DCellInstArray(bad.cell_index(), db.DTrans(10.0, 0.0)))
        res = engine.check_area(ly, top, db.DBox(8, -2, 14, 8), "sky130A", tiers=(0,))
        failed = [(r, s) for r, s in res[0] if r.startswith("PCell failed")]
        self.assertEqual([r for r, _ in failed], ["PCell failed: CC_ERROR: no PCell x"])
        self.assertTrue(failed[0][1].contains(db.DPoint(10.5, 0.5)))
        res = engine.check_area(ly, top, db.DBox(-2, -2, 4, 8), "sky130A", tiers=(0,))
        self.assertFalse([r for r, _ in res[0] if r.startswith("PCell failed")])


class TestTapeout(unittest.TestCase):
    """live_verify.tapeout: the GDS that leaves the project (overlays B1)."""

    def layout(self):
        ly = db.Layout()
        ly.dbu = 0.001
        top, block, other = ly.create_cell("TOP"), ly.create_cell("BLOCK"), ly.create_cell("OTHER")
        top.shapes(ly.layer(*M1)).insert(db.DBox(0, 0, 1, 1))
        top.shapes(ly.layer(255, 20)).insert(db.DBox(-5, -5, 5, 5))           # a room
        top.shapes(ly.layer(255, 20)).insert(db.DText("x1 (inv)", db.DTrans()))
        block.shapes(ly.layer(255, 21)).insert(db.DBox(0, 0, 0.2, 0.2))       # a pin plan
        label = ly.layer(81, 79)
        block.shapes(label).insert(db.DText("A", db.DTrans()))                # a CC_ARRAY label from before A3
        block.shapes(label).insert(db.DBox(0, 0, 3, 3))                       # areaid.analog drawn on purpose
        top.insert(db.DCellInstArray(block.cell_index(), db.DTrans()))
        other.shapes(ly.layer(*M1)).insert(db.DBox(0, 0, 1, 1))
        return ly, top

    def test_writes_without_overlays(self):
        from klayout_tools.verify import tapeout
        ly, top = self.layout()
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "t.gds")
            report = tapeout.write(ly, top, path, "sky130A")
            self.assertEqual(report.removed, {"Rooms": 2, "RTL pin plans": 1, "CC_ARRAY labels (81/79 text)": 1})
            out = db.Layout()
            out.read(path)
        layers = {(i.layer, i.datatype) for i in (out.get_info(li) for li in out.layer_indexes())}
        self.assertFalse(any(layer == 255 for layer, _ in layers), layers)
        self.assertEqual(sorted(c.name for c in out.each_cell()), ["BLOCK", "TOP"])     # not OTHER
        block = out.cell("BLOCK")
        kept = list(block.shapes(out.find_layer(81, 79)).each())
        self.assertEqual([s.is_box() for s in kept], [True])                            # the polygon stays
        self.assertEqual(ly.cell("TOP").shapes(ly.find_layer(255, 20)).size(), 2)     # the open layout keeps them

    def test_other_pdks_keep_81_79_text(self):
        from klayout_tools.verify import tapeout
        ly, top = self.layout()
        with tempfile.TemporaryDirectory() as work:
            report = tapeout.write(ly, top, os.path.join(work, "t.gds"), "gf180mcuD")
        self.assertNotIn("CC_ARRAY labels (81/79 text)", report.removed)

    def test_refuses_failed_pcells(self):
        from klayout_tools.verify import tapeout
        ly, top = self.layout()
        ly.cell("BLOCK").shapes(ly.layer(255, 0)).insert(db.DText("CC_ERROR: no PCell x", db.DTrans()))
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "t.gds")
            with self.assertRaises(tapeout.FailedPCells) as got:
                tapeout.write(ly, top, path, "sky130A")
            self.assertFalse(os.path.exists(path))
        self.assertEqual(got.exception.errors, [("BLOCK", "BLOCK", "CC_ERROR: no PCell x")])
        self.assertIn("BLOCK (BLOCK): CC_ERROR: no PCell x", str(got.exception))


if __name__ == "__main__" or "pya" in sys.modules:
    prog = unittest.main(argv=["run.py"], exit=False, verbosity=2)
    ok = prog.result.wasSuccessful()
    if "pya" in sys.modules:
        import pya  # noqa: F401
        os._exit(0 if ok else 1)
    sys.exit(0 if ok else 1)
