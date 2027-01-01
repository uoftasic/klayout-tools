"""Schematic-driven layout (python/sdl) on the 5T OTA reference design.

    python3 -m unittest discover -s tests/schematic -t .
"""

import os
import shutil
import sys
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, PY, REPO  # noqa: F401  (paths, temp cache)

if PY not in sys.path:
    sys.path.insert(0, PY)

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.core import props, sidecar  # noqa: E402
from klayout_tools.schematic import check, devmap, importer, netlist, terminals  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
OTA = {pdk: os.path.join(REPO, "designs", "ota5t", pdk, "ota5t.spice") for pdk in ("sky130A", "gf180mcuD")}
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
HAVE_NETGEN = HAVE_MAGIC and shutil.which("netgen") is not None
needs_magic = unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")


HIER = """.subckt top A Y VDD VSS
x1 A MID VDD VSS inv WN=1
x2 MID Y VDD VSS inv WN=3
.ends

.subckt inv in out vdd vss  WN=1
XM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=WN nf=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
.ends
"""


class TestNetlistAndMap(unittest.TestCase):
    def test_top_is_the_root(self):
        """xschem writes the top first and its blocks after it; Magic's extraction the other way round. The default
        top is the subcircuit nothing instantiates, wherever it is; an explicit name still wins."""
        self.assertEqual(netlist.read(HIER).name, "top")
        blocks_first = HIER.split("\n\n")[1] + "\n" + HIER.split("\n\n")[0] + "\n"
        self.assertEqual(netlist.read(blocks_first).name, "top")
        self.assertEqual(netlist.read(HIER, "inv").name, "inv")
        one = ".subckt a x y\nXM1 x y y y sky130_fd_pr__nfet_01v8 L=0.15 W=1\n.ends\n"
        self.assertEqual(netlist.read(one).name, "a")

    def test_units(self):
        self.assertAlmostEqual(netlist.to_um("4u"), 4.0)
        self.assertAlmostEqual(netlist.to_um("4", 1e-6), 4.0)
        self.assertAlmostEqual(netlist.to_um("0.5e-6", 1.0), 0.5)
        self.assertAlmostEqual(netlist.si("2.2k"), 2200.0)
        self.assertAlmostEqual(netlist.si("1meg"), 1e6)
        self.assertAlmostEqual(netlist.si("1mil"), 25.4e-6)            # SPICE: a thousandth of an inch
        self.assertAlmostEqual(netlist.si("2MIL"), 50.8e-6)
        self.assertAlmostEqual(netlist.si("'1mil*2'"), 50.8e-6)
        self.assertAlmostEqual(netlist.si("1ms"), 1e-3)                # m and other letters: still milli

    def test_bad_expressions_are_value_errors(self):
        for v in ("'1/0'", "'max()'", "'(1e300)**2'", "x1", "'a+1'"):
            with self.subTest(v), self.assertRaises(ValueError):
                netlist.si(v)

    def test_param_after_a_tab(self):
        c = netlist.read(".param\tWN=2\n.subckt t a b\nXM1 a b a a nfet W=WN L=1\n.ends\n")
        self.assertEqual(c.devices[0].params["w"], "2")
        c = netlist.read(".subckt t a b\n.param\tLN = 3\nXM1 a b a a nfet W=1 L=LN\n.ends\n")
        self.assertEqual(c.devices[0].params["l"], "3")

    def test_port_names_ignore_case(self):
        # the block's ports are A Y VDD VSS, its devices write vss and vdd: the same nets in SPICE
        c = netlist.read(".subckt top in out vdd vss\nx1 in out vdd vss inv\n.ends\n"
                         ".subckt inv A Y VDD VSS\nXM1 Y A vss vss nfet W=1 L=1\nXM2 y a Vdd vdd pfet W=1 L=1\n"
                         ".ends\n")
        self.assertEqual({d.name: d.nodes for d in c.devices},
                         {"x1/XM1": ["out", "in", "vss", "vss"], "x1/XM2": ["out", "in", "vdd", "vdd"]})

    def test_ota_both_pdks(self):
        # xschem writes W total and the PDK's own units; Magic's w is per finger, in um
        for pdk, model in (("sky130A", "sky130_fd_pr__nfet_01v8"), ("gf180mcuD", "nfet_03v3")):
            with self.subTest(pdk):
                c = netlist.read_file(OTA[pdk])
                self.assertEqual(c.ports, ["VINP", "VINN", "VBIAS", "VOUT", "VDD", "VSS"])
                want, unmapped = importer.plan(c, pdk)
                self.assertEqual(unmapped, [])
                m1 = next(v for k, v in want.items() if k.endswith("M1"))
                self.assertEqual(m1["cell"], model)
                # gf180mcuD: the ring's metal1 only at its contacts and one gate contact, so a route can reach it
                extra = {"full_metal": 0, "topc": 1, "botc": 0} if pdk == "gf180mcuD" else {}
                self.assertEqual(m1["params"], dict({"w": 2.0, "l": 0.5, "nf": 2}, **extra))
                self.assertEqual(m1["terminals"], {"D": "N1", "G": "VINP", "S": "TAIL", "B": "VSS"})

    def test_multiplier_and_expressions(self):
        c = netlist.read(".subckt t a b\nXM1 a b a 0 sky130_fd_pr__nfet_01v8 L=0.15 W=3 nf=3 m=2\n.ends\n")
        want, _ = importer.plan(c, "sky130A")
        self.assertEqual(sorted(want), ["XM1#1", "XM1#2"])
        self.assertEqual(want["XM1#1"]["params"], {"w": 1.0, "l": 0.15, "nf": 3})
        with self.assertRaises(ValueError):
            devmap._eval("__import__('os')", {})

    def test_unmapped(self):
        c = netlist.read(".subckt t a b\nXL1 a b sky130_fd_pr__ind_03_90 m=1\n.ends\n")      # inductors: not mapped
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(want, {})
        self.assertEqual(len(unmapped), 1)

    def test_missing_parameter(self):
        """A mapped device without a parameter its map needs is reported, not a crash."""
        c = netlist.read(".subckt t a b\nXD1 a b sky130_fd_pr__diode_pw2nd_05v5 area=1e12\n.ends\n")
        want, unmapped = importer.plan(c, "sky130A")
        self.assertEqual(want, {})
        self.assertEqual(unmapped, ["XD1 (sky130_fd_pr__diode_pw2nd_05v5: no perim)"])

    def test_capacitor_too_large(self):
        """SCH-13: a MIM capacitor Magic would draw at another size is refused, with the units that replace it."""
        cap = ".subckt t a b\nXC1 a b sky130_fd_pr__cap_mim_m3_1 W=%s L=%s MF=%d m=%d\n.ends\n"
        for w, l, m, why in (
                (50, 50, 1, "50 x 50 um, the cell draws 2 to 30 x 2 to 30 um; in the schematic, use 4 units of 25 x 25 um"),
                (35.7, 31.6, 1, "35.7 x 31.6 um, the cell draws 2 to 30 x 2 to 30 um; in the schematic, use 4 units of "
                                "17.85 x 15.8 um"),
                (70, 10, 3, "70 x 10 um, the cell draws 2 to 30 x 2 to 30 um; in the schematic, use 9 units of "
                            "23.335 x 10 um"),
                (1, 10, 1, "1 x 10 um, the cell draws 2 to 30 x 2 to 30 um")):
            want, unmapped = importer.plan(netlist.read(cap % (w, l, m, m)), "sky130A")
            self.assertEqual((want, unmapped), ({}, ["XC1 (sky130_fd_pr__cap_mim_m3_1: %s)" % why]))
        for w, l, m in ((30, 30, 44), (2, 2, 1), (25, 25, 4)):
            want, unmapped = importer.plan(netlist.read(cap % (w, l, m, m)), "sky130A")
            self.assertEqual((len(want), unmapped), (m, []))
        gf = ".subckt t a b\nXC1 a b cap_mim_2f0fF c_width=%s c_length=20u m=1\n.ends\n"
        self.assertEqual(importer.plan(netlist.read(gf % "100u"), "gf180mcuD")[1], [])
        self.assertIn("use 2 units of 60 x 20 um", importer.plan(netlist.read(gf % "120u"), "gf180mcuD")[1][0])

    def test_size_limits_are_magics(self):
        """Every mapped MIM capacitor has the limits Magic's own generator checks (the manifest's)."""
        import json

        from tests import kmp
        if not kmp.HAVE_KMP:
            self.skipTest("needs klayout-magic-pcells")
        for pdk in ("sky130A", "gf180mcuD"):
            with open(os.path.join(kmp.KMP_PY, "klayout_magic_pcells", "data", "manifest-%s.json" % pdk)) as f:
                made = {d["name"]: d for d in json.load(f)["devices"]}
            checked = 0
            for model, e in devmap.DeviceMap.load(pdk).entries.items():
                if made.get(e["cell"], {}).get("family") != "mim_cap":
                    continue
                magic = {p["name"]: [float(p["check_min"]), float(p["check_max"])]
                         for p in made[e["cell"]]["params"] if p["name"] in ("w", "l")}
                self.assertEqual(e.get("limits"), magic, model)
                checked += 1
            self.assertGreater(checked, 0, pdk)


