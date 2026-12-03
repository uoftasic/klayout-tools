"""ECO: re-importing a changed schematic onto the routed 5T OTA (sky130A).

Placement and routing must stay; the report says what changed (parameters,
added/removed devices, renamed and rewired nets); sdl.check then shows exactly
what the change broke.

    python3 -m unittest tests.schematic.test_eco
"""

import importlib.util
import os
import re
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import check, importer  # noqa: E402

DESIGN = os.path.join(REPO, "designs", "ota5t")
BASE = os.path.join(DESIGN, "sky130A", "ota5t.spice")


def _layout_module():
    spec = importlib.util.spec_from_file_location("ota_layout", os.path.join(DESIGN, "layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestEco(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.L = _layout_module()
        cls.work = tempfile.mkdtemp(prefix="eco_")
        with open(BASE) as f:
            cls.base = f.read()
        cls.T = pdk_rules.get("sky130A")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def eco(self, text, name):
        """Build the routed OTA, re-import ``text``; (report, check result, moved instances, layout)."""
        lay = self.L.Layout("sky130A").build(BASE)
        before = {n: str(i.dcplx_trans) for n, i in importer.instances_by_name(lay.top).items()}
        path = os.path.join(self.work, name + ".spice")
        with open(path, "w") as f:
            f.write(text)
        rep, sc = importer.eco(lay.ly, lay.top, lay.sidecar, path, "sky130A")
        after = {n: str(i.dcplx_trans) for n, i in importer.instances_by_name(lay.top).items()}
        moved = [n for n in before if before[n] != after.get(n)]
        return rep, check.check(lay.ly, lay.top, sc, self.T), moved, lay

    def test_unchanged(self):
        rep, res, moved, _ = self.eco(self.base, "same")
        self.assertEqual(rep["unchanged"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
        self.assertEqual(rep["updated"] + rep["added"] + rep["removed"], [])
        self.assertEqual((rep["renamed"], rep["rewired"], rep["changed_params"]), ({}, [], {}))
        self.assertEqual(moved, [])
        self.assertTrue(res.clean, res.summary())

    def test_resized_pair(self):
        text = re.sub(r"(XM[12] \S+ \S+ TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5) W=4", r"\1 W=6", self.base)
        rep, res, moved, lay = self.eco(text, "wider")
        self.assertEqual(rep["updated"], ["XM1", "XM2"])
        self.assertEqual(rep["changed_params"], {"XM1": {"w": (2.0, 3.0)}, "XM2": {"w": (2.0, 3.0)}})
        self.assertEqual(moved, [])                          # placement kept
        insts = importer.instances_by_name(lay.top)
        self.assertAlmostEqual(insts["XM1"].pcell_parameters_by_name()["w"], 3.0)
        self.assertEqual(insts["XM1"].pcell_parameters_by_name()["conn_gates"], 1)   # the straps survive
        # the taller devices moved their gate bars and rings out from under the old landings
        self.assertEqual(sorted(res.opens), ["VINN", "VINP", "VSS"])
        self.assertTrue(res.shorts)                          # and old pads now sit on other nets
        self.assertNotIn("VDD", res.opens)                   # the pMOS side is untouched

    def test_renamed_net(self):
        rep, res, moved, _ = self.eco(re.sub(r"\bN1\b", "NMIR", self.base), "rename")
        self.assertEqual(rep["renamed"], {"N1": "NMIR"})
        self.assertEqual(rep["rewired"], [])
        self.assertEqual(rep["unchanged"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
        self.assertTrue(res.clean, res.summary())            # a rename needs no change in the layout

    def test_rewired_and_added(self):
        text = self.base.replace("XM2 VOUT VINN TAIL VSS", "XM2 VOUT VINN VSS VSS")     # XM2's source to VSS
        text = text.replace(".ends", "XM6 VOUT VBIAS VSS VSS sky130_fd_pr__nfet_01v8 L=1 W=1 nf=1\n.ends")
        rep, res, moved, lay = self.eco(text, "rewire")
        self.assertEqual(rep["rewired"], [("XM2", "S", "TAIL", "VSS")])
        self.assertEqual(rep["added"], ["XM6"])
        self.assertEqual(moved, [])
        # the new device is parked below everything that was there
        insts = importer.instances_by_name(lay.top)
        others = [i.dbbox().bottom for n, i in insts.items() if n != "XM6"]
        self.assertLess(insts["XM6"].dbbox().top, min(others))
        # XM2's source is still routed to the TAIL track: TAIL and VSS show as one cluster
        self.assertIn(["TAIL", "VSS"], res.shorts)
        for net in ("VOUT", "VBIAS", "VSS"):                 # XM6's terminals are not routed yet
            self.assertIn(net, res.opens)

    def test_removed(self):
        text = "\n".join(l for l in self.base.splitlines() if not l.startswith("XM4 ")) + "\n"
        rep, res, moved, lay = self.eco(text, "removed")
        self.assertEqual(rep["removed"], ["XM4"])
        self.assertIn("XM4", importer.instances_by_name(lay.top))   # reported, never deleted
        self.assertEqual(moved, [])


if __name__ == "__main__":
    unittest.main()
