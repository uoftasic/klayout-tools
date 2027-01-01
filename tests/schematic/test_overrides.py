"""Per-device overrides in sdl: the LDO's pass device (m = 8 parallel pfets in
the schematic) imported as one PWR_FINGER of W 400 um, its terminals read
from the cell's labels, the override kept in the sidecar for ECO.

    python3 -m unittest tests.schematic.test_overrides
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import check, importer, netlist, session, terminals  # noqa: E402

LDO = os.path.join(REPO, "designs", "ldo", "sky130A", "ldo.spice")
PASS = {"XMP": {"library": "sky130_tools", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
                "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"},
                "fixed": {"device": "pfet_01v8", "bus_metals": "met2,met3"}}}


class TestPlan(unittest.TestCase):
    def test_one_instance_for_m_copies(self):
        c = netlist.read_file(LDO)
        plain, _ = importer.plan(c, "sky130A")
        self.assertEqual(sorted(n for n in plain if n.startswith("XMP")), ["XMP#%d" % k for k in range(1, 9)])
        want, unmapped = importer.plan(c, "sky130A", overrides=PASS)
        self.assertEqual(unmapped, [])
        self.assertNotIn("XMP#1", want)
        mp = want["XMP"]
        self.assertEqual((mp["library"], mp["cell"], mp["kind"]), ("sky130_tools", "PWR_FINGER", "labels"))
        self.assertEqual(mp["params"], {"W": 400.0, "w_finger": 5.0, "L": 0.15, "device": "pfet_01v8",
                                        "bus_metals": "met2,met3"})
        self.assertEqual(mp["terminals"], {"D": "VOUT", "G": "PG", "S": "VIN", "B": "VIN"})
        self.assertEqual(want["XM1"], plain["XM1"])                    # the rest as the map says

    def test_unused_overrides(self):
        """A name no device has is reported, with the device that differs only in case; a used one is not."""
        c = netlist.read_file(LDO)
        entry = PASS["XMP"]
        self.assertEqual(importer.unused_overrides(c, PASS), {})
        self.assertEqual(importer.unused_overrides(c, None), {})
        unused = importer.unused_overrides(c, {"XMP": entry, "xmp": entry, "XGONE": entry})
        self.assertEqual(unused, {"xmp": "XMP", "XGONE": ""})
        self.assertEqual(session.report_text({"overrides_unused": unused}),
                         "device choices not used (no device of that name in the schematic): XGONE, "
                         "xmp (did you mean XMP?)")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools.power import pcell
        kmp.register("sky130A")
        pcell.register()
        cls.work = tempfile.mkdtemp(prefix="overrides_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _import(self):
        import klayout.db as db
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("ldo")
        rep, sc = importer.import_file(ly, top, LDO, "sky130A", overrides=PASS)
        return ly, top, rep, sc

    def test_terminals_from_labels(self):
        ly, top, rep, sc = self._import()
        self.assertIn("XMP", rep["added"])
        self.assertEqual(sc["overrides"], PASS)
        got = {t.name: t.layer for t in terminals.terminals(ly, top, sc, pdk_rules.get("sky130A"))
               if t.instance == "XMP"}
        self.assertEqual(got, {"S": "met3", "D": "met3", "G": "met1", "B": "li"})
        res = check.check(ly, top, sc, pdk_rules.get("sky130A"))
        self.assertEqual(res.shorts, [])
        self.assertEqual(res.floating, [])

    def test_eco_keeps_the_override(self):
        ly, top, _, sc = self._import()
        with open(LDO) as f:
            text = f.read().replace("XMP VOUT PG VIN VIN sky130_fd_pr__pfet_01v8 L=0.15 W=50 nf=10 m=8",
                                    "XMP VOUT PG VIN VIN sky130_fd_pr__pfet_01v8 L=0.15 W=50 nf=10 m=10")
        new = os.path.join(self.work, "ldo_m10.spice")
        with open(new, "w") as f:
            f.write(text)
        rep, sc2 = importer.eco(ly, top, sc, new, "sky130A")        # overrides from the old sidecar
        self.assertEqual(rep["changed_params"], {"XMP": {"W": (400.0, 500.0)}})
        self.assertEqual(rep["added"], [])
        self.assertEqual(importer.instances_by_name(top)["XMP"].pcell_parameters_by_name()["W"], 500.0)
        self.assertEqual(sc2["overrides"], PASS)
        self.assertEqual(rep["overrides_unused"], {})

    def test_eco_reports_an_override_whose_device_was_renamed(self):
        ly, top, first, sc = self._import()
        self.assertEqual(first["overrides_unused"], {})
        with open(LDO) as f:
            text = f.read().replace("XMP VOUT PG VIN VIN ", "XMPASS VOUT PG VIN VIN ")
        new = os.path.join(self.work, "ldo_renamed.spice")
        with open(new, "w") as f:
            f.write(text)
        rep, _ = importer.eco(ly, top, sc, new, "sky130A")
        self.assertEqual(rep["overrides_unused"], {"XMP": ""})
        self.assertEqual(len([n for n in rep["added"] if n.startswith("XMPASS#")]), 8)     # the map's own copies


if __name__ == "__main__":
    unittest.main()
