"""Move Routed with the mouse: a transistor jumps onto the strip it can share, a row moves as one, Shift takes one
device out (PLC-3, tests/gui/snap_gui.py), under Xvfb.

    python3 -m unittest tests.gui.test_snap_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env, test_abut_gui
from tests.power._util import HAVE_MAGIC

HERE = os.path.dirname(os.path.abspath(__file__))


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(test_abut_gui.SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestSnapGui(unittest.TestCase):
    def test_drag_beside_and_row(self):
        work = tempfile.mkdtemp(prefix="kt_snap_gui_")
        try:
            gds = test_abut_gui.fixture(work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, SNAP_OUT=out, SNAP_GDS=gds, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "snap_gui.py")],
                               env=env, capture_output=True, text=True, timeout=600)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            far, near, third, row, alone = (notes[k] for k in ("far", "near", "third", "row", "alone"))
            self.assertEqual([d["refused"] for d in (far, near, third, row, alone)], [[]] * 5)
            # the flight lines are carried from where the device is, also after an undo the check hasn't seen
            self.assertEqual([d["lines"] for d in (far, near, third, row, alone)], [True] * 5)
            self.assertEqual((far["snap"], far["records"], far["undone"]), (None, [], True))
            self.assertEqual(near["snap"], "XM2 shares X1 with XM1")
            self.assertGreaterEqual(near["markers"], 2)                 # the strip and its text
            self.assertEqual(near["records"], [["XM1", "XM2"]])
            for got, want in zip(near["pulled"], (-7, 8)):       # pixels, to within one of the mouse
                self.assertAlmostEqual(got, want, delta=2)
            self.assertNotIn("X1", near["open"])
            self.assertEqual(near["broken"], 0)
            self.assertEqual(near["undone"], [True, []])
            self.assertEqual(third["snap"], "XM3 shares X2 with XM2")
            self.assertEqual(third["records"], [["XM1", "XM2"], ["XM2", "XM3"]])
            self.assertFalse({"X1", "X2"} & set(third["open"]))
            self.assertEqual(row["moving"], ["XM1", "XM2", "XM3"])
            self.assertEqual(sorted(row["moved"]), ["XM1", "XM2", "XM3"])
            self.assertEqual(len({tuple(d) for d in row["moved"].values()}), 1)
            self.assertEqual((len(row["records"]), row["broken"], row["undone"]), (2, 0, True))
            self.assertEqual((alone["moving"], alone["moved"]), (["XM3"], ["XM3"]))
            self.assertEqual((alone["records"], alone["broken"]), ([["XM1", "XM2"]], 0))
            self.assertEqual(alone["undone"], [True, [["XM1", "XM2"], ["XM2", "XM3"]]])
            short = notes["short"]
            self.assertEqual((short["snap"], short["moved"], short["picked"]), (None, [], "XM2"))
            self.assertRegex(short["said"], "facing gate contacts are too close.*overlap another instance")
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
