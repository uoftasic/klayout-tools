"""Abutment of Magic's MOS cells (roadmap PLC-3 stage A, ``schematic.abut``), sky130A.

* A series stack at L 0.35 (one finger each) abutted on its middle net; a mirror pair with two fingers each
  abutted on the common source (both swapped so their end strips are the source). Each is then routed and is
  clean in the KLayout deck and Magic apart from what the same cells show unabutted (no taps: LU.2; small
  gate-pad metal: m1.6), and matches in KLayout LVS and netgen.
* A one-finger pair at the minimum L is refused: the facing gate contacts would break poly spacing.
* Chain lines up three devices of a stack given in any order into one row with no break.
* A device moved or widened afterwards shows as a broken abutment, also in the check.
* A p-channel mirror (DRC only: no n-well tap), and the same three pairs on gf180mcuD, where Magic's n+ leaves a
  notch beside the shared strip that abut fills. "Clean" means nothing beyond what the decks show before
  abutment and on the routes to the bare gate pads.

    python3 -m unittest tests.schematic.test_abut      (about two minutes)
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC

# beside what the same cells show before abutment (no taps, guard=0: LU.2, nwell.4 ...; gf180mcuD at L 0.28:
# metal1 corners closer than 0.23 um, M1.2a), the gate pads with no room to grow to the minimum area
ROUTED = {"sky130A": {"m1.6", "met1.6"}, "gf180mcuD": set()}

STACK = """.subckt t Y G VSS
XM1 X G VSS SUB sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
XM2 Y G X SUB sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
.ends
"""
MIRROR = """.subckt t G Y VSS
XM1 G G VSS SUB sky130_fd_pr__nfet_01v8 L=0.15 W=4 nf=2
XM2 Y G VSS SUB sky130_fd_pr__nfet_01v8 L=0.15 W=4 nf=2
.ends
"""
MIRROR_P = MIRROR.replace("nfet", "pfet").replace("VSS", "VDD").replace(" SUB ", " VDD ")
SHORT = STACK.replace("L=0.35", "L=0.15")
CHAIN3 = """.subckt t Y G VSS
XM1 X1 G VSS SUB sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
XM2 X2 G X1 SUB sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
XM3 Y G X2 SUB sky130_fd_pr__nfet_01v8 L=0.35 W=1 nf=1
.ends
"""


def gf180(text):
    """A sky130A netlist of this file with gf180mcuD's 3.3 V devices, as M lines (the KLayout LVS deck reads those)."""
    for a, b in (("sky130_fd_pr__nfet_01v8", "nfet_03v3"), ("sky130_fd_pr__pfet_01v8", "pfet_03v3"), ("\nXM", "\nM"),
                 ("L=0.15", "L=0.28u"), ("L=0.35", "L=0.5u"), ("W=4 ", "W=4u "), ("W=1 ", "W=1u ")):
        text = text.replace(a, b)
    return text


