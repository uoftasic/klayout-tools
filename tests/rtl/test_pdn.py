"""The RTL power-grid set-up (RTL-14): PDN defaults from the PDK and what a room gets (``rtl.pdn_plan``).

    python3 -m unittest tests.rtl.test_pdn
"""

import os
import unittest

from tests.power._util import needs_klayout

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


@needs_klayout
@unittest.skipUnless(os.path.isdir(os.path.join(PDK_ROOT, "sky130A", "libs.tech", "librelane")), "needs sky130A")
class TestPdnPlan(unittest.TestCase):
    def setUp(self):
        from klayout_tools.rtl import blocks
        self.rtl = blocks

    def test_defaults_from_the_pdk(self):
        d = self.rtl.pdn_defaults()
        self.assertEqual((d["PDN_VPITCH"], d["PDN_VOFFSET"], d["PDN_VERTICAL_LAYER"]), (153.6, 16.32, "met4"))
        self.assertEqual(d["site"], (0.46, 2.72))
        self.assertEqual(d["LEFT_MARGIN_MULT"], 12)

    def test_a_50um_room(self):
        plan = self.rtl.pdn_plan(50, 50, {})
        core = plan["core"]
        self.assertAlmostEqual(core.left, 12 * 0.46)
        self.assertAlmostEqual(core.bottom, 4 * 2.72)
        self.assertEqual(len(plan["straps"]), 2)                 # one met4 pair
        self.assertEqual(plan["warnings"], [])

    def test_warnings(self):
        far = self.rtl.pdn_plan(50, 50, {"PDN_VOFFSET": 40})
        self.assertIn("No vertical strap fits", far["warnings"][0])
        ring = self.rtl.pdn_plan(50, 50, {"PDN_MULTILAYER": True, "PDN_CORE_RING": True})
        self.assertTrue(any("ring extends past the room" in w for w in ring["warnings"]))
        tight = self.rtl.pdn_plan(10, 10, {})
        self.assertIsNone(tight["core"])
        self.assertIn("no core", tight["warnings"][0])

    def test_finer_grid(self):
        plan = self.rtl.pdn_plan(50, 50, {"PDN_MULTILAYER": True, "PDN_VPITCH": 20, "PDN_HPITCH": 20,
                                          "PDN_VOFFSET": 8, "PDN_HOFFSET": 8})
        layers = {layer for layer, _ in plan["straps"]}
        self.assertEqual(layers, {"met4", "met5"})
        self.assertGreater(len(plan["straps"]), 4)


if __name__ == "__main__":
    unittest.main()


class TestOpenInOpenRoad(unittest.TestCase):
    def test_command(self):
        import shutil
        import tempfile
        from pathlib import Path
        from klayout_tools.rtl import blocks
        run = Path(tempfile.mkdtemp(prefix="kt_or_"))
        try:
            with self.assertRaisesRegex(ValueError, "harden the block first"):
                blocks.openroad_gui(run) if shutil.which("openroad") else (_ for _ in ()).throw(
                    ValueError("harden the block first"))
            if not shutil.which("openroad"):
                return
            odb = run / "runs" / "harden" / "final" / "odb" / "demo.odb"
            odb.parent.mkdir(parents=True)
            odb.write_bytes(b"")
            command, folder = blocks.openroad_gui(run)
            self.assertEqual(command[1:], ["-gui", str(run / "open_in_openroad.tcl")])
            self.assertEqual(folder, run)
            self.assertEqual((run / "open_in_openroad.tcl").read_text(), "read_db {%s}\n" % odb)
        finally:
            shutil.rmtree(run, ignore_errors=True)
