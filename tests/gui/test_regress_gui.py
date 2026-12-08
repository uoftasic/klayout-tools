"""GUI regressions (roadmap PLT-7), in KLayout under Xvfb (tests/gui/regress_gui.py drives it): switching cells
while an LVS deck job runs, and the sidebar's settings kept when its dock is collapsed and opened again. Then
Show selection in xschem (SCH-1) against a real xschem: a device, and the net of a wire.

    python3 -m unittest tests.gui.test_regress_gui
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
from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")
RC = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "xschem", "xschemrc")


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("localhost", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and shutil.which("xschem") and os.path.isdir(SALT),
                     "needs klayout, sky130A, xvfb-run, xschem and klayout-tools in ~/.klayout/salt")
class TestRegressGui(unittest.TestCase):
    def test_switch_cells_and_collapse(self):
        work = tempfile.mkdtemp(prefix="kt_regress_gui_")
        xschem = None
        try:
            for f in ("ota5t.gds", "ota5t.gds.kt.json", "ota5t.spice", "ota5t.sch"):
                shutil.copy(os.path.join(OTA, f), work)
            out = os.path.join(work, "notes.json")
            port = _free_port()
            xschem = subprocess.Popen(["xvfb-run", "-a", "xschem", "--rcfile", RC, "--tcl",
                                       "set xschem_listen_port %d" % port, "ota5t.sch"], cwd=work,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            env = klayout_env(work, REG_OUT=out, REG_GDS=os.path.join(work, "ota5t.gds"), PDK="sky130A",
                              KT_XSCHEM_PORT=str(port))
            time.sleep(5)                                     # xschem listening before KLayout asks it
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "regress_gui.py")],
                               env=env, capture_output=True, text=True, timeout=600)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["started"], "running")
            self.assertIsNone(notes["other_while_running"])      # the other cell has no run of its own
            self.assertIsNone(notes["second_run"])               # refused while the first runs
            self.assertIsNone(notes["other_after"])              # the result went to the OTA only
            self.assertEqual(notes["ota_after"], {"status": "done", "message": "LVS: match"})
            s = notes["settings"]
            self.assertEqual(s["after"], s["before"])
            self.assertEqual(s["before"][1:], ["DRC", True])
            self.assertTrue(s["live_box"])
            self.assertEqual(notes["xprobe_device"], ["device XM1", True])        # SCH-1
            self.assertEqual(notes["xprobe_net"], ["net VOUT", True])
        finally:
            if xschem is not None:
                os.killpg(xschem.pid, signal.SIGTERM)
                xschem.wait(timeout=10)
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
