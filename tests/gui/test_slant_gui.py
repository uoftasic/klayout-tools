"""45 degree bends in the Route tool, switched on and off with A, in the GUI under Xvfb (RTE-20,
tests/gui/slant_gui.py).

    python3 -m unittest tests.gui.test_slant_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
RIGHT, SLANTED = "90 degree bends", "45 degree bends"


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestSlantGui(unittest.TestCase):
    def test_switched_with_a(self):
        work = tempfile.mkdtemp(prefix="kt_slant_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, SLANT_OUT=out, PDK="sky130A", SLANT_PNG=os.environ.get("SLANT_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "slant_gui.py")],
                           env=env, capture_output=True, text=True, timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertFalse(notes["default"])
        # the status line, and the number of 45 degree steps (0.05 um each) of the preview
        self.assertEqual(notes["right angles"], [RIGHT, 0])
        self.assertEqual((notes["slanted"], notes["corner"]), ([SLANTED, 50], "2.5,0.5"))
        self.assertEqual((notes["flipped"], notes["stretch first"]), ([SLANTED, 50], True))
        self.assertEqual(notes["drawn"], [3, False])
        self.assertEqual(notes["li"], [RIGHT + " (all li allows)", 0])
        self.assertEqual(notes["met1 again"], [SLANTED, 20])
        self.assertEqual(notes["undone"], [2, True])                        # one step
        self.assertEqual(notes["next wire"], [SLANTED, 30])                 # as the last one, after another tool
        self.assertEqual(notes["off"], [False, RIGHT, 0])
        self.assertEqual(notes["wire after"], [RIGHT, 0])


if __name__ == "__main__":
    unittest.main()
