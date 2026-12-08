"""Fill (roadmap PLT-6, ``verify.fill.generate`` and ``merge``) on a 750 x 120 um block of stripes. On sky130A
with Magic's wafflefill: the block spans two 700 um tiles, so the tile edge is crossed. On gf180mcuD with the
PDK's KLayout fill script.

    python3 -m unittest tests.designs.test_fill
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import needs_klayout, needs_magic

KEEPOUT = (300.0, 30.0, 360.0, 90.0)
DRAWN = (500.0, 30.0, 560.0, 90.0)          # a keepout drawn on the fill-keepout overlay (gf180mcuD block)
FILL = {"met1": (36, 28), "met3": (34, 28), "li": (56, 28)}


def _block(path):
    import klayout.db as db
    from klayout_tools import pdk as P
    T = P.get("sky130A")
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("blk")
    for name in ("met1", "met2", "li", "poly"):
        for x in range(20, 740, 120):
            top.shapes(ly.layer(*T.layer(name))).insert(db.DBox(x, 10, x + 25, 110))
    top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, 750, 120))
    ly.write(path)
    return ly, top, T


@needs_klayout
class TestOwns(unittest.TestCase):
    def test_each_centre_in_one_tile(self):
        import klayout.db as db
        from klayout_tools.verify.fill import _owns
        a, b = db.Box(0, 0, 10, 10), db.Box(10, 0, 20, 10)
        for c in (db.Point(10, 5), db.Point(0, 0), db.Point(9, 9)):
            self.assertEqual(_owns(a, c) + _owns(b, c), 1, str(c))


@needs_magic
class TestFill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        from klayout_tools.verify import fill
        cls.work = tempfile.mkdtemp(prefix="kt_fill_")
        cls.gds = os.path.join(cls.work, "blk.gds")
        cls.ly, cls.top, cls.T = _block(cls.gds)
        cls.fill = fill.generate(cls.gds, "blk", os.path.join(cls.work, "run"), out=os.path.join(cls.work, "f.gds"),
                                 keepouts=[db.DBox(*KEEPOUT)])
        cls.merged = fill.merge(cls.gds, "blk", cls.fill.path, os.path.join(cls.work, "filled.gds"))
        cls.fl = db.Layout()
        cls.fl.read(cls.fill.path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def region(self, name):
        import klayout.db as db
        li = self.fl.find_layer(*FILL[name])
        return db.Region(self.fl.top_cell().shapes(li)) if li is not None else db.Region()

    def test_one_cell_of_fill_layers(self):
        self.assertEqual([c.name for c in self.fl.each_cell()], ["blk_FILL"])
        self.assertTrue(set(self.fill.shapes) <= {(23, 28), (28, 28), (56, 28), (36, 28), (41, 28), (34, 28),
                                                  (51, 28), (59, 28)}, self.fill.shapes)
        for name in FILL:
            self.assertGreater(self.region(name).count(), 0, name)

    def test_clear_of_the_design_and_the_keepout(self):
        import klayout.db as db
        keep = db.Region(db.DBox(*KEEPOUT).to_itype(0.001))
        self.assertGreater(self.fill.dropped, 0)
        for name in FILL:
            fill = self.region(name)
            self.assertTrue(fill.interacting(keep).is_empty(), name)
            if name != "met3":
                design = db.Region(self.top.shapes(self.ly.layer(*self.T.layer(name))))
                self.assertTrue((fill & design).is_empty(), name)

    def test_tile_edge(self):
        # each shape once (the tiles overlap by their margin), and fill on both sides of x = 700 um
        import klayout.db as db
        for name in FILL:
            fill = self.region(name)
            self.assertEqual(len({str(q) for q in fill.each()}), fill.count(), name)
            self.assertTrue((fill & db.Region(db.Box(690000, 0, 700000, 120000))).count() > 0, name)
            self.assertTrue((fill & db.Region(db.Box(700000, 0, 710000, 120000))).count() > 0, name)

    def test_density_within_the_maximum(self):
        from klayout_tools.verify import fill
        before = fill.density(self.gds, "blk")
        after = fill.density(self.merged, "blk")
        for name in ("LI1", "MET1", "MET2", "MET3"):
            self.assertGreater(after.global_pct[name], before.global_pct[name], name)
            self.assertLessEqual(after.global_pct[name], 60.0, name)

    def test_merged_places_the_fill(self):
        import klayout.db as db
        ly = db.Layout()
        ly.read(self.merged)
        top = ly.cell("blk")
        self.assertEqual([ly.cell(i.cell_index).name for i in top.each_inst()], ["blk_FILL"])

    def test_magic_drc_clean(self):
        # Magic, not the KLayout deck: sky130A_mr.drc reads the drawing datatypes only, so fill (xx/28) passes it
        # unchecked; Magic's tech has the fill types (m1fill, ...) and their rules
        from klayout_tools.verify import signoff
        work = os.path.join(self.work, "drc")
        os.makedirs(work, exist_ok=True)
        res = signoff.magic_drc(self.merged, "blk", work)
        self.assertEqual(res, {}, res)


@needs_magic
class TestFillCli(unittest.TestCase):
    """``python3 -m klayout_tools.verify.fill x.gds --fill f.gds --merge m.gds`` with relative paths and no
    ``--top``: the CLI path, where ``generate`` reads the top cell's name itself and works in a temporary folder."""

    def test_fill_and_merge(self):
        import klayout.db as db
        from klayout_tools import pdk as P
        T = P.get("sky130A")
        work = tempfile.mkdtemp(prefix="kt_fillcli_")
        self.addCleanup(shutil.rmtree, work, True)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("small")
        top.shapes(ly.layer(*T.layer("met1"))).insert(db.DBox(10, 10, 20, 90))
        top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, 100, 100))
        ly.write(os.path.join(work, "small.gds"))
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(
            [os.path.join(root, "python"), os.environ.get("PYTHONPATH", "")]))
        p = subprocess.run(["python3", "-m", "klayout_tools.verify.fill", "small.gds", "--fill", "f.gds",
                            "--merge", "m.gds"], cwd=work, env=env, capture_output=True, text=True, timeout=600)
        self.assertNotIn("Traceback", p.stderr, p.stderr)
        self.assertIn(p.returncode, (0, 1), p.stdout + p.stderr)      # 1: a block under one window may fail density
        self.assertIn("cell small_FILL", p.stdout)
        merged = db.Layout()
        merged.read(os.path.join(work, "m.gds"))
        self.assertEqual([merged.cell(i.cell_index).name for i in merged.cell("small").each_inst()], ["small_FILL"])
        self.assertFalse(db.Region(merged.cell("small_FILL").begin_shapes_rec(merged.layer(36, 28))).is_empty())


