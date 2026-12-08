"""Route GUI safety regressions in KLayout under Xvfb (tests/gui/route_safety_gui.py):
bounded Ctrl-hover preview with failed-ghost caching, undo during active wiring,
and closed-view safety in LiveDRC and plugin lookup.

    python3 -m unittest tests.gui.test_route_safety_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestRouteSafetyGui(unittest.TestCase):
    def test_hover_undo_and_closed_view_safety(self):
        work = tempfile.mkdtemp(prefix="kt_route_safety_")
        try:
            out = os.path.join(work, "notes.json")
            env = klayout_env(work, OUT=out, PDK="sky130A")
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm",
                                os.path.join(HERE, "route_safety_gui.py")],
                               env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-2000:])
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            self.assertEqual(notes["ghost_calls"], 1)
            self.assertTrue(notes["ghost_cached_failure"])
            # the failed preview says why on each hover, also when it is not searched again
            self.assertEqual(len(notes["ghost_messages"]), 2, notes["ghost_messages"])
            self.assertTrue(all(m.startswith("Route: ") for m in notes["ghost_messages"]), notes["ghost_messages"])
            self.assertIn("Ctrl+click searches further", notes["limit_text"])
            self.assertTrue(notes["ghost_cleared"])
            self.assertTrue(notes["undo_stopped_wiring"])
            self.assertTrue(notes["closed_after_error"])          # LayoutView.cancel() left it open
            self.assertEqual(notes["undo_separate"], [True, False])
            self.assertTrue(notes["drc_label_view_cleared"])
            self.assertTrue(notes["pruned_closed_plugin"])
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
