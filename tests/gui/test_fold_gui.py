"""Fold transistors to a height from the menu, one undo step, in the GUI under Xvfb (PLC-3, tests/gui/fold_gui.py).

    python3 -m unittest tests.gui.test_fold_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import HAVE_MAGIC

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
INVERTER = """.subckt t A Y VDD VSS
XMP Y A VDD VDD sky130_fd_pr__pfet_01v8 L=0.15 W=20 nf=1
XMN Y A VSS VSS sky130_fd_pr__nfet_01v8 L=0.15 W=10 nf=1
.ends
"""


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestFoldGui(unittest.TestCase):
    def fixture(self, work):
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools.schematic.session import Session
        kmp.register("sky130A")
        spice, gds = os.path.join(work, "t.spice"), os.path.join(work, "t.gds")
        with open(spice, "w") as f:
            f.write(INVERTER)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("t")
        s = Session()
        s.import_netlist(ly, top, spice, path=gds, pdk="sky130A")
        ly.write(gds)
        s.save(ly, gds)
        return gds

    def test_fold_and_undo(self):
        work = tempfile.mkdtemp(prefix="kt_fold_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        gds, out = self.fixture(work), os.path.join(work, "notes.json")
        env = klayout_env(work, FOLD_OUT=out, FOLD_GDS=gds, PDK="sky130A", FOLD_PNG=os.environ.get("FOLD_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "fold_gui.py")],
                           env=env, capture_output=True, text=True, timeout=300)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual(notes["start"], {"XMP": 1, "XMN": 1})
        self.assertEqual(len(notes["asked"]), 1)
        self.assertIn("2 transistors, now 11.99 to 22.19 um high", notes["asked"][0][1])
        self.assertEqual(notes["all"], {"XMP": 8, "XMN": 4})
        self.assertIn("2 folded", notes["message"])
        self.assertEqual(notes["parameters"], 0)                  # the check compares with the folded parameters
        self.assertEqual(notes["undone"], notes["start"])         # one step, the record with it
        self.assertEqual((notes["left_after_undo"], notes["parameters_after_undo"]), ([], 0))
        self.assertEqual(notes["one"], {"XMP": 1, "XMN": 4})


if __name__ == "__main__":
    unittest.main()
