"""DRC and extracted connectivity of CC_ARRAY poly resistor banks and strings."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC


@unittest.skipUnless(HAVE_MAGIC and shutil.which("netgen"), "needs klayout, Magic and netgen")
class TestResistorArrays(unittest.TestCase):
    def test_drc_and_lvs(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import matching
        from klayout_tools.verify import signoff

        cases = (
            ("sky130A", "sky130_tools", "sky130_magic/sky130_fd_pr__res_xhigh_po_0p35", "l=5 guard=0",
             "sky130_fd_pr__res_xhigh_po_0p35 L=5"),
            ("gf180mcuD", "gf180mcu_tools", "gf180mcu_magic/ppolyf_u_1k", "w=1 l=5 guard=1",
             "ppolyf_u_1k r_width=1u r_length=5u"),
        )
        for pdk, lib, unit, params, model in cases:
            kmp.register(pdk)
            matching.register()
            for route, tie in (("res_series", "S"), ("res_parallel", "DUM")):
                with self.subTest(pdk=pdk, route=route), tempfile.TemporaryDirectory(prefix="cc_res_") as work:
                    layout = db.Layout()
                    layout.dbu = 0.001
                    top = layout.create_cell("CC_ARRAY", lib, {
                        "unit": unit, "unit_params": params, "devices": "A:2,B:2", "override": "AB/BA",
                        "route": route, "dummies": "ring", "dummy_tie": tie,
                        "overlap_guards": pdk == "gf180mcuD" and route == "res_parallel",
                    })
                    self.assertEqual(top.child_instances(), 16)
                    name = top.name
                    gds = os.path.join(work, "res.gds")
                    layout.write(gds)
                    drc = signoff.klayout_drc(gds, name, work, pdk)
                    if pdk == "gf180mcuD":
                        drc.pop("DCF.1a", None)  # standalone unit array has no chip-level dummy COMP fill
                    self.assertEqual(drc, {})
                    self.assertEqual(signoff.magic_drc(gds, name, work, pdk), {})
                    spice, _ = signoff.extract(gds, name, work, pdk)

                    # The expected netlist is independent of the router's plan.
                    pins = "A_P A_N B_P B_N B"
                    if tie == "DUM":
                        pins += " DUM"
                    lines = [f".subckt {name} {pins}"]
                    for dev in "AB":
                        middle = f"{dev}_MID"
                        ends = [(f"{dev}_P", middle), (middle, f"{dev}_N")] if route == "res_series" else [
                            (f"{dev}_P", f"{dev}_N")] * 2
                        for i, (positive, negative) in enumerate(ends):
                            lines.append(f"X{dev}{i} {positive} {negative} B {model}")
                    dummy = "DUM" if tie == "DUM" else "B"
                    lines.extend(f"XD{i} {dummy} {dummy} B {model}" for i in range(12))
                    ref = Path(work) / "reference.spice"
                    ref.write_text("\n".join(lines + [".ends", ""]))
                    setup = os.path.join(signoff.PDK_ROOT, pdk, "libs.tech", "netgen", pdk + "_setup.tcl")
                    report = Path(work) / "lvs.txt"
                    result = subprocess.run(["netgen", "-batch", "lvs", f"{spice} {name}", f"{ref} {name}",
                                             setup, str(report)], cwd=work, capture_output=True, text=True, timeout=120)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("Circuits match uniquely", report.read_text())

    def test_gf180_units_without_guard(self):
        """ppolyf_u_1k units with guard=0: the placer keeps their salicide block SB.2 apart and merges their RESISTOR
        markers (HRES.1); the substrate ring the router draws round them clears their pplus (PP.2) and the
        resistors (HRES.6; Magic's 0.7 um from resistor poly to diffusion)."""
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import matching
        from klayout_tools.verify import signoff

        kmp.register("gf180mcuD")
        matching.register()
        for route in ("res_series", "none"):
            with self.subTest(route=route), tempfile.TemporaryDirectory(prefix="cc_res_") as work:
                layout = db.Layout()
                layout.dbu = 0.001
                top = layout.create_cell("CC_ARRAY", "gf180mcu_tools", {
                    "unit": "gf180mcu_magic/ppolyf_u_1k", "unit_params": "w=1 l=5 guard=0", "devices": "A:2,B:2",
                    "override": "AB/BA", "route": route, "dummies": "ring", "dummy_tie": "S",
                })
                self.assertEqual(top.child_instances(), 16)
                gds = os.path.join(work, "res.gds")
                layout.write(gds)
                self.assertEqual(signoff.pcell_error_count(gds, top.name), {})
                drc = signoff.klayout_drc(gds, top.name, work, "gf180mcuD")
                drc.pop("DCF.1a", None)  # standalone unit array has no chip-level dummy COMP fill
                self.assertEqual(drc, {})
                self.assertEqual(signoff.magic_drc(gds, top.name, work, "gf180mcuD"), {})
