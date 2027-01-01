"""Testbenches from a cell template's ports (roadmap TPO-5, ``sim.testbench``).

    python3 -m unittest tests.sim.test_testbench
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml

from klayout_tools import target
from klayout_tools.schematic import template
from klayout_tools.sim import datasheet, pvt, testbench
from tests.schematic.test_template import FILES

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
BENCH = {"bias": {"IBIAS": "10u"}, "inputs": {"VINP": 0.8}, "load": "2p",
         "limits": {"supply_current": "100u", "outputs": {"VOUT": [0.2, 1.6]}}}


def example(pdk="sky130A", bench=BENCH, edit=None):
    with open(FILES[pdk]) as f:
        data = yaml.safe_load(f)
    if bench is not None:
        data["testbench"] = bench
    if edit:
        edit(data)
    return template.from_dict(data)


class TestSection(unittest.TestCase):
    def test_values(self):
        v = example().testbench
        self.assertAlmostEqual(v["bias"]["IBIAS"], 1e-5)
        self.assertAlmostEqual(v["limits"]["supply_current"], 1e-4)
        self.assertEqual(v["inputs"], {"VINP": 0.8})

    def test_every_problem_is_listed(self):
        with self.assertRaises(template.TemplateError) as e:
            example(bench={"bias": {"VINP": "10u", "IBIAS": "lots"}, "active_low": ["VOUT"], "load": -1, "colour": 1,
                           "supplies": {"VDD": 0}, "limits": {"supply_current": "none", "outputs": {"VOUT": [2, 1]}}})
        text = "\n".join(e.exception.problems)
        for part in ("VINP is not a pin with the role bias", "IBIAS is not a number", "active_low", "load is", "'colour'",
                     "VDD is not above 0", "supply_current is a current", "VOUT is not [lowest, highest]"):
            self.assertIn(part, text)


class TestBench(unittest.TestCase):
    def test_each_role_has_its_source(self):
        def edit(data):
            for name, role, at in (("SPARE", "unused", 15), ("IO", "inout", 20), ("ENB", "enable", 30)):
                data["pins"].append(dict(data["pins"][-1], name=name, role=role, at=at, edge="top" if at < 25 else "bottom"))
            data["testbench"] = dict(BENCH, active_low=["ENB"], supplies={"VDD": 3.6})
        sources = {net[2:]: (kind, value) for kind, _, net, value in testbench.Bench(example(edit=edit)).sources()}
        self.assertEqual(sources, {
            "vinp": ("vsource", "0.8"), "vinn": ("vsource", "CACE[CACE\\{vdd\\} / 2]"), "en": ("vsource", "CACE\\{vdd\\}"),
            "enb": ("vsource", "0"), "ibias": ("isource", "-1e-05"), "vout": ("capa", "2e-12"), "spare": ("res", "1G"),
            "io": ("res", "1G"), "vdd": ("vsource", "CACE[CACE\\{vdd\\} * 2]"), "vss": ("vsource", "0")})

    def test_a_bias_needs_its_current(self):
        with self.assertRaisesRegex(testbench.BenchError, "IBIAS: its current is missing"):
            testbench.Bench(example(bench=None))

    def test_datasheet(self):
        for pdk in FILES:
            with self.subTest(pdk):
                bench = testbench.Bench(example(pdk))
                sheet = testbench.datasheet(bench)
                op = sheet["parameters"]["operating_point"]
                self.assertEqual(op["tool"]["ngspice"]["variables"], ["i_vdd", "ioff_vdd", "v_vout"])
                self.assertEqual(list(op["spec"]), ["i_vdd", "ioff_vdd", "v_vout"])
                self.assertEqual(op["spec"]["i_vdd"]["maximum"], {"value": 100.0})             # uA
                self.assertEqual(op["spec"]["v_vout"]["minimum"], {"value": 0.2})
                low, mid, high = pvt.table(pdk)["supply"]
                self.assertEqual(op["conditions"]["vdd"], {"minimum": low, "typical": mid, "maximum": high})


class TestFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="kt_bench_")
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def test_write(self):
        t = example()
        testbench.write(t, self.dir)
        sheet = self.path("cace", t.name + ".yaml")
        self.assertEqual(datasheet.problems(sheet), [])
        with open(self.path("cace", "templates", "op.sch")) as f:
            text = f.read()
        for name, (x, y) in testbench.symbol_pins(self.path(t.name + ".sym")).items():
            self.assertRegex(text, r"lab_pin\.sym\} %g %g 0 0 \{name=l\d+ sig_type=std_logic lab=n_%s\}"
                             % (x, y, name.lower()))

    def test_a_hooked_xschemrc_is_kept(self):
        # The xschem contract (environment.md, rule 1): an xschemrc is only appended to, never rewritten.
        t = example()
        testbench.write(t, self.dir)
        rc = self.path("cace", "templates", "xschemrc")
        with open(os.path.join("docs", "contracts", "xschem", "fixtures", "xschemrc", "hook-block.txt")) as f:
            block = f.read()
        with open(rc, "a") as f:
            f.write("\n" + block)
        with open(rc) as f:
            hooked = f.read()
        written = testbench.write(t, self.dir)
        with open(rc) as f:
            self.assertEqual(f.read(), hooked)
        self.assertNotIn(rc, written)

    def test_another_cells_symbol_is_refused(self):
        t = example()
        with open(self.path(t.name + ".sym"), "w") as f:
            f.write("B 5 -2.5 -2.5 2.5 2.5 {name=A dir=in}\n")
        with self.assertRaisesRegex(testbench.BenchError, "has not the template's pins"):
            testbench.write(t, self.dir)
        self.assertFalse(os.path.exists(self.path("cace")))

    def test_kpex_view(self):
        """The schematic's port order, and the substrate port on the ground pin."""
        t = example()
        testbench.write(t, self.dir)
        sheet = self.path("cace", t.name + ".yaml")
        ports = [n for n, _ in t.ports]
        with open(self.path("x.spice"), "w") as f:
            f.write(".SUBCKT %s %s sky130_gnd\nR1 VINP VOUT 1k\n.ENDS %s\n" % (t.name, " ".join(reversed(ports)), t.name))
        self.assertEqual(testbench.ground_pin(sheet), "VSS")
        path = testbench.kpex_view(sheet, self.path("x.spice"), ports, "VSS")
        self.assertEqual(path, self.path("cace_netlist", "pex", t.name + ".spice"))
        with open(path) as f:
            text = f.read()
        self.assertIn(".subckt %s %s\n" % (t.name, " ".join(ports)), text)
        self.assertRegex(text, r"Xpex %s VSS %s__pex_x" % (" ".join(reversed(ports)), t.name))

    def test_target_wants_an_extraction_for_kpex(self):
        for name in ("c.gds", "c.spice", "s.yaml"):
            open(self.path(name), "w").close()
        data = {"format": 1, "pdk": "sky130A", "layout": "c.gds", "top": "c", "schematic": "c.spice",
                "steps": [{"cace": {"datasheet": "s.yaml", "source": "kpex"}}]}
        with self.assertRaisesRegex(target.TargetError, "needs an extract step"):
            target.from_dict(data, self.path("t.yaml"))
        data["steps"].insert(0, "extract")
        target.from_dict(data, self.path("t.yaml"))
        data["steps"][1]["cace"]["source"] = "magic"
        with self.assertRaisesRegex(target.TargetError, "source 'magic'"):
            target.from_dict(data, self.path("t.yaml"))


