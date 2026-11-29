"""Signoff of the sky130A analog and mixed-signal reference layouts."""

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

DESIGNS = Path(REPO) / "designs"


@unittest.skipUnless(HAVE_MAGIC and shutil.which("klayout") and shutil.which("netgen"),
                     "needs sky130A, Magic, KLayout and netgen")
class TestHierarchicalSignoff(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="hierarchical_signoff_")))

    def check_layout(self, folder, top_name, reference, circuits, blackboxes=()):
        import klayout.db as db
        from klayout_power_pcells import verify
        from sdl.session import Session

        gds = str(folder / f"{top_name}.gds")
        self.assertTrue(os.path.isfile(gds))
        layout = db.Layout()
        layout.read(gds)
        session = Session()
        for name in circuits - set(blackboxes):
            result = session.check(layout, layout.cell(name), gds)
            self.assertTrue(result.clean, result.summary())
        if blackboxes:
            sidecar = session.link(layout, gds, top_name)["sidecar"]
            rtl = sidecar["instances"]["x1"]["rtl"]
            self.assertEqual(Path(rtl["source"]), folder / "thermometer.v")

        for drc in (verify.klayout_drc, verify.magic_drc):
            work = self.work / drc.__name__
            work.mkdir()
            self.assertEqual(drc(gds, top_name, str(work)), {})
        ok, result = verify.klayout_lvs(gds, top_name, str(reference), str(self.work / "lvs"), blackboxes=blackboxes)
        self.assertTrue(ok, result["circuits"])
        for name in circuits:
            self.assertEqual(result["circuits"][name], "Match")
        ok, report = verify.netgen_compare(gds, top_name, str(reference), self.work / "netgen", blackboxes=blackboxes)
        self.assertTrue(ok, Path(report).read_text())
        return gds

    def test_miller_stages_and_capacitor(self):
        from klayout_power_pcells import verify

        folder = DESIGNS / "ota_miller" / "sky130A"
        reference = folder / "ota_miller.spice"
        gds = self.check_layout(folder, "ota_miller", reference, {"ota_miller", "miller_input", "miller_output"})
        wrong = self.work / "wrong_capacitor.spice"
        wrong.write_text(reference.read_text().replace("W=30 L=30", "W=20 L=30"))
        ok, result = verify.klayout_lvs(gds, "ota_miller", wrong, str(self.work / "wrong_capacitor"))
        self.assertFalse(ok, result["circuits"])

    def test_bandgap_core_and_amplifier(self):
        folder = DESIGNS / "bandgap" / "sky130A"
        self.check_layout(folder, "bandgap", folder / "bandgap.spice", {"bandgap", "bandgap_core", "ota5t"})

    def test_mixed_top_and_encoder_pins(self):
        from klayout_power_pcells import verify

        folder = DESIGNS / "rtl_box" / "sky130A"
        reference = folder / "mixed_top_lvs.spice"
        blackboxes = ("thermometer",)
        gds = self.check_layout(folder, "mixed_top", reference, {"mixed_top", "thermometer"}, blackboxes)
        wrong = self.work / "wrong_pin_order.spice"
        wrong.write_text(reference.read_text().replace("IN[1] BIT0 OUT[3]", "BIT0 IN[1] OUT[3]"))
        ok, result = verify.klayout_lvs(gds, "mixed_top", wrong, str(self.work / "wrong_pin"),
                                        blackboxes=blackboxes)
        self.assertFalse(ok, result["circuits"])
        ok, report = verify.netgen_compare(gds, "mixed_top", wrong, self.work / "wrong_pin_netgen",
                                           blackboxes=blackboxes)
        self.assertFalse(ok, Path(report).read_text())


if __name__ == "__main__":
    unittest.main()
