"""Diodes, bipolar transistors and MOM capacitors in schematic-driven layout:
the netlist forms xschem writes for them (D and Q lines, quoted expressions),
their map entries (a diode's W and L from its area and perimeter), their
terminals (concentric pieces for diodes and BJTs, pin labels for MOM
capacitors) checked against Magic's own labels, and a small circuit of each
PDK's devices imported, routed (route.route_opens) and verified: no opens or
shorts, clean in the KLayout deck (and Magic on sky130A), matching in the
KLayout LVS deck and netgen.

    python3 -m unittest tests.schematic.test_devices      (about two minutes)

PDK limits found on the way (docs/reference/upstream-findings.md): Magic extracts every
gf180mcuD pnp as pnp_10p00x00p42, and its vendor BJT cells fail Magic DRC;
neither LVS engine matches a sky130A MOM capacitor (Magic does not extract the
wrapped vendor cell, the KLayout deck leaves its bulk off the substrate).
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import devmap, netlist  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
HAVE_NETGEN = shutil.which("netgen") is not None

SKY130 = """** devices
.subckt t K1 A2 K2 B1 E1 C2 B2 E2 VSS
XD1 VSS K1 sky130_fd_pr__diode_pw2nd_05v5 area=2e12 perim=6e6
XD2 A2 K2 sky130_fd_pr__diode_pd2nw_05v5 area=1e12 perim=4e6
XQ1 VSS B1 E1 sky130_fd_pr__pnp_05v5_W0p68L0p68 m=1
XQ2 C2 B2 E2 VSS sky130_fd_pr__npn_05v5_W1p00L1p00 m=1
.ends
"""
GF180 = """** devices
.subckt t K1 A2 K2 B1 E1 C2 B2 E2 VSS
D1 VSS K1 diode_nd2ps_03v3 area='2u * 1u ' pj='2*2u + 2*1u ' m=1
D2 A2 K2 diode_pd2nw_03v3 area='1u * 1u ' pj='2*1u + 2*1u ' m=1
XQ1 VSS B1 E1 pnp_10p00x00p42 m=1
XQ2 C2 B2 E2 VSS npn_00p54x02p00 m=1
.ends
"""
MOM = """** two MOM capacitors in parallel: the router joins plate to plate
.subckt t P Q VSS
XC1 P Q VSS sky130_fd_pr__cap_vpp_04p4x04p6_m1m2_shieldl1 m=1
XC2 P Q VSS sky130_fd_pr__cap_vpp_04p4x04p6_m1m2_shieldl1 m=1
.ends
"""

# two photodiodes on one net and one on another; the second pair of pins (K2) checks that they are not swapped
PHOTO = """** photodiodes
.subckt t K1 K2 D VDD VSS
XD1 VSS K1 sky130_fd_pr__photodiode area=1e12 perim=4e6 m=2
XD2 VSS K2 sky130_fd_pr__photodiode area=1e12 perim=4e6
XM1 D K1 VSS VSS sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1
XM2 D K2 VDD VDD sky130_fd_pr__pfet_01v8 L=0.15 W=1 nf=1
.ends
"""

# drain-extended transistors: the source is beside the gate, the drain a bar in the drift well, both inside a tap ring
EXTENDED = {"sky130A": """** drain-extended transistors
.subckt t D1 G S1 S2 VSS VPP
XM1 D1 G S1 VSS sky130_fd_pr__nfet_g5v0d16v0 L=1.06 W=5 nf=1 m=2
XM2 VSS G S2 VPP sky130_fd_pr__pfet_g5v0d16v0 L=1.05 W=5 nf=1
.ends
""", "gf180mcuD": """** drain-extended transistors
.subckt t D1 D2 G S1 S2 VSS VPP
M1 D1 G S1 VSS nfet_10v0_asym L=0.6u W=4u nf=1 m=2
M2 D2 G S2 VPP pfet_10v0_asym L=0.6u W=4u nf=1
.ends
"""}

# sky130's generic poly and diffusion resistors: terminals from Magic's R1 / R2 / B labels (kind pinlabels)
RES = """** generic resistors
.subckt t A B C D VSS
XR1 A B sky130_fd_pr__res_generic_po W=0.33 L=1.65 m=1
XR2 B C VSS sky130_fd_pr__res_generic_nd W=0.42 L=2.1 mult=1 m=1
XR3 C D VSS sky130_fd_pr__res_generic_pd W=0.42 L=2.1 m=1
.ends
"""
# matched by Magic + netgen only: the KLayout deck misnames the HV ones and grounds the isolated pwell (findings
# 33 and 34 in docs/reference/upstream-findings.md)
RES_NETGEN = """** generic resistors the KLayout deck can't match
.subckt t A B C D VSS
XR1 A B VSS sky130_fd_pr__res_iso_pw W=2.65 L=26.5 m=1
XR2 B C VSS sky130_fd_pr__res_generic_nd__hv W=0.42 L=2.1 m=1
XR3 C D VSS sky130_fd_pr__res_generic_pd__hv W=0.42 L=2.1 m=1
.ends
"""

class TestNetlist(unittest.TestCase):
    def test_lines(self):
        c = netlist.read(GF180)
        d1, d2, q1, q2 = c.devices
        self.assertEqual((d1.name, d1.model, d1.nodes), ("D1", "diode_nd2ps_03v3", ["VSS", "K1"]))
        self.assertAlmostEqual(netlist.si(d1.params["area"]), 2e-12)
        self.assertAlmostEqual(netlist.si(d1.params["pj"]), 6e-6)
        self.assertEqual((q1.model, q1.nodes), ("pnp_10p00x00p42", ["VSS", "B1", "E1"]))
        self.assertEqual((q2.model, q2.nodes), ("npn_00p54x02p00", ["C2", "B2", "E2", "VSS"]))
        q = netlist.read(".subckt t a b c\nQ1 a b c pnp_05p00x05p00 m=1\n.ends\n").devices[0]
        self.assertEqual((q.model, q.nodes), ("pnp_05p00x05p00", ["a", "b", "c"]))

    def test_quoted(self):
        self.assertAlmostEqual(netlist.si("'2*1u + 2*1u '"), 4e-6)
        self.assertAlmostEqual(netlist.to_um("'2 * 1u'"), 2.0)
        self.assertTrue(netlist.has_suffix("'1u * 1u'"))
        with self.assertRaises(ValueError):
            netlist.si("'w * 2'")

    def test_diode_size(self):
        """W and L back from area and perimeter, both PDKs' units."""
        for text, pdk in ((SKY130, "sky130A"), (GF180, "gf180mcuD")):
            c = netlist.read(text)
            dm = devmap.DeviceMap.load(pdk)
            for dev, (w, l) in zip(c.devices[:2], ((2.0, 1.0), (1.0, 1.0))):
                e, params, copies = dm.resolve(dev, c.scale)
                self.assertEqual(e["kind"], "rings")
                self.assertAlmostEqual(params["w"], w, places=4, msg=pdk)
                self.assertAlmostEqual(params["l"], l, places=4, msg=pdk)
                self.assertEqual(copies, 1)

    def test_maps(self):
        """Every new entry names its pins and, for rings, no pin twice."""
        for pdk in ("sky130A", "gf180mcuD"):
            dm = devmap.DeviceMap.load(pdk)
            for model, e in dm.entries.items():
                if e["kind"] == "rings":
                    named = [r for r in e["rings"] if r]
                    self.assertEqual(len(named), len(set(named)), model)
                    self.assertTrue(set(named) <= set(e["terminals"]), model)
                if e["kind"] == "pinlabels":
                    self.assertTrue(set(e["labels"].values()) <= set(e["terminals"]), model)


