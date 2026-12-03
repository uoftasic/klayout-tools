"""Inspect the GDS written by the layout comparison CLI."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import klayout.db as db

from tools.compare_gds import main


class TestCompareGds(unittest.TestCase):
    def test_xor_on_original_layers(self):
        with TemporaryDirectory() as directory:
            old, new, diff = [Path(directory) / name for name in ("old.gds", "new.gds", "diff.gds")]
            for path, shift in ((old, 0), (new, 5)):
                layout = db.Layout()
                layout.dbu = 0.005
                top = layout.create_cell("TOP")
                child = layout.create_cell("CHILD")
                top.insert(db.CellInstArray(child.cell_index(), db.Trans(shift, 0)))
                for layer in ((68, 20), (255, 30)):
                    child.shapes(layout.layer(*layer)).insert(db.Box(0, 0, 10, 10))
                layout.write(str(path))

            for other, flags, layers in ((new, [], {(68, 20)}),
                                         (new, ["--with-overlays"], {(68, 20), (255, 30)}),
                                         (old, [], set())):
                self.assertEqual(main([str(old), str(other), "--xor-gds", str(diff), *flags]), int(bool(layers)))
                result = db.Layout()
                result.read(str(diff))
                self.assertEqual(result.dbu, 0.005)
                self.assertEqual(result.top_cell().name, "TOP")
                self.assertEqual({(info.layer, info.datatype) for info in result.layer_infos()}, layers)
                expected = db.Region([db.Box(0, 0, 5, 10), db.Box(10, 0, 15, 10)])
                for layer in layers:
                    actual = db.Region(result.top_cell().shapes(result.layer(*layer)))
                    self.assertTrue((actual ^ expected).is_empty())
