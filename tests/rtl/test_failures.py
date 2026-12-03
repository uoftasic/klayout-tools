"""A failed LibreLane run in plain words (``rtl.explain_failure``). The logs in tests/rtl/logs are the closing
messages of real runs (the buck controller in rooms 18, 30, 36 and 40 um square; 44 um passes).

    python3 -m unittest tests.rtl.test_failures
"""

import os
import unittest

from tests.power._util import PY  # noqa: F401  (puts python/ on the path)

from klayout_tools.rtl import blocks as rtl  # noqa: E402

LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")


def _log(name):
    with open(os.path.join(LOGS, name)) as f:
        return f.read()


class TestExplainFailure(unittest.TestCase):
    def test_utilization(self):
        got = rtl.explain_failure(_log("utilization.log"))
        self.assertEqual(got["headline"], "The logic does not fit: it needs 122.188% of the room's core area.")
        self.assertIn("bigger", got["advice"])
        self.assertEqual(got["step"], "OpenROAD.GlobalPlacementSkipIO")
        self.assertEqual(got["detail"], "[GPL-0301] Utilization 122.188 % exceeds 100%.")

    def test_detailed_placement(self):
        got = rtl.explain_failure(_log("detailed_placement.log"))
        self.assertEqual(got["headline"], "The cells could not be placed legally: the room is too full.")
        self.assertEqual(got["step"], "OpenROAD.RepairDesignPostGPL")

    def test_cell_does_not_fit(self):
        got = rtl.explain_failure(_log("cell_does_not_fit.log"))
        self.assertEqual(got["headline"], "The room is too small: a 7.360 × 2.720 µm cell does not fit in its core.")
        self.assertEqual(got["step"], "OpenROAD.Floorplan")

    def test_power_straps(self):
        got = rtl.explain_failure(_log("pdn_too_narrow.log"))
        self.assertEqual(got["headline"], "The room is too small for the power straps on met4 (18.86 µm available).")
        self.assertEqual(got["step"], "OpenROAD.GeneratePDN")

    def test_other_errors(self):
        cases = {
            "[12:00:00] [E] The following error was encountered while running the flow: Checker.SetupViolations "
            "failed with the following errors: There are 3 setup violations in the design.":
                "Timing is not met: setup violations.",
            "ERROR: Parser error in line 12: syntax error": "The Verilog has an error.",
            'Error: no files matched glob pattern "/pdk/x.tlef"': "A file LibreLane needs is missing: /pdk/x.tlef.",
            "[E] something nobody has seen before": "LibreLane stopped.",
        }
        for text, headline in cases.items():
            self.assertEqual(rtl.explain_failure(text)["headline"], headline, text)
        self.assertEqual(rtl.explain_failure("[E] something nobody has seen before")["detail"],
                         "something nobody has seen before")


if __name__ == "__main__":
    unittest.main()
