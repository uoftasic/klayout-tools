"""The xschem contract's schematic fixtures (docs/contracts/xschem/fixtures/sch) behave as the contract says.

* the DUT ``inv.sch`` imports with no unmapped devices (XM1, XM2);
* the testbench ``tb_inv.sch`` is netlisted with its sources when ``lvs_ignore`` is off, and without them
  (``lvs_ignore=open`` on VDD and VIN) when it is on, while the DUT instance stays (symbols.md, The rule).

    python3 -m unittest tests.schematic.test_xschem_contract      (a few seconds; needs xschem)
"""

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

from klayout_tools.schematic import importer, netlist, xschem  # noqa: E402

SCH = os.path.join(REPO, "docs", "contracts", "xschem", "fixtures", "sch")
HAVE_XSCHEM = shutil.which("xschem") is not None


@unittest.skipUnless(HAVE_XSCHEM and os.path.isfile(xschem.xschemrc("sky130A")),
                     "needs xschem and the sky130A xschemrc")
class Fixtures(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_contract_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_dut_imports_with_nothing_unmapped(self):
        path = xschem.netlist(os.path.join(SCH, "inv.sch"), "sky130A", self.work)
        instances, unmapped = importer.plan(netlist.read_file(path), "sky130A")
        self.assertEqual(sorted(instances), ["XM1", "XM2"])
        self.assertEqual(unmapped, [])

    def test_testbench_sources_leave_the_import(self):
        # SCH-11: the importer netlists with lvs_ignore 1, so stimulus sources (lvs_ignore=open) are not unmapped.
        # (A testbench is never imported; its SIMCMD lines would be. Only the sources matter here.)
        path = xschem.netlist(os.path.join(SCH, "tb_inv.sch"), "sky130A", self.work)
        instances, unmapped = importer.plan(netlist.read_file(path), "sky130A")
        self.assertFalse([u for u in unmapped if u.split()[0] in ("VDD", "VIN")], unmapped)
        self.assertEqual(sorted(instances), ["x1/XM1", "x1/XM2"])

    def _lvs_elements(self, ignore):
        out = os.path.join(self.work, "lvs%d" % ignore)
        tcl = "set lvs_netlist 1; set top_is_subckt 1; set lvs_ignore %d; append XSCHEM_LIBRARY_PATH :%s" % (
            ignore, SCH)
        env = dict(os.environ, PDK="sky130A")
        subprocess.run(["xschem", "--rcfile", xschem.xschemrc("sky130A"), "-q", "-x", "-r", "-n", "-o", out,
                        "--tcl", tcl, os.path.join(SCH, "tb_inv.sch")], cwd=SCH, env=env, capture_output=True,
                       timeout=60, stdin=subprocess.DEVNULL)
        with open(os.path.join(out, "tb_inv.spice")) as f:
            text = f.read()
        top = text.split(".subckt tb_inv", 1)[1].split(".ends", 1)[0]
        return sorted(line.split()[0] for line in top.splitlines() if line and line[0] in "VvIiXx")  # elements, not code

    def test_lvs_ignore_drops_the_testbench_sources(self):
        self.assertEqual(self._lvs_elements(0), ["VDD", "VIN", "x1"])
        self.assertEqual(self._lvs_elements(1), ["x1"])


if __name__ == "__main__":
    unittest.main()
