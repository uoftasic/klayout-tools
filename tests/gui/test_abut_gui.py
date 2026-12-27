"""Abut and Chain from the Rooms menu, each one undo step, in the GUI under Xvfb (PLC-3, tests/gui/abut_gui.py).

    python3 -m unittest tests.gui.test_abut_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC
from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
STACK = """.subckt t Y G VSS
XM1 X1 G VSS VSS sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
XM2 X2 G X1 VSS sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
XM3 Y G X2 VSS sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
.ends
"""


def fixture(work):
    """The stack, imported and placed in ``work``/t.gds with its link (``test_snap_gui`` too)."""
    import klayout.db as db

    import klayout_magic_pcells as kmp
    from klayout_tools.schematic import importer
    from klayout_tools.schematic.session import Session
    kmp.register("sky130A")
    spice = os.path.join(work, "t.spice")
    with open(spice, "w") as f:
        f.write(STACK)
    gds = os.path.join(work, "t.gds")
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("t")
    s = Session()
    s.import_netlist(ly, top, spice, path=gds, pdk="sky130A")
    for inst in importer.instances_by_name(top).values():
        inst.change_pcell_parameters({"guard": 0})
    ly.write(gds)
    s.save(ly, gds)
    return gds


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestAbutGui(unittest.TestCase):
    def test_abut_chain_undo(self):
        work = tempfile.mkdtemp(prefix="kt_abut_gui_")
        try:
            gds = fixture(work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, ABUT_OUT=out, ABUT_GDS=gds, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "abut_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["abut"], {"net": "X1", "swapped": []})
            self.assertEqual(notes["abut_moved"], ["XM2"])
            self.assertNotIn("X1", notes["abut_open"])
            self.assertTrue(notes["abut_undone"])
            self.assertEqual(notes["abut_records_after_undo"], [])
            self.assertEqual(notes["abut_broken_after_undo"], [])
            self.assertEqual(notes["chain"]["breaks"], 0)
            self.assertEqual(notes["chain"]["failed"], [])
            self.assertEqual([a[2] for a in notes["chain"]["abutted"]], ["X1", "X2"])
            self.assertFalse({"X1", "X2"} & set(notes["chain_open"]))
            self.assertTrue(notes["chain_undone"])
            self.assertEqual(notes["chain_broken_after_undo"], [])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
