"""Undo after two moves with Move with routing, and Esc after a pick, in the KLayout GUI under Xvfb
(tests/gui/move_undo_gui.py).

    python3 -m unittest tests.gui.test_move_undo_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO
from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestMoveUndoGui(unittest.TestCase):
    def test_every_move_undoes(self):
        work = tempfile.mkdtemp(prefix="kt_undo_")
        try:
            src = os.path.join(REPO, "designs", "ota5t", "sky130A")
            for name in ("ota5t.gds", "ota5t.gds.kt.json", "ota5t.spice"):
                shutil.copy(os.path.join(src, name), work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, UNDO_OUT=out, UNDO_GDS=os.path.join(work, "ota5t.gds"), PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "move_undo_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["moved"], [True, True])
            self.assertEqual(notes["dither"], {"move": [1], "drag": 1})
            self.assertTrue(notes["tapeout"])
            self.assertEqual(notes["blocked"]["unchanged"], True)
            self.assertEqual(notes["blocked"]["still_picked"], True)
            self.assertTrue(notes["cached_refusal"])
            self.assertEqual(notes["nudge_deferred"], [True, True])    # no plan on the UI thread per key press
            # Esc after a pick leaves the layout and the undo history as they were
            self.assertEqual(notes["cancel"], {"adopted": True, "tags_back": True, "no_undo": True, "same": True})
            self.assertEqual(notes["away"], [])          # two undos: the blocked move added no undo step
            # and the adoption of the wiring went with the first move's undo step
            self.assertEqual(notes["undone"], {"tags_back": True, "no_undo": True})
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
