"""Reading RustDRC and RustLVS output (verify.rust.finish), with the JSON the tools write; no binary needed.

    python3 -m unittest tests.lvs.test_rust_results
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from klayout_tools.verify import rust


class TestFinish(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="rust_results_"))
        self.addCleanup(shutil.rmtree, self.work, True)

    def test_unverified_drc_says_why(self):
        # RustDRC 8a6ebd5 on a --top the GDS does not have: exit 2, the reason under "diagnostic", empty stderr
        report = {"schema": "rusteda.v1", "ok": False, "status": "unverified",
                  "diagnostic": {"code": "layout.top", "message": 'cell "buck_hw" does not exist'}}
        with self.assertRaisesRegex(ValueError, r'exit 2\)\. cell "buck_hw" does not exist'):
            rust.finish("drc", self.work, 2, json.dumps(report), "")

    def test_unverified_lvs_says_why(self):
        report = {"schema": "rusteda.v1", "ok": False, "verdict": "unverified",
                  "error": {"code": "undefined_subcircuit", "message": "ldo/xrt: missing definition"}}
        with self.assertRaisesRegex(ValueError, r"exit 2\)\. ldo/xrt: missing definition$"):
            rust.finish("lvs", self.work, 2, json.dumps(report), "")

    def test_verdicts(self):
        (self.work / "drc.lyrdb").write_text("<report-database/>")
        self.assertEqual(rust.finish("drc", self.work, 0, json.dumps({"status": "clean"}), ""), "RustDRC clean")
        self.assertEqual(rust.finish("lvs", self.work, 1, json.dumps({"verdict": "fail"}), ""), "RustLVS mismatch")


if __name__ == "__main__":
    unittest.main()