@unittest.skipUnless(all(map(shutil.which, ("ngspice", "xschem", "xvfb-run")))
                     and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD")),
                     "needs ngspice, xschem and gf180mcuD")
class TestSimulation(unittest.TestCase):
    """The testbench as xschem netlists it, in ngspice, around a cell with known currents (gf180mcuD, whose
    models load fast)."""

    def test_operating_point(self):
        t = example("gf180mcuD", dict(BENCH, limits={}))
        with tempfile.TemporaryDirectory(prefix="kt_bench_") as folder:
            testbench.write(t, folder)
            sch = os.path.join(folder, "cace", "templates", "op.sch")
            with open(sch) as f:
                text = f.read()
            for a, b in (("CACE\\{PDK_ROOT\\}", PDK_ROOT), ("CACE\\{PDK\\}", "gf180mcuD"), ("CACE\\{corner\\}", "typical"),
                         ("CACE[CACE\\{vdd\\} / 2]", "1.65"), ("CACE\\{vdd\\}", "3.3"), ("CACE\\{temperature\\}", "27"),
                         ("CACE\\{DUT_path\\}", folder + "/dut.spice"),
                         ("CACE\\{simpath\\}/CACE\\{filename\\}_CACE\\{N\\}.data", folder + "/out.data")):
                self.assertIn(a, text)
                text = text.replace(a, b)
            with open(sch, "w") as f:
                f.write(text)
            # 1 mA from VDD while EN is high; VOUT is the bias pin's voltage, 10 uA in 50 kohm
            with open(folder + "/dut.spice", "w") as f:
                f.write(".subckt %s %s\nG1 VDD VSS EN VSS %.9g\nR1 IBIAS VSS 50k\nE1 VOUT VSS IBIAS VSS 1\n.ends\n" % (
                    t.name, " ".join(n for n, _ in t.ports), 1e-3 / 3.3))
            env = dict(os.environ, PDK="gf180mcuD", PDK_ROOT=PDK_ROOT)
            p = subprocess.run(["xvfb-run", "-a", "xschem", "--rcfile",
                                os.path.join(folder, "cace", "templates", "xschemrc"),
                                "-n", "-s", "-q", "-x", "-o", folder, "-N", "op.spice", sch], env=env, cwd=folder,
                               capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            self.assertTrue(os.path.isfile(folder + "/op.spice"), p.stdout + p.stderr)
            p = subprocess.run(["ngspice", "-b", "op.spice"], cwd=folder, capture_output=True, text=True, timeout=300,
                               stdin=subprocess.DEVNULL)
            self.assertTrue(os.path.isfile(folder + "/out.data"), (p.stdout + p.stderr)[-2000:])
            with open(folder + "/out.data") as f:
                on, off, out = map(float, re.split(r"\s+", f.read().strip()))
        self.assertAlmostEqual(on, 1e-3, delta=1e-6)
        self.assertAlmostEqual(off, 0, delta=1e-8)
        self.assertAlmostEqual(out, 0.5, delta=1e-3)


if __name__ == "__main__":
    unittest.main()
