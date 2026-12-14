"""Standard cells in schematic-driven layout (SCH-4), sky130A and gf180mcuD.

* A standard cell of the map's libraries maps to its library's GDS cell, its terminals the ports of the
  library's SPICE subcircuit in order; a name the library does not have stays unmapped.
* A two-inverter chain imports as two instances of the library cells (copied into the layout), linked in the
  sidecar; the pins are found from the cells' labels on metal, the well pins left out.
* A netlist that includes the library's SPICE keeps the cells as cells instead of flattening them to transistors.
* Re-importing changes nothing; a cell changed in the schematic (inv_2 to inv_1) is replaced where it was.
* Two cells abutted share their power rails: only the signal between them is open.
* Place in row: the cells on the site grid in abutted rows, every other row flipped, taps at both ends and within
  the latch-up distance, gf180mcuD's end caps; placing again replaces the taps; mixed libraries are refused.
* LVS netlists: the definitions of the cells used appended from the library, cells within cells too; the
  gf180mcuD deck gets the cells' transistors as M elements.

    python3 -m unittest tests.schematic.test_stdcells      (a few seconds)
"""

import os
import tempfile
import unittest

from klayout_tools.core import pdk as core_pdk

HD = os.path.join(core_pdk.root(), "sky130A", "libs.ref", "sky130_fd_sc_hd")
MCU = os.path.join(core_pdk.root(), "gf180mcuD", "libs.ref", "gf180mcu_fd_sc_mcu7t5v0")

SKY = """.subckt chain in out VPWR VGND
x1 in VGND VGND VPWR VPWR mid sky130_fd_sc_hd__inv_4
x2 mid VGND VGND VPWR VPWR out sky130_fd_sc_hd__inv_2
.ends
"""
GF = """.subckt chain in out VDD VSS
x1 in mid VDD VDD VSS VSS gf180mcu_fd_sc_mcu7t5v0__inv_4
x2 mid out VDD VDD VSS VSS gf180mcu_fd_sc_mcu7t5v0__inv_2
.ends
"""
HD_INV4_WIDTH = 2.30      # the LEF's SIZE of sky130_fd_sc_hd__inv_4 (its cell box includes the wells)


def _import(text, pdk, layout=None, top=None):
    import klayout.db as db
    from klayout_tools.schematic import importer
    layout = layout or db.Layout()
    top = top or layout.create_cell("chain")
    with tempfile.NamedTemporaryFile("w", suffix=".spice", delete=False) as f:
        f.write(text)
    try:
        report, sc = importer.import_file(layout, top, f.name, pdk)
    finally:
        os.unlink(f.name)
    return layout, top, report, sc


def _terminals(layout, top, sc, pdk):
    from klayout_tools import pdk as rules
    from klayout_tools.schematic import terminals
    return {(t.instance, t.name): t for t in terminals.terminals(layout, top, sc, rules.get(pdk))}


