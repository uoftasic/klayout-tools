"""Standard cells signed off (SCH-4), sky130A and gf180mcuD:

* Place in row is DRC-clean: 40 inverters of sky130_fd_sc_hd and gf180mcu_fd_sc_mcu7t5v0 in three rows, with
  their taps and end caps, clean in the KLayout deck and in Magic.
* A chain of three cells (inverter, NAND2, inverter) placed in a row and routed by the maze router is
  DRC-clean in both and matches its schematic in KLayout LVS and in netgen: the schematic gets the cells'
  definitions from the library (``pdk.stdcells.with_definitions``).
* The reference design ``twophase`` rebuilt from its ``layout.py``: clean and matching the same way.

    python3 -m unittest tests.schematic.test_stdcell_signoff      (about six minutes)
"""

import importlib.util
import os
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO
from tests.schematic.test_stdcells import HD, MCU, placed_rows

CHAIN = {
    "sky130A": """.subckt chain a b y VPWR VGND
x1 a VGND VGND VPWR VPWR n1 sky130_fd_sc_hd__inv_2
x2 n1 b VGND VGND VPWR VPWR n2 sky130_fd_sc_hd__nand2_1
x3 n2 VGND VGND VPWR VPWR y sky130_fd_sc_hd__inv_4
.ends
.end
""",
    "gf180mcuD": """.subckt chain a b y VDD VSS
x1 a n1 VDD VDD VSS VSS gf180mcu_fd_sc_mcu7t5v0__inv_2
x2 n1 b n2 VDD VDD VSS VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
x3 n2 y VDD VDD VSS VSS gf180mcu_fd_sc_mcu7t5v0__inv_4
.ends
.end
""",
}


@unittest.skipUnless(HAVE_MAGIC and os.path.isdir(HD) and os.path.isdir(MCU),
                     "needs klayout, Magic, netgen and the sky130A and gf180mcuD standard cells")
class TestStdcellSignoff(unittest.TestCase):
    def _drc(self, gds, top, work, pdk):
        from klayout_tools.verify import signoff
        self.assertEqual(signoff.klayout_drc(gds, top, work, pdk), {})
        self.assertEqual(signoff.magic_drc(gds, top, work, pdk), {})

    def _rows(self, pdk):
        layout, top, _, report = placed_rows(pdk)
        self.assertGreater(report["taps"], 3)
        with tempfile.TemporaryDirectory() as work:
            gds = os.path.join(work, "rows.gds")
            layout.write(gds)
            self._drc(gds, top.name, work, pdk)

    def _chain(self, pdk):
        import klayout.db as db
        from klayout_tools import libraries, route
        from klayout_tools import pdk as rules
        from klayout_tools.schematic import importer, stdcells
        from klayout_tools.schematic.session import Session
        from klayout_tools.verify import signoff
        libraries.register()
        with tempfile.TemporaryDirectory() as work:
            spice, gds = os.path.join(work, "chain.spice"), os.path.join(work, "chain.gds")
            with open(spice, "w") as f:
                f.write(CHAIN[pdk])
            layout = db.Layout()
            layout.dbu = 0.001
            top = layout.create_cell("chain")
            session = Session()
            session.import_netlist(layout, top, spice, path=gds, pdk=pdk)
            sidecar = session.link(layout, gds, top)["sidecar"]
            stdcells.place_in_row(layout, top, list(importer.instances_by_name(top).values()), pdk, rows=1)
            table = rules.get(pdk)
            _, failed = route.route_opens(layout, top, sidecar, table)
            self.assertEqual(failed, [])
            router = route.Router(layout, top, table)
            route.label_ports(router, route.net_terminals(layout, top, sidecar, table), sidecar["ports"])
            route.fix_min_area(router)
            self.assertTrue(session.check(layout, top, gds).clean)
            layout.write(gds)
            self._drc(gds, "chain", work, pdk)
            self.assertTrue(signoff.klayout_lvs(gds, "chain", spice, os.path.join(work, "klvs"), pdk)[0])
            self.assertTrue(signoff.netgen_compare(gds, "chain", spice, os.path.join(work, "netgen"), pdk)[0])

    def test_rows_sky130(self):
        self._rows("sky130A")

    def test_rows_gf180(self):
        self._rows("gf180mcuD")

    def test_chain_sky130(self):
        self._chain("sky130A")

    def test_chain_gf180(self):
        self._chain("gf180mcuD")


@unittest.skipUnless(HAVE_MAGIC and os.path.isdir(HD), "needs klayout, Magic, netgen and sky130A's standard cells")
class TestTwophase(unittest.TestCase):
    def test_rebuild(self):
        from klayout_tools.verify import signoff
        design = os.path.join(REPO, "designs", "twophase")
        spec = importlib.util.spec_from_file_location("twophase_layout", os.path.join(design, "layout.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        schematic = os.path.join(design, "sky130A", "twophase.spice")
        from pathlib import Path
        with tempfile.TemporaryDirectory() as work:
            gds = os.path.join(work, "twophase.gds")
            self.assertIn("0 open", mod.build(Path(gds)))
            self.assertEqual(signoff.klayout_drc(gds, "twophase", work, "sky130A"), {})
            self.assertEqual(signoff.magic_drc(gds, "twophase", work, "sky130A"), {})
            ok, info = signoff.klayout_lvs(gds, "twophase", schematic, os.path.join(work, "klvs"), "sky130A")
            self.assertTrue(ok, info["circuits"])
            self.assertTrue(signoff.netgen_compare(gds, "twophase", schematic, os.path.join(work, "netgen"))[0])


if __name__ == "__main__":
    unittest.main()
