"""Off transistors (source, gate and drain on one net) are left out of the comparison: the SPICE filter netgen's
netlists go through (``verify.dummies``), and both engines on a gf180mcuD layout with one drawn next to the 5T OTA.

    python3 -m unittest tests.lvs.test_dummies
"""

import os
import shutil
import tempfile
import unittest

import klayout.db as db

from klayout_tools.verify import dummies, signoff

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GF_OTA = os.path.join(REPO, "designs", "ota5t", "gf180mcuD", "ota5t")
UNIT = """.subckt unit G D S B
X0 S G D B sky130_fd_pr__nfet_01v8 ad=0.58 pd=4.58
+ w=2 l=0.5
.ends
"""


class TestDrop(unittest.TestCase):
    def test_a_unit_goes_when_its_pins_are_tied(self):
        text, n = dummies.drop(UNIT + ".subckt top S D G B\nXa S S S B unit\nXb G D S B unit\nXc s S s B\n+ unit\n.ends\n")
        self.assertEqual(n, 2)
        self.assertIn("Xb G D S B unit", text)
        self.assertNotIn("Xa", text)
        self.assertNotIn("Xc", text)
        self.assertIn(".subckt unit", text)

    def test_a_transistor_goes(self):
        for line, gone in (("M1 A A A B nfet_03v3 L=0.5u W=4u", 1), ("XM1 A A A B sky130_fd_pr__pfet_01v8 L=0.5 W=4", 1),
                           ("M1 D A A B nfet_03v3 L=0.5u W=4u", 0), ("XM1 A G A B sky130_fd_pr__nfet_01v8 L=1 W=4", 0),
                           ("XC1 A A cap_mim_2f0fF c_width=5e-6 c_length=5e-6", 0), ("R1 A A A res", 0),
                           ("XR1 A A B sky130_fd_pr__res_xhigh_po_0p35 L=5 mult=1", 1),
                           ("XR1 A D B ppolyf_u_1k r_width=1e-6 r_length=5e-6", 0),
                           ("XR1 A A B ppolyf_u_1k r_width=1e-6 r_length=5e-6", 1)):
            with self.subTest(line):
                self.assertEqual(dummies.drop(".subckt top A B D G\n%s\n.ends\n" % line)[1], gone)

    def test_a_cell_with_anything_live_stays(self):
        mixed = UNIT + ".subckt pair G D S B\nXa S S S B unit\nXb G D S B unit\n.ends\n"
        text, n = dummies.drop(mixed + ".subckt top A B C D\nXp A C D B pair\n.ends\n")
        self.assertEqual(n, 1)                       # Xa, inside the pair
        self.assertIn("Xp", text)
        text, n = dummies.drop(mixed + ".subckt top A B\nXp A A A B pair\n.ends\n")
        self.assertNotIn("Xp", text)                 # every transistor in it is off
        cap = UNIT.replace(".ends", "C0 G S 1f\n.ends")
        self.assertEqual(dummies.drop(cap + ".subckt top A B\nXa A A A B unit\n.ends\n")[1], 0)

    def test_an_internal_net_is_not_the_parents(self):
        cell = ".subckt cell S B\nX0 S n1 S B sky130_fd_pr__nfet_01v8 w=1 l=1\n.ends\n"
        self.assertEqual(dummies.drop(cell + ".subckt top n1 B\nXa n1 B cell\n.ends\n")[1], 0)

    def test_an_empty_black_box_stays(self):
        self.assertEqual(dummies.drop(".subckt box A B\n.ends\n.subckt top A\nXb A A box\n.ends\n")[1], 0)

    def test_nothing_to_drop_returns_the_text(self):
        text = UNIT + ".subckt top A B C D\nXa A B C D unit\n.ends"
        self.assertEqual(dummies.drop(text), (text, 0))


@unittest.skipUnless(all(map(shutil.which, ("klayout", "magic", "netgen")))
                     and os.path.isdir(os.path.join(signoff.PDK_ROOT, "gf180mcuD")),
                     "needs KLayout, Magic, netgen and gf180mcuD")
class TestEngines(unittest.TestCase):
    def matched(self, tied):
        """(KLayout, netgen) for the 5T OTA with an nfet next to it: off when ``tied`` by a metal1 plate, else live."""
        with tempfile.TemporaryDirectory(prefix="kt_dummies_") as work:
            layout = db.Layout()
            layout.read(GF_OTA + ".gds")
            top = layout.cell("ota5t")
            at = db.DVector(top.dbbox().right + 10, top.dbbox().bottom)
            boxes = {(22, 0): [(0, 0, 2, 1)], (32, 0): [(-0.3, -0.3, 2.3, 1.3)],
                     (30, 0): [(0.86, -0.3, 1.14, 2.2), (0.7, 1.5, 1.3, 2.1)],
                     (33, 0): [(0.3, 0.39, 0.52, 0.61), (1.48, 0.39, 1.7, 0.61), (0.89, 1.7, 1.11, 1.92)],
                     (34, 0): [(0.1, 0.1, 1.9, 2.1)] if tied else [(0.2, 0.2, 0.6, 0.8), (1.4, 0.2, 1.8, 0.8),
                                                                   (0.75, 1.55, 1.25, 2.05)]}
            for ld, shapes in boxes.items():
                for box in shapes:
                    top.shapes(layout.layer(*ld)).insert(db.DBox(*box).moved(at))
            gds = os.path.join(work, "ota5t.gds")
            layout.write(gds)
            return tuple(compare(gds, "ota5t", GF_OTA + ".spice", os.path.join(work, name), "gf180mcuD")[0]
                         for name, compare in (("k", signoff.klayout_lvs), ("n", signoff.netgen_compare)))

    def test_a_dummy_matches_and_a_live_device_does_not(self):
        self.assertEqual(self.matched(True), (True, True))
        self.assertEqual(self.matched(False), (False, False))


if __name__ == "__main__":
    unittest.main()
