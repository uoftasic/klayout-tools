"""Place standard cells in rows from the Rooms menu, one undo step, in the GUI under Xvfb (SCH-4,
tests/gui/stdcell_rows_gui.py).

    python3 -m unittest tests.gui.test_stdcell_rows_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.schematic.test_stdcells import HD, chain

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT) and os.path.isdir(HD),
                     "needs klayout, xvfb-run, sky130A's standard cells and klayout-tools in ~/.klayout/salt")
class TestStdcellRowsGui(unittest.TestCase):
    def fixture(self, work):
        import klayout.db as db

        from klayout_tools.schematic.session import Session
        spice = os.path.join(work, "rows.spice")
        with open(spice, "w") as f:
            f.write(chain("sky130A", 8))
        gds = os.path.join(work, "rows.gds")
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("rows")
        s = Session()
        s.import_netlist(ly, top, spice, path=gds, pdk="sky130A")
        ly.write(gds)
        s.save(ly, gds)
        return gds

    def test_rows_undo(self):
        work = tempfile.mkdtemp(prefix="kt_rows_gui_")
        try:
            gds = self.fixture(work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, ROWS_OUT=out, ROWS_GDS=gds, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "stdcell_rows_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertTrue(notes["action"])
            self.assertEqual(notes["report"], {"rows": 2, "taps": 4, "endcaps": 0})
            self.assertEqual(notes["fills"], 4)
            self.assertEqual(len(notes["moved"]), 8)
            self.assertNotIn("VPWR", notes["open"])          # the two rows share the VPWR rail
            self.assertTrue(notes["undone"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
