"""Reading RustDRC and RustLVS output (verify.rust.finish), with the JSON the tools write, the technology they are run
for (layout_pdk), and the reference netlist RustLVS is given (reference_netlist); no binary needed.

    python3 -m unittest tests.lvs.test_rust_results
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from klayout_tools.verify import rust


class TestLinkedReference(unittest.TestCase):
    def test_top_renamed_at_both_ends(self):
        # a linked netlist whose top is not named like the cell: its .subckt and an .ends that names it are renamed
        # (RustLVS refuses ".ends does not name ota5t"; KLayout and netgen read either)
        import sys
        import types
        with mock.patch.dict(sys.modules, {"pya": sys.modules.get("pya") or types.ModuleType("pya")}):
            sys.modules.pop("klayout_tools.workbench.lvs", None)
            from klayout_tools.workbench import lvs
        work = tempfile.mkdtemp(prefix="rust_results_")
        self.addCleanup(shutil.rmtree, work, True)
        source = os.path.join(work, "amp.spice")
        with open(source, "w") as f:
            f.write(".subckt amp A Y\nR1 A Y 1k\n.ends amp\n.subckt buf A Y\nR1 A Y 1k\n.ends buf\n")
        link = {"sidecar": {"top": "amp", "instances": {}}, "pdk": "sky130A"}
        session = types.SimpleNamespace(link=lambda *a: link, schematic=lambda *a: source)
        out, _, _ = lvs._schematic_netlist(types.SimpleNamespace(session=session), None, None,
                                           types.SimpleNamespace(name="ota5t"), "sky130A", work)
        with open(out) as f:
            text = f.read()
        self.assertEqual(text, ".subckt ota5t A Y\nR1 A Y 1k\n.ends ota5t\n.subckt buf A Y\nR1 A Y 1k\n.ends buf\n")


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

class TestLayoutPdk(unittest.TestCase):
    @mock.patch.dict(os.environ, {"PDK": "sky130A"})
    def test_layout_technology_takes_precedence(self):
        self.assertEqual(rust.layout_pdk("sg13g2"), "ihp-sg13g2")
        self.assertEqual(rust.layout_pdk("ihp-sg13g2"), "ihp-sg13g2")
        self.assertEqual(rust.layout_pdk("gf180mcu"), "gf180mcuD")
        self.assertEqual(rust.layout_pdk(None), "sky130A")
        self.assertEqual(rust.layout_pdk(None, "gf180mcuD"), "gf180mcuD")
        with self.assertRaises(ValueError):
            rust.layout_pdk("unsupported")
        with self.assertRaises(ValueError):
            rust.layout_pdk("gf180mcu", "sky130A")


class TestReferenceNetlist(unittest.TestCase):
    def test_units_and_widths_per_finger(self):
        # sky130 xschem netlist: microns without a unit, W the total of nf fingers
        self.assertEqual(rust.rustlvs_netlist("XM1 D G S B sky130_fd_pr__nfet_01v8 L=0.5 W=4 nf=2 m=1\n", "sky130A"),
                         "XM1 D G S B sky130_fd_pr__nfet_01v8 L=0.5u W=2u nf=2 m=1\n")
        # gf180mcuD: units already there
        self.assertEqual(rust.rustlvs_netlist("M1 D G S B nfet_03v3 L=0.5u W=4u nf=2\n", "gf180mcuD"),
                         "M1 D G S B nfet_03v3 L=0.5u W=2u nf=2\n")
        # one finger, and a value already in metres
        self.assertEqual(rust.rustlvs_netlist("XM2 D G S B sky130_fd_pr__pfet_01v8 L=1.5e-07 W=1 nf=1\n", "sky130A"),
                         "XM2 D G S B sky130_fd_pr__pfet_01v8 L=0.15u W=1u nf=1\n")

    def test_standard_cell_cdl(self):
        # the PDK's CDL: continuation lines, and parameters the layout does not give (area, perim, sa...) dropped
        cdl = (".SUBCKT sky130_fd_sc_hd__inv_1 A VGND VNB VPB VPWR Y\n"
               "MMIN1 Y A VGND VNB nfet_01v8 m=1 w=0.65 l=0.15 mult=1 sa=0.265\n"
               "+ sb=0.265 sd=0.28 topography=normal area=0.063 perim=1.14\n"
               ".ENDS sky130_fd_sc_hd__inv_1\n")
        self.assertEqual(rust.rustlvs_netlist(cdl, "sky130A").splitlines()[1],
                         "MMIN1 Y A VGND VNB nfet_01v8 m=1 w=0.65u l=0.15u")

    def test_other_lines_unchanged(self):
        text = ".subckt top A B\nx1 A B inv\nXC A B sky130_fd_pr__cap_mim_m3_1 W=30 L=30 MF=2\n.ends\n"
        self.assertEqual(rust.rustlvs_netlist(text, "sky130A"),
                         text.replace("W=30 L=30", "W=30u L=30u"))

    def test_option_scale_and_expressions(self):
        def device(line, pdk="sky130A", before=""):
            return rust.rustlvs_netlist(before + line + "\n", pdk).splitlines()[-1]
        fet = "XM1 D G S B sky130_fd_pr__nfet_01v8 "
        # .option scale is the unit of a bare value; RustLVS refuses the line itself
        scaled = rust.rustlvs_netlist(".option scale=10n\n%sL=50\n+ W=4u nf=2 m=3\n" % fet, "sky130A")
        self.assertEqual(scaled, fet + "L=0.5u W=2u nf=2 m=3\n")
        self.assertEqual(device(fet + "L = 0.5 W='2 * 2' nf='1+1'"), fet + "L=0.5u W=2u nf=2")
        # the simulation netlists' ad and as, with spaces and int(), which RustLVS can't evaluate
        self.assertEqual(device("XM1 D G S B nfet_03v3 L=0.28u W=4u nf=2 ad='int((nf+1)/2) * W/nf * 0.18u' m=1",
                                "gf180mcuD"),
                         "XM1 D G S B nfet_03v3 L=0.28u W=2u nf=2 m=1")
        # CDL: $name=value and a placement
        self.assertEqual(device("M0 2 3 1 4 pfet_05v0 L=6e-07 W=6.81e-06 AD=2.9e-12 m=1 nf=1 $X=0 $T=10 0 0 0",
                                "gf180mcuD"),
                         "M0 2 3 1 4 pfet_05v0 L=0.6u W=6.81u m=1 nf=1")

    def test_parameters_and_blocks(self):
        # a block's own W is not a device's; a device's W that names it is evaluated by RustLVS
        text = (".subckt top D G S B\nXa D G S B pair W=8\n.ends\n"
                ".subckt pair D G S B W=4\nXM1 D G S B sky130_fd_pr__nfet_01v8 L=0.5 W=W nf=2\n.ends\n")
        got = rust.rustlvs_netlist(text, "sky130A")
        self.assertIn("Xa D G S B pair W=8\n", got)
        self.assertIn("L=0.5u W='(W)*1e-06/(2)' nf=2", got)
        self.assertIn("W='(WN)*1/(NF)' nf=NF", rust.rustlvs_netlist(
            ".param WN=4u NF=2\nXM1 D G S B nfet_03v3 L=0.28u W=WN nf=NF\n", "gf180mcuD"))
        # on sky130A, a parameter given only with a unit is in metres already
        self.assertIn("W='(WN)*1/(2)' nf=2", rust.rustlvs_netlist(
            ".param WN=4u\nXM1 D G S B sky130_fd_pr__nfet_01v8 L=0.5 W=WN nf=2\n", "sky130A"))
        # microns and WN=8u in one netlist: the unit of W is not known
        with self.assertRaisesRegex(ValueError, "Cannot convert XM1 for RustLVS: W mixes"):
            rust.rustlvs_netlist(text.replace("W=8", "W=8u"), "sky130A")

    def test_ihp_is_passed_on(self):
        line = "XM1 D G S B sg13_lv_nmos w=1.0u l=0.13u ng=2 m=1\n"
        self.assertEqual(rust.rustlvs_netlist(line, "ihp-sg13g2"), line)

    def test_included_files_go_along(self):
        # the reference is copied to the run directory, so a path relative to it would break; and RustLVS reads
        # nothing after .end
        work = Path(tempfile.mkdtemp(prefix="rust_ref_"))
        self.addCleanup(shutil.rmtree, work, True)
        (work / "src").mkdir()
        (work / "src" / "inv.spice").write_text(".subckt sky130_fd_sc_hd__inv_1 A Y\n.ends\n")
        ref = work / "src" / "top.spice"
        ref.write_text(".include inv.spice\n.subckt top A Y\nx1 A Y sky130_fd_sc_hd__inv_1\n.ends\n.end\n")
        args = rust.reference_netlist(ref, "sky130A", work)
        self.assertEqual(args[0::2], ["--schematic"])            # the cell is defined: no CDL beside it
        self.assertEqual(Path(args[1]).read_text(), ".subckt top A Y\nx1 A Y sky130_fd_sc_hd__inv_1\n.ends\n"
                         ".subckt sky130_fd_sc_hd__inv_1 A Y\n.ends\n")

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
