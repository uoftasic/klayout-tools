"""The constraint file (roadmap MAT-1): detection on the reference netlists, every check the loader makes, and
the round trip through YAML.

    python3 -m unittest tests.schematic.test_constraints
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import PY  # noqa: F401  (paths)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OTA = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice")


class TestConstraints(unittest.TestCase):
    def setUp(self):
        from klayout_tools.schematic import constraints, netlist
        self.C = constraints
        self.circuit = netlist.read_file(OTA, "ota5t")
        self.work = tempfile.mkdtemp(prefix="constraints_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def test_detect_the_ota(self):
        c = self.C.detect(self.circuit)
        self.assertEqual([(m["devices"], m["style"]) for m in c.match],
                         [(["XM1", "XM2"], "common_centroid"), (["XM3", "XM4"], "common_centroid")])
        self.assertEqual(c.symmetry[0]["pairs"], [["XM1", "XM2"], ["XM3", "XM4"]])
        self.assertEqual(c.symmetry[0]["self"], ["XM5"])
        self.assertEqual(sorted(c.net_classes["power"]["nets"]), ["VDD", "VSS"])
        self.assertEqual(c.net_classes["inputs"]["nets"], ["VINP", "VINN"])
        self.assertEqual(c.net_class("vdd")[0], "power")
        self.assertEqual(c.matched_with("xm2")[0]["devices"], ["XM1", "XM2"])

    def test_ratioed_mirror(self):
        from klayout_tools.schematic import netlist
        text = (".subckt m IN OUT VSS\nXM1 IN IN VSS VSS sky130_fd_pr__nfet_01v8 W=1 L=1\n"
                "XM2 OUT IN VSS VSS sky130_fd_pr__nfet_01v8 W=4 L=1\n.ends\n")
        c = self.C.detect(netlist.read(text, "m"))
        self.assertEqual(c.match[0]["style"], "interdigitated")
        self.assertEqual(c.match[0]["ratio"], [1.0, 4.0])
        self.assertEqual(c.symmetry, [])

    def test_round_trip(self):
        c = self.C.detect(self.circuit)
        path = self.C.save(c, os.path.join(self.work, "ota5t" + self.C.SUFFIX))
        back = self.C.load(path, self.circuit)
        self.assertEqual(back.as_dict(), c.as_dict())
        with open(path) as f:
            self.assertTrue(f.readline().startswith("# Constraints"))

    def test_problems_are_all_reported(self):
        data = {"version": 1, "colour": "red",
                "match": [{"name": "a", "devices": ["XM1", "XM9"], "style": "spiral", "ratio": [1]},
                          {"name": "b", "devices": ["XM1", "XM3"]}],
                "symmetry": [{"axis": "diagonal", "pairs": [["XM1"]]}],
                "net_classes": {"power": {"nets": ["VDD", "NOPE"], "width": -1, "vias": 1.5},
                                "other": {"nets": ["VDD"]}},
                "shield": [{"net": "VOUT"}]}
        with self.assertRaises(self.C.ConstraintError) as cm:
            self.C.from_dict(data, self.circuit)
        text = "\n".join(cm.exception.problems)
        for want in ("unknown key 'colour'", "device not in the schematic: XM9", "style 'spiral'",
                     "ratio needs one positive number per device", "XM1 is already in match a",
                     "axis 'diagonal'", "net not in the schematic: NOPE", "width must be a positive number",
                     "vias must be a positive integer", "VDD is already in class power", "with is missing"):
            self.assertIn(want, text)
        self.C.from_dict({"match": [{"devices": ["XM1", "XM9"]}]})      # without the circuit: names unchecked

    def test_bad_yaml_and_paths(self):
        path = os.path.join(self.work, "x" + self.C.SUFFIX)
        with open(path, "w") as f:
            f.write("match: [\n")
        with self.assertRaisesRegex(self.C.ConstraintError, "not valid YAML"):
            self.C.load(path)
        self.assertEqual(self.C.path_for("/a/b/ota5t.sch"), "/a/b/ota5t.constraints.yaml")
        sch = os.path.join(self.work, "ota5t.sch")
        open(os.path.join(self.work, "ota5t.constraints.yaml"), "w").close()
        self.assertEqual(self.C.for_layout({"source": {"path": "ota5t.sch"}}, os.path.join(self.work, "o.gds")),
                         self.C.path_for(sch))
        self.assertIsNone(self.C.for_layout({}, None))


if __name__ == "__main__":
    unittest.main()
