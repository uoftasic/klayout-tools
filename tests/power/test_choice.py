"""Power device choice (roadmap SCH-2, the part REF-1 needs): override entries for PWR_FINGER and HW_FET, and
the waffle sized to a W.

    python3 -m unittest tests.power.test_choice
"""

import unittest

from tests.power._util import HAVE_KLAYOUT


@unittest.skipUnless(HAVE_KLAYOUT, "the klayout Python module is not installed")
class TestChoice(unittest.TestCase):
    def setUp(self):
        from klayout_tools.power import choice
        self.choice = choice

    def test_finger(self):
        e = self.choice.override("finger", "pfet_01v8")
        self.assertEqual((e["cell"], e["params"]["W"], e["fixed"]["body_to_source"]), ("PWR_FINGER", "W * m", True))
        self.assertFalse(self.choice.override("finger", "nfet_01v8", body_on_source=False)["fixed"]["body_to_source"])

    def test_shape_in_the_override(self):
        C = self.choice
        plain = C.override("finger", "pfet_g5v0d10v5")
        self.assertEqual(C.shape_of(plain), {"w_finger": None, "rows": 1, "grid_w": 0.0})
        self.assertIsNone(C.shape_of({"cell": "HW_FET", "fixed": {"nx": 4}}))
        e = C.with_shape(plain, {"w_finger": 20, "rows": 5, "grid_w": 2})
        self.assertEqual(C.shape_of(e), {"w_finger": 20.0, "rows": 5, "grid_w": 2.0})
        self.assertNotIn("w_finger", e["params"])
        back = C.with_shape(e, {})              # every key written: a drawn cell keeps what its entry leaves out
        self.assertEqual(back["params"], plain["params"])
        self.assertEqual(back["fixed"], dict(plain["fixed"], rows=1, grid_w=0.0))
        self.assertEqual(C.shape_of(plain), {"w_finger": None, "rows": 1, "grid_w": 0.0})      # not changed in place
        with self.assertRaisesRegex(C.ChoiceError, "shape"):
            C.full_shape({"fingers": 3})

    def test_decap_shape_in_the_override(self):
        C = self.choice
        plain = {"cell": "DECAP", "params": {"w": "W", "l": "L", "m": "m"}, "fixed": {"device": "nfet_01v8"}}
        auto = {"w_finger": None, "rows": 0, "aspect": 1.0}
        self.assertEqual(C.shape_of(plain), auto)
        self.assertEqual(C.with_shape(plain, auto), plain)          # nothing written over a shape set on the block
        e = C.with_shape(plain, {"rows": 3, "w_finger": 5})
        self.assertEqual(e["fixed"], {"device": "nfet_01v8", "rows": 3, "finger_w": 5.0})
        self.assertEqual(C.shape_of(e), {"w_finger": 5.0, "rows": 3, "aspect": 1.0})
        back = C.with_shape(e, {"aspect": 4})                       # what it had is set back
        self.assertEqual(back["fixed"], {"device": "nfet_01v8", "rows": 0, "finger_w": 0.0, "aspect": 4.0})
        self.assertIsNone(C.shape_for({"rows": 2, "grid_w": 2.0}, "decap"))     # a finger cell's
        self.assertEqual(C.shape_for({"rows": 2}, "decap"), {"rows": 2})
        with self.assertRaisesRegex(C.ChoiceError, "decap"):
            C.full_shape({"grid_w": 2.0}, "decap")

    def test_refusals(self):
        C = self.choice
        with self.assertRaisesRegex(C.ChoiceError, "cannot be drawn as a finger"):
            C.override("finger", "pfet_g5v0d16v0")
        with self.assertRaisesRegex(C.ChoiceError, "body"):
            C.override("waffle", "nfet_01v8", W=100, body_on_source=False)
        with self.assertRaisesRegex(C.ChoiceError, "needs the device's W"):
            C.override("waffle", "nfet_01v8")
        with self.assertRaisesRegex(C.ChoiceError, "kind"):
            C.override("strip", "nfet_01v8")

    def test_gate_count(self):
        from klayout_tools.power.waffle import WaffleParams, build
        for nx, ny in ((3, 3), (3, 5), (4, 2)):
            self.assertEqual(build(WaffleParams(nx=nx, ny=ny)).report["n_gates"], self.choice.gates(nx, ny))

    def test_waffle_sized_to_W(self):
        size = self.choice.size_waffle(141.0)                 # a 5 x 5 draws 141.2 um
        self.assertEqual((size["nx"], size["ny"]), (5, 5))
        self.assertLess(abs(size["error"]), 0.01, size)
        e = self.choice.override("waffle", "nfet_01v8", W=141.0, size=(5, 5))
        self.assertEqual((e["cell"], e["fixed"]["nx"], e["fixed"]["ny"]), ("HW_FET", 5, 5))
        self.assertEqual(e["terminals"], ["D", "G", "S", "S"])          # the bulk is the source
        self.assertAlmostEqual(e["choice"]["W"], size["W"])
        # the steps are coarse on a small waffle: 150 um is 6% from the nearest
        with self.assertRaisesRegex(self.choice.ChoiceError, "closest waffle"):
            self.choice.size_waffle(150.0)
        with self.assertRaisesRegex(self.choice.ChoiceError, "from 300"):
            self.choice.override("waffle", "nfet_01v8", W=300.0, size=(5, 5))

    def test_preview_of_a_large_waffle_is_quick(self):
        # the buck's 2000 um high side as a waffle: the Device setup dialog's preview froze KLayout for minutes
        # while it built four full cells; the preview sizes on the poly step only, with the same W
        import time
        row = {"name": "XMPH", "model": "pfet_01v8", "W": 2000.0, "allowed": ["standard", "finger", "waffle"],
               "body_on_source": True}
        t = time.time()
        p = self.choice.preview(row, "waffle")
        self.assertLess(time.time() - t, 10.0)
        self.assertLess(abs(p["error"]), 0.05, p)
        self.assertEqual(self.choice.preview(row, "waffle"), p)                 # kept for the session
        small = self.choice.size_waffle(141.0, full=False)
        self.assertEqual({k: small[k] for k in ("nx", "ny", "W")},
                         {k: v for k, v in self.choice.size_waffle(141.0).items() if k in ("nx", "ny", "W")})


if __name__ == "__main__":
    unittest.main()
