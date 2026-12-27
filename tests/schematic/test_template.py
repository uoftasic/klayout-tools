"""Cell templates (TPO-2): what a template file may say, the layout and the xschem symbol made from it, and a schematic
imported into that layout linking to its pins.

    python3 -m unittest tests.schematic.test_template
"""

import copy
import os
import shutil
import subprocess
import tempfile
import unittest

import klayout.db as db
import yaml
from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits
from klayout_tools.schematic import check, importer, template, terminals, xschem

HERE = os.path.join(REPO, "tests", "schematic", "templates")
FILES = {"sky130A": os.path.join(HERE, "example_sky130.yaml"), "gf180mcuD": os.path.join(HERE, "example_gf180.yaml")}
PORTS = ["VINP", "VINN", "EN", "IBIAS", "VOUT", "VDD", "VSS"]


class TestFile(unittest.TestCase):
    def setUp(self):
        with open(FILES["sky130A"]) as f:
            self.data = yaml.safe_load(f)

    def problems(self, change):
        data = copy.deepcopy(self.data)
        change(data)
        with self.assertRaises(template.TemplateError) as e:
            template.from_dict(data)
        return e.exception.problems

    def one(self, change, text):
        found = self.problems(change)
        self.assertEqual(len(found), 1, found)
        self.assertIn(text, found[0])

    def test_examples(self):
        for pdk, path in FILES.items():
            t = template.load(path)
            self.assertEqual((t.pdk, t.size), (pdk, (80.0, 50.0)))
            self.assertEqual([n for n, _ in t.ports], PORTS)
        self.assertEqual({s.name: s.box for s in t.pins},
                         {"VINP": (0, 34.5, 2, 35.5), "VINN": (0, 24.5, 2, 25.5), "EN": (0, 9.5, 2, 10.5),
                          "IBIAS": (39.5, 0, 40.5, 2), "VOUT": (78, 29.5, 80, 30.5)})

    def test_mistakes(self):
        pin = lambda **kw: lambda d: d["pins"][0].update(kw)          # noqa: E731
        pad = lambda **kw: lambda d: d["power"][0].update(kw)         # noqa: E731
        for change, text in (
                (lambda d: d.update(format=2), "format: 2 is not supported"),
                (lambda d: d.update(pdk="sky130B"), "'sky130B' is not one of"),
                (lambda d: d.update(name="a cell"), "not a cell name"),
                (lambda d: d.update(size=[80]), "size"),
                (lambda d: d.update(size=[80, float("nan")]), "size"),
                (lambda d: d.update(pinz=[]), "unknown key 'pinz'"),
                (lambda d: d["limits"].update(forbid="HW_FET"), "forbid is a list"),
                (pin(layer="met9"), "layer 'met9'"),
                (pin(layer="met4"), "above the template's top_metal"),
                (pin(edge="north"), "edge 'north'"),
                (pin(at=0.2), "outside the outline"),
                (pin(at=35.001), "grid"),
                (pin(at="35"), "at is the pin's centre"),
                (pin(size=[0.1, 2]), "minimum width"),
                (pin(size=[0.2, 0.2]), "minimum area"),
                (pin(role="supply"), "role 'supply'"),
                (pin(name=False), "put it in quotes"),
                (pin(name="VINN"), "more than one pin"),
                (pin(at=26.1), "closer than met2's spacing"),
                (pad(name="VINP"), "both a pin and a power pad"),
                (pad(role=None), "role None"),
                (pad(box=[5, 45, 5, 48]), "box is"),
                (pad(box=[5, 5.2, 75, 8]), "closer than met3's spacing"),
                (pad(box=[5, 40, 75, 48]), "maximum width")):
            with self.subTest(text=text):
                self.one(change, text)

    def test_every_mistake_is_listed(self):
        def change(d):
            d["pins"][0]["edge"] = "north"
            d["pins"][1]["layer"] = "met9"
        self.assertEqual(len(self.problems(change)), 2)

    def test_wide_metal_spacing(self):
        def pads(gap):
            data = copy.deepcopy(self.data)
            data["power"] = [{"name": "VDD", "layer": "met3", "box": [5, 20, 20, 23.8], "role": "supply"},
                             {"name": "VSS", "layer": "met3", "box": [5, 23.8 + gap, 20, 26], "role": "ground"}]
            return data
        template.from_dict(pads(0.4))
        with self.assertRaisesRegex(template.TemplateError, "closer than met3's spacing, 0.4"):
            template.from_dict(pads(0.35))

    def test_not_yaml(self):
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "t.yaml")
            with open(path, "w") as f:
                f.write("pins: [")
            with self.assertRaisesRegex(template.TemplateError, "not valid YAML"):
                template.load(path)


