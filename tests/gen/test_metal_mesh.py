"""METAL_MESH (GEN-1): strips, via arrays at the crossings, keep-outs, slots, floating pieces; DRC-clean in
KLayout and Magic on sky130A and gf180mcuD, and one net.

    python3 -m unittest tests.gen.test_metal_mesh
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC

needs_klayout = unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isfile(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "klayout", "tech", "drc",
                                                     "gf180mcu.drc"))


def _L():
    import klayout.db as db
    return db.DPolygon([db.DPoint(0, 0), db.DPoint(40, 0), db.DPoint(40, 15), db.DPoint(18, 15),
                        db.DPoint(18, 30), db.DPoint(0, 30)])


def _notch():
    import klayout.db as db
    return db.DPolygon([db.DPoint(0, 0), db.DPoint(10, 0), db.DPoint(10, 10), db.DPoint(5.05, 10),
                        db.DPoint(5.05, 2), db.DPoint(4.95, 2), db.DPoint(4.95, 10), db.DPoint(0, 10)])


@needs_klayout
class TestGeometry(unittest.TestCase):
    def test_strips_cuts_and_keepout(self):
        import klayout.db as db
        from klayout_tools.gen import metal_mesh as mm
        keep = db.DBox(5, 5, 9, 9)
        regs, rep = mm.mesh(_L(), keepouts=[keep], label="VSS")
        outline = db.Region(_L().to_itype(0.001))
        for m in ("met1", "met2"):
            self.assertTrue((regs[m] - outline).is_empty())                   # inside the outline
            gap = db.Region(keep.to_itype(0.001)).sized(140 - 1)              # met1/met2 space 0.14
            self.assertTrue((regs[m] & gap).is_empty(), m)
        # every cut sits in a crossing, with the 0.085 enclosure of both metals
        cross = regs["met1"] & regs["met2"]
        self.assertTrue((regs["via"].sized(85) - cross).is_empty())
        self.assertGreater(rep["cuts"]["via"], 40)
        self.assertEqual(rep["dropped"], {})
        self.assertTrue(0.2 < rep["layers"]["met1"]["density"] < 0.3)

    def test_perforated_plane_with_keepout(self):
        import klayout.db as db
        from klayout_tools.gen import metal_mesh as mm
        outline = db.Region(_L().to_itype(0.001))
        keep = db.Region(db.Box(5100, 4800, 9100, 9300))
        for pdk, space in (("sky130A", 280), ("gf180mcuD", 300)):
            with self.subTest(pdk=pdk):
                regs, rep = mm.mesh(outline, [("met1", "plane", 1.0, 4.0)], keepouts=[keep], pdk=pdk)
                self.assertEqual(set(regs), {"met1"})
                self.assertEqual(rep["cuts"], {})
                plane = regs["met1"]
                self.assertEqual(plane.count(), 1)
                self.assertGreater(plane.holes().count(), 20)
                self.assertTrue(any(h.bbox().width() >= 3 * h.bbox().height() for h in plane.holes().each()))
                self.assertTrue((plane - outline).is_empty())
                self.assertTrue((plane & keep.sized(space)).is_empty())
                self.assertTrue(0.35 < rep["layers"]["met1"]["density"] < 0.50)
                self.assertTrue(rep["density_ok"])
        with self.assertRaisesRegex(mm.MeshError, "width limit"):
            mm.mesh(outline, [("met1", "plane", 5.0, 18.0)])

    def test_automatic_slots_preserve_legal_metal(self):
        import klayout.db as db
        from klayout_tools.gen import metal_mesh as mm

        layers = [("met1", "plane", 0, 0)]
        for pdk, limit, slot_width in (("sky130A", 4000, 280), ("gf180mcuD", 30000, 300)):
            with self.subTest(pdk=pdk):
                # A long strap below the width limit needs zero openings.
                strap = db.Region(db.Box(0, 0, 150000, limit - 5))
                regs, _ = mm.mesh(strap, layers, pdk=pdk)
                self.assertTrue((regs["met1"] ^ strap).is_empty())

                # A plate just over the width limit needs only one minimum-width slit.
                plate = db.Region(db.Box(0, 0, limit + 100, limit + 100))
                regs, _ = mm.mesh(plate, layers, pdk=pdk)
                metal = regs["met1"]
                self.assertTrue(metal.sized(-(limit // 2)).is_empty())
                self.assertEqual(metal.count(), 1)
                self.assertEqual(metal.holes().count(), 1)
                opening = next(metal.holes().each()).bbox()
                self.assertEqual(min(opening.width(), opening.height()), slot_width)
                self.assertGreater(metal.area(), 0.99 * plate.area())

                large = db.Region(db.Box(0, 0, 240000, 180000))
                regs, _ = mm.mesh(large, layers, pdk=pdk)
                metal = regs["met1"]
                self.assertTrue(metal.sized(-(limit // 2)).is_empty())
                self.assertGreater(metal.area(), 0.99 * large.area())

    def test_slots_skip_level_and_floating(self):
        import klayout.db as db
        from klayout_tools.gen import metal_mesh as mm
        regs, rep = mm.mesh(db.DBox(0, 0, 30, 30), [("met1", "h", 5.0, 8.0), ("met3", "v", 1.0, 3.0)],
                            slot_above=2.9)
        widths = {p.bbox().height() for p in regs["met1"].each()}
        self.assertLessEqual(max(widths), 2900)                                # slotted: no wide metal
        self.assertIn("met2", regs)                                            # pads between met1 and met3
        self.assertTrue((regs["met2"] - (regs["met1"] & regs["met3"])).is_empty())
        self.assertTrue(rep["cuts"]["via"] and rep["cuts"]["via2"])
        # a keep-out across the whole width cuts the vertical strips' lower ends off: with no horizontal strip
        # below it they would float, and are dropped
        regs, rep = mm.mesh(db.DBox(0, 0, 20, 20), [("met1", "h", 1.0, 10.0), ("met2", "v", 1.0, 4.0)],
                            keepouts=[db.DBox(-1, 2, 21, 4)])
        self.assertEqual(rep["dropped"].get("met2", 0) + rep["dropped"].get("met1", 0) > 0, True)
        self.assertTrue((regs["met2"] & db.Region(db.Box(0, 0, 20000, 2000))).is_empty())

    def test_pads_between_layers_are_legal(self):
        """met2 and met4 strips at fine pitches: the met3 pads at their crossings (0.4 x 0.4 um, 0.14 um apart)
        would be under met3's area and spacing. They are grown to the area and merged along the met4 strips."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.gen import metal_mesh as mm
        t = pdk_rules.get("sky130A")
        regs, rep = mm.mesh(db.DBox(0, 0, 10, 10), [("met2", "h", 0.4, 0.54), ("met4", "v", 0.4, 0.8)])
        m3 = regs["met3"]
        self.assertTrue(m3.space_check(round(t.um("met3_s") * 1000)).is_empty())
        self.assertTrue(m3.width_check(round(t.um("met3_w") * 1000)).is_empty())
        self.assertTrue(m3.with_area(None, round(t.um("met3_area") * 1e6), False).is_empty())
        self.assertTrue((regs["via2"] - m3).is_empty() and (regs["via3"] - m3).is_empty())
        self.assertGreater(rep["cuts"]["via3"], 0)
        # a pad 0.32 um from what is already on met3 is cut, but grown it would be too close: refused
        with self.assertRaises(mm.MeshError):
            mm.mesh(db.DBox(0, 0, 10, 10), [("met2", "h", 0.4, 0.54), ("met4", "v", 0.4, 0.8)],
                    keepouts={"met3": [db.DBox(4.72, 0, 4.75, 10)]})

    def test_outline_notch(self):
        """An outline with a 0.1 um notch: the strips either side of it keep the metal's spacing."""
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.gen import metal_mesh as mm
        t = pdk_rules.get("sky130A")
        regs, _ = mm.mesh(_notch(), [("met1", "h", 1.0, 2.0), ("met2", "v", 1.0, 3.0)])
        for m in ("met1", "met2"):
            self.assertTrue(regs[m].space_check(round(t.um(m + "_s") * 1000)).is_empty(), m)

    def test_refusals(self):
        import klayout.db as db
        from klayout_tools.gen import metal_mesh as mm
        for layers in ([("met1", "h", 0.1, 4.0)], [("met1", "h", 1.0, 1.1)], [("met9", "h", 1.0, 4.0)],
                       [("met1", "x", 1.0, 4.0)], [("met1", "h", 1.0, 4.0), ("met1", "v", 1.0, 4.0)]):
            with self.assertRaises(mm.MeshError):
                mm.mesh(db.DBox(0, 0, 10, 10), layers)
        with self.assertRaises(mm.MeshError):
            mm.mesh(db.DBox(0, 0, 0.1, 0.1))
        # 60 % of met1 is above sky130A's 60 % maximum
        _, rep = mm.mesh(db.DBox(0, 0, 50, 50), [("met1", "h", 3.0, 4.0), ("met2", "v", 1.0, 4.0)])
        self.assertFalse(rep["density_ok"])


