"""CACE datasheets of the reference designs (roadmap SIM-2): the 5T OTA's open-loop AC over 3 corners, 3 supplies
and 3 temperatures passes its limits on the schematic.

    python3 -m unittest tests.designs.test_cace     (about two minutes)
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import REPO

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


@unittest.skipUnless(shutil.which("cace") and shutil.which("ngspice") and shutil.which("xschem")
                     and os.path.isdir(os.path.join(PDK_ROOT, "sky130A")), "needs cace, ngspice, xschem and sky130A")
class TestCace(unittest.TestCase):
    def test_ota5t_ac(self):
        folder = os.path.join(REPO, "designs", "ota5t", "sky130A")
        with tempfile.TemporaryDirectory(prefix="cace_") as runs:
            env = dict(os.environ, PDK="sky130A", PDK_ROOT=PDK_ROOT)
            p = subprocess.run(["cace", "cace/ota5t.yaml", "--source", "schematic", "-p", "ac_params", "--no-plot",
                                "--no-progress-bar", "--run-path", runs],
                               cwd=folder, env=env, capture_output=True, text=True, timeout=1200)
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, 0, out[-3000:])
        self.assertIn("Pass", out)
        self.assertNotIn("Fail", out)
