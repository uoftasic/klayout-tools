"""Verify > Sign off's background job (``verify.signoff_run``): Magic DRC and netgen LVS of the 5T OTA, run the
way the menu runs it (a fresh Python from ``command``), and the summary the menu shows.

    python3 -m unittest tests.lvs.test_signoff_run      (about a minute; needs Magic, netgen and sky130A)
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(REPO, "python")
if PY not in sys.path:
    sys.path.insert(0, PY)

from klayout_tools.verify import signoff_run  # noqa: E402

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")
HAVE = all(shutil.which(t) for t in ("magic", "netgen")) and os.path.isdir("/foss/pdks/sky130A")


class TestSummary(unittest.TestCase):
    def test_summary(self):
        # the menu's message and Issues lines, without KLayout (workbench.signoff imports pya)
        from unittest import mock
        with mock.patch.dict(sys.modules, {"pya": sys.modules.get("pya") or type(sys)("pya")}):
            sys.modules.pop("klayout_tools.workbench.signoff", None)
            from klayout_tools.workbench import signoff
        clean, msg, issues = signoff.summary({"magic_drc": {}, "netgen": {"matched": True, "report": "r"},
                                              "errors": {}})
        self.assertEqual((clean, msg, issues), (True, "Sign off: Magic DRC clean, netgen LVS match", []))
        clean, msg, issues = signoff.summary({"magic_drc": {"met1.2": 3}, "netgen": None,
                                              "errors": {"netgen": "boom"}})
        self.assertFalse(clean)
        self.assertEqual(msg, "Sign off: Magic DRC 3 errors, netgen did not run")
        self.assertEqual(issues, ["netgen LVS did not run: boom", "Magic DRC  ·  met1.2 (3)"])


@unittest.skipUnless(HAVE, "needs Magic, netgen and sky130A")
class TestOta(unittest.TestCase):
    def test_ota_is_clean_and_matches(self):
        work = tempfile.mkdtemp(prefix="kt_signoff_run_")
        self.addCleanup(shutil.rmtree, work, True)
        cmd = signoff_run.command(os.path.join(OTA, "ota5t.gds"), "ota5t", os.path.join(OTA, "ota5t.spice"), work,
                                  "sky130A")
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=dict(os.environ, PDK="sky130A"),
                           stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr[-800:])
        with open(os.path.join(work, signoff_run.RESULT)) as f:
            out = json.load(f)
        self.assertEqual(out["errors"], {})
        self.assertEqual(out["magic_drc"], {})
        self.assertTrue(out["netgen"]["matched"], out["netgen"]["report"])


if __name__ == "__main__":
    unittest.main()
