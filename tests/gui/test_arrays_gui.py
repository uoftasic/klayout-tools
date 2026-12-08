"""Matched arrays in the KLayout GUI under Xvfb (tests/gui/arrays_gui.py drives it): the matched 5T OTA
(designs/ota5t_cc) imported, its input pair made an array from the selection and its mirror from the constraint
file, each one undo step, split and made again, then routed by Route all and clean in Check connectivity.

    python3 -m unittest tests.gui.test_arrays_gui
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
SOURCE = os.path.join(REPO, "designs", "ota5t_cc", "sky130A")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and shutil.which("xschem") and os.path.isdir(SALT),
                     "needs klayout, Magic, xschem, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestArraysGui(unittest.TestCase):
    def test_arrays(self):
        work = tempfile.mkdtemp(prefix="kt_arrays_gui_")
        try:
            for f in ("ota5t_cc.sch", "ota5t_cc.constraints.yaml"):
                shutil.copy(os.path.join(SOURCE, f), work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, ARR_OUT=out, ARR_WORK=work, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "arrays_gui.py")],
                               env=env, capture_output=True, text=True, timeout=600)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            devices = ["XM1", "XM2", "XM3", "XM4", "XM5"]
            self.assertEqual(notes["imported"], devices)
            self.assertIn("A XM1, B XM2: 2/2 units of W 2 (nf 1), trunks over the units", notes["asked_pair"])
            self.assertEqual(notes["after_pair"], ["XM1+XM2", "XM3", "XM4", "XM5"])
            self.assertIn("XM3+XM4", notes["asked_constraints"])
            self.assertNotIn("XM1+XM2", notes["asked_constraints"])       # made already
            both = ["XM1+XM2", "XM3+XM4", "XM5"]
            self.assertEqual(notes["after_constraints"], both)
            self.assertEqual(notes["undo_1"], ["XM1+XM2", "XM3", "XM4", "XM5"])
            self.assertEqual(notes["undo_2"], devices)
            self.assertEqual(notes["redo"], both)
            self.assertEqual(notes["again"], both)
            self.assertEqual(notes["split_undone"], both)
            self.assertEqual(notes["split"], ["XM1", "XM2", "XM3+XM4", "XM5"])
            self.assertEqual(notes["remade"], both)
            self.assertTrue(notes["clean"], notes["after_route"])
            self.assertFalse([m for m in notes["constraints"] if "centroid" in m], notes["constraints"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
