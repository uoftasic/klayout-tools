"""CC_ARRAY routing of MIM capacitor units (MAT-3): a common bottom plate, met5 top-plate trunks beside each
column, met4 buses above; or a common top plate (a capacitor DAC: one met5 trunk per channel, met2 bottom-plate
trunks under the units, met3 buses below). Clean in the sky130A KLayout deck and Magic, and netgen LVS matches a
reference with one capacitor per unit. With a common top plate every device couples to the common net by the same
area per unit. The units whose top plate is on the top metal, sky130A's cap_mim_m3_2 and gf180mcuD's
cap_mim_2p0fF, route with a common top plate only (tabs, trunks and bus on that metal): the same checks, in the
gf180mcuD deck for the latter.

    KMP_PDKS=sky130A KMP_PDK=sky130A python3 -m unittest tests.matching.test_cap_router
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, PY  # noqa: F401

if PY not in sys.path:
    sys.path.insert(0, PY)

HAVE_NETGEN = shutil.which("netgen") is not None
MIM = "sky130_magic/sky130_fd_pr__cap_mim_m3_1"


@unittest.skipUnless(HAVE_MAGIC and HAVE_NETGEN, "needs klayout, Magic, netgen and sky130A")
class TestMimArrays(unittest.TestCase):
    CASES = {
        # dummies shorted in place (top plate to their own bottom-plate strip)
        "mim_cc": {"devices": "A:4,B:4", "rows": 2, "cols": 4},
        # dummies routed to their own pin
        "mim_dum": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "dummy_tie": "DUM"},
        # a binary-weighted 1:2:4:8, four devices: a wider channel per column
        "mim_bin": {"devices": "1:2:4:8", "style": "symmetric", "dummies": "edge"},
        # common top plate: dummies on it, on their own pin, a binary array, a 6-bit block chessboard
        "top_cc": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "route": "mim_top"},
        "top_dum": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "dummy_tie": "DUM", "route": "mim_top"},
        "top_bin": {"devices": "1:2:4:8", "style": "symmetric", "dummies": "edge", "route": "mim_top"},
        "top_6bit": {"devices": "1:2:4:8:16:32", "style": "block", "dummies": "none", "route": "mim_top"},
        # a 6-bit DAC with a one-unit termination: no exact common centroid (two single units), placed as near as
        # it can be (the two half a pitch off the centre)
        "top_term": {"devices": "1:1:2:4:8:16:32", "style": "block", "dummies": "none", "route": "mim_top"},
        # five devices in the middle columns: the fifth bottom-plate trunk beside the unit, on a tab of the plate
        "top_spiral": {"devices": "1:2:4:8:16:32", "style": "spiral", "dummies": "none", "route": "mim_top"},
    }
    # the units with their top plate on the top metal (unit, extracted model, its size parameters, pdk): the
    # common-top-plate cases
    TOP_METAL = {
        "m3_2": ("sky130_magic/sky130_fd_pr__cap_mim_m3_2", "sky130_fd_pr__cap_mim_m3_2", "W=%g L=%g MF=1",
                 "sky130A"),
        "gf180": ("gf180mcu_magic/cap_mim_2p0fF", "cap_mim_2f0_m4m5_noshield", "c_width=%gu c_length=%gu",
                  "gf180mcuD"),
    }
    TOP_METAL_CASES = ("top_cc", "top_dum", "top_6bit")
    # gf180mcuD: dummy COMP fill (every 20 um gap without COMP), which the tapeout fill adds
    FILL_RULES = {"DCF.1a"}

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import matching as kc
        kmp.register()
        kmp.register("gf180mcuD")
        kc.register()
        cls.work = tempfile.mkdtemp(prefix="cc_mim_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def params(self, **kw):
        from klayout_tools.matching import pcell
        v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
        v.update({"unit": MIM, "unit_params": "w=5 l=5", "route": "mim"})
        v.update(kw)
        return v

    def signoff(self, name, v, model, size="W=%g L=%g MF=1", pdk="sky130A"):
        """Draw ``v``, then both DRC decks clean and netgen against one capacitor per unit."""
        import klayout.db as db
        from klayout_tools.matching import cap_router, pcell
        from klayout_tools.verify import signoff as verify
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell(name)
        info = pcell.draw(ly, top, v)
        r = info["route"]
        self.assertEqual(r["nets"][-1] if r["common"] == "bottom" else r["nets"][0],
                         "BOT" if r["common"] == "bottom" else "TOP")
        gds = os.path.join(self.work, name + ".gds")
        ly.write(gds)
        w = os.path.join(self.work, name)
        os.makedirs(w, exist_ok=True)
        drc = {k: n for k, n in verify.klayout_drc(gds, name, w, pdk).items() if k not in self.FILL_RULES}
        self.assertEqual(drc, {})
        self.assertEqual(verify.magic_drc(gds, name, w, pdk), {})
        spice, _ = verify.extract(gds, name, w, pdk)
        ref = os.path.join(w, "ref.spice")
        with open(ref, "w") as f:
            f.write(cap_router.reference_spice(name, r, model, 5, 5, size))
        setup = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), pdk, "libs.tech", "netgen",
                             pdk + "_setup.tcl")
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s %s" % (spice, name), "%s %s" % (ref, name), setup,
                        out], capture_output=True, text=True, cwd=w, timeout=600)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())
        return info

    def test_drc_and_lvs(self):
        for name, params in self.CASES.items():
            with self.subTest(name):
                self.signoff(name, self.params(**params), "sky130_fd_pr__cap_mim_m3_1")

    def test_top_metal_units(self):
        """cap_mim_m3_2 and gf180mcuD's cap_mim_2p0fF with a common top plate: clean, LVS, and every device couples
        to TOP by the same area per unit. gf180mcuD: Magic wants plain metal4 within 0.6 um of the cap (MIMTM.3),
        so one via3 column fits under a unit's bottom plate past the cap: the second goes under the strip past
        its via4 cuts, the rest beside the unit on tabs of the plate, and the column pitch grows."""
        for unit, (cell, model, size, pdk) in self.TOP_METAL.items():
            for case in self.TOP_METAL_CASES:
                name = "%s_%s" % (unit, case)
                with self.subTest(name):
                    info = self.signoff(name, self.params(unit=cell, **self.CASES[case]), model, size, pdk)
                    para = info["route"]["parasitics"]
                    per_unit = {n: p["to_common_per_unit_um2"] for n, p in para.items() if n not in ("TOP", "DUM")}
                    self.assertAlmostEqual(max(per_unit.values()), min(per_unit.values()), places=3,
                                           msg=per_unit)

    def test_report_and_balance(self):
        """Trunks never run over a top plate; in a balanced pattern the two devices cross the same area."""
        import klayout.db as db
        from klayout_tools.matching import pcell
        ly = db.Layout()
        ly.dbu = 0.001
        para = pcell.draw(ly, ly.create_cell("T"), self.params(**self.CASES["mim_dum"]))["route"]["parasitics"]
        self.assertEqual(set(para), {"A", "B", "DUM"})
        self.assertAlmostEqual(para["A"]["over_other_nets_um2"], para["B"]["over_other_nets_um2"], places=3)
        for p in para.values():
            self.assertGreater(p["trunk_area_um2"], 0)

    def test_top_plate_coupling_per_unit(self):
        """Common top plate: every device's wiring couples to TOP by the same area per unit (only each unit's own
        tab over its own bottom plate), and the column pitch does not grow with the devices. A common bottom
        plate couples the devices of a binary array by different areas per unit."""
        import klayout.db as db
        from klayout_tools.matching import pcell
        ly = db.Layout()
        ly.dbu = 0.001
        for name in ("top_dum", "top_bin", "top_6bit", "top_term"):
            with self.subTest(name):
                info = pcell.draw(ly, ly.create_cell(name), self.params(**self.CASES[name]))
                para = info["route"]["parasitics"]
                per_unit = {n: p["to_common_per_unit_um2"] for n, p in para.items() if n not in ("TOP", "DUM")}
                self.assertGreater(min(per_unit.values()), 0)
                self.assertAlmostEqual(max(per_unit.values()), min(per_unit.values()), places=3, msg=per_unit)
        bottom = pcell.draw(ly, ly.create_cell("bot"), self.params(**self.CASES["mim_bin"]))["route"]["parasitics"]
        per_unit = [p["to_common_per_unit_um2"] for n, p in bottom.items() if n != "DUM"]
        self.assertGreater(max(per_unit) - min(per_unit), 5.0)
        two = pcell.draw(ly, ly.create_cell("two"), self.params(**self.CASES["top_cc"]))["placement"]
        four = pcell.draw(ly, ly.create_cell("four"), self.params(**self.CASES["top_bin"]))["placement"]
        self.assertAlmostEqual(four["pitch"][0], two["pitch"][0])

    def test_pitch_grows_with_devices(self):
        import klayout.db as db
        from klayout_tools.matching import pcell
        ly = db.Layout()
        two = pcell.draw(ly, ly.create_cell("two"), self.params(**self.CASES["mim_cc"]))["placement"]
        four = pcell.draw(ly, ly.create_cell("four"), self.params(**self.CASES["mim_bin"]))["placement"]
        self.assertGreater(four["pitch"][0], two["pitch"][0])

    def test_refusals(self):
        import klayout.db as db
        from klayout_tools.matching import pcell
        from klayout_tools.matching.pattern import PatternError
        ly = db.Layout()
        # no metal above cap_mim_m3_2's top plate for per-device top-plate trunks
        with self.assertRaisesRegex(PatternError, "common top plate"):
            pcell.draw(ly, ly.create_cell("m3_2"), self.params(unit=self.TOP_METAL["m3_2"][0],
                                                               **self.CASES["mim_cc"]))
        with self.assertRaisesRegex(PatternError, "no MIM routing rules"):
            pcell.draw(ly, ly.create_cell("mos"), self.params(unit="sky130_magic/sky130_fd_pr__nfet_01v8",
                                                              unit_params="w=1 l=0.5 nf=2 guard=0"))


if __name__ == "__main__":
    unittest.main()
