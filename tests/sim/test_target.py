"""Run a target (roadmap TPO-6, ``klayout_tools.target``): what a target file may say, and which steps run. The steps'
tools are stand-ins here but in ``TestSteps``, which exports and checks a real cell without them.

    python3 -m unittest tests.sim.test_target
"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import klayout.db as db
import yaml

from klayout_tools import target
from klayout_tools.schematic import template
from klayout_tools.sim import datasheet
from klayout_tools.verify import receipt
from tests.power._util import REPO
from tests.schematic.test_template import FILES

CLEAN = {e: {"violations": 0, "rules": {}} for e in receipt.DRC_ENGINES}
MATCH = {e: {"matched": True} for e in receipt.LVS_ENGINES}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="kt_target_")
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.template = template.load(FILES["sky130A"])
        layout = db.Layout()
        template.draw(layout, self.template)
        layout.top_cell().shapes(layout.layer(255, 20)).insert(db.DBox(0, 0, 90, 90))       # a room's outline
        layout.write(self.path("cell.gds"))
        for name in ("cell.spice", "sheet.yaml"):
            with open(self.path(name), "w") as f:
                f.write("* %s\n" % name)

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def data(self, steps, **more):
        return dict({"format": 1, "pdk": "sky130A", "layout": "cell.gds", "top": self.template.name,
                     "schematic": "cell.spice", "steps": steps}, **more)

    def write(self, steps, **more):
        with open(self.path("t.yaml"), "w") as f:
            yaml.safe_dump(self.data(steps, **more), f)
        return self.path("t.yaml")

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = target.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def result(self):
        with open(self.path("build", target.RESULT)) as f:
            return json.load(f)


class TestFile(Base):
    def problems(self, data):
        with self.assertRaises(target.TargetError) as e:
            target.from_dict(data, self.path("t.yaml"))
        return e.exception.problems

    def test_forms_of_a_step(self):
        t = target.from_dict(self.data(["drc", {"lvs": None}, {"template": "cell.spice"}, {"extract": {"mode": "CC"}},
                                        {"cace": "sheet.yaml"}]), self.path("t.yaml"))
        self.assertEqual(t.steps, [("drc", {}), ("lvs", {}), ("template", {"file": "cell.spice"}),
                                   ("extract", {"mode": "CC"}), ("cace", {"datasheet": "sheet.yaml"})])
        self.assertEqual((t.layout, t.work), (self.path("cell.gds"), self.path("build")))

    def test_every_problem_at_once(self):
        got = self.problems({"format": 2, "pdk": "sky130", "layout": "x", "steps": [
            "foo", {"drc": "fast"}, {"lvs": {"skip": {"magic": "x"}}}, "cace", {"extract": "XX"},
            {"density": {"chip": 3}}, {"template": {"file": "a", "b": 1}}], "extra": 1})
        for text in ("unknown key 'extra'", "format: 2", "pdk: 'sky130'", "top: missing", "no step 'foo'",
                     "drc takes no options", "lvs needs a schematic", "cace needs datasheet", "mode 'XX'",
                     "chip is not true or false", "template has no option 'b'"):
            self.assertTrue(any(text in p for p in got), (text, got))
        self.assertIn("steps: a list with at least one step", self.problems(self.data([])))

    def test_order_files_and_receipt(self):
        self.assertIn("steps: export goes first, so that every other step checks what it writes",
                      self.problems(self.data(["drc", "export"])))
        self.assertIn("steps: drc is there twice", self.problems(self.data(["drc", "drc"])))
        self.assertIn("no file %s" % self.path("none.yaml"), self.problems(self.data([{"template": "none.yaml"}])))
        self.assertIn("receipt: needs the steps drc and lvs", self.problems(self.data(["drc"], receipt="r.json")))


class TestRun(Base):
    def test_one_failing_step_does_not_hide_the_others(self):
        path = self.write(["export", "drc", "lvs", "antenna"], receipt="r.json")
        drc = dict(CLEAN, magic={"violations": 2, "rules": {"m1.1": 2}})
        with mock.patch.object(receipt, "run_drc", return_value=drc) as ran, \
                mock.patch.object(receipt, "run_lvs", return_value=MATCH), \
                mock.patch("klayout_tools.verify.antenna.check", side_effect=OSError("no magic")):
            code, text = self.main(path)
        self.assertEqual(code, 1)
        self.assertEqual(ran.call_args[0][0], self.path("build", "export", self.template.name + ".gds"))
        got = self.result()
        self.assertEqual([(s["name"], s["ok"]) for s in got["steps"]],
                         [("export", True), ("drc", False), ("lvs", True), ("antenna", False)])
        self.assertIn("magic 2 (m1.1 x2)", got["steps"][1]["summary"])
        self.assertEqual(got["steps"][3]["summary"], "OSError: no magic")
        self.assertIn("failed: drc, antenna", text)
        self.assertFalse(receipt.read(self.path("r.json"))["passed"])

    def test_nothing_runs_on_a_layout_that_was_not_exported(self):
        path = self.write(["export", "drc"], top="other")
        with mock.patch.object(receipt, "run_drc") as ran:
            self.assertEqual(self.main(path)[0], 1)
        ran.assert_not_called()
        self.assertEqual(self.result()["steps"][1]["summary"], "not run: export failed")

    def test_receipt_has_the_template_even_when_its_check_broke(self):
        path = self.write(["drc", "lvs", {"template": FILES["sky130A"]}], receipt="r.json")
        with mock.patch.object(receipt, "run_drc", return_value=CLEAN), \
                mock.patch.object(receipt, "run_lvs", return_value=MATCH), \
                mock.patch("klayout_tools.verify.template.check_file") as check:
            check.return_value = (self.template, self.template.name, [])
            self.assertEqual(self.main(path)[0], 0)
            self.assertTrue(receipt.read(self.path("r.json"))["passed"])
            check.side_effect = RuntimeError("broken")
            self.assertEqual(self.main(path)[0], 1)
        got = receipt.read(self.path("r.json"))
        self.assertFalse(got["passed"])
        self.assertIn("broken", got["template"]["error"])

    def test_only(self):
        path = self.write(["export", "drc", "lvs"], receipt="r.json")
        with mock.patch.object(receipt, "run_drc", return_value=CLEAN), \
                mock.patch.object(receipt, "run_lvs") as lvs:
            self.assertEqual(self.main(path, "--only", "drc")[0], 0)
        lvs.assert_not_called()
        self.assertEqual([s["name"] for s in self.result()["steps"]], ["export", "drc"])
        self.assertFalse(os.path.exists(self.path("r.json")))                  # not the whole target
        self.assertEqual(self.main(path, "--only", "foo")[0], 2)
        self.assertEqual(self.main(path, "--check")[0], 0)
        self.assertEqual(self.main(self.path("none.yaml"))[0], 2)


class TestSteps(Base):
    def test_export_template_and_density(self):
        path = self.write(["export", {"template": FILES["sky130A"]}, "density"])
        self.assertEqual(self.main(path)[0], 1)
        export, fits, density = self.result()["steps"]
        self.assertEqual(export["removed"], {"Rooms": 1})
        self.assertEqual(fits["violations"], 7)                       # an empty template: no pin is on a device
        self.assertTrue(os.path.isfile(fits["rdb"]))
        self.assertTrue(density["ok"], density)                       # a block: chip limits measured, not judged
        self.assertIn("not judged", density["summary"])
        self.assertEqual(self.main(self.write([{"density": {"chip": True}}]))[0], 1)
        self.assertEqual(self.main(self.write([{"export": "cell.gds"}]))[0], 1)        # never over the layout itself

    def test_limited_datasheet(self):
        source = os.path.join(REPO, "designs", "ota5t", "sky130A", "cace", "ota5t.yaml")
        got = datasheet.load(datasheet.limited(source, self.path("runs"), 2))
        self.assertEqual(got["paths"]["root"], os.path.join(REPO, "designs", "ota5t", "sky130A"))
        starts = {p["tool"]["ngspice"]["spiceinit_path"] for p in got["parameters"].values()
                  if isinstance(p.get("tool"), dict) and "ngspice" in p["tool"]}
        self.assertEqual(starts, {self.path("runs", "spiceinit")})
        with open(self.path("runs", "spiceinit")) as f:
            lines = [line.split(";")[0].strip() for line in f.read().splitlines() if line.startswith("set num_threads")]
        self.assertEqual(lines, ["set num_threads=2"])


if __name__ == "__main__":
    unittest.main()