@unittest.skipUnless(HAVE_KLAYOUT, "needs klayout")
class TestFlightLineAccess(unittest.TestCase):
    def test_block_pins_and_unavailable_access(self):
        import klayout.db as db

        table = pdk_rules.get("sky130A")
        ly = db.Layout()
        top = ly.create_cell("top")
        metal = ly.layer(*table.layer("met1"))
        labels = ly.layer(*table.label["met1"])
        sidecar = {"instances": {}}

        # The first pin is off-centre on a long internal wire. The second
        # needs centring on an exact-width pad. The third pad is too small.
        for i, (length, width) in enumerate(((4, 0.5), (0.14, 0.14), (0.10, 0.10))):
            cell = ly.create_cell("block%d" % i)
            cell.shapes(metal).insert(db.DBox(0, 0, length, width))
            x = (0.25, 0.04, 0.05)[i]
            pin = db.DPoint(x, width / 2)
            cell.shapes(labels).insert(db.DText("P", db.DTrans(pin.x, pin.y)))
            inst = top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(6.0 * i, 0.0)))
            name = "x%d" % i
            inst.set_property(props.SDL_INSTANCE, importer.PREFIX + name)
            sidecar["instances"][name] = {"kind": "block", "terminals": {"P": "A"}}

        res = check.check(ly, top, sidecar, table)
        self.assertEqual(res.floating, [])
        self.assertEqual(res.shorts, [])
        self.assertEqual([t.instance for t in res.unavailable], ["x2"])
        self.assertEqual(len(res.opens["A"]), 2)
        for pair, line in zip(res.pairs["A"], res.opens["A"]):
            for terminal, endpoint in zip(pair, line):
                expected = db.DPoint(6.07, 0.07) if terminal.instance == "x1" else terminal.at
                self.assertLess(endpoint.distance(expected), ly.dbu / 2)
        self.assertEqual(check.to_rdb(res, top.name).num_items(), 3)


