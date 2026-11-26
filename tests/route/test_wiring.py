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

import pdk_rules  # noqa: E402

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
    from sdl.terminals import Terminal
    p = db.DPoint(x, y)
    return Terminal("t", "T", layer, p, db.DBox(p, p))


def _joined(ly, top, terms):
    import route
    rt = route.Router(ly, top, T)
    return len({rt._net(t).cluster_id for t in terms}) == 1


def _bends(path):
    return sum(1 for a, n, c in zip(path, path[1:], path[2:])
               if a[0] == n[0] == c[0] and (n[1] - a[1], n[2] - a[2]) != (c[1] - n[1], c[2] - n[2]))


@needs_klayout
class TestWiring(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        import route
        from route.interactive import Wiring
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


def wire_by_clicks(lay, pdk):
    """The flight lines of a placed design wired as a person would with the Route tool, shortest first: start on
    one end's metal, click the other end (on this layer, else one or two layers up); else one corner first.
    Returns ([(net, violations)], [(net, a, b)] not wired)."""
    import klayout.db as db

    import route
    from route.interactive import Wiring, landing
    from sdl import check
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
        from klayout_power_pcells import verify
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
        import route
        from klayout_power_pcells import verify
        from sdl import check, importer
        self.assertEqual(self.left, [])
        self.assertEqual(len(self.wired), 17)
        self.assertEqual([w for w in self.wired if w[1]], [])
        lay = self.lay
        r = check.check(lay.ly, lay.top, lay.sidecar, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        rt = route.Router(lay.ly, lay.top, pdk_rules.get(self.PDK))
        route.label_ports(rt, route.net_terminals(lay.ly, lay.top, lay.sidecar, pdk_rules.get(self.PDK)), lay.PORTS)
        lay.ly.write(self.gds)
        importer.write_sidecar(lay.sidecar, importer.sidecar_path(self.gds))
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
