"""Tools > Schematic-driven layout in the KLayout GUI (under Xvfb): the menu
is installed and "Check connectivity" works on the routed 5T OTA, clean and
with a cut track; click-and-route closes the opens again: one Ctrl+click (and
its undo), a wire drawn by hand over a cut, and "Route all flight lines"
(tests/gui/sdl_gui.py drives it).

    python3 -m unittest tests.gui.test_sdl_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestSdlGui(unittest.TestCase):
    def test_menu_and_check(self):
        work = tempfile.mkdtemp(prefix="sdl_gui_")
        try:
            src = os.path.join(REPO, "designs", "ota5t", "sky130A")
            gds = os.path.join(work, "ota5t.gds")
            shutil.copy(os.path.join(src, "ota5t.gds"), gds)
            shutil.copy(os.path.join(src, "ota5t.gds.sdl.json"), gds + ".sdl.json")
            shutil.copy(os.path.join(src, "ota5t.spice"), os.path.join(work, "ota5t.spice"))
            out = os.path.join(work, "out.json")
            env = dict(os.environ, SDL_GUI_OUT=out, SDL_GUI_GDS=gds, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-e", "-rm", os.path.join(HERE, "sdl_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["menu"], ["Import schematic...", "Check connectivity", "Live connectivity",
                                             "Update from schematic (ECO)...", "Save schematic link",
                                             "Clear flight lines", "Show room outlines", "Select room", "Copy room...",
                                             "Make block from room", "RTL blocks",
                                             "Route all flight lines", "Maze to Destination", "Unroute Branch",
                                             "Move with Routing", "Label ports",
                                             "Grow small metal to minimum area"])
            self.assertEqual(notes["rtl_menu"], [
                "Resize RTL room...", "RTL block settings...", "Estimate RTL fit and preview PDN...",
                "Preview generated RTL PDN...", "Suggest RTL size...", "Find verified RTL size...",
                "Apply RTL size suggestion...", "Place RTL pins...", "Check RTL pins...",
                "Harden RTL block...", "RTL hardening status",
            ])
            self.assertTrue(notes["clean"]["clean"], notes["clean"])
            self.assertEqual(notes["clean"]["markers"], 0)
            self.assertFalse(notes["cut"]["clean"])
            self.assertTrue(notes["cut"]["opens"])
            self.assertGreater(notes["cut"]["markers"], 0)
            self.assertIn("SDL connectivity", notes["cut"]["rdbs"])
            self.assertEqual(notes["modes_bounced"], {})           # no plugin throws other tools back to Select
            self.assertTrue(notes["route_tool"])
            self.assertEqual(notes["route_plugin"], "RoutePlugin")
            n0, n1, n2 = notes["route"]["lines"]
            self.assertEqual(notes["route"]["clicked"], 1)
            self.assertEqual(n1, n0 - 1)                    # the click routed one flight line
            self.assertEqual(n2, n0)                        # and undo took it back
            self.assertTrue(notes["route"]["clean"], notes["route"]["after_all"])
            wire = notes["wire"]
            self.assertTrue(wire["started"])
            self.assertGreater(wire["markers"], 0)                 # the preview follows the cursor
            self.assertEqual(notes["key_clashes"], {})             # no key of the tool is a KLayout shortcut
            self.assertEqual(wire["layers"], ["met3", "met2"])      # 2: down to met2 (a via at the start)
            self.assertEqual(wire["right"], [True, True])           # right click: wire ended, still in Route
            self.assertEqual(wire["esc"], [True, True, True])       # Esc: wire ended, back to Select
            rooms = notes["rooms"]
            self.assertEqual(rooms["rooms"], ["x1", "x2"])
            self.assertGreaterEqual(rooms["selected"], 4)          # rectangle, label and two devices
            self.assertEqual(sorted(rooms["placed"]), ["x2/XM1", "x2/XM2"])
            self.assertTrue(rooms["same"])                         # x2 arranged as x1, relative to its room
            self.assertTrue(notes["room_overlay"])
            self.assertTrue(notes["rtl_pin_tool"])
            if os.environ.get("SDL_GUI_RTL_HARDEN"):
                self.assertIn("x1 hardened", notes["rtl_harden"])
            self.assertTrue(notes["sidebar"])
            self.assertTrue(notes["bandgap_sidebar"])
            self.assertTrue(notes["cc_array_placement"])
            self.assertEqual(notes["block"]["cell"], "inv")         # x1's room made into a block cell, placed
            self.assertEqual(notes["block"]["replaced"], ["x1", "x2"])     # for both rooms
            self.assertEqual(notes["block"]["instances"], [["x1", "block"], ["x2", "block"]])
            self.assertTrue(wire["done"])                          # the click on the other half ended it
            self.assertEqual(wire["lines"][1], wire["lines"][0] - 1)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
