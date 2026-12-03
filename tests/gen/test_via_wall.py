"""VIA_WALL (GEN-2): a fence of stacked metal and vias along an outline, on a tap ring; openings; DRC-clean in
KLayout and Magic on sky130A and gf180mcuD, and one net.

    python3 -m unittest tests.gen.test_via_wall
"""

import shutil
import tempfile
import unittest

from tests.gen.test_metal_mesh import HAVE_GF, _check, _L, needs_klayout
from tests.power._util import HAVE_MAGIC


@needs_klayout
class TestGeometry(unittest.TestCase):
    def test_levels_rows_and_openings(self):
        import klayout.db as db
        from klayout_tools.gen import via_wall as vw
        regs, rep = vw.wall(_L())
        self.assertEqual(rep["levels"], ["li", "met1", "met2", "met3", "met4"])
        self.assertTrue(all(c == 1.0 for c in rep["closed"].values()))
        for m in ("met1", "met2", "met3", "met4"):
            self.assertEqual(regs[m].count(), 1)                              # one closed ring per level
            self.assertEqual(regs[m].each().__next__().holes(), 1)
        two, rep2 = vw.wall(_L(), rows=2)
        self.assertGreater(rep2["cuts"]["via2"], 1.8 * rep["cuts"]["via2"])
        # an opening on met2: met2 is cut there, via (below) and via2 (above) too; met1 and met3 stay closed
        hole = db.DBox(10, -5, 11, 2)
        op, rep3 = vw.wall(_L(), openings=[("met2", hole)])
        self.assertLess(rep3["closed"]["met2"], 1.0)
        self.assertEqual(rep3["closed"]["met3"], 1.0)
        near = db.Region(hole.to_itype(0.001)).sized(140)
        self.assertTrue((op["met2"] & near).is_empty())
        self.assertTrue((op["via"] & near).is_empty() and (op["via2"] & near).is_empty())
        self.assertFalse((op["met1"] & near).is_empty())
        # no tap: from the bottom metal given
        _, rep4 = vw.wall(_L(), tap="none", bottom="met2", top="met5")
        self.assertEqual(rep4["levels"], ["met2", "met3", "met4", "met5"])

    def test_refusals(self):
        import klayout.db as db
        from klayout_tools.gen import via_wall as vw
        with self.assertRaises(vw.WallError):
            vw.wall(_L(), width=0.2)
        with self.assertRaises(vw.WallError):
            vw.wall(_L(), tap="none", bottom="met3", top="met1")
        with self.assertRaises(vw.WallError):
            vw.wall(_L(), openings=[("met2", db.DBox(100, 100, 101, 101))])     # misses the wall
        with self.assertRaises(vw.WallError):
            vw.wall(_L(), rows=3)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestDrcSky130(unittest.TestCase):
    def test_clean(self):
        import klayout.db as db
        work = tempfile.mkdtemp(prefix="wall_")
        try:
            _check(self, "sky130A", {
                "vw_ptap_m4": {"shape": _L(), "label": "VSS"},
                "vw_ntap_2rows": {"shape": db.DBox(0, 0, 20, 15), "tap": "ntap", "rows": 2, "top": "met3",
                                  "label": "VDD"},
                "vw_open": {"shape": _L(), "openings": "met2 10 -5 11 2; met3 -5 20 2 21", "label": "VSS"},
                "vw_m2_m5": {"shape": db.DBox(0, 0, 25, 25), "tap": "none", "bottom": "met2", "top": "met5",
                             "label": "VSS"},
            }, work, pcell="VIA_WALL")
        finally:
            shutil.rmtree(work, ignore_errors=True)


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestDrcGf180(unittest.TestCase):
    def test_clean(self):
        import klayout.db as db
        work = tempfile.mkdtemp(prefix="wall_gf_")
        try:
            _check(self, "gf180mcuD", {
                "vw_gf_ptap": {"shape": _L(), "label": "VSS"},
                "vw_gf_open_2rows": {"shape": db.DBox(0, 0, 20, 15), "rows": 2, "top": "met3",
                                     "openings": "met2 8 -3 9 1", "label": "VSS"},
            }, work, pcell="VIA_WALL")
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