class _Layout(unittest.TestCase):
    PDK = "sky130A"

    def setUp(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        self.assertIsNotNone(kmp.register(self.PDK))
        self.db = db
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("ota5t")
        self.report, self.sc = importer.import_file(self.ly, self.top, OTA[self.PDK], self.PDK)
        self.table = pdk_rules.get(self.PDK)


@needs_magic
class TestSky130(_Layout):
    def test_import_and_gds_round_trip(self):
        self.assertEqual(self.report["added"], ["XM1", "XM2", "XM3", "XM4", "XM5"])
        work = tempfile.mkdtemp(prefix="sdl_")
        try:
            gds = os.path.join(work, "ota5t.gds")
            self.ly.write(gds)
            importer.write_sidecar(self.sc, sidecar.path(gds))
            ly2 = self.db.Layout()
            ly2.read(gds)
            names = importer.instances_by_name(ly2.cell("ota5t"))
            self.assertEqual(sorted(names), ["XM1", "XM2", "XM3", "XM4", "XM5"])
            sc2 = importer.read_sidecar(sidecar.path(gds))
            self.assertEqual(sc2["instances"]["XM3"]["terminals"]["G"], "N1")
            self.assertEqual(len(sc2["source"]["sha256"]), 64)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_update_keeps_placement(self):
        inst = importer.instances_by_name(self.top)["XM1"]
        inst.transform(self.db.DTrans(30.0, 40.0))
        where = inst.dcplx_trans.disp
        text = open(OTA["sky130A"]).read().replace("XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=4 nf=2",
                                                   "XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=6 nf=2")
        text = "\n".join(l for l in text.splitlines() if not l.startswith("XM5 ")) + "\n"
        text = text.replace(".ends", "XM6 VOUT VBIAS VSS VSS sky130_fd_pr__nfet_01v8 L=1 W=1 nf=1\n.ends")
        rep, _ = importer.apply(self.ly, self.top, netlist.read(text), "sky130A")
        self.assertEqual(rep["updated"], ["XM1"])
        self.assertEqual(rep["added"], ["XM6"])
        self.assertEqual(rep["removed"], ["XM5"])
        inst = importer.instances_by_name(self.top)["XM1"]
        self.assertEqual(inst.dcplx_trans.disp, where)
        self.assertAlmostEqual(inst.pcell_parameters_by_name()["w"], 3.0)
        self.assertIn("XM5", importer.instances_by_name(self.top))      # reported, never deleted

    def test_geometric_terminals_match_magic_labels(self):
        # sky130A cells label their terminals (D0, S1, G0 ...): each label must sit on a terminal of that name
        for name, inst in importer.instances_by_name(self.top).items():
            terms = terminals.mos_terminals(self.ly, inst, name, self.table)
            labels = terminals.label_terminals(self.ly, inst, name, self.table.label["li"])
            for text, p in labels.items():
                kind = text.rstrip("0123456789")
                if kind not in "DSG":
                    continue
                with self.subTest(instance=name, label=text):
                    hits = [t.name for t in terms if t.box.enlarged(0.2, 0.2).contains(p)]
                    self.assertIn(kind, hits, (p, [(t.name, t.box) for t in terms]))

    def test_unrouted(self):
        r = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(r.nets, 8)
        self.assertEqual(sorted(r.opens), ["N1", "TAIL", "VBIAS", "VDD", "VINN", "VINP", "VOUT", "VSS"])
        self.assertEqual(r.shorts, [])
        self.assertEqual(r.floating, [])

        l2n, regions = check.extract(self.ly, self.top, self.table)
        relocated = 0
        for net, pairs in r.pairs.items():
            for pair, line in zip(pairs, r.opens[net]):
                for terminal, point in zip(pair, line):
                    if terminal.name == "G" and point != terminal.at:
                        probe = l2n.probe_net(regions[terminal.layer], terminal.at)
                        access = [l2n.probe_net(regions[layer], point)
                                  for layer in pdk_rules.ROUTING_LAYERS[self.table.name]]
                        self.assertTrue(any(n and n.cluster_id == probe.cluster_id for n in access))
                        relocated += 1
        self.assertGreater(relocated, 0)

    def _pad(self, t):
        """mcon on the terminal's li, a met1 pad and a via up to met2 (the cells draw no met2)."""
        L = {n: self.ly.layer(*self.table.layer(n)) for n in ("mcon", "met1", "via", "met2")}
        for layer, h in (("mcon", 0.085), ("met1", 0.15), ("via", 0.075), ("met2", 0.15)):
            self.top.shapes(L[layer]).insert(self.db.DBox(t.at.x - h, t.at.y - h, t.at.x + h, t.at.y + h))
        return L["met2"]

    def _bridge(self, a, b):
        """Join two S/D terminals on met2 (an L-shaped route)."""
        m2 = self._pad(a)
        self._pad(b)
        y = a.at.y
        self.top.shapes(m2).insert(self.db.DBox(min(a.at.x, b.at.x) - 0.15, y - 0.15,
                                                max(a.at.x, b.at.x) + 0.15, y + 0.15))
        self.top.shapes(m2).insert(self.db.DBox(b.at.x - 0.15, min(y, b.at.y) - 0.15,
                                                b.at.x + 0.15, max(y, b.at.y) + 0.15))

    def test_connection_and_short(self):
        insts = importer.instances_by_name(self.top)
        m1 = terminals.mos_terminals(self.ly, insts["XM1"], "XM1", self.table)
        d = [t for t in m1 if t.name == "D"]
        s = [t for t in m1 if t.name == "S"]
        before = check.check(self.ly, self.top, self.sc, self.table)
        self._bridge(d[0], d[1])                    # XM1's two drain strips: one N1 cluster fewer
        after = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(len(after.opens["N1"]), len(before.opens["N1"]) - 1)
        self.assertEqual(after.shorts, [])
        self._bridge(d[0], s[0])                    # drain to source: N1 / TAIL short
        shorted = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(shorted.shorts, [["N1", "TAIL"]])
        self.assertTrue(all(shorted.short_regions[0].contains(t.at) for t in (d[0], s[0])))
        db_ = check.to_rdb(shorted, "ota5t")
        cats = [c.name() for c in db_.each_category()]
        self.assertIn("short N1 / TAIL", cats)
        self.assertIn("open VDD", cats)

    def test_port_label(self):
        # a top-level met1 text naming a port is a terminal of that net: on a pad over XM5's
        # source it joins that cluster, so VSS gets a terminal more and no flight line more
        insts = importer.instances_by_name(self.top)
        s = next(t for t in terminals.mos_terminals(self.ly, insts["XM5"], "XM5", self.table) if t.name == "S")
        before = check.check(self.ly, self.top, self.sc, self.table)
        self._pad(s)
        self.top.shapes(self.ly.layer(*self.table.label["met1"])).insert(self.db.DText("VSS", s.at.x, s.at.y))
        after = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(after.terminals, before.terminals + 1)
        self.assertEqual(len(after.opens["VSS"]), len(before.opens["VSS"]))


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180(_Layout):
    PDK = "gf180mcuD"

    def test_terminals_and_check(self):
        insts = importer.instances_by_name(self.top)
        self.assertEqual(sorted(insts), ["M1", "M2", "M3", "M4", "M5"])
        for name, inst in insts.items():
            with self.subTest(name):
                names = [t.name for t in terminals.mos_terminals(self.ly, inst, name, self.table)]
                # nf = 2: strips D S D, two gates, and the guard ring (diffusion touching no gate) as B
                self.assertEqual(sorted(names), ["B", "D", "D", "G", "G", "S"])
        r = check.check(self.ly, self.top, self.sc, self.table)
        self.assertEqual(r.shorts, [])
        self.assertEqual(r.floating, [])
        self.assertEqual(len(r.opens), 8)          # every net open, the bodies on VSS/VDD included


class _NarrowFingers:
    """Fingers narrower than they are long (W < L): the gate stripes still run in y."""
    PDK, LINE = None, None
    SIZE = None             # (W, L, fingers) of the routed device: one whose strips the shape of its gates misorders

    def setUp(self):
        import klayout_magic_pcells as kmp
        self.assertIsNotNone(kmp.register(self.PDK))
        self.table = pdk_rules.get(self.PDK)
        self.work = tempfile.mkdtemp(prefix="sdl_narrow_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def place(self, text):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("t")
        spice = os.path.join(self.work, "t.spice")
        with open(spice, "w") as f:
            f.write("* t\n.subckt t D G S B\n%s\n.ends\n" % text)
        _, sc = importer.import_file(ly, top, spice, self.PDK)
        return ly, top, sc, spice

    def test_strips_alternate_from_the_left(self):
        import klayout.db as db
        for w, l, nf, turned in ((1.5, 2, 2, False), (1.5, 2, 3, True), (1.5, 2, 4, False), (0.5, 4, 4, True),
                                 (1.5, 2, 7, False)):
            with self.subTest(w=w, l=l, nf=nf, turned=turned):
                ly, top, _, _ = self.place(self.LINE.format(l=l, w=w * nf, nf=nf))
                inst = next(top.each_inst())
                if turned:
                    inst.transform(db.DTrans(1, False, 0, 0))
                strips = [t for t in terminals.mos_terminals(ly, inst, "X", self.table) if t.name in "DS"]
                strips.sort(key=lambda t: t.at.y if turned else t.at.x)
                self.assertEqual("".join(t.name for t in strips), ("DS" * 4)[:nf + 1])

    def test_routed_device_matches(self):
        from klayout_tools.route import maze
        from klayout_tools.verify import signoff
        w, l, nf = self.SIZE
        ly, top, sc, spice = self.place(self.LINE.format(l=l, w=w * nf, nf=nf))
        _, failed = maze.route_opens(ly, top, sc, self.table)
        self.assertEqual(failed, [])
        router = maze.Router(ly, top, self.table)
        maze.fix_min_area(router)
        maze.label_ports(router, maze.net_terminals(ly, top, sc, self.table), sc["ports"])
        self.assertTrue(check.check(ly, top, sc, self.table).clean)
        gds = os.path.join(self.work, "t.gds")
        ly.write(gds)
        for engine in (signoff.klayout_lvs, signoff.netgen_compare):
            run = os.path.join(self.work, engine.__name__)
            os.makedirs(run)
            self.assertTrue(engine(gds, "t", spice, run, self.PDK)[0], engine.__name__)


@unittest.skipUnless(HAVE_NETGEN, "needs klayout, Magic, netgen and sky130A")
class TestNarrowFingersSky130(_NarrowFingers, unittest.TestCase):
    PDK, LINE = "sky130A", "XM1 D G S B sky130_fd_pr__nfet_01v8 L={l} W={w} nf={nf} m=1"
    SIZE = (1.5, 2, 4)


@unittest.skipUnless(HAVE_NETGEN and HAVE_GF, "needs klayout, Magic, netgen and gf180mcuD")
class TestNarrowFingersGf180(_NarrowFingers, unittest.TestCase):
    PDK, LINE = "gf180mcuD", "M1 D G S B nfet_03v3 L={l}u W={w}u nf={nf} m=1"
    SIZE = (0.5, 4, 4)


if __name__ == "__main__":
    unittest.main()
