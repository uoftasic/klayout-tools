"""Transistors wired with source and drain the other way round (roadmap SCH-12, ``schematic.source_drain``).

* Both LVS engines accept them, for every plain MOS model of both PDKs, with one to three fingers and with one of two
  copies swapped; the check accepts the same layouts, and neither engine a wrong gate.
* What a device has on one strip tells its other net, through devices that meet only at sources and drains too.
* A short stays a short: source to drain, both strips on one net, drain to gate, a metal bridge elsewhere.
* Matched devices, abutted ones and those with a drain of another kind keep the schematic's orientation.
* The flight lines, Route all, Move Routed, Abut and Reconnect changed devices follow the wiring.

    python3 -m unittest tests.schematic.test_source_drain      (about two minutes)
"""

import json
import os
import random
import shutil
import tempfile
import unittest

from tests.schematic.test_devices import HAVE_GF, HAVE_MAGIC, HAVE_NETGEN

# lengths (um) the models can have, where 0.5 is not one of them
LENGTH = {"nfet_05v0_nvt": 0.9, "nfet_05v0": 0.6, "nfet_06v0": 0.7, "pfet_06v0": 0.55, "nfet_06v0_nvt": 1.8}
N, P = "sky130_fd_pr__nfet_01v8", "sky130_fd_pr__pfet_01v8"
NAND = """.subckt t A B Y VDD VSS
XM1 Y A X VSS {n} L=0.15 W=1 nf=1
XM2 X B VSS VSS {n} L=0.15 W=1 nf=1
XM3 Y A VDD VDD {p} L=0.15 W=2 nf=1
XM4 Y B VDD VDD {p} L=0.15 W=2 nf=2
.ends
""".format(n=N, p=P)
MIRROR = """.subckt t G Y VSS
XM1 G G VSS VSS {n} L=0.5 W=4 nf=2
XM2 Y G VSS VSS {n} L=0.5 W=4 nf=2
.ends
""".format(n=N)
STACK = """.subckt t Y G VSS
XM1 X G VSS SUB {n} L=0.5 W=1 nf=1
XM2 Y G X SUB {n} L=0.5 W=1 nf=1
.ends
""".format(n=N)


class TestDecision(unittest.TestCase):
    """``source_drain``'s rules on made-up wiring: {cluster: nets}, no layout."""

    def solve(self, fixed, on, nets):
        from klayout_tools.schematic import source_drain as sd
        return sd._decide(fixed, on, nets)

    def test_through_shared_nodes(self):
        nets = {"M1": ("A", "X"), "M2": ("X", "Y"), "M3": ("Y", "B")}
        # M1 and M3 the other way round: only A and B are known, X and Y are on sources and drains alone
        on = {"M1": ({"x"}, {"a"}), "M2": ({"x"}, {"y"}), "M3": ({"b"}, {"y"})}
        self.assertEqual(self.solve({"a": {"A"}}, on, nets), {"M1", "M3"})
        self.assertEqual(self.solve({"b": {"B"}}, on, nets), {"M1", "M3"})
        self.assertEqual(self.solve({}, on, nets), set())                # nothing known: as the schematic has it

    def test_wired_completely(self):
        """Random circuits, wired as LVS would accept them, every part of them on a net that is known: no short is
        left, whichever devices were turned."""
        from klayout_tools.schematic import source_drain as sd
        for seed in range(500):
            r = random.Random(seed)
            names = ["N%d" % i for i in range(r.randint(3, 8))]
            nets = {"M%d" % i: tuple(r.sample(names, 2)) for i in range(r.randint(1, 9))}
            turned = {m for m in nets if r.random() < 0.4}
            on = {m: tuple({net} for net in (ds[::-1] if m in turned else ds)) for m, ds in nets.items()}
            fixed, seen = {}, set()
            for start in names:                                          # one known net in each connected part
                if start in seen:
                    continue
                part, todo = {start}, [start]
                while todo:
                    net = todo.pop()
                    for ds in nets.values():
                        for other in set(ds) - part if net in ds else ():
                            part.add(other)
                            todo.append(other)
                seen |= part
                net = r.choice(sorted(part))
                fixed[net] = {net}
            self.assertEqual(sd._decide(fixed, on, nets), turned, seed)