@unittest.skipUnless(os.path.isdir(HD) and os.path.isdir(MCU), "needs sky130A and gf180mcuD standard cells")
class TestStdcells(unittest.TestCase):
    def test_map_entry(self):
        from klayout_tools.schematic.devmap import DeviceMap
        e = DeviceMap.load("sky130A").entry("SKY130_FD_SC_HD__INV_4")
        self.assertEqual((e["kind"], e["library"], e["cell"]), ("stdcell", "sky130_fd_sc_hd", "sky130_fd_sc_hd__inv_4"))
        self.assertEqual(e["terminals"], ["A", "VGND", "VNB", "VPB", "VPWR", "Y"])
        e = DeviceMap.load("gf180mcuD").entry("gf180mcu_fd_sc_mcu7t5v0__inv_4")
        self.assertEqual(e["terminals"], ["I", "ZN", "VDD", "VNW", "VPW", "VSS"])
        self.assertIsNone(DeviceMap.load("sky130A").entry("sky130_fd_sc_hd__no_such_cell"))

    def test_unknown_cell_unmapped(self):
        _, _, report, _ = _import(SKY.replace("inv_2", "no_such_cell"), "sky130A")
        self.assertEqual(report["added"], ["x1"])
        self.assertEqual(report["unmapped"], ["x2 (sky130_fd_sc_hd__no_such_cell)"])

    def _check_chain(self, text, pdk, signal, supplies, wells):
        layout, top, report, sc = _import(text, pdk)
        self.assertEqual(sorted(report["added"]), ["x1", "x2"])
        self.assertEqual(report["unmapped"], [])
        cells = sorted(i.cell.name for i in top.each_inst())
        self.assertEqual([c.rsplit("__", 1)[1] for c in cells], ["inv_2", "inv_4"])
        self.assertFalse(any(i.is_pcell() for i in top.each_inst()))
        spec = sc["instances"]["x1"]
        self.assertEqual(spec["kind"], "stdcell")
        self.assertEqual(spec["terminals"][signal[0]], "in")
        self.assertEqual(spec["terminals"][signal[1]], "mid")
        got = _terminals(layout, top, sc, pdk)
        for inst in ("x1", "x2"):
            for name in signal + supplies:
                self.assertIn((inst, name), got)
            for name in wells:
                self.assertNotIn((inst, name), got)
        return layout, top, sc

    def test_chain_sky130(self):
        self._check_chain(SKY, "sky130A", ("A", "Y"), ("VPWR", "VGND"), ("VPB", "VNB"))

    def test_chain_gf180(self):
        self._check_chain(GF, "gf180mcuD", ("I", "ZN"), ("VDD", "VSS"), ("VNW", "VPW"))

    def test_library_spice_included(self):
        spice = os.path.join(HD, "spice", "sky130_fd_sc_hd.spice")
        text = SKY.replace(".ends", ".ends\n.include %s" % spice, 1)
        _, top, report, sc = _import(text, "sky130A")
        self.assertEqual(sorted(report["added"]), ["x1", "x2"])
        self.assertEqual({s["kind"] for s in sc["instances"].values()}, {"stdcell"})

    def test_reimport_and_swap(self):
        import klayout.db as db
        from klayout_tools.schematic import importer
        layout, top, _, sc = _import(SKY, "sky130A")
        x2 = importer.instances_by_name(top)["x2"]
        x2.transform(db.DTrans(10.0, 20.0))
        where = x2.dbbox()
        _, _, report, sc = _import(SKY, "sky130A", layout, top)
        self.assertEqual(sorted(report["unchanged"]), ["x1", "x2"])
        self.assertEqual(report["added"], [])
        with tempfile.NamedTemporaryFile("w", suffix=".spice", delete=False) as f:
            f.write(SKY.replace("inv_2", "inv_1"))
        try:
            report, sc = importer.eco(layout, top, sc, f.name, "sky130A")
        finally:
            os.unlink(f.name)
        self.assertEqual(report["replaced"], ["x2"])
        new = importer.instances_by_name(top)["x2"]
        self.assertEqual(new.cell.name, "sky130_fd_sc_hd__inv_1")
        self.assertAlmostEqual(new.dbbox().left, where.left, places=3)
        self.assertAlmostEqual(new.dbbox().top, where.top, places=3)

    def test_abutted_cells_share_rails(self):
        import klayout.db as db
        from klayout_tools import pdk as rules
        from klayout_tools.schematic import check, importer
        layout, top, _, sc = _import(SKY, "sky130A")
        have = importer.instances_by_name(top)
        for name, x in (("x1", 0.0), ("x2", HD_INV4_WIDTH)):
            inst = have[name]
            inst.dcplx_trans = db.DCplxTrans(db.DVector(x, 0.0))
        res = check.check(layout, top, sc, rules.get("sky130A"))
        self.assertEqual(sorted(res.opens), ["mid"])
        self.assertEqual(res.shorts, [])


def chain(pdk, n):
    """A netlist of ``n`` inverters (inv_1, inv_2, inv_4 in turn) in a chain."""
    if pdk == "sky130A":
        lines = ["x%d n%d VGND VGND VPWR VPWR n%d sky130_fd_sc_hd__inv_%d" % (i, i, i + 1, (1, 2, 4)[i % 3])
                 for i in range(n)]
    else:
        lines = ["x%d n%d n%d VDD VDD VSS VSS gf180mcu_fd_sc_mcu7t5v0__inv_%d" % (i, i, i + 1, (1, 2, 4)[i % 3])
                 for i in range(n)]
    return ".subckt rows a b VPWR VGND VDD VSS\n" + "\n".join(lines) + "\n.ends\n"


