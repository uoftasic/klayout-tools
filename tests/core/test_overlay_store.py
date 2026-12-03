"""core.overlay_store (PLT-5): rooms and pin plans live in an overlay layout beside the design, not in it."""

import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(REPO, "python")
if PY not in sys.path:
    sys.path.insert(0, PY)

import klayout.db as db  # noqa: E402
from klayout_tools.core import overlay_store, overlays, props  # noqa: E402


def design():
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("top")
    anchor = ly.create_cell("blk$rtl")
    top.insert(db.DCellInstArray(anchor.cell_index(), db.DTrans(10.0, 20.0)))
    return ly, top, anchor


class TestOverlayStore(unittest.TestCase):
    def test_per_layout_and_not_in_the_design(self):
        a, top, _ = design()
        b, _, _ = design()
        room = overlay_store.cell(a, "top").shapes(overlay_store.layer(a, overlays.ROOM)).insert(db.DBox(0, 0, 5, 5))
        room.set_property(props.ROOM_OUTLINE, "x1")
        self.assertIsNot(overlay_store.get(a), overlay_store.get(b))
        self.assertIsNone(overlay_store.cell(b, "top", create=False))
        self.assertIsNone(a.find_layer(*overlays.ROOM))
        with tempfile.TemporaryDirectory() as work:
            gds = os.path.join(work, "a.gds")
            a.write(gds)
            back = db.Layout()
            back.read(gds)
            self.assertIsNone(back.find_layer(*overlays.ROOM))
            self.assertIsNone(overlay_store.get(back, create=False))      # a new layout gets its own overlay

    def test_dump_and_load(self):
        a, top, anchor = design()
        li = overlay_store.layer(a, overlays.ROOM)
        shapes = overlay_store.cell(a, "top").shapes(li)
        shapes.insert(db.DBox(0, 0, 5.005, 5)).set_property(props.ROOM_OUTLINE, "x1")
        shapes.insert(db.DText("x1 (blk)", db.DTrans(0.1, 0.1)))
        pin = overlay_store.cell(a, anchor.name).shapes(overlay_store.layer(a, overlays.RTL_PIN_PLAN))
        pin.insert(db.DBox(0, 1, 0.8, 1.3)).set_property(props.RTL_PIN, "met3 clk")
        data = overlay_store.dump(a)
        self.assertEqual(data["top"]["255/20"][0], {"box": [0, 0, 5.005, 5], "props": {"4": "x1"}})
        self.assertEqual(data["blk$rtl"]["255/21"], [{"box": [0, 1, 0.8, 1.3], "props": {"2": "met3 clk"}}])
        b, _, _ = design()
        overlay_store.load(b, data)
        self.assertEqual(overlay_store.dump(b), data)
        overlay_store.load(b, data)                                         # loading again replaces
        self.assertEqual(overlay_store.dump(b), data)

    def test_old_layouts_migrate(self):
        a, top, anchor = design()
        top.shapes(a.layer(*overlays.ROOM)).insert(db.DBox(0, 0, 5, 5))
        top.shapes(a.layer(*overlays.ROOM)).insert(db.DText("x1 (blk)", db.DTrans(0.1, 0.1)))
        anchor.shapes(a.layer(*overlays.RTL_PIN_PLAN)).insert(db.DBox(0, 1, 0.8, 1.3))
        self.assertEqual(sorted(overlay_store.dump(a)), [])                 # nothing until first asked
        overlay_store.get(a)
        self.assertEqual(overlay_store.was_migrated(a), {"rooms": 1, "pins": 1})
        self.assertIsNone(a.find_layer(*overlays.ROOM))
        self.assertIsNone(a.find_layer(*overlays.RTL_PIN_PLAN))
        self.assertEqual(sorted(overlay_store.dump(a)), ["blk$rtl", "top"])

    def test_attach_keeps_content_and_sync_places_blocks(self):
        a, top, anchor = design()
        overlay_store.cell(a, anchor.name).shapes(overlay_store.layer(a, overlays.RTL_PIN_PLAN)).insert(
            db.DBox(0, 1, 0.8, 1.3))
        overlay_store.cell(a, "top")
        view_layout = db.Layout()
        overlay_store.attach(a, view_layout)
        self.assertIs(overlay_store.get(a), view_layout)
        self.assertEqual(sorted(overlay_store.dump(a)), ["blk$rtl"])
        view_layout.cell("top") or view_layout.create_cell("top")
        overlay_store.sync_instances(a, top)
        [inst] = list(view_layout.cell("top").each_inst())
        self.assertEqual(inst.dcplx_trans, db.DCplxTrans(10, 20))
        next(top.each_inst()).dcplx_trans = db.DCplxTrans(30, 20)          # the block moves; its pins follow
        overlay_store.sync_instances(a, top)
        self.assertEqual(next(view_layout.cell("top").each_inst()).dcplx_trans, db.DCplxTrans(30, 20))


if __name__ == "__main__":
    unittest.main()
