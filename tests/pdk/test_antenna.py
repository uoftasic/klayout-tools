"""The antenna limits in the rule table are those of the PDK's Magic tech file (its ``antenna`` and ``height`` lines).

    python3 -m unittest tests.pdk.test_antenna
"""

import os
import re
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))

from klayout_tools import pdk as pdk_rules  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
# the tech file's short names -> the rule table's layers
NAMES = {"sky130A": {"poly": "poly", "allcont": "licon", "li": "li", "mcon": "mcon", "v1": "via", "v2": "via2",
                     "v3": "via3", "v4": "via4", **{"m%d" % k: "met%d" % k for k in range(1, 6)}},
         "gf180mcuD": {"poly": "poly2", "allcont": "contact", **{"via%d" % k: "via%d" % k for k in range(1, 5)},
                       **{"m%d" % k: "metal%d" % k for k in range(1, 6)}}}


class TestAntennaRules(unittest.TestCase):
    def test_against_the_tech_file(self):
        for pdk, names in NAMES.items():
            tech = os.path.join(PDK_ROOT, pdk, "libs.tech", "magic", pdk + ".tech")
            if not os.path.isfile(tech):
                self.skipTest("no %s" % tech)
            with open(tech) as f:
                text = f.read()
            thick = {m[0]: float(m[1]) for m in re.findall(r"^ height\s+all(\w+)\s+\S+\s+(\S+)", text, re.M)}
            want = {}
            for types, how, rest in re.findall(r"^ antenna (\S+) (sidewall|surface) (.+)$", text, re.M):
                values = [None if v == "none" else float(v) for v in rest.split()]
                for t in types.split(","):
                    if t in names:
                        want[names[t]] = (how, thick[t] if how == "sidewall" else 0, *(values + [0])[:3])
            with self.subTest(pdk=pdk):
                self.assertEqual({k: tuple(v) for k, v in pdk_rules.get(pdk).antenna.items()}, want)


if __name__ == "__main__":
    unittest.main()