GF180 = os.path.isdir(os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "gf180mcuD", "libs.tech", "klayout"))


@needs_klayout
@unittest.skipUnless(GF180 and shutil.which("klayout"), "needs gf180mcuD and the klayout binary")
class TestFillGf180(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        from klayout_tools.verify import fill
        cls.work = tempfile.mkdtemp(prefix="kt_fill_gf_")
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("blk")
        for ld in ((34, 0), (36, 0), (30, 0)):
            for x in range(20, 740, 120):
                top.shapes(ly.layer(*ld)).insert(db.DBox(x, 10, x + 25, 110))
        from klayout_tools.core import overlays
        top.shapes(ly.layer(*overlays.FILL_KEEPOUT)).insert(db.DBox(*DRAWN))     # drawn by hand in the layout
        cls.gds = os.path.join(cls.work, "blk.gds")
        ly.write(cls.gds)
        cls.fill = fill.generate(cls.gds, "blk", os.path.join(cls.work, "run"), "gf180mcuD",
                                 out=os.path.join(cls.work, "f.gds"), keepouts=[db.DBox(*KEEPOUT)])
        cls.merged = fill.merge(cls.gds, "blk", cls.fill.path, os.path.join(cls.work, "filled.gds"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_fill_around_a_marked_keepout(self):
        import klayout.db as db
        fl = db.Layout()
        fl.read(self.fill.path)
        c = fl.top_cell()
        keep = db.Region(db.DBox(*KEEPOUT).to_itype(0.001))
        drawn = db.Region(db.DBox(*DRAWN).to_itype(0.001))
        for ld in ((34, 4), (36, 4), (22, 4)):
            r = db.Region(c.shapes(fl.layer(*ld)))
            self.assertGreater(r.count(), 0, ld)
            self.assertTrue(r.interacting(keep).is_empty(), ld)
            self.assertTrue(r.interacting(drawn).is_empty(), ld)
        ndmy = db.Region(c.shapes(fl.layer(111, 5)))           # both marked for DCF.1a
        self.assertTrue((keep + drawn - ndmy).is_empty())

    def test_tapeout_copy_drops_the_drawn_keepout(self):
        import klayout.db as db
        from klayout_tools.core import overlays
        from klayout_tools.verify import tapeout
        ly = db.Layout()
        ly.read(self.gds)
        out = os.path.join(self.work, "tapeout.gds")
        report = tapeout.write(ly, ly.cell("blk"), out, "gf180mcuD")
        self.assertEqual(report.removed, {"Fill keepouts": 1})
        check = db.Layout()
        check.read(out)
        self.assertIsNone(check.find_layer(*overlays.FILL_KEEPOUT))

    def test_density_up(self):
        from klayout_tools.verify import fill
        before = fill.density(self.gds, "blk", "gf180mcuD").global_pct
        after = fill.density(self.merged, "blk", "gf180mcuD").global_pct
        self.assertGreater(after["METAL1"], 30.0)
        self.assertGreater(after["COMP"], before["COMP"])

    def test_drc_no_worse_than_the_pdk_fill(self):
        # the PDK's own script on the same block (no keepout) leaves some DCF.1a gaps on a block this thin; the
        # merged fill, with its keepout marked, must not add any rule or count beyond that
        from klayout_tools.verify import signoff
        from klayout_tools.verify.signoff import PDK_ROOT
        raw = os.path.join(self.work, "raw.gds")
        subprocess.run(["klayout", "-b", "-r", os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech/klayout/tech/scripts/fill_all.rb"),
                        "-rd", "input=" + self.gds, "-rd", "output=" + raw], check=True, capture_output=True,
                       cwd=self.work)
        results = {}
        for name, g in (("ours", self.merged), ("pdk", raw)):
            d = os.path.join(self.work, "drc_" + name)
            os.makedirs(d)
            results[name] = signoff.klayout_drc(g, "blk", d, "gf180mcuD")
        for rule, n in results["ours"].items():
            self.assertLessEqual(n, results["pdk"].get(rule, 0), (rule, results))


if __name__ == "__main__":
    unittest.main()
