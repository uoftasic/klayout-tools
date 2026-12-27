"""The constraint checker (roadmap MAT-2) on the 5T OTA layout: its detected constraint file, then variations
that break or keep each check.

    python3 -m unittest tests.matching.test_checker
"""

import copy
import os
import unittest

from tests.power._util import HAVE_MAGIC, REPO

GDS = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestChecker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.core import sidecar
        from klayout_tools.schematic import constraints, importer
        kmp.register("sky130A")
        cls.T = pdk_rules.get("sky130A")
        cls.sc = importer.read_sidecar(sidecar.path(GDS))
        cls.base = constraints.load(constraints.for_layout(cls.sc, GDS))

    def setUp(self):
        import klayout.db as db
        self.ly = db.Layout()
        self.ly.read(GDS)
        self.top = self.ly.cell("ota5t")

    def run_check(self, c, **kw):
        from klayout_tools.matching import checker
        return checker.check(self.ly, self.top, self.sc, self.T, c, **kw)

    def constraints(self, **parts):
        from klayout_tools.schematic import constraints
        c = copy.deepcopy(self.base)
        out = constraints.Constraints(**{k: parts.get(k, getattr(c, k)) for k in
                                         ("match", "symmetry", "net_classes", "shield")})
        return out

    def move(self, name, dx, dy):
        import klayout.db as db
        from klayout_tools.schematic import importer
        inst = importer.instances_by_name(self.top)[name]
        inst.dcplx_trans = db.DCplxTrans(dx, dy) * inst.dcplx_trans

    def messages(self, findings):
        return "\n".join("%s: %s" % (g, m) for g, m, _ in findings)

    def test_detected_file(self):
        found = self.run_check(self.constraints(net_classes={}))
        text = self.messages(found)
        self.assertIn("match pair_vinp_vinn: not a common centroid: XM1's centroid is 3.000 um", text)
        self.assertIn("match mirror_n1: not a common centroid", text)
        self.assertNotIn("symmetry", text)                    # the pairs are mirrored about x = 0, XM5 on it

    def test_symmetry_broken(self):
        self.move("XM2", 0.5, 0.0)
        self.move("XM5", 0.0, 0.0)
        text = self.messages(self.run_check(self.constraints(match=[], net_classes={})))
        self.assertIn("XM1/XM2: their midpoint is", text)
        self.move("XM4", 0.0, 0.3)
        self.assertIn("XM3/XM4: not level", self.messages(self.run_check(self.constraints(match=[], net_classes={}))))

    def test_gate_direction(self):
        """By how the gates follow each other: a finger narrower than it is long is not a turned one."""
        import klayout.db as db
        from klayout_tools.schematic import importer
        inst = importer.instances_by_name(self.top)["XM2"]
        inst.change_pcell_parameters({"w": 0.45, "l": 1.0})
        self.assertNotIn("run both ways", self.messages(self.run_check(self.constraints(net_classes={}))))
        inst.transform(db.DTrans(1, False, 0, 0))
        self.assertIn("XM1 vertical, XM2 horizontal", self.messages(self.run_check(self.constraints(net_classes={}))))

    def test_common_centroid_kept(self):
        import klayout.db as db
        from klayout_tools.schematic import importer
        insts = importer.instances_by_name(self.top)
        insts["XM2"].dcplx_trans = db.DCplxTrans(insts["XM1"].dcplx_trans)      # on top of each other
        c = self.constraints(match=[{"name": "p", "devices": ["XM1", "XM2"], "style": "common_centroid"}],
                             symmetry=[], net_classes={})
        self.assertEqual(self.run_check(c), [])

    def test_ratio_and_adjacency(self):
        c = self.constraints(match=[{"name": "r", "devices": ["XM1", "XM5"], "style": "adjacent"}], symmetry=[],
                             net_classes={})
        text = self.messages(self.run_check(c, gap=10.0))
        self.assertIn("gate area off the ratio 1:1: XM5 +300.0%", text)        # W 4 L 2 against W 4 L 0.5
        c.match[0]["ratio"] = [1, 4]
        self.assertEqual(self.run_check(c, gap=10.0), [])
        self.assertIn("not adjacent", self.messages(self.run_check(c, gap=1.0)))

    def test_net_classes_and_shield(self):
        strict = self.constraints(match=[], symmetry=[], net_classes={
            "power": {"nets": ["VDD", "VSS"], "width": 1.0, "vias": 2},
            "inputs": {"nets": ["VINP", "VINN"], "match_length": 0.05}},
            shield=[{"net": "VOUT", "with": "VSS", "layers": ["met2"]}])
        text = self.messages(self.run_check(strict))
        self.assertIn("VSS on met2 narrower than 1.000 um", text)
        self.assertIn("a via via of 1 cut, the class wants 2", text)
        self.assertIn("routed lengths differ by 20%", text)
        self.assertIn("VOUT on met2: 0% of a 0.60 um band around it is VSS", text)
        loose = self.constraints(match=[], symmetry=[], net_classes={
            "power": {"nets": ["VDD", "VSS"], "width": 0.2, "vias": 1},
            "inputs": {"nets": ["VINP", "VINN"], "match_length": 0.5}}, shield=[])
        self.assertEqual(self.run_check(loose), [])

    def test_spacing(self):
        close = self.constraints(match=[], symmetry=[], net_classes={"hv": {"nets": ["VDD"], "spacing": 3.0}},
                                 shield=[])
        self.assertIn("VDD on met2 closer than 3.000 um to another net", self.messages(self.run_check(close)))
        far = self.constraints(match=[], symmetry=[], net_classes={"hv": {"nets": ["VDD"], "spacing": 0.1}},
                               shield=[])
        self.assertEqual(self.run_check(far), [])

    def test_in_the_connectivity_check(self):
        from klayout_tools.schematic import check
        res = check.check(self.ly, self.top, self.sc, self.T, self.constraints(net_classes={}))
        self.assertEqual(len(res.constraints), 2)
        self.assertIn("2 constraint findings", res.summary())
        rdb = check.to_rdb(res, "ota5t")
        names = [c.name() for c in rdb.each_category()]
        self.assertTrue(any(n.startswith("constraint match pair_vinp_vinn") for n in names), names)


if __name__ == "__main__":
    unittest.main()
