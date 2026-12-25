"""Rooms and RTL pin plans in the GUI (roadmap PLT-5): the view shows them from a second, overlay layout; the
design stays the active layout; a room edit marks the design modified and undoes; saving the design writes the
sidecar and a GDS without layer 255 (tests/gui/overlay_gui.py drives it).

    python3 -m unittest tests.gui.test_overlay_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import REPO
from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))


@unittest.skipUnless(shutil.which("xvfb-run") and shutil.which("klayout"), "needs klayout and xvfb-run")
class TestOverlayGui(unittest.TestCase):
    def test_rooms_in_the_view(self):
        work = tempfile.mkdtemp(prefix="overlay_gui_")
        try:
            src = os.path.join(REPO, "designs", "rtl_box", "sky130A")
            for name in ("mixed_top.gds", "mixed_top.gds.kt.json", "thermometer.v"):
                shutil.copy(os.path.join(src, name), work)
            gds, out = os.path.join(work, "mixed_top.gds"), os.path.join(work, "out.json")
            env = klayout_env(work, KT_OVERLAY_GDS=gds, KT_OVERLAY_OUT=out, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "overlay_gui.py")],
                               env=env, capture_output=True, text=True, timeout=240)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual((notes["cellviews"], notes["active"], notes["active_after"]), (2, 0, 0))
            self.assertEqual(notes["dirty_open"], [False, False])          # opening changes nothing
            self.assertEqual(notes["rooms"], {"x1": ["0", "0", "77", "75"]})
            self.assertEqual(notes["pins"], 20)
            self.assertEqual(notes["dirty_edit"], [True, False])           # the design asks to be saved
            self.assertTrue(notes["undo"])
            self.assertEqual(notes["dirty_saved"], [False, False])
            self.assertEqual(notes["sidecar_room"][0]["box"], [-1, -1, 78, 76])
            self.assertEqual(notes["gds_255"], [])
            self.assertEqual((notes["early_cellviews"], notes["early_undone"]), (2, True))
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
