"""The xschem listener's port taken (SCH-9, docs/contracts/xschem/messages.md: "If the port is taken,
klayout-tools says so once (message and log) and does not listen"): KLayout under Xvfb started while another
socket holds $KT_LAYOUT_PORT (tests/gui/listener_port_gui.py).

    python3 -m unittest tests.gui.test_listener_port_gui
"""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestListenerPortGui(unittest.TestCase):
    def test_taken_port_is_logged(self):
        work = tempfile.mkdtemp(prefix="kt_listener_port_")
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            holder.bind(("127.0.0.1", 0))
            holder.listen(1)
            port = holder.getsockname()[1]
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, OUT=out, PDK="sky130A", KT_LAYOUT_PORT=str(port))
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "listener_port_gui.py")],
                               env=env, capture_output=True, text=True, timeout=120)
            log = p.stdout + p.stderr
            self.assertTrue(os.path.isfile(out), log[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertFalse(notes["listening"])
            self.assertEqual(log.count("port %d is taken" % port), 1, log[-2000:])
        finally:
            holder.close()
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
