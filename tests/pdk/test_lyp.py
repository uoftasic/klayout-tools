"""Phase 0.9: one layer-property file per PDK, shared by all packages.

No package here ships its own .lyp: klayout-magic-pcells names the PDK's own
file (its pdk-*.json), and KLayout loads it with the PDK's tech. That works
only if every layer the rule table (and so every generator) draws has an
entry in it.

    python3 -m unittest tests.pdk.test_lyp
"""

import os
import re
import unittest

import sys as _sys
_sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

from klayout_tools import pdk as pdk_rules  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
LYP = {"sky130A": "sky130A/libs.tech/klayout/tech/sky130A.lyp",
       "gf180mcuD": "gf180mcuD/libs.tech/klayout/tech/gf180mcu.lyp"}


class TestLyp(unittest.TestCase):
    def check(self, pdk):
        path = os.path.join(PDK_ROOT, LYP[pdk])
        if not os.path.isfile(path):
            self.skipTest("needs " + pdk)
        with open(path) as f:
            have = {(int(a), int(b)) for a, b in re.findall(r"<source>[^<@]*?(\d+)/(\d+)", f.read())}
        T = pdk_rules.get(pdk)
        self.assertEqual(sorted(n for n in T.layers if tuple(T.layer(n)) not in have), [])

    def test_sky130A(self):
        self.check("sky130A")

    def test_gf180mcuD(self):
        self.check("gf180mcuD")


if __name__ == "__main__":
    unittest.main()
