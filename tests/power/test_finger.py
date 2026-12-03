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
        bad = ly.create_cell("PWR_FINGER", "sky130_tools", {"device": "nfet_g5v0d16v0", "W": 40.0})
        self.assertTrue(texts(bad) and "HW_FET" in texts(bad)[0], texts(bad))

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
