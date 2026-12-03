"""sdl.abstract: the connectivity check over cached cell abstracts gives what the flat extraction gives.

    python3 -m unittest tests.schematic.test_abstract

Needs only the klayout module: the reference layouts are read from designs/, the edge cases are drawn here.
"""

import os
import unittest
from unittest import mock

from tests.power._util import REPO

from klayout_tools.core import sidecar  # noqa: E402

import klayout.db as db  # noqa: E402
from klayout_tools import pdk as pdk_rules  # noqa: E402

from klayout_tools.schematic import abstract, check, session  # noqa: E402

T = pdk_rules.get("sky130A")


def _key(t):
    return (t.instance, t.name, round(t.at.x, 4), round(t.at.y, 4))


def signature(res):
    """Everything a check reports, in a comparable form."""
    return (res.terminals, res.nets,
            sorted((n, [(round(p.x, 4), round(p.y, 4), round(q.x, 4), round(q.y, 4)) for p, q in lines])
                   for n, lines in res.opens.items()),
            sorted((n, [(_key(a), _key(b)) for a, b in pairs]) for n, pairs in res.pairs.items()),
            res.shorts, sorted(map(_key, res.floating)), sorted(map(_key, res.unavailable)))


def flat_check(layout, top, sidecar, table):
    with mock.patch.object(abstract, "extract", check.extract):
        return check.check(layout, top, sidecar, table)


def partition(extracted, probes):
    """Which of ``probes`` [(layer name, DPoint)] share a net: one group index per probe, None off conductor."""
    l2n, regs = extracted
    groups, out = {}, []
    for name, pt in probes:
        net = l2n.probe_net(regs[name], pt)
        out.append(None if net is None else groups.setdefault(net.cluster_id, len(groups)))
    return out


class TestDesigns(unittest.TestCase):
    """The reference layouts, as they are and with wiring cut: the same report either way."""

    def run_design(self, design, pdk):
        gds = os.path.join(REPO, "designs", design, pdk, design + ".gds")
        if not os.path.isfile(sidecar.path(gds)):
            self.skipTest("no %s layout" % design)
        ly = db.Layout()
        ly.read(gds)
        ln = session.Session().link(ly, gds, None)
        top, sc, table = ly.cell(ln["cell"]), ln["sidecar"], pdk_rules.get(ln["pdk"])
        metal, cut = table.stack[1][0], table.stack[0][1]

        def remove(name, every):
            li = ly.find_layer(*table.layer(name))
            for i, sh in enumerate(list(top.shapes(li).each())):
                if not sh.is_text() and i % every == 0:
                    sh.delete()

        steps = [("as is", lambda: None), ("cut " + metal, lambda: remove(metal, 3)),
                 ("cut " + cut, lambda: remove(cut, 2)),
                 ("short", lambda: top.shapes(ly.layer(*table.layer(metal))).insert(top.bbox()))]
        abstract.clear()
        for name, edit in steps:
            edit()
            with self.subTest(design=design, pdk=pdk, step=name):
                self.assertEqual(signature(check.check(ly, top, sc, table)), signature(flat_check(ly, top, sc, table)))

    def test_ota_sky130(self):
        self.run_design("ota5t", "sky130A")

    def test_ota_gf180(self):
        self.run_design("ota5t", "gf180mcuD")

    def test_ldo(self):
        self.run_design("ldo", "sky130A")

    def test_buck(self):
        self.run_design("buck", "sky130A")


