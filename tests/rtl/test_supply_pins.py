"""Supply pins on the power straps (roadmap RTL-6): VPWR and VGND placed as a pair on the strap pair nearest a
click, kept through the pin check, the harden config, resizing and the size search.

    python3 -m unittest tests.rtl.test_supply_pins
"""

import json
import os
import shutil
import unittest

from tests.power._util import needs_klayout
from tests.rtl import test_rtl as _base

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_PDK = os.path.isdir(os.path.join(PDK_ROOT, "sky130A", "libs.tech", "librelane"))


@needs_klayout
@unittest.skipUnless(HAVE_PDK, "needs sky130A")
class TestStraps(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.rtl import blocks
        self.db, self.rtl, self.table = db, blocks, pdk_rules.get("sky130A")
        self.box = db.DBox(0, 0, 200, 120)

    def pins(self, x, y, extra=None):
        return self.rtl.supply_pin_pair(self.box, self.table, {"extra": extra or {}}, self.db.DPoint(x, y))

    def test_pairs_from_the_grid(self):
        s = self.rtl.strap_pairs(200, 120, {})
        self.assertEqual(s["layers"], ("met4", "met5"))
        self.assertEqual(len(s["vertical"]), 2)              # pitch 153.6 um: two pairs in 200 um
        self.assertEqual(s["horizontal"], [])                # one layer of straps by default
        vpwr, vgnd = s["vertical"][0]
        self.assertLess(vpwr.left, vgnd.left)
        self.assertAlmostEqual(vpwr.center().x, 12 * 0.46 + 16.32)   # core left + the PDK's first-strap offset

    def test_bottom_edge_nearest_pair(self):
        s = self.rtl.strap_pairs(200, 120, {})
        pins = self.pins(30, 2)
        self.assertEqual([(n, layer) for n, layer, _ in pins], [("VPWR", "met4"), ("VGND", "met4")])
        for (_, _, rect), strap in zip(pins, s["vertical"][0]):
            self.assertAlmostEqual(rect.left, strap.left)
            self.assertAlmostEqual(rect.right, strap.right)
            self.assertEqual(rect.bottom, 0)
            self.assertAlmostEqual(rect.height(), 2 * strap.width())
        far = self.pins(185, 118)                            # top edge, the second pair
        self.assertTrue(all(abs(r.top - 120) < 1e-9 for _, _, r in far))
        self.assertAlmostEqual(far[0][2].left, s["vertical"][1][0].left)

    def test_side_edges_need_horizontal_straps(self):
        with self.assertRaisesRegex(ValueError, "multilayer"):
            self.pins(1, 60)
        pins = self.pins(1, 60, {"PDN_MULTILAYER": True})
        self.assertEqual({layer for _, layer, _ in pins}, {"met5"})
        self.assertTrue(all(r.left == 0 for _, _, r in pins))

    def test_core_ring_refused(self):
        with self.assertRaisesRegex(ValueError, "core ring"):
            self.pins(30, 2, {"PDN_MULTILAYER": True, "PDN_CORE_RING": True})


@unittest.skipUnless(HAVE_PDK, "needs sky130A")
class TestSupplyPlan(_base.TestRtl):
    """On TestRtl's 77 x 75 um room (one strap pair), through the pin plan."""

    def supply(self, sc, x, y):
        return self.rtl.place_supply_pins(self.layout, self.top, sc, self.table, "x1", self.db.DPoint(x, y),
                                          self.settings)

    def preflight(self, sc):
        return {n: s for n, s, _ in self.rtl.pin_preflight(self.layout, self.top, sc, "x1", self.tracks)}

    def test_supply_plan(self):
        _, sc, _ = self.build()
        box, inst, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        spec["rtl"]["settings"] = self.settings
        self.place_all(sc)
        self.assertEqual(self.supply(sc, box.left + 25, box.bottom + 1), ["VPWR", "VGND"])
        plan = self.rtl.planned_pins(self.layout, inst)
        self.assertEqual({plan[n][0] for n in ("VPWR", "VGND")}, {"met4"})
        self.assertEqual(set(self.preflight(sc).values()), {"Ready"})
        # the snapshot and the harden config carry them as the supplies
        _, _, _, die, pins = self.rtl._snapshot(self.layout, self.top, sc, "x1")
        uses = {p.name: (p.direction, p.use) for p in pins if p.name in ("VPWR", "VGND")}
        self.assertEqual(uses, {"VPWR": ("INOUT", "POWER"), "VGND": ("INOUT", "GROUND")})
        work, config = self.rtl.write_hardening(self.work / "runs", spec, self.table, die, pins, self.settings)
        cfg = json.loads(config.read_text())
        self.assertEqual((cfg["PDN_EXTEND_TO"], cfg["FP_TEMPLATE_COPY_POWER_PINS"]), ("boundary", True))
        self.assertIn("- VPWR + NET VPWR + DIRECTION INOUT", (work / "demo.def").read_text())
        # a later edit of the signal pins keeps them; a moved grid puts them off their straps
        self.rtl.reconcile_pins(self.layout, inst, self.table, spec["rtl"]["directions"])
        self.assertIn("VPWR", self.rtl.planned_pins(self.layout, inst))
        spec["rtl"]["settings"] = dict(self.settings, extra={"PDN_VOFFSET": 30})
        self.assertEqual({n: s for n, s in self.preflight(sc).items() if s != "Ready"},
                         {"VPWR": "Off the power strap", "VGND": "Off the power strap"})
        spec["rtl"]["settings"] = self.settings
        # removed again: the supplies are LibreLane's
        self.assertEqual(self.rtl.clear_supply_pins(self.layout, self.top, sc, self.table, "x1"), ["VPWR", "VGND"])
        self.assertNotIn("VPWR", self.preflight(sc))
        self.rtl._snapshot(self.layout, self.top, sc, "x1")

    def test_one_supply_alone_is_refused(self):
        _, sc, _ = self.build()
        box, inst, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        self.place_all(sc)
        self.supply(sc, box.left + 25, box.bottom + 1)
        self.rtl.planned_pins(self.layout, inst)["VGND"][2].delete()
        self.assertEqual(self.preflight(sc)["VGND"], "Unplaced")
        with self.assertRaisesRegex(ValueError, "Missing: VGND"):
            self.rtl._snapshot(self.layout, self.top, sc, "x1")

    def test_size_search_moves_them_with_the_straps(self):
        _, sc, _ = self.build()
        box, inst, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
        spec["rtl"]["settings"] = self.settings
        self.place_all(sc)
        self.supply(sc, box.left + 25, box.top - 1)                      # on the top edge
        _, _, _, die, pins = self.rtl._snapshot(self.layout, self.top, sc, "x1")
        signals, supplies = self.rtl._split_supplies(pins)
        smaller, adjusted = self.rtl.candidate_outline(die, signals, 0.9, self.table.grid)
        moved = self.rtl._resupply(die, smaller, adjusted + supplies, self.settings, self.table)
        new = {p.name: p for p in moved if p.name in ("VPWR", "VGND")}
        self.assertAlmostEqual(new["VPWR"].box.top, smaller.top)
        self.assertEqual(self.rtl.supply_status(list(new.values()), smaller, self.settings),
                         {"VPWR": "Ready", "VGND": "Ready"})


@unittest.skipUnless(HAVE_PDK and os.environ.get("KT_LIBRELANE") and shutil.which("librelane"),
                     "slow (LibreLane runs): set KT_LIBRELANE=1")
class TestHarden(_base.TestRtl):
    """The room hardened by LibreLane with VPWR and VGND placed by the tool, on the bottom and the top edge: DRC,
    LVS and the power grid verified, every pin where it was planned (``verified_output``). About 2 minutes each
    (Dec 2, 2026: both verified)."""

    def test_harden_with_supply_pins(self):
        from pathlib import Path
        settings = dict(self.settings, extra={"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]})
        for edge in ("bottom", "top"):
            with self.subTest(edge=edge):
                self.layout = self.db.Layout()
                self.layout.dbu = 0.001
                self.top = self.layout.create_cell("analog")
                _, sc, _ = self.build()
                box, inst, spec = self.rtl.room_instance(self.layout, self.top, sc, "x1")
                spec["rtl"]["settings"] = settings
                self.tracks = self.rtl.io_tracks()
                self.place_all(sc)
                y = box.bottom + 1 if edge == "bottom" else box.top - 1
                self.rtl.place_supply_pins(self.layout, self.top, sc, self.table, "x1",
                                           self.db.DPoint(box.center().x, y))
                work, config, _ = self.rtl.prepare_run(self.layout, self.top, sc, self.table, "x1",
                                                       str(self.work / edge), settings)
                self.assertEqual(self.rtl.launch(Path(config)).wait(), 0, (Path(work) / "run.log").read_text()[-2000:])
                _, _, _, die, pins = self.rtl._snapshot(self.layout, self.top, sc, "x1")
                self.rtl.verified_output(Path(work), "demo", self.table, die, pins)


# TestSupplyPlan inherits TestRtl's tests; keep only its own when this module runs
for _name in [n for n in vars(_base.TestRtl) if n.startswith("test_")]:
    for _cls in (TestSupplyPlan, TestHarden):
        if _name not in vars(_cls):
            setattr(_cls, _name, None)
# a class left in a module-level name would be collected twice
globals().pop("_cls", None)


if __name__ == "__main__":
    unittest.main()
