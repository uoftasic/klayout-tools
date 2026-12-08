"""RTE-11's width keys in the Route tool and RTL-6's supply-pin tool in KLayout under Xvfb
(tests/gui/width_supply_gui.py).

    python3 -m unittest tests.gui.test_width_supply_gui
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
class TestWidthAndSupplyGui(unittest.TestCase):
    def test_keys_and_supply_tool(self):
        work = tempfile.mkdtemp(prefix="kt_width_")
        try:
            for design in ("ota5t", "buck"):
                src = os.path.join(REPO, "designs", design, "sky130A")
                for name in os.listdir(src):
                    if name.endswith((".gds", ".kt.json", ".v", ".sch", ".sym", ".spice")):
                        shutil.copy(os.path.join(src, name), work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, OUT=out, OTA=os.path.join(work, "ota5t.gds"),
                              BUCK=os.path.join(work, "buck_ctrl.gds"), PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "width_supply_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["idle_steps"], [0.3, 0.4, 0.3, None])
            self.assertTrue(notes["wiring"])
            self.assertEqual(notes["wiring_width"][1:], [0.3, 0.3])
            self.assertGreater(notes["preview_markers"], 0)
            self.assertTrue(notes["ended"])
            self.assertGreater(notes["supply_markers"], 2)                  # the straps and the two pins
            self.assertEqual(notes["placed"], [["VGND", "met4"], ["VPWR", "met4"]])
            self.assertEqual(notes["preflight"], {"VPWR": "Ready", "VGND": "Ready"})
            self.assertEqual(notes["after_undo"], [])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
