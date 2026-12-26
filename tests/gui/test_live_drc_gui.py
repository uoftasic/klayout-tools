"""Live DRC's tier-0 entries and labels say what was measured, in the GUI under Xvfb (VER-1,
tests/gui/live_drc_gui.py).

    python3 -m unittest tests.gui.test_live_drc_gui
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
class TestLiveDrcGui(unittest.TestCase):
    def test_measured_values(self):
        work = tempfile.mkdtemp(prefix="kt_live_drc_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, DRC_OUT=out, PDK="sky130A", DRC_PNG=os.environ.get("DRC_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "live_drc_gui.py")],
                           env=env, capture_output=True, text=True, timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        for look, text, n in (("side", "met1 space 0.10 (min 0.14)", 1), ("corner", "met1 space 0.099 (min 0.14)", 2)):
            with self.subTest(look):
                # the category is the rule alone, the same from check to check; the value is in the entry
                self.assertEqual(notes[look]["entries"], [["T0 met1 space < 0.14", [text]]] * n)
                self.assertIn(text, notes[look]["shown"])
                self.assertGreater(notes[look]["labels"], 0)
        self.assertEqual(notes["clean"], {"entries": [], "labels": 0, "shown": []})


if __name__ == "__main__":
    unittest.main()
