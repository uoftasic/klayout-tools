"""The link next to a layout is written only when this session saves the layout, not when another program
changes the file while it is open (tests/gui/link_save_gui.py).

    python3 -m unittest tests.gui.test_link_save_gui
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
class TestLinkSaveGui(unittest.TestCase):
    def test_external_change_keeps_the_link(self):
        work = tempfile.mkdtemp(prefix="kt_link_")
        try:
            src = os.path.join(REPO, "designs", "ota5t", "sky130A")
            for name in ("ota5t.gds", "ota5t.gds.kt.json", "ota5t.spice"):
                shutil.copy(os.path.join(src, name), work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, OUT=out, GDS=os.path.join(work, "ota5t.gds"), PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "link_save_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertTrue(notes["kept"])
            self.assertTrue(notes["saved"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
