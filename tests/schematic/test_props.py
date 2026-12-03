"""Phase 0.5/0.6: which instance-property schemes survive a save and reload?

* JKU NetlistImport stamps each placed instance with string-keyed properties
  (KLayoutPluginUtils' ``INSTANCE_INFO__*``). GDS keeps only integer keys, so
  a GDS save drops the whole link; OASIS keeps it.
* mwolodzk's instance-freeze plugin uses integer keys 4242001/4242002. GDS
  keeps keys 0..65535 only (PROPATTR is 16 bit), so the freeze is lost; OASIS
  keeps keys up to 32767 as integers and reads larger ones back as strings,
  so the plugin's integer lookup misses the freeze after an OASIS reload too.
* sdl's link (integer key 1, plus the .kt.json sidecar) survives both.

    python3 -m unittest tests.schematic.test_props
"""

import json
import os
import sys
import tempfile
import unittest

import klayout.db as db

import sys as _sys
_sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

# KLayoutPluginUtils 0.28 (layout_connectivity_info.py); checked against the real module when it is installed
KEYS = ["INSTANCE_INFO__VERSION", "INSTANCE_INFO__LIB_NAME", "INSTANCE_INFO__CELL_NAME",
        "INSTANCE_INFO__INSTANCE_NAME", "INSTANCE_INFO__HIERARCHY_PATH",
        "INSTANCE_INFO__ORIGINAL_INSTANCE_PARAMS", "INSTANCE_INFO__LOCAL_NET_MAP", "INSTANCE_INFO__GLOBAL_NET_MAP"]
UTILS = os.path.expanduser("~/.klayout/salt/KLayoutPluginUtils/python")


FREEZE = [4242001, 4242002]          # instance_freeze_core.py, klayout-instance-freeze-plugin 0.1.2


def round_trip(fmt, props):
    """Write one instance carrying ``props``, read it back; the keys found again (looked up as written)."""
    ly = db.Layout()
    top, dev = ly.create_cell("TOP"), ly.create_cell("DEV")
    dev.shapes(ly.layer(1, 0)).insert(db.Box(0, 0, 100, 100))
    inst = top.insert(db.CellInstArray(dev.cell_index(), db.Trans()))
    for k, v in props.items():
        inst.set_property(k, v)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "rt." + fmt)
        ly.write(path)
        back = db.Layout()
        back.read(path)
    inst = next(back.cell("TOP").each_inst())
    return [k for k in props if inst.property(k) == props[k]]


class TestJkuProperties(unittest.TestCase):
    def round_trip(self, fmt):
        return round_trip(fmt, {k: json.dumps({"pin": "net"}) if "MAP" in k else "x" for k in KEYS})

    @unittest.skipUnless(os.path.isdir(UTILS), "KLayoutPluginUtils not installed")
    def test_keys_match_the_plugin(self):
        sys.path.insert(0, UTILS)
        try:
            from klayout_plugin_utils import layout_connectivity_info as lci
        finally:
            sys.path.remove(UTILS)
        real = sorted(getattr(lci, n) for n in dir(lci) if n.startswith("PROPERTY_KEY__INSTANCE_INFO__"))
        self.assertEqual(real, sorted(KEYS))

    def test_gds_drops_the_link(self):
        self.assertEqual(self.round_trip("gds"), [])

    def test_oasis_keeps_the_link(self):
        self.assertEqual(self.round_trip("oas"), KEYS)


class TestOtherSchemes(unittest.TestCase):
    def test_freeze_lost_in_both(self):
        props = {k: "iic_freeze" for k in FREEZE}
        self.assertEqual(round_trip("gds", props), [])
        self.assertEqual(round_trip("oas", props), [])

    def test_integer_key_limits(self):
        self.assertEqual(round_trip("gds", {65535: "v", 65536: "v"}), [65535])
        self.assertEqual(round_trip("oas", {32767: "v", 32768: "v"}), [32767])

    def test_sdl_key_survives_both(self):
        from klayout_tools.core import props
        from klayout_tools.schematic import importer
        link = {props.SDL_INSTANCE: importer.PREFIX + "XM1"}
        self.assertEqual(round_trip("gds", link), [props.SDL_INSTANCE])
        self.assertEqual(round_trip("oas", link), [props.SDL_INSTANCE])


if __name__ == "__main__":
    unittest.main()
