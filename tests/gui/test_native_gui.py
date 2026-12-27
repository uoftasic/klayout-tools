"""KLayout's own drawing, Move, Partial and Instance tools shade where the shape may not go and tell the gaps that are
too small, and flight lines follow a moved device, in the GUI under Xvfb (RTE-21, tests/gui/native_gui.py).

    python3 -m unittest tests.gui.test_native_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import REPO

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
OTA = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")
NOTHING = {"gaps": [], "lines": 0, "shade": 0}
STEP_MS = 60        # the median of a mouse step with a device; 2 ms measured


def shown(shade, *gaps):
    return {"gaps": list(gaps), "lines": 2 * len(gaps), "shade": shade}


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestNativeGui(unittest.TestCase):
    def test_shown_while_editing(self):
        work = tempfile.mkdtemp(prefix="kt_native_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        for end in ("", ".kt.json"):
            shutil.copy(OTA + end, work)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, NATIVE_OUT=out, NATIVE_OTA=os.path.join(work, "ota5t.gds"),
                          NATIVE_PNG=os.environ.get("NATIVE_PNG", ""), PDK="sky130A")
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "native_gui.py")],
                           env=env, capture_output=True, text=True, timeout=240)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual(notes["errors"], [])

        # two metal 2 shapes at x = 0..1 and 3..4 um: both are shaded, unless the shape touches or is one of them
        for pdk, close, path in (("sky130A", "met2 space 0.10 (min 0.14)", ()),
                                 ("gf180mcuD", "metal2 space 0.10 (min 0.28)", ("metal2 space 0.15 (min 0.28)",))):
            for step, want in (
                    ("box, room", shown(2)), ("box, close", shown(2, close)), ("box, paint failed", ["Marker"]),
                    ("box, done", NOTHING), ("shapes", 3),
                    ("path, from the metal", shown(1)), ("path, close", shown(1, *path)),
                    ("path, cancelled", NOTHING),
                    ("move, its old place", shown(1)), ("move, close", shown(1, close)),
                    ("move, done", [NOTHING, "1.1"]),
                    ("partial, room", shown(1)), ("partial, close", shown(1, close)),
                    ("instance, room", shown(2)), ("instance, close", shown(2, close)),
                    ("switched off", [NOTHING, "false"]), ("switched on", "true"), ("zoomed out", NOTHING)):
                with self.subTest(pdk, step=step):
                    self.assertEqual(notes[pdk][step], want)
        self.assertEqual(notes["no pdk"], NOTHING)

        # the OTA with XM1's ground wire gone: its flight line has one end on XM1, and its label in the middle
        device = notes["device"]
        self.assertEqual(notes["ends"], [["VSS", [False, True]]])
        ((_, x, y),), ((_, to_x, to_y),) = device["before"], device["moved"]
        self.assertAlmostEqual(to_x - x, device["by"][0] / 2, delta=0.002)
        self.assertAlmostEqual(to_y - y, device["by"][1] / 2, delta=0.002)
        self.assertEqual(device["nudged"], NOTHING)             # its diffusion is not measured to its own old tap
        self.assertEqual(device["cancelled"], [device["before"], NOTHING])
        self.assertEqual(device["placed"], [-2.0, 0.6, 1, True])    # one check, and the lines end on it again
        self.assertTrue(device["undone"])
        self.assertLess(notes["step ms"], STEP_MS)


if __name__ == "__main__":
    unittest.main()
