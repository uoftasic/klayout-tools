"""A room moved with KLayout's own Move, undone, and reconnected, in the GUI under Xvfb (SCH-5,
tests/gui/room_move_gui.py).

    python3 -m unittest tests.gui.test_room_move_gui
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
CHAIN = """.subckt top A Y VDD VSS
x1 A M VDD VSS inv
x2 M Y VDD VSS inv
.ends
.subckt inv in out vdd vss
XM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
.ends
"""


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestRoomMoveGui(unittest.TestCase):
    def fixture(self, work):
        """The chain imported and saved with its link: x1 routed inside, and its output wired to x2's input."""
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules, route
        from klayout_tools.schematic import check
        from klayout_tools.schematic.session import Session
        kmp.register("sky130A")
        table = pdk_rules.get("sky130A")
        spice = os.path.join(work, "chain.spice")
        with open(spice, "w") as f:
            f.write(CHAIN)
        gds = os.path.join(work, "chain.gds")
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("top")
        s = Session()
        s.import_netlist(ly, top, spice, path=gds, pdk="sky130A")
        sc = s.link(ly, gds, top)["sidecar"]
        rt = route.Router(ly, top, table)
        for net, pairs in check.check(ly, top, sc, table).pairs.items():
            for a, b in pairs:
                inside = a.instance.startswith("x1/") and b.instance.startswith("x1/")
                to_x2 = net == "M" and {a.instance[:2], b.instance[:2]} == {"x1", "x2"}
                if inside or to_x2:
                    rt.route(a, b, net, insert=True)
        ly.write(gds)
        s.save(ly, gds)
        return gds

    def test_move_undo_reconnect(self):
        work = tempfile.mkdtemp(prefix="kt_room_move_")
        try:
            gds = self.fixture(work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, ROOM_OUT=out, ROOM_GDS=gds, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "room_move_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["dialog"], "Move Selection")
            self.assertGreater(notes["selected"], 4)
            self.assertNotIn("M", notes["crossing_start"])
            # the rectangle, the devices and the wires inside move together; the wire to x2 is left open
            self.assertTrue(notes["room_moved"], notes)
            self.assertTrue(notes["devices_moved"])
            self.assertIn("M", notes["crossing_moved"])
            self.assertTrue(notes["undo_all"])
            # with the room layer hidden the rectangle still moves with its devices
            self.assertTrue(notes["hidden_room_moved"])
            self.assertTrue(notes["hidden_devices_moved"])
            # only M was joined across the edge when the room was selected: VDD and VSS stay unrouted
            self.assertEqual(notes["reconnect"]["nets"], ["M"])
            self.assertEqual(notes["reconnect"]["failed"], [])
            self.assertEqual(notes["crossing_after"], notes["crossing_start"])
            self.assertTrue(notes["undo_reconnect"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
