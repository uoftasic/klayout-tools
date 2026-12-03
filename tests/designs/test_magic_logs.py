"""Magic signoff runs fail when Magic could not read their input (roadmap VER-7)."""

from pathlib import Path
import tempfile
import unittest

from klayout_tools.verify import signoff
from tests.power._util import HAVE_MAGIC, REPO

OTA = Path(REPO) / "designs" / "ota5t" / "sky130A" / "ota5t.gds"


class TestMagicFailureLines(unittest.TestCase):
    def test_lines_magic_prints_on_bad_input(self):
        # Copied from Magic 8.3 in the pinned image: a misspelt top cell, then a missing GDS.
        self.assertEqual(signoff.magic_failure("Loading...\nCell no_such_cell couldn't be read\nNo such file or directory"),
                         "Cell no_such_cell couldn't be read")
        self.assertIsNotNone(signoff.magic_failure(
            "Cannot open /x.gds.gds, /x.gds.strm or /x.gds to read GDS-II stream input."))
        self.assertIsNotNone(signoff.magic_failure("Error parsing \"drc.tcl\""))

    def test_clean_run_output(self):
        self.assertIsNone(signoff.magic_failure(
            "WARNING: RLIMIT_NOFILE is above 1024 and Tcl_Version<9 this may cause runtime issues\n"
            "Warning: Calma reading is not undoable!  I hope that's OK.\nNo errors found.\nMDRC_DONE"))


@unittest.skipUnless(HAVE_MAGIC, "needs Magic and sky130A")
class TestMagicRuns(unittest.TestCase):
    def test_misspelt_top_cell_is_not_clean(self):
        for run in (signoff.magic_drc, signoff.extract):
            with self.subTest(run.__name__), tempfile.TemporaryDirectory() as work:
                with self.assertRaisesRegex(RuntimeError, "couldn't be read"):
                    run(str(OTA), "no_such_cell", work)

    def test_reference_design_still_runs(self):
        with tempfile.TemporaryDirectory() as work:
            self.assertEqual(signoff.magic_drc(str(OTA), "ota5t", work), {})
        with tempfile.TemporaryDirectory() as work:
            self.assertEqual(len(signoff.extract(str(OTA), "ota5t", work)[1]), 8)


if __name__ == "__main__":
    unittest.main()
