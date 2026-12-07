"""Signoff results that must not read as clean when they are not (roadmap VER-7): netgen's property errors.

    python3 -m unittest tests.lvs.test_signoff_results
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import PDK_ROOT

from klayout_tools.verify import signoff

HAVE_NETGEN = shutil.which("netgen") is not None and os.path.isdir(os.path.join(PDK_ROOT, "sky130A", "libs.tech",
                                                                                "netgen"))

# The end of netgen's report (sky130A setup, iic-osic-tools 2026.08) for one device of W = 1 against a schematic of W = 2.
PROPERTY_ERRORS = """Cell pin lists are equivalent.
Device classes HW_FET and HW_FET are equivalent.

Final result: Circuits match uniquely.
Property errors were found.

The following cells had property errors:
 HW_FET
"""


class TestNetgenMatched(unittest.TestCase):
    def test_property_errors_are_not_a_match(self):
        self.assertFalse(signoff.netgen_matched(PROPERTY_ERRORS))
        self.assertTrue(signoff.netgen_matched("Device classes T and T are equivalent.\n\n"
                                               "Final result: Circuits match uniquely.\n"))
        self.assertFalse(signoff.netgen_matched("Netlists do not match.\n\nFinal result: Netlists do not match.\n"))
        self.assertFalse(signoff.netgen_matched("Circuits match uniquely.\n"))     # no final result


@unittest.skipUnless(HAVE_NETGEN, "needs netgen and sky130A")
class TestNetgenProperties(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_netgen_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def lvs(self, w):
        spice = os.path.join(self.work, "ext.spice")
        with open(spice, "w") as f:
            f.write(".subckt HW_FET S D G B\nX0 D G S B sky130_fd_pr__nfet_01v8 w=%g l=0.15\n.ends\n" % w)
        return signoff.netgen_lvs(spice, "HW_FET", "sky130_fd_pr__nfet_01v8", 2.0, 0.15, self.work)

    def test_a_width_error_is_not_a_match(self):
        ok, text = self.lvs(2.0)
        self.assertTrue(ok, text[-500:])
        ok, text = self.lvs(1.0)
        self.assertIn("Property errors were found", text)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
