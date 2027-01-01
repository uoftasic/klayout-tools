"""Per-instance power device choice (roadmap SCH-2) on the buck stage: each switch drawn as the device map's
Magic MOS (its m copies), one PWR_FINGER, or one HW_FET waffle, changed through the link's overrides and an
update. A changed device is replaced where it was; changing it back puts it where it started.

    python3 -m unittest tests.schematic.test_device_choice
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

BUCK = os.path.join(REPO, "designs", "buck", "sky130A", "buck_hw.spice")


class TestRows(unittest.TestCase):
    def test_rows_and_overrides(self):
        from klayout_tools.power import choice
        from klayout_tools.schematic import netlist
        c = netlist.read_file(BUCK)
        rows = {r["name"]: r for r in choice.device_rows(c, "sky130A")}
        self.assertEqual(rows["XMPH"]["allowed"], ["standard", "finger", "waffle"])
        self.assertEqual(rows["XMPH"]["kind"], "standard")
        self.assertAlmostEqual(rows["XMPH"]["W"], 2000.0)
        self.assertTrue(rows["XMNL"]["body_on_source"])
        ov = choice.overrides_for(list(rows.values()), {"XMPH": "finger"})
        self.assertEqual(ov["XMPH"]["cell"], "PWR_FINGER")
        again = {r["name"]: r for r in choice.device_rows(c, "sky130A", ov)}
        self.assertEqual(again["XMPH"]["kind"], "finger")
        self.assertEqual(choice.overrides_for(list(again.values()), {"XMPH": "standard"}, ov), {})
        self.assertEqual(choice.device_rows(c, "gf180mcuD"), [])
        self.assertEqual(choice.suggested_kind(rows["XMPH"]), "finger")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestChange(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools.power import pcell
        kmp.register("sky130A")
        pcell.register()
        cls.work = tempfile.mkdtemp(prefix="choice_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _no_overlap(self, insts):
        boxes = sorted((n, i.dbbox()) for n, i in insts.items())
        for k, (n, a) in enumerate(boxes):
            for m, b in boxes[k + 1:]:
                self.assertFalse(a.overlaps(b), (n, m))

    def test_standard_finger_waffle_and_back(self):
        import klayout.db as db
        from klayout_tools.power import choice
        from klayout_tools.schematic import importer
        from klayout_tools.schematic.session import Session
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("buck")
        s = Session()
        path = os.path.join(self.work, "buck.gds")
        s.import_netlist(ly, top, BUCK, path, pdk="sky130A")
        names = set(importer.instances_by_name(top))
        self.assertIn("XMNL#1", names)

        def change(kinds):
            rows = choice.device_rows(s.circuit(ly, top, path), "sky130A", s.overrides(ly, top, path))
            return s.set_overrides(ly, top, choice.overrides_for(rows, kinds, s.overrides(ly, top, path)), path)

        rep = change({"XMPH": "finger", "XMNL": "finger"})
        self.assertEqual(rep["replaced"], ["XMNL", "XMPH"])
        insts = importer.instances_by_name(top)
        self._no_overlap(insts)
        self.assertFalse([n for n in insts if n.startswith(("XMNL#", "XMPH#"))])
        self.assertEqual(insts["XMNL"].cell.basic_name(), "PWR_FINGER")
        finger_at = insts["XMNL"].dcplx_trans

        rep = change({"XMNL": "waffle"})
        self.assertEqual(rep["replaced"], ["XMNL"])
        insts = importer.instances_by_name(top)
        self.assertEqual(insts["XMNL"].cell.basic_name(), "HW_FET")
        self.assertEqual(insts["XMPH"].cell.basic_name(), "PWR_FINGER")
        self._no_overlap(insts)

        rep = change({"XMNL": "finger"})
        self.assertEqual(importer.instances_by_name(top)["XMNL"].dcplx_trans, finger_at)
        self.assertFalse(s.check(ly, top, path).shorts)

        rep = change({"XMNL": "standard", "XMPH": "standard"})
        names_back = set(importer.instances_by_name(top))
        self.assertEqual(names_back, names)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic, ngspice and sky130A")
class TestExit(unittest.TestCase):
    """SCH-2's exit check: the choice the dialog makes for the buck (high side a finger, low side a waffle) is
    exactly the overrides of the routed reference layout (``designs/buck/layout.py --waffle``), which
    ``test_buck_layout.TestBuckWaffleLayout`` holds to DRC in both decks and LVS in both engines; and each
    choice's Ron is reported. Changing back is ``TestChange``. A few minutes the first time (the waffle is built
    by Magic, then cached)."""

    def test_same_as_reference_and_ron(self):
        import importlib.util
        import klayout_magic_pcells as kmp
        from klayout_tools.power import choice
        from klayout_tools.schematic import netlist
        kmp.register("sky130A")
        spec = importlib.util.spec_from_file_location("buck_layout", os.path.join(REPO, "designs", "buck",
                                                                                   "layout.py"))
        layout = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(layout)
        rows = choice.device_rows(netlist.read_file(BUCK), "sky130A")
        got = choice.overrides_for(rows, {"XMPH": "finger", "XMNL": "waffle"})
        want = layout.waffle_overrides()
        for name in ("XMPH", "XMNL"):
            for key in ("library", "cell", "terminals", "params", "fixed"):
                self.assertEqual(got[name][key], want[name][key], (name, key))
        by_name = {r["name"]: r for r in rows}
        std = choice.ron(by_name["XMNL"], "standard")
        finger = choice.ron(by_name["XMNL"], "finger")
        waffle = choice.ron(by_name["XMNL"], "waffle")
        self.assertIsNone(std["R_metal"])
        self.assertAlmostEqual(finger["R_ch"], std["R_ch"])
        for r in (finger, waffle):
            self.assertGreater(r["Ron"], std["Ron"])
            self.assertLess(r["Ron"], 2 * std["Ron"])
            self.assertAlmostEqual(r["Ron"], r["R_ch"] + r["R_metal"] + r["R_contacts"])


if __name__ == "__main__":
    unittest.main()
