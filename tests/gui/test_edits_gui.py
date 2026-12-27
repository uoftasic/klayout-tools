"""Live DRC and Live connectivity look at an edit when it is made, not on their next poll, in the GUI under Xvfb (VER-1,
core.edits, tests/gui/edits_gui.py).

    python3 -m unittest tests.gui.test_edits_gui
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
GAP = ["met1 space < 0.14"]


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestEditsGui(unittest.TestCase):
    def test_told_at_once(self):
        work = tempfile.mkdtemp(prefix="kt_edits_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "edits_gui.py")],
                           env=klayout_env(work, EDITS_OUT=out, PDK="sky130A"), capture_output=True, text=True,
                           timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        for edit, rules, shapes in (("drawn", GAP, 2), ("moved", [], 2), ("undone", GAP, 2), ("deleted", [], 1)):
            with self.subTest(edit):                            # one check each; the deck waits for a quiet poll
                self.assertEqual(notes[edit], {"rules": rules, "checks": 1, "decks": 0, "shapes": shapes})
        # a script's edit is told by nobody: the next poll finds it
        self.assertEqual((notes["script"]["rules"], notes["script"]["checks"]), ([], 0))
        self.assertEqual(notes["polled"]["rules"], GAP)
        # a leg of the Route tool, and the tool's own check at the end of the wire is not done twice
        self.assertEqual((notes["routed"]["shapes"], notes["routed"]["looked"], notes["routed"]["checks"]), (3, 1, 1))
        self.assertEqual(notes["wire ended"]["checks"], 1)
        # a check asked for while live connectivity is paused stays until the next edit
        self.assertEqual(notes["paused"], {"paused": True, "kept": True})
        self.assertEqual((notes["live off"]["looked"], notes["live off"]["checks"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
