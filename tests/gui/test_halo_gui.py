"""The Route tool shades where a wire may not go, and grows the shading only when it changes, in the GUI under Xvfb
(RTE-1, tests/gui/halo_gui.py).

    python3 -m unittest tests.gui.test_halo_gui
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
MET1, MET2 = ["(3.875,-0.14;4.755,0.74)"], ["(2.86,1.86;5.14,3.14)"]


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestHaloGui(unittest.TestCase):
    def test_shading_follows_the_wire(self):
        work = tempfile.mkdtemp(prefix="kt_halo_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, HALO_OUT=out, PDK="sky130A", HALO_PNG=os.environ.get("HALO_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "halo_gui.py")],
                           env=env, capture_output=True, text=True, timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual(notes["before"], [0, 0, []])
        # pad c of the other net, not the wire's own pads a and b
        self.assertEqual(notes["start"], [1, 1, MET1])
        self.assertEqual(notes["moved"], [0, 1, MET1])                  # 30 mouse moves, nothing grown again
        self.assertEqual(notes["wall"][0], "met1 space 0.14 (min 0.14)")
        self.assertEqual(notes["at the wall"], [[3.875], "met1 space 0.14 (min 0.14)"])       # RTE-22
        self.assertEqual(notes["undone"], 0)
        self.assertIsNone(notes["open"])
        self.assertEqual(notes["met2"], [1, 1, MET2])
        self.assertEqual(notes["wider"][1:], [1, MET1])
        self.assertGreaterEqual(notes["wider"][0], 1)
        self.assertEqual(notes["corner"], [0, 1, MET1])
        self.assertEqual(notes["window"][0], 1)
        for end in ("ended", "cancelled"):
            self.assertEqual(notes[end], [0, 0, [], None], end)
        self.assertEqual(notes["again"], [1, 1, MET1])
        self.assertEqual(notes["other tool"], [0, None])


if __name__ == "__main__":
    unittest.main()