class TestLayout(unittest.TestCase):
    def test_shapes_labels_and_limits(self):
        for pdk, path in FILES.items():
            with self.subTest(pdk=pdk):
                t, table = template.load(path), pdk_rules.get(pdk)
                ly = db.Layout()
                cell = template.draw(ly, t)
                self.assertEqual(cell.dbbox(ly.layer(*table.outline)), db.DBox(0, 0, 80, 50))
                self.assertEqual(cell.dbbox(), db.DBox(0, 0, 80, 50))
                got = {x.name: x for x in check.port_terminals(ly, cell, PORTS, table)}
                self.assertEqual(sorted(got), sorted(PORTS))
                for s in t.shapes:
                    self.assertEqual(got[s.name].layer, s.layer)
                    metal = db.Region(cell.begin_shapes_rec(ly.layer(*table.layer(s.layer))))
                    self.assertFalse((metal & db.Region(db.DBox(*s.box).to_itype(ly.dbu))).is_empty())
                self.assertEqual(limits.get(ly), t.limits)
                with self.assertRaisesRegex(ValueError, "already has a cell"):
                    template.draw(ly, t)

    def test_klayouts_technology_names(self):
        from klayout_tools.core import pdk as core_pdk
        self.assertEqual(core_pdk.technology("gf180mcuD", ["", "gf180mcu"]), "gf180mcu")
        self.assertEqual(core_pdk.technology("sky130A", ["", "sky130"]), "sky130")
        self.assertEqual(core_pdk.technology("sky130A", ["", "sky130A"]), "sky130A")
        self.assertEqual(core_pdk.technology("sky130A", ["", "sg13g2"]), "sky130A")

    def test_label_ports_keeps_the_pins_labels(self):
        from klayout_tools.route import maze
        table = pdk_rules.get("sky130A")
        ly = db.Layout()
        cell = template.draw(ly, template.load(FILES["sky130A"]))
        cell.shapes(ly.layer(*table.layer("met3"))).insert(db.DBox(30, 20, 40, 21))        # a net without a label
        terms = {t.name: [t] for t in check.port_terminals(ly, cell, PORTS, table)}
        at = db.DPoint(35, 20.5)
        terms["OUT2"] = [terminals.Terminal(None, "OUT2", "met3", at, db.DBox(at, at))]
        for _ in range(2):
            out = maze.label_ports(maze.Router(ly, cell, table), terms, PORTS + ["OUT2"])
            self.assertEqual(sorted(out), sorted(PORTS + ["OUT2"]))
            texts = [s.text.string for m in table.label.values() for s in cell.shapes(ly.layer(*m)).each() if s.is_text()]
            self.assertEqual(sorted(texts), sorted(PORTS + ["OUT2"]))

    def test_label_ports_does_not_hide_an_open(self):
        """A pin and its device on separate metal: a second label would make LVS join them by name."""
        from klayout_tools.route import maze
        table = pdk_rules.get("sky130A")
        ly = db.Layout()
        cell = template.draw(ly, template.load(FILES["sky130A"]))
        cell.shapes(ly.layer(*table.layer("met2"))).insert(db.DBox(30, 20, 40, 21))
        at = db.DPoint(35, 20.5)
        terms = {"VOUT": [terminals.Terminal("XM1", "D", "met2", at, db.DBox(at, at))]}
        self.assertEqual(maze.label_ports(maze.Router(ly, cell, table), terms, ["VOUT"]), {})
        texts = [s.text.string for s in cell.shapes(ly.layer(*table.label["met2"])).each() if s.is_text()]
        self.assertEqual(texts.count("VOUT"), 1)

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as work:
            gds, sym = os.path.join(work, "c.gds"), os.path.join(work, "c.sym")
            self.assertEqual(template.main([FILES["sky130A"], "--gds", gds, "--sym", sym]), 0)
            ly = db.Layout()
            ly.read(gds)
            self.assertEqual(ly.top_cell().name, "example_analog_cell")
            self.assertEqual(importer.read_limits(gds + ".kt.json"), {"top_metal": "met3", "forbid": ["*cap_mim*"]})
            self.assertTrue(os.path.isfile(sym))


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestImport(unittest.TestCase):
    def test_a_schematic_links_to_the_pins(self):
        import klayout_magic_pcells as kmp
        kmp.register("sky130A")
        ly = db.Layout()
        top = template.draw(ly, template.load(FILES["sky130A"]))
        with tempfile.TemporaryDirectory() as work:
            spice = os.path.join(work, "c.spice")
            with open(spice, "w") as f:
                f.write(".subckt example_analog_cell %s\n"
                        "XM1 VOUT VINP VSS VSS sky130_fd_pr__nfet_01v8 L=0.5 W=2 nf=1 m=1\n.ends\n" % " ".join(PORTS))
            _, sidecar = importer.import_file(ly, top, spice, "sky130A")
        res = check.check(ly, top, sidecar, pdk_rules.get("sky130A"))
        self.assertEqual(res.shorts, [])
        self.assertTrue({"VOUT", "VINP", "VSS"} <= set(res.opens), res.summary())
        pins = {t.name for net in ("VOUT", "VINP", "VSS") for pair in res.pairs[net] for t in pair if t.pin}
        self.assertEqual(pins, {"VOUT", "VINP", "VSS"})


