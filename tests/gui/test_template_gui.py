"""New layout from template and Check against template in KLayout (TPO-2, TPO-3): the view it opens, the limits, the symbol, and the sidecar once saved
(tests/gui/template_gui.py).

    python3 -m unittest tests.gui.test_template_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(os.path.dirname(HERE), "schematic", "templates", "example_sky130.yaml")
LIMITS = {"top_metal": "met3", "forbid": ["*cap_mim*"]}


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run"), "needs klayout and xvfb-run")
class TestTemplateGui(unittest.TestCase):
    def test_new_layout(self):
        work = tempfile.mkdtemp(prefix="kt_template_")
        try:
            path, out = os.path.join(work, "cell.yaml"), os.path.join(work, "out.json")
            shutil.copy(EXAMPLE, path)
            env = klayout_env(work, OUT=out, TEMPLATE=path, GDS=os.path.join(work, "cell.gds"), PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "template_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                got = json.load(f)
            self.assertNotIn("error", got, got.get("error"))
            self.assertTrue(os.path.isfile(os.path.join(work, "example_analog_cell.sym")))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertTrue(got["action"])
        self.assertEqual((got["cell"], got["technology"]), ("example_analog_cell", "sky130A"))
        self.assertEqual(got["box"], [0, 0, 80, 50])
        self.assertEqual(got["limits"], LIMITS)
        self.assertIn("symbol written", got["note"])
        self.assertIn("up to date", got["again"])
        self.assertEqual(got["saved"]["limits"], LIMITS)
        self.assertEqual(got["found"], path)
        open_pins = ["template: %s is not connected to a device" % n
                     for n in ("VINP", "VINN", "EN", "IBIAS", "VOUT", "VDD", "VSS")]
        self.assertEqual(got["check"], open_pins)
        self.assertEqual(got["check_outside"], ["template: met2 outside the outline"] + open_pins)
        self.assertEqual(got["browser"], [1, "Template", 8])
        self.assertEqual(got["check_undone"], open_pins)


if __name__ == "__main__":
    unittest.main()
