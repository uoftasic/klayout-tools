"""CC_ARRAY routing of MIM capacitor units (MAT-3): a common bottom plate, met5 top-plate trunks beside each
column, met4 buses above. Clean in the sky130A KLayout deck and Magic, and netgen LVS matches a reference with
one capacitor per unit.

    KMP_PDKS=sky130A KMP_PDK=sky130A python3 -m unittest tests.matching.test_cap_router
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, PY  # noqa: F401

if PY not in sys.path:
    sys.path.insert(0, PY)

HAVE_NETGEN = shutil.which("netgen") is not None
MIM = "sky130_magic/sky130_fd_pr__cap_mim_m3_1"


@unittest.skipUnless(HAVE_MAGIC and HAVE_NETGEN, "needs klayout, Magic, netgen and sky130A")
class TestMimArrays(unittest.TestCase):
    CASES = {
        # dummies shorted in place (top plate to their own bottom-plate strip)
        "mim_cc": {"devices": "A:4,B:4", "rows": 2, "cols": 4},
        # dummies routed to their own pin
        "mim_dum": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "dummy_tie": "DUM"},
        # a binary-weighted 1:2:4:8, four devices: a wider channel per column
        "mim_bin": {"devices": "1:2:4:8", "style": "symmetric", "dummies": "edge"},
    }

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import matching as kc
        kmp.register()
        kc.register()
        cls.work = tempfile.mkdtemp(prefix="cc_mim_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def params(self, **kw):
        from klayout_tools.matching import pcell
        v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
        v.update({"unit": MIM, "unit_params": "w=5 l=5", "route": "mim"}, **kw)
        return v

    def test_drc_and_lvs(self):
        import klayout.db as db
        from klayout_tools.matching import cap_router, pcell
        from klayout_tools.verify import signoff as verify
        for name, params in self.CASES.items():
            with self.subTest(name):
                v = self.params(**params)
                ly = db.Layout()
                ly.dbu = 0.001
                top = ly.create_cell(name)
                info = pcell.draw(ly, top, v)
                r = info["route"]
                self.assertEqual(r["nets"][-1], "BOT")
                gds = os.path.join(self.work, name + ".gds")
                ly.write(gds)
                w = os.path.join(self.work, name)
                os.makedirs(w, exist_ok=True)
                self.assertEqual(verify.klayout_drc(gds, name, w), {})
                self.assertEqual(verify.magic_drc(gds, name, w), {})
                spice, _ = verify.extract(gds, name, w)
                ref = os.path.join(w, "ref.spice")
                with open(ref, "w") as f:
                    f.write(cap_router.reference_spice(name, r, "sky130_fd_pr__cap_mim_m3_1", 5, 5))
                setup = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "netgen",
                                     "sky130A_setup.tcl")
                out = os.path.join(w, "lvs.out")
                subprocess.run(["netgen", "-batch", "lvs", "%s %s" % (spice, name), "%s %s" % (ref, name), setup,
                                out], capture_output=True, text=True, cwd=w, timeout=600)
                with open(out) as f:
                    self.assertIn("Circuits match uniquely", f.read())

    def test_report_and_balance(self):
        """Trunks never run over a top plate; in a balanced pattern the two devices cross the same area."""
        import klayout.db as db
        from klayout_tools.matching import pcell
        ly = db.Layout()
        ly.dbu = 0.001
        para = pcell.draw(ly, ly.create_cell("T"), self.params(**self.CASES["mim_dum"]))["route"]["parasitics"]
        self.assertEqual(set(para), {"A", "B", "DUM"})
        self.assertAlmostEqual(para["A"]["over_other_nets_um2"], para["B"]["over_other_nets_um2"], places=3)
        for p in para.values():
            self.assertGreater(p["trunk_area_um2"], 0)

    def test_pitch_grows_with_devices(self):
        import klayout.db as db
        from klayout_tools.matching import pcell
        ly = db.Layout()
        two = pcell.draw(ly, ly.create_cell("two"), self.params(**self.CASES["mim_cc"]))["placement"]
        four = pcell.draw(ly, ly.create_cell("four"), self.params(**self.CASES["mim_bin"]))["placement"]
        self.assertGreater(four["pitch"][0], two["pitch"][0])

    def test_refusals(self):
        import klayout.db as db
        from klayout_tools.matching import pcell
        from klayout_tools.matching.pattern import PatternError
        ly = db.Layout()
        with self.assertRaisesRegex(PatternError, "MIM capacitor unit"):
            pcell.draw(ly, ly.create_cell("mos"), self.params(unit="sky130_magic/sky130_fd_pr__nfet_01v8",
                                                              unit_params="w=1 l=0.5 nf=2 guard=0"))


if __name__ == "__main__":
    unittest.main()