def _build(pdk, text, work):
    """Import ``text`` into a fresh layout, devices spread apart (the parking gap is smaller than the deep n-well
    spacing), route every flight line, label the ports. Returns (layout, cell, sidecar, gds, spice, routes,
    failed)."""
    import klayout.db as db

    import klayout_magic_pcells as kmp
    from klayout_tools import route
    from klayout_tools.schematic import importer
    kmp.register(pdk)
    spice = os.path.join(work, "t.spice")
    with open(spice, "w") as f:
        f.write(text)
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("t")
    _, sc = importer.import_file(ly, top, spice, pdk)
    x = 0.0
    for _, inst in sorted(importer.instances_by_name(top).items()):
        b = inst.dbbox()
        inst.dcplx_trans = db.DCplxTrans(x - b.left, -b.bottom) * inst.dcplx_trans
        x += b.width() + 6.0
    T = pdk_rules.get(pdk)
    routes, failed = route.route_opens(ly, top, sc, T)
    route.label_ports(route.Router(ly, top, T), route.net_terminals(ly, top, sc, T), sc.get("ports", []))
    gds = os.path.join(work, "t.gds")
    ly.write(gds)
    importer.write_sidecar(sc, sidecar.path(gds))
    return ly, top, sc, gds, spice, routes, failed


