"""The Tiny Tapeout export (roadmap TPO-4, ``klayout_tools.tinytapeout``): what an export file may say, the tile's
geometry, and a reference design wired onto a tile. Tiny Tapeout's own precheck is not part of the tests.

    python3 -m unittest tests.verify.test_tinytapeout
"""

import os
import shutil
import tempfile
import unittest

import klayout.db as db
import yaml

from klayout_tools import pdk, tinytapeout as tt
from klayout_tools.schematic import check as connectivity

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OTA = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")
MILLER = os.path.join(REPO, "designs", "ota_miller", "sky130A", "ota_miller.gds")
PINS = {"VINP": "ua[0]", "VINN": "ua[1]", "VBIAS": "ua[2]", "VOUT": ["ua[3]", "uio_out[2]"], "VDD": "VDPWR", "VSS": "VGND"}


def data(**more):
    return dict({"format": 1, "top_module": "tt_um_kt_ota", "tiles": "1x2", "layout": OTA, "cell": "ota5t",
                 "pins": dict(PINS), "tie_high": ["uio_oe[2]"],
                 "project": {"title": "OTA", "author": "test", "description": "An amplifier"}}, **more)


class TestFile(unittest.TestCase):
    def problems(self, **more):
        with self.assertRaises(tt.ExportError) as e:
            tt.from_dict(data(**more), "/x/t.yaml")
        return "\n".join(e.exception.problems)

    def test_reads(self):
        p = tt.from_dict(data(), "/x/t.yaml")
        self.assertEqual((p.analog_pins, p.tile.vapwr, p.out), (4, False, "/x"))
        self.assertTrue(tt.from_dict(data(pins=dict(PINS, VDD="VAPWR")), "/x/t.yaml").tile.vapwr)

    def test_lists_every_problem(self):
        text = self.problems(top_module="ota", tiles="5x5", colour="red", project={"title": "OTA"})
        for part in ("top_module", "'5x5'", "'colour'", "author", "description"):
            self.assertIn(part, text)

    def test_pins(self):
        for pins, message in ((dict(PINS, VOUT="ua[4]"), "without a gap"), (dict(PINS, VOUT="ua[6]"), "cannot be used"),
                              (dict(PINS, VOUT="ua[0]"), "taken by VINP and VOUT"), (dict(PINS, VOUT="uo_out[9]"), "no pin"),
                              (dict(PINS, VSS=None), "no port is on VGND"), (dict(PINS, VDD=None), "no port is on VDPWR")):
            with self.subTest(message):
                self.assertIn(message, self.problems(pins=pins))

    def test_outputs(self):
        self.assertIn("its enable is not", self.problems(tie_high=[]))
        self.assertIn("is driven by VOUT", self.problems(tie_high=["uio_oe[2]", "uio_out[2]"]))
        self.assertIn("is not an output", self.problems(tie_high=["uio_oe[2]", "clk"]))


class TestTile(unittest.TestCase):
    """Positions as in tt-support-tools' DEF templates."""

    def test_positions(self):
        for tiles, vapwr, width, ua0, clk in (("1x2", False, 161.0, 152.26, 143.98), ("1x2", True, 145.36, 136.62, 128.34),
                                              ("6x2", False, 1030.4, 152.26, 143.98), ("6x2", True, 1014.76, 136.62, 128.34)):
            with self.subTest(tiles=tiles, vapwr=vapwr):
                t = tt.Tile(tiles, vapwr)
                self.assertEqual((t.width, t.height, len(t.pins)), (width, 225.76, 51))
                self.assertAlmostEqual(t.pins["ua[0]"].center().x, ua0)
                self.assertAlmostEqual(t.pins["clk"].center().x, clk)
                self.assertEqual("VAPWR" in t.stripes, vapwr)
        self.assertAlmostEqual(tt.Tile("1x2").pins["uio_oe[7]"].center().x, 30.82)


