"""Run RustLVS in KLayout (Experimental Rust) with a real rustlvs: against the linked schematic, against netlists picked
in Manual mode that write the same sizes another way, and on a layout whose technology is not the schematic's.

    python3 -m unittest tests.gui.test_rust_lvs_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from klayout_tools.core import sidecar
from tests.gui import klayout_env
from tests.power._util import HAVE_MAGIC, REPO

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.join(os.environ.get("KLAYOUT_HOME") or os.path.expanduser("~/.klayout"), "salt", "klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT) and shutil.which("rustlvs"),
                     "needs klayout, Magic, sky130A, xvfb-run, klayout-tools in ~/.klayout/salt and rustlvs on PATH")
class TestRustLvsGui(unittest.TestCase):
    def test_linked_and_picked_references(self):
        src = os.path.join(REPO, "designs", "ota5t", "sky130A")
        with tempfile.TemporaryDirectory(prefix="rust_lvs_gui_") as work:
            gds = os.path.join(work, "ota5t.gds")
            shutil.copyfile(os.path.join(src, "ota5t.gds"), gds)
            shutil.copyfile(os.path.join(src, "ota5t.gds.kt.json"), sidecar.path(gds))
            shutil.copyfile(os.path.join(src, "ota5t.spice"), os.path.join(work, "ota5t.spice"))
            with open(os.path.join(src, "ota5t.spice")) as f:
                text = f.read()
            self.assertIn("W=4 nf=2", text)
            with open(os.path.join(work, "simulation.spice"), "w") as f:       # as xschem writes one for ngspice
                f.write(text.replace(" nf=2", " nf=2 ad='int((nf+1)/2) * W/nf * 0.29' sa=0 mult=1 m=1"))
            with open(os.path.join(work, "wider.spice"), "w") as f:
                f.write(text.replace("W=4 nf=2", "W=5 nf=2", 1))
            out = os.path.join(work, "out.json")
            env = klayout_env(work, RUST_LVS_WORK=work, RUST_LVS_OUT=out, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "rust_lvs_gui.py")],
                               env=env, capture_output=True, text=True, timeout=120)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual(notes, {
            "linked": "RustLVS match", "simulation": "RustLVS match", "wider": "RustLVS mismatch",
            "other technology": "RustLVS: The schematic uses sky130A, but the layout uses gf180mcuD"})


if __name__ == "__main__":
    unittest.main()