def _same_piece(ly, top, T, term, label_layer, label):
    """True if the terminal and the text ``label`` (on ``label_layer``, in its instance) are on one extracted net."""
    import klayout.db as db

    from klayout_tools.schematic import check, importer, terminals
    inst = importer.instances_by_name(top)[term.instance]
    at = terminals.label_terminals(ly, inst, term.instance, label_layer).get(label)
    if at is None:
        return None
    l2n, regions = check.extract(ly, top, T)
    a = l2n.probe_net(regions[term.layer], term.at)
    for name in (T.stack[0][0], T.stack[1][0]):                 # the label's metal: li / met1, metal1
        b = l2n.probe_net(regions[name], db.DPoint(at.x, at.y)) if name in regions else None
        if b is not None:
            return a is not None and a.cluster_id == b.cluster_id
    return False


class _Devices:
    PDK = TEXT = None
    LABELS = {}            # instance -> ((label layer), {label text: terminal})

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="sdl_dev_")
        cls.ly, cls.top, cls.sc, cls.gds, cls.spice, cls.routes, cls.failed = _build(cls.PDK, cls.TEXT, cls.work)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def test_terminals_on_labels(self):
        """Each ring terminal is on the piece Magic labels with its name."""
        from klayout_tools.schematic import terminals
        T = pdk_rules.get(self.PDK)
        terms = {(t.instance, t.name): t for t in terminals.terminals(self.ly, self.top, self.sc, T)}
        checked = 0
        for inst, (layer, names) in self.LABELS.items():
            for label, tname in names.items():
                ok = _same_piece(self.ly, self.top, T, terms[(inst, tname)], layer, label)
                self.assertTrue(ok, "%s.%s vs label %s" % (inst, tname, label))
                checked += 1
        self.assertGreater(checked, 0)

    def test_routed_and_connected(self):
        from klayout_tools.schematic import check
        self.assertEqual(self.failed, [])
        self.assertEqual([r.violations for r in self.routes if r.violations], [])
        r = check.check(self.ly, self.top, self.sc, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        if self.PDK == "sky130A":
            self.assertEqual(verify.klayout_drc(self.gds, "t", self.dir("drc")), {})
            self.assertEqual(verify.magic_drc(self.gds, "t", self.dir("mdrc"), pdk=self.PDK), {})
        else:
            from tests.kmp import helper
            w = self.dir("drc")
            kl = helper("tests/parity/drc.py").run_klayout_drc(self.gds, "t", os.path.join(w, "kl.lyrdb"),
                                                               os.path.join(w, "kl.log"), pdk=self.PDK)
            self.assertFalse(kl, kl)          # Magic: the vendor BJT cells fail on their own (upstream)

    def test_lvs_klayout(self):
        from klayout_tools.verify import signoff as verify
        ok, info = verify.klayout_lvs(self.gds, "t", self.spice, self.dir("lvs"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    @unittest.skipUnless(HAVE_NETGEN, "needs netgen")
    def test_lvs_netgen(self):
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, "t", w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s t" % spice, "%s t" % self.spice,
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=900)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestSky130(_Devices, unittest.TestCase):
    PDK, TEXT = "sky130A", SKY130
    # Magic's own labels (li): pw2nd's D2 is the anode, pd2nw's D1 (as Magic extracts them); the pnp's names
    LABELS = {"XD1": ((67, 5), {"D2": "A", "D1": "K"}), "XD2": ((67, 5), {"D1": "A", "D2": "K"}),
              "XQ1": ((67, 5), {"Emitter": "E", "Base": "B", "Collector": "C"})}



@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestGenericResistorsSky130(_Devices, unittest.TestCase):
    PDK, TEXT = "sky130A", RES
    LABELS = {"XR1": ((67, 5), {"R1": "M", "R2": "P"}), "XR2": ((67, 5), {"R1": "M", "R2": "P", "B": "B"})}


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestGenericResistorsNetgenSky130(_Devices, unittest.TestCase):
    PDK, TEXT = "sky130A", RES_NETGEN
    LABELS = {"XR1": ((67, 5), {"R1": "M", "R2": "P", "B": "B"})}

    @unittest.skip("the KLayout deck can't match these (upstream findings 33, 34)")
    def test_lvs_klayout(self):
        pass

@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestPhotodiodeSky130(unittest.TestCase):
    """A photodiode's terminals are its outermost ring (A) and its middle (K); the deep n-well ring between them has no
    pin in the schematic and is tied to VDD here. Matches in both engines. The cell fails both DRC decks on its own
    (upstream finding 42), so DRC may only report those two rules."""

    @classmethod
    def setUpClass(cls):
        import klayout.db as db

        from klayout_tools import route
        from klayout_tools.schematic import terminals
        os.environ.setdefault("KMP_PDKS", "sky130A")
        cls.work = tempfile.mkdtemp(prefix="sdl_photo_")
        cls.ly, cls.top, cls.sc, cls.gds, cls.spice, cls.routes, cls.failed = _build("sky130A", PHOTO, cls.work)
        T = pdk_rules.get("sky130A")
        cls.terms = {(t.instance, t.name): t for t in terminals.terminals(cls.ly, cls.top, cls.sc, T)}
        for inst in ("XD1#1", "XD1#2", "XD2"):
            at = cls.terms[(inst, "K")].at + db.DVector(9.57, 3)
            ring = terminals.Terminal(inst, "ring", "li", at, db.DBox(at, at).enlarged(0.1, 0.1))
            cls.routes.append(route.Router(cls.ly, cls.top, T).route(ring, cls.terms[("XM2", "B")], "VDD", insert=True))
        cls.ly.write(cls.gds)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def lvs(self, text, name):
        """(KLayout deck, netgen) results of the layout against ``text``."""
        from klayout_tools.verify import signoff as verify
        w = self.dir(name)
        spice = os.path.join(w, "sch.spice")
        with open(spice, "w") as f:
            f.write(text)
        return (verify.klayout_lvs(self.gds, "t", spice, os.path.join(w, "k"))[0],
                verify.netgen_compare(self.gds, "t", spice, os.path.join(w, "n"))[0])

    def test_routed_and_connected(self):
        from klayout_tools.schematic import check
        self.assertEqual(self.failed, [])
        self.assertEqual([r.violations for r in self.routes if r.violations], [])
        r = check.check(self.ly, self.top, self.sc, pdk_rules.get("sky130A"))
        self.assertTrue(r.clean, r.summary())

    def test_lvs(self):
        self.assertEqual(self.lvs(PHOTO, "same"), (True, True))
        self.assertEqual(self.lvs(PHOTO.replace("XD2 VSS K2", "XD2 K2 VSS"), "swapped"), (False, False))
        # the KLayout deck joins parallel photodiodes and compares no size: only netgen counts them
        self.assertEqual(self.lvs(PHOTO.replace(" m=2", ""), "one_less"), (True, False))
        self.assertEqual(self.lvs(PHOTO.replace("XD2 VSS K2", "XD2 VSS D"), "other_net"), (False, False))

    def test_drc_is_the_cells_own(self):
        from klayout_tools.verify import signoff as verify
        got = verify.klayout_drc(self.gds, "t", self.dir("drc"))
        self.assertEqual(set(got) - {"m1.6"}, {"dnwell.2"}, got)            # m1.6: the transistors' unwired pads
        got = verify.magic_drc(self.gds, "t", self.dir("mdrc"), pdk="sky130A")
        self.assertEqual(set(got) - {"met1.6"}, {"nwell.5a, 7"}, got)


class _Extended:
    """sky130A's g5v0d16v0 and gf180mcuD's 10v0_asym."""
    PDK = None
    COUNTS = {}            # fingers -> (D, G, S, B) terminals

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="sdl_ext_")
        cls.ly, cls.top, cls.sc, cls.gds, cls.spice, cls.routes, cls.failed = _build(
            cls.PDK, EXTENDED[cls.PDK], cls.work)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def lvs(self, text, name):
        """netgen's result for the layout against ``text``."""
        from klayout_tools.verify import signoff as verify
        w = os.path.join(self.work, name)
        os.makedirs(os.path.join(w, "run"))
        spice = os.path.join(w, "sch.spice")
        with open(spice, "w") as f:
            f.write(text)
        return verify.netgen_compare(self.gds, "t", spice, os.path.join(w, "run"), self.PDK)[0]

    def test_terminals(self):
        """Sources beside the gates, a drain bar in each drift well and the ring as body, for one to three fingers."""
        import klayout.db as db

        from klayout_tools.schematic import terminals
        T = pdk_rules.get(self.PDK)
        for inst in self.top.each_inst():
            cell = self.ly.cell(inst.cell_index)
            if not cell.is_pcell_variant():
                continue
            for nf, counts in self.COUNTS.items():
                ly = db.Layout()
                ly.dbu = 0.001
                top = ly.create_cell("t")
                params = dict(cell.pcell_parameters_by_name(), nf=nf)
                made = ly.create_cell(cell.basic_name(), cell.library().name(), params)
                i = top.insert(db.DCellInstArray(made.cell_index(), db.DTrans()))
                found = terminals.mos_terminals(ly, i, "X", T)
                names = "".join(t.name for t in found)
                self.assertEqual((names.count("D"), names.count("G"), names.count("S"), names.count("B")),
                                 counts, (cell.basic_name(), nf, names))
                ring = next(t for t in found if t.name == "B")
                self.assertTrue(all(t.box.inside(ring.box) for t in found if t.name != "B"))

    def cautions(self):
        """The devices an import names as having a problem in the PDK's cell."""
        import klayout.db as db

        from klayout_tools.schematic import importer
        ly = db.Layout()
        ly.dbu = 0.001
        rep, _ = importer.import_file(ly, ly.create_cell("t"), self.spice, self.PDK)
        return rep["cautions"]


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestExtendedSky130(_Extended, unittest.TestCase):
    """The p-channel cell's drain lies in the substrate (upstream finding 43), so it is on ground here. The KLayout deck
    doesn't know these devices (finding 24)."""
    PDK, COUNTS = "sky130A", {1: (1, 1, 1, 1), 2: (2, 2, 2, 1), 3: (3, 3, 3, 1)}

    def test_routed_and_connected(self):
        from klayout_tools.schematic import check
        self.assertEqual(self.failed, [])
        self.assertEqual([r.violations for r in self.routes if r.violations], [])
        r = check.check(self.ly, self.top, self.sc, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(set(self.cautions()), {"XM2"})

    @unittest.skipUnless(HAVE_NETGEN, "needs netgen")
    def test_lvs(self):
        text = EXTENDED[self.PDK]
        self.assertTrue(self.lvs(text, "same"))
        self.assertFalse(self.lvs(text.replace("D1 G S1 VSS", "S1 G D1 VSS"), "swapped"))
        self.assertFalse(self.lvs(text.replace(" m=2", ""), "one_less"))

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        work = [os.path.join(self.work, n) for n in ("drc", "mdrc")]
        for d in work:
            os.makedirs(d)
        self.assertEqual(verify.klayout_drc(self.gds, "t", work[0], self.PDK), {})
        got = verify.magic_drc(self.gds, "t", work[1], pdk=self.PDK)
        self.assertEqual(set(got) - {"nwell.8"}, set(), got)                # nwell.8: the p-channel cell's own


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestExtendedGf180(_Extended, unittest.TestCase):
    """Magic's cells have no contacts on the drain and fail both DRC decks on their own (upstream finding 44): Route all
    says that the drain can't be reached, and wires the rest."""
    PDK, COUNTS = "gf180mcuD", {1: (1, 1, 1, 1), 2: (2, 2, 1, 1), 3: (2, 3, 2, 1)}

    def test_only_the_drain_stays_open(self):
        self.assertLessEqual({n for n, _ in self.failed}, {"D1"})
        self.assertEqual([r.violations for r in self.routes if r.violations], [])
        self.assertLessEqual({"G", "S1", "VSS"}, {r.net for r in self.routes})
        self.assertEqual(set(self.cautions()), {"M1#1", "M1#2", "M2"})


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180(_Devices, unittest.TestCase):
    PDK, TEXT = "gf180mcuD", GF180
    LABELS = {"XQ1": ((34, 0), {"E": "E", "B": "B", "C": "C"}), "XQ2": ((34, 0), {"E": "E", "B": "B", "C": "C",
                                                                                 "S": "S"})}


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestMomSky130(unittest.TestCase):
    """A MOM capacitor's plates come from its C0 / C1 labels; it routes and is DRC-clean. (No LVS: neither engine
    matches one with this PDK's tooling.)"""

    def test_mom(self):
        from klayout_tools.verify import signoff as verify
        from klayout_tools.schematic import check, terminals
        os.environ.setdefault("KMP_PDKS", "sky130A")
        work = tempfile.mkdtemp(prefix="sdl_mom_")
        try:
            ly, top, sc, gds, _, routes, failed = _build("sky130A", MOM, work)
            T = pdk_rules.get("sky130A")
            plates = {t.name: t for t in terminals.terminals(ly, top, sc, T) if t.instance == "XC1"}
            self.assertEqual(sorted(plates), ["C0", "C1"])
            self.assertEqual({p.layer for p in plates.values()}, {"met2"})
            self.assertEqual(failed, [])
            self.assertEqual(sorted(r.net for r in routes), ["P", "Q"])
            r = check.check(ly, top, sc, T)
            self.assertTrue(r.clean, r.summary())
            os.makedirs(os.path.join(work, "drc"))
            self.assertEqual(verify.klayout_drc(gds, "t", os.path.join(work, "drc")), {})
        finally:
            shutil.rmtree(work, ignore_errors=True)



if __name__ == "__main__":
    unittest.main()