class _Case:
    PDK = "sky130A"

    def setUp(self):
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk
        kmp.register(self.PDK)
        self.T = pdk.get(self.PDK)
        self.work = tempfile.mkdtemp(prefix="kt_source_drain_")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)

    def build(self, text, columns=2, pitch=(14, 14), params=None):
        """(layout, cell, link) of the netlist ``text``, its devices in a grid."""
        import klayout.db as db

        from klayout_tools.schematic import importer
        self.spice = os.path.join(self.work, "t.spice")
        with open(self.spice, "w") as f:
            f.write(text)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("t")
        _, sc = importer.import_file(ly, top, self.spice, self.PDK, subckt="t")
        for k, (_, inst) in enumerate(sorted(importer.instances_by_name(top).items())):
            if params:
                inst.change_pcell_parameters(params)
            b = inst.dbbox()
            inst.transform(db.DTrans(pitch[0] * (k % columns) - b.left, pitch[1] * (k // columns) - b.bottom))
        return ly, top, sc

    def check(self, ly, top, sc, **kw):
        from klayout_tools.schematic import check
        return check.check(ly, top, sc, self.T, **kw)

    def swapped(self, ly, top, sc):
        return [n for n, _ in self.check(ly, top, sc).swapped]

    def route(self, ly, top, sc, swapped=None, label=True, **kw):
        """Route all (``swapped``: the devices to wire the other way round), and the ports labelled."""
        from klayout_tools import route
        _, failed = route.route_opens(ly, top, sc, self.T, swapped=swapped, **kw)
        self.assertEqual(failed, [])
        if label:
            router = route.Router(ly, top, self.T)
            terms = route.net_terminals(ly, top, sc, self.T, swapped=swapped)
            route.label_ports(router, terms, sc["ports"])

    def box(self, ly, top, layer, *box):
        import klayout.db as db
        top.shapes(ly.layer(*self.T.layer(layer))).insert(db.DBox(*box))

    def lvs(self, ly, spice, name):
        """[KLayout's verdict, netgen's] on ``ly`` against ``spice``."""
        from klayout_tools.verify import signoff
        gds, work = os.path.join(self.work, name + ".gds"), os.path.join(self.work, name)
        ly.write(gds)
        out = [signoff.klayout_lvs(gds, "t", spice, os.path.join(work, "kl"), self.PDK)[0]]
        if HAVE_NETGEN:
            os.makedirs(os.path.join(work, "ng"), exist_ok=True)
            out.append(signoff.netgen_compare(gds, "t", spice, os.path.join(work, "ng"), self.PDK)[0])
        return out


class _Lvs(_Case):
    def test_every_model(self):
        """One pair in series per model, the first swapped, with 1, 2 or 3 fingers; and one with two copies, one of
        them swapped."""
        from klayout_tools.schematic import devmap, source_drain
        table = devmap.DeviceMap.load(self.PDK).entries
        models = sorted(m for m, e in table.items() if source_drain.symmetric(
            {"kind": e["kind"], "cell": e["cell"], "terminals": {"D": "a", "S": "b"}}, self.T))
        self.assertGreaterEqual(len(models), 7)
        x, u = ("X", "") if self.PDK == "sky130A" else ("", "u")
        lines, ports = [], ["BB", "BP"]
        for k, model in enumerate(models + models[:1]):
            nf, length = k % 3 + 1, LENGTH.get(model.split("__")[-1], 0.5)
            size = "L=%g%s W=%d%s nf=%d" % (length, u, 2 * nf, u, nf)
            body, copies = "BP" if "pfet" in model else "BB", " m=2" if k == len(models) else ""
            for name, nodes in (("MA", "A{k} G{k} N{k}"), ("MB", "N{k} H{k} C{k}")):
                lines.append("%s%s%d %s %s %s %s%s" % (x, name, k, nodes.format(k=k), body, model, size, copies))
            ports += [p + str(k) for p in "AGHC"]
        text = ".subckt t %s\n%s\n.ends\n" % (" ".join(ports), "\n".join(lines))
        ly, top, sc = self.build(text, columns=6, pitch=(12, 16))
        turned = {n for n in sc["instances"] if n.startswith(x + "MA") and not n.endswith("#2")}
        self.assertEqual(len(turned), len(models) + 1)
        self.route(ly, top, sc, turned)
        res = self.check(ly, top, sc)
        self.assertTrue(res.clean, res.summary())
        self.assertEqual({n for n, _ in res.swapped}, turned)
        self.assertFalse(self.check(ly, top, sc, swapped=()).clean)      # they really are the other way round
        self.assertEqual(set(self.lvs(ly, self.spice, "swapped")), {True})
        wrong = os.path.join(self.work, "wrong.spice")
        with open(wrong, "w") as f:
            f.write(text.replace("A0 G0 N0", "A0 H0 N0"))
        self.assertEqual(set(self.lvs(ly, wrong, "wrong")), {False})


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestLvsSky130(_Lvs, unittest.TestCase):
    PDK = "sky130A"


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestLvsGf180(_Lvs, unittest.TestCase):
    PDK = "gf180mcuD"


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestCheck(_Case, unittest.TestCase):
    def strips(self, ly, top, sc, name):
        """[(terminal, Terminal)] of the S/D strips of ``name``, left to right, as the check names them."""
        from klayout_tools.schematic import terminals
        found = [t for t in terminals.terminals(ly, top, sc, self.T) if t.instance == name and t.layer == "sd"]
        return sorted(found, key=lambda t: t.at.x)

    def test_nand(self):
        """XM1 and XM2 meet at X, which only their sources and drains are on; XM3 and XM4 share Y with XM1."""
        for turned in ({"XM1"}, {"XM2"}, {"XM1", "XM2"}, {"XM3", "XM4"}, {"XM1", "XM2", "XM3", "XM4"}):
            with self.subTest(sorted(turned)):
                ly, top, sc = self.build(NAND)
                link = json.dumps(sc, sort_keys=True)
                self.route(ly, top, sc, turned)
                res = self.check(ly, top, sc)
                self.assertTrue(res.clean, res.summary())
                self.assertEqual({n for n, _ in res.swapped}, turned)
                self.assertIn("swapped, which LVS accepts", res.summary())
                self.assertEqual(json.dumps(sc, sort_keys=True), link)   # nothing stored: not in the link,
                self.assertFalse([i for i in top.each_inst() if i.property(10) is not None])    # nor on a device
                for layer in ("li", "mcon", "met1", "via", "met2", "via2", "met3"):
                    li = ly.find_layer(*self.T.layer(layer))
                    if li is not None:
                        top.shapes(li).clear()
                self.assertEqual(self.swapped(ly, top, sc), [])
                self.assertEqual(self.strips(ly, top, sc, "XM1")[0].name, "D")

    def test_flight_lines_follow_the_first_wire(self):
        """One strip wired by hand: the rest of the device's flight lines go to the other strip, and Route all
        finishes it that way."""
        ly, top, sc = self.build(NAND)
        drain, source = self.strips(ly, top, sc, "XM2")
        self.assertEqual((drain.name, source.name), ("D", "S"))
        self.route(ly, top, sc, {"XM2"}, label=False, nets=["VSS"])      # to the bodies, whose net is known
        self.assertEqual([t.name for t in self.strips(ly, top, sc, "XM2")], ["S", "D"])
        res = self.check(ly, top, sc)
        self.assertEqual((res.shorts, "VSS" in res.opens), ([], False))
        ends = [t.at.x for pair in res.pairs["X"] for t in pair if t.instance == "XM2"]
        self.assertEqual(ends, [source.at.x])                            # X now goes to the strip on the right
        self.route(ly, top, sc)
        self.assertTrue(self.check(ly, top, sc).clean)
        self.assertEqual(self.swapped(ly, top, sc), ["XM2"])

    def test_a_short_stays_a_short(self):
        ly, top, sc = self.build(NAND)
        self.route(ly, top, sc, {"XM1"})
        left, right = self.strips(ly, top, sc, "XM1")
        y = left.box.top - 0.2
        shape = top.shapes(ly.layer(*self.T.layer("li")))
        # source to drain, across the gate, on a device wired either way round
        self.box(ly, top, "li", left.at.x, y - 0.1, right.at.x, y + 0.1)
        self.assertEqual(self.check(ly, top, sc).shorts, [["X", "Y"]])
        shape.clear()
        # both strips on one net, the other net's wire gone: XM3's drain strip tied to VDD like its source
        ly, top, sc = self.build(NAND)
        self.route(ly, top, sc, nets=["VDD"])
        left, right = self.strips(ly, top, sc, "XM3")
        self.box(ly, top, "li", left.at.x, y - 0.1 + left.box.top - y, right.at.x, left.box.top)
        res = self.check(ly, top, sc)
        self.assertEqual((res.shorts, res.swapped), ([["VDD", "Y"]], []))

    def test_a_short_elsewhere_keeps_the_swap(self):
        """A bridge between Y and VSS far from XM1, which is swapped: that short alone, not XM1's nets too."""
        ly, top, sc = self.build(NAND)
        self.route(ly, top, sc, {"XM1"})
        y, vss = self.strips(ly, top, sc, "XM3")[0], self.strips(ly, top, sc, "XM2")[1]
        self.assertEqual((y.name, vss.name), ("D", "S"))
        for p in (y.at, vss.at):                                         # up to met4, which no route uses, and across
            for cut, half in (("mcon", 0.085), ("via", 0.075), ("via2", 0.1), ("via3", 0.1)):
                self.box(ly, top, cut, p.x - half, p.y - half, p.x + half, p.y + half)
            for metal in ("met1", "met2", "met3"):
                self.box(ly, top, metal, p.x - 0.1, p.y - 0.1, p.x + 0.1, p.y + 0.1)
        low, high = sorted((y.at.x, vss.at.x))
        self.box(ly, top, "met4", low - 0.2, vss.at.y - 0.2, high + 0.2, vss.at.y + 0.2)
        self.box(ly, top, "met4", y.at.x - 0.2, vss.at.y - 0.2, y.at.x + 0.2, y.at.y + 0.2)
        res = self.check(ly, top, sc)
        self.assertEqual(res.shorts, [["VSS", "Y"]])
        self.assertEqual([n for n, _ in res.swapped], ["XM1"])

    def test_left_out(self):
        """A mirror, found without a constraint file or named in one; a file that names no match lets it go; and a
        model whose drain is of another kind."""
        ly, top, sc = self.build(MIRROR)
        self.route(ly, top, sc, {"XM2"})
        self.assertEqual((self.swapped(ly, top, sc), self.check(ly, top, sc).shorts), ([], [["VSS", "Y"]] * 2))
        file = os.path.join(self.work, "t.constraints.yaml")
        for text, want in (("version: 1\n", ["XM2"]),
                           ("version: 1\nmatch:\n  - {name: m, devices: [xm1, xm2]}\n", []),
                           ("version: 1\nsymmetry:\n  - {name: s, axis: vertical, pairs: [[XM1, XM2]]}\n", []),
                           ("version: 1\nmatch: [\n", [])):              # not readable: as without one
            with open(file, "w") as f:
                f.write(text)
            with self.subTest(text):
                self.assertEqual(self.swapped(ly, top, sc), want)
        with open(file, "w") as f:
            f.write("version: 1\n")
        sc["instances"]["XM2"]["cell"] = "nfet_g5v0d16v0"
        self.assertEqual(self.swapped(ly, top, sc), [])

    def test_equal_inverters_are_no_pair(self):
        """Two inverters' n-channel devices have equal sizes and one source net, but that net is a supply."""
        from klayout_tools.schematic import source_drain
        gate = "XM{0}1 Y{0} A{0} VSS VSS %s L=0.15 W=1 nf=1\nXM{0}2 Y{0} A{0} VDD VDD %s L=0.15 W=2 nf=1\n" % (N, P)
        ly, top, sc = self.build(".subckt t A1 A2 Y1 Y2 VDD VSS\n%s%s.ends\n" % (gate.format(1), gate.format(2)))
        self.assertEqual(source_drain.matched(sc), set())
        self.route(ly, top, sc, {"XM11", "XM22"})
        self.assertEqual(self.swapped(ly, top, sc), ["XM11", "XM22"])
        tail = MIRROR.replace("t G Y VSS", "t G Y A B VSS VB").replace("G G VSS", "Y A TAIL").replace(
            "Y G VSS", "G B TAIL").replace(".ends", "XM3 TAIL VB VSS VSS %s L=1 W=4 nf=2\n.ends" % N)
        _, _, sc = self.build(tail)
        self.assertEqual(source_drain.matched(sc), {"XM1", "XM2"})       # a pair on a tail is one

    def test_abutment_takes_over(self):
        """Abut on a device that is wired the other way round: its strips keep their nets, now by the abutment."""
        from klayout_tools.core import props
        from klayout_tools.schematic import abut, importer
        ly, top, sc = self.build(STACK, params={"guard": 0})
        self.route(ly, top, sc, {"XM1"}, label=False, nets=["VSS", "G", "Y"])
        self.assertEqual(self.swapped(ly, top, sc), [])                  # VSS is on XM1 alone: nothing says so yet
        from klayout_tools import route
        route.label_ports(route.Router(ly, top, self.T), route.net_terminals(ly, top, sc, self.T, swapped={"XM1"}),
                          sc["ports"])
        self.assertEqual(self.swapped(ly, top, sc), ["XM1"])
        rep = abut.abut(ly, top, sc, self.T, "XM1", "XM2")
        self.assertEqual((rep["net"], rep["swapped"]), ("X", []))
        inst = importer.instances_by_name(top)["XM1"]
        self.assertEqual(str(inst.property(props.MOS_SWAP)), "1")
        self.assertEqual(self.swapped(ly, top, sc), [])
        left = self.strips(ly, top, sc, "XM1")[0]
        self.assertEqual(left.name, "S")                                 # as wired, and X on the shared strip
        self.assertNotIn(["VSS", "X"], self.check(ly, top, sc).shorts)

    def test_move_routed_onto_a_neighbour(self):
        """Move Routed snaps a device that is wired the other way round by the nets its strips have now."""
        from klayout_tools.core import props
        from klayout_tools.route import move, snap
        from klayout_tools.schematic import abut
        from klayout_tools.schematic.importer import instances_by_name
        ly, top, sc = self.build(STACK, params={"guard": 0})
        self.route(ly, top, sc, {"XM2"}, nets=["Y", "G"])
        self.assertEqual(self.swapped(ly, top, sc), ["XM2"])
        self.assertEqual(snap.find(ly, top, sc, self.T, {"XM2"}), {})    # both have X on their left strip
        ly, top, sc = self.build(STACK, params={"guard": 0})
        self.route(ly, top, sc, {"XM1", "XM2"}, nets=["Y", "G", "VSS"])
        self.assertEqual(self.swapped(ly, top, sc), ["XM1", "XM2"])
        found = [s for s in snap.find(ly, top, sc, self.T, {"XM2"}).values() if s.nets == ["X"]]
        self.assertTrue(found)
        near = min(found, key=lambda s: s.delta.length())
        self.assertEqual((near.swaps, near.turned, near.wired), (frozenset(), {"XM1", "XM2"}, ()))
        self.assertIsNone(snap.refusal(ly, top, self.T, near))
        plan = move.plan_move(ly, top, sc, self.T, "XM2", near.delta, snap=near)
        plan.insert(ly, top, self.T, instances_by_name(top)["XM2"])
        self.assertEqual([str(i.property(props.MOS_SWAP)) for i in instances_by_name(top).values()], ["1", "1"])
        self.assertEqual(abut.broken(ly, top, sc, self.T), [])
        res = self.check(ly, top, sc)
        self.assertEqual((res.shorts, "X" in res.opens, "Y" in res.opens, res.swapped), ([], False, False, []))

    def test_move_routed_and_reconnect(self):
        """A swapped device moved with its wires stays connected the same way; nothing about it wants reconnecting;
        drawn again with another width, its wires are repaired and it stays clean."""
        import klayout.db as db

        from klayout_tools.route import move, refit
        from klayout_tools.schematic.importer import instances_by_name
        ly, top, sc = self.build(NAND)
        self.route(ly, top, sc, {"XM1", "XM3"})
        self.assertEqual(refit.changed(ly, top, sc, self.T), [])
        plan = move.plan_move(ly, top, sc, self.T, "XM1", db.Vector(-2000, 1000))
        plan.insert(ly, top, self.T, instances_by_name(top)["XM1"])
        res = self.check(ly, top, sc)
        self.assertTrue(res.clean, res.summary())
        self.assertEqual([n for n, _ in res.swapped], ["XM1", "XM3"])
        self.assertEqual(refit.changed(ly, top, sc, self.T), [])
        instances_by_name(top)["XM3"].change_pcell_parameters({"w": 3.0})
        sc["instances"]["XM3"]["params"]["w"] = 3.0
        refit.refit_changed(ly, top, sc, self.T)
        res = self.check(ly, top, sc)
        self.assertTrue(res.clean, res.summary())
        self.assertEqual(refit.changed(ly, top, sc, self.T), [])

    def test_reconnect_with_half_a_swap(self):
        """Only the first of a device's two strips wired the other way round: that can as well be a wire from before
        its size changed, so Reconnect changed devices names it and draws the wire again as the schematic has it."""
        from klayout_tools.route import refit
        ly, top, sc = self.build(NAND)
        self.route(ly, top, sc, {"XM2"}, label=False, nets=["VSS"])
        self.assertEqual(self.swapped(ly, top, sc), ["XM2"])
        self.assertEqual(refit.changed(ly, top, sc, self.T), ["XM2"])
        rep = refit.refit_changed(ly, top, sc, self.T)
        self.assertEqual((rep.failed, rep.manual), ([], []))
        self.assertEqual([t.name for t in self.strips(ly, top, sc, "XM2")], ["D", "S"])
        res = self.check(ly, top, sc)
        self.assertEqual((res.shorts, "VSS" in res.opens, res.swapped), ([], False, []))


if __name__ == "__main__":
    unittest.main()
