"""Power ERC (roadmap PWR-5): latch-up distance and floating wells on drawn layouts, floating gates and SOA on
netlists with the constraint file's voltages.

    python3 -m unittest tests.power.test_erc
"""

import os
import unittest

from tests.power._util import HAVE_KLAYOUT


@unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
class TestLayout(unittest.TestCase):
    def setUp(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        self.db = db
        self.T = pdk_rules.get("sky130A")
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell("TOP")

    def box(self, layers, l, b, r, t):
        for name in layers:
            self.top.shapes(self.ly.layer(*self.T.layer(name))).insert(self.db.DBox(l, b, r, t))

    def run_erc(self):
        from klayout_tools.power import erc
        return erc.layout_checks(self.ly, self.top, self.T)

    def test_ndiff_to_ptap(self):
        self.box(("diff", "nsdm"), 0, 0, 1, 1)
        self.box(("tap", "psdm"), 17, 0, 18, 1)                 # 16 um away
        found = self.run_erc()
        self.assertEqual([c for c, _, _ in found], ["latch-up"])
        self.assertIn("LU.2", found[0][1])                      # n-diffusion; Magic's name for it
        self.top.clear()
        self.box(("diff", "nsdm"), 0, 0, 1, 1)
        self.box(("tap", "psdm"), 14, 0, 15, 1)                 # 13 um away
        self.assertEqual(self.run_erc(), [])

    def test_wells(self):
        self.box(("nwell",), -5, -5, 5, 5)
        self.box(("diff", "psdm"), 0, 0, 1, 1)
        found = sorted(c for c, _, _ in self.run_erc())
        self.assertEqual(found, ["floating well", "latch-up"])
        self.box(("nwell",), 10, -5, 20, 5)                      # an n-tap in another well does not count
        self.box(("tap", "nsdm"), 12, 0, 13, 1)
        self.assertIn("latch-up", [c for c, _, _ in self.run_erc()])
        self.box(("tap", "nsdm"), 3, 0, 4, 1)
        self.assertEqual(self.run_erc(), [])

    def test_reach_is_round_and_partial(self):
        """A tap 17 um away on the diagonal is too far; of a long diffusion only the far end is reported."""
        self.box(("diff", "nsdm"), 0, 0, 1, 1)
        self.box(("tap", "psdm"), 13, 13, 14, 14)
        self.assertEqual([c for c, _, _ in self.run_erc()], ["latch-up"])
        self.top.clear()
        self.box(("diff", "nsdm"), 0, 0, 8, 1)
        self.box(("tap", "psdm"), 18, 0, 19, 1)
        self.assertEqual([str(b) for _, _, b in self.run_erc()], ["(0,0;3,1)"])

    def ring(self, l, b, r, t, w):
        for box in ((l, b, r, b + w), (l, t - w, r, t), (l, b, l + w, t), (r - w, b, r, t)):
            self.box(("nwell",), *box)

    def test_a_tap_does_not_reach_across_a_well(self):
        """Behind an n-well ring, outside a deep n-well, or around the bend of an n-well longer than the limit (Magic:
        LU.2, LU.2.1 and LU.3 on the same shapes)."""
        self.box(("diff", "nsdm"), 0, 0, 1, 1)
        self.ring(-3, -3, 5, 5, 1.5)
        self.box(("tap", "nsdm"), -2.5, 0, -2, 1)
        self.box(("tap", "psdm"), 8, 0, 9, 1)
        self.assertEqual([m[:4] for _, m, _ in self.run_erc()], ["LU.2"])
        self.top.clear()
        self.box(("diff", "nsdm"), 0, 0, 1, 1)
        self.ring(-4, -4, 6, 6, 2)
        self.box(("dnwell",), -3.5, -3.5, 5.5, 5.5)
        self.box(("tap", "nsdm"), -3.5, 0, -2.5, 1)
        self.box(("tap", "psdm"), 9, 0, 10, 1)
        self.assertEqual([m for _, m, _ in self.run_erc()],
                         ["LU.2: n-diffusion further than 15 um from a p-tap in its isolated p-well"])
        self.box(("tap", "psdm"), 2, 0, 3, 1)                    # one inside
        self.assertEqual(self.run_erc(), [])
        self.top.clear()
        for box in ((0, 0, 2, 12), (0, 10, 12, 12), (10, 0, 12, 12)):
            self.box(("nwell",), *box)
        self.box(("diff", "psdm"), 0.5, 0.5, 1.5, 1.5)
        self.box(("tap", "nsdm"), 10.5, 0.5, 11.5, 1.5)
        self.assertEqual([m[:4] for _, m, _ in self.run_erc()], ["LU.3"])

    def test_gf180_substrate_tap_reaches_across_an_nwell(self):
        """gf180mcuD's DF.14 measures a p-tap's distance straight: an n-well strip between it and the n-diffusion,
        longer than the limit, does not make it too far (the deck passes this layout)."""
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import erc
        self.T = pdk_rules.get("gf180mcuD")
        self.box(("comp", "nplus"), 0, 0, 1, 1)
        self.box(("nwell",), 4, -60, 8, 60)
        self.box(("comp", "nplus"), 5, 0, 6, 1)                 # the strip's n-tap
        self.box(("comp", "pplus"), 12, 0, 13, 1)               # 11 um straight, over 60 um around
        self.assertEqual(erc.layout_checks(self.ly, self.top, self.T), [])
        self.top.clear()
        self.box(("comp", "nplus"), 0, 0, 1, 1)
        self.box(("comp", "pplus"), 23, 0, 24, 1)               # 22 um: too far
        self.assertEqual([m[:8] for _, m, _ in erc.layout_checks(self.ly, self.top, self.T)], ["DF.14_LV"])


COMP = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "gf180mcuD", "libs.tech", "klayout", "tech", "drc",
                    "testing", "unit", "comp")


