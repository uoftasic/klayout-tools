"""CC_ARRAY routing: row planning (pure), and routed arrays through the
sky130A KLayout deck and Magic extraction + netgen LVS.

    KMP_PDKS=sky130A KMP_PDK=sky130A python3 -m unittest tests.matching.test_router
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
needs_klayout = unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
needs_lvs = unittest.skipUnless(HAVE_MAGIC and HAVE_NETGEN, "needs klayout, Magic, netgen and sky130A")


@needs_klayout
class TestPlan(unittest.TestCase):
    def units(self, rows):
        return [{"row": r, "device": d} for r, devs in enumerate(rows) for d in devs]

    def test_common_source_and_mirroring(self):
        from klayout_tools.matching.router import plan_rows
        p = plan_rows(self.units([["dummy"] * 3, ["A", "B", "dummy"], ["B", "A"]]))
        self.assertEqual(p[0], {"sd": ["S"], "gate_top": None, "gate_bottom": None})
        self.assertEqual(p[1]["sd"], ["A_D", "S", "B_D"][::-1])          # odd row mirrored
        self.assertEqual((p[1]["gate_top"], p[1]["gate_bottom"]), ("B_G", "A_G"))
        self.assertEqual(p[2]["sd"], ["A_D", "S", "B_D"])
        self.assertEqual((p[2]["gate_top"], p[2]["gate_bottom"]), ("A_G", "B_G"))

    def test_separate_sources_and_dum(self):
        from klayout_tools.matching.router import plan_rows
        p = plan_rows(self.units([["A", "B", "dummy"]]), source="separate", dummy_tie="DUM")
        self.assertEqual(p[0]["sd"], ["A_D", "A_S", "B_S", "DUM", "B_D"])

    def test_common_gate_and_diode(self):
        from klayout_tools.matching.router import plan_rows
        # current mirror: A diode-connected, every gate on A_D; one gate track a row, so any number of devices
        p = plan_rows(self.units([["A", "B", "C"]]), gate="common", diode=("A",))
        self.assertEqual((p[0]["gate_top"], p[0]["gate_bottom"]), ("A_D", None))
        self.assertEqual(sorted(p[0]["sd"]), ["A_D", "B_D", "C_D", "S"])
        p = plan_rows(self.units([["A", "B"]]), gate="common", source="separate", dummy_tie="DUM")
        self.assertEqual(p[0]["gate_top"], "G")
        # each device diode-connected: no gate pins
        p = plan_rows(self.units([["A", "B"]]), diode=("A", "B"))
        self.assertEqual(sorted(g for g in (p[0]["gate_top"], p[0]["gate_bottom"]) if g), ["A_D", "B_D"])

    def test_connection_refusals(self):
        from klayout_tools.matching.pattern import PatternError
        from klayout_tools.matching.router import plan_rows
        with self.assertRaises(PatternError):
            plan_rows(self.units([["A", "B"]]), gate="common", diode=("A", "B"))
        with self.assertRaises(PatternError):
            plan_rows(self.units([["A", "B"]]), diode=("Z",))

    def test_presets(self):
        from klayout_tools.matching.pcell import apply_connection
        self.assertEqual(apply_connection("mirror", "A:2,B:6"), ("common", "common", "A", "S"))
        self.assertEqual(apply_connection("cascode", "A:2,B:6"), ("separate", "common", "", "DUM"))
        self.assertEqual(apply_connection("diodes", "1:3"), ("separate", "separate", "A B", "DUM"))

    def test_refusals(self):
        from klayout_tools.matching.pattern import PatternError
        from klayout_tools.matching.router import plan_rows
        with self.assertRaises(PatternError):
            plan_rows(self.units([["A", "B", "C"]]))
        with self.assertRaises(PatternError):
            plan_rows(self.units([["A", "B"]]), source="separate", dummy_tie="S")


@needs_lvs
class TestRoutedArrays(unittest.TestCase):
    CASES = {
        "cc_dp": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=1.3 l=0.5 nf=2 guard=0",
                  "route": "tracks"},
        "cc_sep": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=2.1 l=0.5 nf=2 guard=0",
                   "route": "tracks", "source": "separate", "dummy_tie": "DUM"},
        "cc_mirror_nf": {"devices": "A:2,B:6", "style": "symmetric", "unit_params": "w=1.3 l=1 nf=2 guard=0",
                         "route": "tracks", "gate": "common", "diode": "A"},
        "cc_cascode": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=2.1 l=0.5 nf=2 guard=0",
                       "route": "tracks", "source": "separate", "dummy_tie": "DUM", "gate": "common"},
        "cc_mirror_pf": {"unit": "sky130_magic/sky130_fd_pr__pfet_01v8", "devices": "A:2,B:6",
                         "style": "symmetric", "unit_params": "w=1.3 l=1 nf=2 guard=0", "route": "tracks"},
        # MAT-2: one guard ring round the array (pin B): Magic's latch-up rules pass too
        "cc_dp_ring": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=1.3 l=0.5 nf=2 guard=0",
                       "route": "tracks", "array_ring": "auto"},
        "cc_pf_ring": {"unit": "sky130_magic/sky130_fd_pr__pfet_01v8", "devices": "A:2,B:6", "style": "symmetric",
                       "unit_params": "w=1.3 l=1 nf=2 guard=0", "route": "tracks", "array_ring": "auto"},
        # trunks left of the array, the ring round the units only: the row tracks cross it on met2
        "cc_dp_beside": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=1.3 l=0.5 nf=2 guard=0",
                         "route": "tracks", "array_ring": "auto", "trunks": "beside"},
        "cc_pf_beside": {"unit": "sky130_magic/sky130_fd_pr__pfet_01v8", "devices": "A:2,B:6",
                         "style": "symmetric", "unit_params": "w=1.3 l=1 nf=2 guard=0", "route": "tracks",
                         "array_ring": "auto", "trunks": "beside"},
        # MAT-2: neighbours in a row share their source stripe
        "cc_dp_share": {"devices": "A:4,B:4", "rows": 2, "cols": 4, "unit_params": "w=1.3 l=0.5 nf=2 guard=0",
                        "route": "tracks", "array_ring": "auto", "share": "source"},
        "cc_pf_share": {"unit": "sky130_magic/sky130_fd_pr__pfet_01v8", "devices": "A:2,B:6",
                        "style": "symmetric", "unit_params": "w=1.3 l=1 nf=2 guard=0", "route": "tracks",
                        "array_ring": "auto", "share": "source"},
    }

    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import matching as kc
        kmp.register()
        kc.register()
        cls.work = tempfile.mkdtemp(prefix="cc_route_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_drc_and_lvs(self):
        import klayout.db as db
        from klayout_tools.matching import pcell, router
        from klayout_tools.verify import signoff as verify
        for name, params in self.CASES.items():
            with self.subTest(name):
                v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
                v.update(params)
                ly = db.Layout()
                ly.dbu = 0.001
                top = ly.create_cell(name)
                info = pcell.draw(ly, top, v)
                if v.get("trunks") == "beside":         # every trunk outside the ring
                    tap = db.Region(top.begin_shapes_rec(ly.layer(65, 44))).bbox()
                    m3 = db.Region(top.begin_shapes_rec(ly.layer(70, 20)))
                    self.assertFalse(m3.is_empty())
                    self.assertTrue(all(p.bbox().right < tap.left for p in m3.each()), name)
                gds = os.path.join(self.work, name + ".gds")
                ly.write(gds)
                w = os.path.join(self.work, name)
                os.makedirs(w, exist_ok=True)
                self.assertEqual(verify.klayout_drc(gds, name, w), {})
                mag = verify.magic_drc(gds, name, w)
                if info["ring"]:
                    self.assertEqual(mag, {})
                else:
                    self.assertTrue(set(mag) <= {"LU.2", "LU.3", "nwell.4"}, mag)   # tapless units only
                up = dict(t.split("=") for t in v["unit_params"].split())
                ring = {"body": "B", "body_pin": True} if info["ring"] else {}
                ref = router.reference_spice(name, info["route"], pcell.split_unit(v["unit"])[1],
                                             float(up["w"]), float(up["l"]), int(up["nf"]), **ring)
                spice, _ = verify.extract(gds, name, w)
                sch = os.path.join(w, "ref.spice")
                with open(sch, "w") as f:
                    f.write(ref)
                setup = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "netgen",
                                     "sky130A_setup.tcl")
                out = os.path.join(w, "lvs.out")
                subprocess.run(["netgen", "-batch", "lvs", "%s %s" % (spice, name), "%s %s" % (sch, name), setup,
                                out], capture_output=True, text=True, cwd=w, timeout=600)
                with open(out) as f:
                    self.assertIn("Circuits match uniquely", f.read())

    def test_sharing(self):
        """Shared units sit one S/D stripe span apart (narrower than apart), and sharing is refused where an edge
        stripe would join two nets."""
        import klayout.db as db
        from klayout_tools.matching import pcell
        from klayout_tools.matching.pattern import PatternError
        v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
        v.update(self.CASES["cc_dp"])
        ly = db.Layout()
        apart = pcell.draw(ly, ly.create_cell("A"), v)["placement"]
        shared = pcell.draw(ly, ly.create_cell("B"), dict(v, share="source"))["placement"]
        self.assertTrue(shared["shared"])
        self.assertLess(shared["pitch"][0], apart["pitch"][0])
        self.assertLess(shared["gap"][0], 0)                       # the units overlap
        for bad, why in ((dict(source="separate", dummy_tie="DUM"), "common source"),
                         (dict(dummy_tie="DUM"), "tie the dummies"),
                         (dict(unit_params="w=1.3 l=0.5 nf=2 guard=1"), "guard=0"),
                         (dict(unit_params="w=1.3 l=0.5 nf=3 guard=0"), "an even nf")):
            with self.subTest(why), self.assertRaisesRegex(PatternError, why):
                pcell.draw(ly, ly.create_cell("T"), dict(v, share="source", **bad))

    def test_beside_needs_a_ring(self):
        import klayout.db as db
        from klayout_tools.matching import pcell
        from klayout_tools.matching.pattern import PatternError
        v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
        v.update(self.CASES["cc_dp"], trunks="beside")
        ly = db.Layout()
        with self.assertRaisesRegex(PatternError, "need a guard ring"):
            pcell.draw(ly, ly.create_cell("T"), v)

    def test_too_narrow_is_refused(self):
        import klayout.db as db
        from klayout_tools.matching import pcell
        from klayout_tools.matching.pattern import PatternError
        v = {p.name: p.default for p in pcell.CCArrayPCell().get_parameters()}
        v.update(self.CASES["cc_dp"], unit_params="w=1 l=0.5 nf=2 guard=0")
        ly = db.Layout()
        with self.assertRaisesRegex(PatternError, "wider"):
            pcell.draw(ly, ly.create_cell("T"), v)


if __name__ == "__main__":
    unittest.main()
