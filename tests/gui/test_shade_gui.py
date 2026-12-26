"""The see-through shading in the GUI under Xvfb (RTE-23, tests/gui/shade_gui.py): every point in the area where a wire
may not go is tinted and none outside it, also after a zoom, a resize and on a dark background; the mouse goes through;
the menu item switches to the pattern in the middle of a wire; the pattern takes over after an error or where KLayout's
drawing area is not found; and KLayout goes on after a layout is closed, and quits, with the shading on the screen.

    python3 -m unittest tests.gui.test_shade_gui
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
class TestShadeGui(unittest.TestCase):
    def walk(self, **more):
        work = tempfile.mkdtemp(prefix="kt_shade_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        p = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24", "klayout", "-nc", "-e", "-rm",
                            os.path.join(HERE, "shade_gui.py")],
                           env=klayout_env(work, SHADE_OUT=out, PDK="sky130A", **more), capture_output=True, text=True,
                           timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("exception", notes, notes.get("exception"))
        self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-2000:])
        return notes

    def lies_right(self, notes):
        for step, (inside, outside, wrong) in notes["lies"].items():
            self.assertGreater(min(inside, outside), 40, step)
            self.assertEqual(wrong, 0, step)
        self.assertEqual(list(notes["lies"]), ["start", "zoomed", "resized", "dark"])

    def test_see_through(self):
        notes, tint = self.walk(), [["Tint"], [True]]
        self.assertEqual(notes["wire"], tint)
        self.assertTrue(notes["mouse"])
        self.lies_right(notes)
        self.assertEqual((notes["title"], notes["checked"]), ("See-through shading", True))
        self.assertEqual(notes["off"], [["Marker"], [False], "false", True])
        self.assertEqual(notes["on"], tint + ["true", True])
        self.assertEqual(notes["error"], [["Marker"], [False], "RuntimeError: no"])
        self.assertEqual(notes["after the error"], [["Marker"], [False]])
        self.assertEqual(notes["tried again"], tint)
        self.assertEqual(notes["ended"], [[], [False]])
        self.assertEqual(notes["no canvas"], [["Marker"], []])
        self.assertEqual(notes["next layout"], tint)

    def test_high_resolution_screen(self):
        """Two pixels of the screen to one of Qt's."""
        self.lies_right(self.walk(QT_SCALE_FACTOR="2"))


if __name__ == "__main__":
    unittest.main()
