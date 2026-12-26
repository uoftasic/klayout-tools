"""V and Shift+V in the Route tool, pressed as keys, in the GUI under Xvfb (RTE-18, tests/gui/via_key_gui.py).

    python3 -m unittest tests.gui.test_via_key_gui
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


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestViaKeyGui(unittest.TestCase):
    def test_v_and_shift_v(self):
        work = tempfile.mkdtemp(prefix="kt_via_key_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, VIA_OUT=out, PDK="sky130A", VIA_PNG=os.environ.get("VIA_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "via_key_gui.py")],
                           env=env, capture_output=True, text=True, timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        start = [1, 0, 1, 0]                                    # met1, via, met2, met3: what is there before
        self.assertEqual(notes["no wire"], {"shapes": start, "layer": None, "legs": None, "at": None})
        self.assertEqual((notes["start"]["shapes"], notes["start"]["layer"]), (start, "met1"))
        up, down = notes["up"], notes["down"]
        self.assertEqual((up["layer"], up["legs"], up["at"]), ("met2", 1, "5,0.5"))
        self.assertEqual((down["layer"], down["legs"], down["at"]), ("met1", 2, "5,3"))
        self.assertEqual((up["shapes"][1], down["shapes"][1]), (1, 2))              # a via each
        self.assertEqual(notes["refused"], [["Route: no via placed, no room for a via here: it would touch met2 of "
                                             "another net"], down])
        self.assertEqual(notes["refused below"], [["Route: no via placed, no routing layer below li"], down["shapes"]])
        self.assertEqual(notes["back"], up)                                         # the leg and its via
        self.assertEqual((notes["undone"], notes["undone twice"]), (up["shapes"], start))


if __name__ == "__main__":
    unittest.main()
