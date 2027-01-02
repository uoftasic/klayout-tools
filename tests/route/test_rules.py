"""Routing rules by net (RTE-7, ``maze.Router(rules=...)``): a wire as wide as its net's class says where there is room
and narrower only where there is not, its spacing and cuts per via likewise; random clutter in both decks; a whole OTA
routed with wide supplies, and the editing tools on it.

    python3 -m unittest tests.route.test_rules
"""

import os
import random
import shutil
import tempfile
import unittest

from tests.power.test_decap import CHIP_RULES
from tests.route import test_drag_ota, test_refit
from tests.route.test_width import HAVE_GF, HAVE_MAGIC, _box, _cell, _term, needs_klayout

from klayout_tools import pdk as pdk_rules


@needs_klayout
class TestEngine(unittest.TestCase):
    T = pdk_rules.get("sky130A")

    def pins(self, gap=12.0, close=0.14):
        """Two met1 pins of the minimum width, ``gap`` um apart, each between two others ``close`` um away."""
        ly, top = _cell()
        for x in (0.0, gap):
            for k in (-1, 0, 1):
                left = x - 0.07 + k * (0.14 + close)
                _box(ly, top, self.T, "met1", left, 0, left + 0.14, 2)
        return ly, top, _term("met1", 0, 1), _term("met1", gap, 1)

    def route(self, cell, rule=None, layers=("met1", "met2", "met3"), **kw):
        from klayout_tools.route import maze
        ly, top, a, b = cell
        r = maze.Router(ly, top, self.T, layers=list(layers), rules={"n1": rule} if rule else None, **kw)
        return r.route(a, b, "N1", insert=True)

    def test_wide_in_the_open_narrow_at_the_pins(self):
        import klayout.db as db
        from klayout_tools.route import maze
        from klayout_tools.route.branches import width_of
        from klayout_tools.route.rules import Rule
        with self.assertRaises(maze.NoRoute):           # all the way at 2 um: no room at the pins
            self.route(self.pins(), width=2.0)
        for kw in ({"rule": Rule(2.0)}, {"width": 2.0, "taper": True}):
            cell = self.pins()
            out = self.route(cell, **kw)
            self.assertEqual(out.violations, [])
            self.assertEqual(out.width, 2.0)
            self.assertLess(out.narrow, 4.0)
            self.assertGreater(out.length - out.narrow, 6.0)
            widths = [w for _, w, _ in out.legs]
            self.assertEqual(widths[0], widths[-1])
            self.assertIn(2.0, widths)
            # the legs are the wire, each shape with its own width
            total = {n: db.Region() for n in out.shapes}
            for shapes, _, _ in out.legs:
                for n, region in shapes.items():
                    total[n] += region
            for n, region in out.shapes.items():
                self.assertTrue((region ^ total[n].merged()).is_empty(), n)
            kept = {width_of(s) for li in cell[0].layer_indexes() for s in cell[1].shapes(li).each()}
            self.assertEqual(kept, set(widths) | {None})

    def test_no_rule_no_change(self):
        """Nets without a rule are routed as ever, beside nets that have one."""
        from klayout_tools.route import maze
        from klayout_tools.route.rules import Rule
        plain = self.route(self.pins())
        ly, top, a, b = self.pins()
        other = maze.Router(ly, top, self.T, layers=["met1", "met2", "met3"], rules={"X": Rule(2.0, None, 4)}).route(
            a, b, "N1")
        self.assertEqual({n: str(r) for n, r in plain.shapes.items()}, {n: str(r) for n, r in other.shapes.items()})
        self.assertIsNone(other.legs)

    def test_cuts(self):
        """A via has the cuts asked for where there is room, whatever the width."""
        from klayout_tools.route.rules import Rule
        for cuts, least in ((1, 1), (2, 4), (4, 4), (5, 9)):
            ly, top = _cell()
            _box(ly, top, self.T, "met1", 0, 0, 3, 3)
            _box(ly, top, self.T, "met3", 12, 0, 15, 3)
            out = self.route((ly, top, _term("met1", 1.5, 1.5), _term("met3", 13.5, 1.5)), Rule(vias=cuts))
            self.assertEqual((out.violations, out.single), ([], 0))
            self.assertEqual(out.shapes["via"].count(), least * (out.shapes["via"].count() // least))
            self.assertGreaterEqual(out.shapes["via"].count(), least)

    def spacing_to(self, region, box):
        """um between ``region`` and a DBox, at most 3."""
        import klayout.db as db
        wall = db.Region(box.to_itype(0.001))
        for k in range(1, 61):
            if not region.separation_check(wall, 50 * k, False, db.Metrics.Euclidian).is_empty():
                return 0.05 * (k - 1)
        return 3.0

    def test_spacing_both_ways(self):
        """A net's own spacing is kept by its wire, and by other nets' wires to it."""
        import klayout.db as db
        from klayout_tools.route import maze
        from klayout_tools.route.rules import Rule
        wall = db.DBox(3, -4, 9, 1.0)
        for own in (True, False):
            ly, top = _cell()
            _box(ly, top, self.T, "met1", 0, 0, 1, 2)
            _box(ly, top, self.T, "met1", 11, 0, 12, 2)
            _box(ly, top, self.T, "met1", wall.left, wall.bottom, wall.right, wall.top)
            r = maze.Router(ly, top, self.T, layers=["met1"], rules={("N1" if own else "HV"): Rule(spacing=0.8)})
            r.know({"HV": [_term("met1", 6, 0)]})
            out = r.route(_term("met1", 0.5, 1), _term("met1", 11.5, 1), "N1")
            self.assertEqual(out.violations, [])
            self.assertGreaterEqual(self.spacing_to(out.shapes["met1"], wall), 0.8 - 1e-6)
            self.assertEqual(out.narrow, 0)
            plain = maze.Router(ly, top, self.T, layers=["met1"]).route(_term("met1", 0.5, 1),
                                                                         _term("met1", 11.5, 1), "N1")
            self.assertLess(self.spacing_to(plain.shapes["met1"], wall), 0.5)

    def test_a_rule_costs_no_connection(self):
        """Through a gap only the thinnest wire fits, and with a search that reaches its limit."""
        from klayout_tools.route.rules import Rule
        ly, top = _cell()
        _box(ly, top, self.T, "met1", 0, 0, 2, 2)
        _box(ly, top, self.T, "met1", 14, 0, 16, 2)
        for y0, y1 in ((-9, 0.79), (1.21, 11)):
            _box(ly, top, self.T, "met1", 7, y0, 7.4, y1)
        for layer, x in (("met1", -9), ("met1", 25)):
            _box(ly, top, self.T, layer, x, -9, x + 0.5, 11)
        for y in (-9, 11):
            _box(ly, top, self.T, "met1", -9, y, 25.5, y + 0.5)
        cell = ly, top, _term("met1", 1, 1), _term("met1", 15, 1)
        out = self.route(cell, Rule(1.5, 0.6, 4), layers=["met1"])
        self.assertEqual(out.violations, [])
        self.assertTrue(0.3 < out.narrow < 5, out.narrow)

    def test_rules_of_the_constraint_file(self):
        from klayout_tools.route import rules
        from klayout_tools.schematic import constraints
        work = tempfile.mkdtemp(prefix="route_rules_")
        self.addCleanup(shutil.rmtree, work, True)
        side = {"source": {"path": "amp.sch"}}
        gds = os.path.join(work, "amp.gds")
        self.assertEqual(rules.of_layout(side, gds), {})
        with open(os.path.join(work, "amp.constraints.yaml"), "w") as f:
            f.write("net_classes:\n  power: {nets: [VDD, VSS], width: 1.5, vias: 4}\n  hv: {nets: [SW], spacing: 0.6}\n"
                    "  in: {nets: [INP, INN], match_length: 0.05}\n")
        power = rules.Rule(1.5, None, 4)
        self.assertEqual(rules.of_layout(side, gds), {"VDD": power, "VSS": power, "SW": rules.Rule(None, 0.6)})
        with open(os.path.join(work, "amp.constraints.yaml"), "w") as f:
            f.write("net_classes:\n  power: {nets: [VDD], width: wide}\n")
        with self.assertRaisesRegex(constraints.ConstraintError, "width must be a positive number"):
            rules.of_layout(side, gds)


class TestNetClassesInTheFile(unittest.TestCase):
    TEXT = """# the amplifier
version: 1
match:                          # devices that must match
  - {name: pair, devices: [XM1, XM2]}   # input
net_classes:                    # routing rules
  # supplies
  power: {nets: [VDD, VSS], width: 1.0}   # wide
  # the inputs
  inputs:
    nets: [VINP, VINN]
    match_length: 0.05   # tight

# by hand
shield:
  - {net: VOUT, with: VSS}
"""

    def change(self, classes, text=None):
        import yaml
        from klayout_tools.schematic import constraints
        out = constraints.with_net_classes(self.TEXT if text is None else text, classes)
        self.assertEqual((yaml.safe_load(out) or {}).get("net_classes") or {}, classes)
        return out

    def test_only_what_changes(self):
        import yaml
        have = yaml.safe_load(self.TEXT)["net_classes"]
        self.assertEqual(self.change(have), self.TEXT)
        wide = self.change(dict(have, power={"nets": ["VDD", "VSS"], "width": 2.0, "vias": 4}))
        self.assertEqual(wide, self.TEXT.replace("  # supplies\n  power: {nets: [VDD, VSS], width: 1.0}   # wide\n",
                                                 wide.split("# routing rules\n")[1].split("  # the inputs")[0]))
        more = self.change(dict(have, hv={"nets": ["SW"], "spacing": 0.6}))
        for line in self.TEXT.splitlines():
            self.assertIn(line, more)
        fewer = self.change({"inputs": have["inputs"]})
        self.assertNotIn("supplies", fewer)
        self.assertIn("  # the inputs\n  inputs:\n    nets: [VINP, VINN]\n    match_length: 0.05   # tight\n\n"
                      "# by hand\nshield", fewer)
        none = self.change({})
        self.assertIn("# by hand\nshield:", none)
        self.assertIn("# devices that must match", none)

    def test_other_ways_to_write_it(self):
        power = {"power": {"nets": ["VDD"], "width": 2.0}}
        for text in ("", "# nothing yet\n", "version: 1", "net_classes: {a: {nets: [X]}}\nversion: 1\n",
                     "version: 1\nnet_classes: {}\n", "net_classes:\nversion: 1\n",
                     "net_classes: {a: {nets: [X]},\n  b: {nets: [Y]}}\nversion: 1\n",
                     "'net_classes':\n    a:\n        nets:\n        - X\n"):
            with self.subTest(text):
                out = self.change(power, text)
                for line in text.splitlines():
                    if line.startswith(("#", "version")):
                        self.assertIn(line, out)

    def test_mistakes(self):
        from klayout_tools.schematic import constraints
        for classes, why in (({"a": {"nets": ["X"], "width": -1}}, "width"), ({"a": {"nets": []}}, "at least 1 net"),
                             ({"a": {"nets": ["X"]}, "b": {"nets": ["x"]}}, "already in class a")):
            with self.assertRaisesRegex(constraints.ConstraintError, why):
                constraints.with_net_classes(self.TEXT, classes)
        with self.assertRaisesRegex(constraints.ConstraintError, "YAML"):
            constraints.with_net_classes("net_classes: [", {})


def clutter(ly, name, T, rnd, size=25000):
    """(cell, terminal, terminal): two narrow pins between close neighbours, and random metal on every layer."""
    import klayout.db as db
    from klayout_tools.route import maze
    names = maze.DEFAULT_LAYERS[T.name]
    L = [maze.layer_rules(T, n, ly.dbu) for n in names]
    cell, taken = ly.create_cell(name), [db.Region() for _ in L]

    def put(z, box, far=None):
        region = db.Region(box)
        if far is None or (region.sized(far) & taken[z]).is_empty():
            taken[z] += region
            cell.shapes(ly.layer(*T.layer(names[z]))).insert(box)
            return True
        return False
    pins = []
    for x0, x1 in ((1000, 7000), (17000, 23000)):
        while True:
            z = rnd.randrange(len(L) - 1)
            w, h = L[z].w_min, max(int(L[z].area * 1e6 / L[z].w_min) // 10 * 10 + 200, 1500)
            x, y = rnd.randrange(x0, x1, 10), rnd.randrange(1000, size - 4000, 10)
            if put(z, db.Box(x, y, x + w, y + h), L[z].s_wide + w + 250):
                break
        pins.append(_term(names[z], (x + w // 2) * ly.dbu, (y + h // 2) * ly.dbu))
        side = rnd.choice((-1, 1)) * (L[z].s + w)
        put(z, db.Box(x + side, y, x + side + w, y + h))
    for _ in range(rnd.choice((4, 10, 18))):
        z = rnd.randrange(len(L))
        w, h = max(rnd.choice((0, 500, 1000, 3000)), L[z].w_min), rnd.randrange(3000, 14000, 10)
        w, h = (w, h) if rnd.random() < 0.5 else (h, w)
        x, y = rnd.randrange(0, size - w, 10), rnd.randrange(0, size - h, 10)
        put(z, db.Box(x, y, x + w, y + h), L[z].s_wide + 20)
    return cell, pins[0], pins[1]


class _Clutter:
    PDK, SEED = None, 1

    def test_clean_in_both_decks(self):
        import klayout.db as db
        from klayout_tools.route import maze
        from klayout_tools.route.rules import Rule
        from klayout_tools.verify import signoff
        T, rnd = pdk_rules.get(self.PDK), random.Random(self.SEED)
        ly = db.Layout()
        ly.dbu = 0.001
        top, routed, narrow, length = ly.create_cell("TOP"), 0, 0.0, 0.0
        for k in range(20):
            cell, a, b = clutter(ly, "C%d" % k, T, rnd)
            top.insert(db.CellInstArray(cell.cell_index(), db.Trans(k % 5 * 40000, k // 5 * 40000)))
            rule = Rule(rnd.choice((None, 0.5, 1, 2, 3.5)), rnd.choice((None, None, 0.6, 1.0)), rnd.choice((1, 2, 4)))
            try:
                out = maze.Router(ly, cell, T, rules={"N": rule}).route(a, b, "N", insert=True)
            except maze.NoRoute:
                with self.assertRaises(maze.NoRoute, msg=rule):     # not for the rule
                    maze.Router(ly, cell, T).route(a, b, "N")
                continue
            with self.subTest(k=k, rule=rule):
                self.assertEqual(out.violations, [])
            routed, narrow, length = routed + 1, narrow + out.narrow, length + out.length
        self.assertGreaterEqual(routed, 14)
        self.assertLess(narrow, 0.25 * length)
        work = tempfile.mkdtemp(prefix="route_rules_")
        self.addCleanup(shutil.rmtree, work, True)
        gds = os.path.join(work, "top.gds")
        ly.write(gds)
        for run in (signoff.klayout_drc, signoff.magic_drc):
            d = os.path.join(work, run.__name__)
            os.makedirs(d)
            found = run(gds, "TOP", d, pdk=self.PDK)
            self.assertEqual({rule: n for rule, n in found.items() if rule not in CHIP_RULES}, {})


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestClutterSky130(_Clutter, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestClutterGf180(_Clutter, unittest.TestCase):
    PDK = "gf180mcuD"


class _Ota(test_drag_ota._Edits):
    """The OTA with wide supplies, 4 cuts a via, and a spacing of its own for the output: routed, checked, every run and
    corner of it dragged (the inherited test), its devices moved."""

    @classmethod
    def setUpClass(cls):
        test_refit._Refit.setUpClass.__func__(cls)
        cls.ly, cls.top, cls.sc = cls.routed

    @classmethod
    def build(cls):
        import klayout.db as db
        from klayout_tools.route import maze
        from klayout_tools.route.rules import Rule
        from klayout_tools.schematic import importer
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("ota5t")
        _, sc = importer.import_file(ly, top, cls.netlist, cls.PDK)
        for name, inst in importer.instances_by_name(top).items():
            to = db.DPoint(*test_refit.PLACES[name[-1]]) - inst.dbbox().center()
            inst.transform(db.DTrans(round(to.x / 0.005) * 0.005, round(to.y / 0.005) * 0.005))
        cls.rules = {"VDD": Rule(2.0, None, 4), "VSS": Rule(2.0, None, 4), "VOUT": Rule(None, 0.5)}
        cls.done, failed = maze.route_opens(ly, top, sc, cls.T, rules=cls.rules)
        assert not failed, failed
        router = maze.Router(ly, top, cls.T)
        maze.fix_min_area(router)
        maze.label_ports(router, maze.net_terminals(ly, top, sc, cls.T), sc["ports"])
        return ly, top, sc

    def test_routed(self):
        from klayout_tools.schematic import check
        from klayout_tools.verify import signoff
        self.assertEqual([r.violations for r in self.done if r.violations], [])
        wide = [r for r in self.done if r.net in ("VDD", "VSS")]
        self.assertLess(sum(r.narrow for r in wide), 0.3 * sum(r.length for r in wide))
        result = check.check(self.ly, self.top, self.sc, self.T)
        self.assertTrue(result.clean, result.summary())
        work = tempfile.mkdtemp(prefix="route_rules_")
        self.addCleanup(shutil.rmtree, work, True)
        gds = os.path.join(work, "ota5t.gds")
        self.ly.write(gds)
        for run in (signoff.klayout_drc, signoff.magic_drc):
            d = os.path.join(work, run.__name__)
            os.makedirs(d)
            self.assertEqual(run(gds, "ota5t", d, pdk=self.PDK), {})

    def test_changed_devices(self):
        """Devices drawn again in another size get their wires back by the rules."""
        import copy

        import klayout.db as db
        from klayout_tools.route import refit
        from klayout_tools.schematic import check, importer
        for number, params in ((3, {"w": 3.0}), (5, {"nf": 4})):
            with self.subTest(number=number):
                ly, sc = db.Layout(), copy.deepcopy(self.sc)
                ly.assign(self.ly)
                top = ly.cell(self.top.name)
                name = next(n for n in importer.instances_by_name(top) if n.endswith(str(number)))
                importer.instances_by_name(top)[name].change_pcell_parameters(params)
                sc["instances"][name]["params"].update(params)
                self.assertFalse(check.check(ly, top, sc, self.T).clean)
                rep = refit.refit_changed(ly, top, sc, self.T, rules=self.rules)
                self.assertEqual((rep.failed, rep.manual), ([], []))
                self.assertEqual([r.violations for r in rep.routes if r.violations], [])
                wide = [r for r in rep.routes if r.net in ("VDD", "VSS")]
                self.assertIn(2.0, {r.width for r in wide})
                self.assertLess(sum(r.narrow for r in wide), 1.0)           # a via on a pin may be thin, not a wire
                result = check.check(ly, top, sc, self.T)
                self.assertTrue(result.clean, result.summary())

    def test_move_routed(self):
        """Devices on wide supplies move with their wires (one at most has no room there)."""
        import klayout.db as db
        from klayout_tools.route import maze, move
        from klayout_tools.schematic import check, importer
        moved, refused = 0, []
        for name in sorted(importer.instances_by_name(self.top)):
            for delta in (db.Vector(500, 0), db.Vector(0, 1000)):
                ly = db.Layout()
                ly.assign(self.ly)
                top = ly.cell(self.top.name)
                try:
                    plan = move.plan_move(ly, top, self.sc, self.T, name, delta)
                except (maze.NoRoute, ValueError) as e:
                    refused.append((name, str(delta), str(e)))
                    continue
                plan.insert(ly, top, self.T, importer.instances_by_name(top)[name])
                result = check.check(ly, top, self.sc, self.T)
                self.assertTrue(result.clean, (name, str(delta), result.summary()))
                moved += 1
        self.assertLessEqual(len(refused), 1, refused)
        self.assertGreaterEqual(moved, 9)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestOtaSky130(_Ota, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestOtaGf180(_Ota, unittest.TestCase):
    PDK = "gf180mcuD"


if __name__ == "__main__":
    unittest.main()
