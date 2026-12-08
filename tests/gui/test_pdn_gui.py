"""The RTL power-grid dialog in KLayout under Xvfb (tests/gui/pdn_gui.py).

    python3 -m unittest tests.gui.test_pdn_gui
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
class TestPdnGui(unittest.TestCase):
    def test_dialog(self):
        work = tempfile.mkdtemp(prefix="kt_pdn_")
        try:
            src = os.path.join(REPO, "designs", "buck", "sky130A")
            for name in os.listdir(src):
                if name.endswith((".gds", ".kt.json", ".v", ".sch", ".sym", ".spice")):
                    shutil.copy(os.path.join(src, name), work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, OUT=out, GDS=os.path.join(work, "buck_ctrl.gds"), PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "pdn_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertIn("2 strap shapes", notes["start"])
            self.assertIn("No problems seen", notes["start"])
            self.assertIn("14 strap shapes", notes["edited"])
            self.assertIn("ring extends past the room", notes["edited"])
            self.assertEqual(notes["saved"], {"PDN_MULTILAYER": True, "PDN_CORE_RING": True, "PDN_VPITCH": 20.0,
                                              "PDN_VOFFSET": 8.0, "PDN_HPITCH": 20.0, "PDN_HOFFSET": 8.0})
            self.assertEqual(notes["stored"], 20.0)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
