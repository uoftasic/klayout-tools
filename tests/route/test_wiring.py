"""Interactive wiring (route.interactive.Wiring), headless: the L to the
cursor, the detour round a wall, flipping the bend, layer changes with vias,
finishing on the net's metal (also on another layer), taking a leg back; and
the 5T OTA wired by "clicks" as a person would: start on one end of each
flight line, click the other end, going up a layer or clicking one corner
first when that does not reach.

    python3 -m unittest tests.route.test_wiring      (about a minute)
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO, needs_klayout

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools import pdk as pdk_rules  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
T = pdk_rules.get("sky130A")


def _cell():
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = 0.001
    return ly, ly.create_cell("top")


def _box(ly, cell, layer, *xy):
    import klayout.db as db
    cell.shapes(ly.layer(*T.layer(layer))).insert(db.DBox(*xy))


def _term(layer, x, y):
    import klayout.db as db
    from klayout_tools.schematic.terminals import Terminal
    p = db.DPoint(x, y)
    return Terminal("t", "T", layer, p, db.DBox(p, p))


def _joined(ly, top, terms):
    from klayout_tools import route
    rt = route.Router(ly, top, T)
    return len({rt._net(t).cluster_id for t in terms}) == 1


def _bends(path):
    return sum(1 for a, n, c in zip(path, path[1:], path[2:])
               if a[0] == n[0] == c[0] and (n[1] - a[1], n[2] - a[2]) != (c[1] - n[1], c[2] - n[2]))


@needs_klayout
class TestWiring(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.route.interactive import Wiring
        self.db, self.route, self.Wiring = db, route, Wiring
        self.ly, self.top = _cell()
        _box(self.ly, self.top, "met1", 0, 0, 0.5, 0.5)            # piece A
        _box(self.ly, self.top, "met1", 4, 3, 4.5, 3.5)            # piece B, same net
        _box(self.ly, self.top, "met1", 2, -1, 2.5, 2.0)           # a wall of another net
        self.terms = {"A": [_term("met1", 0.25, 0.25), _term("met1", 4.25, 3.25)]}

    def wiring(self, x=0.25, y=0.25):
        return self.Wiring(self.route.Router(self.ly, self.top, T), self.db.DPoint(x, y), self.terms)

    def test_ell_and_finish(self):
        w = self.wiring()
        self.assertEqual((w.net, w.layer_name()), ("A", "met1"))
        leg = w.preview(self.db.DPoint(4.25, 3.25))
        self.assertTrue(leg.ok and leg.finish)
        self.assertEqual(_bends(leg.path), 1)                     # an L (the side the wall leaves open)
        self.assertEqual({n[0] for n in leg.path}, {1})           # met1 only
        w.commit(self.db.DPoint(4.25, 3.25))
        self.assertTrue(w.done)
        self.assertEqual(w.violations, [])
        self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))

    def test_finish_on_other_contact_of_same_gate(self):
        # Two metal pads already connected through the gate poly. The open
        # on this net goes to B, but a manual wire can reinforce the gate.
        _box(self.ly, self.top, "poly", 0.1, 0.1, 6.4, 0.4)
        _box(self.ly, self.top, "met1", 6, 0, 6.5, 0.5)
        for x in (0.25, 6.25):
            for layer in ("licon", "li", "mcon"):
                _box(self.ly, self.top, layer, x - 0.1, 0.15, x + 0.1, 0.35)
        other_contact = _term("met1", 6.25, 0.25)
        self.assertTrue(_joined(self.ly, self.top, [self.terms["A"][0], other_contact]))

        for maze in (False, True):
            with self.subTest(maze=maze):
                w = self.wiring()
                self.assertFalse(w.preview(self.terms["A"][0].at).finish)
                leg = w.preview(other_contact.at, maze=maze)
                self.assertTrue(leg.ok and leg.finish)
                self.assertEqual(w._point(*leg.path[-1][1:]).to_dtype(self.ly.dbu), other_contact.at)
                self.assertTrue(w.commit(other_contact.at, maze=maze).finish)
                self.assertTrue(w.done)
                self.assertEqual(w.violations, [])
                self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))
                self.assertTrue(w.back())

    def test_finish_on_clicked_pad_even_with_closer_landing_on_another_pad(self):
        _box(self.ly, self.top, "met1", 4.8, 3.2, 5.8, 3.3)
        _box(self.ly, self.top, "met1", 5.7, 3.0, 6.2, 3.5)
        other_pad = _term("met1", 6.0, 3.25)
        self.terms["A"].append(other_pad)
        w = self.wiring()
        corner = w.commit(self.db.DPoint(0.25, 2.6))   # above the wall, below either pad
        self.assertTrue(corner.ok)
        self.assertFalse(corner.finish)
        leg = w.commit(self.db.DPoint(4.85, 3.25))
        self.assertTrue(leg.ok and leg.finish)
        self.assertTrue(_joined(self.ly, self.top, [self.terms["A"][0], other_pad]))
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))

    def test_lands_on_minimum_width_track_between_pads(self):
        for offset in (0, 0.015):
            with self.subTest(offset=offset):
                self.setUp()
                _box(self.ly, self.top, "met1", 4.25, 3.18 + offset, 8.25, 3.32 + offset)
                _box(self.ly, self.top, "met1", 8, 3, 8.5, 3.5)
                tapped = self.db.DPoint(6.25, 3.29)
                landing = self.db.DPoint(6.25, 3.25)
                w = self.wiring(tapped.x, tapped.y)
                self.assertEqual(w.point[1].to_dtype(self.ly.dbu), landing)

                w = self.wiring()
                self.assertTrue(w.commit(self.db.DPoint(0.25, 2.6)).ok)
                leg = w.commit(tapped)
                self.assertTrue(leg.ok and leg.finish)
                self.assertEqual(w.point[1].to_dtype(self.ly.dbu), landing)
                self.assertEqual(w.violations, [])
                self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))

    def test_maze_cursor_crosses_wall_and_commits_preview(self):
        _box(self.ly, self.top, "met1", 2, -20, 2.5, 20)
        w = self.wiring()
        end = self.db.DPoint(4.25, 3.25)
        leg = w.preview(end, maze=True)
        self.assertTrue(leg.ok and leg.finish)
        self.assertGreater(len({z for z, _, _ in leg.path}), 1)
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))
        actual = w.commit(end, maze=True)
        self.assertEqual(actual.path, leg.path)
        self.assertTrue(all((reg ^ actual.shapes[name]).is_empty() for name, reg in leg.shapes.items()))
        self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))

    def test_maze_to_destination_places_only_the_waypoint_leg(self):
        from klayout_tools.route.branches import ownership

        _box(self.ly, self.top, "met1", 2, -20, 2.5, 20)
        w = self.wiring()
        target = self.db.DPoint(4.25, 3.25)
        cursor = self.db.DPoint(3.2, 0.25)
        locked = w.destination_at(target)
        preview = w.maze_to(cursor, locked)
        self.assertIsNotNone(preview.continuation, preview.message)
        self.assertEqual(preview.first.path[-1], preview.continuation.path[0])
        self.assertGreater(len({node[0] for node in preview.first.path}), 1)
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))
        w.commit_leg(preview.first)
        self.assertFalse(w.done)
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))
        finish = w.maze_to(target, locked, finish=True, refresh=True)
        self.assertIsNotNone(finish.first, finish.message)
        w.commit_leg(finish.first)
        self.assertEqual(len(w.legs), 2)
        self.assertEqual(len({ownership(s)[0] for _, handles in w.legs for _, s in handles}), 1)
        self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))
        self.assertTrue(w.back())
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))

    def test_maze_to_destination_finishes_on_a_different_point_of_the_locked_pad(self):
        w = self.wiring()
        locked = w.destination_at(self.db.DPoint(4.25, 3.25))
        alternate = self.db.DPoint(4.43, 3.30)
        self.assertGreater(alternate.distance(locked[0]), w.r.p * w.dbu)
        preview = w.maze_to(alternate, locked)
        self.assertIsNotNone(preview.first, preview.message)
        self.assertTrue(preview.first.finish)
        self.assertIsNone(preview.continuation)
        w.commit_leg(preview.first)
        self.assertTrue(w.done)
        self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))

    def test_maze_to_destination_stops_at_the_pad_on_the_way_to_a_waypoint(self):
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 4, 0, 4.5, 0.5)
        a, b = _term("met1", 0.25, 0.25), _term("met1", 4.25, 0.25)
        w = self.Wiring(self.route.Router(ly, top, T), a.at, {"A": [a, b]})
        locked = w.destination_at(b.at)
        preview = w.maze_to(self.db.DPoint(5.2, 0.25), locked)
        self.assertIsNotNone(preview.first, preview.message)
        self.assertTrue(preview.first.finish)
        self.assertIsNone(preview.continuation)
        self.assertLessEqual(preview.first.shapes["met1"].bbox().right, 4500)
        w.commit_leg(preview.first)
        self.assertTrue(w.done)
        self.assertTrue(_joined(ly, top, [a, b]))

    def test_maze_to_destination_allows_waypoint_when_start_is_on_the_locked_track(self):
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 3, 0.5)
        a = _term("met1", 0.25, 0.25)
        w = self.Wiring(self.route.Router(ly, top, T), a.at, {"A": [a]})
        locked = w.destination_at(self.db.DPoint(1, 0.25))
        preview = w.maze_to(self.db.DPoint(0.25, 1.5), locked)
        self.assertIsNotNone(preview.first, preview.message)
        self.assertFalse(preview.first.finish)
        self.assertIsNotNone(preview.continuation, preview.message)

    def test_maze_to_destination_keeps_first_leg_when_continuation_is_blocked(self):
        for layer in ("li", "met1", "met2", "met3"):
            _box(self.ly, self.top, layer, 2, -20, 2.5, 20)
        w = self.wiring()
        target = self.db.DPoint(4.25, 3.25)
        locked = w.destination_at(target)
        preview = w.maze_to(self.db.DPoint(0.25, 1), locked)
        self.assertIsNotNone(preview.first)
        self.assertIsNone(preview.continuation)
        self.assertIn("continuation", preview.message)
        w.commit_leg(preview.first)
        self.assertFalse(w.done)
        blocked = w.maze_to(target, locked, finish=True)
        self.assertIsNone(blocked.first)
        self.assertEqual(len(w.legs), 1)

    def test_flip(self):
        w = self.wiring()
        free = w.preview(self.db.DPoint(1.5, 2.5))                # open space: both Ls are legal
        w.flip()
        other = w.preview(self.db.DPoint(1.5, 2.5))
        self.assertEqual(_bends(free.path), 1)
        self.assertNotEqual(free.path, other.path)
        self.assertEqual(free.path[-1], other.path[-1])

    def test_detour(self):
        """Both Ls blocked (the wall is in the way of each): the leg goes round it on the same layer."""
        _box(self.ly, self.top, "met1", -1, 1.2, 1.6, 1.7)             # a second wall above A
        w = self.wiring()
        leg = w.preview(self.db.DPoint(3.2, 1.45))
        self.assertTrue(leg.ok)
        self.assertGreater(_bends(leg.path), 1)
        self.assertEqual({n[0] for n in leg.path}, {1})

    def test_corners_and_layers(self):
        """Up to met2 at A (a via), a corner, then B on met1: the leg ends through a via down."""
        from klayout_tools.route.branches import ownership, removable_shapes

        w = self.wiring()
        self.assertTrue(w.layer(+1))
        self.assertEqual(w.layer_name(), "met2")
        leg = w.commit(self.db.DPoint(0.25, 2.6))
        self.assertTrue(leg.ok)
        self.assertFalse(w.done)
        leg = w.commit(self.db.DPoint(4.25, 3.25))
        self.assertTrue(leg.finish)
        self.assertEqual(w.violations, [])
        self.assertEqual(sorted({n[0] for n in leg.path}), [1, 2])
        self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))
        handles = [shape for _, shapes in w.legs for _, shape in shapes]
        keys = {ownership(shape)[0] for shape in handles}
        self.assertEqual(len(keys), 1)
        members = removable_shapes(self.ly, self.top, keys.pop())
        self.assertEqual(len(members), len(handles))
        for shape in members:
            shape.delete()
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))

    def test_layer_by_number(self):
        """3 from met1: straight up to met3 through a via and a via2 at the start; 0 is li; 4 is no layer."""
        w = self.wiring()
        self.assertFalse(w.layer_numbered(4))
        self.assertTrue(w.layer_numbered(3))
        self.assertEqual(w.layer_name(), "met3")
        leg = w.preview(self.db.DPoint(0.25, 2.6))
        self.assertEqual([n[0] for n in leg.path[:3]], [1, 2, 3])
        self.assertTrue(w.layer_numbered(0))
        self.assertEqual(w.layer_name(), "li")

    def test_snap_and_back(self):
        w = self.wiring()
        leg = w.preview(self.db.DPoint(2.25, 0.5))                 # into the wall: stops short of it
        end = w._point(*leg.path[-1][1:])
        self.assertLess(end.x, 2000 - 140)
        n = self.top.shapes(self.ly.layer(*T.layer("met1"))).size()
        w.commit(self.db.DPoint(4.25, 3.25))
        self.assertTrue(_joined(self.ly, self.top, self.terms["A"]))
        self.assertTrue(w.back())
        self.assertEqual(self.top.shapes(self.ly.layer(*T.layer("met1"))).size(), n)
        self.assertFalse(_joined(self.ly, self.top, self.terms["A"]))

    def test_no_metal(self):
        with self.assertRaises(self.route.NoRoute):
            self.wiring(10, 10)

    def test_ensure_does_not_rebuild_past_span(self):
        """Moving the cursor past SPAN around an unchanged anchor must not rebuild the grid on every move."""
        w = self.wiring()
        builds = []
        orig = w._build

        def spy(*args, **kw):
            builds.append(args)
            return orig(*args, **kw)

        w._build = spy
        for x in (50.0, 51.0, 52.0, 55.0):
            w.preview(self.db.DPoint(x, 0.25))
        # The window is already centered on self.point with half=SPAN, so no rebuilds occur.
        self.assertEqual(len(builds), 0)

    def test_adjacent_vias_blocked_within_cut_spacing(self):
        """Lead-to-tail vias in one leg and layer changes after commit both enforce via cut spacing."""
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 5, 0, 5.5, 0.5)
        terms = {"A": [_term("met1", 0.25, 0.25), _term("met1", 5.25, 0.25)]}
        w = self.Wiring(self.route.Router(ly, top, T), self.db.DPoint(0.25, 0.25), terms)
        self.assertTrue(w.layer(+1))
        leg1 = w.commit(self.db.DPoint(0.45, 0.25))
        self.assertTrue(leg1.ok)
        self.assertEqual(w.layer_name(), "met2")             # no illegal tail via dropped back onto met1
        self.assertFalse(w.layer(-1))                        # cut keep-away updated by commit_leg
        leg2 = w.commit(self.db.DPoint(5.25, 0.25))
        self.assertTrue(leg2.ok and leg2.finish)
        vias = self.db.Region(top.shapes(ly.layer(*T.layer("via")))).merged()
        via_s = int(round(T.um("via_s") / ly.dbu))
        self.assertEqual(vias.space_check(via_s, False, self.db.Metrics.Euclidian).count(), 0)

    def test_blocked_lead_does_not_skip_layers(self):
        """If the lead via stack at self.point is blocked, preview fails cleanly instead of skipping layers."""
        w = self.wiring()
        self.assertTrue(w.layer(+1))
        y, x = w._index(w.point[1])
        w.via[1][y, x] = True
        leg = w.preview(self.db.DPoint(1.0, 0.25))
        self.assertFalse(leg.ok)
        self.assertEqual(len(leg.path), 1)
        self.assertEqual(leg.path[0][0], 1)

    def test_maze_to_bounded_when_continuation_blocked(self):
        """Maze-to-destination shares an expansion budget across layers and returns cleanly when blocked."""
        ly, top = _cell()
        _box(ly, top, "met1", 0, 0, 0.5, 0.5)
        _box(ly, top, "met1", 6, 0, 6.5, 0.5)
        for name in ("li", "met1", "met2", "met3"):
            for xy in ((5, -1, 7.5, -0.6), (5, 1.1, 7.5, 1.5), (5, -1, 5.4, 1.5), (7.1, -1, 7.5, 1.5)):
                _box(ly, top, name, *xy)
        terms = {"A": [_term("met1", 0.25, 0.25), _term("met1", 6.25, 0.25)]}
        w = self.Wiring(self.route.Router(ly, top, T), self.db.DPoint(0.25, 0.25), terms)
        dest = w.destination_at(self.db.DPoint(6.25, 0.25))
        preview = w.maze_to(self.db.DPoint(2.0, 0.25), dest)
        self.assertIsNotNone(preview.first)
        self.assertIsNone(preview.continuation)
        self.assertTrue(preview.message)


def wire_by_clicks(lay, pdk):
    """The flight lines of a placed design wired as a person would with the Route tool, shortest first: start on
    one end's metal, click the other end (on this layer, else one or two layers up); else one corner first.
    Returns ([(net, violations)], [(net, a, b)] not wired)."""
    import klayout.db as db

    from klayout_tools import route
    from klayout_tools.route.interactive import Wiring, landing
    from klayout_tools.schematic import check
    T_ = pdk_rules.get(pdk)
    ly, top, sc = lay.ly, lay.top, lay.sidecar
    wired, left, tried = [], [], set()
    while True:
        res = check.check(ly, top, sc, T_)
        todo = sorted(((a.at.distance(b.at), n, a, b) for n, ps in res.pairs.items() for a, b in ps
                       if (n, str(a.at), str(b.at)) not in tried), key=lambda t: t[:2])
        if not todo:
            return wired, left
        _, net, a, b = todo[0]
        tried.add((net, str(a.at), str(b.at)))
        terms = route.net_terminals(ly, top, sc, T_)
        done = None
        for s, e in ((a, b), (b, a)):
            rt = route.Router(ly, top, T_)
            p0, p1 = landing(rt, s), landing(rt, e)
            if p0 is None or p1 is None:
                continue
            plans = [([], up) for up in (0, 1, 2)] + [([c], up) for c in (db.DPoint(p1.x, p0.y), db.DPoint(p0.x, p1.y))
                                                       for up in (0, 1, 2)]
            for corners, up in plans:
                w = Wiring(route.Router(ly, top, T_), p0, terms)
                if not all(w.layer(1) for _ in range(up)):
                    continue
                ok = True
                for c in corners:
                    leg = w.preview(c)
                    if not leg.ok:
                        ok = False
                        break
                    w.commit(c)
                if not ok:
                    while w.back():
                        pass
                    continue
                for dz in (0, -1, 1, -1):
                    if dz and not w.layer(dz):
                        continue
                    leg = w.preview(p1)
                    if leg.ok and leg.finish:
                        w.commit(p1)
                        done = (net, w.violations)
                        break
                if done:
                    break
                while w.back():
                    pass
            if done:
                break
        if done:
            wired.append(done)
        else:
            left.append((net, a, b))


class _ByClicks:
    PDK = None

    @classmethod
    def setUpClass(cls):
        from tests.route.test_designs import _module
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        mod = _module("ota5t")

        class Placed(mod.Layout):
            def route(self):
                pass

        cls.lay = Placed(cls.PDK).build(os.path.join(REPO, "designs", "ota5t", cls.PDK, "ota5t.spice"))
        cls.wired, cls.left = wire_by_clicks(cls.lay, cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="wiring_")
        cls.gds = os.path.join(cls.work, "ota5t.gds")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _drc(self):
        from klayout_tools.verify import signoff as verify
        w = os.path.join(self.work, "drc")
        os.makedirs(w, exist_ok=True)
        if self.PDK == "sky130A":
            kl = verify.klayout_drc(self.gds, "ota5t", w)
        else:
            from tests.kmp import helper
            kl = helper("tests/parity/drc.py").run_klayout_drc(self.gds, "ota5t", os.path.join(w, "kl.lyrdb"),
                                                               os.path.join(w, "kl.log"), pdk=self.PDK)
        os.makedirs(os.path.join(self.work, "mdrc"), exist_ok=True)
        return kl, verify.magic_drc(self.gds, "ota5t", os.path.join(self.work, "mdrc"), pdk=self.PDK)


@unittest.skipUnless(HAVE_MAGIC and shutil.which("netgen"), "needs klayout, Magic, netgen and sky130A")
class TestOtaSky130ByClicks(_ByClicks, unittest.TestCase):
    """Every flight line of the sky130A OTA wired by clicks; the result is clean and matches."""
    PDK = "sky130A"

    def test_all(self):
        from klayout_tools import route
        from klayout_tools.verify import signoff as verify
        from klayout_tools.schematic import check, importer
        self.assertEqual(self.left, [])
        self.assertEqual(len(self.wired), 17)
        self.assertEqual([w for w in self.wired if w[1]], [])
        lay = self.lay
        r = check.check(lay.ly, lay.top, lay.sidecar, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        rt = route.Router(lay.ly, lay.top, pdk_rules.get(self.PDK))
        route.label_ports(rt, route.net_terminals(lay.ly, lay.top, lay.sidecar, pdk_rules.get(self.PDK)), lay.PORTS)
        lay.ly.write(self.gds)
        importer.write_sidecar(lay.sidecar, sidecar.path(self.gds))
        kl, mg = self._drc()
        self.assertFalse(kl, kl)
        self.assertEqual(mg, {})
        spice_ref = os.path.join(REPO, "designs", "ota5t", self.PDK, "ota5t.spice")
        ok, info = verify.klayout_lvs(self.gds, "ota5t", spice_ref, os.path.join(self.work, "lvs"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])
        w = os.path.join(self.work, "mlvs")
        os.makedirs(w, exist_ok=True)
        spice, _ = verify.extract(self.gds, "ota5t", w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s ota5t" % spice,
                        "%s ota5t" % os.path.join(REPO, "designs", "ota5t", self.PDK, "ota5t.spice"),
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=600)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestOtaGf180ByClicks(_ByClicks, unittest.TestCase):
    """gf180mcuD's wider metal1 spacing: greedy L-shaped wires leave one connection (TAIL) with no legal way
    in, as hand routing can. Every wire that is placed is legal, and the deck agrees."""
    PDK = "gf180mcuD"

    def test_wired_are_clean(self):
        self.assertGreaterEqual(len(self.wired), 16)
        self.assertEqual([w for w in self.wired if w[1]], [])
        self.lay.ly.write(self.gds)
        kl, mg = self._drc()
        self.assertFalse(kl, kl)
        self.assertEqual(mg, {})


if __name__ == "__main__":
    unittest.main()
