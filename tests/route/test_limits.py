"""Layout limits (TPO-1, ``core.limits``): the highest metal and the devices a layout may not use, in the router, the
connectivity check, live DRC's quick check and the sidecar.

    python3 -m unittest tests.route.test_limits
"""

import json
import os
import tempfile
import unittest

import klayout.db as db
from tests.route.test_maze import T, _box, _cell, _term

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits, sidecar
from klayout_tools.route import maze
from klayout_tools.schematic import importer
from klayout_tools.schematic.check import routing_layers
from klayout_tools.schematic.session import Session, report_text
from klayout_tools.verify import engine
from klayout_tools.verify import limits as verify_limits

MIM = "sky130_fd_pr__cap_mim_m3_1"


class TestSetting(unittest.TestCase):
    def test_no_limits(self):
        ly, cell = _cell()
        self.assertEqual(limits.get(ly), {})
        self.assertEqual(limits.allowed(ly, T, ["met3", "met5"]), ["met3", "met5"])
        self.assertEqual(limits.forbidden_layers(ly, T), [])
        self.assertIsNone(limits.device_reason(ly, T, MIM))

    def test_metals(self):
        ly, _ = _cell()
        limits.set(ly, T, "met3")
        self.assertEqual(limits.forbidden_layers(ly, T), ["via3", "met4", "via4", "met5"])
        self.assertEqual(limits.metal_reason(ly, T, "met4"), "met4 is above this layout's highest metal, met3")
        gf = pdk_rules.get("gf180mcuD")
        with self.assertRaises(ValueError):
            limits.set(ly, gf, "met3")
        limits.set(ly, gf, "metal3")
        self.assertEqual(limits.forbidden_layers(ly, gf), ["via3", "metal4", "via4", "metal5"])
        limits.set(ly, gf)
        self.assertEqual(limits.get(ly), {})

    def test_devices(self):
        ly, _ = _cell()
        limits.set(ly, T, "met3", ["hw_fet", "*res_xhigh*"])
        self.assertIn("not allowed", limits.device_reason(ly, T, "HW_FET"))
        self.assertIn("not allowed", limits.device_reason(ly, T, "sky130_fd_pr__res_xhigh_po_0p35__kmp_0a1b2c3d$1"))
        self.assertIn("met4 is above", limits.device_reason(ly, T, MIM + "__kmp_0d135f2d"))       # its top plate
        self.assertIsNone(limits.device_reason(ly, T, "PWR_FINGER"))
        limits.set(ly, T, "met4")
        self.assertIsNone(limits.device_reason(ly, T, MIM))

    def test_form_context(self):
        ly, _ = _cell()
        limits.set(ly, T, "met2")
        limits.current = lambda: (ly, T)
        try:
            self.assertIsNotNone(limits.current_metal_reason("sky130A", "met3"))
            self.assertIsNone(limits.current_metal_reason("sky130A", "met2"))
            self.assertIsNone(limits.current_metal_reason("gf180mcuD", "metal3"))
        finally:
            limits.current = None


class TestRouter(unittest.TestCase):
    def test_router_stops_at_the_highest_metal(self):
        ly, cell = _cell()
        _box(ly, cell, "met1", 0, 0, 1, 1)
        _box(ly, cell, "met1", 10, 0, 11, 1)
        _box(ly, cell, "met1", 5, -20, 5.5, 20)             # a wall on met1: only a higher metal gets across
        a, b = _term("met1", 0.5, 0.5), _term("met1", 10.5, 0.5)
        limits.set(ly, T, "met1")
        with self.assertRaises(maze.NoRoute):
            maze.Router(ly, cell, T, layers=["met1", "met2", "met3"]).route(a, b, "A")
        limits.set(ly, T, "met2")
        route = maze.Router(ly, cell, T, layers=["met1", "met2", "met3"]).route(a, b, "A", insert=True)
        self.assertIn("met2", route.shapes)
        self.assertNotIn("met3", route.shapes)
        self.assertEqual(verify_limits.check(ly, cell, T), [])

    def test_a_scratch_copy_keeps_the_limits(self):
        ly, cell = _cell()
        limits.set(ly, T, "met2")
        copy = db.Layout()
        copy.assign(ly)                                     # what Move Routed plans on
        self.assertEqual([x.name for x in maze.Router(copy, copy.cell("top"), T).layers], ["li", "met1", "met2"])

    def test_flight_lines(self):
        ly, _ = _cell()
        limits.set(ly, T, "met3")
        link = {"instances": {"XC1": {"cell": MIM, "terminals": {}}}}
        self.assertEqual(routing_layers(link, T)[-1], "met4")
        self.assertEqual(routing_layers(link, T, ly)[-1], "met3")


