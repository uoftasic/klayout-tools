"""Testbench configs (roadmap SIM-1): views bound per cell and per instance path, copies for mixed bindings,
extracted netlists wrapped with the schematic's ports, then the 5T OTA simulated from its schematic and from its
kpex netlists.

    python3 -m unittest tests.sim.test_config
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.power._util import PY

if PY not in sys.path:
    sys.path.insert(0, PY)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CELLS = """* cells
.subckt amp IN OUT VDD VSS B
XM1 OUT IN VSS B sky130_fd_pr__nfet_01v8 W=1 L=0.15
.ends
.subckt pair A1 A2 O1 O2 VDD VSS
XA A1 O1 VDD VSS VSS amp
XB A2 O2 VDD VSS VSS amp
.ends
"""
TB = """* test bench
.include cells.spice
X1 a b o1 o2 vdd 0 pair
X2 a o3 vdd 0 0 amp
.subckt local P Q
XL P Q vdd 0 0 amp
.ends
.control
.endc
.end
"""
EXTRACTED = """* kpex
.SUBCKT amp IN OUT VDD sky130_gnd
X$1 OUT.P0.nsdm IN.P0.poly sky130_gnd.x sky130_gnd sky130_fd_pr__nfet_01v8 l=0.15 w=1
Rext_1 IN IN.P0.poly 10
Cext_1 OUT sky130_gnd 1f
.ENDS amp
"""


class TestAssemble(unittest.TestCase):
    def setUp(self):
        from klayout_tools.sim import config
        self.config = config
        self.dir = tempfile.mkdtemp(prefix="sim_cfg_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        for name, text in (("cells.spice", CELLS), ("tb.spice", TB), ("amp_rc.spice", EXTRACTED)):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write(text)
        self.tb = os.path.join(self.dir, "tb.spice")

    def assemble(self, **kw):
        cfg = self.config.Config(views={"amp": {"rc": "amp_rc.spice", "c": "amp_rc.spice"}}, base=self.dir, **kw)
        deck, notes = self.config.assemble(self.tb, cfg, os.path.join(self.dir, "work"))
        with open(deck) as f:
            text = f.read()
        cells = text.split("\n")[2].split(None, 1)[1]
        with open(cells) as f:
            return text, f.read(), notes

    def test_missing_and_stale_netlists_read_as_the_contract_says(self):
        # docs/contracts/xschem/sim-config.md, Netlist source: xschem-tools matches these two texts to offer
        # extraction with --extract
        gds = os.path.join(self.dir, "amp.gds")
        open(gds, "w").close()
        cfg = self.config.Config(cells={"amp": "rc"}, layouts={"amp": "amp.gds"}, base=self.dir)
        work = os.path.join(self.dir, "work")
        with self.assertRaisesRegex(self.config.ConfigError, r"^amp: no rc netlist \(.+\); extract it"):
            self.config.assemble(self.tb, cfg, work)
        path, _ = self.config.extracted_path(cfg, "amp", "rc", self.dir)
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write(EXTRACTED)
        os.utime(path, (1, 1))
        _, notes = self.config.assemble(self.tb, cfg, work)
        self.assertIn("amp: the rc netlist is older than %s" % gds, notes)

    def test_includes_with_spaces_and_inc(self):
        # .include and .inc are read for subcircuits; relative paths are made absolute, and quoted when the
        # folder has a space; a .lib line keeps its section
        folder = os.path.join(self.dir, "models dir")
        os.makedirs(folder)
        with open(os.path.join(folder, "more.spice"), "w") as f:
            f.write(".subckt buf A Y\nR1 A Y 1\n.ends\n")
        tb = os.path.join(self.dir, "tb_inc.spice")
        with open(tb, "w") as f:
            f.write('* includes\n.inc "models dir/more.spice"\n.include cells.spice\n'
                    '.lib "models dir/corners.lib" tt\nX1 a y buf\nX2 a o vdd 0 0 amp\n.end\n')
        cfg = self.config.Config(views={"amp": {"rc": "amp_rc.spice"}}, base=self.dir, cells={"buf": "schematic"})
        deck, _ = self.config.assemble(tb, cfg, os.path.join(self.dir, "work"))
        with open(deck) as f:
            text = f.read()
        self.assertIn('.inc "%s"' % os.path.join(folder, "more.spice"), text)
        self.assertIn('.lib "%s" tt' % os.path.join(folder, "corners.lib"), text)
        self.assertIn(".include %s" % os.path.join(self.dir, "cells.spice"), text)

    def test_unused_cell_binding_is_reported(self):
        with self.assertRaisesRegex(self.config.ConfigError, "AMP"):
            self.assemble(cells={"AMP": "rc"})

    def test_cell_binding_under_an_extracted_parent_is_used(self):
        with open(os.path.join(self.dir, "pair_rc.spice"), "w") as f:
            f.write(".SUBCKT pair A1 A2 O1 O2 VDD sky130_gnd\nR1 A1 O1 1\nR2 A2 O2 1\n.ENDS pair\n")
        tb = os.path.join(self.dir, "tb_pair.spice")
        with open(tb, "w") as f:
            f.write("* pair only\n.include cells.spice\nX1 a b o1 o2 vdd 0 pair\n.end\n")
        # amp is bound, but the whole testbench is extracted, so only pair's rc view is used (sim.config.compare
        # keeps the cell bindings for every view)
        cfg = self.config.Config(default="rc", cells={"amp": "schematic"}, base=self.dir,
                                 views={"pair": {"rc": "pair_rc.spice"}})
        deck, _ = self.config.assemble(tb, cfg, os.path.join(self.dir, "work"))
        with open(deck) as f:
            self.assertIn("pair__rc", f.read())

    def test_nested_view_preserves_parent_parameters_and_pin_case(self):
        with open(os.path.join(self.dir, "cells.spice"), "w") as f:
            f.write(CELLS.replace(".subckt pair A1 A2 O1 O2 VDD VSS",
                                  ".subckt pair A1 A2 O1 O2 VDD VSS params: trim=900"))
        with open(os.path.join(self.dir, "amp_rc.spice"), "w") as f:
            f.write(EXTRACTED.replace("amp IN OUT VDD", "amp in out vdd"))
        _, cells, _ = self.assemble(instances={"X1.XA": "rc"})
        self.assertIn(".subckt pair__cfg1 A1 A2 O1 O2 VDD VSS params: trim=900", cells)
        self.assertIn("Xpex IN OUT VDD", cells)

    def test_schematic_is_unchanged(self):
        text, cells, notes = self.assemble()
        self.assertIn("X1 a b o1 o2 vdd 0 pair", text)
        self.assertIn(".include %s" % os.path.join(self.dir, "cells.spice"), text)
        self.assertNotIn(".subckt", cells)
        self.assertEqual(notes, [])

    def test_cell_binding_reaches_every_instance(self):
        text, cells, notes = self.assemble(cells={"amp": "rc"})
        self.assertIn("X2 a o3 vdd 0 0 amp__rc", text)
        self.assertIn("XL P Q vdd 0 0 amp", text, "the testbench's own subcircuits are left alone")
        self.assertIn(".subckt pair__cfg1 A1 A2 O1 O2 VDD VSS", cells)
        self.assertIn("XA A1 O1 VDD VSS VSS amp__rc", cells)
        self.assertIn(".SUBCKT amp__rc_x IN OUT VDD sky130_gnd", cells)
        self.assertIn(".ENDS amp__rc_x", cells)
        # ports by name; two schematic ports missing from the layout: the substrate goes to ground, both open
        self.assertIn(".subckt amp__rc IN OUT VDD VSS B\nXpex IN OUT VDD 0 amp__rc_x", cells)
        self.assertIn("schematic ports not in the layout, left open: VSS, B", " ".join(notes))
        self.assertEqual(cells.count(".subckt amp__rc "), 1)

    def test_instance_binding_makes_a_copy(self):
        text, cells, _ = self.assemble(instances={"X1.XB": "c"})
        self.assertIn("X1 a b o1 o2 vdd 0 pair__cfg1", text)
        self.assertIn("X2 a o3 vdd 0 0 amp\n", text)
        self.assertIn("XA A1 O1 VDD VSS VSS amp\n", cells)
        self.assertIn("XB A2 O2 VDD VSS VSS amp__c\n", cells)

    def test_instance_beats_cell(self):
        text, cells, _ = self.assemble(cells={"amp": "rc"}, instances={"X2": "schematic"})
        self.assertIn("X2 a o3 vdd 0 0 amp\n", text)
        self.assertIn("amp__rc", cells)

    def test_substrate_is_the_one_missing_port(self):
        with open(os.path.join(self.dir, "amp_rc.spice"), "w") as f:
            f.write(EXTRACTED.replace("VDD sky130_gnd", "VDD VSS sky130_gnd"))
        _, cells, notes = self.assemble(cells={"amp": "rc"})
        self.assertIn("Xpex IN OUT VDD VSS B amp__rc_x", cells)
        self.assertIn("the substrate is B", " ".join(notes))

    def test_substrate_given(self):
        _, cells, notes = self.assemble(cells={"amp": "rc"}, substrate={"amp": "VSS"})
        self.assertIn("Xpex IN OUT VDD VSS amp__rc_x", cells)
        self.assertIn("left open: B", " ".join(notes))

    def test_devices_view_drops_parasitics(self):
        cfg = self.config.Config(cells={"amp": "devices"}, views={"amp": {"devices": "amp_rc.spice"}},
                                 base=self.dir)
        deck, _ = self.config.assemble(self.tb, cfg, os.path.join(self.dir, "work"))
        with open(os.path.join(self.dir, "work", "tb.schematic.cells.spice")) as f:
            cells = f.read()
        self.assertIn("X$1", cells)
        self.assertNotIn("Rext_1", cells)
        self.assertNotIn("Cext_1", cells)

    def test_errors(self):
        C = self.config
        with self.assertRaisesRegex(C.ConfigError, "unknown view"):
            C.Config(cells={"amp": "layout"})
        with self.assertRaisesRegex(C.ConfigError, "not in the testbench"):
            self.assemble(instances={"X9": "rc"})
        with self.assertRaisesRegex(C.ConfigError, "no layout"):
            C.assemble(self.tb, C.Config(cells={"amp": "rc"}), os.path.join(self.dir, "w2"))
        bad = EXTRACTED.replace("VDD sky130_gnd", "VDD EXTRA sky130_gnd")
        with open(os.path.join(self.dir, "amp_rc.spice"), "w") as f:
            f.write(bad)
        with self.assertRaisesRegex(C.ConfigError, "layout ports not in the schematic: EXTRA"):
            self.assemble(cells={"amp": "rc"})

    def test_default_falls_back_to_schematic(self):
        cfg = self.config.Config(default="rc")
        deck, notes = self.config.assemble(self.tb, cfg, os.path.join(self.dir, "w3"))
        self.assertIn("X2: no rc view, simulated from the schematic", notes)

    def test_deck_only(self):
        # SIM-8: --deck-only writes the deck and prints its path; nothing runs (no ngspice needed)
        import contextlib
        import io
        from klayout_tools.sim.__main__ import main
        path = os.path.join(self.dir, "tb.sim.json")
        with open(path, "w") as f:
            f.write('{"version": "0.6.1", "models": {"pdk": "sky130A", "corner": "tt"}, '
                    '"analyses": [{"type": "op"}], "cells": {"amp": "rc"}, "views": {"amp": {"rc": "amp_rc.spice"}}}')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(self.config, "simulate", side_effect=AssertionError):
            code = main([self.tb, "--config", path, "--deck-only", "--work", os.path.join(self.dir, "w")])
        self.assertEqual(code, 0)
        deck = out.getvalue().splitlines()[0]
        self.assertTrue(os.path.isfile(deck), deck)

    def test_load_and_table(self):
        path = os.path.join(self.dir, "cfg.json")
        with open(path, "w") as f:
            f.write('{"default": "c", "layouts": {"amp": "amp.gds"}}')
        cfg = self.config.Config.load(path)
        self.assertEqual(cfg.path(cfg.layouts["amp"]), os.path.join(self.dir, "amp.gds"))
        with open(path, "w") as f:
            f.write('{"defualt": "c"}')
        with self.assertRaisesRegex(self.config.ConfigError, "unknown keys defualt"):
            self.config.Config.load(path)
        # SIM-8: the xschem contract's configs load (their analyses are in xschem's netlist); another major doesn't
        fixtures = os.path.join(REPO, "docs", "contracts", "xschem", "fixtures", "sim-config", "valid")
        for name in sorted(os.listdir(fixtures)):
            cfg = self.config.Config.load(os.path.join(fixtures, name))
            self.assertIn("analyses", cfg.contract, name)
        with open(path, "w") as f:
            f.write('{"version": "1.0.0", "models": {"pdk": "sky130A"}, "analyses": [{"type": "op"}]}')
        with self.assertRaisesRegex(self.config.ConfigError, "contract 0.x"):
            self.config.Config.load(path)
        text = self.config.table({"schematic": {"a0": 10.0}, "rc": {"a0": 9.0, "x": 1.0}})
        self.assertIn("(-10.0%)", text)
        self.assertIn("—", text)


@unittest.skipUnless(shutil.which("kpex") and shutil.which("ngspice") and os.path.isdir("/foss/pdks/sky130A"),
                     "needs kpex, ngspice and sky130A")
class TestOta(unittest.TestCase):
    """The 5T OTA testbench from its schematic and from its layout, extracted by the config (RC): the gain within
    5%, the unity-gain frequency within 15% (measured Nov 30, 2026: +2.0% and +6.0%, of which the parasitics
    -1.5%; the rest is the extracted device parameters)."""

    def test_schematic_against_rc(self):
        from klayout_tools.sim import config
        src = os.path.join(REPO, "designs", "ota5t", "sky130A")
        work = tempfile.mkdtemp(prefix="sim_ota_")
        self.addCleanup(shutil.rmtree, work, True)
        for name in ("tb_ota5t.spice", "ota5t.spice", "ota5t.gds"):
            shutil.copy(os.path.join(src, name), work)
        results, notes = config.compare(os.path.join(work, "tb_ota5t.spice"), ("schematic", "rc"), extract=True)
        self.assertIn("ota5t: extracted rc from %s" % os.path.join(work, "ota5t.gds"), notes)
        self.assertTrue(os.path.isfile(os.path.join(work, "ota5t.gds.kt", "pex", "ota5t_RC.spice")))
        s, rc = results["schematic"], results["rc"]
        self.assertLess(abs(rc["a0"] - s["a0"]) / s["a0"], 0.05, results)
        self.assertLess(abs(rc["ugbw"] - s["ugbw"]) / s["ugbw"], 0.15, results)


if __name__ == "__main__":
    unittest.main()
