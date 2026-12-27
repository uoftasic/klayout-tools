"""Live DRC's tier-0 entries and labels say what was measured, in the GUI under Xvfb (VER-1,
tests/gui/live_drc_gui.py).

    python3 -m unittest tests.gui.test_live_drc_gui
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
class TestLiveDrcGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.mkdtemp(prefix="kt_live_drc_gui_")
        cls.addClassCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, DRC_OUT=out, PDK="sky130A", DRC_PNG=os.environ.get("DRC_PNG", ""))
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "live_drc_gui.py")],
                           env=env, capture_output=True, text=True, timeout=180)
        if not os.path.isfile(out):
            raise AssertionError((p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            cls.notes = json.load(f)

    def setUp(self):
        self.assertNotIn("error", self.notes, self.notes.get("error"))

    def test_measured_values(self):
        notes = self.notes
        for look, text, n in (("side", "met1 space 0.10 (min 0.14)", 1), ("corner", "met1 space 0.099 (min 0.14)", 2)):
            with self.subTest(look):
                # the category is the rule alone, the same from check to check; the value is in the entry
                self.assertEqual(notes[look]["entries"], [["T0 met1 space < 0.14", [text]]] * n)
                self.assertIn(text, notes[look]["shown"])
                self.assertGreater(notes[look]["labels"], 0)
        self.assertEqual(notes["clean"], {"entries": [], "labels": 0, "shown": []})

    def test_new_violations_stand_out(self):
        """Both edges of a violation are drawn, 2 px wide, and 4 px wide where an edit brought it: until the first edit
        after the deck has reported it."""
        old, thin, bold = [[1.0, 2], [1.1, 2]], [[4.0, 2], [4.1, 2]], [[4.0, 4], [4.1, 4]]
        for look, edges in (("old", old), ("added", old + bold), ("far", old + bold),
                            ("reported", 2 * old + 2 * bold), ("next", 2 * old + 2 * thin),
                            ("moved", 2 * old + thin),                  # the deck's marker, until it has run again
                            ("repaired", 2 * old)):
            with self.subTest(look):
                self.assertEqual(self.notes[look]["edges"], sorted(edges))

    def test_labels_and_legal_places(self):
        """The dashed line where an edge has to be comes with the zoom; both go when zoomed out or cleared. After the
        next edit the line is still in the box that was drawn."""
        self.assertEqual(self.notes["has to be at"], [4.14])
        self.assertEqual([self.notes["zoomed in"][k] for k in ("labels", "targets")], [1, 1])
        self.assertEqual([self.notes["zoomed out"][k] for k in ("labels", "targets")], [0, 0])
        self.assertEqual(self.notes["cleared"], [0, 0, 0, 0])


if __name__ == "__main__":
    unittest.main()
