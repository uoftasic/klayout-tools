"""Reconnect changed devices from the menu, one undo step, in the GUI under Xvfb (RTE-4, tests/gui/refit_gui.py).

    python3 -m unittest tests.gui.test_refit_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import HAVE_MAGIC

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestRefitGui(unittest.TestCase):
    def test_reconnect_and_undo(self):
        from klayout_tools.core import sidecar
        from klayout_tools.schematic import importer
        from tests.route.test_refit import TestRefitSky130 as Fixture
        work = tempfile.mkdtemp(prefix="kt_refit_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        Fixture.setUpClass()
        ly, _, sc = Fixture.routed
        gds, out = os.path.join(work, "ota5t.gds"), os.path.join(work, "notes.json")
        ly.write(gds)
        importer.write_sidecar(sc, sidecar.path(gds))
        env = klayout_env(work, REFIT_OUT=out, REFIT_GDS=gds, PDK="sky130A", REFIT_PNG=os.environ.get("REFIT_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "refit_gui.py")],
                           env=env, capture_output=True, text=True, timeout=300)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertEqual((notes["routed"]["shorts"], notes["routed"]["opens"]), ([], []))
        self.assertTrue(notes["changed"]["shorts"] or notes["changed"]["opens"])
        self.assertRegex(notes["message"], r"^Reconnect changed devices: XM5: \d+ wires cut, \d+ routed$")
        self.assertEqual((notes["reconnected"]["shorts"], notes["reconnected"]["opens"]), ([], []))
        self.assertEqual(notes["undone"], notes["changed"])                     # one step
        self.assertEqual(notes["selected"], "Reconnect changed devices: XM1: nothing to change")
        self.assertEqual(notes["nothing"], "Reconnect changed devices: every wire still fits its device")
        self.assertEqual(notes["end"], notes["routed"])


if __name__ == "__main__":
    unittest.main()
