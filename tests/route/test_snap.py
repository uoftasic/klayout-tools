"""Move Routed next to a transistor that can share a strip, and with a row of abutted ones (PLC-3, ``route.snap``).

* A device moved to where its end strip lands on a neighbour's of the same net: the overlap is allowed, the abutment
  recorded, its wires reconnected. Before and after routing; onto two neighbours at once; both PDKs, with
  gf180mcuD's implant fill.
* Two-finger devices share their source (swapped) while they have no wires, and say why not once they have.
* A row moves as one with its fills; one device taken out of it leaves the rest of the row as it was.
* Every result is clean in both DRC decks, beyond what the cells show apart, and matches in both LVS engines.

    python3 -m unittest tests.route.test_snap      (about three minutes)
"""

import unittest

from tests.power._util import HAVE_MAGIC
from tests.schematic.test_abut import CHAIN3, MIRROR, SHORT, STACK, AbutCase, gf180


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestSnap(AbutCase):
    def place(self, ly, top, sc, T, name, delta, alone=False, snap=None):
        """``name`` picked up at its middle as the tool does and dropped ``delta`` (dbu) away. Returns the
        abutments taken apart."""
        from klayout_tools.route import move
        from klayout_tools.route.stubs import remove
        from klayout_tools.schematic.importer import instances_by_name
        at = instances_by_name(top)[name].dbbox().center()
        picked, companions, _ = move.group_at(top, sc, at, T, alone)
        plan = move.plan_move(ly, top, sc, T, picked, self.db.Vector(*delta), companions=companions, snap=snap)
        gone = plan.insert(ly, top, T, instances_by_name(top)[picked])
        remove(ly, top, sc, T)
        return gone

    def join(self, ly, top, sc, T, name, net):
        """``name`` moved to the closest place where it shares ``net``."""
        from klayout_tools.route import snap
        found = snap.find(ly, top, sc, T, {name})
        near = min((s for s in found.values() if net in s.nets), key=lambda s: s.delta.length())
        self.assertIsNone(snap.refusal(ly, top, T, near))
        self.place(ly, top, sc, T, name, (near.delta.x, near.delta.y), snap=near)
        return near

    def pdk(self, name):
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        kmp.register(name)
        return pdk_rules.get(name)

    def test_onto_a_neighbour(self):
        from klayout_tools import route as maze
        from klayout_tools.schematic import abut, check
        for pdk, text in (("sky130A", STACK), ("gf180mcuD", gf180(STACK))):
            T, (a, b) = self.pdk(pdk), ("XM1", "XM2") if pdk == "sky130A" else ("M1", "M2")
            for routed in (False, True):
                name = "stack_%s_%d" % (pdk, routed)
                with self.subTest(name):
                    ly, top, sc, spice = self.build(text, name, pdk)
                    if routed:
                        self.assertEqual(maze.route_opens(ly, top, sc, T)[1], [])
                    self.join(ly, top, sc, T, b, "X")
                    self.assertEqual(abut.records(top, sc), [[a, "D", b, "S"]])
                    self.assertEqual(abut.broken(ly, top, sc, T), [])
                    self.assertNotIn("X", check.check(ly, top, sc, T).pairs)
                    self.signoff(ly, top, sc, spice, name, pdk)

    def test_shared_source_of_two_finger_devices(self):
        from klayout_tools import route as maze
        from klayout_tools.route import snap
        for pdk, text in (("sky130A", MIRROR), ("gf180mcuD", gf180(MIRROR))):
            T, b = self.pdk(pdk), "XM2" if pdk == "sky130A" else "M2"
            with self.subTest(pdk):
                name = "mirror_" + pdk
                ly, top, sc, spice = self.build(text, name, pdk)
                near = self.join(ly, top, sc, T, b, "VSS")
                self.assertEqual(len(near.swaps), 2)               # drains at the ends until swapped
                self.signoff(ly, top, sc, spice, name, pdk)
                # wired: swapping would leave the wires on the wrong net, and the tool says so
                ly, top, sc, spice = self.build(text, name + "_wired", pdk)
                self.assertEqual(maze.route_opens(ly, top, sc, T)[1], [])
                found = snap.find(ly, top, sc, T, {b})
                self.assertTrue(found)
                for s in found.values():
                    self.assertIn("connected already", snap.refusal(ly, top, T, s))

    def test_short_gates_are_refused(self):
        from klayout_tools.route import move, snap
        ly, top, sc, _ = self.build(SHORT, "short")
        (near,) = snap.find(ly, top, sc, self.T, {"XM2"}).values()
        self.assertIn("poly", snap.refusal(ly, top, self.T, near))
        with self.assertRaisesRegex(move.NoRoute, "spacing violation"):     # nudged there with the arrow keys
            self.place(ly, top, sc, self.T, "XM2", (near.delta.x, near.delta.y), snap=near)

    def test_between_two(self):
        from klayout_tools.route import snap
        from klayout_tools.schematic import abut, importer
        ly, top, sc, spice = self.build(CHAIN3, "between")
        first = snap.find(ly, top, sc, self.T, {"XM1"})
        self.assertEqual([s.nets for s in first.values()], [["X1"]])     # beside XM2 only: XM3 shares nothing with it
        # XM1 and XM3 one device apart, XM2 above them
        insts = importer.instances_by_name(top)
        x1, x3 = (abut.ends(ly, top, sc, self.T, n) for n in ("XM1", "XM3"))
        two = abut.ends(ly, top, sc, self.T, "XM2")
        pitch = two["right"][0].center() - two["left"][0].center()
        d = x1["left"][0].center() - pitch - x3["right"][0].center()
        insts["XM3"].dcplx_trans = self.db.DCplxTrans(d) * insts["XM3"].dcplx_trans
        insts["XM2"].dcplx_trans = self.db.DCplxTrans(self.db.DVector(0, 6)) * insts["XM2"].dcplx_trans
        near_there = x1["left"][0].center() - two["right"][0].center() - self.db.DVector(0.2, 6.3)
        near = snap.nearest(snap.find(ly, top, sc, self.T, {"XM2"}), near_there.to_itype(0.001), 500)
        self.assertEqual(sorted(near.nets), ["X1", "X2"])
        self.place(ly, top, sc, self.T, "XM2", (near.delta.x, near.delta.y), snap=near)
        self.assertEqual(abut.row_of(ly, top, sc, self.T, "XM1"), ["XM3", "XM2", "XM1"])
        self.signoff(ly, top, sc, spice, "between")

    def test_ring_around_a_row(self):
        """A ring that holds only the row goes with it; with another device inside, it stays."""
        from klayout_tools.route import move
        from klayout_tools.schematic import abut
        from klayout_tools.schematic.importer import instances_by_name
        self.drc = lambda *args: {}                  # what is picked up, no geometry
        ly, top, sc, _ = self.build(CHAIN3, "ring")
        abut.abut(ly, top, sc, self.T, "XM1", "XM2")
        insts = instances_by_name(top)

        def ring(names):
            box = self.db.Box()
            for n in names:
                box += insts[n].bbox()
            cell = ly.create_cell("RING")
            outer = self.db.Region(box.enlarged(900, 900))
            cell.shapes(ly.layer(*self.T.layer("met1"))).insert(outer - self.db.Region(box.enlarged(600, 600)))
            return top.insert(self.db.CellInstArray(cell.cell_index(), self.db.Trans()))

        def picked(alone=False):
            _, companions, _ = move.group_at(top, sc, insts["XM2"].dbbox().center(), self.T, alone)
            rings = [c.cell.name.split("$")[0] for c in companions if c.cell.name.startswith("RING")]
            return rings, len(companions)

        self.assertEqual(picked(), ([], 1))
        first = ring(["XM1", "XM2"])
        self.assertEqual(picked(), (["RING"], 2))
        self.assertEqual(picked(alone=True), ([], 0))
        first.delete()
        ring(["XM1", "XM2", "XM3"])
        self.assertEqual(picked(), ([], 1))

    def test_row_moves_together(self):
        from klayout_tools import route as maze
        from klayout_tools.route import move, snap
        from klayout_tools.schematic import abut
        from klayout_tools.schematic.importer import instances_by_name
        for pdk, text in (("sky130A", CHAIN3), ("gf180mcuD", gf180(CHAIN3))):
            T = self.pdk(pdk)
            names = ["XM1", "XM2", "XM3"] if pdk == "sky130A" else ["M1", "M2", "M3"]
            with self.subTest(pdk):
                ly, top, sc, spice = self.build(text, "row_" + pdk, pdk)
                self.assertEqual(abut.chain(ly, top, sc, T, names)["failed"], [])
                fills = [i.bbox() for i in abut.fills_of(ly, top, sc, set(names))]
                self.assertEqual(bool(fills), pdk == "gf180mcuD")
                self.assertEqual(maze.route_opens(ly, top, sc, T)[1], [])
                _, companions, what = move.group_at(top, sc, instances_by_name(top)[names[1]].dbbox().center(), T)
                self.assertEqual(len(companions), 2 + len(fills), what)
                before = {n: i.dbbox().center() for n, i in instances_by_name(top).items()}
                self.assertEqual(self.place(ly, top, sc, T, names[1], (2000, -3000)), [])
                for n, i in instances_by_name(top).items():
                    self.assertEqual((i.dbbox().center() - before[n]).to_itype(0.001), self.db.Vector(2000, -3000))
                self.assertEqual(sorted(map(str, (i.bbox() for i in abut.fills_of(ly, top, sc, set(names))))),
                                 sorted(str(b.moved(2000, -3000)) for b in fills))
                self.assertEqual(abut.broken(ly, top, sc, T), [])
                self.signoff(ly, top, sc, spice, "row_" + pdk, pdk)
                # the last one alone, out of the row and back beside it
                self.assertEqual(self.place(ly, top, sc, T, names[2], (0, 6000), alone=True), [(names[1], names[2])])
                self.assertEqual(len(abut.records(top, sc)), 1)
                self.assertEqual(abut.broken(ly, top, sc, T), [])
                self.assertEqual(len(abut.fills_of(ly, top, sc, set(names))), len(fills) // 2)
                self.signoff(ly, top, sc, spice, "out_" + pdk, pdk)
                self.assertEqual({tuple(s.nets) for s in snap.find(ly, top, sc, T, {names[2]}).values()}, {("X2",)})
                self.join(ly, top, sc, T, names[2], "X2")
                self.assertEqual(len(abut.row_of(ly, top, sc, T, names[0])), 3)
                self.signoff(ly, top, sc, spice, "back_" + pdk, pdk)

    def test_out_of_a_row_recorded_in_the_link(self):
        """A layout written before the abutments were recorded on the instances (the link's ``abut`` list): the last
        abutment taken apart stays apart."""
        from klayout_tools.core import props
        from klayout_tools.schematic import abut
        from klayout_tools.schematic.importer import instances_by_name
        ly, top, sc, _ = self.build(STACK, "link_records")
        abut.abut(ly, top, sc, self.T, "XM1", "XM2")
        sc[abut.KEY] = abut.records(top, sc)
        for inst in instances_by_name(top).values():
            inst.delete_property(props.ABUT)
        self.assertEqual(abut.records(top, sc), [["XM1", "D", "XM2", "S"]])
        self.assertEqual(self.place(ly, top, sc, self.T, "XM2", (0, 6000), alone=True), [("XM1", "XM2")])
        self.assertEqual(abut.records(top, sc), [])
        self.assertEqual(abut.broken(ly, top, sc, self.T), [])


if __name__ == "__main__":
    unittest.main()
