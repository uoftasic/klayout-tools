"""The PDKs' own KLayout LVS decks on layouts built from this package's
PCells (roadmap Phase 0.4): verify.klayout_lvs on the PCell inverter of the
case suite (sky130A, gf180mcuD), on the routed CC_ARRAY diff pair,
separate-source pair and pfet mirror (sky130A), each with a negative control,
and on HW_FET (sky130A: 1.8 V and 5 V, body on S and on B; the deck has no
16 V LDMOS, so those extract to nothing).

    python3 -m unittest discover -s tests/lvs -t .

See docs/guide/lvs.md for the deck settings these tests pin down.
"""

import os
import shutil
import sys
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, PY  # noqa: F401  (sets KMP_PDKS and a temp cache)

if PY not in sys.path:
    sys.path.insert(0, PY)

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


def _have(pdk, *deck):
    return HAVE_KLAYOUT and shutil.which("magic") is not None and os.path.isfile(
        os.path.join(PDK_ROOT, pdk, "libs.tech", "klayout", *deck))


HAVE_SKY = _have("sky130A", "lvs", "sky130.lvs")
HAVE_GF = _have("gf180mcuD", "tech", "lvs", "gf180mcu.lvs")
CASE_MODULE = {"sky130A": "tests/cases/pdk_sky130a.py", "gf180mcuD": "tests/cases/pdk_gf180mcud.py"}


