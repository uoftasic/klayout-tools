"""GUARD_RING (sky130_gen): geometry, sky130A KLayout and Magic DRC, and
that a device inside a ring takes the ring as its body.

    KMP_PDKS=sky130A KMP_PDK=sky130A python3 -m unittest discover -s tests/gen -t .
"""

import os
import shutil
import sys
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, PY  # noqa: F401

if PY not in sys.path:
    sys.path.insert(0, PY)

needs_klayout = unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
needs_magic = unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")


def shapes():
    import klayout.db as db
    L = db.DPolygon([db.DPoint(0, 0), db.DPoint(12, 0), db.DPoint(12, 4), db.DPoint(5, 4), db.DPoint(5, 9),
                     db.DPoint(0, 9)])
    U = db.DPolygon([db.DPoint(0, 0), db.DPoint(10, 0), db.DPoint(10, 8), db.DPoint(7, 8), db.DPoint(7, 3),
                     db.DPoint(3, 3), db.DPoint(3, 8), db.DPoint(0, 8)])
    return {
        "gr_box_p": {"shape": db.DBox(0, 0, 10, 5)},
        "gr_box_n": {"shape": db.DBox(0, 0, 10, 5), "kind": "ntap"},
        "gr_L_p": {"shape": L},
        "gr_U_n": {"shape": U, "kind": "ntap", "width": 0.6},
        "gr_U_nomet": {"shape": U, "met1": False},
        "gr_path": {"shape": db.DPath([db.DPoint(0, 0), db.DPoint(20, 0), db.DPoint(20, 10)], 2.0)},
        "gr_dnw": {"shape": db.DBox(0, 0, 8, 6), "kind": "ntap", "deep_nwell": True},
        # a small inside: the n-well ring's hole would be under nwell.2a, the deep n-well under dnwell.1
        "gr_n_1um": {"shape": db.DBox(0, 0, 1, 1), "kind": "ntap"},
        "gr_dnw_1um": {"shape": db.DBox(0, 0, 1, 1), "kind": "ntap", "deep_nwell": True},
    }


@needs_klayout
class TestGeometry(unittest.TestCase):
    def test_ring_encloses_with_clearance(self):
        import klayout.db as db
        from klayout_tools.gen.guard_ring import ring
        box = db.DBox(0, 0, 10, 5)
        r = ring(box, 0.001, clearance=0.5)
        tap = r["tap"]
        inner_edge = db.Region(box.to_itype(0.001)).sized(500)
        self.assertTrue((tap & inner_edge).is_empty())          # clearance kept
        polys = list(tap.merged().each())
        self.assertEqual((len(polys), polys[0].holes()), (1, 1))          # one closed ring
        self.assertGreaterEqual(r["licon"].count(), 4)
        self.assertTrue((r["licon"] - tap).is_empty())
        self.assertTrue((r["mcon"] - r["met1"]).is_empty())

    def test_refusals(self):
        import klayout.db as db
        from klayout_tools.gen.guard_ring import RingError, ring
        with self.assertRaises(RingError):
            ring(db.DBox(0, 0, 5, 5), 0.001, width=0.2)
        with self.assertRaises(RingError):
            ring(db.DPolygon([db.DPoint(0, 0), db.DPoint(5, 0), db.DPoint(0, 5)]), 0.001)
        with self.assertRaises(RingError):
            ring(db.DBox(0, 0, 5, 5), 0.001, kind="ptap", deep_nwell=True)

    def test_small_inside(self):
        """Round a 1 x 1 um box the n-well ring's hole is narrower than nwell.2a: it is filled. With a deep
        n-well the ring moves out until the deep n-well is dnwell.1 wide and its p-well hole nwell.2a wide."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.gen.guard_ring import ring
        t = pdk_rules.get("sky130A")
        box = db.DBox(0, 0, 1, 1)
        nw = ring(box, 0.001, kind="ntap")["nwell"]
        self.assertTrue(nw.space_check(round(t.um("nwell_s") * 1000)).is_empty())
        r = ring(box, 0.001, kind="ntap", deep_nwell=True)
        self.assertTrue(r["dnwell"].width_check(round(t.um("dnwell_w") * 1000)).is_empty())
        hole = r["dnwell"] - r["nwell"]
        self.assertFalse(hole.is_empty())                                  # the p-well is still isolated
        self.assertTrue(hole.width_check(round(t.um("nwell_s") * 1000)).is_empty())
        # a large inside is drawn as before: no growth
        big = ring(db.DBox(0, 0, 8, 6), 0.001, kind="ntap", deep_nwell=True)
        self.assertEqual(big["tap"].bbox(), ring(db.DBox(0, 0, 8, 6), 0.001, kind="ntap")["tap"].bbox())

    def test_pcell_error_marker(self):
        import klayout.db as db
        from klayout_tools import gen as klayout_gen
        klayout_gen.register()
        ly = db.Layout()
        c = ly.create_cell("GUARD_RING", "sky130_tools", {"width": 0.2})
        texts = [s.text_string for li in ly.layer_indexes() for s in c.shapes(li).each() if s.is_text()]
        self.assertTrue(any(t.startswith("GEN_ERROR") for t in texts), texts)

    def test_outline_size_as_numbers(self):
        """KLayout's PCell form has no field for the outline (a shape parameter): Inside width and height
        stand in for it, in step both ways, as the Q dialog's coerce does it."""
        import klayout.db as db
        from klayout_tools import libraries
        libraries.register(["sky130A"])
        decl = db.Library.library_by_name(libraries.name_of("sky130A")).layout().pcell_declaration("GUARD_RING")
        names = [p.name for p in decl.get_parameters()]
        ly = db.Layout()

        def coerce(**change):
            values = dict(zip(names, coerce.state))
            values.update(change)
            coerce.state = decl.coerce_parameters(ly, [values[n] for n in names])
            return dict(zip(names, coerce.state))
        coerce.state = [p.default for p in decl.get_parameters()]
        got = coerce()
        self.assertEqual((got["inside_w"], got["inside_h"]), (10.0, 5.0))
        got = coerce(inside_w=14.0)                                       # typed: resized about the centre
        self.assertEqual(got["shape"], db.DBox(-2, 0, 12, 5))
        got = coerce(shape=db.DBox(0, 0, 20, 8))                          # the outline dragged
        self.assertEqual((got["inside_w"], got["inside_h"]), (20.0, 8.0))
        got = coerce(clearance=0.5)                                       # another edit keeps the size
        self.assertEqual(got["shape"], db.DBox(0, 0, 20, 8))
        ell = db.DPolygon([db.DPoint(0, 0), db.DPoint(10, 0), db.DPoint(10, 4), db.DPoint(4, 4),
                           db.DPoint(4, 8), db.DPoint(0, 8)])
        got = coerce(shape=ell)
        got = coerce(inside_w=30.0)                                       # not a box: shows its bbox only
        self.assertEqual((got["shape"].bbox(), got["inside_w"]), (db.DBox(0, 0, 10, 8), 10.0))

    def test_place_makes_a_pcell(self):
        import klayout.db as db
        from klayout_tools.gen import guard_ring
        ly = db.Layout()
        top = ly.create_cell("T")
        inst, regs = guard_ring.place(ly, top, db.DBox(0, 0, 6, 3), label="", kind="ptap", pdk="sky130A")
        self.assertTrue(inst.is_pcell())
        self.assertEqual(inst.cell.basic_name(), "GUARD_RING")
        self.assertEqual(inst.pcell_parameters_by_name()["inside_w"], 6.0)
        whole = db.Box()
        for region in regs.values():
            whole += region.bbox()
        self.assertEqual(inst.bbox(), whole)            # the same ring guard_ring.ring describes


