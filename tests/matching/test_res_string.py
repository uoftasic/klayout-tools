"""RES_STRING (MAT-7): the plan (no PDK needed), the cell in both decks and LVS tools on both PDKs, and resistors of a
schematic made one block.

    python3 -m unittest tests.matching.test_res_string
"""

import os
import shutil
import tempfile
import unittest

from klayout_tools.matching import balance, res_string
from klayout_tools.matching.res_string import StringError
from tests.route.test_width import HAVE_GF, HAVE_MAGIC


class TestPlan(unittest.TestCase):
    def sides_hold(self, p):
        """Every unit has one node above and one below, and each row draws a node on one side."""
        for row, sides in zip(p.rows, p.sides):
            for u in row:
                if u is not None:
                    self.assertEqual({sides[n] for n in u.nodes}, {1, -1})

    def test_segments(self):
        self.assertEqual(res_string.parse("1,2"), [[1, 2]])
        self.assertEqual(res_string.parse(" 3x1 2 / 4 "), [[1, 1, 1, 2], [4]])
        for bad in ("", "0", "1,a", "0x1", "1//2", "300", "27x1/" * 3, "/".join("1" * 27)):
            with self.subTest(bad=bad), self.assertRaises(StringError):
                res_string.parse(bad)

    def test_taps(self):
        p = res_string.plan("1,2")
        self.assertEqual(list(p.taps.values()), ["T0", "T1", "T2"])
        self.assertEqual(list(p.taps), [(0, 0), (0, 1), (0, 3)])            # node 2 has no tap
        self.assertEqual(list(res_string.plan("2/1,1").taps.values()), ["A0", "A1", "B0", "B1", "B2"])

    def test_centroid(self):
        for segments, pattern in (("1,2", "BAB"), ("2/6", "BABBBBAB"), ("4/4", "ABBABAAB"), ("2,2", None), ("2,4,8", None)):
            with self.subTest(segments=segments):
                p = res_string.plan(segments, order="centroid", dummies=0)
                self.sides_hold(p)
                self.assertTrue(all(abs(v) < 1e-9 for v in p.offsets.values()), p.offsets)
                if pattern:
                    self.assertEqual(p.pattern, pattern)
        self.assertEqual(res_string.plan("2,2", pattern="abba").pattern, ".ABBA.")

    def test_fold_back(self):
        """Out and back: 0, 7, 1, 6, ...; a node's units are at most two places apart, and a gradient does less."""
        p = res_string.plan("8x1", order="foldback", dummies=0)
        self.assertEqual([u.index for u in p.rows[0]], [0, 7, 1, 6, 2, 5, 3, 4])
        self.assertEqual(sorted(balance.fold_back(7)), list(range(7)))
        for n in (8, 16, 32):
            back, line = (res_string.plan("%dx1" % n, order=o).left_over for o in ("foldback", "line"))
            self.assertLess(back[0], 0.65 * line[0], n)
            self.assertLess(back[1], 0.9 * line[1], n)
            places = {u.index: i for i, u in enumerate(res_string.plan("%dx1" % n, order="foldback").rows[0]) if u}
            self.assertLessEqual(max(abs(places[k] - places[k + 1]) for k in range(n - 1)), 2)

    def test_balance(self):
        """The order found never has worse centres than the optimized one, and a smaller difference in spread."""
        from klayout_tools.matching.pattern import build
        for counts in ((("A", 2), ("B", 6)), (("A", 4), ("B", 4)), (("A", 8), ("B", 8)), (("A", 2), ("B", 4), ("C", 8)),
                       (("A", 3), ("B", 5)), (("A", 16), ("B", 48)), tuple((x, 4) for x in "ABCDEFGH")):
            n = sum(c for _, c in counts)
            start = "".join(build(list(counts), rows=1, cols=n, style="optimized").grid[0])
            got = balance.order(counts, start)
            self.assertEqual(sorted(got), sorted(start))
            self.assertLessEqual(balance.score(got)[:2], balance.score(start)[:2], counts)
        for n in (4, 8, 16):                # 16 and 16 are not tried one by one: nearly nothing is left
            p = res_string.plan("%d/%d" % (n, n), order="centroid", dummies=0)
            self.assertEqual(balance.score(p.pattern)[0], 0)
            self.assertLess(p.left_over[1], 0.002 if n == 16 else 1e-9)

    def test_left_over(self):
        """Against the ratio worked out by hand."""
        self.assertEqual(res_string.plan("1,2", order="centroid").left_over[0], 0)
        straight, bowed = res_string.plan("2/6", pattern="AABBBBBB").left_over
        x = [1 + 0.01 * (i / 7 - 0.5) for i in range(8)]
        self.assertAlmostEqual(straight, 100 * abs(sum(x[2:]) / 6 / (sum(x[:2]) / 2) - 1))
        self.assertLess(res_string.plan("2/6", order="centroid").left_over[1], 0.3 * bowed)

    def test_mismatch(self):
        self.assertAlmostEqual(res_string.unit_sigma("res_high_po_1p41", 0, 10), 0.0354 / 14.1 ** 0.5)
        self.assertAlmostEqual(res_string.unit_sigma("res_xhigh_po_0p35", 0, 10), 0.0347 / 3.5 ** 0.5)
        self.assertIsNone(res_string.unit_sigma("ppolyf_u_1k", 1, 10))

    def test_rows(self):
        """A folded string starts each row in the column the one below ended in, from the node that ended there."""
        for segments, rows in (("17x1", 3), ("8x1", 2), ("3,2/2,1", 2), ("64x1", 5)):
            with self.subTest(segments=segments, rows=rows):
                p = res_string.plan(segments, rows=rows, dummies=1)
                self.sides_hold(p)
                self.assertEqual(sum(u is not None for row in p.rows for u in row), len(p.units))
                self.assertEqual(len({len(row) for row in p.rows}), 1)
                for low, high, below, above in zip(p.rows, p.rows[1:], p.sides, p.sides[1:]):
                    for node in set(below) & set(above):
                        self.assertEqual((below[node], above[node]), (1, -1))
                        self.assertEqual(*[[i for i, u in enumerate(row) if u and node in u.nodes]
                                           for row in (low, high)])

    def test_refused(self):
        for kw, param in ((dict(rows=2, order="centroid"), "rows"), (dict(rows=9), "rows"), (dict(order="x"), "order"),
                          (dict(dummies=9), "dummies"), (dict(pattern="AB"), "pattern"),
                          (dict(pattern="ABCC"), "pattern"), (dict(rows=2, order="foldback"), "rows")):
            with self.subTest(kw=kw), self.assertRaises(StringError) as e:
                res_string.plan("1,2", **kw)
            self.assertEqual(e.exception.param, param)
        with self.assertRaises(StringError) as e:
            res_string.plan("2/6", order="foldback")
        self.assertEqual(e.exception.param, "order")


