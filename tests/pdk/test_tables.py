"""The shared rule table (pdk_rules) and the per-package tables built from it.

legacy_tables.json is a snapshot of the four tables as they were written by
hand before version 0.9 (klayout_power_pcells, klayout_gen, klayout_centroid,
live_verify tier 0). Building them from pdk_rules must give the same values,
so moving to the shared table changed no geometry.

    python3 -m unittest discover -s tests/pdk -t .
"""

import importlib.util
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "python"))

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.pdk import mapped  # noqa: E402


def _j(o):
    """The snapshot's JSON form: tuple keys as repr strings, tuples as lists."""
    if isinstance(o, dict):
        return {k if isinstance(k, str) else repr(k): _j(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_j(x) for x in o]
    return o


def _close(test, a, b, path=""):
    """Equal, floats within 1e-9."""
    if isinstance(a, float) or isinstance(b, float):
        test.assertAlmostEqual(a, b, places=9, msg=path)
    elif isinstance(a, dict):
        test.assertEqual(sorted(a), sorted(b), path)
        for k in a:
            _close(test, a[k], b[k], path + "/" + k)
    elif isinstance(a, list):
        test.assertEqual(len(a), len(b), path)
        for i, (x, y) in enumerate(zip(a, b)):
            _close(test, x, y, "%s[%d]" % (path, i))
    else:
        test.assertEqual(a, b, path)


class TestLegacyTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HERE, "legacy_tables.json")) as f:
            cls.legacy = json.load(f)

    def test_power(self):
        from klayout_tools.power import rules
        _close(self, _j(rules.PDKS), self.legacy["power"], "power")

    def test_gen(self):
        from klayout_tools.gen import rules
        # gf180mcuD's stack goes on to metal5 through via4 since the MIM top plate is routed (it is a 5-metal
        # stack); the snapshot ends at metal4 with no cut above it
        tables = _j(rules.PDKS)
        stack = tables["gf180mcuD"]["stack"]
        self.assertEqual(stack[3][3:], ["via4", 0.26, 0.26, 0.06, 0.06])
        self.assertEqual(stack[4], ["met5", 0.44, 0.5625, None, 0, 0, 0, 0])
        tables["gf180mcuD"]["stack"] = stack[:3] + [stack[3][:3] + [None, 0, 0, 0, 0]]
        _close(self, tables, self.legacy["gen"], "gen")

    def test_centroid(self):
        from klayout_tools.core import overlays
        from klayout_tools.matching import rules
        # PLT-2 (A3): the unit labels left 81/79 for the 255/30 overlay, on every PDK; the rest is as before, except
        # the "mim" and "mim_m4" tables that MAT-3 added after the legacy snapshot, and gf180mcuD's MIM bottom plate
        tables = {pdk: {k: v for k, v in t.items() if k not in ("label_layer", "mim", "mim_m4")}
                  for pdk, t in rules.PDKS.items()}
        del tables["gf180mcuD"]["bottom_plates"]
        # gf180mcuD's salicide block (SB.2) and RESISTOR marker (HRES.1), added after the snapshot so poly resistor
        # units keep their SAB 0.42 um apart and merge their markers
        self.assertEqual(tables["gf180mcuD"]["layers"].pop((49, 0)), (0.42, "keep"))
        self.assertEqual(tables["gf180mcuD"]["layers"].pop((62, 0)), (0.40, "merge"))
        self.assertEqual(self.legacy["centroid"]["gf180mcuD"].pop("bottom_plates", {}), {})
        legacy = {pdk: {k: v for k, v in t.items() if k != "label_layer"} for pdk, t in self.legacy["centroid"].items()}
        _close(self, _j(tables), legacy, "centroid")
        self.assertEqual({pdk: tuple(t["label_layer"]) for pdk, t in rules.PDKS.items()},
                         {pdk: overlays.UNIT_LABEL for pdk in rules.PDKS})

    def test_live_verify_tier0(self):
        spec = importlib.util.spec_from_file_location("lv_pdk", os.path.join(REPO, "python", "klayout_tools", "verify", "pdk.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _close(self, _j(mod.TIER0), self.legacy["tier0"], "tier0")


class TestTable(unittest.TestCase):
    def test_every_rule_is_well_formed(self):
        for name, t in pdk_rules.tables().items():
            for key, r in t.rules.items():
                with self.subTest(pdk=name, rule=key):
                    self.assertGreaterEqual(r.value, 0)
                    if r.src != "use" and r.kind:
                        self.assertTrue(r.rule, "a probed rule needs its id")
                    for layer in r.on:
                        self.assertIn(layer, t.layers)
                    if r.kind == "enc":
                        self.assertEqual(len(r.on), 2)
                    if r.kind not in ("area", None) and r.src != "use":
                        # on the grid
                        self.assertAlmostEqual(round(r.value / t.grid) * t.grid, r.value, places=9)

    def test_extract_tables(self):
        # power.analysis.ron's sheet and contact resistances (EXTRACT): every layer is the table's own
        from klayout_tools.power.analysis import ron
        for name in ("sky130A", "gf180mcuD"):
            t = pdk_rules.get(name)
            tc = ron.tech(name)
            with self.subTest(pdk=name):
                for m, rs in tc["metals"]:
                    self.assertIn(m, t.layers)
                    self.assertGreater(rs, 0)
                for cut, lo, hi, r, size in tc["cuts"]:
                    self.assertTrue({cut, lo, hi} <= set(t.layers), (cut, lo, hi))
                    if cut in t.rules:                      # gf180mcuD's table stops at via3
                        self.assertAlmostEqual(size, t.um(cut))
                sd = tc["sd_contact"]
                self.assertIn(sd["layer"], t.layers)
                self.assertIn(sd["inject"], [m for m, _ in tc["metals"]])
        self.assertEqual(ron.SKY130A["licon"], {"n": 185.0, "p": 585.0, "size": 0.17})

    def test_array_rules_name_their_size(self):
        """The router needs the cuts on a side from which a cut's array spacing holds."""
        for name, t in pdk_rules.tables().items():
            self.assertEqual([k for k, r in t.rules.items() if k.endswith("_s_array") and not r.wide], [], name)

    def test_stack_keys_exist(self):
        for name, t in pdk_rules.tables().items():
            for metal, cut, lo, hi in t.stack:
                self.assertIn(metal + "_w", t.rules)
                self.assertIn(metal + "_area", t.rules)
                if cut:
                    for k in (cut, cut + "_s", lo, hi):
                        self.assertIn(k, t.rules, (name, k))

    def test_unknown_pdk(self):
        with self.assertRaises(KeyError):
            pdk_rules.get("nope")


class TestMapped(unittest.TestCase):
    def test_glayout_schema(self):
        for name in pdk_rules.NAMES:
            with self.subTest(name):
                m = mapped.glayout(name)
                self.assertTrue(set(m["glayers"]) <= set(mapped.VALID_GLAYERS))
                self.assertEqual(set(m["grules"]), set(mapped.VALID_GLAYERS))
                for a, row in m["grules"].items():
                    self.assertEqual(set(row), set(mapped.VALID_GLAYERS))
                    for b, rule in row.items():
                        if rule:
                            self.assertTrue(set(rule) <= mapped.RULE_KEYS, (a, b, rule))
                met1 = m["grules"]["met1"]["met1"]
                self.assertGreater(met1["min_width"], 0)
                self.assertGreater(met1["min_separation"], 0)

    def test_sky130_name_shift(self):
        # gLayout calls sky130's li1 "met1" and licon "mcon" (its metal names are shifted by one)
        m = mapped.glayout("sky130A")
        self.assertEqual(m["glayers"]["met1"], (67, 20))
        self.assertEqual(m["glayers"]["mcon"], (66, 44))
        self.assertEqual(m["glayers"]["via1"], (67, 44))
        self.assertEqual(m["glayers"]["met2"], (68, 20))
        self.assertEqual(m["grules"]["met1"]["met1"], {"min_width": 0.17, "min_separation": 0.17})
        self.assertEqual(m["grules"]["via1"]["via1"], {"min_width": 0.17, "min_separation": 0.19, "width": 0.17})


if __name__ == "__main__":
    unittest.main()
