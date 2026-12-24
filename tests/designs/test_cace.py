"""CACE datasheets of the reference designs (roadmap SIM-2): the 5T OTA's open-loop AC over 3 corners, 3 supplies
and 3 temperatures, and the LDO's regulation (output, load and line regulation, quiescent current) at 3 supplies
and 3 temperatures, pass their limits on the schematic.

    python3 -m unittest tests.designs.test_cace     (a few minutes)
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml

from tests.power._util import REPO

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


@unittest.skipUnless(shutil.which("cace") and shutil.which("ngspice") and shutil.which("xschem")
                     and os.path.isdir(os.path.join(PDK_ROOT, "sky130A")), "needs cace, ngspice, xschem and sky130A")
class TestCace(unittest.TestCase):
    @staticmethod
    def limited(folder, sheet, work, threads):
        """The datasheet in ``work`` with the PDK's ngspice start file at ``threads`` OpenMP threads: the file sets 8
        for every simulation, whatever ``OMP_NUM_THREADS`` says, and CACE's -j only limits how many run at once."""
        source = os.path.join(PDK_ROOT, "sky130A", "libs.tech", "ngspice", "spinit")
        with open(source) as f:
            text, n = re.subn(r"(?m)^set num_threads=\d+", "set num_threads=%d" % threads, f.read())
        init = os.path.join(work, "spiceinit")
        with open(init, "w") as f:
            f.write(text if n else text + "\nset num_threads=%d\n" % threads)
        with open(os.path.join(folder, "cace", sheet + ".yaml")) as f:
            data = yaml.safe_load(f)
        data["paths"]["root"] = folder
        for parameter in data["parameters"].values():
            tool = parameter.get("tool")
            if isinstance(tool, dict) and "ngspice" in tool:
                tool["ngspice"]["spiceinit_path"] = init
        path = os.path.join(work, sheet + ".yaml")
        with open(path, "w") as f:
            yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)
        return path

    def run_sheet(self, design, sheet, parameter):
        """With ``KT_DECK_THREADS`` (tests side by side) that many simulations at once, one thread each."""
        from klayout_tools.core.threads import tool_threads
        folder = os.path.join(REPO, "designs", design, "sky130A")
        jobs = tool_threads()
        with tempfile.TemporaryDirectory(prefix="cace_") as runs:
            env = dict(os.environ, PDK="sky130A", PDK_ROOT=PDK_ROOT)
            path = self.limited(folder, sheet, runs, 1) if jobs else "cace/%s.yaml" % sheet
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
