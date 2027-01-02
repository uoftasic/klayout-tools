"""Empty area filled with decaps that go to the schematic too (``power.fill``, GEN-3): blocks as large as computed, in
the free space only, cluttered cells as clean after as before in both decks, and the whole way on both PDKs: an xschem
sheet imported, its layout filled, the sheet and the layout still one, LVS of a filled cell in both engines.

    python3 -m unittest tests.power.test_fill
"""

import glob
import os
import random
import shutil
import tempfile
import unittest
from unittest import mock

from tests.gen.test_metal_mesh import HAVE_GF
from tests.power._util import HAVE_MAGIC, REPO
from tests.power.test_decap import CHIP_RULES, _register
from tests.schematic.test_sheet import have, read
from tests.schematic.test_xprobe import _free_port

PDKS = ["sky130A"] + (["gf180mcuD"] if HAVE_GF else [])


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestFind(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for pdk in PDKS:
            _register(pdk)

    def find(self, w, h, device="nfet_01v8", walls=(), pdk="sky130A", **kw):
        import klayout.db as db
        from klayout_tools.power import fill
        region = db.Region()
        for x0, y0, x1, y1 in walls:
            region.insert(db.DBox(x0, y0, x1, y1).to_itype(0.001))
        return fill.find(db.Region(db.DBox(0, 0, w, h).to_itype(0.001)), region, device, pdk, **kw)

    def test_as_drawn(self):
        """``fit`` computes the outline ``decap.draw`` draws, inside the rectangle, for every device."""
        from klayout_tools.power import decap, fill
        rnd = random.Random(3)
        for pdk in PDKS:
            for device in decap.devices(pdk):
                for _ in range(4):
                    w, h = rnd.uniform(20, 110), rnd.uniform(14, 110)
                    got = fill.fit(device, rnd.choice((1, 4, 6.3)) if "fet" in device else 0, w, h, pdk)
                    with self.subTest(device, w=w, h=h):
                        self.assertIsNotNone(got)
                        b = fill.Block(device, *got[:5], None)
                        f = decap.sized(device, b.w, b.l, b.m, pdk, **b.kw)
                        self.assertEqual((f.rows, f.C_fF), (b.rows, b.C_fF))
                        self.assertAlmostEqual(f.bbox.width(), got[5], delta=0.011)
                        self.assertAlmostEqual(f.bbox.height(), got[6], delta=0.011)
                        self.assertTrue(got[5] <= w + 1e-6 and got[6] <= h + 1e-6)

    def test_where(self):
        import klayout.db as db
        from klayout_tools.power import fill
        walls = [(40, 0, 50, 60), (0, 60, 50, 64)]                  # the free part is an L
        got = self.find(120, 100, walls=walls, gap=0.5)
        apart = fill.apart("nfet_01v8", "sky130A")
        self.assertGreaterEqual(len(got), 3)
        for i, a in enumerate(got):
            self.assertTrue(a.box.inside(db.DBox(0, 0, 120, 100)))
            for w in walls:
                self.assertFalse(a.box.enlarged(0.499, 0.499).overlaps(db.DBox(*w)))
            for b in got[:i]:
                self.assertFalse(a.box.enlarged(0.499 + apart, 0.499 + apart).overlaps(b.box))
        self.assertTrue(any(b.box.right < 40 and b.box.top < 60 for b in got))
        total = sum(b.box.area() for b in got)
        self.assertGreater(total, 0.8 * (120 * 100 - 10 * 60 - 50 * 4))

    def test_options(self):
        full = self.find(200, 100)
        self.assertTrue(all(max(b.box.width(), b.box.height()) <= 100 for b in full))
        small = self.find(200, 100, side=40)
        self.assertGreater(len(small), len(full))
        self.assertTrue(all(max(b.box.width(), b.box.height()) <= 40 for b in small))
        self.assertEqual(len(self.find(200, 100, side=40, count=3)), 3)
        want = 20.0
        got = sum(b.C_fF for b in self.find(200, 100, target=want)) / 1000
        self.assertTrue(want <= got < 1.15 * want, got)
        self.assertEqual(self.find(200, 100, walls=[(0, 0, 200, 100)]), [])
        self.assertEqual(self.find(3, 3), [])
        mim = self.find(60, 60, "cap_mim_m3_1", l=8)
        self.assertTrue(mim and all(max(b.w, b.l) <= 8 for b in mim))

    def test_what_is_in_the_way(self):
        """Wells, devices and lower metals keep a transistor block away, and only its own metals a MIM block."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import fill
        T = pdk_rules.get("sky130A")
        window = db.DBox(-20, -20, 30, 30)
        for layer, mos, mim in (("nwell", True, False), ("poly", True, False), ("met2", True, False),
                                ("met3", False, True), ("met4", False, True), ("met5", False, False),
                                ("capm", False, True)):
            ly = db.Layout()
            top = ly.create_cell("TOP")
            sub = ly.create_cell("SUB")
            sub.shapes(ly.layer(*T.layer(layer))).insert(db.DBox(0, 0, 10, 10))
            top.insert(db.CellInstArray(sub.cell_index(), db.Trans()))
            for device, hit in (("nfet_01v8", mos), ("cap_mim_m3_1", mim)):
                got = fill.blocked(ly, top, window, device, "sky130A")
                self.assertEqual(not got.is_empty(), hit, (layer, device))
                if hit:
                    grown = got.bbox().to_dtype(ly.dbu)
                    self.assertGreaterEqual(-grown.left, T.width_space(layer)[1] - 1e-9)


def clutter(pdk, seed):
    """A cell with random devices, MIM capacitors and wires on every metal."""
    import klayout.db as db
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.power import decap
    T, rnd = pdk_rules.get(pdk), random.Random(seed)
    ly = db.Layout()
    ly.dbu = 0.001
    top, got = ly.create_cell("TOP"), db.Region()

    def put(box, insert):
        for _ in range(20):
            at = db.Trans(rnd.randrange(0, 90000, 10), rnd.randrange(0, 90000, 10))
            if (db.Region(box.transformed(at).enlarged(8000, 8000)) & got).is_empty():
                got.insert(box.transformed(at))
                insert(at)
                return
    for kind, n in (("mos", 3), ("mim", 2)):
        for _ in range(n):
            device = rnd.choice(decap.devices(pdk, kind))
            params = {"w": rnd.choice([5, 7.5]), "l": rnd.choice([5, 8])} if kind == "mim" else {
                "w": rnd.choice([2, 5]), "l": rnd.choice([1, 2]), "nf": rnd.choice([1, 3]), "guard": 1}
            c = ly.create_cell(T.model_prefix + device, decap.LIBRARY[pdk], params)
            put(c.bbox(), lambda at: top.insert(db.CellInstArray(c.cell_index(), at)))
    for metal in (s[0] for s in T.stack):
        for _ in range(3):
            w, h = int(1000 * max(T.um(metal + "_w"), rnd.choice([0.5, 2, 3.5]))), rnd.randrange(5000, 40000, 10)
            box = db.Box(0, 0, *((w, h) if rnd.random() < 0.5 else (h, w)))
            put(box, lambda at: top.shapes(ly.layer(*T.layer(metal))).insert(box.transformed(at)))
    return ly, top


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestClean(unittest.TestCase):
    """Cells full of clutter filled without any extra spacing: no new finding in the PDK's deck or Magic."""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="fill_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def clean(self, pdk, seed):
        import klayout.db as db
        from klayout_tools.power import decap, fill
        from klayout_tools.verify import signoff
        _register(pdk)
        ly, top = clutter(pdk, seed)

        def drc(tag):
            gds, out = os.path.join(self.work, tag + ".gds"), []
            ly.write(gds)
            for run in (signoff.klayout_drc, signoff.magic_drc):
                folder = os.path.join(self.work, tag + run.__name__)
                os.makedirs(folder)
                out.append(run(gds, "TOP", folder, pdk=pdk))
            return out
        before = drc("before")
        area = db.DBox(0, 0, 100, 100)
        mos = decap.devices(pdk, "mos")
        for device in (mos[seed % len(mos)], mos[(seed + 1) % len(mos)], *decap.devices(pdk, "mim")):
            walls = fill.blocked(ly, top, area, device, pdk)
            blocks = fill.find(db.Region(area.to_itype(ly.dbu)), walls, device, pdk, gap=0, side=45, count=4)
            self.assertTrue(blocks, device)
            for b in blocks:
                c = ly.create_cell("FILL")
                at = decap.draw(ly, c, device, b.w, b.l, b.m, pdk, **b.kw).bbox
                top.insert(db.DCellInstArray(c.cell_index(), db.DTrans(b.box.left - at.left, b.box.bottom - at.bottom)))
        for was, now in zip(before, drc("after")):
            self.assertEqual({k: v for k, v in now.items() if k not in CHIP_RULES and v > was.get(k, 0)}, {})

    def test_sky130(self):
        self.clean("sky130A", 2)

    @unittest.skipUnless(HAVE_GF, "needs gf180mcuD")
    def test_gf180(self):
        self.clean("gf180mcuD", 1)


@unittest.skipUnless(HAVE_MAGIC and have("sky130A"), "needs klayout, Magic, xschem and sky130A")
class TestSchematicAndLayout(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="fill_")
        self.addCleanup(shutil.rmtree, self.work, True)
        patch = mock.patch.dict(os.environ, KT_XSCHEM_PORT=str(_free_port()))      # nobody's xschem
        patch.start()
        self.addCleanup(patch.stop)

    def imported(self, design="ota5t", pdk="sky130A", cell=None, sch=None):
        """(session, layout, cell, its path, the sheet's) of a copy of a reference design, imported."""
        import klayout.db as db
        from klayout_tools.schematic.session import Session
        _register(pdk)
        folder = os.path.join(self.work, design + pdk)
        os.makedirs(folder)
        for f in glob.glob(os.path.join(REPO, "designs", design, pdk, "*.s[cpy]*")):
            shutil.copy(f, folder)
        cell = cell or design
        path = os.path.join(folder, sch or cell + ".sch")
        ly = db.Layout()
        ly.dbu = 0.001
        ly.technology_name = pdk
        top = ly.create_cell(cell)
        gds = os.path.join(folder, "x.gds")
        ly.write(gds)
        s = Session()
        s.import_netlist(ly, top, path, gds, pdk=pdk)
        return s, ly, top, gds, path

    def test_whole_way(self):
        import klayout.db as db
        from klayout_tools.power import fill
        from klayout_tools.schematic import importer
        for pdk in PDKS:
            for design, cell, devices in (("ota5t", "ota5t", 0), ("hier_inv", "top", 1)):
                with self.subTest(pdk=pdk, design=design):
                    s, ly, top, gds, sch = self.imported(design, pdk, cell)
                    was = {n: (i.dcplx_trans, i.cell.name) for n, i in importer.instances_by_name(top).items()}
                    area = top.dbbox().enlarged(20, 20)
                    shorts = s.check(ly, top, gds).shorts
                    total = []
                    for device in (("nfet_01v8", "cap_mim_m3_1"), ("pfet_03v3", "cap_mim_2p0fF"))[pdk != "sky130A"]:
                        f = fill.Fill(s, ly, top, gds)
                        self.assertEqual(f.supplies(), ("VDD", "VSS"))
                        before = read(sch)
                        blocks = f.plan(area, device, count=3)
                        self.assertTrue(blocks)
                        self.assertEqual(read(sch), before)
                        rep = f.apply(blocks, "VDD", "VSS")
                        self.assertEqual(read(rep["backup"]), before)
                        self.assertEqual(sorted(rep["update"]["added"]), sorted(rep["added"]))
                        for key in ("updated", "removed", "unmapped", "replaced", "rewired", "renamed"):
                            self.assertFalse(rep["update"][key], key)
                        placed = importer.instances_by_name(top)
                        for name, b in zip(rep["added"], blocks):
                            self.assertEqual(placed[name].cell.basic_name(), "DECAP")
                            box = placed[name].dbbox()
                            self.assertLess(max(abs(box.left - b.box.left), abs(box.top - b.box.top)), 0.012)
                        total += rep["added"]
                    placed = importer.instances_by_name(top)
                    self.assertEqual({n: (i.dcplx_trans, i.cell.name) for n, i in placed.items() if n in was}, was)
                    self.assertEqual(len(placed), len(was) + len(total))
                    res = s.check(ly, top, gds)
                    self.assertEqual(len(res.shorts), len(shorts))
                    self.assertFalse(s.stale(ly, gds, top))
                    rep = s.update(ly, top, path=gds)               # an ordinary update changes nothing
                    self.assertEqual((rep["added"], rep["updated"], rep["removed"]), ([], [], []))

    def test_refused(self):
        """What can't be filled says why, and leaves the sheet, the link and the cell as they were."""
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.core import limits
        from klayout_tools.power import fill
        from klayout_tools.schematic import importer, xschem
        s, ly, top, gds, sch = self.imported()
        f = fill.Fill(s, ly, top, gds)
        area = top.dbbox().enlarged(20, 20)
        blocks = f.plan(area, "nfet_01v8", count=2)
        was = (read(sch), sorted(importer.instances_by_name(top)), s.overrides(ly, top, gds))

        def same():
            self.assertEqual((read(sch), sorted(importer.instances_by_name(top)), s.overrides(ly, top, gds)), was)
        for high, low, why in (("VDD", "VDD", "both plates"), ("VDD", "GND", "GND is no named net"),
                               ("VDD", "VINP", "substrate")):
            with self.assertRaisesRegex(fill.FillError, why):
                f.apply(blocks, high, low)
            same()
        with self.assertRaisesRegex(fill.FillError, "no blocks"):
            f.apply([], "VDD", "VSS")
        with mock.patch("klayout_tools.schematic.sheet.open_in_xschem", side_effect=xschem.XschemError("unsaved")):
            with self.assertRaisesRegex(xschem.XschemError, "unsaved"):
                f.apply(blocks, "VDD", "VSS")
        same()
        with mock.patch.object(s, "update", side_effect=RuntimeError("no such PCell")):     # after the sheet is written
            with self.assertRaisesRegex(RuntimeError, "no such PCell"):
                f.apply(blocks, "VDD", "VSS")
        same()
        for kw, why in (({"gap": -1}, "spacing"), ({"side": 0}, "side"), ({"count": 0}, "blocks")):
            with self.assertRaisesRegex(fill.FillError, why):
                f.plan(area, "nfet_01v8", **kw)
        limits.set(ly, pdk_rules.get("sky130A"), "met3", ["*nfet*"])
        refused = {d for d, why in f.devices().items() if why}
        self.assertIn("cap_mim_m3_1", refused)
        self.assertIn("nfet_01v8", refused)
        self.assertNotIn("pfet_01v8", refused)
        with self.assertRaisesRegex(fill.FillError, "highest metal"):
            f.plan(area, "cap_mim_m3_1")
        with open(sch, "a") as out:
            out.write("T {edited} 0 0 0 0 0.2 0.2 {}\n")
        with self.assertRaisesRegex(LookupError, "Update from schematic first"):
            fill.Fill(s, ly, top, gds)
        s, ly, top, gds, _ = self.imported("ldo", sch="ldo.spice")
        with self.assertRaisesRegex(LookupError, "netlist"):
            fill.Fill(s, ly, top, gds)

    def test_rooms(self):
        """A decap in a room's free space is no stranger there."""
        from klayout_tools.power import fill
        from klayout_tools.schematic import rooms
        s, ly, top, gds, _ = self.imported("hier_inv", cell="top")
        path, room = sorted(rooms.read(ly, top).items())[0]
        rooms._set_box(ly, top, room, room["box"].enlarged(30, 30))
        data = s.link(ly, gds, top)["sidecar"]
        before = rooms.placement(ly, top, data)
        f = fill.Fill(s, ly, top, gds)
        blocks = f.plan(f.room(path), "nfet_01v8", count=1)
        self.assertTrue(blocks)
        f.apply(blocks, "VDD", "VSS")
        self.assertEqual(rooms.placement(ly, top, s.link(ly, gds, top)["sidecar"]), before)

    def test_lvs(self):
        """A cell that is all decap, from a sheet with two pins: the filled layout is the sheet, in both engines."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.power import fill
        from klayout_tools.schematic import importer, xschem
        from klayout_tools.schematic.session import Session
        from klayout_tools.verify import signoff
        for pdk, device in (("sky130A", "nfet_01v8"), ("gf180mcuD", "cap_mim_2p0fF"))[:len(PDKS)]:
            with self.subTest(pdk):
                _register(pdk)
                folder = os.path.join(self.work, pdk)
                os.makedirs(folder)
                sch, gds = os.path.join(folder, "dcap.sch"), os.path.join(folder, "dcap.gds")
                with open(sch, "w") as f:
                    f.write("v {xschem version=3.4.4 file_version=1.2\n}\nG {}\nK {}\nV {}\nS {}\nE {}\n"
                            "C {iopin.sym} 0 0 0 0 {name=p1 lab=VDD}\nC {iopin.sym} 0 40 0 0 {name=p2 lab=VSS}\n")
                ly = db.Layout()
                ly.dbu = 0.001
                ly.technology_name = pdk
                top = ly.create_cell("dcap")
                ly.write(gds)
                s = Session()
                s.import_netlist(ly, top, sch, gds, pdk=pdk)
                f = fill.Fill(s, ly, top, gds)
                rep = f.apply(f.plan(db.DBox(0, 0, 60, 45), device, count=1), "VDD", "VSS")
                T = pdk_rules.get(pdk)
                inst = importer.instances_by_name(top)[rep["added"][0]]
                high = {"G": "VDD", "S": "VSS", "P": "VDD", "M": "VSS"}
                pins = []                                       # the block's pins, named as the sheet's nets
                for ld in T.label.values():
                    for sh in inst.cell.shapes(ly.layer(*ld)).each():
                        if sh.is_text() and sh.text.string in high:
                            at = inst.dcplx_trans * sh.dtext.position()
                            pins.append((ly.layer(*ld), high[sh.text.string], at))
                self.assertEqual(sorted(n for _, n, _ in pins), ["VDD", "VSS"])
                for li, net, at in pins:
                    top.shapes(li).insert(db.DText(net, db.DTrans(at.x, at.y)))
                flat = os.path.join(folder, "flat.gds")
                ly.write(flat)
                ref = xschem.netlist(sch, pdk, os.path.join(folder, "ref"))
                ok, info = signoff.klayout_lvs(flat, "dcap", ref, os.path.join(folder, "kl"), pdk=pdk)
                self.assertTrue(ok, info["circuits"])
                ok, log = signoff.netgen_compare(flat, "dcap", ref, os.path.join(folder, "ng"), pdk=pdk)[:2]
                self.assertTrue(ok, log)


if __name__ == "__main__":
    unittest.main()
