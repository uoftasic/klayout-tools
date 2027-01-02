"""The Device setup model (``schematic.device_setup``): groups to the constraint file, power kinds to the
overrides, on the 5T OTA's netlist (sky130A) and the buck stage.

    python3 -m unittest tests.schematic.test_device_setup
"""

import os
import shutil
import tempfile
import unittest

from tests.gen.test_metal_mesh import HAVE_GF
from tests.power._util import HAVE_MAGIC, REPO

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice")
BUCK = os.path.join(REPO, "designs", "buck", "sky130A", "buck_hw.spice")


class TestPairs(unittest.TestCase):
    def test_parse_and_format(self):
        from klayout_tools.schematic import device_setup as ds
        self.assertEqual(ds.parse_pairs("XM1=XM2, XM3 XM4;"), [["XM1", "XM2"], ["XM3", "XM4"]])
        self.assertEqual(ds.format_pairs([["a", "b"]]), "a=b")
        with self.assertRaises(ValueError):
            ds.parse_pairs("XM1=XM2=XM3")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestSetup(unittest.TestCase):
    def setUp(self):
        import klayout_magic_pcells as kmp
        kmp.register("sky130A")
        self.work = tempfile.mkdtemp(prefix="setup_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def _import(self, source, name):
        import klayout.db as db
        from klayout_tools.schematic.session import Session
        src = os.path.join(self.work, os.path.basename(source))
        shutil.copy(source, src)
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell(name)
        s = Session()
        path = os.path.join(self.work, name + ".gds")
        s.import_netlist(ly, top, src, path, pdk="sky130A")
        return s, ly, top, path, src

    def test_groups_to_constraint_file(self):
        from klayout_tools.schematic import constraints, device_setup, importer
        s, ly, top, path, src = self._import(OTA, "ota5t")
        setup = device_setup.Setup(s, ly, top, path)
        self.assertFalse(setup.existed)
        self.assertEqual(set(setup.kinds.values()), {"standard"})
        self.assertGreaterEqual(setup.detect(), 2)
        self.assertEqual(setup.detect(), 0)       # nothing new the second time
        names = sorted(d.name for d in setup.circuit.devices)
        bad = setup.add([names[0], "XNOPE"])
        with self.assertRaises(ValueError) as e:
            setup.apply()
        self.assertIn("XNOPE", str(e.exception))
        setup.groups.remove(bad)
        out = setup.apply()
        self.assertEqual(out["file"], constraints.path_for(src))
        self.assertIsNone(out["update"])
        c = constraints.load(out["file"], setup.circuit)
        self.assertTrue(c.match)
        # Place again reads them: every group sits in one row
        groups = importer.match_groups(src, None)
        self.assertTrue(groups)
        insts = importer.instances_by_name(top)
        s.place_again(ly, top, names=sorted(insts), path=path)
        for group in groups:
            members = [insts[n] for n in insts if importer.base_name(n).upper() in {d.upper() for d in group}]
            self.assertEqual(len({i.bbox().top for i in members}), 1, group)
        # opened again: the rows come from the file
        again = device_setup.Setup(s, ly, top, path)
        self.assertTrue(again.existed)
        self.assertEqual([g["devices"] for g in again.groups], [g["devices"] for g in setup.groups])

    def test_kinds_to_overrides(self):
        from klayout_tools.power import pcell
        from klayout_tools.schematic import device_setup, importer
        pcell.register()
        s, ly, top, path, src = self._import(BUCK, "buck")
        setup = device_setup.Setup(s, ly, top, path)
        self.assertEqual(setup.kinds["XMPH"], "standard")
        self.assertEqual(setup.preview("XMPH", "finger")["kind"], "finger")
        with self.assertRaises(ValueError):
            setup.preview("XMPH", "nonsense")
        self.assertEqual(setup.width_warnings({"XMPH": "finger"}), [])
        self.assertEqual(setup.width_warnings({"XMNL": "waffle"}), [])     # buck_hw.spice gives the drawn W
        (name, want, got, err), = setup.width_warnings({"XMPH": "waffle"})   # 2000 um: whole squares draw less
        self.assertEqual((name, want), ("XMPH", 2000.0))
        self.assertTrue(0 < abs(err) <= 0.05, err)
        setup.kinds["XMPH"] = "finger"
        out = setup.apply()
        self.assertIsNone(out["file"])            # no groups: no constraint file written
        self.assertEqual(out["update"]["replaced"], ["XMPH"])
        self.assertEqual(importer.instances_by_name(top)["XMPH"].cell.basic_name(), "PWR_FINGER")
        self.assertEqual(device_setup.Setup(s, ly, top, path).kinds["XMPH"], "finger")

    def test_finger_shape(self):
        """A 2000 um switch drawn from m copies: the import says so, the suggested shape is about square, and
        another shape changes the same cell in place."""
        from klayout_tools.power import pcell
        from klayout_tools.schematic import device_setup, importer
        from klayout_tools.schematic.session import report_text
        pcell.register()
        src = os.path.join(self.work, "sw.spice")
        with open(src, "w") as f:
            f.write(".subckt sw D G S\nXM1 D G S S sky130_fd_pr__nfet_g5v0d10v5 L=0.5 W=10 nf=1 mult=100 m=100\n"
                    "XM2 D G S S sky130_fd_pr__nfet_g5v0d10v5 L=0.5 W=10 nf=1 mult=4 m=4\n.ends\n")
        import klayout.db as db
        from klayout_tools.schematic.session import Session
        ly = db.Layout()
        ly.dbu = 0.001
        top, s, path = ly.create_cell("sw"), Session(), os.path.join(self.work, "sw.gds")
        rep = s.import_netlist(ly, top, src, path, pdk="sky130A")
        self.assertEqual(rep["many_copies"], {"XM1": 100})
        self.assertIn("XM1 x 100", report_text(rep))

        setup = device_setup.Setup(s, ly, top, path)
        self.assertEqual((setup.copies("XM1"), setup.copies("XM2")), (100, 0))
        setup.kinds["XM1"] = "finger"
        one_row = setup.preview("XM1", "finger")
        self.assertGreater(one_row["bbox_um"][0], 4 * one_row["bbox_um"][1])
        shape = setup.suggest("XM1")
        self.assertGreater(shape["rows"], 1)
        p = setup.preview("XM1", "finger")
        self.assertLess(max(p["bbox_um"]) / min(p["bbox_um"]), 1.5)
        out = setup.apply()
        self.assertEqual(out["update"]["replaced"], ["XM1"])
        self.assertEqual(out["update"]["many_copies"], {})
        inst = importer.instances_by_name(top)["XM1"]
        self.assertAlmostEqual(inst.dbbox().width(), p["bbox_um"][0], places=3)
        self.assertAlmostEqual(inst.dbbox().height(), p["bbox_um"][1], places=3)
        at = inst.dcplx_trans

        again = device_setup.Setup(s, ly, top, path)
        self.assertEqual((again.shapes["XM1"], again.changed_kinds()), (shape, {}))
        again.shapes["XM1"] = {"w_finger": None, "rows": 1, "grid_w": 0.0}      # back to the schematic's fingers
        self.assertEqual(again.changed_kinds(), {"XM1": "finger"})
        out = again.apply()
        self.assertEqual((out["update"]["updated"], out["update"]["replaced"]), (["XM1"], []))
        inst = importer.instances_by_name(top)["XM1"]
        self.assertEqual(inst.dcplx_trans, at)
        v = inst.pcell_parameters_by_name()
        self.assertEqual((v["w_finger"], v["rows"], v["grid_w"], v["W"]), (10.0, 1, 0.0, 1000.0))
        self.assertAlmostEqual(inst.dbbox().width(), one_row["bbox_um"][0], places=3)
        again.shapes["XM1"] = {"w_finger": 2000.0}
        with self.assertRaisesRegex(ValueError, "less than one finger"):
            again.preview("XM1", "finger")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestDecaps(unittest.TestCase):
    """Device setup draws decoupling capacitors as one DECAP each (GEN-3)."""
    SKY = (".subckt decaps VDD VSS OUT\nXMD VSS VDD %s VSS sky130_fd_pr__nfet_01v8 W=5 L=4 nf=1 m=24\n"
           "XMS OUT VDD VSS VSS sky130_fd_pr__nfet_01v8 W=5 L=0.15 nf=1 m=2\n"
           "XCD VDD VSS sky130_fd_pr__cap_mim_m3_1 W=10 L=10 MF=1 m=6\n.ends\n")
    GF = (".subckt decaps VDD VSS OUT\nMD VSS VDD VSS VSS nfet_06v0 W=5u L=4u nf=1 m=12\n"
          "MS OUT VDD VSS VSS nfet_06v0 W=5u L=0.7u nf=1 m=2\n"
          "XCD VDD VSS cap_mim_2f0fF c_width=10e-6 c_length=10e-6 m=4\n.ends\n")

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="setup_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def _write(self, text):
        src = os.path.join(self.work, "decaps.spice")
        with open(src, "w") as f:
            f.write(text)
        return src

    def _import(self, text, pdk):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import libraries
        from klayout_tools.schematic.session import Session
        kmp.register(pdk)
        libraries.register([pdk])
        ly = db.Layout()
        ly.dbu = 0.001
        top, s, path = ly.create_cell("decaps"), Session(), os.path.join(self.work, "decaps.gds")
        return s, ly, top, path, s.import_netlist(ly, top, self._write(text), path, pdk=pdk)

    def test_sky130(self):
        from klayout_tools.schematic import device_setup, importer
        from klayout_tools.schematic.session import report_text
        s, ly, top, path, rep = self._import(self.SKY % "VSS", "sky130A")
        self.assertEqual(rep["many_copies"], {"XMD": 24})
        setup = device_setup.Setup(s, ly, top, path)
        rows = {r["name"]: r for r in setup.rows}
        self.assertEqual(rows["XMD"]["allowed"], ["standard", "finger", "waffle", "decap"])
        self.assertEqual(rows["XMS"]["allowed"], ["standard", "finger", "waffle"])          # a switch, not a decap
        self.assertEqual(rows["XCD"]["allowed"], ["standard", "decap"])
        self.assertEqual((rows["XCD"]["W"], rows["XCD"]["L"], rows["XCD"]["m"]), (10.0, 10.0, 6))
        self.assertEqual([setup.suggested_kind(n) for n in ("XMD", "XMS", "XCD")], ["decap", "finger", "decap"])
        with self.assertRaisesRegex(ValueError, "cannot be drawn as a decap"):
            setup.preview("XMS", "decap")
        setup.suggest("XMD", "decap")
        setup.kinds.update(XMD="decap", XCD="decap")
        setup.shapes["XCD"] = {"rows": 2, "grid_w": 2.0}              # a finger cell's shape doesn't carry over
        self.assertIsNone(setup.shape("XCD", "decap"))
        setup.shapes["XCD"] = {"w_finger": 5}
        with self.assertRaisesRegex(ValueError, "no fingers"):
            setup.preview("XCD", "decap")
        setup.shapes["XCD"] = {"rows": 4}
        with self.assertRaisesRegex(ValueError, "3 rows of 2"):
            setup.preview("XCD", "decap")
        setup.shapes["XCD"] = {"rows": 2}
        self.assertEqual(setup.width_warnings(), [])
        p = setup.preview("XCD", "decap")
        self.assertRegex(p["text"], r"^[\d.]+ × [\d.]+ µm, 1\.25 pF, 6 units in 2 rows$")
        out = setup.apply()["update"]
        self.assertEqual((sorted(out["replaced"]), out["many_copies"], out["unmapped"]), (["XCD", "XMD"], {}, []))
        insts = importer.instances_by_name(top)
        self.assertEqual({n: i.cell.basic_name() for n, i in insts.items() if n in ("XCD", "XMD")},
                         {"XCD": "DECAP", "XMD": "DECAP"})
        self.assertAlmostEqual(insts["XCD"].dbbox().width(), p["bbox_um"][0], places=3)

        # opened again: as chosen; another shape redraws the block where it is
        again = device_setup.Setup(s, ly, top, path)
        self.assertEqual((again.kinds["XMD"], again.changed_kinds()), ("decap", {}))
        self.assertEqual(again.shapes["XCD"]["rows"], 2)
        again.shapes["XMD"] = {"aspect": 5.0}
        self.assertEqual(again.changed_kinds(), {"XMD": "decap"})
        out = again.apply()["update"]
        self.assertEqual((out["updated"], out["replaced"]), (["XMD"], []))
        box = importer.instances_by_name(top)["XMD"].dbbox()
        self.assertGreater(box.width(), 2 * box.height())

        # rewired in the schematic: no longer a decap. The update says so, Device setup changes it back
        self._write(self.SKY % "OUT")
        out = s.update(ly, top, path=path)
        self.assertRegex(" ".join(out["unmapped"]), "XMD .*DECAP, whose S is one net, not VSS and OUT")
        self.assertIn("choose another in Device setup", report_text(out))
        last = device_setup.Setup(s, ly, top, path)
        self.assertEqual(last.changed_kinds(), {"XMD": "standard"})
        out = last.apply()["update"]
        self.assertEqual(out["unmapped"], [])
        self.assertNotIn("XMD", s.overrides(ly, top, path))

    @unittest.skipUnless(HAVE_GF, "needs gf180mcuD")
    def test_gf180(self):
        from klayout_tools.schematic import device_setup, importer
        s, ly, top, path, _ = self._import(self.GF, "gf180mcuD")
        setup = device_setup.Setup(s, ly, top, path)
        names = [r["name"] for r in setup.rows]
        self.assertEqual([r["allowed"] for r in setup.rows], [["standard", "decap"]] * 2)     # not the switch
        for n in names:
            setup.kinds[n] = setup.suggested_kind(n)
            self.assertIn(" pF", setup.preview(n, "decap")["text"])
        self.assertEqual(sorted(setup.apply()["update"]["replaced"]), sorted(names))
        cells = importer.instances_by_name(top)
        self.assertEqual({cells[n].cell.basic_name() for n in names}, {"DECAP"})
