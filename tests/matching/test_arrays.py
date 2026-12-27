"""Matched arrays in a schematic-driven layout (``matching.arrays``): placed transistors swapped for one routed
CC_ARRAY. What a proposal is and when there is none; the array as one device to the connectivity check and the
constraint checker; schematic updates that keep it, rename its nets, or break it; split; and the reference
design designs/ota5t_cc signed off (KLayout DRC, Magic DRC, KLayout LVS with the dummies filtered).

    python3 -m unittest tests.matching.test_arrays
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

CC = os.path.join(REPO, "designs", "ota5t_cc", "sky130A")
OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestArrays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import libraries
        from klayout_tools import pdk as pdk_rules
        kmp.register("sky130A")
        libraries.register()
        cls.T = pdk_rules.get("sky130A")
        cls.work = tempfile.mkdtemp(prefix="kt_arrays_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _import(self, spice, name):
        import klayout.db as db
        from klayout_tools.schematic.session import Session
        ly = db.Layout()
        top = ly.create_cell(name)
        s = Session(write_on_change=False)
        gds = os.path.join(self.work, name + ".gds")
        s.import_netlist(ly, top, spice, path=gds, pdk="sky130A")
        return s, ly, top, gds

    def test_proposal(self):
        from klayout_tools.matching import arrays
        s, ly, top, gds = self._import(os.path.join(CC, "ota5t_cc.spice"), "ota5t_cc")
        sc = s.link(ly, gds, top)["sidecar"]
        p = arrays.propose(sc, ["XM2", "XM1"], ly, top)
        self.assertEqual(p["name"], "XM1+XM2")
        self.assertEqual(p["devices"], {"A": "XM1", "B": "XM2"})
        self.assertEqual(p["params"]["devices"], "A:2,B:2")          # W 4 = two units of W 2
        self.assertEqual(p["params"]["unit_params"], "w=2 l=0.5 nf=1 guard=0")
        self.assertEqual(p["terminals"], {"A_D": "N1", "A_G": "VINP", "B_D": "VOUT", "B_G": "VINN", "S": "TAIL",
                                          "B": "VSS"})
        self.assertEqual(p["params"]["trunks"], "over")
        # trunks over the units: the array is the width of its units, narrower than with trunks to the left
        import klayout.db as db
        from klayout_tools.matching.pattern import PatternError
        from klayout_tools.matching.pcell import draw
        widths = {}
        for trunks in ("over", "left"):
            cell = ly.create_cell("try_" + trunks)
            draw(ly, cell, dict(p["params"], trunks=trunks))
            widths[trunks] = cell.dbbox().width()
        self.assertLess(widths["over"], widths["left"] - 3.0)
        with self.assertRaisesRegex(PatternError, "trunks over the array need"):
            draw(ly, ly.create_cell("narrow"), dict(p["params"], override="AB/BA", dummies="none", trunks="over",
                                                     source="separate", dummy_tie="DUM"))
        del db
        with self.assertRaisesRegex(arrays.ArrayError, "one device type"):
            arrays.propose(sc, ["XM1", "XM3"], ly, top)
        with self.assertRaisesRegex(arrays.ArrayError, "one length"):
            arrays.propose(sc, ["XM1", "XM5"], ly, top)
        with self.assertRaisesRegex(arrays.ArrayError, "two or more"):
            arrays.propose(sc, ["XM1"], ly, top)

    def test_mirror_connections(self):
        """XM3 is diode-connected and shares its gate with XM4: one common gate, no gate pins, A_D on the gate."""
        from klayout_tools.matching import arrays
        from klayout_tools.schematic import check, terminals
        s, ly, top, gds = self._import(os.path.join(CC, "ota5t_cc.spice"), "ota5t_cc")
        sc = s.link(ly, gds, top)["sidecar"]
        self.assertEqual(arrays.connections(sc, {"A": "XM3", "B": "XM4"}), ("common", "common", "A"))
        self.assertEqual(arrays.connections(sc, {"A": "XM1", "B": "XM2"}), ("common", "separate", ""))
        p = arrays.propose(sc, ["XM3", "XM4"], ly, top)
        self.assertEqual((p["params"]["gate"], p["params"]["diode"]), ("common", "A"))
        self.assertEqual(p["terminals"], {"A_D": "N1", "B_D": "VOUT", "S": "VDD", "B": "VDD"})
        name, inst = s.make_array(ly, top, ["XM3", "XM4"], gds)
        sc = s.link(ly, gds, top)["sidecar"]
        found = {t.name for t in terminals.terminals(ly, top, sc, self.T) if t.instance == name}
        self.assertEqual(found, {"A_D", "B_D", "S", "B"})
        self.assertFalse(check.check(ly, top, sc, self.T).shorts)

    def test_refuses_incompatible_connection_overrides(self):
        from klayout_tools.matching import arrays
        from klayout_tools.schematic.importer import instances_by_name

        s, ly, top, gds = self._import(os.path.join(CC, "ota5t_cc.spice"), "ota5t_cc")
        before = set(instances_by_name(top))
        for params in ({"gate": "common"}, {"connection": "mirror"}, {"diode": "A,B"}):
            with self.subTest(params=params), self.assertRaisesRegex(arrays.ArrayError, "linked schematic"):
                s.make_array(ly, top, ["XM1", "XM2"], gds, params=params)
            self.assertEqual(set(instances_by_name(top)), before)

    def test_comma_separated_diodes_have_no_gate_pins(self):
        from klayout_tools.matching import arrays

        sidecar = {"instances": {n: {"terminals": {"D": n, "G": n, "S": "VSS"}} for n in ("M1", "M2")}}
        pins = arrays.terminals(sidecar, {"A": "M1", "B": "M2"}, "common", diode="A,B")
        self.assertEqual(pins, {"A_D": "M1", "B_D": "M2", "S": "VSS"})

    def test_update_keeps_arrays_made_before_connections(self):
        """An array saved without gate/diode parameters (a design made earlier) is not called broken."""
        s, ly, top, gds = self._import(os.path.join(CC, "ota5t_cc.spice"), "ota5t_cc")
        s.make_array(ly, top, ["XM3", "XM4"], gds)
        params = s.link(ly, gds, top)["sidecar"]["instances"]["XM3+XM4"]["params"]
        for k in ("gate", "diode"):
            params.pop(k)
        rep = s.update(ly, top, os.path.join(CC, "ota5t_cc.spice"), gds)
        self.assertEqual(rep["arrays_broken"], {})

    def test_too_narrow_for_the_tracks(self):
        """The plain 5T OTA's mirror (W 2) can't be cut into units wide enough for the array's three tracks."""
        from klayout_tools.matching import arrays
        s, ly, top, gds = self._import(os.path.join(OTA, "ota5t.spice"), "ota5t")
        with self.assertRaisesRegex(arrays.ArrayError, "fingers at least"):
            arrays.propose(s.link(ly, gds, top)["sidecar"], ["XM3", "XM4"], ly, top)

    def test_make_check_split(self):
        from klayout_tools.schematic import check, importer, terminals
        s, ly, top, gds = self._import(os.path.join(CC, "ota5t_cc.spice"), "ota5t_cc")
        name, inst = s.make_array(ly, top, ["XM1", "XM2"], gds)
        sc = s.link(ly, gds, top)["sidecar"]
        self.assertEqual(sorted(importer.instances_by_name(top)), ["XM1+XM2", "XM3", "XM4", "XM5"])
        res = check.check(ly, top, sc, self.T)
        self.assertFalse(res.shorts)              # parked clear of the other devices
        found = {t.name for t in terminals.terminals(ly, top, sc, self.T) if t.instance == name}
        self.assertEqual(found, {"A_D", "A_G", "B_D", "B_G", "S", "B"})
        with self.assertRaisesRegex(ValueError, "already in matched array"):
            s.make_array(ly, top, ["XM2", "XM1"], gds)
        self.assertEqual(s.split_array(ly, top, name, gds), ["XM1", "XM2"])
        self.assertEqual(sorted(importer.instances_by_name(top)), ["XM1", "XM2", "XM3", "XM4", "XM5"])
        s.make_array(ly, top, ["XM1", "XM2"], gds)          # the kept entry doesn't block a new one

    def test_update_keeps_renames_and_breaks(self):
        from klayout_tools.schematic import importer
        s, ly, top, gds = self._import(os.path.join(CC, "ota5t_cc.spice"), "ota5t_cc")
        s.make_array(ly, top, ["XM1", "XM2"], gds)
        with open(os.path.join(CC, "ota5t_cc.spice")) as f:
            text = f.read()
        renamed = os.path.join(self.work, "renamed.spice")
        with open(renamed, "w") as f:
            f.write(text.replace("VINP", "INP"))
        rep = s.update(ly, top, renamed, gds)
        self.assertEqual(rep["added"], [])
        self.assertEqual(rep["arrays_broken"], {})
        self.assertEqual(sorted(importer.instances_by_name(top)), ["XM1+XM2", "XM3", "XM4", "XM5"])
        sc = s.link(ly, gds, top)["sidecar"]
        self.assertEqual(sc["instances"]["XM1+XM2"]["terminals"]["A_G"], "INP")
        resized = os.path.join(self.work, "resized.spice")
        with open(resized, "w") as f:
            f.write(text.replace("XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=4",
                                 "XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=6"))
        rep = s.update(ly, top, resized, gds)
        self.assertEqual(rep["arrays_broken"], {"XM1+XM2": "XM1 changed size"})
        self.assertEqual(rep["added"], [])

    def _multiplied(self):
        """The matched OTA with the pair and one mirror device drawn as m=2 copies."""
        with open(os.path.join(CC, "ota5t_cc.spice")) as f:
            text = f.read()
        for d in ("XM1", "XM2", "XM3"):
            line = next(l for l in text.splitlines() if l.startswith(d + " "))
            text = text.replace(line, line.replace("W=4 nf=2", "W=2 nf=1 m=2"))
        path = os.path.join(self.work, "multiplied.spice")
        with open(path, "w") as f:
            f.write(text)
        return path, text

    def test_multiplied_devices(self):
        """A device with m > 1 is placed as copies XM1#1, XM1#2; picking any copy makes the whole device one
        letter, its width all copies together. Split puts every copy back; a new m breaks the array."""
        from klayout_tools.matching import arrays, checker
        from klayout_tools.schematic import importer
        spice, text = self._multiplied()
        s, ly, top, gds = self._import(spice, "ota5t_cc")
        sc = s.link(ly, gds, top)["sidecar"]
        self.assertEqual(sorted(importer.instances_by_name(top)),
                         ["XM1#1", "XM1#2", "XM2#1", "XM2#2", "XM3#1", "XM3#2", "XM4", "XM5"])
        p = arrays.propose(sc, ["XM2#1", "XM1#2"], ly, top)
        self.assertEqual(p["devices"], {"A": "XM1", "B": "XM2"})
        self.assertEqual(p["params"]["devices"], "A:2,B:2")
        with self.assertRaisesRegex(arrays.ArrayError, "two or more"):
            arrays.propose(sc, ["XM1#1", "XM1#2"], ly, top)
        pair, _ = s.make_array(ly, top, ["XM2#1", "XM1#2"], gds)
        mirror, _ = s.make_array(ly, top, ["XM3", "XM4"], gds)        # the schematic name works too; m=2 with nf=2
        self.assertEqual(sorted(importer.instances_by_name(top)), ["XM1+XM2", "XM3+XM4", "XM5"])
        self.assertEqual(sc["instances"][mirror]["params"]["devices"], "A:2,B:2")
        with self.assertRaisesRegex(ValueError, "already in matched array XM1\\+XM2"):
            s.make_array(ly, top, ["XM1#1", "XM5"], gds)
        devs = checker.devices(ly, top, sc, self.T)
        self.assertEqual(sorted(devs), ["XM1", "XM2", "XM3", "XM4", "XM5"])
        self.assertAlmostEqual(devs["XM1"].area, devs["XM2"].area, places=3)
        rep = s.update(ly, top, spice, gds)                 # unchanged: nothing comes back beside the arrays
        self.assertEqual((rep["added"], rep["arrays_broken"]), ([], {}))
        self.assertEqual(sorted(importer.instances_by_name(top)), ["XM1+XM2", "XM3+XM4", "XM5"])
        more = os.path.join(self.work, "more.spice")
        with open(more, "w") as f:
            f.write(text.replace("XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=2 nf=1 m=2",
                                 "XM1 N1 VINP TAIL VSS sky130_fd_pr__nfet_01v8 L=0.5 W=2 nf=1 m=3"))
        rep = s.update(ly, top, more, gds)
        self.assertEqual(rep["arrays_broken"], {"XM1+XM2": "XM1 changed size"})
        s.update(ly, top, spice, gds)
        self.assertEqual(s.split_array(ly, top, pair, gds), ["XM1#1", "XM1#2", "XM2#1", "XM2#2"])
        self.assertEqual(sorted(importer.instances_by_name(top)),
                         ["XM1#1", "XM1#2", "XM2#1", "XM2#2", "XM3+XM4", "XM5"])

    @unittest.skipUnless(shutil.which("klayout"), "needs the klayout binary for the PDK decks")
    def test_multiplied_devices_sign_off(self):
        """Routed, the arrays made from m=2 devices are DRC-clean and match the m=2 schematic in KLayout LVS."""
        import klayout.db as db
        from klayout_tools import route
        from klayout_tools.schematic import importer
        from klayout_tools.verify import signoff
        spice, _ = self._multiplied()
        s, ly, top, gds = self._import(spice, "ota5t_cc")
        sc = s.link(ly, gds, top)["sidecar"]
        pair, _ = s.make_array(ly, top, ["XM1#1", "XM2#2"], gds)
        mirror, _ = s.make_array(ly, top, ["XM3#2", "XM4"], gds)
        insts = importer.instances_by_name(top)
        y = 0.0
        for name in (mirror, pair, "XM5"):
            inst = insts[name]
            if name == "XM5":
                inst.change_pcell_parameters({"conn_gates": 1, "botc": 0, "topc": 1})
            b = inst.dbbox()
            inst.transform(db.DTrans(round(-b.center().x / 0.005) * 0.005, round((y - b.top) / 0.005) * 0.005))
            y = inst.dbbox().bottom - 3.0
        self.assertEqual(route.route_opens(ly, top, sc, self.T)[1], [])
        router = route.Router(ly, top, self.T)
        route.label_ports(router, route.net_terminals(ly, top, sc, self.T), sc["ports"])
        route.fix_min_area(router)
        self.assertTrue(s.check(ly, top, gds).clean)
        ly.write(gds)
        for sub in ("mdrc", "mlvs"):
            os.makedirs(os.path.join(self.work, sub), exist_ok=True)
        self.assertEqual(signoff.klayout_drc(gds, "ota5t_cc", os.path.join(self.work, "mdrc")), {})
        matched, info = signoff.klayout_lvs(gds, "ota5t_cc", spice, os.path.join(self.work, "mlvs"))
        self.assertTrue(matched, info["circuits"])

    def test_reference_design_checks_clean(self):
        """designs/ota5t_cc: connectivity clean, and its constraint file's common centroids hold, measured per
        letter of each array."""
        import klayout.db as db
        from klayout_tools.matching import checker
        from klayout_tools.schematic import check, constraints
        from klayout_tools.schematic.session import Session
        gds = os.path.join(CC, "ota5t_cc.gds")
        ly = db.Layout()
        ly.read(gds)
        top = ly.cell("ota5t_cc")
        sc = Session(write_on_change=False).link(ly, gds, top)["sidecar"]
        cons = constraints.load(os.path.join(CC, "ota5t_cc.constraints.yaml"))
        self.assertTrue(check.check(ly, top, sc, self.T).clean)
        devs = checker.devices(ly, top, sc, self.T)
        self.assertEqual(sorted(devs), ["XM1", "XM2", "XM3", "XM4", "XM5"])
        self.assertAlmostEqual(devs["XM1"].area, devs["XM2"].area, places=3)
        self.assertEqual(checker.check(ly, top, sc, self.T, cons), [])     # matching and symmetry both hold

    @unittest.skipUnless(shutil.which("klayout"), "needs the klayout binary for the PDK decks")
    def test_reference_design_signs_off(self):
        from klayout_tools.verify import signoff
        gds = os.path.join(CC, "ota5t_cc.gds")
        for sub in ("drc", "magic", "lvs"):
            os.makedirs(os.path.join(self.work, sub), exist_ok=True)
        self.assertEqual(signoff.klayout_drc(gds, "ota5t_cc", os.path.join(self.work, "drc")), {})
        self.assertEqual(signoff.magic_drc(gds, "ota5t_cc", os.path.join(self.work, "magic")), {})
        matched, info = signoff.klayout_lvs(gds, "ota5t_cc", os.path.join(CC, "ota5t_cc.spice"),
                                            os.path.join(self.work, "lvs"))
        self.assertTrue(matched, info["circuits"])


if __name__ == "__main__":
    unittest.main()
