"""CACE datasheets of the reference designs (roadmap SIM-2): the 5T OTA's open-loop AC over 3 corners, 3 supplies
and 3 temperatures, and the LDO's regulation (output, load and line regulation, quiescent current) at 3 supplies
and 3 temperatures, pass their limits on the schematic.

    python3 -m unittest tests.designs.test_cace     (a few minutes)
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
    def run_sheet(self, design, sheet, parameter):
        """With ``KT_DECK_THREADS`` (tests side by side) that many simulations at once, one thread each."""
        from klayout_tools.core.threads import tool_threads
        from klayout_tools.sim import datasheet
        folder = os.path.join(REPO, "designs", design, "sky130A")
        jobs = tool_threads()
        with tempfile.TemporaryDirectory(prefix="cace_") as runs:
            env = dict(os.environ, PDK="sky130A", PDK_ROOT=PDK_ROOT)
            path = "cace/%s.yaml" % sheet
            if jobs:
                path = datasheet.limited(os.path.join(folder, path), runs)
            p = subprocess.run(["cace", path, "--source", "schematic", "-p", parameter, "--no-plot",
                                "--no-progress-bar", "--run-path", runs] + (["-j", str(jobs)] if jobs else []),
                               cwd=folder, env=env, capture_output=True, text=True, timeout=1800)
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, 0, out[-3000:])
        self.assertIn("Pass", out)
        self.assertNotIn("Fail", out)

    def test_ota5t_ac(self):
        self.run_sheet("ota5t", "ota5t", "ac_params")

    def test_ldo_regulation(self):
        self.run_sheet("ldo", "ldo", "dc_params")
