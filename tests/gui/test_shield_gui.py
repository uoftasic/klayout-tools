"""Shields in KLayout (RTE-7, tests/gui/shield_gui.py): the "Shield a net..." dialog draws, undoes and removes a shield,
and follows the constraint file.

    python3 -m unittest tests.gui.test_shield_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.power._util import HAVE_MAGIC, REPO

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestShieldGui(unittest.TestCase):
    def test_shield(self):
        work = tempfile.mkdtemp(prefix="kt_shield_")
        try:
            netlist, out = os.path.join(work, "ota5t.spice"), os.path.join(work, "out.json")
            shutil.copy(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice"), netlist)
            env = klayout_env(work, OUT=out, NETLIST=netlist, PDK="sky130A", KMP_PDKS="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "shield_gui.py")],
                               env=env, capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                got = json.load(f)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertNotIn("error", got, got.get("error"))
        self.assertTrue(got["action"] and got["routed"])
        self.assertEqual(got["offers"], ["VSS", False, False])
        self.assertEqual(got["selected"], "VOUT")
        self.assertFalse(got["itself"])
        self.assertEqual(got["drawn"], [True, [], True])
        self.assertIn("VOUT shielded by VSS: met1", got["text"])
        self.assertTrue(got["undone"] and got["redone"] and got["can_remove"])
        self.assertEqual(got["removed"], [True, True])
        self.assertEqual(got["file"], [True, "All in the constraint file (2)", "VOUT", "VSS"])
        done, failed, clean = got["from_file"]
        self.assertEqual(done[0], ["VOUT", ["met2"]])
        self.assertEqual(len(done) + len(failed), 2)
        self.assertTrue(clean)
        self.assertEqual(got["broken"], [True, True])


if __name__ == "__main__":
    unittest.main()
