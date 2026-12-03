"""Routing order (``route.priority``): priority groups stored in the link decide which nets Route all routes
first; within a group, and for the nets in no group, the shortest flight line first.

    python3 -m unittest tests.route.test_priority
"""

import os
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools.route import priority


class TestGroups(unittest.TestCase):
    def test_set_rank_and_errors(self):
        sc = {"instances": {"XM1": {"terminals": {"D": "out", "G": "in", "S": "VSS"}},
                            "XM2": {"terminals": {"D": "out", "G": "bias", "S": "VDD"}}}}
        self.assertEqual(priority.nets(sc), ["bias", "in", "out", "VDD", "VSS"])
        self.assertEqual(priority.set_groups(sc, [["VDD", "VSS"], [], ["out"]]), [["VDD", "VSS"], ["out"]])
        self.assertEqual(priority.groups(sc), [["VDD", "VSS"], ["out"]])
        rank = priority.rank(priority.groups(sc))
        self.assertEqual([rank(n) for n in ("vss", "OUT", "in")], [0, 1, 2])
        with self.assertRaises(ValueError):
            priority.set_groups(sc, [["VDD"], ["vdd"]])
        self.assertEqual(priority.set_groups(sc, []), [])
        self.assertNotIn(priority.KEY, sc)


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestRouteAll(unittest.TestCase):
    def test_groups_routed_first(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp
        from klayout_tools import pdk
        from klayout_tools.route import maze
        from klayout_tools.schematic.session import Session
        kmp.register("sky130A")
        with tempfile.TemporaryDirectory() as work:
            ly = db.Layout()
            ly.dbu = 0.001
            top = ly.create_cell("ota5t")
            s = Session()
            path = os.path.join(work, "ota.gds")
            s.import_netlist(ly, top, os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.spice"), path,
                             pdk="sky130A", placement="connectivity")
            sc = s.link(ly, path, top)["sidecar"]
            opens = s.check(ly, top, path).opens
            nets = sorted(opens, key=lambda n: -len(opens[n]))
            first, second = nets[0], nets[1]
            priority.set_groups(sc, [[second], [first]])
            routes, failed = maze.route_opens(ly, top, sc, pdk.get("sky130A"))
            self.assertFalse(failed)
            order = list(dict.fromkeys(r.net for r in routes))
            self.assertEqual(order[:2], [second, first])
            self.assertTrue(s.check(ly, top, path).clean)
