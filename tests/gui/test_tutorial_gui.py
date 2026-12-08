"""The 5T OTA tutorial (docs/guide/tutorial-ota5t.md, milestone M6) in the KLayout GUI under Xvfb: an empty
layout, Import schematic, the tutorial's placement, Check connectivity, Route all, Label ports, Run LVS, Save and
Save tapeout GDS, through the menu actions (tests/gui/tutorial_gui.py drives them). The saved GDS is then signed
off as the tutorial's last step does: KLayout and Magic DRC clean, KLayout LVS and netgen matched.

    python3 -m unittest tests.gui.test_tutorial_gui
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


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and shutil.which("xschem") and os.path.isdir(SALT),
                     "needs klayout, Magic, xschem, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestTutorialGui(unittest.TestCase):
    def test_tutorial(self):
        from klayout_tools.verify import signoff
        work = tempfile.mkdtemp(prefix="kt_tutorial_")
        try:
            shutil.copy(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.sch"), work)
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, TUT_OUT=out, TUT_WORK=work, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "tutorial_gui.py")],
                               env=env, capture_output=True, text=True, timeout=600)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertIn("added: XM1, XM2, XM3, XM4, XM5", notes["import"])
            self.assertEqual(notes["parked"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
            self.assertEqual(notes["before"], "30 terminals on 8 nets: 8 open (22 flight lines), 0 short, 0 floating")
            self.assertTrue(notes["clean"], notes["after"])
            self.assertEqual(notes["lvs"], "LVS: match")
            self.assertTrue(notes["link_saved"])          # the first save of a new layout writes its link
            self.assertEqual(notes["link_instances"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
            self.assertTrue(notes["tapeout"])

            # step 9: signoff in both engines, on the GDS the tutorial saved
            gds = os.path.join(work, "ota5t.gds")
            spice = os.path.join(work, "ota5t.gds.kt", "ota5t.spice")      # what the tutorial's step 9 names
            for sub in ("drc_kl", "drc_magic", "lvs_kl", "lvs_netgen"):
                os.makedirs(os.path.join(work, sub))
            self.assertEqual(signoff.klayout_drc(gds, "ota5t", os.path.join(work, "drc_kl")), {})
            self.assertEqual(signoff.magic_drc(gds, "ota5t", os.path.join(work, "drc_magic")), {})
            matched, info = signoff.klayout_lvs(gds, "ota5t", spice, os.path.join(work, "lvs_kl"))
            self.assertTrue(matched, info["circuits"])
            matched, report = signoff.netgen_compare(gds, "ota5t", spice, os.path.join(work, "lvs_netgen"))
            self.assertTrue(matched, report)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
