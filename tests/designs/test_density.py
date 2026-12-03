"""Pattern density per 700 um window (roadmap PLT-6), against hand-computed values.

On a synthetic 1015 x 847 um layout this check matched libs.tech/magic/check_density.py window for window
(24 windows on each of 8 layers, the same 143 violations, every value within 0.25 percentage points; Dec 2, 2026).
"""

from pathlib import Path
import tempfile
import unittest

import tests.power._util  # noqa: F401  (puts python/ and klayout_magic_pcells on sys.path)

import klayout.db as db

from klayout_tools.verify import fill  # noqa: E402


def layout(width, height, shapes, boundary=True):
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("TOP")
    for ld, (x0, y0, x1, y1) in shapes:
        top.shapes(ly.layer(*ld)).insert(db.DBox(x0, y0, x1, y1))
    if boundary:
        top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, width, height))
    return ly


def stripes(ld, width, height, duty, pitch=2.0):
    """Vertical stripes covering ``duty`` of the area."""
    out, x = [], 0.0
    while x < width - 1e-9:
        out.append((ld, (x, 0, x + pitch * duty, height)))
        x += pitch
    return out


class TestDensity(unittest.TestCase):
    def test_uniform_layers_and_empty_layers(self):
        shapes = stripes((68, 20), 1050, 1050, 0.5) + stripes((72, 20), 1050, 1050, 0.6)
        d = fill.density(layout(1050, 1050, shapes))
        self.assertEqual(d.tiles, (15, 15))
        self.assertTrue(d.checked_windows)
        self.assertEqual(len(d.windows["MET1"]), 36)
        for name, expect in (("MET1", 50.0), ("MET5", 60.0), ("LI1", 0.0)):
            self.assertAlmostEqual(d.global_pct[name], expect, places=6)
            for _, pct in d.windows[name]:
                self.assertAlmostEqual(pct, expect, places=6)
        failing = {layer for layer, *_ in d.errors}
        # Empty layers with a lower limit fail everywhere; POLY has no limit; MET1 and MET5 pass.
        self.assertEqual(failing, {"FOM", "LI1", "MET2", "MET3", "MET4"})
        self.assertEqual(sum(1 for e in d.errors if e[0] == "LI1"), 36 + 1)

    def test_partial_edge_tiles_weigh_by_their_size(self):
        # 735 x 700 um: 11 x 10 tiles, the last column half a tile, covered in full by MET1.
        d = fill.density(layout(735, 700, [((68, 20), (700, 0, 735, 700))]))
        self.assertEqual(d.tiles, (11, 10))
        values = [pct for _, pct in d.windows["MET1"]]
        # Window 0 holds columns 0-9 (empty). Window 1 holds 1-10: ten half tiles at full cover,
        # 5 of 95 tile areas, as check_density.py weighs them.
        self.assertAlmostEqual(values[0], 0.0)
        self.assertAlmostEqual(values[1], 100.0 * 5 / 95)
        self.assertAlmostEqual(d.global_pct["MET1"], 100.0 * 5 / 105)
        box = d.windows["MET1"][1][0]
        self.assertEqual((box.left, box.bottom, box.right, box.top), (70, 0, 735, 700))

    def test_fill_and_pin_shapes_count(self):
        shapes = [((68, 16), (0, 0, 35, 70)), ((36, 28), (35, 0, 70, 70))]
        d = fill.density(layout(70, 70, shapes))
        self.assertAlmostEqual(d.global_pct["MET1"], 100.0)

    def test_block_smaller_than_a_window(self):
        d = fill.density(layout(100, 80, stripes((68, 20), 100, 80, 0.4), boundary=False))
        self.assertFalse(d.checked_windows)
        self.assertEqual(d.windows, {})
        # No prBoundary: the outline is the bounding box, which ends at the last stripe (x = 98.8 um).
        self.assertAlmostEqual(d.global_pct["MET1"], 100.0 * 50 * 0.8 / 98.8)
        self.assertIn("whole layout only", d.summary())

    def test_report_database_and_cli(self):
        import klayout.rdb as rdb
        with tempfile.TemporaryDirectory() as work:
            gds = str(Path(work) / "dense.gds")
            layout(1050, 1050, stripes((68, 20), 1050, 1050, 0.9)).write(gds)
            report = str(Path(work) / "density.lyrdb")
            self.assertEqual(fill.main([gds, "--rdb", report]), 1)
            loaded = rdb.ReportDatabase("")
            loaded.load(report)
            categories = {c.name(): c.num_items() for c in loaded.each_category()}
            self.assertEqual(categories["MET1 density (> 60 %)"], 36 + 1)

    def test_gf180_whole_die_only(self):
        # gf180mcuD's limits are over the whole die (density.rb): no windows even on a large layout; drawn and
        # dummy shapes count, and a minimum alone fails only below it
        shapes = [((34, 0), (0, 0, 1000, 400)), ((34, 4), (0, 400, 1000, 500)), ((30, 0), (0, 0, 1000, 200))]
        # the 235/4 box drawn by layout() is no layer of gf180mcuD's; it only sets the 1000 x 1000 um extent
        d = fill.density(layout(1000, 1000, shapes), pdk="gf180mcuD")
        self.assertFalse(d.checked_windows)
        self.assertEqual(d.windows, {})
        self.assertAlmostEqual(d.global_pct["METAL1"], 50.0, places=3)
        failing = {e[0] for e in d.errors}
        self.assertNotIn("METAL1", failing)
        self.assertNotIn("POLY2", failing)                 # 20 % over PL.8's 14 %
        self.assertIn("METAL2", failing)                   # empty, under 30 %
        self.assertIn("COMP", failing)

    def test_pdk_without_density_rules(self):
        from unittest import mock
        from klayout_tools import pdk as pdk_rules
        table = pdk_rules.get("gf180mcuD")
        with mock.patch.object(table, "density", None):
            with self.assertRaisesRegex(ValueError, "no density rules for gf180mcuD"):
                fill.density(layout(70, 70, []), pdk="gf180mcuD")


if __name__ == "__main__":
    unittest.main()