@unittest.skipUnless(HAVE_KLAYOUT and os.path.isfile(COMP + ".gds"), "needs klayout and gf180mcuD's DRC test layouts")
class TestGf180Deck(unittest.TestCase):
    def test_against_the_decks_own_test_layout(self):
        """Every DF.13 and DF.14 error the PDK expects on its test layout is found. What is found beside them is one end
        of a longer diffusion: the deck passes a diffusion when any part of it is near enough."""
        import klayout.db as db
        import klayout.rdb as rdb

        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import erc
        ly = db.Layout()
        ly.read(COMP + ".gds")
        top, table = ly.top_cell(), pdk_rules.get("gf180mcuD")
        found = erc.layout_checks(ly, top, table)
        pieces = erc._diffusions(ly, top, table)
        expected = rdb.ReportDatabase("")
        expected.load(COMP + ".lyrdb")
        rules = {c.name(): [v.polygon().bbox() for i in expected.each_item_per_category(c.rdb_id())
                            for v in i.each_value()]
                 for c in expected.each_category() if c.name()[:5] in ("DF.13", "DF.14")}
        self.assertEqual(sorted(rules), ["DF.13_LV", "DF.13_MV", "DF.14_LV", "DF.14_MV"])
        for rule, want in rules.items():
            mine = [b for _, m, b in found if m.startswith(rule + ":")]
            self.assertGreater(len(want), 40, rule)
            self.assertEqual([str(b) for b in want if not any(b.touches(m) for m in mine)], [], rule)
            kind = pieces["pdiff" if "DF.13" in rule else "ndiff"].merged()
            for box in mine:
                if not any(box.touches(b) for b in want):
                    whole = kind.interacting(db.Region(box.to_itype(ly.dbu)))
                    self.assertGreater(whole.bbox().to_dtype(ly.dbu).area(), box.area(), (rule, str(box)))


@unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
class TestNetlist(unittest.TestCase):
    NET = """.subckt t IN OUT VDD VSS
XM1 OUT IN VSS VSS sky130_fd_pr__nfet_01v8 W=1 L=0.15
XM2 OUT IN VDD VDD sky130_fd_pr__pfet_01v8 W=1 L=0.15
XM3 X FLOAT VSS VSS sky130_fd_pr__nfet_g5v0d10v5 W=1 L=0.5
.ends
"""

    def checks(self, voltages):
        from klayout_tools.power import erc
        from klayout_tools.schematic import constraints, netlist
        classes = {"v%d" % i: {"nets": [n], "voltage": v} for i, (n, v) in enumerate(voltages.items())}
        c = constraints.from_dict({"net_classes": classes}) if voltages else None
        return erc.netlist_checks(netlist.read(self.NET, "t"), c)

    def test_floating_gate(self):
        found = self.checks({})
        self.assertEqual([m for c, m, _ in found if c == "floating gate"],
                         ["net FLOAT reaches only gates and is not a port"])

    def test_soa(self):
        found = self.checks({"VDD": 3.3, "VSS": 0.0, "OUT": 3.3, "IN": 0.0})
        text = "\n".join(m for c, m, _ in found if c == "SOA")
        self.assertIn("XM1 (nfet_01v8): |Vds| 3.3 V over its 1.95 V", text)
        self.assertIn("XM2 (pfet_01v8): |Vgs| 3.3 V over its 1.95 V", text)
        ok = self.checks({"VDD": 1.8, "VSS": 0.0, "OUT": 1.8, "IN": 0.0})
        self.assertEqual([m for c, m, _ in ok if c == "SOA" and "over" in m], [])

    def test_worst_case(self):
        found = self.checks({"VDD": 3.3, "VSS": 0.0})
        worst = [m for c, m, _ in found if c == "SOA (worst case)"]
        self.assertTrue(any(m.startswith("XM1 (nfet_01v8): |Vds| may reach 3.3 V") for m in worst), worst)
        self.assertFalse(any(m.startswith("XM3") for m in worst), worst)     # the 10.5 V device takes it
        self.assertTrue(any("nets without a voltage" in m for _, m, _ in found))

    def test_ratings(self):
        from klayout_tools.power import erc
        self.assertEqual(erc.rating("sky130_fd_pr__pfet_g5v0d16v0")["ds"], 16.0)
        self.assertEqual(erc.rating("nfet_01v8_lvt")["gs"], 1.95)
        self.assertIsNone(erc.rating("sky130_fd_pr__res_xhigh_po"))

    def test_16v_nfet_and_unrated_devices(self):
        """PWR-5: nfet_g5v0d16v0 had no rating and so no SOA check; it now has the 11V/16V NMOS limits of
        SkyWater's documentation. gf180mcuD's FETs have no published operating limits: each is reported as
        unchecked, never passed silently."""
        from klayout_tools.power import erc
        from klayout_tools.schematic import constraints, netlist
        self.assertEqual(erc.rating("sky130_fd_pr__nfet_g5v0d16v0"), {"gs": 5.5, "ds": 16.0, "gd": 16.0, "bs": 2.0})
        self.assertEqual(erc.rating("pfet_g5v0d16v0")["bs"], 2.0)
        for m in ("nfet_03v3", "pfet_03v3", "nfet_05v0", "pfet_05v0", "nfet_06v0"):
            self.assertIsNone(erc.rating(m), m)
        net = (".subckt t D G VSS\nXM1 D G VSS VSS sky130_fd_pr__nfet_g5v0d16v0 W=5 L=1.06\n"
               "XM2 D G VSS VSS nfet_03v3 W=1 L=0.28\n.ends\n")
        c = constraints.from_dict({"net_classes": {"a": {"nets": ["D"], "voltage": 18.0},
                                                   "b": {"nets": ["G"], "voltage": 5.0},
                                                   "c": {"nets": ["VSS"], "voltage": 0.0}}})
        soa = [m for k, m, _ in erc.netlist_checks(netlist.read(net, "t"), c) if k == "SOA"]
        self.assertTrue(any(m.startswith("XM1 (nfet_g5v0d16v0): |Vds| 18 V over its 16 V") for m in soa), soa)
        self.assertIn("XM2: no rating for nfet_03v3, its voltages are not checked", soa)


if __name__ == "__main__":
    unittest.main()
