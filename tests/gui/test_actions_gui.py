"""Every klayout-tools action with no layout, on an empty layout and on an unlinked layout (actions_gui.py):
none raises, and each one that is not an on/off toggle tells the user something (a status-bar message, a box, a
dialog) or switches to its tool.

    python3 -m unittest tests.gui.test_actions_gui      (about 3 minutes; needs klayout, xvfb-run, sky130A)
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
# tools whose only feedback is the tool itself or a panel they open: checked by their own GUI tests
QUIET = {"rtl.status", "workbench.sidebar"}


@unittest.skipUnless(shutil.which("klayout") and shutil.which("xvfb-run") and os.path.isdir(SALT)
                     and os.path.isdir("/foss/pdks/sky130A"),
                     "needs klayout, xvfb-run, sky130A and klayout-tools in ~/.klayout/salt")
class TestEveryAction(unittest.TestCase):
    def test_every_action_in_three_states(self):
        work = tempfile.mkdtemp(prefix="actions_gui_")
        self.addCleanup(shutil.rmtree, work, True)
        out = os.path.join(work, "out.json")
        # the user's other salt packages stay out: one of them asks about shortcut conflicts on every new view
        env = dict(klayout_env(work), ACTIONS_GUI_OUT=out, ACTIONS_GUI_WORK=work, PDK="sky130A")
        p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "actions_gui.py")],
                           env=env, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        self.assertGreater(len(notes["ids"]), 60)
        text = p.stdout + p.stderr
        raised = ["%s %s: %s" % (m.group(1), m.group(2), m.group(3).strip().splitlines()[0])
                  for m in re.finditer(r"KT_BEGIN (\S+) (\S+)\n(.*?)KT_END", text, re.S)
                  if re.search(r"^Warning: \w*(Error|Exception)", m.group(3), re.M)]
        self.assertEqual(raised, [])
        quiet = set(notes["checkable"]) | QUIET
        for state, results in notes["states"].items():
            silent = [aid for aid, r in results.items()
                      if aid not in quiet and not r["seen"] and r["mode"] in ("select", None)]
            self.assertEqual(silent, [], state)


if __name__ == "__main__":
    unittest.main()
