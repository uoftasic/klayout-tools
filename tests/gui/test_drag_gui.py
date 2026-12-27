"""The Drag Segment tool in the GUI under Xvfb (RTE-10, tests/gui/drag_gui.py): a press and drag moves a run and its
port label, a run that ends on a pad gets a jog, other metal in the way keeps the edit pending, double clicks split a
run, a line through the wire's own ends pulls the run unless Ctrl is held, / and B flip a corner, and each edit is one
undo step.

    python3 -m unittest tests.gui.test_drag_gui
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
class TestDragGui(unittest.TestCase):
    def test_drag_segment(self):
        work = tempfile.mkdtemp(prefix="kt_drag_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        out = os.path.join(work, "notes.json")
        p = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24", "klayout", "-nc", "-e", "-rm",
                            os.path.join(HERE, "drag_gui.py")],
                           env=klayout_env(work, DRAG_OUT=out, PDK="sky130A"), capture_output=True, text=True,
                           timeout=180)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("exception", notes, notes.get("exception"))
        self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-2000:])

        def wire(low, high, y, label):
            """The wire with its met2 run from ``low`` to ``high`` at ``y`` and its label at x = 3000."""
            up, down = ([["met1", 0, y]] if y else []), ([["met1", 6000, y]] if y else [])
            return [[["met1", 0, 0]] + up + [["met2", low, y], ["met2", high, y]] + down + [["met1", 6000, 0]],
                    [3000, label]]

        start = wire(0, 6000, 2000, 2000)
        self.assertEqual(notes["start"], start)
        for step in ("dragged undone", "jog undone", "bump undone", "snapped undone", "corner undone", "no corner",
                     "undone"):
            self.assertEqual(notes[step], start, step)
        self.assertEqual(notes["key"], ["", "B"])                   # borrowed while the tool is on
        self.assertEqual(notes["hover"], 1)
        self.assertEqual(notes["dragged"], wire(0, 6000, 1200, 1200))
        self.assertEqual(notes["jog"], [[["met1", 0, 0], ["met1", -600, 0], ["met1", -600, 2000], ["met2", -600, 2000]]
                                        + start[0][3:], [3000, 2000]])
        self.assertEqual(notes["into the bar"], [start, True, True, 0])     # a double click doesn't end it
        self.assertEqual(notes["cancelled"], [False, True])
        self.assertEqual(notes["one mark"], [[["met2", 2000, 2000]], False, 2])
        self.assertEqual(notes["bump"], [start[0][:3] + [["met2", 2000, 2000], ["met2", 2000, 1400],
                                                         ["met2", 4000, 1400], ["met2", 4000, 2000]] + start[0][3:],
                                         [3000, 1400]])
        self.assertEqual((notes["marks after it"], notes["mark taken away"], notes["another tool"]), (0, 0, 0))
        self.assertEqual(notes["right click"], [0, True])
        self.assertEqual(notes["snapped"], wire(0, 6000, 0, 0))
        self.assertNotEqual(notes["not snapped"], notes["snapped"])
        self.assertNotEqual(notes["not snapped"], start)
        self.assertEqual(notes["line shown"], 2)                    # the run and the line
        self.assertEqual(notes["hover on a corner"], 2)             # a run and the corner
        self.assertEqual(notes["corner"], [[["met1", 0, 0], ["met1", 6000, 0]], None])
        self.assertEqual(notes["refused"], [start, True, 0])        # the marks go when the cursor leaves
        self.assertEqual(notes["double click places"], notes["dragged"])
        self.assertEqual(notes["marks then"], 0)
        before, others, after, undone = notes["landing"]            # a wire that lands on the run goes along
        self.assertEqual((others, undone), (1, before))
        self.assertEqual((before, after), (["(4430,1930;4570,3270)"], ["(4430,1130;4570,3270)"]))


if __name__ == "__main__":
    unittest.main()