class _Work(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="kl_lvs_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def path(self, *parts):
        p = os.path.join(self.work, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p

    def dir(self, *parts):
        p = os.path.join(self.work, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    def write(self, name, text):
        p = self.path(name)
        with open(p, "w") as f:
            f.write(text)
        return p


class _Inverter(_Work):
    PDK = None

    def build(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        self.assertIsNotNone(kmp.register(self.PDK))
        from tests.kmp import helper
        mod = helper(CASE_MODULE[self.PDK])
        ly = db.Layout()
        ly.dbu = 0.001
        mod.pcell_inverter(db, ly)
        gds = self.path(self.PDK, "inv_pcell.gds")
        ly.write(gds)
        return gds, mod

    def lvs(self, gds, text, name):
        from klayout_tools.verify import signoff as verify
        sch = self.write(os.path.join(self.PDK, name + ".spice"), text)
        return verify.klayout_lvs(gds, "inv_pcell", sch, self.dir(self.PDK, name), pdk=self.PDK)


class TestGf180ResistorLines(unittest.TestCase):
    """xschem's gf180 poly resistors, rewritten as the deck extracts them (roadmap REF-2); no tools needed."""

    def test_rewrite(self):
        from klayout_tools.verify import signoff
        text = ("XRT FB VOUT VSS ppolyf_u_1k r_width=1e-6 r_length=20e-6\n"
                "M1 D G S B nfet_03v3 L=0.5u W=4u nf=2\n")
        out = signoff._for_deck(text, "gf180mcuD")
        self.assertIn("RRT FB VOUT VSS 20000 ppolyf_u_1k L=20u W=1u", out)
        self.assertIn("M1 D G S B nfet_03v3 L=0.5u W=4u nf=2", out)
        self.assertEqual(signoff._for_deck(text, "sky130A"), text)


class TestSky130ElementLetters(unittest.TestCase):
    """The sky130A deck picks the element from the letter after the X: a transistor named CP1 must not be read as a
    capacitor (found on a charge pump); no tools needed."""

    def test_rewrite(self):
        from klayout_tools.verify import signoff
        text = ("XCP1 VCTRL UPB CPP VDD sky130_fd_pr__pfet_01v8 L=0.5 W=2 nf=1 m=1\n"
                "XM1 D G S B sky130_fd_pr__nfet_01v8 L=0.15 W=1\n"
                "XFB P M B sky130_fd_pr__res_xhigh_po_0p35 L=20 mult=1\n"
                "XDA A K sky130_fd_pr__diode_pw2nd_05v5 area=1e12 perim=4e6\n"
                "x1 IN OUT VDD VSS dcell\n"
                "XINV A VSS VSS VDD VDD Y sky130_fd_sc_hd__inv_1\n")
        out = signoff._for_deck(text, "sky130A").splitlines()
        self.assertEqual(out[0], "XMCP1 VCTRL UPB CPP VDD sky130_fd_pr__pfet_01v8 L=0.5 W=2 nf=1 m=1")
        self.assertEqual(out[1], "XM1 D G S B sky130_fd_pr__nfet_01v8 L=0.15 W=1")
        self.assertTrue(out[2].startswith("XRFB P M B "), out[2])
        self.assertTrue(out[3].startswith("XDA A K "), out[3])
        self.assertEqual(out[4:], text.splitlines()[4:])


class TestGf180MimLines(unittest.TestCase):
    """xschem's gf180mcuD MIM lines are subcircuit calls the deck drops without a word, which made every MIM
    capacitor pass unchecked; the copy writes them as C elements with W, L and M. No tools needed."""

    def test_rewrite(self):
        from klayout_tools.verify import signoff
        text = "XC1 TOP B0 cap_mim_2f0fF c_width=5e-6 c_length=5e-6 m=2\nM1 D G S B nfet_03v3 L=0.5u W=4u nf=2\n"
        out = signoff._for_deck(text, "gf180mcuD").splitlines()
        self.assertEqual(out[0], "CC1 TOP B0 cap_mim_2f0fF W=5e-06 L=5e-06 M=2")
        self.assertEqual(out[1], "M1 D G S B nfet_03v3 L=0.5u W=4u nf=2")


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180Mim(_Work):
    """A Magic MIM capacitor with its plates labelled: matched at its size, not at another size or count (before,
    the deck neither read the schematic's MIM nor extracted Magic's, and both of these matched)."""

    def test_mim(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools.verify import signoff
        self.assertIsNotNone(kmp.register("gf180mcuD"))
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("capt")
        cap = ly.create_cell("cap_mim_2p0fF", "gf180mcu_magic", {"w": 5, "l": 5})
        top.insert(db.CellInstArray(cap.cell_index(), db.Trans()))
        top.shapes(ly.layer(46, 10)).insert(db.DText("A", db.DTrans(-3.5, 0)))     # metal4: bottom plate
        top.shapes(ly.layer(81, 10)).insert(db.DText("B", db.DTrans(0, 0)))        # metal5: top plate
        gds = self.path("gf_mim", "capt.gds")
        ly.write(gds)
        line = "XC%d A B cap_mim_2f0fF c_width=%s c_length=5e-6 m=1\n"
        cases = {"good": (line % (1, "5e-6"), True), "wide": (line % (1, "6e-6"), False),
                 "two": (line % (1, "5e-6") + line % (2, "5e-6"), False)}
        for name, (body, want) in cases.items():
            sch = self.write(os.path.join("gf_mim", name + ".spice"), ".subckt capt A B\n%s.ends\n" % body)
            ok, info = signoff.klayout_lvs(gds, "capt", sch, self.dir("gf_mim", name), pdk="gf180mcuD")
            self.assertEqual(ok, want, (name, info["circuits"]))


@unittest.skipUnless(HAVE_SKY, "needs klayout, Magic and sky130A")
class TestSky130Inverter(_Inverter):
    PDK = "sky130A"

    def test_inverter(self):
        gds, mod = self.build()
        # The case suite's schematic, as xschem writes it: X elements, W and L in um without units.
        sch = mod.SCHEMATIC.format(top="inv_pcell", **mod.PCELL_SCH_W)
        ok, info = self.lvs(gds, sch, "good")
        self.assertTrue(ok, info["circuits"])
        bad = mod.SCHEMATIC.format(top="inv_pcell", wn=mod.PCELL_SCH_W["wn"], wp=2 * mod.PCELL_SCH_W["wp"])
        self.assertFalse(self.lvs(gds, bad, "wide_p")[0])


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestGf180Inverter(_Inverter):
    PDK = "gf180mcuD"

    def test_inverter(self):
        gds, mod = self.build()
        sch = mod.SCHEMATIC.format(top="inv_pcell", **mod.PCELL_SCH_W)
        # xschem's gf180mcu lvs_format writes M elements; the deck has no X-to-device conversion.
        m = "\n".join(line[1:] if line.startswith("XM") else line for line in sch.splitlines()) + "\n"
        ok, info = self.lvs(gds, m, "good")
        self.assertTrue(ok, info["circuits"])
        self.assertFalse(self.lvs(gds, sch, "x_elements")[0])


@unittest.skipUnless(HAVE_SKY, "needs klayout, Magic and sky130A")
class TestSky130RoutedArrays(_Work):
    # The cases of tests/matching/test_router.py, which netgen matches too.
    CASES = {
        "cc_dp": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=1.3 l=0.5 nf=2 guard=0",
                  "route": "tracks"},
        "cc_sep": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=2.1 l=0.5 nf=2 guard=0",
                   "route": "tracks", "source": "separate", "dummy_tie": "DUM"},
        "cc_mirror_pf": {"unit": "sky130_magic/sky130_fd_pr__pfet_01v8", "devices": "A:2,B:6",
                         "style": "symmetric", "unit_params": "w=1.3 l=1 nf=2 guard=0", "route": "tracks"},
    }

    def test_routed_arrays(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import matching as kc
        from klayout_tools.matching import pcell, router
        from klayout_tools.verify import signoff as verify
        kmp.register("sky130A")
        kc.register()
        for name, params in self.CASES.items():
            with self.subTest(name):
                v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
                v.update(params)
                ly = db.Layout()
                ly.dbu = 0.001
                top = ly.create_cell(name)
                info = pcell.draw(ly, top, v)
                gds = self.path(name, name + ".gds")
                ly.write(gds)
                up = dict(t.split("=") for t in v["unit_params"].split())
                ref = router.reference_spice(name, info["route"], pcell.split_unit(v["unit"])[1],
                                             float(up["w"]), float(up["l"]), int(up["nf"]))
                # Tapless units: the bulks are Magic's substrate net VSUBS, which is not a pin.
                ok, res = verify.klayout_lvs(gds, name, self.write(os.path.join(name, "ref.spice"), ref),
                                             self.dir(name, "good"), substrate="VSUBS")
                self.assertTrue(ok, res["circuits"])
                if name == "cc_dp":
                    # Swap the gates of one A unit: A and B no longer match.
                    lines = ref.splitlines()
                    i = next(k for k, s in enumerate(lines) if " A_D A_G S " in s)
                    lines[i] = lines[i].replace(" A_D A_G S ", " A_D B_G S ")
                    bad = self.write(os.path.join(name, "bad.spice"), "\n".join(lines) + "\n")
                    self.assertFalse(verify.klayout_lvs(gds, name, bad, self.dir(name, "bad"),
                                                        substrate="VSUBS")[0])


@unittest.skipUnless(HAVE_SKY, "needs klayout, Magic and sky130A")
class TestSky130HwFet(_Work):
    # One device of W_total, as netgen_lvs compares against; pins S D G, plus B when the
    # source squares have no taps.
    CASES = {
        "nfet_3x3": dict(nx=3, ny=3),
        "pfet_3x3": dict(nx=3, ny=3, device="pfet_01v8"),
        "nfet5v_3x3": dict(nx=3, ny=3, device="nfet_g5v0d10v5"),
        "no_source_taps_3x3": dict(nx=3, ny=3, source_taps=False),
        "staircase_3x3": dict(nx=3, ny=3, runner_style="staircase"),
        "nfet16v_3x3": dict(nx=3, ny=3, device="nfet_g5v0d16v0", P=None),
    }

    def reference(self, name, r, w=None):
        body = r.get("body") or "B"
        pins = "S D G" if body == "S" else "S D G B"
        return self.write(os.path.join(name, "ref.spice"), ".subckt HW_FET %s\nXM1 D G S %s %s W=%g L=%g\n.ends\n"
                          % (pins, body, r["model"], w or r["W_total_um"], r["L_um"]))

    def test_hw_fet(self):
        from klayout_tools.verify import signoff as verify
        from klayout_tools.power.waffle import WaffleParams, write_gds
        for name, kw in self.CASES.items():
            with self.subTest(name):
                gds = self.path(name, "HW_FET.gds")
                r = write_gds(WaffleParams(**kw), gds).report
                ok, res = verify.klayout_lvs(gds, "HW_FET", self.reference(name, r), self.dir(name, "good"))
                if "16v0" in r["model"]:
                    # sky130.lvs extracts no g5v0d16v0 device: an empty netlist, no circuit to compare
                    self.assertFalse(ok)
                    self.assertEqual(res["circuits"], {})
                    continue
                self.assertTrue(ok, res["circuits"])
                if name == "nfet_3x3":
                    # 10 % less W in the schematic: no match
                    bad = self.reference(name + "_bad", r, 0.9 * r["W_total_um"])
                    self.assertFalse(verify.klayout_lvs(gds, "HW_FET", bad, self.dir(name, "bad"))[0])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_SKY, "needs klayout, Magic and sky130A")
class TestSky130Mismatches(_Work):
    """VER-4: what a failing run says and where (live_verify.lvs.mismatches), on the routed 5T OTA against a
    schematic with XM2's gate moved to VINP and XM3's W changed."""

    def test_mismatch_list(self):
        from klayout_tools.verify import signoff as verify
        from klayout_tools.verify import lvs as lv
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        src = os.path.join(repo, "designs", "ota5t", "sky130A")
        with open(os.path.join(src, "ota5t.spice")) as f:
            text = f.read()
        wrong = text.replace("XM2 VOUT VINN TAIL VSS", "XM2 VOUT VINP TAIL VSS").replace(
            "XM3 N1 N1 VDD VDD sky130_fd_pr__pfet_01v8 L=1 W=2", "XM3 N1 N1 VDD VDD sky130_fd_pr__pfet_01v8 L=1 W=3")
        self.assertNotEqual(wrong, text)
        spice = self.path("wrong.spice")
        with open(spice, "w") as f:
            f.write(wrong)
        ok, info = verify.klayout_lvs(os.path.join(src, "ota5t.gds"), "ota5t", spice, self.path("lvs"))
        self.assertFalse(ok)
        _, _, lvs = verify.klayout_lvs_read(info["report"], "ota5t")
        found = lv.mismatches(lvs)
        nets = {m.layout or m.schematic: m for m in found if m.kind == "net"}
        self.assertEqual(nets["VINN"].schematic, "")                  # only in the layout now
        self.assertTrue(all(m.box is not None for m in found if m.kind in ("net", "device") and m.layout))
        self.assertTrue(any(m.kind == "device" for m in found))
        ok, info = verify.klayout_lvs(os.path.join(src, "ota5t.gds"), "ota5t", os.path.join(src, "ota5t.spice"),
                                      self.path("good"))
        _, _, lvs = verify.klayout_lvs_read(info["report"], "ota5t")
        self.assertTrue(ok)
        self.assertEqual(lv.mismatches(lvs), [])
