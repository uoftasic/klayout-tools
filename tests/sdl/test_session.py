"""sdl.session: the steps behind Tools > Schematic-driven layout, headless.

    python3 -m unittest tests.sdl.test_session
"""

import os
import re
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from sdl import importer, session  # noqa: E402

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")


class TestPdkFor(unittest.TestCase):
    def test_aliases(self):
        self.assertEqual(session.pdk_for("sky130A"), "sky130A")
        self.assertEqual(session.pdk_for("gf180mcu"), "gf180mcuD")        # KLayout's gf180 technology name
        old = os.environ.pop("PDK", None)
        try:
            self.assertIsNone(session.pdk_for("sg13g2"))
            os.environ["PDK"] = "gf180mcuD"
            self.assertEqual(session.pdk_for(""), "gf180mcuD")
        finally:
            os.environ.pop("PDK", None)
            if old is not None:
                os.environ["PDK"] = old

    def test_report_text(self):
        self.assertEqual(session.report_text({}), "nothing changed")
        t = session.report_text({"added": ["XM6"], "renamed": {"N1": "NMIR"},
                                 "changed_params": {"XM1": {"w": (2.0, 3.0)}}})
        self.assertEqual(t.splitlines(), ["added: XM6", "renamed nets: N1 -> NMIR", "parameters: XM1 w 2 -> 3"])


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestSession(unittest.TestCase):
    def setUp(self):
        import klayout_magic_pcells as kmp
        kmp.register("sky130A")
        self.work = tempfile.mkdtemp(prefix="sdl_session_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_routed_layout_links_and_checks_clean(self):
        import klayout.db as db
        gds = os.path.join(self.work, "ota5t.gds")
        shutil.copy(os.path.join(OTA, "ota5t.gds"), gds)
        shutil.copy(os.path.join(OTA, "ota5t.gds.sdl.json"), gds + ".sdl.json")
        ly = db.Layout()
        ly.read(gds)
        s = session.Session()
        self.assertIsNone(s.link(ly, None))
        self.assertTrue(s.check(ly, ly.cell("ota5t"), gds).clean)
        # the link's schematic path is relative to the sidecar: resolved against the copied folder
        self.assertEqual(s.schematic(ly, gds), os.path.normpath(os.path.join(self.work, "ota5t.spice")))

    def test_import_unsaved_then_save(self):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("ota5t")
        s = session.Session()
        old = os.environ.pop("PDK", None)
        try:
            with self.assertRaises(ValueError):          # a technology sdl has no rule table for
                s.import_netlist(ly, top, os.path.join(OTA, "ota5t.spice"), technology="sg13g2")
        finally:
            if old is not None:
                os.environ["PDK"] = old
        rep = s.import_netlist(ly, top, os.path.join(OTA, "ota5t.spice"), technology="sky130A")
        self.assertEqual(rep["added"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
        res = s.check(ly, top)                          # unsaved: the link lives in the session
        # unrouted, nf 2: even single-device nets (the gates) have two terminals apart
        self.assertEqual(sorted(res.opens), ["N1", "TAIL", "VBIAS", "VDD", "VINN", "VINP", "VOUT", "VSS"])
        gds = os.path.join(self.work, "new.gds")
        ly.write(gds)
        self.assertEqual(s.save(ly, gds), gds + ".sdl.json")
        self.assertEqual(sorted(importer.read_sidecar(gds + ".sdl.json")["instances"]), rep["added"])

    def test_eco(self):
        import klayout.db as db
        gds = os.path.join(self.work, "ota5t.gds")
        shutil.copy(os.path.join(OTA, "ota5t.gds"), gds)
        shutil.copy(os.path.join(OTA, "ota5t.gds.sdl.json"), gds + ".sdl.json")
        with open(os.path.join(OTA, "ota5t.spice")) as f:
            renamed = re.sub(r"\bN1\b", "NMIR", f.read())
        new = os.path.join(self.work, "ota5t_renamed.spice")
        with open(new, "w") as f:
            f.write(renamed)
        ly = db.Layout()
        ly.read(gds)
        s = session.Session()
        rep = s.update(ly, ly.cell("ota5t"), new, gds)
        self.assertEqual(rep["renamed"], {"N1": "NMIR"})
        self.assertTrue(s.check(ly, ly.cell("ota5t"), gds).clean)
        self.assertIn("NMIR", str(importer.read_sidecar(gds + ".sdl.json")["instances"]))    # the link follows


if __name__ == "__main__":
    unittest.main()
