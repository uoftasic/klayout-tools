"""Layout limits in KLayout (TPO-1): the form, undo, Place cell's list, the generators, the quick check, and the
sidecar of a layout without a schematic (tests/gui/limits_gui.py).

    python3 -m unittest tests.gui.test_limits_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

import klayout.db as db
from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
LIMITS = {"top_metal": "met3", "forbid": ["HW_FET", "*cap_mim*"]}


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestLimitsGui(unittest.TestCase):
    def test_limits(self):
        work = tempfile.mkdtemp(prefix="kt_limits_")
        try:
            gds, out = os.path.join(work, "top.gds"), os.path.join(work, "out.json")
            ly = db.Layout()
            ly.dbu = 0.001
            ly.create_cell("top").shapes(ly.layer(71, 20)).insert(db.DBox(0, 0, 10, 10))       # met4
            ly.write(gds)
            env = klayout_env(work, OUT=out, GDS=gds, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "limits_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                got = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", got, got.get("error"))
        self.assertTrue(got["action"])
        self.assertEqual(got["empty"], [None, []])
        self.assertEqual(got["set"], LIMITS)
        self.assertEqual(got["again"], ["met3", LIMITS["forbid"]])
        self.assertTrue(got["dirty"])                       # so that saving writes the sidecar
        self.assertEqual((got["undone"], got["redone"]), ({}, LIMITS))
        self.assertEqual(set(got["cells_before"]) - set(got["cells_after"]), {"HW_FET"})
        self.assertEqual(got["marks"], ["limits: met4 above met3"])
        self.assertEqual(got["form"]["met3"], "")
        self.assertIn("highest metal", got["form"]["met4"])
        self.assertIn("highest metal", got["mesh"])
        self.assertEqual(got["wall_top"], "met3")
        self.assertEqual(got["saved"]["limits"], LIMITS)
        self.assertEqual(got["saved"]["cells"], {})
        self.assertEqual(got["reopened"], LIMITS)


if __name__ == "__main__":
    unittest.main()
