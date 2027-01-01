"""The metallised multi-finger FET (klayout_power_pcells.finger, the
PWR_FINGER PCell): DRC-clean in the KLayout deck and Magic, matching one
device of W in both LVS engines (gate pad and labels), and a metal
resistance that behaves. Tiles (Magic cells side by side sharing their ring's
side runners): clean and matching as one device, and chosen automatically to
keep every diffusion within the latch-up distance of a tap.

    python3 -m unittest tests.power.test_finger
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC  # noqa: F401  (paths, temp cache)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestFinger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        kmp.register("sky130A")
        cls.work = tempfile.mkdtemp(prefix="finger_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_drc_clean(self):
        from klayout_tools.power import finger
        from klayout_tools.verify import signoff as verify
        for name, kw in (("f40", {"W": 40}), ("f40m3", {"W": 40, "bus_metals": ("met2", "met3"), "bus_w": 3.0}),
                         ("p20", {"device": "pfet_01v8", "W": 20, "w_finger": 4.0, "l": 0.35})):
            with self.subTest(name):
                f = finger.build(**kw)
                gds = os.path.join(self.work, name + ".gds")
                f.layout.write(gds)
                w = os.path.join(self.work, name)
                os.makedirs(w, exist_ok=True)
                self.assertEqual(verify.klayout_drc(gds, "FINGER", w), {})
                self.assertEqual(verify.magic_drc(gds, "FINGER", w), {})

    def test_lvs(self):
        from klayout_tools.power import finger
        from klayout_tools.verify import signoff as verify
        for name, kw in (("n18", {"W": 40}), ("n5v", {"device": "nfet_g5v0d10v5", "W": 30, "l": 0.5}),
                         ("p18m3", {"device": "pfet_01v8", "W": 60, "w_finger": 6.0, "bus_metals": ("met2", "met3")})):
            with self.subTest(name):
                kw = dict({"device": "nfet_01v8", "l": 0.15}, **kw)
                f = finger.build(**kw)
                gds = os.path.join(self.work, name + "_lvs.gds")
                f.layout.write(gds)
                w = os.path.join(self.work, name + "_lvs")
                os.makedirs(w, exist_ok=True)
                model = "sky130_fd_pr__" + kw["device"]
                spice, _ = verify.extract(gds, "FINGER", w)
                ok, text = verify.netgen_lvs(spice, "FINGER", model, kw["W"], kw["l"], w, body="B")
                self.assertTrue(ok, text[-1500:])
                ref = os.path.join(w, "ref.spice")
                with open(ref, "w") as fh:
                    fh.write(".subckt FINGER S D G B\nXM1 D G S B %s W=%g L=%g\n.ends\n" % (model, kw["W"], kw["l"]))
                ok, info = verify.klayout_lvs(gds, "FINGER", ref, os.path.join(w, "kl"))
                self.assertTrue(ok, info["circuits"])

    def _verify(self, f, name, W, device="nfet_01v8", l=0.15, klayout_lvs=True):
        from klayout_tools.verify import signoff as verify
        gds = os.path.join(self.work, name + ".gds")
        f.layout.write(gds)
        w = os.path.join(self.work, name)
        os.makedirs(w, exist_ok=True)
        self.assertEqual(verify.klayout_drc(gds, "FINGER", w), {})
        self.assertEqual(verify.magic_drc(gds, "FINGER", w), {})
        model = "sky130_fd_pr__" + device
        spice, _ = verify.extract(gds, "FINGER", w)
        ok, text = verify.netgen_lvs(spice, "FINGER", model, W, l, w, body="B")
        self.assertTrue(ok, text[-1500:])
        if klayout_lvs:
            ref = os.path.join(w, "ref.spice")
            with open(ref, "w") as fh:
                fh.write(".subckt FINGER S D G B\nXM1 D G S B %s W=%g L=%g\n.ends\n" % (model, W, l))
            ok, info = verify.klayout_lvs(gds, "FINGER", ref, os.path.join(w, "kl"))
            self.assertTrue(ok, info["circuits"])

    def test_tiles(self):
        """Three tiles of four fingers, rings overlapping on the shared runners: one device of W."""
        from klayout_tools.power import finger
        f = finger.build("nfet_01v8", W=60, w_finger=5.0, tiles=3)
        self.assertEqual((f.tiles, f.nf), (3, 12))
        one = finger.build("nfet_01v8", W=60, w_finger=5.0, tiles=1)
        self.assertLess(f.tap_um, one.tap_um)                   # the runners bring the taps closer
        self._verify(f, "tiles3", 60)

    def test_auto_tiles(self):
        """Tall fingers on a wide device: one cell leaves the middle ~20 um from a tap (LU.2: 15 um); automatic
        tiling splits it so every diffusion is within the limit, still one device of W. Short fingers stay one
        tile (the ring's top and bottom are near enough)."""
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import finger
        limit = pdk_rules.get("sky130A").um("lu_max")
        one = finger.build("nfet_01v8", W=3200, w_finger=40.0, tiles=1)
        self.assertGreater(one.tap_um, limit)
        auto = finger.build("nfet_01v8", W=3200, w_finger=40.0, tiles=0)
        self.assertGreater(auto.tiles, 1)
        self.assertLessEqual(auto.tap_um, limit)
        self.assertAlmostEqual(auto.W, 3200)
        self._verify(auto, "tiles_auto", 3200, klayout_lvs=False)
        short = finger.build("nfet_01v8", W=1000, w_finger=5.0, tiles=0)
        self.assertEqual(short.tiles, 1)
        self.assertLessEqual(short.tap_um, limit)

    def test_size_without_drawing(self):
        """``size`` says what ``build`` draws: fingers, tiles and the bounding box, for both tilings and the grid."""
        from klayout_tools.power import finger
        for dev, W, wf, l, rows, grid in (("nfet_01v8", 100, 5.0, 0.15, 1, 0.0), ("pfet_01v8", 60, 4.0, 0.35, 3, 0.0),
                                          ("nfet_g5v0d10v5", 620, 10.0, 0.5, 2, 2.0),
                                          ("nfet_01v8", 3, 1.0, 0.15, 1, 0.0), ("nfet_01v8", 3200, 40.0, 0.15, 1, 0.0),
                                          ("nfet_01v8", 2300, 5.0, 0.15, 1, 0.0)):
            with self.subTest(device=dev, W=W):
                s = finger.size(dev, W, wf, l, rows)
                f = finger.build(dev, W=W, w_finger=wf, l=l, rows=rows, grid_w=grid, tiles=0)
                self.assertEqual((s["nf"], s["tiles"], s["rows"]), (f.nf, f.tiles, f.rows))
                self.assertAlmostEqual(s["w_finger"], f.w_finger)
                self.assertAlmostEqual(s["bbox_um"][0], f.bbox.width(), places=3)
                self.assertAlmostEqual(s["bbox_um"][1], f.bbox.height(), places=3)
        with self.assertRaisesRegex(ValueError, "fingers of"):
            finger.size("nfet_01v8", 3, 0.2, 0.15)

    def test_rows_and_grid(self):
        """S-18: three rows of two tiles under a met3/met4 grid is still one device of W, clean in both decks."""
        from klayout_tools.power import finger
        f = finger.build("nfet_01v8", W=120, w_finger=5.0, rows=3, tiles=2, grid_w=1.0)
        self.assertEqual((f.rows, f.tiles, f.nf), (3, 2, 24))
        self._verify(f, "rows_grid", 120)

    def test_grid_at_its_minimum_is_connected(self):
        """PWR-14: grid stripes narrower than a via3 with its enclosure were drawn without via2 or via3 (floating
        met3) and 0.3 um failed a float comparison. The minimum is now the via fit (0.385 um on sky130A), refused
        below it by the generator and the PCell's check, and at it every met3 stripe takes its via2 and via3 and
        every met4 stripe its via3; clean in both decks, one device of W."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import finger
        from klayout_tools.power.finger_pcell import check
        gmin = finger.grid_w_min(pdk_rules.get("sky130A"))
        self.assertAlmostEqual(gmin, 0.385)
        v = dict(device="nfet_01v8", W=40.0, w_finger=5.0, L=0.0, bus_w=2.0, bus_metals="met2",
                 body_to_source=False, tiles=1, rows=2)
        for w in (0.3, 0.35, 0.38):
            with self.subTest(w):
                self.assertIn("grid", check(dict(v, grid_w=w)))
                with self.assertRaises(ValueError):
                    finger.build("nfet_01v8", W=40, w_finger=5.0, rows=2, grid_w=w)
        self.assertIsNone(check(dict(v, grid_w=gmin)))
        self.assertIsNone(check(dict(v, grid_w=finger.GRID_W_MAX)))
        f = finger.build("nfet_01v8", W=40, w_finger=5.0, rows=2, grid_w=gmin)
        ring = db.Region(f.regions["li"].bbox())
        m3 = (f.regions["met3"] & ring).merged()
        m4 = (f.regions["met4"] & ring).merged()
        self.assertGreaterEqual(m3.count(), 2)
        for p in m3.each():
            stripe = db.Region(p)
            self.assertFalse((f.regions["via2"] & stripe).is_empty(), "met3 stripe without via2 at %s" % p.bbox())
            self.assertFalse((f.regions["via3"] & stripe).is_empty(), "met3 stripe without via3 at %s" % p.bbox())
        for p in m4.each():
            self.assertFalse((f.regions["via3"] & db.Region(p)).is_empty(), "met4 stripe without via3")
        self._verify(f, "grid_min", 40)

    def test_tiles_keep_the_minimum_finger(self):
        """PWR-14: rounding the fingers up to a multiple of the tiles made them narrower than the device allows
        (W 1.26 um in 0.42 um fingers over 2 tiles: 4 fingers of 0.315 um, which Magic widened to 0.42, so the
        device drawn wasn't the one reported). Refused by the generator and the PCell's check, also when the tiles
        are automatic; the same W in one tile is still drawn."""
        from klayout_tools.power import finger
        from klayout_tools.power.finger_pcell import check
        v = dict(device="nfet_01v8", W=1.26, w_finger=0.42, L=0.0, bus_w=2.0, bus_metals="met2",
                 body_to_source=False, tiles=2, rows=1, grid_w=0.0)
        self.assertIn("at least 0.420", check(v))
        with self.assertRaisesRegex(ValueError, "at least 0.420"):
            finger.build("nfet_01v8", W=1.26, w_finger=0.42, tiles=2)
        with self.assertRaisesRegex(ValueError, "at least 0.420"):
            finger.build("nfet_01v8", W=0.42 * 401, w_finger=0.42, tiles=0)     # 2 automatic tiles of 201
        self.assertIsNone(check(dict(v, tiles=1)))
        f = finger.build("nfet_01v8", W=1.26, w_finger=0.42, tiles=1)
        self.assertEqual(f.nf, 3)
        self.assertAlmostEqual(f.w_finger, 0.42)

    def test_rows_cut_gate_resistance(self):
        """Fingers 100 um long fed from one end against the same fingers in five rows of 20 um, each with its own
        gate bar: the gate's R_eq falls about with the square of the rows (1096 to 54 ohm at W 1000)."""
        from klayout_tools.power.analysis import gate
        one = gate.finger_delay("nfet_01v8", W=400, w_finger=100.0, pixel=0.1)
        five = gate.finger_delay("nfet_01v8", W=400, w_finger=20.0, rows=5, pixel=0.1)
        self.assertAlmostEqual(one["C_gate_pF"], five["C_gate_pF"], delta=0.05 * one["C_gate_pF"])
        self.assertLess(five["R_eq_ohm"] * 10, one["R_eq_ohm"])

    def test_grid_cuts_metal(self):
        """The grid takes a long finger's current off its met2 within a few um: the metal resistance of a W 400
        device with four rows of 20 um falls to under a third."""
        from klayout_tools.power import finger
        plain = finger.ron_metal(finger.build("nfet_01v8", W=400, w_finger=20.0, rows=4,
                                              bus_metals=("met2", "met3")))
        grid = finger.ron_metal(finger.build("nfet_01v8", W=400, w_finger=20.0, rows=4, grid_w=2.0))
        self.assertLess(grid["R_metal"] * 3, plain["R_metal"])

    def test_body_to_source(self):
        from klayout_tools.power import finger
        from klayout_tools.verify import signoff as verify
        f = finger.build("pfet_01v8", W=40, bus_metals=("met2", "met3"), body_to_source=True)
        gds = os.path.join(self.work, "tie.gds")
        f.layout.write(gds)
        w = os.path.join(self.work, "tie")
        os.makedirs(w, exist_ok=True)
        self.assertEqual(verify.klayout_drc(gds, "FINGER", w), {})
        self.assertEqual(verify.magic_drc(gds, "FINGER", w), {})
        spice, _ = verify.extract(gds, "FINGER", w)
        ok, text = verify.netgen_lvs(spice, "FINGER", "sky130_fd_pr__pfet_01v8", 40, 0.15, w, body="S")
        self.assertTrue(ok, text[-1500:])

    def test_pcell(self):
        import klayout.db as db
        from klayout_tools.power import pcell
        self.assertIsNotNone(pcell.register())
        ly = db.Layout()
        ly.dbu = 0.001
        good = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "pfet_01v8", "W": 40.0, "w_finger": 5.0})
        texts = lambda c: [s.text.string for s in c.shapes(ly.layer(255, 0)).each() if s.is_text()]  # noqa: E731
        self.assertEqual(texts(good), [])
        self.assertGreater(good.dbbox().width(), 4.0)
        tiled = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "nfet_01v8", "W": 60.0, "tiles": 3})
        self.assertEqual(texts(tiled), [])
        many = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "nfet_01v8", "W": 5000.0, "w_finger": 5.0,
                                                              "tiles": 1})
        self.assertTrue(texts(many) and "per tile" in texts(many)[0], texts(many))
        rows = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "nfet_01v8", "W": 120.0, "w_finger": 10.0,
                                                              "rows": 3, "grid_w": 1.0})
        self.assertEqual(texts(rows), [])
        wide = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "nfet_01v8", "W": 40.0, "grid_w": 4.0})
        self.assertTrue(texts(wide) and "grid" in texts(wide)[0], texts(wide))
        bad = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "nfet_g5v0d16v0", "W": 40.0})
        self.assertTrue(texts(bad) and "HW_FET" in texts(bad)[0], texts(bad))

    def test_result_line(self):
        """PWR-14: the form's result line (set in coerce_parameters_impl; KLayout drops parameters set while
        drawing) names the rows and the grid, and once the cell is drawn also its area and tap distance."""
        import klayout.db as db
        from klayout_tools.power import pcell
        lib = pcell.register()
        decl = lib.layout().pcell_declaration("PWR_FINGER")
        names = [p.name for p in decl.get_parameters()]
        given = {"device": "nfet_01v8", "W": 400.0, "w_finger": 20.0, "rows": 4, "grid_w": 2.0}
        values = [given.get(p.name, p.default) for p in decl.get_parameters()]
        ly = db.Layout()
        ly.dbu = 0.001

        def info():
            return decl.coerce_parameters(ly, values)[names.index("info")]
        self.assertTrue(info().startswith("20 fingers of 20.000 um and 4 rows, met3/met4 grid of 2 um, W 400.00 um, "
                                          "L 0.150 um"), info())
        self.assertTrue(info().endswith("(count before automatic tiling)"), info())    # tiles 0: not drawn yet
        ly.create_cell("PWR_FINGER", "sky130_tools", given)
        self.assertIn("um2 (W/area", info())
        self.assertIn("of a tap", info())

    def test_gate_rc(self):
        """PWR-2: the gate model meshes the finger's poly, contacts and gate bar from its pad. C_gate is W L C_ox
        (less the channel the 0.05 um mesh misses) and R_eq lands within 30 % of Magic's extresist, below it,
        as on HW_FET (extresist puts each device's gate at one node)."""
        import importlib.util
        from klayout_tools.power import finger
        from klayout_tools.power.analysis import gate
        from tests.power._util import REPO
        r = gate.finger_delay("nfet_01v8", W=40.0, w_finger=4.0)
        self.assertAlmostEqual(r["C_gate_pF"], 40.0 * 0.15 * gate.COX_FF_UM2 * 1e-3, delta=0.12 * 40 * 0.15 * 8.4e-3)
        self.assertLess(r["elmore_min_ps"], r["elmore_max_ps"])
        f = finger.build("nfet_01v8", W=40.0, w_finger=4.0)
        gds = os.path.join(self.work, "gate.gds")
        f.layout.write(gds)
        spec = importlib.util.spec_from_file_location("gate_resistance",
                                                      os.path.join(REPO, "tools", "power", "gate_resistance.py"))
        gr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gr)
        out = os.path.join(self.work, "extresist")
        os.makedirs(out, exist_ok=True)
        magic = gr.analyse(gr.extract(gds, "FINGER", "G", "sky130A", out), "G")
        self.assertEqual(magic["devices"], r["nf"])
        self.assertLess(r["R_eq_ohm"], magic["r_elmore"])
        self.assertGreater(r["R_eq_ohm"], 0.7 * magic["r_elmore"])

    def test_ron_with_diffusion(self):
        """PWR-1: with the source/drain diffusion and its contacts in the network (current entering at the gate
        edges), a small finger FET's S and D resistance is within 25 % of Magic's extresist from the devices'
        source/drain terminals to the pins (+12 % and +18 % on this one; see power-analysis.md for the spread
        and the large-W gap); the metal-only figure plus the contact estimate is below it."""
        import importlib.util
        from klayout_tools.power import finger
        from tests.power._util import REPO
        f = finger.build("nfet_01v8", W=40.0, w_finger=4.0)
        full = finger.ron_sd(f)
        metal = finger.ron_metal(f)
        gds = os.path.join(self.work, "ron_sd.gds")
        f.layout.write(gds)
        spec = importlib.util.spec_from_file_location("gate_resistance",
                                                      os.path.join(REPO, "tools", "power", "gate_resistance.py"))
        gr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gr)
        for net in ("S", "D"):
            out = os.path.join(self.work, "ex_" + net)
            os.makedirs(out, exist_ok=True)
            magic = gr.analyse(gr.extract(gds, "FINGER", net, "sky130A", out), net, "channel")["r_elmore"]
            with self.subTest(net):
                self.assertAlmostEqual(full["R_" + net], magic, delta=0.25 * magic)
                self.assertLess(metal["R_" + net] + metal["R_contacts"] / 2, full["R_" + net])

    def test_ron(self):
        from klayout_tools.power import finger
        f = finger.build("nfet_01v8", W=40)
        self.assertEqual(f.nf, 8)
        self.assertEqual((len(f.strips["S"]), len(f.strips["D"])), (4, 5))
        r = finger.ron_metal(f)
        self.assertGreater(r["R_S"], 0)
        self.assertGreater(r["R_D"], 0)
        # contacts: licon 185 ohm per cut, every strip's cuts in parallel, the net's strips in parallel
        self.assertAlmostEqual(r["R_contacts"], 5.95, delta=0.1)
        # twice the width, about half the metal and contact resistance
        r2 = finger.ron_metal(finger.build("nfet_01v8", W=80))
        self.assertLess(r2["R_contacts"], 0.6 * r["R_contacts"])
        self.assertLess(r2["R_metal"], 0.75 * r["R_metal"])
        # a met3 bus over the met2 one lowers the metal resistance
        r3 = finger.ron_metal(finger.build("nfet_01v8", W=80, bus_metals=("met2", "met3")))
        self.assertLessEqual(r3["R_metal"], r2["R_metal"] * 1.2)


