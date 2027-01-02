"""The Trunk tool in KLayout (RTE-7, tests/gui/trunk_gui.py): two clicks draw a supply line and join its pins, in one
undo step; Shift+click joins the pins of a wire that is there.

    python3 -m unittest tests.gui.test_trunk_gui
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
class TestTrunkGui(unittest.TestCase):
    def test_trunk(self):
        work = tempfile.mkdtemp(prefix="kt_trunk_")
        try:
            netlist, out = os.path.join(work, "ota5t.spice"), os.path.join(work, "out.json")
            shutil.copy(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice"), netlist)
            env = klayout_env(work, OUT=out, NETLIST=netlist, PDK="sky130A", KMP_PDKS="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "trunk_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                got = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", got, got.get("error"))
        self.assertTrue(got["mode"])
        self.assertEqual(got["asked"], [["VDD", "VSS"], 0, "VDD"])      # the nets with a width first
        self.assertEqual(got["preview"], ["met3", 2.0, True, [], True])
        self.assertEqual(got["metal 4"], "met4")
        self.assertEqual(got["metal 6"], ["Trunk: there is no metal 6", 4])
        self.assertEqual(got["wider"], ["met3", 3.0])
        self.assertEqual(got["narrower"], 2.0)
        self.assertEqual(got["cancelled"], [True, 0, True, "VDD"])
        self.assertEqual(got["drawn"][:2], [True, True])
        self.assertRegex(got["drawn"][2], r"^Trunk of VDD: 24.0 um long, \d taps")
        self.assertEqual(got["open after"], [False, True])
        self.assertEqual(got["blocked"], [True, True])
        self.assertEqual(got["refused"], [True, True])
        self.assertTrue(got["undone"] and got["redone"])
        self.assertEqual(got["from metal"], "VDD")
        self.assertRegex(got["tapped"][0], r"^Trunk of VSS: wire as it was, \d taps")
        self.assertFalse(got["tapped"][1])
        self.assertIn("every pin is joined already", got["again"])
        self.assertTrue(got["left"])


if __name__ == "__main__":
    unittest.main()