class TestCheck(unittest.TestCase):
    def _layout(self):
        ly, cell = _cell()
        _box(ly, cell, "met3", 0, 0, 10, 10)
        _box(ly, cell, "met4", 0, 0, 100, 1)
        cap = ly.create_cell(MIM)
        _box(ly, cap, "met3", 0, 0, 4, 4)
        holder = ly.create_cell("block")
        holder.insert(db.DCellInstArray(cap, db.DTrans(db.DVector(1, 1))))
        cell.insert(db.DCellInstArray(holder, db.DTrans(1, False, db.DVector(20, 20))))
        return ly, cell

    def test_whole_cell(self):
        ly, cell = self._layout()
        self.assertEqual(verify_limits.check(ly, cell, T), [])
        limits.set(ly, T, "met3")
        found = verify_limits.check(ly, cell, T)
        self.assertEqual({r for r, _ in found},
                         {"limits: %s: met4 is above this layout's highest metal, met3" % MIM,
                          "limits: met4 above met3"})
        box = next(b for r, b in found if MIM in r)
        self.assertEqual(box, db.DBox(15, 21, 19, 25))      # through the block that places it, turned by 90°

    def test_live_window(self):
        """The hook in ``engine``: a shape larger than the window is still marked, and nothing outside it."""
        ly, cell = self._layout()
        limits.set(ly, T, "met3", [MIM])
        engine.EXTRA_CHECKS.append(verify_limits.live_check)
        try:
            near = engine.check_area(ly, cell, db.DBox(40, -5, 50, 5), "sky130A", tiers=(0,))[0]
            away = engine.check_area(ly, cell, db.DBox(40, 40, 50, 50), "sky130A", tiers=(0,))[0]
        finally:
            engine.EXTRA_CHECKS.remove(verify_limits.live_check)
        self.assertEqual([r for r, _ in near], ["limits: met4 above met3"])
        self.assertEqual(away, [])

    def test_metal_of_another_pdk(self):
        ly, cell = self._layout()
        limits.put(ly, {"top_metal": "metal3"})
        self.assertIn("not a metal of sky130A", verify_limits.check(ly, cell, T)[0][0])


class TestSidecar(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "top.gds")

    def tearDown(self):
        self.dir.cleanup()

    def _reload(self):
        ly, _ = _cell()
        session = Session()
        session.file_link(ly, self.path)
        return ly, session

    def test_without_a_schematic(self):
        ly, cell = _cell()
        Session().set_limits(ly, T, "met4", ["HW_FET"], self.path)
        back, session = self._reload()
        self.assertEqual(limits.get(back), {"top_metal": "met4", "forbid": ["HW_FET"]})
        self.assertIsNone(session.link(back, self.path, "top"))
        self.assertIsNone(session.link(back, self.path))

    def test_with_links(self):
        """One linked cell (sdl1) and several (sdl2); a file without limits is written as before."""
        for names in (["top"], ["top", "block"]):
            cells = {n: importer.sidecar(_Circuit(n), {}, "sky130A") for n in names}
            file = sidecar.path(self.path)
            importer.write_link(cells, file)
            with open(file) as f:
                self.assertNotIn("limits", json.load(f))
            ly, session = self._reload()
            session.set_limits(ly, T, "met3", (), self.path)
            back, session = self._reload()
            self.assertEqual(limits.get(back), {"top_metal": "met3"})
            self.assertEqual(sorted(session.file_link(back, self.path)["cells"]), sorted(names))
            self.assertNotIn("limits", session.link(back, self.path, "top")["sidecar"])

    def test_report(self):
        ly, _ = _cell()
        limits.set(ly, T, "met3")
        out = Session._outside_limits(ly, {"instances": {"XC1": {"cell": MIM}, "XM1": {"cell": "nfet"}}}, "sky130A")
        self.assertEqual(list(out), ["XC1"])
        self.assertIn("XC1", report_text({"outside_limits": out}))


class _Circuit:
    ports = ()

    def __init__(self, name):
        self.name = name


if __name__ == "__main__":
    unittest.main()
