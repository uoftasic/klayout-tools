"""Manual mode in the KLayout GUI under Xvfb (tests/gui/manual_mode_gui.py): Flatten selected instances is one undo
step, and Run LVS against netlist compares the cell with a SPICE reference whose top has another name.

    python3 -m unittest tests.gui.test_manual_mode_gui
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
class TestManualModeGui(unittest.TestCase):
    def test_flatten_and_lvs_against_netlist(self):
        with tempfile.TemporaryDirectory(prefix="kt_manual_") as work:
            src = os.path.join(REPO, "designs", "ota5t", "sky130A")
            shutil.copy(os.path.join(src, "ota5t.gds"), work)        # no sidecar: a layout drawn by hand
            with open(os.path.join(src, "ota5t.spice")) as f:
                spice = f.read().replace(".subckt ota5t ", ".subckt amp5t ")
            ref, bad = os.path.join(work, "amp5t.spice"), os.path.join(work, "amp5t_bad.spice")
            with open(ref, "w") as f:
                f.write(spice)
            with open(bad, "w") as f:
                f.write(spice.replace("XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=4",
                                      "XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=6"))
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, MANUAL_OUT=out, MANUAL_GDS=os.path.join(work, "ota5t.gds"), MANUAL_REF=ref,
                              MANUAL_REF_BAD=bad, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "manual_mode_gui.py")],
                               env=env, capture_output=True, text=True, timeout=600)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertTrue(notes["manual"])
            self.assertTrue(notes["empty_unchanged"])
            self.assertEqual(notes["flattened"], {"gone": True, "one_less": True, "more_shapes": True,
                                                  "selection_cleared": True})
            self.assertTrue(notes["undone"])
            self.assertTrue(notes["one_step"])
            self.assertEqual(notes["lvs_renamed"], {"status": "done", "matched": True, "message": "LVS: match"})
            self.assertEqual((notes["lvs_resized"]["status"], notes["lvs_resized"]["matched"]), ("done", False))
            self.assertTrue(notes["linked_lvs_untouched"])
            self.assertTrue(notes["manual_off"])


if __name__ == "__main__":
    unittest.main()
