"""The routed buck power stage (designs/buck/layout.py, sky130A and gf180mcuD): two
PWR_FINGER switches (sdl overrides) and their tapered drivers. The layout
built from the schematic must have no opens or shorts (sdl.check), be clean in
the KLayout deck and Magic, and match the schematic in both LVS engines.

    python3 -m unittest tests.schematic.test_buck_layout     (about a minute)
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

DESIGN = os.path.join(REPO, "designs", "buck")
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF180 = os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


def _layout_module():
    spec = importlib.util.spec_from_file_location("buck_layout", os.path.join(DESIGN, "layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(HAVE_MAGIC and shutil.which("netgen"), "needs klayout, Magic, netgen and sky130A")
class TestBuckLayout(unittest.TestCase):
    PDK = "sky130A"
    SWITCHES = (("XMPH", "pfet_01v8", 2000.0), ("XMNL", "nfet_01v8", 1000.0))

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="buck_")
        cls.gds = os.path.join(cls.work, "buck.gds")
        cls.spice = os.path.join(DESIGN, cls.PDK, "buck.spice")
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
        for name, device, w in self.SWITCHES:
            self.assertEqual(sc["instances"][name]["cell"], "PWR_FINGER")
            self.assertEqual(sc["instances"][name]["params"]["W"], w)
            self.assertEqual(sc["instances"][name]["params"]["device"], device)
        r = check.check(ly, ly.cell("buck"), sc, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(r.nets, 10)

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        self.assertEqual(verify.klayout_drc(self.gds, "buck", self.dir("drc"), pdk=self.PDK), {})
        self.assertEqual(verify.magic_drc(self.gds, "buck", self.dir("mdrc"), pdk=self.PDK), {})

    def test_lvs_klayout(self):
        from klayout_tools.verify import signoff as verify
        ok, info = verify.klayout_lvs(self.gds, "buck", self.spice, self.dir("lvs"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    def test_lvs_netgen(self):
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, "buck", w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s buck" % spice, "%s buck" % self.spice,
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=900)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


@unittest.skipUnless(HAVE_MAGIC and HAVE_GF180 and shutil.which("netgen"), "needs klayout, Magic, netgen and gf180mcuD")
class TestBuckLayoutGf180(TestBuckLayout):
    """The same stage on gf180mcuD (roadmap REF-2): gf180mcu_tools' PWR_FINGER switches at L 0.28, the drivers at
    L 0.5 with a gate bar run out past each device."""
    PDK = "gf180mcuD"
    SWITCHES = (("MPH", "pfet_03v3", 2000.0), ("MNL", "nfet_03v3", 1000.0))


class TestBuckWaffleLayout(TestBuckLayout):
    """The HW_FET variant (REF-1, ``layout.py --waffle``): the low side one 12 x 13 waffle (999.35 um, as
    ``buck_hw.spice`` has it), the high side the same PWR_FINGER. The same checks."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="buck_hw_")
        cls.gds = os.path.join(cls.work, "buck.gds")
        cls.spice = os.path.join(DESIGN, "sky130A", "buck_hw.spice")
        _layout_module().main(["--waffle", cls.gds])

    def test_connectivity(self):
        import klayout.db as db
        from klayout_tools import libraries
        libraries.register([self.PDK])
        ly = db.Layout()
        ly.read(self.gds)
        sc = importer.read_sidecar(sidecar.path(self.gds))
        self.assertEqual(sc["instances"]["XMPH"]["cell"], "PWR_FINGER")
        low = sc["instances"]["XMNL"]
        self.assertEqual((low["cell"], low["params"]["nx"], low["params"]["ny"]), ("HW_FET", 12, 13))
        r = check.check(ly, ly.cell("buck"), sc, pdk_rules.get("sky130A"))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(r.nets, 10)


if __name__ == "__main__":
    unittest.main()
