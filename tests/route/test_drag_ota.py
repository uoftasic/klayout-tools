"""Every run of a 5T OTA's wires dragged, split and dragged, and every corner flipped (RTE-10), on both PDKs: what the
plan calls clean leaves each net joined and apart from the others, with its port labels on it; nothing raises. Once on
an OTA routed here, and once on the reference design, whose wires have no record of their centreline.

    python3 -m unittest tests.route.test_drag_ota
"""

import os
import unittest
from collections import Counter

from tests.power._util import HAVE_MAGIC, REPO
from tests.route import test_refit

STEPS = (-10, -3, 1, 3)                     # of the routing grid


def loose_ends(layout, cell, table, keys):
    """How many ends of the wires ``keys`` touch nothing: no metal or cut is left there without the wire."""
    import klayout.db as db
    from klayout_tools.route import drag
    count = 0
    for key in keys:
        for c in range(len(drag.chains(layout, cell, table, key))):
            ly = db.Layout()
            ly.assign(layout)
            top = ly.cell(cell.name)
            chain = drag.chains(ly, top, table, key)[c]
            nodes = list(chain.nodes)
            for _, shape in chain.shapes:
                shape.delete()
            for way in (nodes, nodes[::-1]):
                metals = {name for name, p in way if p == way[0][1]}
                names = metals | {cut for (lower, cut, _, _), (upper, _, _, _) in zip(table.stack, table.stack[1:])
                                  if metals & {lower, upper}}
                at = db.Box(way[0][1], way[0][1]).enlarged(150, 150)
                count += all(db.Region(top.begin_shapes_rec_touching(ly.layer(*table.layer(name)), at)).is_empty()
                             for name in names)
    return count


class _Edits:
    PDK, LEAST = None, {}                   # LEAST: {kind of edit: how many are clean at least}

    def edits(self):
        """(kind, what, plan function of (layout, cell, chain)) of every edit; ``what`` starts with (branch, chain)."""
        import klayout.db as db
        from klayout_tools.route import drag
        pitch = int(round(drag.PITCH / self.ly.dbu))
        for key in sorted(self.branches()):
            for c, chain in enumerate(drag.chains(self.ly, self.top, self.T, key)):
                for run in chain.runs():
                    name, a = chain.nodes[run]
                    b = chain.nodes[run + 1][1]
                    for step in STEPS:
                        by = db.Vector(pitch * step, pitch * step)
                        yield "drag", (key, c, run, step), lambda w, t, ch, run=run, by=by: drag.plan_drag(
                            w, t, self.T, ch, run, by)
                    if a.distance(b) < 30 * pitch:
                        continue
                    third = [a + db.Vector(round((b.x - a.x) * k / 3 / pitch) * pitch,
                                           round((b.y - a.y) * k / 3 / pitch) * pitch) for k in (1, 2)]
                    by = db.Vector(3 * pitch, 3 * pitch)
                    for marks, part in ((third, 1), (third[:1], 0)):
                        marks = [(name, p) for p in marks]
                        yield "split", (key, c, run, part), lambda w, t, ch, run=run + part, by=by, marks=marks: (
                            drag.plan_drag(w, t, self.T, drag.marked(ch, marks), run, by))
                for first, last in drag.corners(chain):
                    yield "flip", (key, c, first), lambda w, t, ch, first=first, last=last: drag.plan_flip(
                        w, t, self.T, ch, first, last)

    def branches(self):
        from klayout_tools.route.branches import ownership
        return {tag[0] for li in self.ly.layer_indexes() for s in self.top.shapes(li).each()
                if (tag := ownership(s)) is not None}

    def test_every_run_and_corner(self):
        import klayout.db as db
        from klayout_tools.route import drag
        from klayout_tools.schematic import check
        clean = Counter()
        for kind, what, plan_it in self.edits():
            ly = db.Layout()
            ly.assign(self.ly)
            top = ly.cell(self.top.name)
            chain = drag.chains(ly, top, self.T, what[0])[what[1]]
            with self.subTest(kind=kind, what=what[1:], nodes=str(chain.nodes)):
                plan = plan_it(ly, top, chain)
                if plan.violations:
                    continue
                drag.commit(ly, top, self.T, plan)
                result = check.check(ly, top, self.sc, self.T)
                self.assertTrue(result.clean, result.summary())
                self.assertEqual(result.floating, [])
                keys = {chain.key} | {other.key for other, _, _ in plan.others}
                self.assertLessEqual(loose_ends(ly, top, self.T, keys),
                                     loose_ends(self.ly, self.top, self.T, keys), "a jog that leads nowhere")
                clean[kind] += 1
                clean["others"] += bool(plan.others)
        for kind, least in self.LEAST.items():
            self.assertGreaterEqual(clean[kind], least, (kind, clean))


class _Routed(_Edits):
    build = classmethod(test_refit._Refit.build.__func__)

    @classmethod
    def setUpClass(cls):
        test_refit._Refit.setUpClass.__func__(cls)
        cls.ly, cls.top, cls.sc = cls.routed

    def test_centrelines_read_from_the_shapes(self):
        """As the router recorded them, but for a grid step here and there (a jog no longer than the metal drawn over
        it, an end inside its via's pad); drawn again they are clean."""
        from klayout_tools.route import drag
        same = 0
        for key in self.branches():
            chain, = drag.chains(self.ly, self.top, self.T, key)
            read = drag._read(self.ly, self.top, self.T, key)
            self.assertEqual(read.width, chain.width)
            same += read.nodes in (chain.nodes, chain.nodes[::-1])
            self.assertEqual(drag.redraw(self.ly, self.top, self.T, read, read.nodes)[1], [], chain.nodes)
        self.assertGreaterEqual(same, 0.8 * len(self.branches()))


class _Reference(_Edits):
    @classmethod
    def setUpClass(cls):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk
        from klayout_tools.schematic.session import Session
        kmp.register(cls.PDK)
        cls.T = pdk.get(cls.PDK)
        path = os.path.join(REPO, "designs", "ota5t", cls.PDK, "ota5t.gds")
        cls.ly = db.Layout()
        cls.ly.read(path)
        cls.top = cls.ly.cell("ota5t")
        cls.sc = Session().link(cls.ly, path, cls.top)["sidecar"]


@unittest.skipUnless(HAVE_MAGIC, "needs magic + sky130A")
class TestSky130(_Routed, unittest.TestCase):
    PDK, LEAST = "sky130A", {"drag": 120, "split": 20, "flip": 10}


@unittest.skipUnless(test_refit.HAVE_GF, "needs magic + gf180mcuD")
class TestGf180(_Routed, unittest.TestCase):
    PDK, LEAST = "gf180mcuD", {"drag": 140, "split": 20, "flip": 15}


@unittest.skipUnless(HAVE_MAGIC, "needs magic + sky130A")
class TestReferenceSky130(_Reference, unittest.TestCase):
    PDK, LEAST = "sky130A", {"drag": 30, "split": 18, "others": 20}


@unittest.skipUnless(test_refit.HAVE_GF, "needs magic + gf180mcuD")
class TestReferenceGf180(_Reference, unittest.TestCase):
    PDK, LEAST = "gf180mcuD", {"drag": 70, "split": 40, "others": 50}


if __name__ == "__main__":
    unittest.main()
