"""Seal ring from the PDK's generator (roadmap PLT-6, ``verify.sealring``), around a 500 x 400 um block: placed
round the outline with the PDK's margin, and adding no DRC error of its own (sky130A with the deck's seal ring
checks on; gf180mcuD the same report with and without the ring).

    python3 -m unittest tests.designs.test_sealring
"""

import collections
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import needs_klayout

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


def _block(path, pdk):
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("chip")
    metal = (68, 20) if pdk == "sky130A" else (34, 0)
    top.shapes(ly.layer(*metal)).insert(db.DBox(100, 100, 110, 300))
    if pdk == "sky130A":
        top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, 500, 400))         # prBoundary
    else:
        for x, y in ((0, 0), (499, 399)):                                   # metal right at the outline's corners
            top.shapes(ly.layer(*metal)).insert(db.DBox(x, y, x + 1, y + 1))
    ly.write(path)


def _drc(gds, work, pdk, seal):
    import klayout.db  # noqa: F401
    import klayout.rdb as rdb
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.verify import signoff
    if pdk != "sky130A":
        return signoff.klayout_drc(gds, "chip", work, pdk)
    rel, var, _ = pdk_rules.get(pdk).drc_deck
    flags = dict(signoff.KLAYOUT_FLAGS, seal="true" if seal else "false")
    report = os.path.join(work, "k.lyrdb")
    cmd = ["klayout", "-b", "-r", os.path.join(PDK_ROOT, pdk, rel), "-rd", "input=" + gds, "-rd", "%s=chip" % var,
           "-rd", "report=" + report] + [a for k, v in flags.items() for a in ("-rd", "%s=%s" % (k, v))]
    subprocess.run(cmd, cwd=work, capture_output=True, check=True)
    r = rdb.ReportDatabase("")
    r.load(report)
    return dict(collections.Counter(r.category_by_id(i.category_id()).name() for i in r.each_item()))


class _Ring:
    PDK = None
    MARGIN = None

    @classmethod
    def setUpClass(cls):
        from klayout_tools.verify import fill, sealring
        if not (shutil.which("klayout") and os.path.isdir(os.path.join(PDK_ROOT, cls.PDK))):
            raise unittest.SkipTest("needs the klayout binary and %s" % cls.PDK)
        if cls.PDK == "sky130A" and not shutil.which("magic"):
            raise unittest.SkipTest("needs magic")
        cls.work = tempfile.mkdtemp(prefix="kt_seal_")
        cls.gds = os.path.join(cls.work, "chip.gds")
        _block(cls.gds, cls.PDK)
        cls.ring = sealring.generate(cls.gds, "chip", os.path.join(cls.work, "run"), cls.PDK,
                                     out=os.path.join(cls.work, "ring.gds"))
        cls.sealed = fill.merge(cls.gds, "chip", cls.ring.path, os.path.join(cls.work, "sealed.gds"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_round_the_outline(self):
        import klayout.db as db
        m = self.MARGIN
        self.assertEqual(self.ring.outer, db.DBox(-m, -m, 500 + m, 400 + m))
        ly = db.Layout()
        ly.read(self.sealed)
        top = ly.cell("chip")
        self.assertEqual([ly.cell(i.cell_index).name for i in top.each_inst()], ["chip_SEALRING"])
        # the ring's outline layer spans the outer edge: areaid.seal on sky130A (its generator also draws a marker,
        # 81/51, about 150 um beyond it), Metal1 on gf180mcuD
        metal = (81, 1) if self.PDK == "sky130A" else (34, 0)
        ring = ly.cell("chip_SEALRING")
        self.assertEqual(db.Region(ring.begin_shapes_rec(ly.layer(*metal))).bbox().to_dtype(ly.dbu), self.ring.outer)

    def test_no_drc_error_of_its_own(self):
        before = os.path.join(self.work, "drc_before")
        after = os.path.join(self.work, "drc_after")
        os.makedirs(before)
        os.makedirs(after)
        self.assertEqual(_drc(self.sealed, after, self.PDK, seal=True), _drc(self.gds, before, self.PDK, seal=False))


@needs_klayout
class TestSky130(_Ring, unittest.TestCase):
    PDK, MARGIN = "sky130A", 6.0

    def test_too_small_for_the_generator(self):
        # under 20 um a side the generator's corners collide; refused before it runs
        import klayout.db as db
        from klayout_tools.verify import sealring
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("tiny")
        top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, 11, 15))
        gds = os.path.join(self.work, "tiny.gds")
        ly.write(gds)
        with self.assertRaisesRegex(ValueError, "at least 20 um"):
            sealring.generate(gds, "tiny", os.path.join(self.work, "tiny_run"), "sky130A")

    def test_snapped_to_even_grid_steps(self):
        import klayout.db as db
        from klayout_tools.verify.sealring import _snapped
        b = _snapped(db.DBox(-5.36, -7.63, 5.36, 7.155), 0.005)
        self.assertEqual((round(b.width() / 0.01, 6) % 1, round(b.height() / 0.01, 6) % 1), (0, 0))
        self.assertTrue(b.contains(db.DPoint(5.36, 7.155)) and b.contains(db.DPoint(-5.36, -7.63)))


@needs_klayout
class TestGf180(_Ring, unittest.TestCase):
    PDK, MARGIN = "gf180mcuD", 26.0


if __name__ == "__main__":
    unittest.main()