class TestEdgeCases(unittest.TestCase):
    """Drawn layouts: a device cell with two met1/li pads on via arrays, placed twice."""

    def setUp(self):
        abstract.clear()
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.dev = self.ly.create_cell("DEV")
        self.top = self.ly.create_cell("TOP")
        for x in (0.0, 3.0):                      # pad A at x 0..2, pad B at x 3..5
            self.box("li", x, 0, x + 2, 2)
            self.box("met1", x, 0, x + 2, 2)
            for i in range(5):
                for j in range(5):
                    cx, cy = x + 0.2 + 0.36 * i, 0.2 + 0.36 * j
                    self.box("mcon", cx, cy, cx + 0.17, cy + 0.17)
        for dx in (0, 10):
            self.top.insert(db.DCellInstArray(self.dev.cell_index(), db.DTrans(float(dx), 0.0)))

    def box(self, name, x0, y0, x1, y1, cell=None):
        return (cell or self.dev).shapes(self.ly.layer(*T.layer(name))).insert(db.DBox(x0, y0, x1, y1))

    def li_probes(self):
        return [("li", db.DPoint(x + 1, 1)) for x in (0, 3, 10, 13)]

    def assert_same(self, probes):
        flat = partition(check.extract(self.ly, self.top, T), probes)
        self.assertEqual(partition(abstract.extract(self.ly, self.top, T), probes), flat)
        return flat

    def test_cuts_reduced(self):
        regs = abstract.regions(self.ly, self.top, T)
        self.assertEqual(regs["mcon"].count(), 4)          # 100 contacts: one per pad and copy
        self.assertEqual(self.assert_same(self.li_probes()), [0, 1, 2, 3])

    def test_copies_stay_apart(self):
        # copies of one cell, never joined through the cell: still four nets
        self.assertEqual(self.assert_same(self.li_probes()), [0, 1, 2, 3])

    def test_wire_touching_pad_away_from_its_cuts(self):
        # from the corner of pad A, beyond its contacts, over pad B to the same corner of the copy's pad A
        self.box("met1", 1.9, 1.9, 2.0, 3.0, self.top)
        self.box("met1", 1.9, 2.8, 12.0, 3.0, self.top)
        self.box("met1", 11.9, 1.9, 12.0, 3.0, self.top)
        self.assertEqual(self.assert_same(self.li_probes()), [0, 1, 0, 2])

    def test_wire_across_a_pad_is_a_short(self):
        self.box("met1", 0.5, 0.9, 4.5, 1.1, self.top)     # across pads A and B of the first copy
        self.assertEqual(self.assert_same(self.li_probes()), [0, 0, 1, 2])

    def test_top_level_via_on_device_metal(self):
        self.box("via", 0.5, 0.5, 0.65, 0.65, self.top)
        self.box("met2", 0.4, 0.4, 10.8, 0.8, self.top)
        self.box("via", 10.5, 0.5, 10.65, 0.65, self.top)
        self.assertEqual(self.assert_same(self.li_probes()), [0, 1, 0, 2])

    def test_a_planning_copy_shares_the_abstracts(self):
        # Move Routed plans on layout copies: with abstract.shared they reuse the original's abstracts, an edit
        # inside a cell of the copy still gets its own, and the original's stays as it was
        abstract.extract(self.ly, self.top, T)
        built = {k: id(v[1]) for k, v in abstract._CACHE.items()}
        copy = db.Layout()
        copy.assign(self.ly)
        with abstract.shared(copy, self.ly):
            top = copy.cell(self.top.cell_index())
            self.assertEqual(partition(abstract.extract(copy, top, T), self.li_probes()), [0, 1, 2, 3])
            self.assertEqual({k: id(v[1]) for k, v in abstract._CACHE.items()}, built)
            dev = copy.cell(self.dev.cell_index())
            dev.shapes(copy.layer(*T.layer("met1"))).insert(db.DBox(1.5, 0.5, 3.5, 1.5))
            self.assertEqual(partition(abstract.extract(copy, top, T), self.li_probes()), [0, 0, 1, 1])
        self.assertEqual(self.assert_same(self.li_probes()), [0, 1, 2, 3])
        self.assertNotIn(id(copy), abstract._SHARED)

    def test_edit_inside_the_cell_rebuilds(self):
        self.assert_same(self.li_probes())
        self.box("met1", 1.5, 0.5, 3.5, 1.5)                # joins A and B inside the device, both copies
        self.assertEqual(self.assert_same(self.li_probes()), [0, 0, 1, 1])

    def test_gate_from_the_top_falls_back_to_flat(self):
        # diffusion with a contact at each end; poly drawn in the top across it makes a gate
        self.box("diff", 6, 0, 9, 1)
        self.box("li", 6, 0, 6.6, 1)
        self.box("li", 8.4, 0, 9, 1)
        for x in (6.2, 8.6):
            self.box("licon", x, 0.4, x + 0.17, 0.57)
        probes = [("li", db.DPoint(6.3, 0.5)), ("li", db.DPoint(8.7, 0.5))]
        self.assertEqual(self.assert_same(probes), [0, 0])
        self.box("poly", 7.4, -0.5, 7.6, 1.5, self.top)
        self.assertIsNone(abstract.regions(self.ly, self.top, T))
        self.assertEqual(self.assert_same(probes), [0, 1])

    def test_marker_from_the_top_falls_back_to_flat(self):
        self.box("met3", 6, 0, 8, 2)
        self.box("met4", 6, 0, 8, 2)
        self.box("via3", 6.5, 0.5, 6.7, 0.7)
        self.box("via3", 7.3, 1.3, 7.5, 1.5)
        probes = [("met3", db.DPoint(7, 1)), ("met4", db.DPoint(7, 1))]
        self.assertEqual(self.assert_same(probes), [0, 0])
        self.box("capm", 6, 0, 8, 2, self.top)               # a MIM top plate cuts the via3 out
        self.assertIsNone(abstract.regions(self.ly, self.top, T))
        self.assertEqual(self.assert_same(probes), [0, 1])

    def test_contact_touching_another_layer_is_kept(self):
        # a licon inside diffusion and li that also touches poly joins the poly too
        self.box("diff", 6, 0, 8, 1)
        self.box("li", 6, 0, 8, 1)
        self.box("poly", 6.6, 1.0, 6.9, 2.0)
        self.box("licon", 6.6, 0.83, 6.77, 1.0)                # top edge on the poly's bottom edge
        for i in range(3):
            self.box("licon", 7.0 + 0.3 * i, 0.4, 7.17 + 0.3 * i, 0.57)
        probes = [("li", db.DPoint(7.5, 0.5)), ("poly", db.DPoint(6.75, 1.5))]
        self.assert_same(probes)

    def test_moved_instance_uses_the_cache(self):
        abstract.regions(self.ly, self.top, T)
        built = dict(abstract._CACHE)
        next(self.top.each_inst()).transform(db.DTrans(0.0, 5.0))
        moved = [("li", db.DPoint(1, 6)), ("li", db.DPoint(4, 6)), ("li", db.DPoint(11, 1))]
        self.assertEqual(self.assert_same(moved), [0, 1, 2])
        self.assertEqual({k: id(v[1]) for k, v in abstract._CACHE.items()}, {k: id(v[1]) for k, v in built.items()})


if __name__ == "__main__":
    unittest.main()