def placed_rows(pdk, n=40, rows=3):
    """(layout, top, sidecar, report): ``chain(pdk, n)`` imported and placed in ``rows`` rows."""
    from klayout_tools.schematic import importer, stdcells
    layout, top, _, sc = _import(chain(pdk, n), pdk)
    report = stdcells.place_in_row(layout, top, list(importer.instances_by_name(top).values()), pdk, rows=rows)
    return layout, top, sc, report


@unittest.skipUnless(os.path.isdir(HD) and os.path.isdir(MCU), "needs sky130A and gf180mcuD standard cells")
class TestPlaceInRow(unittest.TestCase):
    def _rows(self, pdk, endcaps):
        import klayout.db as db
        from klayout_tools import pdk as rules
        from klayout_tools.core import props
        from klayout_tools.pdk import stdcells
        layout, top, sc, report = placed_rows(pdk)
        conf = stdcells.library_of(pdk, report["library"] + "__")
        sizes, (sw, h) = stdcells.lef(pdk, report["library"])
        lu = rules.get(pdk).um(conf.get("lu_rule", "lu_max"))
        self.assertEqual(report["rows"], 3)
        rows = {}
        for inst in top.each_inst():
            w = sizes[inst.cell.name][0]
            box = inst.dcplx_trans * db.DBox(0, 0, w, h)
            self.assertAlmostEqual(box.left / sw, round(box.left / sw), places=6)      # on the site grid
            self.assertAlmostEqual(box.bottom / h, round(box.bottom / h), places=6)
            k = int(round(box.bottom / h))
            t = inst.dcplx_trans
            self.assertEqual((t * db.DPoint(0, 1)).y < (t * db.DPoint(0, 0)).y, k % 2 == 1)   # every other row flipped
            rows.setdefault(k, []).append((box, inst.property(props.STDCELL_FILL)))
        self.assertEqual(len(rows), 3)
        for k, items in rows.items():
            items.sort(key=lambda t: t[0].left)
            for (a, _), (b, _) in zip(items, items[1:]):
                self.assertAlmostEqual(a.right, b.left, places=6)                       # abutted, no overlap
            kinds = [f for _, f in items]
            self.assertEqual(kinds[:2] if endcaps else kinds[:1], ["endcap", "tap"] if endcaps else ["tap"])
            self.assertEqual(kinds[-1], "endcap" if endcaps else "tap")
            taps = [b for b, f in items if f == "tap"]
            for a, b in zip(taps, taps[1:]):
                self.assertLessEqual(b.left - a.right, 2 * lu + 1e-6)
        self.assertEqual(report["endcaps"], 6 if endcaps else 0)
        return layout, top, report

    def test_rows_sky130(self):
        self._rows("sky130A", endcaps=False)

    def test_rows_gf180(self):
        self._rows("gf180mcuD", endcaps=True)

    def test_place_again(self):
        from klayout_tools.schematic import importer, stdcells
        layout, top, report = self._rows("sky130A", endcaps=False)
        count = sum(1 for _ in top.each_inst())
        again = stdcells.place_in_row(layout, top, list(importer.instances_by_name(top).values()), "sky130A",
                                      rows=3)
        self.assertEqual(again["box"], report["box"])
        self.assertEqual(sum(1 for _ in top.each_inst()), count)
        two = stdcells.place_in_row(layout, top, list(importer.instances_by_name(top).values()), "sky130A",
                                    rows=2)
        self.assertEqual(two["rows"], 2)
        self.assertEqual((two["box"].left, two["box"].top), (report["box"].left, report["box"].top - 2.72))

    def test_rails_shared(self):
        from klayout_tools import pdk as rules
        from klayout_tools.schematic import check
        layout, top, sc, _ = placed_rows("sky130A", n=6, rows=2)
        res = check.check(layout, top, sc, rules.get("sky130A"))
        self.assertNotIn("VPWR", res.opens)          # the flipped row shares the VPWR rail
        self.assertIn("VGND", res.opens)             # the two VGND rails are apart
        self.assertEqual(res.shorts, [])

    def test_untapped(self):
        """A standard cell whose row has no well tap is a finding of the check (its wells float: LVS fails on
        VPB/VNB while the connectivity is complete); Place in row clears it, and a row whose taps are deleted
        has it again."""
        from klayout_tools import pdk as rules
        from klayout_tools.core import props
        from klayout_tools.schematic import check, importer, stdcells
        for pdk, text in (("sky130A", SKY), ("gf180mcuD", GF)):
            with self.subTest(pdk):
                layout, top, _, sc = _import(text, pdk)
                res = check.check(layout, top, sc, rules.get(pdk))
                self.assertEqual([n for n, _ in res.untapped], ["x1", "x2"])
                self.assertFalse(res.clean)
                self.assertIn("2 standard cells in a row without a well tap", res.summary())
                stdcells.place_in_row(layout, top, list(importer.instances_by_name(top).values()), pdk, rows=1)
                self.assertEqual(check.check(layout, top, sc, rules.get(pdk)).untapped, [])
                for inst in [i for i in top.each_inst() if i.property(props.STDCELL_FILL)]:
                    inst.delete()
                self.assertEqual([n for n, _ in check.check(layout, top, sc, rules.get(pdk)).untapped],
                                 ["x1", "x2"])

    def test_refused(self):
        import klayout.db as db
        from klayout_tools.schematic import importer, stdcells
        layout, top, _, _ = _import(SKY, "sky130A")
        insts = list(importer.instances_by_name(top).values())
        # a cell of another library (hvl: the pinned image has no sky130_fd_sc_hdll)
        other = stdcells.load(layout, "sky130A", "sky130_fd_sc_hvl", "sky130_fd_sc_hvl__inv_1")
        insts.append(top.insert(db.DCellInstArray(other.cell_index(), db.DTrans())))
        with self.assertRaises(ValueError):
            stdcells.place_in_row(layout, top, insts, "sky130A")
        with self.assertRaises(ValueError):
            stdcells.place_in_row(layout, top, [], "sky130A")


