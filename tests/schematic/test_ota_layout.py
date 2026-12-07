"""The routed 5T OTA (designs/ota5t/layout.py) on sky130A and gf180mcuD: the roadmap's Phase 3 exit.
The layout built from the schematic must have no opens or shorts (sdl.check),
be clean in the KLayout deck and Magic, and match the schematic in both LVS
engines (the KLayout deck, and Magic extraction + netgen).

    python3 -m unittest tests.schematic.test_ota_layout      (about two minutes)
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

DESIGN = os.path.join(REPO, "designs", "ota5t")
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


def _layout_module():
    spec = importlib.util.spec_from_file_location("ota_layout", os.path.join(DESIGN, "layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _OtaLayout(unittest.TestCase):
    PDK = None

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="ota_")
        cls.gds = os.path.join(cls.work, "ota5t.gds")
        cls.here = os.path.join(DESIGN, cls.PDK)
        _layout_module().main([cls.PDK, cls.gds])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def test_connectivity(self):
        import klayout.db as db
        ly = db.Layout()
        ly.read(self.gds)
        sc = importer.read_sidecar(sidecar.path(self.gds))
        self.assertEqual(sc["source"]["path"], os.path.abspath(os.path.join(self.here, "ota5t.spice")))
        on_disk = sidecar.read(sidecar.path(self.gds))["source"]["path"]       # stored relative to the link
        self.assertEqual(on_disk, os.path.relpath(os.path.join(self.here, "ota5t.spice"), self.work))
        r = check.check(ly, ly.cell("ota5t"), sc, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(r.nets, 8)

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        if self.PDK == "sky130A":
            kl = verify.klayout_drc(self.gds, "ota5t", self.dir("drc"))
        else:
            from tests.kmp import helper
            w = self.dir("drc")
            kl = helper("tests/parity/drc.py").run_klayout_drc(self.gds, "ota5t", os.path.join(w, "kl.lyrdb"),
                                                               os.path.join(w, "kl.log"), pdk=self.PDK)
        self.assertFalse(kl, kl)
        self.assertEqual(verify.magic_drc(self.gds, "ota5t", self.dir("mdrc"), pdk=self.PDK), {})

    def test_lvs_klayout(self):
        from klayout_tools.verify import signoff as verify
        ok, info = verify.klayout_lvs(self.gds, "ota5t", os.path.join(self.here, "ota5t.spice"), self.dir("lvs"),
                                      pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    def test_lvs_netgen(self):
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, "ota5t", w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s ota5t" % spice, "%s ota5t" % os.path.join(self.here, "ota5t.spice"),
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=600)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


@unittest.skipUnless(HAVE_MAGIC and shutil.which("netgen"), "needs klayout, Magic, netgen and sky130A")
class TestSky130(_OtaLayout):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF and shutil.which("netgen"), "needs klayout, Magic, netgen and gf180mcuD")
class TestGf180(_OtaLayout):
    PDK = "gf180mcuD"


del _OtaLayout


if __name__ == "__main__":
    unittest.main()