def _check(test, pdk, cases, work, pcell="METAL_MESH"):
    import klayout.db as db
    from klayout_tools import gen as klayout_gen
    from klayout_tools.verify import signoff as verify
    klayout_gen.register()
    lib = "sky130_tools" if pdk == "sky130A" else "gf180mcu_tools"
    for name, params in cases.items():
        with test.subTest(pdk=pdk, case=name):
            ly = db.Layout()
            ly.dbu = 0.001
            top = ly.create_cell(name)
            c = ly.create_cell(pcell, lib, params)
            test.assertNotIn("GEN_ERROR", " ".join(s.text.string for li in ly.layer_indexes()
                                                   for s in c.each_shape(li) if s.is_text()))
            top.insert(db.CellInstArray(c.cell_index(), db.Trans()))
            gds = os.path.join(work, name + ".gds")
            ly.write(gds)
            w = os.path.join(work, name)
            os.makedirs(w, exist_ok=True)
            if pdk == "sky130A":
                test.assertEqual(verify.klayout_drc(gds, name, w), {})
            else:
                from tests.gen.test_gf180 import _drc
                kl, _ = _drc(ly, name, w)
                if params.get("dir_a") in ("plane", "plane_auto"):
                    # The standalone plane has no active devices or dummy COMP fill.
                    kl = [rule for rule in kl if rule != "DCF.1a"]
                test.assertEqual(kl, [])
            test.assertEqual(verify.magic_drc(gds, name, w, pdk=pdk), {})
            # one net: the mesh's metals and cuts are one connected piece
            top.flatten(True)
            l2n = db.LayoutToNetlist(db.RecursiveShapeIterator(ly, top, []))
            from klayout_tools import pdk as pdk_rules
            t = pdk_rules.get(pdk)
            regs = {}
            for metal, cut, _, _ in t.stack:
                for n in (metal, cut):
                    if n and n not in regs:
                        regs[n] = l2n.make_layer(ly.layer(*t.layer(n)), n)
            for metal, cut, _, _ in t.stack:
                l2n.connect(regs[metal])
            for k, (metal, cut, _, _) in enumerate(t.stack):
                if cut:
                    l2n.connect(regs[metal], regs[cut])
                    l2n.connect(regs[cut], regs[t.stack[k + 1][0]])
            l2n.extract_netlist()
            circuit, = list(l2n.netlist().each_circuit())
            nets = list(circuit.each_net())
            test.assertEqual(len(nets), 1, [n.name for n in nets])


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestDrcSky130(unittest.TestCase):
    def test_clean(self):
        import klayout.db as db
        work = tempfile.mkdtemp(prefix="mesh_")
        try:
            _check(self, "sky130A", {
                "mm_m1_plane": {"shape": db.DBox(0, 0, 240, 180), "dir_a": "plane_auto", "label": "VSS"},
                "mm_m1_m2": {"shape": _L(), "label": "VSS"},
                "mm_m3_m4_slots": {"shape": db.DBox(0, 0, 30, 25), "metal_a": "met3", "metal_b": "met4",
                                   "width_a": 6.0, "pitch_a": 9.0, "width_b": 1.5, "pitch_b": 5.0,
                                   "slot_above": 2.9, "label": "VDD"},
                "mm_li_m2": {"shape": db.DBox(0, 0, 15, 15), "metal_a": "li", "dir_a": "v", "width_a": 0.5,
                             "pitch_a": 2.0, "metal_b": "met2", "width_b": 0.5, "pitch_b": 2.0, "label": "G"},
                "mm_m2_m4_fine": {"shape": db.DBox(0, 0, 10, 10), "metal_a": "met2", "width_a": 0.4,
                                  "pitch_a": 0.54, "metal_b": "met4", "width_b": 0.4, "pitch_b": 0.8, "label": "VSS"},
                "mm_notch": {"shape": _notch(), "width_a": 1.0, "pitch_a": 2.0, "width_b": 1.0, "pitch_b": 3.0,
                             "label": "VSS"},
            }, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestDrcGf180(unittest.TestCase):
    def test_clean(self):
        import klayout.db as db
        work = tempfile.mkdtemp(prefix="mesh_gf_")
        try:
            _check(self, "gf180mcuD", {
                "mm_gf_m1_plane": {"shape": db.DBox(0, 0, 240, 180), "dir_a": "plane_auto", "label": "VSS"},
                "mm_gf_m1_m2": {"shape": _L(), "width_a": 1.0, "pitch_a": 4.0, "width_b": 2.0, "pitch_b": 5.0,
                                "label": "VSS"},
                "mm_gf_m2_m4": {"shape": db.DBox(0, 0, 25, 25), "metal_a": "met2", "metal_b": "met4",
                                "width_a": 2.0, "pitch_a": 5.0, "width_b": 2.0, "pitch_b": 5.0, "label": "VDD"},
                "mm_gf_m2_m4_fine": {"shape": db.DBox(0, 0, 10, 10), "metal_a": "met2", "width_a": 0.4,
                                     "pitch_a": 0.68, "metal_b": "met4", "width_b": 0.4, "pitch_b": 0.8,
                                     "label": "VSS"},
                "mm_gf_notch": {"shape": _notch(), "width_a": 1.0, "pitch_a": 2.0, "width_b": 1.0, "pitch_b": 3.0,
                                "label": "VSS"},
            }, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