@unittest.skipUnless(os.path.isdir(HD) and os.path.isdir(MCU), "needs sky130A and gf180mcuD standard cells")
class TestLvsNetlist(unittest.TestCase):
    def test_definitions_added(self):
        from klayout_tools.pdk import stdcells
        text = SKY.replace("inv_2", "nand2_1") + ".end\n"
        got = stdcells.with_definitions(text, "sky130A")
        self.assertEqual(got.lower().count(".subckt sky130_fd_sc_hd__"), 2)
        self.assertTrue(got.rstrip().endswith(".end"))
        self.assertLess(got.index("sky130_fd_sc_hd__nand2_1 A B"), got.rindex(".end"))
        self.assertEqual(stdcells.with_definitions(got, "sky130A"), got)          # defined already: unchanged
        plain = ".subckt t a b\nR1 a b 1k\n.ends\n"
        self.assertEqual(stdcells.with_definitions(plain, "sky130A"), plain)

    def test_cells_inside_cells(self):
        """Library cells that instantiate other library cells bring those along."""
        from klayout_tools.pdk import stdcells
        path = stdcells.spice_path("sky130A", "sky130_fd_sc_hd")
        texts = stdcells.subckt_texts(path)
        outer = next(n for n, t in sorted(texts.items()) if stdcells._models(t)[1] & set(texts))
        inner = stdcells._models(texts[outer])[1] & set(texts)
        got = stdcells.with_definitions(".subckt t a\nx1 a %s\n.ends\n" % outer, "sky130A").lower()
        for name in inner:
            self.assertIn(".subckt %s " % name, got)

    def test_gf180_deck_reads_mos(self):
        """The cells' transistors become M elements for the gf180mcuD deck; the schematic's own lines stay."""
        from klayout_tools.pdk import stdcells
        from klayout_tools.verify.signoff import _for_deck
        own = "XM1 d g s b nfet_03v3 W=1u L=0.28u"
        got = _for_deck("%s\n%s\nX_i_0_0 ZN I VSS VPW nfet_05v0 W=8.2e-07 L=6e-07\nx1 a b c\n" % (own, stdcells.MARK),
                        "gf180mcuD")
        self.assertEqual(got.splitlines(), [own, stdcells.MARK, "M_i_0_0 ZN I VSS VPW nfet_05v0 W=8.2e-07 L=6e-07",
                                            "x1 a b c"])


if __name__ == "__main__":
    unittest.main()
