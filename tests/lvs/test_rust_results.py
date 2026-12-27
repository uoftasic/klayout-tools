"""Reading RustDRC and RustLVS output (verify.rust.finish), with the JSON the tools write, and the reference netlist
RustLVS is given (verify.rust.reference_netlist); no binary needed.

    python3 -m unittest tests.lvs.test_rust_results
"""

import json
import os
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



class TestReferenceNetlist(unittest.TestCase):
    def test_units_and_widths_per_finger(self):
        # sky130 xschem netlist: microns without a unit, W the total of nf fingers
        self.assertEqual(rust.rustlvs_netlist("XM1 D G S B sky130_fd_pr__nfet_01v8 L=0.5 W=4 nf=2 m=1\n"),
                         "XM1 D G S B sky130_fd_pr__nfet_01v8 L=0.5u W=2u nf=2 m=1\n")
        # gf180mcuD: units already there
        self.assertEqual(rust.rustlvs_netlist("M1 D G S B nfet_03v3 L=0.5u W=4u nf=2\n"),
                         "M1 D G S B nfet_03v3 L=0.5u W=2u nf=2\n")
        # one finger, and a value already in metres, stay as they are
        self.assertEqual(rust.rustlvs_netlist("XM2 D G S B sky130_fd_pr__pfet_01v8 L=1.5e-07 W=1 nf=1\n"),
                         "XM2 D G S B sky130_fd_pr__pfet_01v8 L=1.5e-07 W=1u nf=1\n")

    def test_standard_cell_cdl(self):
        # the PDK's CDL: continuation lines, and parameters the layout does not give (area, perim, sa...) dropped
        cdl = (".SUBCKT sky130_fd_sc_hd__inv_1 A VGND VNB VPB VPWR Y\n"
               "MMIN1 Y A VGND VNB nfet_01v8 m=1 w=0.65 l=0.15 mult=1 sa=0.265\n"
               "+ sb=0.265 sd=0.28 topography=normal area=0.063 perim=1.14\n"
               ".ENDS sky130_fd_sc_hd__inv_1\n")
        self.assertEqual(rust.rustlvs_netlist(cdl).splitlines()[1], "MMIN1 Y A VGND VNB nfet_01v8 m=1 w=0.65u l=0.15u")

    def test_other_lines_unchanged(self):
        text = ".subckt top A B\n*.PININFO A:I B:O\nx1 A B inv\nXC A B sky130_fd_pr__cap_mim_m3_1 W=30 L=30 MF=2\n.ends\n"
        self.assertEqual(rust.rustlvs_netlist(text),
                         text.replace("W=30 L=30", "W=30u L=30u"))

    def test_command_passes_the_copy_and_the_cells(self):
        work = Path(tempfile.mkdtemp(prefix="rust_ref_"))
        self.addCleanup(shutil.rmtree, work, True)
        lib = work / "pdks" / "sky130A" / "libs.ref" / "sky130_fd_sc_hd" / "cdl"
        lib.mkdir(parents=True)
        (lib / "sky130_fd_sc_hd.cdl").write_text("MMIN1 Y A VGND VNB nfet_01v8 w=0.65 l=0.15 area=0.063\n")
        ref = work / "top.spice"
        ref.write_text("x1 A Y VGND VGND VPWR VPWR sky130_fd_sc_hd__inv_1\nXM1 D G S B sky130_fd_pr__nfet_01v8 L=1 W=2\n")
        old = os.environ.get("PDK_ROOT")
        os.environ["PDK_ROOT"] = str(work / "pdks")
        try:
            args = rust.reference_netlist(ref, "sky130A", work)
        finally:
            if old is None:
                del os.environ["PDK_ROOT"]
            else:
                os.environ["PDK_ROOT"] = old
        self.assertEqual(args, ["--schematic", str(work / "rustlvs_reference.spice"), "--cell-cdl", str(work / "stdcells.cdl")])
        self.assertIn("L=1u W=2u", (work / "rustlvs_reference.spice").read_text())
        self.assertEqual((work / "stdcells.cdl").read_text(), "MMIN1 Y A VGND VNB nfet_01v8 w=0.65u l=0.15u\n")
        self.assertEqual(ref.read_text().count("L=1 W=2"), 1)     # the reference itself is not changed

    def test_a_reference_named_like_manual_modes_is_kept(self):
        # Manual mode writes the picked netlist to <run>/reference.spice; the converted copy must not replace it
        work = Path(tempfile.mkdtemp(prefix="rust_ref_"))
        self.addCleanup(shutil.rmtree, work, True)
        ref = work / "reference.spice"
        ref.write_text("XM1 D G S B sky130_fd_pr__nfet_01v8 L=1 W=2\n")
        args = rust.reference_netlist(ref, "sky130A", work)
        self.assertNotEqual(Path(args[1]), ref)
        self.assertEqual(ref.read_text(), "XM1 D G S B sky130_fd_pr__nfet_01v8 L=1 W=2\n")


if __name__ == "__main__":
    unittest.main()
