"""Rooms and repeated layout (SDL_HIERARCHY_PLAN.md step 3, ``sdl.rooms``) on a
four-channel inverter chain (sky130A): a room per block instance at import,
devices parked inside; the placement warnings; a room's wires (and not a wire
that only passes through); one room routed and copied onto the others (one of
them mirrored), leaving no flight line inside any room, then DRC-clean and
matching in both LVS engines once the router has joined the rooms; an
instance with a different width reports what no longer fits; an update from
the schematic parks a new device inside its room.

    python3 -m unittest tests.schematic.test_rooms      (about a minute)
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")

BLOCK = """.subckt inv in out vdd vss  WN=1
XM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=WN nf=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
.ends
"""
CHAIN = """.subckt top A Y VDD VSS
x1 A M1 VDD VSS inv
x2 M1 M2 VDD VSS inv
x3 M2 M3 VDD VSS inv
x4 M3 Y VDD VSS inv
.ends
""" + BLOCK


def _inner(res, path):
    """Flight lines with both ends inside instance ``path``."""
    return [(n, a.instance, b.instance) for n, ps in res.pairs.items() for a, b in ps
            if a.instance.startswith(path + "/") and b.instance.startswith(path + "/")]


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestRooms(unittest.TestCase):
    def setUp(self):
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        os.environ.setdefault("KMP_PDKS", "sky130A")
        kmp.register("sky130A")
        self.db = db
        self.T = pdk_rules.get("sky130A")
        self.work = tempfile.mkdtemp(prefix="sdl_rooms_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def build(self, text, name="top"):
        from klayout_tools.schematic import importer
        spice = os.path.join(self.work, name + ".spice")
        with open(spice, "w") as f:
            f.write(text)
        ly = self.db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("top")
        rep, sc = importer.import_file(ly, top, spice, "sky130A")
        return ly, top, sc, rep, spice

    def route_inside(self, ly, top, sc, path):
        from klayout_tools import route
        from klayout_tools.schematic import check
        rt = route.Router(ly, top, self.T)
        for net, pairs in check.check(ly, top, sc, self.T).pairs.items():
            for a, b in pairs:
                if a.instance.startswith(path + "/") and b.instance.startswith(path + "/"):
                    self.assertEqual(rt.route(a, b, net, insert=True).violations, [])

    def test_rooms_at_import(self):
        from klayout_tools.schematic import importer, rooms
        ly, top, sc, rep, _ = self.build(CHAIN)
        self.assertEqual(rep["rooms"], ["x1", "x2", "x3", "x4"])
        self.assertEqual(sc["rooms"], ["x1", "x2", "x3", "x4"])
        have = rooms.read(ly, top)
        self.assertEqual({p: r["block"] for p, r in have.items()}, {p: "inv" for p in ("x1", "x2", "x3", "x4")})
        self.assertEqual(rooms.placement(ly, top, sc), [])
        # drag x1's nfet into x2's room: outside its own, inside another
        insts = importer.instances_by_name(top)
        initial = {path: (box, state) for path, _, box, state in rooms.outlines(ly, top, sc)}
        self.assertEqual(sorted(initial), sc["rooms"])
        self.assertEqual(initial["x1"], (insts["x1/XM1"].dbbox() + insts["x1/XM2"].dbbox(), "ok"))
        x2 = have["x2"]["box"]
        b = insts["x1/XM1"].dbbox()
        insts["x1/XM1"].dcplx_trans = self.db.DCplxTrans(x2.center().x - b.center().x,
                                                          x2.center().y - b.center().y) * insts["x1/XM1"].dcplx_trans
        msgs = [(n, m) for n, m, _ in rooms.placement(ly, top, sc)]
        self.assertIn(("x1/XM1", "outside its room x1"), msgs)
        self.assertIn(("x1/XM1", "inside room x2"), msgs)
        moved = {path: (box, state) for path, _, box, state in rooms.outlines(ly, top, sc)}
        moved_box, moved_state = moved["x1"]
        self.assertTrue(insts["x1/XM1"].dbbox().inside(moved_box))
        self.assertIn(moved_state, ("outside", "overlap"))
        self.assertEqual(moved["x3"], initial["x3"])
        from klayout_tools.schematic import check
        self.assertTrue(check.check(ly, top, sc, self.T).placement)

    def test_parameter_differences(self):
        """VER-3: a device whose PCell parameters were changed by hand is reported by the check, as a warning."""
        from klayout_tools.schematic import check, importer
        ly, top, sc, _, _ = self.build(CHAIN)
        res = check.check(ly, top, sc, self.T)
        self.assertEqual(res.parameters, [])
        clean = res.clean
        inst = importer.instances_by_name(top)["x2/XM1"]
        want = sc["instances"]["x2/XM1"]["params"]["w"]
        inst.change_pcell_parameters({"w": want * 2})
        res = check.check(ly, top, sc, self.T)
        self.assertEqual([(n, d) for n, d, _ in res.parameters], [("x2/XM1", {"w": (want * 2, want)})])
        self.assertIn("1 devices drawn with other parameters", res.summary())
        self.assertEqual(res.clean, clean)                                # a warning, like room placement
        names = [c.name() for c in check.to_rdb(res, "top").each_category()]
        self.assertTrue(any(n.startswith("parameter x2/XM1: w") for n in names), names)

    def test_missing_rooms(self):
        """Rooms the sidecar lists but has no shapes for (lost from an old layout, or a hand-edited sidecar) are
        reported, not errors."""
        from klayout_tools.schematic import check, rooms
        ly, top, sc, _, _ = self.build(CHAIN)
        self.assertEqual(rooms.missing(ly, top, sc), [])
        have = rooms.read(ly, top)
        for path in ("x2", "x4"):
            have[path]["shape"].delete()
            have[path]["text"].delete()
        res = check.check(ly, top, sc, self.T)
        self.assertEqual(res.missing_rooms, ["x2", "x4"])
        self.assertIn("rooms x2, x4 missing from the layout", res.summary())
        self.assertIn("missing room x4", [c.name() for c in check.to_rdb(res, "top").each_category()])

    def test_wires(self):
        """A room's wires are its nets' metal; a top-level wire of another net passing through is not."""
        from klayout_tools.schematic import rooms
        ly, top, sc, _, _ = self.build(CHAIN)
        self.route_inside(ly, top, sc, "x1")
        box = rooms.read(ly, top)["x1"]["box"]
        stray = top.shapes(ly.layer(*self.T.layer("met3"))).insert(
            self.db.DBox(box.left - 5, box.center().y - 0.15, box.right + 5, box.center().y + 0.15))
        got = rooms.wires(ly, top, sc, self.T, "x1")
        self.assertTrue(got)
        self.assertNotIn(stray, [sh for _, sh in got])

    def test_copy_to_all(self):
        """x1 routed inside; copied onto x2 (mirrored), x3, x4: their insides connected, nothing left inside any
        room; the router joins the rooms; clean and matching."""
        from klayout_tools import route
        from klayout_tools.verify import signoff as verify
        from klayout_tools.schematic import check, importer, rooms
        ly, top, sc, _, spice = self.build(CHAIN)
        self.route_inside(ly, top, sc, "x1")
        self.assertEqual(_inner(check.check(ly, top, sc, self.T), "x1"), [])
        self.assertTrue(_inner(check.check(ly, top, sc, self.T), "x2"))
        for dst, mirror in (("x2", True), ("x3", False), ("x4", False)):
            rep = rooms.copy(ly, top, sc, self.T, "x1", dst, mirror=mirror)
            self.assertEqual(sorted(rep["placed"]), [dst + "/XM1", dst + "/XM2"])
            self.assertEqual((rep["missing"], rep["overlaps"]), ([], []))
            self.assertGreater(rep["wires"], 0)
        res = check.check(ly, top, sc, self.T)
        self.assertEqual({p: _inner(res, p) for p in ("x1", "x2", "x3", "x4")},
                         {p: [] for p in ("x1", "x2", "x3", "x4")})
        self.assertEqual(res.shorts, [])
        self.assertEqual(res.placement, [])
        # the rooms keep x1's size; the mirrored one has x1's nfet on the other side
        have = rooms.read(ly, top)
        self.assertAlmostEqual(have["x3"]["box"].width(), have["x1"]["box"].width())
        insts = importer.instances_by_name(top)
        off = lambda p, n: insts[p + "/" + n].dbbox().center().x - have[p]["box"].left   # noqa: E731
        self.assertAlmostEqual(off("x3", "XM1"), off("x1", "XM1"))
        self.assertAlmostEqual(off("x2", "XM1"), have["x1"]["box"].width() - off("x1", "XM1"))
        done, failed = route.route_opens(ly, top, sc, self.T)
        self.assertEqual(failed, [])
        route.label_ports(route.Router(ly, top, self.T), route.net_terminals(ly, top, sc, self.T), sc["ports"])
        route.fix_min_area(route.Router(ly, top, self.T))
        self.assertTrue(check.check(ly, top, sc, self.T).clean)
        gds = os.path.join(self.work, "top.gds")
        ly.write(gds)
        for d in ("drc", "mdrc", "lvs", "mlvs"):
            os.makedirs(os.path.join(self.work, d), exist_ok=True)
        self.assertEqual(verify.klayout_drc(gds, "top", os.path.join(self.work, "drc")), {})
        self.assertEqual(verify.magic_drc(gds, "top", os.path.join(self.work, "mdrc")), {})
        ok, info = verify.klayout_lvs(gds, "top", spice, os.path.join(self.work, "lvs"))
        self.assertTrue(ok, info["circuits"])
        if shutil.which("netgen"):
            w = os.path.join(self.work, "mlvs")
            ext, _ = verify.extract(gds, "top", w)
            out = os.path.join(w, "lvs.out")
            subprocess.run(["netgen", "-batch", "lvs", "%s top" % ext, "%s top" % spice,
                            os.path.join(PDK_ROOT, "sky130A", "libs.tech", "netgen", "sky130A_setup.tcl"), out],
                           capture_output=True, text=True, cwd=w, timeout=600)
            with open(out) as f:
                self.assertIn("Circuits match uniquely", f.read())

    def test_reconnect_after_move(self):
        """SCH-5: x1's room moved as Select room and KLayout's Move do it (the rectangle, its devices and the wires
        wholly inside it); the wire to x2 is left behind, open; Reconnect routes it again and takes the loose
        end away."""
        from klayout_tools import route
        from klayout_tools.route import branches, rules
        from klayout_tools.schematic import check, importer, rooms
        ly, top, sc, _, _ = self.build(CHAIN)
        self.route_inside(ly, top, sc, "x1")
        rt = route.Router(ly, top, self.T)
        a, b = next((a, b) for a, b in check.check(ly, top, sc, self.T).pairs["M1"]
                    if {a.instance[:2], b.instance[:2]} == {"x1", "x2"})
        rt.route(a, b, "M1", insert=True)
        def crossing(res):
            return [(n, a.instance, b.instance) for n, ps in res.pairs.items() for a, b in ps
                    if (a.instance or "").startswith("x1/") != (b.instance or "").startswith("x1/")]
        before = check.check(ly, top, sc, self.T)
        self.assertEqual([c for c in crossing(before) if c[0] == "M1"], [])
        joined = rooms.joined_across(ly, top, sc, self.T, "x1")
        self.assertIn("M1", joined)
        self.assertNotIn("VDD", joined)                 # its x1 to x2 flight line was never routed
        room = rooms.read(ly, top)["x1"]
        inside = [sh for _, sh in rooms.wires(ly, top, sc, self.T, "x1") if sh.dbbox().inside(room["box"])]
        move = self.db.DTrans(0, -6.0)
        for sh in inside:
            sh.transform(move)
        insts = importer.instances_by_name(top)
        for n in rooms.members(sc, "x1"):
            insts[n].dcplx_trans = self.db.DCplxTrans(move) * insts[n].dcplx_trans
        rooms._set_box(ly, top, room, room["box"].moved(self.db.DVector(0, -6.0)))
        moved = check.check(ly, top, sc, self.T)
        self.assertIn("M1", [c[0] for c in crossing(moved)])
        self.assertEqual(_inner(moved, "x1"), [])
        rule = rules.Rule(1.0, None, 4)
        rep = rooms.reconnect(ly, top, sc, self.T, "x1", nets=joined, rules={"M1": rule})
        self.assertEqual(rep["nets"], ["M1"])
        self.assertIn(1.0, {branches.width_of(s) for li in ly.layer_indexes() for s in top.shapes(li).each()})
        self.assertEqual(rep["failed"], [])
        self.assertGreater(rep["removed"], 0)
        after = check.check(ly, top, sc, self.T)
        self.assertEqual([c for c in crossing(after) if c[0] == "M1"], [])
        self.assertEqual(_inner(after, "x1"), [])
        self.assertEqual(after.shorts, before.shorts)
        self.assertEqual(rooms.placement(ly, top, sc), [])

    def test_differing_instance(self):
        """x2's nfet three times as wide: the copy still places it, and says what no longer fits."""
        from klayout_tools.schematic import check, rooms
        ly, top, sc, _, _ = self.build(CHAIN.replace("x2 M1 M2 VDD VSS inv", "x2 M1 M2 VDD VSS inv WN=6"))
        self.route_inside(ly, top, sc, "x1")
        rep = rooms.copy(ly, top, sc, self.T, "x1", "x2")
        self.assertEqual(sorted(rep["placed"]), ["x2/XM1", "x2/XM2"])
        broken = _inner(check.check(ly, top, sc, self.T), "x2")
        self.assertTrue(rep["overlaps"] or broken, (rep, broken))

    def test_different_blocks(self):
        from klayout_tools.schematic import rooms
        ly, top, sc, _, _ = self.build(CHAIN.replace("x4 M3 Y VDD VSS inv", "x4 M3 Y VDD VSS buf") +
                                       ".subckt buf a z vdd vss\nXM1 z a vss vss sky130_fd_pr__nfet_01v8 "
                                       "L=0.15 W=1 nf=1\n.ends\n")
        with self.assertRaises(ValueError):
            rooms.copy(ly, top, sc, self.T, "x1", "x4")

    def test_eco_parks_in_room(self):
        """A device added to the block reaches every instance, each inside its own room."""
        from klayout_tools.schematic import importer, rooms
        ly, top, sc, _, _ = self.build(CHAIN)
        new = os.path.join(self.work, "new.spice")
        with open(new, "w") as f:
            f.write(CHAIN.replace("XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1",
                                  "XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1\n"
                                  "XM3 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1"))
        rep, sc2 = importer.eco(ly, top, sc, new, "sky130A")
        self.assertEqual(sorted(rep["added"]), ["x1/XM3", "x2/XM3", "x3/XM3", "x4/XM3"])
        self.assertEqual(sorted(rep["moved_into_rooms"]), sorted(rep["added"]))
        self.assertEqual(rooms.placement(ly, top, sc2), [])


if __name__ == "__main__":
    unittest.main()
