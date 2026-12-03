"""The routed LDO (designs/ldo/layout.py, sky130A): a PWR_FINGER pass device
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


def _layout_module():
    spec = importlib.util.spec_from_file_location("ldo_layout", os.path.join(DESIGN, "layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(HAVE_MAGIC and shutil.which("netgen"), "needs klayout, Magic, netgen and sky130A")
class TestLdoLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="ldo_")
        cls.gds = os.path.join(cls.work, "ldo.gds")
        cls.spice = os.path.join(DESIGN, "sky130A", "ldo.spice")
        _layout_module().main([cls.gds])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def test_connectivity(self):
        import klayout.db as db
        from klayout_tools.power import pcell
        pcell.register()
        ly = db.Layout()
        ly.read(self.gds)
        sc = importer.read_sidecar(sidecar.path(self.gds))
        self.assertEqual(sc["instances"]["XMP"]["cell"], "PWR_FINGER")
        self.assertEqual(sc["instances"]["XMP"]["params"]["W"], 400.0)
        r = check.check(ly, ly.cell("ldo"), sc, pdk_rules.get("sky130A"))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(r.nets, 10)

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        self.assertEqual(verify.klayout_drc(self.gds, "ldo", self.dir("drc")), {})
        self.assertEqual(verify.magic_drc(self.gds, "ldo", self.dir("mdrc")), {})

    def test_lvs_klayout(self):
        from klayout_tools.verify import signoff as verify
        ok, info = verify.klayout_lvs(self.gds, "ldo", self.spice, self.dir("lvs"))
        self.assertTrue(ok, info["circuits"])

    def test_lvs_netgen(self):
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, "ldo", w)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s ldo" % spice, "%s ldo" % self.spice,
                        os.path.join(PDK_ROOT, "sky130A", "libs.tech", "netgen", "sky130A_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=900)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


if __name__ == "__main__":
    unittest.main()