class _String:
    """The cell, and a schematic's resistors made into it, on one PDK."""

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import libraries, pdk as pdk_rules
        kmp.register(cls.PDK)
        libraries.register()
        cls.T = pdk_rules.get(cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="res_string_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def folder(self, name):
        path = os.path.join(self.work, name)
        os.makedirs(path)
        return path

    def signoff(self, ly, name, spice):
        """Clean in both decks; matches ``spice`` in both LVS tools."""
        from klayout_tools.verify import signoff
        work = self.folder("check_" + name)
        gds = os.path.join(work, name + ".gds")
        ly.write(gds)
        for run in (signoff.klayout_drc, signoff.magic_drc):
            d = os.path.join(work, run.__name__)
            os.makedirs(d)
            self.assertEqual(run(gds, name, d, pdk=self.PDK), {}, run.__name__)
        for run in (signoff.klayout_lvs, signoff.netgen_compare):
            d = os.path.join(work, run.__name__)
            os.makedirs(d)
            matched, info = run(gds, name, spice, d, pdk=self.PDK)
            self.assertTrue(matched, (run.__name__, str(info)[-1500:]))

    def spice(self, name, ports, resistors):
        path = os.path.join(self.work, name + ".spice")
        with open(path, "w") as f:
            f.write(".subckt %s %s\n" % (name, " ".join(ports)))
            for ref, a, b, *rest in resistors:
                f.write("%s %s %s VSS %s\n" % (ref, a, b, " ".join([self.MODEL] + rest)))
            f.write(".ends\n")
        return path

    def test_cell(self):
        """A mixed divider and a folded ladder, against netlists written by hand."""
        import klayout.db as db
        chain = ["T0", "T1", "m", "T2"]
        ladder = ["T%d" % i for i in range(8)]
        for name, nodes, kw in (("divider", chain, dict(segments="1,2", order="centroid")),
                                ("ladder", ladder, dict(segments="7x1", rows=2, dummies=2)),
                                ("back", ladder, dict(segments="7x1", order="foldback"))):
            with self.subTest(name=name):
                ly = db.Layout()
                ly.dbu = 0.001
                top = ly.create_cell(name)
                out = res_string.draw(ly, top, self.DEVICE, self.W, self.L, pdk=self.PDK, **kw)
                pins = [n for n in nodes if n[0] == "T"]
                self.assertEqual(out["pins"], pins + ["B"])
                path = self.spice(name, pins + ["VSS"], [("XR%d" % i, a, b) for i, (a, b) in
                                                         enumerate(zip(nodes, nodes[1:]))])
                with open(path) as f:
                    text = f.read().replace("VSS", "B")
                with open(path, "w") as f:
                    f.write(text)
                self.signoff(ly, name, path)

    def test_pcell(self):
        import klayout.db as db
        from klayout_tools import libraries
        ly = db.Layout()
        decl = db.Library.library_by_name(libraries.NAMES[self.PDK]).layout().pcell_declaration("RES_STRING")
        params = decl.get_parameters()
        names = [p.name for p in params]

        def form(**given):                  # the Result line of the parameter form
            return decl.coerce_parameters(ly, [given.get(p.name, p.default) for p in params])[names.index("info")]

        cell = ly.create_cell("RES_STRING", libraries.NAMES[self.PDK], {"segments": "1,2", "order": "centroid"})
        self.assertEqual({s.text.string for s in cell.shapes(ly.layer(*self.T.label[self.T.stack[-4][0]])).each()
                          if s.is_text()}, {"T0", "T1", "T2"})
        self.assertRegex(form(segments="1,2", order="centroid"), "3 units .* 3 taps, .* pattern BAB, centres coincide")
        bad = ly.create_cell("RES_STRING", libraries.NAMES[self.PDK], {"segments": "1,2", "pattern": "AB"})
        self.assertIn("not drawn: pattern AB", form(segments="1,2", pattern="AB"))
        self.assertTrue(any("GEN_ERROR RES_STRING" in s.text.string for s in bad.shapes(ly.layer(255, 0)).each()
                            if s.is_text()))

    def test_sizes(self):
        """A size Magic can't draw is refused, not rounded."""
        import klayout.db as db
        ly = db.Layout()
        for size, param in (((self.W, 0.01), "l"), ((self.W, -1), "l")):
            with self.assertRaises(StringError) as e:
                res_string.draw(ly, ly.create_cell("x"), self.DEVICE, *size, "1,2", pdk=self.PDK)
            self.assertEqual(e.exception.param, param)

    def imported(self, name, ports, resistors):
        import klayout.db as db
        from klayout_tools.schematic.session import Session
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell(name)
        s = Session(write_on_change=False)
        path = os.path.join(self.work, name + "_link.gds")
        spice = self.spice(name, ports, resistors)
        s.import_netlist(ly, top, spice, path=path, pdk=self.PDK)
        return s, ly, top, path, spice

    def test_schematic(self):
        """A divider and a matched pair of strings of a schematic: made, checked for matching, routed, signed off."""
        from klayout_tools.matching import arrays, checker
        from klayout_tools.route import maze
        from klayout_tools.schematic import check
        s, ly, top, path, spice = self.imported("fb", ["VOUT", "FB", "VSS"], [
            ("XRT", "VOUT", "FB"), ("XRB1", "FB", "RM"), ("XRB2", "RM", "VSS"),
            ("XRL", "VOUT", "OUT2", self.MULT), ("XRM", "OUT2", "VSS")])
        names = ["XRT", "XRB1", "XRB2"]
        name, _ = s.make_array(ly, top, names, path)
        sc = s.link(ly, path, top)["sidecar"]
        spec = sc["instances"][name]
        self.assertEqual((spec["cell"], spec["params"]["segments"], spec["params"]["order"]),
                         ("RES_STRING", "2,1", "centroid"))
        self.assertEqual(spec["terminals"], {"T0": "VSS", "T1": "FB", "T2": "VOUT", "B": "VSS"})
        devs = checker.devices(ly, top, sc, self.T)
        self.assertAlmostEqual((devs["XRB1"].centroid.x + devs["XRB2"].centroid.x) / 2, devs["XRT"].centroid.x, 3)
        self.assertTrue(all(devs[n].vertical for n in names))
        other, _ = s.make_array(ly, top, ["XRL", "XRM"], path)                   # two parallel copies and one unit
        sc = s.link(ly, path, top)["sidecar"]
        self.assertEqual(sorted(sc["instances"][other]["terminals"].values()).count("OUT2"), 2)
        self.assertEqual(checker.devices(ly, top, sc, self.T)["XRL"].area, 2 * devs["XRT"].area)
        _, failed = maze.route_opens(ly, top, sc, self.T)
        self.assertEqual(failed, [])
        result = check.check(ly, top, sc, self.T)
        self.assertFalse(result.opens or result.shorts or result.floating, result.summary())
        self.label(ly, top, sc, ["VOUT", "FB", "VSS"])
        self.signoff(ly, "fb", spice)
        self.assertEqual(sorted(arrays.split(ly, top, sc, name)), sorted(names))

    def label(self, ly, top, sc, ports):
        import klayout.db as db
        from klayout_tools.schematic import terminals
        for net in ports:
            t = next(t for t in terminals.terminals(ly, top, sc, self.T)
                     if sc["instances"][t.instance]["terminals"].get(t.name) == net and t.name != "B")
            box = db.DBox(t.at, t.at).enlarged(0.07, 0.07)
            top.shapes(ly.layer(*self.T.pin[t.layer])).insert(box)
            top.shapes(ly.layer(*self.T.label[t.layer])).insert(db.DText(net, db.DTrans(db.DVector(t.at))))

    def test_refused(self):
        from klayout_tools.matching import arrays
        s, ly, top, path, _ = self.imported("odd", ["A", "B", "VSS"], [
            ("XR1", "A", "B"), ("XR2", "B", "VSS"), ("XR3", "B", "B"), ("XR4", "B", "A", self.LONGER)])
        sc = s.link(ly, path, top)["sidecar"]
        for names, why in ((["XR1", "XR3"], "both ends on one net"), (["XR1", "XR4"], "equal units")):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, why):
                arrays.propose(sc, names, ly, top)

    def test_update(self):
        """A schematic update moves the pins to new nets, and reports a string whose taps no longer fit."""
        import copy
        from klayout_tools.matching import arrays
        s, ly, top, path, _ = self.imported("upd", ["A", "B", "VSS"], [
            ("XR1", "A", "M"), ("XR2", "M", "B"), ("XR3", "B", "VSS")])
        name, _ = s.make_array(ly, top, ["XR1", "XR2", "XR3"], path)
        old = s.link(ly, path, top)["sidecar"]["instances"]

        def update(change, ports=("A", "B", "VSS")):
            want = {n: copy.deepcopy(spec) for n, spec in old.items() if n != name}
            change(want)
            return arrays.carry(old, want, {name}, ports), want[name]["terminals"]

        def rename(want):
            nets = want["XR1"]["terminals"]
            nets.update({pin: "C" for pin, net in nets.items() if net == "A"})

        broken, pins = update(rename, ("C", "B", "VSS"))
        self.assertEqual(broken, {})
        self.assertIn("C", pins.values())
        self.assertNotIn("A", pins.values())
        broken, _ = update(lambda want: None, ("A", "B", "M", "VSS"))           # M is a port now: it needs a tap
        self.assertEqual(broken, {name: "the resistors' connections changed"})


@unittest.skipUnless(HAVE_MAGIC, "needs Magic and sky130A")
class TestSky130(_String, unittest.TestCase):
    PDK, DEVICE, W, L = "sky130A", "res_xhigh_po_0p35", 0.0, 5.0
    MODEL, MULT, LONGER = "sky130_fd_pr__res_xhigh_po_0p35 L=5", "mult=2 m=2", "L=7"


@unittest.skipUnless(HAVE_GF, "needs Magic and gf180mcuD")
class TestGf180(_String, unittest.TestCase):
    PDK, DEVICE, W, L = "gf180mcuD", "ppolyf_u_1k", 1.0, 5.0
    MODEL, MULT, LONGER = "ppolyf_u_1k r_width=1e-6 r_length=5e-6", "m=2", "r_length=7e-6"


if __name__ == "__main__":
    unittest.main()
