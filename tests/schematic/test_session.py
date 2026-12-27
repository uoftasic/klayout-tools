"""sdl.session: the steps behind Tools > Schematic-driven layout, headless.

    python3 -m unittest tests.schematic.test_session
"""

import os
import re
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools.schematic import importer, session  # noqa: E402

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")


class TestReportText(unittest.TestCase):
    def test_report_text(self):
        self.assertEqual(session.report_text({}), "nothing changed")
        t = session.report_text({"added": ["XM6"], "renamed": {"N1": "NMIR"},
                                 "changed_params": {"XM1": {"w": (2.0, 3.0)}}})
        self.assertEqual(t.splitlines(), ["added: XM6", "renamed nets: N1 -> NMIR", "parameters: XM1 w 2 -> 3"])
        self.assertEqual(session.report_text({"cautions": {"XM2": "no drain contacts"}}),
                         "placed, but the PDK's cell has a problem: XM2: no drain contacts")

    def test_parameters_that_are_new_or_not_numbers(self):
        # an ECO's changed_params hold (None, new) for a parameter the device did not have, and strings for
        # values such as a device name; the report is written after the ECO is committed, so it must not raise
        t = session.report_text({"changed_params": {"XM1": {"W": (None, 10.0), "device": (None, "pfet_01v8"),
                                                            "l": (0.5, 0.15), "model": ("a", "b")}}})
        self.assertEqual(t, "parameters: XM1 W none -> 10, device none -> pfet_01v8, l 0.5 -> 0.15, model a -> b")


class TestLinkPaths(unittest.TestCase):
    def test_save_as_to_another_folder_keeps_the_schematic(self):
        import klayout.db as db
        root = tempfile.mkdtemp(prefix="sdl_link_")
        self.addCleanup(shutil.rmtree, root, True)
        a, b = os.path.join(root, "A"), os.path.join(root, "B", "sub")
        os.makedirs(a)
        os.makedirs(b)
        spice = os.path.join(a, "ota.spice")
        with open(spice, "w") as f:
            f.write(".subckt ota a b\n.ends\n")
        sc = {"format": importer.FORMAT, "pdk": "sky130A", "top": "TOP", "ports": [], "instances": {},
              "source": {"path": spice, "sha256": "x"}}
        importer.write_sidecar(sc, os.path.join(a, "x.gds.kt.json"))
        self.assertEqual(sidecar.read(os.path.join(a, "x.gds.kt.json"))["source"]["path"], "ota.spice")
        self.assertEqual(importer.read_sidecar(os.path.join(a, "x.gds.kt.json"))["source"]["path"], spice)
        ly = db.Layout()
        ly.create_cell("TOP")
        s = session.Session(write_on_change=False)
        self.assertEqual(s.schematic(ly, os.path.join(a, "x.gds")), spice)
        s.save(ly, os.path.join(b, "x.gds"))
        self.assertEqual(sidecar.read(os.path.join(b, "x.gds.kt.json"))["source"]["path"],
                         os.path.relpath(spice, b))
        self.assertEqual(s.schematic(ly, os.path.join(b, "x.gds")), spice)
        self.assertEqual(importer.read_sidecar(os.path.join(b, "x.gds.kt.json"))["source"]["path"], spice)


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
        shutil.copy(os.path.join(OTA, "ota5t.gds.kt.json"), sidecar.path(gds))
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
        self.assertEqual(s.save(ly, gds), sidecar.path(gds))
        self.assertEqual(sorted(importer.read_sidecar(sidecar.path(gds))["instances"]), rep["added"])

    def test_eco(self):
        import klayout.db as db
        gds = os.path.join(self.work, "ota5t.gds")
        shutil.copy(os.path.join(OTA, "ota5t.gds"), gds)
        shutil.copy(os.path.join(OTA, "ota5t.gds.kt.json"), sidecar.path(gds))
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
        self.assertIn("NMIR", str(importer.read_sidecar(sidecar.path(gds))["instances"]))    # the link follows

    def test_replaced_device_is_not_a_parameter_change(self):
        # a resistor changed to another model is replaced by another cell; its old and new parameters are not
        # comparable (W appears, "device" is a string), so it is reported as replaced only, and the report reads
        import klayout.db as db
        a, b = os.path.join(self.work, "a.spice"), os.path.join(self.work, "b.spice")
        with open(a, "w") as f:
            f.write(".subckt t p n vss\nXR1 p n vss sky130_fd_pr__res_high_po_0p35 L=10 mult=1 m=1\n.ends\n")
        with open(b, "w") as f:
            f.write(".subckt t p n vss\nXR1 p n vss sky130_fd_pr__res_generic_po W=1 L=10 mult=1 m=1\n.ends\n")
        ly = db.Layout()
        top = ly.create_cell("t")
        gds = os.path.join(self.work, "t.gds")
        s = session.Session()
        self.assertEqual(s.import_netlist(ly, top, a, path=gds, technology="sky130A")["added"], ["XR1"])
        rep = s.update(ly, top, b, path=gds)
        self.assertEqual(rep["replaced"], ["XR1"])
        self.assertNotIn("XR1", rep["changed_params"])
        text = session.report_text(rep)
        self.assertIn("replaced (another cell, placed where it was): XR1", text)
        self.assertNotIn("parameters:", text)

    def test_failed_update_changes_nothing(self):
        # XR1 changes model (replaced: its old instance is deleted) and XR2 changes L, but XR1's new PCell is in no
        # library: the update raises before it deletes or changes anything, so the GUI's transaction is empty
        from unittest import mock
        import klayout.db as db
        a, b = os.path.join(self.work, "a.spice"), os.path.join(self.work, "b.spice")
        with open(a, "w") as f:
            f.write(".subckt t p n vss\nXR1 p n vss sky130_fd_pr__res_high_po_0p35 L=10 mult=1 m=1\n"
                    "XR2 p n vss sky130_fd_pr__res_high_po_0p35 L=10 mult=1 m=1\n.ends\n")
        with open(b, "w") as f:
            f.write(".subckt t p n vss\nXR1 p n vss sky130_fd_pr__res_generic_po W=1 L=10 mult=1 m=1\n"
                    "XR2 p n vss sky130_fd_pr__res_high_po_0p35 L=12 mult=1 m=1\n.ends\n")
        ly = db.Layout()
        top = ly.create_cell("t")
        gds = os.path.join(self.work, "t.gds")
        s = session.Session()
        s.import_netlist(ly, top, a, path=gds, technology="sky130A")

        def state():
            return sorted((importer.instance_name(i), i.cell.name, i.dbbox().to_s(),
                           str(sorted(i.pcell_parameters_by_name().items()))) for i in top.each_inst())
        before = state()
        plan = importer.plan

        def missing_library(*args, **kw):
            want, unmapped = plan(*args, **kw)
            want["XR1"] = dict(want["XR1"], library="no_such_library")
            return want, unmapped
        with mock.patch.object(importer, "plan", missing_library):
            with self.assertRaisesRegex(RuntimeError, "no_such_library has no PCell"):
                s.update(ly, top, b, path=gds)
        self.assertEqual(state(), before)
        self.assertEqual(sorted(s.update(ly, top, b, path=gds)["replaced"]), ["XR1"])     # and then it works


if __name__ == "__main__":
    unittest.main()
