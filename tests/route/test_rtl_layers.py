"""RTL blocks' supply pins and straps are on met4 (RTL-6): with an RTL block in the link, the router, the Route
tool, Route all, the flight lines and Unroute use met4 too (``schematic.check.routing_layers``).

    python3 -m unittest tests.route.test_rtl_layers
"""

import unittest

from tests.route.test_maze import T, _box, _cell, _term

from klayout_tools.route import maze, unroute
from klayout_tools.schematic.check import routing_layers

PLAIN = {"instances": {"XM1": {"terminals": {}}}}
WITH_RTL = {"instances": {"XM1": {"terminals": {}}, "x1": {"rtl": {"module": "pwm"}, "terminals": {}}}}


class TestRoutingLayers(unittest.TestCase):
    def test_layers(self):
        self.assertEqual(routing_layers(PLAIN, T), ["li", "met1", "met2", "met3"])
        self.assertEqual(routing_layers(WITH_RTL, T), ["li", "met1", "met2", "met3", "met4"])
        self.assertEqual(routing_layers({}, T), ["li", "met1", "met2", "met3"])

    def test_route_to_a_met4_strap(self):
        ly, cell = _cell()
        _box(ly, cell, "met4", 20, 0, 21.6, 30)         # a supply strap of the block
        _box(ly, cell, "met1", 0, 10, 2, 12)            # a device's pad on the same net
        strap, pad = _term("met4", 20.8, 15), _term("met1", 1, 11)
        with self.assertRaises(maze.NoRoute):
            maze.Router(ly, cell, T, layers=routing_layers(PLAIN, T)).route(pad, strap, "VPWR")
        route = maze.Router(ly, cell, T, layers=routing_layers(WITH_RTL, T)).route(pad, strap, "VPWR",
                                                                                   insert=True)
        self.assertGreater(route.vias, 0)
        # Unroute sees the router's met4 leg when the link has the RTL block
        names = [n for n, _ in unroute._stack(ly, T, WITH_RTL)[0]]
        self.assertIn("met4", names)
        self.assertNotIn("met4", [n for n, _ in unroute._stack(ly, T)[0]])


if __name__ == "__main__":
    unittest.main()
