"""Net rules in KLayout (RTE-7, tests/gui/rules_gui.py): the Net rules dialog writes the constraint file, Route all and
the Route tool follow it, and a file with mistakes routes nothing.

    python3 -m unittest tests.gui.test_rules_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import HAVE_MAGIC, REPO

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestRulesGui(unittest.TestCase):
    def test_rules(self):
        work = tempfile.mkdtemp(prefix="kt_rules_")
        try:
            netlist, out = os.path.join(work, "ota5t.spice"), os.path.join(work, "out.json")
            shutil.copy(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice"), netlist)
            env = klayout_env(work, OUT=out, NETLIST=netlist, PDK="sky130A", KMP_PDKS="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "rules_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                got = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", got, got.get("error"))
        self.assertTrue(got["action"])
        self.assertTrue({"VDD", "VSS", "VOUT"} <= set(got["nets"]))
        self.assertEqual(got["row"], ["power", "VDD, VSS", "", "", ""])
        self.assertIn("width must be a positive number", got["bad"][0])
        self.assertFalse(got["bad"][1])
        self.assertIn("a new file", got["good"][0])
        self.assertTrue(got["good"][1])
        self.assertIn("NOPE: no net", got["strange"][0])
        self.assertFalse(got["strange"][1])
        self.assertTrue(got["no_file_yet"] and got["saved"])
        self.assertIn("power: {nets: [VDD, VSS], width: 2.0, vias: 4}", got["file"])
        self.assertEqual(got["again"], ["power", "VDD, VSS", "2", "", "4"])
        self.assertEqual((got["meanwhile"][0], got["meanwhile"][2:]), (False, [True, True]))
        self.assertIn("changed in the meantime", got["meanwhile"][1])
        self.assertEqual(got["failed"], [])
        self.assertEqual(got["widths"], [["VDD", 2.0], ["VSS", 2.0]])
        self.assertTrue(got["thin_others"] and got["clean"] and got["undone"])
        self.assertIn("for lack of room: V", got["report"])
        rule, before, steps = got["hand_VDD"]
        self.assertEqual(rule, 2.0)
        self.assertIn(2.0, [before] + steps)
        self.assertIsNone(got["hand_VINP"][0])
        self.assertLess(got["hand_VINP"][1], 0.3)
        self.assertEqual(got["broken"], [True, True, True, True])


if __name__ == "__main__":
    unittest.main()
