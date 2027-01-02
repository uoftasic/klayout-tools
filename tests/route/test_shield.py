"""Shields (RTE-7, route.shield): metal of a quiet net beside a net's wires, tied, connected right and clean in both decks.

    python3 -m unittest tests.route.test_shield
"""

import os
import shutil
import tempfile
import unittest

import klayout.db as db

from klayout_tools import pdk
from tests.power._util import HAVE_MAGIC, REPO
from tests.route.test_designs import _module


class TestBand(unittest.TestCase):
    def test_share(self):
        from klayout_tools.matching.checker import shield_band
        wire = db.Region(db.Box(0, 0, 10000, 200))
        both = db.Region(db.Box(-600, -600, 10600, 800)) - wire
        self.assertAlmostEqual(shield_band(wire, both, 0.6, 0, 0.001), 1.0)
        self.assertEqual(shield_band(wire, db.Region(), 0.6, 0, 0.001), 0)
        # with a spacing rule the band starts where a shield may be
        far = db.Region(db.Box(-1100, -1100, 11100, 1300)) - db.Region(db.Box(-500, -500, 10500, 700))
        self.assertAlmostEqual(shield_band(wire, far, 0.6, 0.5, 0.001), 1.0)
        self.assertIsNone(shield_band(db.Region(), both, 0.6, 0, 0.001))


class _Shield:
    PDK = design = net = None
    BY = "VSS"
    SPACING = None
    LEAST = {}              # {layer: share of the band at least}

    @classmethod
    def setUpClass(cls):
        from klayout_tools.route import maze, shield
        from klayout_tools.route.rules import Rule
        mod = _module(cls.design)

        class Placed(mod.Layout):
            def route(self):
                pass
        cls.table = pdk.get(cls.PDK)
        lay = Placed(cls.PDK).build(os.path.join(REPO, "designs", cls.design, cls.PDK, cls.design + ".spice"))
        cls.ly, cls.top, cls.sidecar = lay.ly, lay.top, lay.sidecar
        cls.rules = {cls.net: Rule(None, cls.SPACING, 1)} if cls.SPACING else {}
        _, failed = maze.route_opens(cls.ly, cls.top, cls.sidecar, cls.table, rules=cls.rules, taper=True)
        assert not failed, failed
        cls.before = cls.metal()
        cls.result = cls.again()

    @classmethod
    def again(cls):
        from klayout_tools.route import shield
        return shield.shield(cls.ly, cls.top, cls.sidecar, cls.table, cls.net, cls.BY, rules=cls.rules)

    @classmethod
    def metal(cls):
        return {li: db.Region(cls.top.begin_shapes_rec(li)).merged() for li in cls.ly.layer_indexes()}

    def test_covers(self):
        for layer, least in self.LEAST.items():
            self.assertGreaterEqual(self.result.coverage[layer], least, self.result)
            self.assertLess(self.result.before[layer], 0.1)
        self.assertGreater(self.result.pieces, 0)

    def test_connected(self):
        from klayout_tools.schematic import check
        got = check.check(self.ly, self.top, self.sidecar, self.table)
        self.assertEqual((list(got.opens), list(got.shorts)), ([], []))

    def test_checker_agrees(self):
        from klayout_tools.matching import checker
        from klayout_tools.schematic.constraints import from_dict
        data = {"shield": [{"net": self.net, "with": self.BY}]}
        if self.SPACING:
            data["net_classes"] = {"quiet": {"nets": [self.net], "spacing": self.SPACING}}
        found = [text for group, text, _ in checker.check(self.ly, self.top, self.sidecar, self.table, from_dict(data))
                 if group.startswith("shield")]
        low = sorted(name for name, share in self.result.coverage.items() if share < checker.SHIELD_COVER)
        self.assertEqual(sorted(text.split(" on ")[1].split(":")[0] for text in found), low, found)

    def test_again_and_removed(self):
        """Twice is once, and taking it out leaves the layout as it was."""
        from klayout_tools.route import shield
        first = self.metal()
        try:
            self.again()
            second = self.metal()
            self.assertTrue(all((first[li] ^ second.get(li, db.Region())).is_empty() for li in first))
            self.assertGreater(shield.remove(self.ly, self.top, self.net), 0)
            self.assertEqual(shield.shapes_for(self.ly, self.top), [])
            self.assertTrue(all((r ^ self.before.get(li, db.Region())).is_empty() for li, r in self.metal().items()))
        finally:
            self.again()

    def test_refused(self):
        from klayout_tools.route import shield
        with self.assertRaises(ValueError):
            shield.shield(self.ly, self.top, self.sidecar, self.table, self.BY, self.BY)
        with self.assertRaises(KeyError):
            shield.shield(self.ly, self.top, self.sidecar, self.table, self.net, "NOPE")

    def test_decks(self):
        from klayout_tools.verify import signoff
        work = tempfile.mkdtemp(prefix="shield_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        gds = os.path.join(work, "s.gds")
        self.ly.write(gds)
        for deck in (signoff.klayout_drc, signoff.magic_drc):
            with self.subTest(deck=deck.__name__):
                self.assertEqual(deck(gds, self.top.name, tempfile.mkdtemp(dir=work), pdk=self.PDK), {})


@unittest.skipUnless(HAVE_MAGIC, "needs Magic and the PDKs")
class TestOtaSky130(_Shield, unittest.TestCase):
    PDK, design, net = "sky130A", "ota5t", "VOUT"
    LEAST = {"met1": 0.4, "met2": 0.75}


@unittest.skipUnless(HAVE_MAGIC, "needs Magic and the PDKs")
class TestOtaGf180(_Shield, unittest.TestCase):
    PDK, design, net = "gf180mcuD", "ota5t", "VOUT"
    LEAST = {"metal2": 0.45, "metal3": 0.55}


@unittest.skipUnless(HAVE_MAGIC, "needs Magic and the PDKs")
class TestOtaSpaced(_Shield, unittest.TestCase):
    """A net with a spacing rule: its shield keeps the distance too."""
    PDK, design, net, SPACING = "sky130A", "ota5t", "VOUT", 0.28
    LEAST = {"met2": 0.5}


if __name__ == "__main__":
    unittest.main()