@unittest.skipUnless(shutil.which("xschem") and os.path.isfile(xschem.xschemrc("sky130A")),
                     "needs xschem and the sky130A xschemrc")
class TestSymbol(unittest.TestCase):
    def test_xschem_reads_the_pins(self):
        """A schematic that places the symbol with a label on each pin netlists it with the ports in order."""
        t = template.load(FILES["sky130A"])
        with tempfile.TemporaryDirectory() as work:
            template.write_symbol(t, os.path.join(work, t.name + ".sym"))
            pins = [line for line in template.symbol(t).splitlines() if line.startswith("B 5")]
            self.assertEqual(len(pins), len(PORTS))
            text = "v {xschem version=3.4.8RC file_version=1.3}\nC {%s.sym} 0 0 0 0 {name=x1}\n" % t.name
            for k, line in enumerate(pins):
                x0, y0, x1, y1 = map(float, line.split()[2:6])
                text += "C {lab_pin.sym} %g %g 0 0 {name=p%d lab=net_%s}\n" % (
                    (x0 + x1) / 2, (y0 + y1) / 2, k, line.split("name=")[1].split()[0])
            top = os.path.join(work, "top.sch")
            with open(top, "w") as f:
                f.write(text)
            with open(os.path.join(work, t.name + ".sch"), "w") as f:
                f.write("v {xschem version=3.4.8RC file_version=1.3}\n")
            out = os.path.join(work, "out")
            subprocess.run(["xschem", "--rcfile", xschem.xschemrc("sky130A"), "-q", "-x", "-r", "-n", "-o", out,
                            "--tcl", "append XSCHEM_LIBRARY_PATH :%s" % work, top], cwd=work,
                           env=dict(os.environ, PDK="sky130A"), capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL)
            with open(os.path.join(out, "top.spice")) as f:
                lines = f.read().splitlines()
        self.assertIn("x1 %s %s" % (" ".join("net_" + n for n in PORTS), t.name), lines)
        self.assertIn(".subckt %s %s" % (t.name, " ".join(PORTS)), [" ".join(x.split()) for x in lines])


if __name__ == "__main__":
    unittest.main()
