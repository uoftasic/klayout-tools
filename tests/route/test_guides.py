"""What a dragged device snaps to (route.guides, RTE-19): the smallest spacing to what stays, checked shape by shape and
with the PDKs' decks, and lines with its neighbours.

    python3 -m unittest tests.route.test_guides
"""

import os
import random
import unittest

import klayout.db as db

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import props
from klayout_tools.route.guides import ALIGN, SPACE, Guides
from klayout_tools.schematic.importer import PREFIX, instances_by_name
from klayout_tools.verify import engine
from tests.power._util import REPO

PX = 10.0       # a pixel, dbu
SLOT = 60.0     # um from one pair of devices to the next, where the deck checks many at once
MOS = {"sky130A": ("sky130_fd_pr__nfet", "sky130_fd_pr__pfet"), "gf180mcuD": ("nfet", "pfet")}
# n- and p-active and what marks a thick-oxide device
ACTIVE = {"sky130A": (("diff", "nsdm"), ("tap", "psdm"), ("hvi",)),
          "gf180mcuD": (("comp", "nplus"), ("comp", "pplus"), ("dualgate",))}


def _design(name, pdk):
    ly = db.Layout()
    ly.read(os.path.join(REPO, "designs", name, pdk, name + ".gds"))
    return ly, ly.top_cell()


class Bench:
    """A layout with devices drawn as boxes or copied from a design, linked by name."""

    def __init__(self, pdk):
        self.pdk, self.table = pdk, pdk_rules.get(pdk)
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("top")

    def layer(self, name):
        return self.ly.layer(*self.table.layer(name))

    def device(self, name, shapes, x=0.0, y=0.0):
        """``shapes``: a db.Cell of another layout, or [(layer, x0, y0, x1, y1)]; its centre put at x, y (um)."""
        cell = self.ly.create_cell("dev_" + name)
        if isinstance(shapes, db.Cell):
            cell.copy_tree(shapes)
        else:
            for layer, *box in shapes:
                cell.shapes(self.layer(layer)).insert(db.DBox(*box))
        grid = round(self.table.grid / self.ly.dbu)
        at = db.DPoint(x, y).to_itype(self.ly.dbu) - cell.bbox().center()
        inst = self.top.insert(db.CellInstArray(cell.cell_index(),
                                                db.Trans(*(round(v / grid) * grid for v in (at.x, at.y)))))
        inst.set_property(props.SDL_INSTANCE, PREFIX + name)
        return inst

    def guides(self, *names, window=None):
        have = instances_by_name(self.top)
        movers = [have[n] for n in names]
        return Guides(self.ly, self.top, self.table, movers, movers[0], window or self.top.bbox().enlarged(5000))

    def errors(self, rules=("",)):
        """{slot: the deck's rules broken there, of those that start with one of ``rules``}."""
        out = {}
        for rule, shape in engine.check_area(self.ly, self.top, self.top.dbbox().enlarged(1, 1), self.pdk)[1]:
            if rule.startswith(tuple(rules)):
                out.setdefault(round(shape.bbox().center().x / SLOT), set()).add(rule)
        return out


def _legal(guides, at):
    """Whether the moving shapes keep every distance at the offset ``at``, from the shapes themselves."""
    shift = db.Trans(at)
    for name, space, may_touch, a, b in guides._rules():
        d = round(space / guides.dbu)
        a = a.transformed(shift)
        if may_touch:
            alone = a.space_check(d).count() + b.space_check(d).count()
            joined = (a + b).merged()
            if joined.space_check(d).count() > alone and a.separation_check(b, d).count():
                return False
        elif not (a & b).is_empty() or a.separation_check(b, d).count() or a.interacting(b).count():
            return False
    box = guides.box.moved(at)
    return all((box & i.bbox()).area() == 0 for i in guides.others if (i.bbox() & guides.box).area() == 0)


