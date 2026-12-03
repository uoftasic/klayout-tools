"""The routed LDO (designs/ldo/layout.py, sky130A and gf180mcuD): a PWR_FINGER pass device
(an sdl override), the 5T OTA error amplifier and a poly divider. The layout
built from the schematic must have no opens or shorts (sdl.check), be clean in
the KLayout deck and Magic, and match the schematic in both LVS engines.

    python3 -m unittest tests.schematic.test_ldo_layout      (about a minute)
"""

import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import check, importer  # noqa: E402

DESIGN = os.path.join(REPO, "designs", "ldo")
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF180 = os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


def _layout_module():
    spec = importlib.util.spec_from_file_location("ldo_layout", os.path.join(DESIGN, "layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(HAVE_MAGIC and shutil.which("netgen"), "needs klayout, Magic, netgen and sky130A")
class TestLdoLayout(unittest.TestCase):
    PDK = "sky130A"
    PASS = "XMP"                 # the schematic's name of the pass device
    PROFILE = ()

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="ldo_")
        cls.gds = os.path.join(cls.work, "ldo.gds")
        cls.spice = os.path.join(DESIGN, cls.PDK, "ldo.spice")
        _layout_module().main(["--pdk", cls.PDK, cls.gds])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def test_connectivity(self):
        import klayout.db as db
        from klayout_tools import libraries
        libraries.register([self.PDK])
        ly = db.Layout()
        ly.read(self.gds)
        sc = importer.read_sidecar(sidecar.path(self.gds))
        self.assertEqual(sc["instances"][self.PASS]["cell"], "PWR_FINGER")
        self.assertEqual(sc["instances"][self.PASS]["params"]["W"], 400.0)
        r = check.check(ly, ly.cell("ldo"), sc, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(r.nets, 10)

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        self.assertEqual(verify.klayout_drc(self.gds, "ldo", self.dir("drc"), pdk=self.PDK), {})
        self.assertEqual(verify.magic_drc(self.gds, "ldo", self.dir("mdrc"), pdk=self.PDK), {})

    def test_lvs_klayout(self):
        from klayout_tools.verify import signoff as verify
        ok, info = verify.klayout_lvs(self.gds, "ldo", self.spice, self.dir("lvs"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    def test_lvs_netgen(self):
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, "ldo", w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s ldo" % spice, "%s ldo" % self.spice,
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=900)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


@unittest.skipUnless(HAVE_MAGIC and HAVE_GF180 and shutil.which("netgen"), "needs klayout, Magic, netgen and gf180mcuD")
class TestLdoLayoutGf180(TestLdoLayout):
    """The same LDO on gf180mcuD (roadmap REF-2): the pass device is gf180mcu_tools' PWR_FINGER, the mirror L 1 um."""
    PDK = "gf180mcuD"
    PASS = "MP"


if __name__ == "__main__":
    unittest.main()
