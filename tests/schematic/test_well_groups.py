"""PLC-2 shared body groups, including routed device pairs on both PDKs."""

from pathlib import Path
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, PDK_ROOT, REPO, db

from klayout_tools import pdk
from klayout_tools.core import props
from klayout_tools.schematic import check, importer, terminals, well_groups


@unittest.skipUnless(HAVE_MAGIC, "needs KLayout, Magic and a PDK")
class TestWellGroups(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="well_groups_")
        self.addCleanup(self.work.cleanup)

    def pair(self, name, polarity):
        import klayout_magic_pcells as kmp

        table = pdk.get(name)
        self.assertIsNotNone(kmp.register(name))
        work = Path(self.work.name) / f"{name}_{polarity}"
        work.mkdir()
        sky = name == "sky130A"
        length = "0.5" if sky else "0.5u"
        width = "1" if sky else "1u"
        model = table.model_prefix + polarity + ("fet_01v8" if sky else "fet_03v3")
        prefix = "XM" if sky else "M"
        schematic = work / "pair.spice"
        schematic.write_text(f".subckt pair D1 D2 G1 G2 S B\n"
                             f"{prefix}1 D1 G1 S B {model} L={length} W={width} nf=2\n"
                             f"{prefix}2 D2 G2 S B {model} L={length} W={width} nf=2\n.ends pair\n")
        layout = db.Layout()
        layout.dbu = 0.001
        top = layout.create_cell("pair")
        report, sc = importer.import_file(layout, top, schematic, name)
        self.assertEqual(report["unmapped"], [])
        members = importer.instances_by_name(top)
        pitch = 2.65 if sky else 3.2
        for x, inst in zip((0, pitch), members.values()):
            inst.dtrans = db.DTrans(x, 0)
        return layout, top, sc, table, members, schematic

    def test_refuse_then_regenerate_and_reopen(self):
        layout, top, sc, table, members, _ = self.pair("sky130A", "p")
        second = members["XM2"]
        inst_count = len(list(top.each_inst()))
        sc["instances"]["XM2"]["terminals"]["B"] = "VBIAS"
        with self.assertRaisesRegex(ValueError, "same schematic body net"):
            well_groups.make(layout, top, sc, table, members)
        sc["instances"]["XM2"]["terminals"]["B"] = "B"
        unrelated = top.shapes(layout.layer(*table.layer("diff"))).insert(db.DBox(1, -0.2, 1.3, 0.2))
        with self.assertRaisesRegex(ValueError, "unrelated diff geometry"):
            well_groups.make(layout, top, sc, table, members)
        unrelated.delete()
        via = top.shapes(layout.layer(*table.layer("via"))).insert(db.DBox(-0.1, 1.30, 0.1, 1.50))
        with self.assertRaisesRegex(ValueError, "land on an existing via cut"):
            well_groups.make(layout, top, sc, table, members)
        self.assertEqual(len(list(top.each_inst())), inst_count)
        self.assertIsNone(second.property(props.WELL_MEMBER))
        via.delete()

        second.dtrans = db.DTrans(2.3, 0.0)
        group = well_groups.make(layout, top, sc, table, members)
        implant = layout.layer(*table.layer("psdm"))
        self.assertEqual(group.cell.bbox(implant), db.Box(1060, -375, 1240, 375))
        self.assertEqual(well_groups.make(layout, top, sc, table, members), group)
        self.assertTrue(all(inst.pcell_parameters_by_name()["guard"] == 0 for inst in members.values()))
        bodies = [t for t in terminals.terminals(layout, top, sc, table) if t.name == "B"]
        self.assertEqual({t.instance for t in bodies}, set(members))
        self.assertEqual(len({(t.layer, str(t.at)) for t in bodies}), 1)

        second.dtrans = db.DTrans(3.0, 0.0)
        self.assertTrue(check.check(layout, top, sc, table).well_groups)
        with self.assertRaisesRegex(ValueError, "all members"):
            well_groups.make(layout, top, sc, table, ["XM2"])
        replacement = well_groups.make(layout, top, sc, table, members)
        self.assertEqual(well_groups.state(top, sc)[0][0][0], replacement)
        self.assertFalse(well_groups.state(top, sc)[1])
        gds = Path(self.work.name) / "groups.gds"
        layout.write(str(gds))
        fresh = db.Layout()
        fresh.read(str(gds))
        current, stale = well_groups.state(fresh.cell("pair"), sc)
        self.assertFalse(stale)
        self.assertEqual(set(current[0][1]), set(members))
        current[0][0].delete()
        self.assertEqual(len(well_groups.state(fresh.cell("pair"), sc)[1]), 2)

    def test_opt_in_on_import(self):
        import klayout_magic_pcells as kmp

        kmp.register("sky130A")
        layout = db.Layout()
        layout.dbu = 0.001
        top = layout.create_cell("ota5t")
        source = Path(REPO) / "designs/ota5t/sky130A/ota5t.spice"
        report, sc = importer.import_file(layout, top, source, "sky130A", grouped_taps=True)
        self.assertEqual(sorted(report["well_groups"]), [["XM1", "XM2", "XM5"], ["XM3", "XM4"]])
        self.assertEqual(report["well_groups_refused"], [])
        self.assertFalse(well_groups.state(top, sc)[1])

    @unittest.skipUnless(shutil.which("netgen"), "needs netgen for signoff")
    def test_pair_signoff(self):
        from klayout_tools import route
        from klayout_tools.verify import signoff

        for name in ("sky130A", "gf180mcuD"):
            if not (Path(PDK_ROOT) / name).is_dir():
                continue
            for polarity in ("n", "p"):
                with self.subTest(pdk=name, polarity=polarity):
                    layout, top, sc, table, members, schematic = self.pair(name, polarity)
                    group = well_groups.make(layout, top, sc, table, members)
                    well = db.Region(group.cell.shapes(layout.layer(*table.layer("nwell"))))
                    self.assertEqual(well.count(), 1 if polarity == "p" else 0)
                    _, failures = route.route_opens(layout, top, sc, table)
                    self.assertFalse(failures)
                    router = route.Router(layout, top, table)
                    preview, refused = route.fix_min_area(router, insert=False)
                    if name == "gf180mcuD" and polarity == "p":
                        self.assertEqual([layer for layer, _ in preview], ["metal1"] * 4)
                    self.assertEqual(refused, [])
                    self.assertEqual(route.fix_min_area(router), (preview, []))
                    self.assertEqual(route.fix_min_area(router), ([], []))
                    result = check.check(layout, top, sc, table)
                    self.assertTrue(result.clean, result.summary())
                    labels = route.label_ports(router, route.net_terminals(layout, top, sc, table), sc["ports"])
                    self.assertIn("B", labels)
                    work = schematic.parent
                    gds = work / "pair.gds"
                    layout.write(str(gds))
                    self.assertEqual(signoff.magic_drc(gds, "pair", work, pdk=name), {})
                    self.assertEqual(signoff.klayout_drc(gds, "pair", work, pdk=name), {})
                    self.assertTrue(signoff.netgen_compare(gds, "pair", schematic, work / "netgen", pdk=name)[0])
                    self.assertTrue(signoff.klayout_lvs(gds, "pair", schematic, work / "lvs", pdk=name)[0])