if __name__ == "__main__":
    unittest.main()


PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF180 = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))


@unittest.skipUnless(HAVE_GF180, "needs klayout, Magic and gf180mcuD")
class TestFingerGf180(unittest.TestCase):
    """PWR_FINGER on gf180mcuD (roadmap PWR-7): DRC-clean in gf180mcu.drc and Magic, one device of W in both
    LVS engines, for n and p devices at 3.3 V and 5 V and with metal2+metal3 buses."""

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        kmp.register("gf180mcuD")
        cls.work = tempfile.mkdtemp(prefix="finger_gf_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    CASES = (("n33", {"device": "nfet_03v3", "W": 20, "l": 0.28}),
             ("p33", {"device": "pfet_03v3", "W": 20, "l": 0.28}),
             ("n50", {"device": "nfet_05v0", "W": 20, "l": 0.6}),
             ("p50", {"device": "pfet_05v0", "W": 20, "l": 0.5}),
             ("n33m3", {"device": "nfet_03v3", "W": 40, "l": 0.28, "bus_metals": ("metal2", "metal3")}),
             ("p33t", {"device": "pfet_03v3", "W": 40, "l": 0.28, "bus_metals": ("metal2", "metal3"), "tie": True}),
             ("n33t", {"device": "nfet_03v3", "W": 20, "l": 0.28, "tie": True}),
             # the narrowest finger it draws (finger_w_min), and widths where Magic's last contact sits near the
             # gate pads (0.85: a contact dropped) or a drain finger near the gate jumper (1.05: the gate via moved)
             ("n33w72", {"device": "nfet_03v3", "W": 4.32, "l": 0.28, "wf": 0.72}),
             ("p33w72", {"device": "pfet_03v3", "W": 4.32, "l": 0.28, "wf": 0.72}),
             ("n50w72", {"device": "nfet_05v0", "W": 4.32, "l": 0.6, "wf": 0.72}),
             ("n33w85", {"device": "nfet_03v3", "W": 5.1, "l": 0.28, "wf": 0.85}),
             ("p33w105", {"device": "pfet_03v3", "W": 6.3, "l": 0.28, "wf": 1.05}))

    def test_clean_and_matching(self):
        from klayout_tools.power import finger
        from klayout_tools.verify import signoff as verify
        for name, kw in self.CASES:
            with self.subTest(name):
                tie = kw.get("tie", False)                   # body on the source: no B pin
                wf = kw.get("wf", 5.0)
                f = finger.build(kw["device"], W=kw["W"], w_finger=wf, l=kw["l"], pdk="gf180mcuD",
                                 bus_metals=kw.get("bus_metals", ("metal2",)), body_to_source=tie)
                self.assertEqual(f.nf, round(kw["W"] / wf))
                gds = os.path.join(self.work, name + ".gds")
                f.layout.write(gds)
                w = os.path.join(self.work, name)
                os.makedirs(w, exist_ok=True)
                self.assertEqual(verify.klayout_drc(gds, "FINGER", w, pdk="gf180mcuD"), {})
                self.assertEqual(verify.magic_drc(gds, "FINGER", w, pdk="gf180mcuD"), {})
                spice, _ = verify.extract(gds, "FINGER", w, pdk="gf180mcuD")
                ok, text = verify.netgen_lvs(spice, "FINGER", kw["device"], kw["W"], kw["l"], w, pdk="gf180mcuD",
                                             body="S" if tie else "B")
                self.assertTrue(ok, text[-1500:])
                self.assertNotIn("property errors", text.lower())
                ref = os.path.join(w, "ref.spice")
                with open(ref, "w") as fh:
                    fh.write(".subckt FINGER S D G%s\nM1 D G S %s %s L=%gu W=%gu\n.ends\n"
                             % ("" if tie else " B", "S" if tie else "B", kw["device"], kw["l"], kw["W"]))
                ok, info = verify.klayout_lvs(gds, "FINGER", ref, os.path.join(w, "kl"), pdk="gf180mcuD")
                self.assertTrue(ok, info["circuits"])

    def test_refuses_what_it_does_not_draw(self):
        from klayout_tools.power import finger
        with self.assertRaises(ValueError):
            finger.build("nfet_03v3", W=20, w_finger=5.0, l=0.28, pdk="gf180mcuD", tiles=3)

    def test_refuses_fingers_magic_cuts(self):
        """PWR-7: Magic's gf180 generator cuts nf when the fingers are tall (50 um fingers at L 0.28: 30 drawn of
        60 asked), and PWR_FINGER reported nf 60, W 3000 for a device of half that. Refused by the generator and
        the PCell's check with the most it draws; 30 fingers are drawn and counted; and the gate count after
        Magic draws catches a cut the rule-table estimate misses."""
        from unittest import mock
        from klayout_tools.power import finger
        from klayout_tools.power.finger_pcell import check
        v = dict(device="nfet_03v3", W=3000.0, w_finger=50.0, L=0.28, bus_w=2.0, bus_metals="metal2",
                 body_to_source=False, tiles=0, rows=1, grid_w=0.0)
        self.assertIn("at most 30 fingers", check(v, "gf180mcuD"))
        self.assertIsNone(check(dict(v, W=1500.0), "gf180mcuD"))
        with self.assertRaisesRegex(ValueError, "at most 30 fingers"):
            finger.build("nfet_03v3", W=3000, w_finger=50.0, l=0.28, pdk="gf180mcuD")
        with mock.patch.object(finger, "gf180_max_nf", return_value=None):
            with self.assertRaisesRegex(ValueError, "Magic drew 30 fingers"):
                finger.build("nfet_03v3", W=3000, w_finger=50.0, l=0.28, pdk="gf180mcuD")
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.verify import signoff as verify
        f = finger.build("nfet_03v3", W=1500, w_finger=50.0, l=0.28, pdk="gf180mcuD")
        self.assertEqual(f.nf, 30)
        self.assertEqual(finger._gates(f.layout, f.top, pdk_rules.get("gf180mcuD")), (30, {50.0}))
        gds = os.path.join(self.work, "tall.gds")
        f.layout.write(gds)
        w = os.path.join(self.work, "tall")
        os.makedirs(w, exist_ok=True)
        self.assertEqual(verify.klayout_drc(gds, "FINGER", w, pdk="gf180mcuD"), {})
        self.assertEqual(verify.magic_drc(gds, "FINGER", w, pdk="gf180mcuD"), {})

    @unittest.skipUnless(shutil.which("ngspice"), "needs ngspice")
    def test_point(self):
        # Ron and Ron x Qg on gf180mcuD: gf180's sheet and contact resistances (no li: the strips' current enters
        # at metal1 over the contacts), the channel at 3.3 V
        from klayout_tools.power import finger
        p = finger.point("nfet_03v3", W=40.0, l=0.28, bus_metals=("metal2", "metal3"), pdk="gf180mcuD")
        self.assertEqual((p["pdk"], p["vgs"]), ("gf180mcuD", 3.3))
        self.assertAlmostEqual(p["Ron"], p["R_ch"] + p["R_metal"] + p["R_contacts"], places=9)
        self.assertAlmostEqual(p["Ron_Qg_mohm_nC"], p["Ron"] * 1e3 * p["Qg_nC"], places=9)
        self.assertTrue(0 < p["R_metal"] < 3.0, p["R_metal"])
        # 16 strips of about 20 contacts at 6.3 ohm, each carrying 1/8 of its net's current: about 0.3 ohm
        self.assertTrue(0.1 < p["R_contacts"] < 1.0, p["R_contacts"])
        self.assertGreater(p["R_ch"], 10 * p["R_metal"])

    def test_pcell(self):
        import klayout.db as db
        from klayout_tools import libraries
        libraries.register(["gf180mcuD"])
        ly = db.Layout()
        ly.dbu = 0.001
        name = libraries.NAMES["gf180mcuD"]
        good = ly.create_cell("PWR_FINGER", name, {"device": "pfet_03v3", "W": 20.0, "w_finger": 5.0})
        texts = lambda c: [s.text.string for s in c.shapes(ly.layer(255, 0)).each() if s.is_text()]  # noqa: E731
        self.assertEqual(texts(good), [])
        self.assertGreater(good.dbbox().width(), 4.0)
        for bad in ({"device": "nfet_03v3", "tiles": 3}, {"device": "nfet_03v3", "L": 0.1},
                    {"device": "nfet_03v3", "w_finger": 0.7}, {"device": "nfet_05v0", "w_finger": 0.3},
                    {"device": "nfet_03v3", "rows": 2}, {"device": "nfet_03v3", "grid_w": 1.0}):
            with self.subTest(bad):
                cell = ly.create_cell("PWR_FINGER", name, dict({"W": 20.0, "w_finger": 5.0}, **bad))
                self.assertTrue(any(t.startswith("HW_ERROR PWR_FINGER") for t in texts(cell)))
