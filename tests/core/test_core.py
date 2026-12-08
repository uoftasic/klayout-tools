"""klayout_tools.core: PDK lookup, overlay and property-key registries, actions, sidecar I/O (roadmap PLT-1).

    python3 -m unittest discover -s tests/core -t .
"""

import os
import re
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(REPO, "python")
if PY not in sys.path:
    sys.path.insert(0, PY)

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.core import actions, overlays, pdk, props, sidecar  # noqa: E402


def _sources():
    """(path relative to python/, text) of every module outside core."""
    for folder, _, files in os.walk(PY):
        if "__pycache__" in folder or os.path.join("klayout_tools", "core") in folder:
            continue
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                with open(path) as f:
                    yield os.path.relpath(path, PY), f.read()


class TestPdk(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("PDK", None)

    def test_names_match_the_rule_tables(self):
        self.assertEqual(pdk.NAMES, pdk_rules.NAMES)

    def test_technology_names(self):
        self.assertEqual(pdk.current("sky130A"), "sky130A")
        self.assertEqual(pdk.current("sky130"), "sky130A")
        self.assertEqual(pdk.current("gf180mcu"), "gf180mcuD")       # KLayout's gf180 technology name
        self.assertIsNone(pdk.current("sg13g2"))
        self.assertIsNone(pdk.current(None))

    def test_falls_back_to_the_environment(self):
        os.environ["PDK"] = "gf180mcuD"
        self.assertEqual(pdk.current(""), "gf180mcuD")
        self.assertEqual(pdk.current("sg13g2"), "gf180mcuD")
        self.assertEqual(pdk.current("sky130"), "sky130A")           # the layout's technology wins
        self.assertIsNone(pdk.name(""))                              # name() never reads $PDK
        os.environ["PDK"] = "ihp-sg13g2"
        self.assertIsNone(pdk.current())

    def test_views_cellviews_and_layouts(self):
        class CellView:
            technology = "gf180mcu"

        class View:
            def active_cellview(self):
                return CellView()

        class Layout:
            def technology_name(self):
                return "sky130A"

        self.assertEqual(pdk.current(CellView()), "gf180mcuD")
        self.assertEqual(pdk.current(View()), "gf180mcuD")
        self.assertEqual(pdk.current(Layout()), "sky130A")

    def test_no_other_module_maps_technology_names(self):
        for path, text in _sources():
            self.assertNotIn("TECH_ALIASES", text, path)

    def test_live_verify_keeps_its_fallback(self):
        from klayout_tools.verify import pdk as lv_pdk
        self.assertEqual(lv_pdk.current("gf180mcu"), "gf180mcuD")
        self.assertEqual(lv_pdk.current("sg13g2"), "sg13g2")         # unknown: passed on, no tier-0 table
        self.assertEqual(lv_pdk.current(), "sky130A")


class TestOverlays(unittest.TestCase):
    def test_registry(self):
        self.assertEqual(overlays.PCELL_ERROR, (255, 0))
        self.assertEqual(overlays.ROOM, (255, 20))
        self.assertEqual(overlays.RTL_PIN_PLAN, (255, 21))
        self.assertTrue(all(o.layer == 255 for o in overlays.REGISTRY))
        self.assertEqual(len({(o.layer, o.datatype) for o in overlays.REGISTRY}), len(overlays.REGISTRY))
        self.assertTrue(overlays.is_overlay(255, 20))
        self.assertFalse(overlays.is_overlay(68, 20))
        self.assertEqual(overlays.find(255, 21).key, "rtl_pin_plan")

    def test_pcell_errors(self):
        import klayout.db as db
        ly = db.Layout()
        top, mid, bad = ly.create_cell("TOP"), ly.create_cell("MID"), ly.create_cell("BAD")
        li = ly.layer(*overlays.PCELL_ERROR)
        bad.shapes(li).insert(db.Box(0, 0, 1000, 1000))                 # the box is not reported, the text is
        bad.shapes(li).insert(db.Text("CC_ERROR: no PCell x", db.Trans()))
        mid.insert(db.CellInstArray(bad.cell_index(), db.Trans()))
        top.insert(db.CellInstArray(mid.cell_index(), db.Trans()))
        top.insert(db.CellInstArray(bad.cell_index(), db.Trans(5000, 0)))
        self.assertEqual(sorted(overlays.pcell_errors(ly, top)),
                         [("BAD", "BAD", "CC_ERROR: no PCell x"), ("MID/BAD", "BAD", "CC_ERROR: no PCell x")])
        self.assertEqual(overlays.pcell_errors(ly, mid), [("BAD", "BAD", "CC_ERROR: no PCell x")])
        clean = db.Layout()
        self.assertEqual(overlays.pcell_errors(clean, clean.create_cell("TOP")), [])

    def test_no_other_module_defines_layer_255(self):
        for path, text in _sources():
            self.assertIsNone(re.search(r"\(\s*255\s*,\s*\d+\s*\)", text), path)


class TestProps(unittest.TestCase):
    def test_keys_are_unique(self):
        self.assertEqual(props.clashes(), [])
        for pair in props.SHARED:
            self.assertTrue(pair <= set(props.BY_NAME), pair)

    def test_keys_fit_gds_and_oasis(self):
        # GDS keeps integer keys up to 65535, OASIS up to 32767 (tests/schematic/test_props.py)
        self.assertTrue(all(0 < k.key <= 32767 for k in props.REGISTRY))

    def test_no_other_module_uses_a_literal_key(self):
        for path, text in _sources():
            self.assertIsNone(re.search(r"\bproperty\(\s*\d", text), path)
            self.assertIsNone(re.search(r"^[A-Z_]*PROP[A-Z_]*\s*=\s*\d", text, re.M), path)


class FakeAction:
    def __init__(self):
        self.triggered = 0

    def trigger(self):
        self.triggered += 1


class TestActions(unittest.TestCase):
    def setUp(self):
        actions.clear()
        self.addCleanup(actions.clear)

    def test_register_get_trigger(self):
        a = FakeAction()
        self.assertIs(actions.register("route.all", a), a)
        self.assertIs(actions.get("route.all"), a)
        actions.trigger("route.all")
        self.assertEqual(a.triggered, 1)
        self.assertEqual(actions.ids(), ["route.all"])
        self.assertIsNone(actions.get("route.none"))
        with self.assertRaises(KeyError):
            actions.trigger("route.none")

    def test_register_again_replaces(self):
        actions.register("verify.drc_live", FakeAction())
        b = actions.register("verify.drc_live", FakeAction())
        self.assertIs(actions.get("verify.drc_live"), b)

    def test_ids_have_an_area(self):
        for bad in ("", "route_all"):
            with self.assertRaises(ValueError):
                actions.register(bad, FakeAction())

    def test_no_module_reaches_a_menu_item_by_path(self):
        # menu paths are for inserting items; everything else goes through core.actions. The one exception: the
        # toolbar buttons KLayout makes for our tool modes have no action of ours (workbench.menu hides them).
        for path, text in _sources():
            self.assertIsNone(re.search(r'menu\(\)\.action\((?!"@toolbar\.)|\bmenu\.action\((?!"@toolbar\.)', text),
                              path)


class TestSidecar(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(sidecar.path("/d/ota.gds"), "/d/ota.gds.kt.json")
        self.assertEqual(sidecar.work_dir("/d/ota.gds"), "/d/ota.gds.kt")
        self.assertIsNone(sidecar.work_dir(None))
        self.assertIsNone(sidecar.work_dir(""))

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "a.gds.kt.json")
            sidecar.write(path, {"b": 1, "a": [1, 2]})
            self.assertEqual(sidecar.read(path), {"a": [1, 2], "b": 1})
            with open(path) as f:
                text = f.read()
            self.assertTrue(text.endswith("}\n"))
            self.assertLess(text.index('"a"'), text.index('"b"'))      # sorted keys: stable diffs

    def test_the_committed_sidecars_are_in_this_format(self):
        # write(read(x)) leaves every committed link file unchanged
        found = 0
        for folder, _, files in os.walk(os.path.join(REPO, "designs")):
            for name in files:
                if name.endswith(sidecar.SUFFIX):
                    found += 1
                    path = os.path.join(folder, name)
                    with open(path) as f:
                        before = f.read()
                    with tempfile.TemporaryDirectory() as work:
                        copy = os.path.join(work, name)
                        sidecar.write(copy, sidecar.read(path))
                        with open(copy) as f:
                            self.assertEqual(f.read(), before, path)
        self.assertGreater(found, 0)


class TestDirty(unittest.TestCase):
    def test_lives_in_core_and_verify_reexports_it(self):
        # schematic (abstracts, the ui's fingerprint) may not import verify, so dirty lives in core
        try:
            from klayout_tools.core import dirty
            from klayout_tools.verify import dirty as old
        except ImportError as e:            # no klayout.db
            self.skipTest(str(e))
        for name in ("FULL_HASH_TOP", "FULL_HASH_CHILD", "cell_print", "fingerprint", "snapshot", "changed",
                     "affected"):
            self.assertIs(getattr(old, name), getattr(dirty, name), name)
        import klayout.db as db
        ly = db.Layout()
        top = ly.create_cell("TOP")
        before = dirty.fingerprint(ly, top)
        top.shapes(ly.layer(1, 0)).insert(db.Box(0, 0, 10, 10))
        self.assertNotEqual(dirty.fingerprint(ly, top), before)


if __name__ == "__main__":
    unittest.main()