class AbutCase(unittest.TestCase):
    """Building a small netlist's devices, and checking them after routing (``tests.route.test_snap`` too)."""

    def setUp(self):
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        kmp.register("sky130A")
        self.db = db
        self.T = pdk_rules.get("sky130A")
        self.work = tempfile.mkdtemp(prefix="abut_")

    def tearDown(self):
        if not os.environ.get("ABUT_KEEP"):
            shutil.rmtree(self.work, ignore_errors=True)

    def build(self, text, name, pdk="sky130A"):
        from klayout_tools.schematic import importer
        spice = os.path.join(self.work, name + ".spice")
        with open(spice, "w") as f:
            f.write(text)
        ly = self.db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("t")
        _, sc = importer.import_file(ly, top, spice, pdk)
        for inst in importer.instances_by_name(top).values():
            inst.change_pcell_parameters({"guard": 0})
        self.before = self.drc(ly, name + "_before", pdk)
        return ly, top, sc, spice

    def drc(self, ly, name, pdk):
        """The rule names both decks report on ``ly`` as it is."""
        from klayout_tools.verify import signoff
        gds = os.path.join(self.work, name + ".gds")
        ly.write(gds)
        w = os.path.join(self.work, name)
        os.makedirs(w, exist_ok=True)
        return {"klayout": set(signoff.klayout_drc(gds, "t", w, pdk)), "magic": set(signoff.magic_drc(gds, "t", w, pdk))}

    def signoff(self, ly, top, sc, spice, name, pdk="sky130A", lvs=True):
        """Routed, then both DRC decks (only the baseline) and, with ``lvs``, both LVS engines. The p-channel
        pairs have no n-well tap (guard=0), so their body is not VDD in the layout: DRC only. ``build`` has
        recorded what the decks show before abutment."""
        from klayout_tools import route as maze
        from klayout_tools.schematic import check
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.verify import signoff
        T = pdk_rules.get(pdk)
        _, failed = maze.route_opens(ly, top, sc, T)
        self.assertEqual(failed, [])
        maze.label_ports(maze.Router(ly, top, T), maze.net_terminals(ly, top, sc, T), sc["ports"])
        maze.fix_min_area(maze.Router(ly, top, T))
        self.assertTrue(check.check(ly, top, sc, T).clean)
        for deck, errors in self.drc(ly, name, pdk).items():
            self.assertLessEqual(errors, self.before[deck] | ROUTED[pdk], (deck, errors - self.before[deck]))
        if not lvs:
            return
        gds = os.path.join(self.work, name + ".gds")
        w = os.path.join(self.work, name)
        ok, info = signoff.klayout_lvs(gds, "t", spice, os.path.join(w, "kl"), pdk,
                                       substrate="SUB")
        self.assertTrue(ok, info["circuits"])
        os.makedirs(os.path.join(w, "ng"), exist_ok=True)
        ok, report = signoff.netgen_compare(gds, "t", spice, os.path.join(w, "ng"), pdk)
        with open(report) as f:
            text = f.read()
        self.assertTrue(ok, text[-1500:])
        self.assertNotIn("property errors", text)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestAbut(AbutCase):
    def test_stack(self):
        from klayout_tools.schematic import abut, check
        ly, top, sc, spice = self.build(STACK, "stack")
        rep = abut.abut(ly, top, sc, self.T, "XM1", "XM2")
        self.assertEqual((rep["net"], rep["swapped"]), ("X", []))
        res = check.check(ly, top, sc, self.T)
        self.assertNotIn("X", res.pairs)                  # one shared strip: nothing to route on X
        self.assertEqual(abut.records(top, sc), [["XM1", "D", "XM2", "S"]])
        self.assertNotIn(abut.KEY, sc)                    # on the instances, so an undo takes it back
        self.assertEqual(abut.broken(ly, top, sc, self.T), [])
        self.signoff(ly, top, sc, spice, "stack")

    def test_mirror_shares_its_source(self):
        from klayout_tools.core import props
        from klayout_tools.schematic import abut, importer
        ly, top, sc, spice = self.build(MIRROR, "mirror")
        rep = abut.abut(ly, top, sc, self.T, "XM1", "XM2")
        self.assertEqual(rep["net"], "VSS")
        self.assertEqual(sorted(rep["swapped"]), ["XM1", "XM2"])     # two fingers: drains at the ends until swapped
        insts = importer.instances_by_name(top)
        self.assertEqual({str(insts[n].property(props.MOS_SWAP)) for n in ("XM1", "XM2")}, {"1"})
        self.assertEqual(abut.broken(ly, top, sc, self.T), [])
        self.signoff(ly, top, sc, spice, "mirror")

    def test_pfet_mirror(self):
        from klayout_tools.schematic import abut
        ly, top, sc, spice = self.build(MIRROR_P, "mirror_p")
        self.assertEqual(abut.abut(ly, top, sc, self.T, "XM1", "XM2")["net"], "VDD")
        self.signoff(ly, top, sc, spice, "mirror_p", lvs=False)

    def test_short_one_finger_pair_is_refused(self):
        from klayout_tools.schematic import abut, importer
        ly, top, sc, _ = self.build(SHORT, "short")
        before = importer.instances_by_name(top)["XM2"].dbbox()
        with self.assertRaises(abut.AbutError) as e:
            abut.abut(ly, top, sc, self.T, "XM1", "XM2")
        self.assertIn("poly", str(e.exception))
        self.assertEqual(importer.instances_by_name(top)["XM2"].dbbox(), before)     # left where it was
        self.assertEqual(abut.records(top, sc), [])

    def test_chain_and_broken(self):
        from klayout_tools.schematic import abut, check, importer
        ly, top, sc, spice = self.build(CHAIN3, "chain")
        self.assertEqual(abut.order(ly, top, sc, self.T, ["XM2", "XM3", "XM1"]), [["XM1", "XM2", "XM3"]])
        rep = abut.chain(ly, top, sc, self.T, ["XM2", "XM3", "XM1"])
        self.assertEqual((rep["breaks"], rep["failed"]), (0, []))
        self.assertEqual([n for _, _, n in rep["abutted"]], ["X1", "X2"])
        res = check.check(ly, top, sc, self.T)
        self.assertFalse({"X1", "X2"} & set(res.pairs))
        self.assertEqual(abut.broken(ly, top, sc, self.T), [])
        self.signoff(ly, top, sc, spice, "chain")
        # moved apart, or widened: the record stays and shows as broken
        insts = importer.instances_by_name(top)
        insts["XM3"].dcplx_trans = self.db.DCplxTrans(self.db.DVector(0, 2)) * insts["XM3"].dcplx_trans
        self.assertEqual([(a, b) for a, b, _ in abut.broken(ly, top, sc, self.T)], [("XM2", "XM3")])
        self.assertEqual([(a, b) for a, b, _, _ in check.check(ly, top, sc, self.T).abutments], [("XM2", "XM3")])
        insts["XM3"].dcplx_trans = self.db.DCplxTrans(self.db.DVector(0, -2)) * insts["XM3"].dcplx_trans
        insts["XM1"].change_pcell_parameters({"w": 2})
        self.assertEqual([(a, b) for a, b, _ in abut.broken(ly, top, sc, self.T)], [("XM1", "XM2")])

    def test_gf180(self):
        """gf180mcuD: the same mirror pairs (two fingers, shared source) and stack (one finger, L 0.5). Magic's n+
        leaves a notch beside the shared strip: abut fills it (NP.2)."""
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.schematic import abut
        kmp.register("gf180mcuD")
        T = pdk_rules.get("gf180mcuD")
        cases = (("mirror", MIRROR, "VSS"), ("mirror_p", MIRROR_P, "VDD"), ("stack", STACK, "X"))
        for name, text, net in cases:
            with self.subTest(name):
                ly, top, sc, spice = self.build(gf180(text), "gf_" + name, "gf180mcuD")
                rep = abut.abut(ly, top, sc, T, "M1", "M2")
                self.assertEqual(rep["net"], net)
                if name == "mirror":
                    self.assertGreater(rep["filled"], 0)        # the n+ notch beside the shared strip
                self.signoff(ly, top, sc, spice, "gf_" + name, "gf180mcuD", lvs=name != "mirror_p")


if __name__ == "__main__":
    unittest.main()
