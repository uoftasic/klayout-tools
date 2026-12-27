"""A device dragged with Move Routed shows its shapes and flight lines, and stops at the smallest spacing or in line
with its neighbours, in the GUI under Xvfb (RTE-19, tests/gui/guides_gui.py).

    python3 -m unittest tests.gui.test_guides_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env, test_abut_gui
from tests.power._util import HAVE_MAGIC, REPO

HERE = os.path.dirname(os.path.abspath(__file__))
OTA = os.path.join(REPO, "designs", "ota_miller", "sky130A", "ota_miller.gds")
STEP_MS = 60        # the median of a mouse step with its painting; 6-8 ms measured


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(test_abut_gui.SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestGuidesGui(unittest.TestCase):
    def test_drag_shows_and_snaps(self):
        work = tempfile.mkdtemp(prefix="kt_guides_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        gds, out = test_abut_gui.fixture(work), os.path.join(work, "notes.json")
        for end in ("", ".kt.json"):
            shutil.copy(OTA + end, work)
        env = klayout_env(work, GUIDES_OUT=out, GUIDES_GDS=gds, GUIDES_OTA=os.path.join(work, "ota_miller.gds"),
                          GUIDES_PNG=os.environ.get("GUIDES_PNG", ""), PDK="sky130A")
        p = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24", "klayout", "-nc", "-e", "-rm",
                            os.path.join(HERE, "guides_gui.py")], env=env, capture_output=True, text=True, timeout=300)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))

        # the box and shapes of XM2, and its flight lines with one end moved, without another check
        count, box_first, inside = notes["body"]
        self.assertGreater(count, 5)
        self.assertEqual((box_first, inside), (True, True))
        lines = notes["lines"]
        by = notes["shown"]["at"]
        self.assertEqual(len(lines["before"]), 4)
        for (net, ends), before, moved in zip(lines["ends"], lines["before"], lines["moved"]):
            part = ends.count("XM2") / 2                    # the middle of a line, where its label is
            for k in (0, 1):
                self.assertAlmostEqual(moved[1 + k], before[1 + k] + part * by[k], delta=0.002, msg=net)
        self.assertEqual((lines["checks"], lines["back"]), (0, lines["before"]))
        self.assertTrue(notes["cancelled"])

        # XM3 above XM1: the smallest spacing on y and in line on x, both drawn with their text
        near = notes["near"]
        self.assertEqual([h[:2] for h in near["holds"]], [["space", 1], ["align", 0]])
        self.assertRegex(near["holds"][0][2], r"^\w+ space 0\.\d\d to XM1$")
        self.assertEqual(near["holds"][1][2], "left edges in line with XM1")
        self.assertEqual(near["markers"], 4)
        for got, want in zip(near["off"], (-4, -5)):            # pixels, to within one of the mouse
            self.assertAlmostEqual(got, want, delta=1.5)
        self.assertEqual((near["refused"], near["placed"], near["new_errors"]), ([], near["at"], []))
        self.assertTrue(near["undone"])
        # Ctrl: where the mouse is, and nothing drawn; an arrow key leaves what held it
        ctrl = notes["ctrl"]
        self.assertEqual((ctrl["holds"], ctrl["markers"], ctrl["placed"]), ([], 0, ctrl["at"]))
        self.assertLess(max(map(abs, ctrl["off"])), 1.5)
        self.assertEqual(notes["arrow"], [5, 0])
        for name, (median, _, _) in notes["steps"].items():
            self.assertLess(median, STEP_MS, (name, notes["steps"]))


if __name__ == "__main__":
    unittest.main()
