"""The way to the foundry GDS (roadmap PLT-6's target, ``verify.tapeout.build``) on a 100 x 100 um block of each
PDK: overlays out, fill (keeping out of a keepout drawn in the layout), the seal ring, then density, the antenna
check and DRC on the result.

    python3 -m unittest tests.designs.test_tapeout_build
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import needs_klayout

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


def _block(path, pdk):
    import klayout.db as db
    from klayout_tools.core import overlays
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("blk")
    metal = (68, 20) if pdk == "sky130A" else (34, 0)
    top.shapes(ly.layer(*metal)).insert(db.DBox(30, 30, 35, 70))
    if pdk == "sky130A":
        top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, 100, 100))
    else:
        for x, y in ((0, 0), (99, 99)):
            top.shapes(ly.layer(*metal)).insert(db.DBox(x, y, x + 1, y + 1))
    top.shapes(ly.layer(*overlays.FILL_KEEPOUT)).insert(db.DBox(60, 60, 80, 80))
    top.shapes(ly.layer(*overlays.ROOM)).insert(db.DBox(0, 0, 50, 50))
    ly.write(path)


class _Build:
    PDK = None

    @classmethod
    def setUpClass(cls):
        from klayout_tools.verify import tapeout
        tools = ["klayout"] + (["magic"] if cls.PDK == "sky130A" else [])
        if not all(shutil.which(t) for t in tools) or not os.path.isdir(os.path.join(PDK_ROOT, cls.PDK)):
            raise unittest.SkipTest("needs %s and %s" % (", ".join(tools), cls.PDK))
        cls.work = tempfile.mkdtemp(prefix="kt_tapeout_")
        gds = os.path.join(cls.work, "blk.gds")
        _block(gds, cls.PDK)
        cls.out = os.path.join(cls.work, "final.gds")
        cls.report = tapeout.build(gds, cls.out, "blk", cls.PDK, os.path.join(cls.work, "run"), log=lambda *_: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_steps(self):
        r = self.report
        self.assertEqual(r["steps"]["overlays_removed"], {"Rooms": 1, "Fill keepouts": 1})
        self.assertGreater(r["steps"]["fill"]["shapes"], 0)
        self.assertGreater(r["steps"]["fill"]["dropped"], 0)
        self.assertIn("seal_ring", r["steps"])

    def test_checks_pass_but_density(self):
        # a 100 um block cannot meet a chip's density limits; everything else must pass
        checks = self.report["checks"]
        self.assertEqual({n for n, c in checks.items() if not c["ok"]} - {"density"}, set(), checks)
        self.assertTrue(set(checks) >= {"density", "antenna", "klayout_drc"})

    def test_foundry_gds(self):
        import klayout.db as db
        from klayout_tools.core import overlays
        ly = db.Layout()
        ly.read(self.out)
        top = ly.cell("blk")
        self.assertEqual(sorted(ly.cell(i.cell_index).name for i in top.each_inst()), ["blk_FILL", "blk_SEALRING"])
        for o in overlays.REGISTRY:
            self.assertIsNone(ly.find_layer(o.layer, o.datatype), o.name)


@needs_klayout
class TestSky130(_Build, unittest.TestCase):
    PDK = "sky130A"

    def test_magic_checks_fill(self):
        self.assertIn("magic_drc", self.report["checks"])


@needs_klayout
class TestGf180(_Build, unittest.TestCase):
    PDK = "gf180mcuD"


if __name__ == "__main__":
    unittest.main()
