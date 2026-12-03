"""Whole-net unrouting and the ECO rip-up (route.nets, roadmap RTE-5), on pads with labelled contacts."""

import unittest

from tests.power._util import needs_klayout
from tests.route.test_maze import T, _box, _cell


@needs_klayout
class TestNets(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools.core import props
        from klayout_tools.route import Router, net_terminals
        from klayout_tools.schematic import importer

        self.layout, self.top = _cell()
        pad = self.layout.create_cell("pad")
        _box(self.layout, pad, "met1", 0, 0, 0.5, 0.5)
        pad.shapes(self.layout.layer(*T.label["met1"])).insert(db.DText("P", 0.25, 0.25))
        self.sidecar = {"instances": {}, "ports": []}
        # N joins a and b along y = 0; M joins c and d along y = 4
        for name, x, y, net in (("a", 0, 0, "N"), ("b", 5000, 0, "N"), ("c", 0, 4000, "M"), ("d", 5000, 4000, "M")):
            inst = self.top.insert(db.CellInstArray(pad.cell_index(), db.Trans(x, y)))
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            self.sidecar["instances"][name] = {"kind": "block", "terminals": {"P": net}}
        terms = net_terminals(self.layout, self.top, self.sidecar, T)
        router = Router(self.layout, self.top, T)
        for net in ("N", "M"):
            router.route(*terms[net], net, insert=True)

    def opens(self):
        from klayout_tools.schematic import check
        return sorted(check.check(self.layout, self.top, self.sidecar, T).opens)

    def test_branches_by_net(self):
        from klayout_tools.route import nets
        self.assertEqual(self.opens(), [])
        n, m = (nets.net_branches(self.layout, self.top, self.sidecar, T, {net}) for net in ("N", "M"))
        self.assertEqual((len(n), len(m)), (1, 1))
        self.assertNotEqual(n, m)
        self.assertEqual(nets.nets_at(self.layout, self.top, self.sidecar, T, n[0]), ["N"])

    def test_unroute_one_net(self):
        from klayout_tools.route import nets
        removed, kept = nets.unroute_nets(self.layout, self.top, self.sidecar, T, ["N"])
        self.assertEqual((len(removed), kept), (1, []))
        self.assertEqual(self.opens(), ["N"])                       # M keeps its route
        self.assertEqual(nets.net_branches(self.layout, self.top, self.sidecar, T, {"N"}), [])

    def test_eco_rip_up(self):
        """An ECO that moves pad c onto net N leaves N and M shorted through M's route; ripping up the shorted
        nets removes both routes, and both come back as plain opens."""
        from klayout_tools.route import nets
        from klayout_tools.schematic import check
        self.sidecar["instances"]["c"]["terminals"]["P"] = "N"
        res = check.check(self.layout, self.top, self.sidecar, T)
        self.assertEqual(nets.shorted_nets(res), ["M", "N"])
        removed, kept = nets.unroute_nets(self.layout, self.top, self.sidecar, T, nets.shorted_nets(res))
        self.assertEqual((len(removed), kept), (2, []))
        res = check.check(self.layout, self.top, self.sidecar, T)
        self.assertEqual((res.shorts, sorted(res.opens)), ([], ["N"]))      # d is alone on M: nothing to route

    def test_short_path(self):
        """VER-3: a met1 bridge from pad b (N) to pad d (M) shorts the nets; the located path runs from one net's
        terminal through the bridge to the other's."""
        import klayout.db as db
        from klayout_tools.schematic import check, debug
        self.assertIsNone(debug.short_path(self.layout, self.top, self.sidecar, T))
        bridge = db.DBox(5.15, 0.3, 5.35, 4.2)
        _box(self.layout, self.top, "met1", bridge.left, bridge.bottom, bridge.right, bridge.top)
        self.assertEqual(check.check(self.layout, self.top, self.sidecar, T).shorts, [["M", "N"]])
        found = debug.short_path(self.layout, self.top, self.sidecar, T)
        self.assertEqual(found.nets, ("M", "N"))
        boxes = [poly.bbox() for _, poly in found.path]
        self.assertIn(bridge, boxes)
        self.assertNotIn(bridge, (boxes[0], boxes[-1]))                 # the ends are the two nets' own shapes
        self.assertLess(found.length_um, 8.0)                           # the bridge, not around through the routes
        self.assertTrue(found.bbox().contains(bridge.center()))


    def test_open_pieces(self):
        """VER-3: after unrouting N, its two pads are two pieces, each with its terminal and its own metal."""
        from klayout_tools.route import nets
        from klayout_tools.schematic import debug
        self.assertEqual(len(debug.open_pieces(self.layout, self.top, self.sidecar, T, "N")), 1)
        nets.unroute_nets(self.layout, self.top, self.sidecar, T, ["N"])
        pieces = debug.open_pieces(self.layout, self.top, self.sidecar, T, "N")
        self.assertEqual(sorted(names for names, _ in pieces), [["a.P"], ["b.P"]])
        self.assertTrue(all(shapes for _, shapes in pieces))


if __name__ == "__main__":
    unittest.main()
