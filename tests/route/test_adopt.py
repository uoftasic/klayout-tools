"""Wiring the Route tool did not draw is made editable (``route.branches.adopt``), so Move with routing works on
the reference designs: their wiring is adopted (tools/route/adopt_designs.py), and devices of the reference 5T
OTA move clean on both PDKs.

    python3 -m unittest tests.route.test_adopt
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, REPO

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


def _load(pdk):
    import klayout.db as db
    from klayout_tools import libraries
    from klayout_tools.schematic import importer
    libraries.register([pdk])
    gds = os.path.join(REPO, "designs", "ota5t", pdk, "ota5t.gds")
    ly = db.Layout()
    ly.read(gds)
    return ly, ly.cell("ota5t"), importer.read_link(gds + ".kt.json")["ota5t"]


@unittest.skipUnless(HAVE_KLAYOUT, "needs klayout")
class TestAdopt(unittest.TestCase):
    def test_reference_wiring_is_owned(self):
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import branches
        from klayout_tools.route.maze import DEFAULT_LAYERS
        for pdk in ("sky130A", "gf180mcuD"):
            ly, top, _ = _load(pdk)
            T = pdk_rules.get(pdk)
            for metal in DEFAULT_LAYERS[pdk]:
                li = ly.find_layer(*T.layer(metal))
                if li is None:
                    continue
                untagged = [s for s in top.shapes(li).each() if not s.is_text() and branches.ownership(s) is None]
                self.assertEqual(untagged, [], (pdk, metal))
            self.assertEqual(branches.adopt(ly, top, T), 0)          # nothing left to adopt

    def test_trunk_and_stubs(self):
        """Script wiring like the OTA's (a metal2 stub from each terminal to its net's metal3 track): the track
        is one branch, each stub a later one, so a stub can be unrouted alone."""
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import branches
        T = pdk_rules.get("sky130A")
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("T")

        def box(name, *b):
            top.shapes(ly.layer(*T.layer(name))).insert(db.DBox(*b))
        box("met3", 0, 0, 10, 0.4)                     # the track
        for x in (1, 5, 9):                            # three stubs: met2 up to a via2 under the track
            box("met2", x, -3, x + 0.3, 0.3)
            box("via2", x + 0.05, 0.05, x + 0.25, 0.25)
        self.assertEqual(branches.adopt(ly, top, T), 4)
        keys = {}
        for li in ly.layer_indexes():
            for s in top.shapes(li).each():
                keys.setdefault(branches.ownership(s)[0], []).append(ly.get_info(li).to_s())
        orders = sorted(k[0] for k in keys)
        track = [k for k, layers in keys.items() if layers == [ly.get_info(ly.find_layer(*T.layer("met3"))).to_s()]]
        self.assertEqual(len(track), 1)
        self.assertEqual(track[0][0], orders[0])                       # the trunk first, stubs later
        stub = next(k for k in keys if k != track[0])
        self.assertEqual(len(branches.removable_shapes(ly, top, stub)), 2)     # a stub and its via unroute alone

    @unittest.skipUnless(HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD")) and shutil.which("klayout"),
                         "needs klayout, Magic and both PDKs")
    def test_reference_devices_move(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import move, stubs
        from klayout_tools.schematic import check, importer
        from klayout_tools.verify import signoff
        work = tempfile.mkdtemp(prefix="kt_adopt_")
        try:
            for pdk, name, d in (("gf180mcuD", "M1", (300, 0)), ("gf180mcuD", "M5", (300, 0)),
                                 ("sky130A", "XM1", (300, 0)), ("sky130A", "XM5", (0, -300))):
                ly, top, sc = _load(pdk)
                T = pdk_rules.get(pdk)
                at = importer.instances_by_name(top)[name].dbbox().center()
                main, companions, _ = move.group_at(top, sc, at)
                inst = importer.instances_by_name(top)[main]
                box = inst.dbbox()
                for c in companions:
                    box += c.dbbox()
                plan = move.plan_move(ly, top, sc, T, main, db.Vector(*d), companions=companions)
                plan.insert(ly, top, T, inst)
                stubs.remove(ly, top, sc, T, window=(box + box.moved(db.DVector(d[0] * ly.dbu, d[1] * ly.dbu)))
                             .enlarged(3.0, 3.0))
                self.assertTrue(check.check(ly, top, sc, T).clean, (pdk, name))
                gds = os.path.join(work, "%s_%s.gds" % (pdk, name))
                ly.write(gds)
                w = os.path.join(work, "%s_%s" % (pdk, name))
                os.makedirs(w)
                spice = os.path.join(REPO, "designs", "ota5t", pdk, "ota5t.spice")
                self.assertEqual(signoff.klayout_drc(gds, "ota5t", w, pdk), {}, (pdk, name))
                self.assertEqual(signoff.magic_drc(gds, "ota5t", w, pdk), {}, (pdk, name))
                matched, info = signoff.klayout_lvs(gds, "ota5t", spice, w, pdk)
                self.assertTrue(matched, (pdk, name, info["circuits"]))
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
