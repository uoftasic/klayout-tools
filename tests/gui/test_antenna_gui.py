"""Fix antennas with jumps from the Route menu, in the GUI under Xvfb (RTE-14, tests/gui/antenna_gui.py).

    python3 -m unittest tests.gui.test_antenna_gui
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
TWO = """.subckt t A B Y Z S B0
XM1 Y A S B0 sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1
XM2 Z B S B0 sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1
.ends
"""


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestAntennaGui(unittest.TestCase):
    def fixture(self, work):
        """Two transistors, one above the other, each gate with 300 um of met1 to a pad."""
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk, route
        from klayout_tools.schematic import importer, terminals
        from klayout_tools.schematic.session import Session
        kmp.register("sky130A")
        spice, gds = os.path.join(work, "t.spice"), os.path.join(work, "t.gds")
        with open(spice, "w") as f:
            f.write(TWO)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("t")
        s = Session()
        s.import_netlist(ly, top, spice, path=gds, pdk="sky130A")
        table = pdk.get("sky130A")
        for (_, inst), y in zip(sorted(importer.instances_by_name(top).items()), (0, 20)):
            c = inst.dbbox().center()
            inst.transform(db.DTrans(db.DVector(-round(c.x, 2), y - round(c.y, 2))))
        found = terminals.terminals(ly, top, s.link(ly, gds, top)["sidecar"], table)
        for name, net, y in (("XM1", "A", 0), ("XM2", "B", 20)):
            at = db.DPoint(300, y + 2)
            pad = db.DBox(at, at).enlarged(0.3, 0.3)
            top.shapes(ly.layer(*table.layer("met1"))).insert(pad)
            gate = next(t for t in found if t.instance == name and t.name == "G")
            route.Router(ly, top, table, layers=["li", "met1"]).route(
                gate, terminals.Terminal("pad", net, "met1", at, pad), net, insert=True)
        ly.write(gds)
        s.save(ly, gds)
        return gds

    def test_fix_and_undo(self):
        work = tempfile.mkdtemp(prefix="kt_antenna_gui_")
        try:
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, ANT_OUT=out, ANT_GDS=self.fixture(work), PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "antenna_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual(notes["before"], [["met1", 0], ["met1", 20]])
        self.assertEqual(notes["checks_before"], ["metal1", "metal1"])
        self.assertEqual(notes["selected"], [["met1", 20]])
        self.assertTrue(notes["undone"])
        self.assertEqual((notes["after"], notes["checks_after"]), ([], []))
        self.assertEqual([len(notes[k]) for k in ("panel_before", "panel_undone", "panel_after")], [0, 0, 2], notes)
        self.assertTrue(notes["undone_again"])
        self.assertTrue(notes["redone"])


if __name__ == "__main__":
    unittest.main()
