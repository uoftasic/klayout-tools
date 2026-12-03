"""Shrinking a hardened RTL room (``rtl.shrink_outline``): the pins move inwards along their edges, on the track
grid, in order and at least a track apart; packed, an edge's pins sit at the minimum pitch.

    python3 -m unittest tests.rtl.test_shrink
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import REPO, needs_klayout

TRACKS = {("met3", "Y"): (0.34, 0.68), ("met2", "X"): (0.23, 0.46)}


@needs_klayout
class TestShrink(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools.rtl import blocks, digital
        self.db, self.rtl, self.Pin = db, blocks, digital.Pin
        self.die = db.DBox(0, 0, 60, 40)
        pins = []
        for k, x in enumerate((5.29, 20.93, 40.25, 54.97)):          # met2 on the bottom, on X tracks
            pins.append(self.Pin("b%d" % k, "met2", db.DBox(x - 0.14, 0, x + 0.14, 1.0), "INPUT"))
        for k, y in enumerate((6.46, 18.70, 33.66)):                  # met3 on the right, on Y tracks
            pins.append(self.Pin("r%d" % k, "met3", db.DBox(59.0, y - 0.15, 60, y + 0.15), "OUTPUT"))
        self.top_pin = self.Pin("t0", "met2", db.DBox(30.03 - 0.14, 39.0, 30.03 + 0.14, 40), "INPUT")
        self.pins = pins + [self.top_pin]

    def _check(self, outline, pins):
        self.rtl.check_tracks(pins, outline, TRACKS)                 # on the grid and on an edge
        for edge in ("b", "r"):
            at = [p.box.center().x if edge == "b" else p.box.center().y
                  for p in sorted(pins, key=lambda p: p.name) if p.name.startswith(edge)]
            self.assertEqual(at, sorted(at))                         # order kept
            pitch = TRACKS[("met2", "X") if edge == "b" else ("met3", "Y")][1]
            self.assertTrue(all(b - a >= pitch - 1e-6 for a, b in zip(at, at[1:])), at)

    def test_proportional(self):
        outline, pins = self.rtl.shrink_outline(self.die, self.pins, 0.7, 0.005, TRACKS)
        self.assertEqual((outline.width(), outline.height()), (42.0, 28.0))
        self._check(outline, pins)
        moved = {p.name: p for p in pins}
        self.assertAlmostEqual(moved["r0"].box.right, 42.0)          # the right edge's pins go with it
        self.assertAlmostEqual(moved["t0"].box.top, 28.0)
        self.assertLess(moved["b3"].box.center().x, 54.97 * 0.7 + 0.46)   # moved inwards, about in proportion

    def test_packed_is_closer(self):
        outline, pins = self.rtl.shrink_outline(self.die, self.pins, 0.7, 0.005, TRACKS, packing="packed")
        self._check(outline, pins)
        xs = sorted(p.box.center().x for p in pins if p.name.startswith("b"))
        self.assertTrue(all(abs((b - a) - 0.46) < 1e-6 for a, b in zip(xs, xs[1:])), xs)

    def test_too_short_an_edge(self):
        crowded = [self.Pin("b%d" % k, "met2", self.db.DBox(0.23 + 0.46 * k - 0.14, 0, 0.23 + 0.46 * k + 0.14, 1),
                            "INPUT") for k in range(100)]
        with self.assertRaisesRegex(ValueError, "too short"):
            self.rtl.shrink_outline(self.db.DBox(0, 0, 50, 20), crowded, 0.5, 0.005, TRACKS)


if __name__ == "__main__":
    unittest.main()


@needs_klayout
class TestLiftLabels(unittest.TestCase):
    def test_label_and_pin_on_a_moved_pin_go(self):
        """Label ports puts a port label and a pin shape over the net's metal at an RTL pin: when the pin moves,
        they are taken away (to be labelled again), others stay."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.rtl import blocks
        T = pdk_rules.get("sky130A")
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("T")
        pin_li, label_li = ly.layer(*T.pin["met3"]), ly.layer(*T.label["met3"])
        top.shapes(pin_li).insert(db.DBox(0, 5, 3, 5.3))               # pin over the RTL pin and its wire stub
        top.shapes(label_li).insert(db.DText("A", 2.5, 5.15))          # the label on the stub, off the RTL pin
        top.shapes(pin_li).insert(db.DBox(0, 9, 3, 9.3))
        top.shapes(label_li).insert(db.DText("B", 2.5, 9.15))          # another port, not moved
        names = blocks._lift_labels(ly, top, T, {"A", "B"}, [("met3", db.DBox(0, 5, 0.8, 5.3))])
        self.assertEqual(names, ["A"])
        left = sorted(s.text.string for s in top.shapes(label_li).each())
        self.assertEqual(left, ["B"])
        self.assertEqual(top.shapes(pin_li).size(), 1)


