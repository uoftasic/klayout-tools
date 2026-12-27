"""Power ERC from the Verify menu, alone and with a simulation's waveforms, in the GUI under Xvfb (PWR-5,
tests/gui/erc_gui.py).

    python3 -m unittest tests.gui.test_erc_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import HAVE_KLAYOUT
from tests.power.test_erc_simulation import write_raw

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_KLAYOUT and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestErcGui(unittest.TestCase):
    def test_menu(self):
        work = tempfile.mkdtemp(prefix="kt_erc_gui_")
        try:
            for name in ("buck.gds", "buck.gds.kt.json", "buck.spice", "buck.sch"):
                shutil.copy(os.path.join(REPO, "designs", "buck", "sky130A", name), work)
            raw, out = os.path.join(work, "tb.raw"), os.path.join(work, "notes.json")
            quiet = [0.0, 0.0, 0.0]
            nets = {"hson": quiet, "lson": quiet, "vin": [1.8] * 3, "pgnd": quiet, "sw": [0.0, -0.9, 0.0]}
            nets.update({"x1." + n: [0.9] * 3 for n in ("h1", "h2", "pgh", "l1", "ngl")})
            write_raw(raw, "Transient Analysis", [("time", [0, 1e-9, 2e-9])] + [("v(%s)" % n, v)
                                                                                for n, v in nets.items()])
            env = klayout_env(work, ERC_OUT=out, ERC_GDS=os.path.join(work, "buck.gds"), ERC_RAW=raw, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "erc_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual(notes["alone"], [[]])
        self.assertEqual(notes["asked_in"], work)
        self.assertEqual(len(notes["simulated"]), 1)                    # replaced, not added beside the first
        self.assertEqual([m.split(" V at")[0] for m in notes["simulated"][0]],
                         ["SOA (simulation): XMPH (pfet_01v8): |Vds| reaches 2.7"])
        self.assertEqual(notes["cancelled"], notes["simulated"])


if __name__ == "__main__":
    unittest.main()
