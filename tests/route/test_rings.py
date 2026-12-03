"""Floating guard rings: the connectivity check reports a GUARD_RING that a resize pulled off its tie, with the
net it belongs on, and ``route.rings.reconnect`` ties it again, clean in both DRC decks and LVS (gf180mcuD OTA).

    python3 -m unittest tests.route.test_rings
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
DESIGN = os.path.join(REPO, "designs", "ota5t", "gf180mcuD")


@unittest.skipUnless(HAVE_GF and shutil.which("klayout"), "needs klayout, Magic and gf180mcuD")
class TestFloatingRings(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools import libraries
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.schematic import importer
        libraries.register(["gf180mcuD"])
        self.T = pdk_rules.get("gf180mcuD")
        self.ly = db.Layout()
        self.ly.read(os.path.join(DESIGN, "ota5t.gds"))
        self.top = self.ly.cell("ota5t")
        self.sidecar = importer.read_link(os.path.join(DESIGN, "ota5t.gds.kt.json"))["ota5t"]
        self.work = tempfile.mkdtemp(prefix="kt_rings_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def _ring_round(self, device):
        from klayout_tools.schematic import importer
        at = importer.instances_by_name(self.top)[device].dbbox().center()
        return next(i for i in self.top.each_inst() if i.cell.basic_name() == "GUARD_RING"
                    and i.dbbox().contains(at))

    def test_reference_rings_are_tied(self):
        from klayout_tools.schematic import check
        self.assertEqual(check.check(self.ly, self.top, self.sidecar, self.T).rings, [])

    def test_resized_ring_is_found_and_tied_again(self):
        from klayout_tools.route import rings
        from klayout_tools.schematic import check
        from klayout_tools.verify import signoff
        ring = self._ring_round("M5")
        ring.change_pcell_parameter("inside_h", ring.pcell_parameters_by_name()["inside_h"] + 2.0)
        res = check.check(self.ly, self.top, self.sidecar, self.T)
        self.assertFalse(res.clean)
        self.assertEqual([(name, net) for name, _, net in res.rings], [("GUARD_RING", "VSS")])
        self.assertIn("1 floating guard ring", res.summary())
        tied, failed = rings.reconnect(self.ly, self.top, self.sidecar, self.T)
        self.assertEqual((len(tied), failed), (1, []))
        self.assertTrue(check.check(self.ly, self.top, self.sidecar, self.T).clean)
        gds = os.path.join(self.work, "ota5t.gds")
        self.ly.write(gds)
        self.assertEqual(signoff.klayout_drc(gds, "ota5t", self.work, "gf180mcuD"), {})
        self.assertEqual(signoff.magic_drc(gds, "ota5t", self.work, "gf180mcuD"), {})
        matched, info = signoff.klayout_lvs(gds, "ota5t", os.path.join(DESIGN, "ota5t.spice"), self.work, "gf180mcuD")
        self.assertTrue(matched, info["circuits"])


if __name__ == "__main__":
    unittest.main()