@unittest.skipUnless(os.environ.get("KT_LIBRELANE"), "slow (LibreLane runs): set KT_LIBRELANE=1")
class TestShrinkBuckController(unittest.TestCase):
    def test_shrink_to_90_percent(self):
        """The buck's hardened PWM controller (50 um) shrunk to 45 um with its pins moved in proportionally:
        LibreLane passes, the verified block is applied, Route all closes the moved pins' opens, and the top
        is clean in both DRC decks and LVS in both engines."""
        import klayout.db as db
        from klayout_tools import libraries
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import maze
        from klayout_tools.rtl import blocks as rtl
        from klayout_tools.schematic import check
        from klayout_tools.schematic.session import Session
        from klayout_tools.verify import signoff
        src = os.path.join(REPO, "designs", "buck", "sky130A")
        work = tempfile.mkdtemp(prefix="kt_shrink_")
        try:
            for name in os.listdir(src):
                if name.endswith((".gds", ".kt.json", ".v", ".sch", ".sym", ".spice")):
                    shutil.copy(os.path.join(src, name), work)
            import klayout_magic_pcells as kmp
            kmp.register("sky130A")                 # the buck's PWR_FINGERs and devices draw with Magic
            libraries.register(["sky130A"])
            T = pdk_rules.get("sky130A")
            gds = os.path.join(work, "buck_ctrl.gds")
            ly = db.Layout()
            ly.read(gds)
            top = ly.cell("buck_ctrl")
            session = Session(write_on_change=False)
            sc = session.link(ly, gds, top)["sidecar"]
            settings = sc["instances"]["x1"]["rtl"].get("settings") or {}
            _, candidates, rejected = rtl.prepare_shrink(ly, top, sc, T, "x1", [0.9], work, settings)
            self.assertEqual(rejected, [])
            run, config, die, pins = candidates[0]
            self.assertEqual(rtl.launch(config, settings.get("library", rtl.SCL)).wait(), 0)
            rtl.accept_candidate(ly, top, sc, T, "x1", run, die, pins)
            self.assertEqual((rtl.room_instance(ly, top, sc, "x1")[0].width()), 45.0)
            self.assertFalse(check.check(ly, top, sc, T).shorts)
            self.assertEqual(maze.route_opens(ly, top, sc, T)[1], [])
            after = check.check(ly, top, sc, T)
            self.assertTrue(after.clean, (after.summary(), [(t.instance, t.name, t.layer, str(t.at))
                                                            for t in after.floating]))
            out = os.path.join(work, "shrunk.gds")
            ly.write(out)
            for drc in (signoff.klayout_drc, signoff.magic_drc):
                os.makedirs(os.path.join(work, drc.__name__))
                self.assertEqual(drc(out, "buck_ctrl", os.path.join(work, drc.__name__)), {})
            ref = os.path.join(work, "buck_ctrl_lvs.spice")
            ok, info = signoff.klayout_lvs(out, "buck_ctrl", ref, os.path.join(work, "lvs"), blackboxes=("pwm_dt",))
            self.assertTrue(ok, info["circuits"])
            ok, report = signoff.netgen_compare(out, "buck_ctrl", ref, os.path.join(work, "netgen"),
                                                blackboxes=("pwm_dt",))
            self.assertTrue(ok, report)
        finally:
            shutil.rmtree(work, ignore_errors=True)
