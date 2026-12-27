"""Antenna check with Magic (roadmap PLT-6): a gate under a long met1 plate fails, the reference designs pass.

    python3 -m unittest tests.designs.test_antenna
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import REPO, needs_klayout, needs_magic

LOG = """Cell: ant
Antenna violation detected at plane metal1
Effective antenna ratio 17357.6 > limit 400
Gate rect (86 0) to (116 84)
Antenna rect (60 190) to (300000 213)
antennacheck finished.
"""


def _gate_under_plate(path, plate_um):
    """An NMOS (0.15 um gate) whose gate reaches only a met1 plate ``plate_um`` long and 19 um wide."""
    import klayout.db as db
    from klayout_tools import pdk as P
    T = P.get("sky130A")
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("ant")

    def b(name, *xy, ld=None):
        top.shapes(ly.layer(*(ld or T.layer(name)))).insert(db.DBox(*xy))
    b("diff", 0, 0, 1, 0.42)
    b(None, -0.2, -0.2, 1.2, 0.62, ld=(93, 44))           # nsdm
    b("poly", 0.43, -0.3, 0.58, 1.2)
    b("poly", 0.35, 0.9, 0.67, 1.4)
    b("licon", 0.425, 1.065, 0.595, 1.235)
    b("li", 0.34, 0.98, 0.68, 1.32)
    b("mcon", 0.425, 1.065, 0.595, 1.235)
    b("met1", 0.3, 0.95, plate_um, 20)
    for x in (0.1, 0.73):
        b("licon", x, 0.12, x + 0.17, 0.29)
        b("li", x - 0.05, 0.05, x + 0.22, 0.37)
    ly.write(path)


@needs_klayout
class TestParse(unittest.TestCase):
    def test_log(self):
        from klayout_tools.verify import antenna
        (v,) = antenna.parse("ANT_SCALE 0.005\n" + LOG)
        self.assertEqual((v.plane, v.ratio, v.limit, v.cell), ("metal1", 17357.6, 400.0, "ant"))
        self.assertAlmostEqual(v.gate.width(), 0.15)
        self.assertAlmostEqual(v.antenna.right, 1500.0)

    def test_no_scale_is_an_error(self):
        from klayout_tools.verify import antenna
        with self.assertRaises(RuntimeError):
            antenna.parse(LOG)


@needs_magic
class TestMagic(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_antenna_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_long_plate_on_a_gate_fails(self):
        from klayout_tools.verify import antenna
        gds = os.path.join(self.work, "ant.gds")
        _gate_under_plate(gds, 1500)
        res = antenna.check(gds, "ant", os.path.join(self.work, "run"))
        self.assertFalse(res.ok)
        (v,) = res.violations
        self.assertEqual(v.plane, "metal1")
        self.assertGreater(v.ratio, v.limit)
        self.assertAlmostEqual(v.gate.width(), 0.15, places=3)
        self.assertTrue(v.antenna.contains(v.antenna.center()) and v.antenna.right > 1000)
        rdb = res.write_rdb(os.path.join(self.work, "ant.lyrdb"))
        self.assertTrue(os.path.isfile(rdb))

    def test_short_plate_passes(self):
        from klayout_tools.verify import antenna
        gds = os.path.join(self.work, "ant.gds")
        _gate_under_plate(gds, 1.0)
        self.assertTrue(antenna.check(gds, "ant", os.path.join(self.work, "run")).ok)

    def test_reference_designs_pass(self):
        from klayout_tools.verify import antenna
        for design, pdk in (("ldo", "sky130A"), ("ota5t", "gf180mcuD")):
            gds = os.path.join(REPO, "designs", design, pdk, design + ".gds")
            if pdk != "sky130A" and not os.path.isdir(os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), pdk)):
                continue
            with self.subTest(design=design, pdk=pdk):
                res = antenna.check(gds, design, os.path.join(self.work, design + pdk), pdk=pdk)
                self.assertTrue(res.ok, res.summary())

    def test_a_gate_magic_skips(self):
        """Two gates joined by met2, a long met1 plate on one of them: Magic checks a net from one gate only, and calls
        one of the two orders clean. The measurement of every gate finds both."""
        import klayout.db as db
        from klayout_tools import pdk as P
        from klayout_tools.verify import antenna
        T = P.get("sky130A")
        by = set()
        for plate_on in (0, 1):
            gds = os.path.join(self.work, "ant.gds")
            _gate_under_plate(gds, 1.0)
            ly = db.Layout()
            ly.read(gds)
            one, top = ly.top_cell(), ly.create_cell("two")
            for k in (0, 1):
                top.insert(db.DCellInstArray(one.cell_index(), db.DVector(0, 40 * k)))
                top.shapes(ly.layer(*T.layer("via"))).insert(db.DBox(0.6, 5 + 40 * k, 0.75, 5.15 + 40 * k))
            top.shapes(ly.layer(*T.layer("met2"))).insert(db.DBox(0.4, 4.8, 0.95, 45.35))
            top.shapes(ly.layer(*T.layer("met1"))).insert(db.DBox(0.4, 10 + 40 * plate_on, 1500, 19 + 40 * plate_on))
            ly.write(gds)
            res = antenna.check(gds, "two", os.path.join(self.work, "run%d" % plate_on))
            (v,) = [v for v in res.violations if v.plane == "metal1"]
            self.assertGreater(v.antenna.right, 1000)
            by.add(v.by)
        self.assertEqual(by, {"both", "gates"})

    def test_missing_cell_is_an_error(self):
        from klayout_tools.verify import antenna
        gds = os.path.join(self.work, "ant.gds")
        _gate_under_plate(gds, 1.0)
        with self.assertRaises(RuntimeError):
            antenna.check(gds, "nope", os.path.join(self.work, "run"))


if __name__ == "__main__":
    unittest.main()