class TestSpacing(unittest.TestCase):
    def test_same_as_the_shapes(self):
        """Where the devices of the reference designs may go, by the intervals and by the shapes."""
        for design, pdk, names in (("ota5t", "sky130A", ("XM1", "XM4")), ("ota5t", "gf180mcuD", ("M1", "M4")),
                                   ("ota_miller", "sky130A", ("xoutput", "XCC"))):
            ly, top = _design(design, pdk)
            for name in names:
                inst = instances_by_name(top)[name]
                guides = Guides(ly, top, pdk_rules.get(pdk), [inst], inst, top.bbox())
                rng, seen = random.Random(name), []
                reach = [max(3000, v // 2) for v in (top.bbox().width(), top.bbox().height())]
                for _ in range(120):
                    at = db.Vector(*(rng.randint(-r, r) for r in reach))
                    free = guides._free(at.x, *guides._forbidden(0, at.y)[:2])
                    self.assertEqual(free, guides._free(at.y, *guides._forbidden(1, at.x)[:2]))
                    seen.append(free)
                    self.assertEqual(free, _legal(guides, at), (design, pdk, name, str(at)))
                self.assertGreater(min(seen.count(True), seen.count(False)), 5, (design, pdk, name))

    def test_deck(self):
        """Devices brought up to each other from every side stop where the deck finds nothing new, and one grid step on
        it does."""
        for pdk, (nmos, pmos) in MOS.items():
            source, _ = _design("ota5t", pdk)
            cell = {k: next(c for c in source.each_cell() if c.name.startswith(k)) for k in (nmos, pmos)}
            bench = Bench(pdk)
            pairs = [(nmos, nmos, (1, 0)), (nmos, nmos, (0, -1)), (nmos, pmos, (-1, 0)), (pmos, pmos, (0, 1)),
                     (pmos, pmos, (1, 1))]
            for k, (a, b, side) in enumerate(pairs):
                a, b = cell[a], cell[b]
                x, y = (a.dbbox().width() + b.dbbox().width()) / 2, (a.dbbox().height() + b.dbbox().height()) / 2
                bench.device("A%d" % k, a, k * SLOT, 0)
                bench.device("B%d" % k, b, k * SLOT + side[0] * (x + 10),
                             side[1] * (y - 0.1 if all(side) else y + 10))
            texts, alone = self.bring_up(bench, [side for _, _, side in pairs])
            # sky130A.lydrc has no rule for a p-tap beside an n-well (difftap.11): Magic finds it
            seen = [k for k, text in enumerate(texts) if "p-active" not in text and not text.startswith("edge")]
            self.assertGreaterEqual(len(seen), 4, texts)
            self.step_on(bench, [side for _, _, side in pairs], seen, texts, alone)

    def bring_up(self, bench, sides, rules=("",)):
        """Move each B towards its A until a spacing holds it; the deck finds what it found before. What held them, and
        what the deck finds."""
        alone, texts = bench.errors(rules), []
        for k, side in enumerate(sides):
            at = round(k * SLOT * 1000)
            guides = bench.guides("B%d" % k, window=db.Box(at - 28000, -28000, at + 28000, 28000))
            axis = 0 if side[0] else 1
            for way in range(0, 20000, guides.step):
                raw = [0, 0]
                raw[axis] = -side[axis] * way
                to, holds = guides.snap(db.Vector(*raw), PX)
                holds = [h for h in holds if h.kind == SPACE and h.axis == axis]
                if holds:
                    break
            self.assertTrue(holds, (bench.pdk, k, "nothing stopped it"))
            self.assertIn("A%d" % k, holds[0].text)
            texts.append(holds[0].text)
            instances_by_name(bench.top)["B%d" % k].transform(db.Trans(to))
        self.assertEqual(bench.errors(rules), alone, (bench.pdk, texts))
        return texts, alone

    def step_on(self, bench, sides, seen, texts, before, rules=("",)):
        g = round(bench.table.grid / bench.ly.dbu)
        for k, side in enumerate(sides):
            on = db.Vector(-side[0] * g, 0) if side[0] else db.Vector(0, -side[1] * g)
            instances_by_name(bench.top)["B%d" % k].transform(db.Trans(on))
        after = bench.errors(rules)
        for k in seen:
            self.assertGreater(after.get(k, set()), before.get(k, set()), (bench.pdk, texts[k]))

    def test_active_to_a_well(self):
        """The distance of n- and p-active to an n-well, thin and thick oxide."""
        for pdk, (n, p, mark) in ACTIVE.items():
            bench, spaces = Bench(pdk), []
            for k, (layers, key) in enumerate(((n, "ndiff_nwell_s"), (p, "ptap_nwell_s"), (n, "ndiff_nwell_s_mv"),
                                               (p, "ptap_nwell_s_mv"))):
                if key not in bench.table.rules:
                    continue
                thick = mark if key.endswith("_mv") else ()
                bench.device("A%d" % k, [(m, 0, 0, 3, 3) for m in ("nwell",) + thick], k * SLOT, 0)
                # half under the thick-oxide mark, so that the distance from mark to mark is not what stops it
                bench.device("B%d" % k, [(m, 0, 0, 1, 1) for m in layers] + [(m, 0.5, 0, 1, 1) for m in thick],
                             k * SLOT + 8, 0.7)
                spaces.append(bench.table.um(key))
            self.assertGreaterEqual(len(spaces), 3)
            sides, rules = [(1, 0)] * len(spaces), ("DF.16", "DF.17", "difftap")      # the implants are too small
            texts, alone = self.bring_up(bench, sides, rules)
            if pdk == "gf180mcuD":          # in sky130A.lydrc neither is checked
                self.step_on(bench, sides, range(4), texts, alone, rules)
            for text, space, kind in zip(texts, spaces, "npnp"):
                self.assertRegex(text, r"%s-active to n-well %.2f \(A\d\)" % (kind, space))

    def test_thick_oxide_wells(self):
        """gf180mcuD: two n-wells under dualgate keep NW.2b_MV's 1.70 um, not the 1.40 um of thin oxide."""
        bench = Bench("gf180mcuD")
        shapes = [("nwell", -2, -2, 2, 2), ("dualgate", -2.18, -2.18, 2.18, 2.18)]
        bench.device("A0", shapes, 0, 0)
        bench.device("B0", shapes, 10, 0)
        texts, alone = self.bring_up(bench, [(1, 0)], ("NW.2b",))
        self.assertEqual(texts, ["nwell space 1.70 to A0"])
        self.step_on(bench, [(1, 0)], [0], texts, alone, ("NW.2b",))

    def test_own_wires(self):
        """A wire of the device's own net does not hold it, one of another net does."""
        for pdk in MOS:
            bench = Bench(pdk)
            metal = pdk_rules.ROUTING_LAYERS[pdk][-1]
            space = bench.table.width_space(metal)[1]
            bench.device("A", [(metal, 0, 0, 1, 1)])
            bench.top.shapes(bench.layer(metal)).insert(db.DBox(0.5, -0.2, 4, 0.2))
            bench.top.shapes(bench.layer(metal)).insert(db.DBox(-0.5, 3, 0.5, 5))
            guides = bench.guides("A")
            at, holds = guides.snap(db.Vector(0, 2500 - round(1000 * space) + 3 * guides.step), PX)
            self.assertEqual((at.y, [h.kind for h in holds]), (2500 - round(1000 * space), [SPACE]))
            self.assertEqual(holds[0].text, "%s space %.2f to the wiring" % (metal, space))
            self.assertEqual(guides.snap(db.Vector(2000, 0), PX)[1], [])

    def test_standard_cells(self):
        """The rails of standard cells in a row touch: that is not in the way."""
        ly, top = _design("twophase", "sky130A")
        for name, inst in instances_by_name(top).items():
            guides = Guides(ly, top, pdk_rules.get("sky130A"), [inst], inst, top.bbox())
            self.assertTrue(guides._free(0, *guides._forbidden(0, 0)[:2]), name)


class TestFeel(unittest.TestCase):
    """Two squares of metal, 1 um wide, one of them dragged."""

    def setUp(self):
        self.bench = Bench("sky130A")
        self.bench.device("A", [("met3", 0, 0, 1, 1)])
        self.bench.device("B", [("met3", 0, 0, 1, 1)], 6, 5)
        self.guides = self.bench.guides("B")
        self.space = 300                              # met3 on met3
        self.held = ()

    def at(self, x, y, held=()):
        """B's centre put at x, y (dbu) from A's: where it goes, and what holds it on x and on y."""
        at, self.held = self.guides.snap(db.Vector(x - 6000, y - 5000), PX, held)
        kinds = {h.axis: h.kind for h in self.held}
        return at.x + 6000, at.y + 5000, kinds.get(0), kinds.get(1)

    def test_pull_and_hold(self):
        border = 1000 + self.space
        self.assertEqual(self.at(border + 85, 400), (border + 85, 400, None, None))         # 8.5 pixels away
        self.assertEqual(self.at(border + 75, 400), (border, 400, SPACE, None))
        self.assertEqual(self.at(border + 115, 400, self.held), (border, 400, SPACE, None))     # held to 12
        self.assertEqual(self.at(border + 125, 400, self.held), (border + 125, 400, None, None))
        self.assertEqual(self.at(border - 75, 400), (border, 400, SPACE, None))             # out of the wall
        self.assertEqual(self.at(border - 125, 400), (border - 125, 400, None, None))
        self.assertEqual(self.held, [])

    def test_no_further_than_half_the_spacing(self):
        """Zoomed out, a few pixels are micrometres."""
        at, holds = self.guides.snap(db.Vector(1300 + 140 - 6000, 400 - 5000), 100.0)
        self.assertEqual((at.x + 6000, holds[0].kind), (1300, SPACE))
        at, holds = self.guides.snap(db.Vector(1300 + 160 - 6000, 400 - 5000), 100.0)
        self.assertEqual(([h for h in holds if h.kind == SPACE and h.axis == 0], at.x + 6000), ([], 1460))

    def test_in_line(self):
        self.assertEqual(self.at(3000, 60), (3000, 0, None, ALIGN))
        hold = self.held[0]
        self.assertEqual(hold.text, "bottom edges in line with A")
        self.assertEqual((str(hold.line), str(hold.label)), ("(-0.5,-0.5;3.5,-0.5)", "3.5,-0.5"))
        self.assertEqual(self.at(3000, 1040), (3000, 1040, None, None))       # its bottom edge and A's top: not a line
        self.assertEqual(self.at(70, 4000), (0, 4000, ALIGN, None))

    def test_spacing_first(self):
        """Both axes at once: the spacing on x, in line on y. A line inside the spacing is no place to be."""
        self.assertEqual(self.at(1330, 40), (1300, 0, SPACE, ALIGN))
        self.assertEqual(self.at(20, 1330), (0, 1300, ALIGN, SPACE))
        self.assertEqual(self.at(20, 700)[2:], (None, None))

    def test_nearer_target(self):
        """Another target takes over when it is 4 pixels nearer than the one that holds."""
        self.bench.device("C", [("met3", 0, 0, 1, 1)], 0.1, 9)
        self.guides = self.bench.guides("B")
        self.assertEqual(self.at(10, 4500), (0, 4500, ALIGN, None))
        self.assertEqual(self.at(65, 4500, self.held), (0, 4500, ALIGN, None))              # 6.5 and 3.5
        self.assertEqual(self.at(75, 4500, self.held), (100, 4500, ALIGN, None))            # 7.5 and 2.5
        self.assertEqual(self.at(45, 4500, self.held), (100, 4500, ALIGN, None))

    def test_only_what_is_on_the_screen(self):
        self.guides = self.bench.guides("B", window=db.Box(2000, 2000, 9000, 9000))
        self.assertEqual(self.at(1330, 40), (1330, 40, None, None))

    def test_zoomed_out(self):
        """The whole chip on the screen: no layer spacings, but still no device onto another, and lines."""
        inst = instances_by_name(self.bench.top)["B"]
        self.guides = Guides(self.bench.ly, self.bench.top, self.bench.table, [inst], inst,
                             self.bench.top.bbox().enlarged(5000), fine=False)
        self.assertEqual(self.at(1330, 400), (1330, 400, None, None))
        self.assertEqual(self.at(1040, 40), (1000, 0, SPACE, ALIGN))
        self.assertEqual(self.held[0].text, "edge to edge with A")

    def test_touching_wells(self):
        """Wells may also touch: a second place to stop, with drawn shapes as with a device."""
        bench = Bench("sky130A")
        bench.device("A", [("nwell", 0, 0, 3, 3)])
        bench.top.shapes(bench.layer("nwell")).insert(db.DBox(-10, -1.5, -6, 1.5))
        guides = bench.guides("A")
        texts = [guides.snap(db.Vector(x, 200), PX)[1][0].text for x in (-4470, -3250)]
        self.assertEqual(texts, ["nwell edge to edge with drawn shapes", "nwell space 1.27 to drawn shapes"])

    def test_group(self):
        """A group stops with whichever of its devices comes first."""
        self.bench.device("C", [("met3", 0, 0, 1, 1)], 4, 5)
        at, holds = self.bench.guides("B", "C").snap(db.Vector(-2650, -4600), PX)
        self.assertEqual((at.x, holds[0].text), (-2700, "met3 space 0.30 to A"))

    def test_outline(self):
        shapes = self.guides.outline(PX)
        self.assertEqual([str(p) for p in shapes], ["(5.5,4.5;5.5,5.5;6.5,5.5;6.5,4.5)"])
        self.assertEqual(self.guides.outline(400.0), [])          # smaller than a few pixels


if __name__ == "__main__":
    unittest.main()