@needs_magic
class TestDRC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from klayout_tools import gen as klayout_gen
        klayout_gen.register()
        cls.work = tempfile.mkdtemp(prefix="gr_test_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _gds(self, name, params, extra=None):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell(name)
        c = ly.create_cell("GUARD_RING", "sky130_tools", params)
        top.insert(db.CellInstArray(c.cell_index(), db.Trans()))
        if extra:
            extra(ly, top)
        gds = os.path.join(self.work, name + ".gds")
        ly.write(gds)
        w = os.path.join(self.work, name)
        os.makedirs(w, exist_ok=True)
        return gds, w

    def test_drc_clean(self):
        from klayout_tools.verify import signoff as verify
        for name, params in shapes().items():
            with self.subTest(name):
                gds, w = self._gds(name, params)
                self.assertEqual(verify.klayout_drc(gds, name, w), {})
                self.assertEqual(verify.magic_drc(gds, name, w), {})

    def test_ring_is_the_body(self):
        """A tapless Magic nfet inside a p-tap ring: Magic DRC clean (the
        ring satisfies the latch-up rules) and the device's body is B."""
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools.verify import signoff as verify
        kmp.register()

        def nfet(ly, top):
            c = ly.create_cell("sky130_fd_pr__nfet_01v8", "sky130_magic", {"w": 1.0, "l": 0.5, "nf": 2, "guard": 0})
            top.insert(db.DCellInstArray(c.cell_index(), db.DTrans(db.DVector(4, 2.5))))

        name = "gr_body"
        gds, w = self._gds(name, {"shape": db.DBox(2.5, 1, 5.5, 4)}, nfet)
        self.assertEqual(verify.klayout_drc(gds, name, w), {})
        self.assertEqual(verify.magic_drc(gds, name, w), {})
        ly = db.Layout()
        ly.read(gds)
        ly.top_cell().flatten(-1, True)
        flat = gds.replace(".gds", "_flat.gds")
        ly.write(flat)
        _, devs = verify.extract(flat, name, w)
        self.assertEqual(len(devs), 2)
        self.assertEqual({d["b"] for d in devs}, {"B"})


if __name__ == "__main__":
    unittest.main()
