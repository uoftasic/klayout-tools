"""The "Fill area with decaps…" dialog in KLayout (GEN-3, tests/gui/fill_gui.py): it starts from the last ruler, shows
what it would add and writes nothing until told, then adds to the sheet and the layout, one undo step.

    python3 -m unittest tests.gui.test_fill_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import REPO
from tests.schematic.test_sheet import have
from tests.schematic.test_xprobe import _free_port

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT) and have("sky130A"),
                     "needs klayout, xvfb-run, xschem and klayout-tools in ~/.klayout/salt")
class TestFillGui(unittest.TestCase):
    def test_fill(self):
        work = tempfile.mkdtemp(prefix="kt_fill_")
        try:
            sch, out = os.path.join(work, "ota5t.sch"), os.path.join(work, "out.json")
            shutil.copy(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.sch"), sch)
            env = klayout_env(work, OUT=out, SCH=sch, PDK="sky130A", KMP_PDKS="sky130A",
                              KT_XSCHEM_PORT=str(_free_port()))
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "fill_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                got = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", got, got.get("error"))
        self.assertTrue(got["action"] and got["unlinked"])
        self.assertEqual(got["without_ruler"], "The cell's outline")
        self.assertEqual(got["start"], ["The last ruler", "nfet_01v8", "VDD", "VSS"])
        self.assertGreaterEqual(got["rows"], 1)
        self.assertEqual(got["markers"], got["rows"])
        self.assertTrue(5 <= got["target"] < 8 < got["full"], got)
        self.assertIn("Adds 1 device between VDD and VSS to ota5t.sch", got["note"])
        self.assertTrue(got["short"].startswith("Only "), got["short"])
        self.assertIn("not a number", got["bad"][0])
        self.assertEqual(got["bad"][1:], [False, True])
        self.assertIn("both plates are on VDD", got["one_net"][0])
        self.assertFalse(got["one_net"][1])
        self.assertEqual(got["mim"][0], "20")
        self.assertIn("cap_mim_m3_1", got["mim"][1])
        self.assertTrue(got["only_looked"])
        none, errors, *same = got["failed"]
        self.assertEqual((none, same), (True, [True, True]))
        self.assertRegex(errors[0], r"(?s)schematic was not changed. broke.*Undo takes it back")
        self.assertEqual(sorted(got["added"]), got["after"])
        self.assertEqual(len(got["added"]), got["rows"])
        self.assertEqual(got["in_sheet"], [True, True])
        self.assertIn("flight lines", got["report"])
        self.assertEqual(got["cleared"], 0)
        self.assertEqual(got["checked"], [True, 0])
        self.assertTrue(got["undone"])
        self.assertEqual(got["redone"], got["after"])
        self.assertTrue(got["stale"][0])
        self.assertIn("Update from schematic first", got["stale"][1][-1])


if __name__ == "__main__":
    unittest.main()