class TestExport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="kt_tt_test_")
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.log = []

    def project(self, **more):
        return tt.from_dict(data(**more), os.path.join(self.dir, "t.yaml"))

    def test_wires_and_ties(self):
        p = self.project()
        layout, top, ties = tt.build(p, self.log.append)
        T = pdk.get("sky130A")
        self.assertEqual(top.dbbox(), db.DBox(0, 0, 161, 225.76))
        l2n, regions = connectivity.extract(layout, top, T)
        boxes = dict(p.tile.pins, **p.tile.stripes)
        net = lambda n: l2n.probe_net(regions["met4"], boxes[n].center()).cluster_id  # noqa: E731
        self.assertEqual(net("ua[3]"), net("uio_out[2]"))
        self.assertEqual(net("uio_oe[2]"), net("VDPWR"))
        self.assertEqual(net("uo_out[5]"), net("VGND"))
        self.assertEqual(len({net(n) for n in ("ua[0]", "ua[1]", "ua[2]", "ua[3]", "ua[4]", "VDPWR", "VGND", "clk")}), 8)
        self.assertTrue(top.bbox(layout.layer(*T.layer("met5"))).empty())
        self.assertEqual(ties["VDPWR"], ["uio_oe[2]"])

    def test_verify_sees_an_open_and_a_short(self):
        p = self.project()
        layout, top, ties = tt.build(p, self.log.append)
        T = pdk.get("sky130A")
        met4 = top.shapes(layout.layer(*T.layer("met4")))
        a, b = p.tile.pins["ua[4]"], p.tile.pins["ua[5]"]
        bar = met4.insert(db.DBox(b.left, 0.2, a.right, 0.8))
        problems = tt.verify(p, layout, top, T, {n: [] for n in p.pins}, ties)
        self.assertIn("ua[4] and ua[5] are connected", "\n".join(problems))
        met4.erase(bar)
        label = tt._terminal("VINP", "met4", p.tile.pins["ua[5]"])
        ports = dict({n: [] for n in p.pins}, VINP=[label])
        self.assertIn("VINP is not connected to ua[0]", tt.verify(p, layout, top, T, ports, ties))

    def test_a_supply_listed_after_an_output(self):
        """A port on an output and on VGND is one net with the outputs tied to VGND, whichever pin it lists first."""
        for vss in (["VGND", "uo_out[0]"], ["uo_out[0]", "VGND"]):
            with self.subTest(vss=vss):
                p = self.project(pins=dict(PINS, VSS=vss))
                layout, top, ties = tt.build(p, self.log.append)
                self.assertIn("uo_out[1]", ties["VGND"])

    def test_low_ports_and_a_narrower_supply(self):
        """The Miller OTA's inputs are met1 labels, and 4 um does not fit beside its VSS label."""
        p = self.project(layout=MILLER, cell="ota_miller", tiles="2x2", supply_width=4, pins=dict(PINS, VDD="VAPWR"))
        tt.build(p, self.log.append)
        self.assertTrue(any(line.startswith("VSS") and "4 um does not fit" in line for line in self.log), self.log)

    def test_refusals(self):
        for more, message in ((dict(at=[0, 50]), "over the stripes"), (dict(cell="nothing"), "no cell nothing"),
                              (dict(pins=dict(PINS, NONE="ui_in[0]")), "no label NONE")):
            with self.subTest(message), self.assertRaisesRegex(tt.ExportError, message):
                tt.build(self.project(**more), self.log.append)

    @unittest.skipUnless(shutil.which("magic"), "needs Magic")
    def test_files(self):
        p = self.project()
        paths = tt.export(p, self.log.append)
        layout = db.Layout()
        layout.read(paths["gds"])
        self.assertEqual([c.name for c in layout.top_cells()], ["tt_um_kt_ota"])
        with open(paths["lef"]) as f:
            lef = f.read()
        for name, use in (("VGND", "GROUND"), ("VDPWR", "POWER")):
            self.assertIn("USE %s ;" % use, lef.split("PIN %s\n" % name)[1].split("END %s\n" % name)[0])
        self.assertEqual(lef.count("\n  PIN "), 53)
        with open(paths["info"]) as f:
            info = yaml.safe_load(f)
        self.assertEqual(info["project"]["analog_pins"], 4)
        self.assertEqual((info["pinout"]["ua[0]"], info["pinout"]["uio[2]"]), ("VINP", "VOUT"))
        with open(paths["info"], "a") as f:
            f.write("# mine\n")
        tt.export(p, self.log.append)
        with open(paths["info"]) as f:
            self.assertIn("# mine", f.read())
        with self.assertRaisesRegex(tt.ExportError, "tiles is '1x2', not '2x2'"):
            tt.export(self.project(tiles="2x2"), self.log.append)


if __name__ == "__main__":
    unittest.main()
