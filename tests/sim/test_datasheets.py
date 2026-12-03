"""CACE datasheets follow the PDK's PVT table (roadmap SIM-2 and SIM-7)."""

import os
import tempfile
import unittest

from tests.power._util import REPO

from klayout_tools.sim import datasheet


class TestDatasheets(unittest.TestCase):
    def test_every_datasheet_follows_the_pvt_table(self):
        found = datasheet.sheets()
        self.assertTrue(found, "no datasheets under designs/")
        for path in found:
            with self.subTest(os.path.relpath(path, REPO)):
                self.assertEqual(datasheet.problems(path), [])

    def test_reference_designs_have_datasheets(self):
        names = {os.path.basename(p)[:-5] for p in datasheet.sheets()}
        for design in ("ota5t", "ldo", "buck", "ota_miller", "bandgap", "mixed_top"):
            self.assertIn(design, names)

    def test_differences_are_named(self):
        text = """
PDK: sky130A
pins:
  VDD: {type: power, Vmin: 1.7, Vmax: 1.9}
parameters:
  p:
    conditions:
      corner: {enumerate: [ss, zz]}
      vdd: {minimum: 1.7, typical: 1.8, maximum: 1.98}
      temperature: {minimum: -40, typical: 27, maximum: 130}
"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.yaml")
            with open(path, "w") as f:
                f.write(text)
            got = "\n".join(datasheet.problems(path))
        for part in ("pin VDD", "corner 'zz'", "vdd minimum is 1.7", "temperature maximum is 130"):
            self.assertIn(part, got)


if __name__ == "__main__":
    unittest.main()
