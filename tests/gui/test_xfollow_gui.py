"""Following xschem's selection in KLayout (SCH-1) under Xvfb, with a real xschem beside it
(tests/gui/xfollow_gui.py).

    python3 -m unittest tests.gui.test_xfollow_gui
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from tests.power._util import HAVE_MAGIC, REPO
from tests.schematic.test_xprobe import RC, _free_port
from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and shutil.which("xschem") and os.path.isfile(RC)
                     and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xschem, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestXfollowGui(unittest.TestCase):
    def test_follow(self):
        from klayout_tools.schematic import xprobe
        work = tempfile.mkdtemp(prefix="kt_xfollow_gui_")
        port = _free_port()
        src = os.path.join(REPO, "designs", "ota5t", "sky130A")
        for name in ("ota5t.gds", "ota5t.gds.kt.json", "ota5t.sch", "ota5t.spice"):
            shutil.copy(os.path.join(src, name), work)
        xschem = subprocess.Popen(["xvfb-run", "-a", "xschem", "--rcfile", RC, "--tcl",
                                   "set xschem_listen_port %d" % port, "ota5t.sch"], cwd=work,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    if xprobe.send("xschem get current_name", port) == "ota5t.sch":
                        break
                except OSError:
                    pass
                self.assertLess(time.monotonic(), deadline, "xschem did not start listening")
                time.sleep(0.5)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, OUT=out, GDS=os.path.join(work, "ota5t.gds"), PDK="sky130A",
                              KT_XSCHEM_PORT=str(port))
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "xfollow_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertTrue(notes["on_by_default"])
            self.assertEqual(notes["timer"], ["XM3"])                     # no tick by hand: the timer did it
            self.assertEqual(notes["devices"], ["devices", ["XM1", "XM2"]])
            self.assertEqual(notes["devices_selected"], ["XM1", "XM2"])
            self.assertIsNone(notes["unchanged"])
            self.assertEqual(notes["net"], ["net", "VOUT"])
            self.assertGreater(notes["net_markers"], 0)
            self.assertIsNone(notes["while_routing"])
            self.assertNotEqual(notes["held_back"], ["XM5"])
            self.assertEqual(notes["back_to_select"], ["XM5"])
            self.assertEqual(notes["xschem_after_show"], "{M4}")
            self.assertIsNone(notes["no_echo"])
            self.assertTrue(notes["off"])
        finally:
            os.killpg(xschem.pid, signal.SIGTERM)
            xschem.wait(timeout=10)
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
