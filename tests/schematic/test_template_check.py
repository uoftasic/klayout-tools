"""Check against a cell template (TPO-3, ``verify.template``): a cell that fits, and each way not to, on both PDKs.
The cell is the example template with every pin and pad wired to a diffusion of its own.

    python3 -m unittest tests.schematic.test_template_check
"""

import os
import tempfile
import unittest

import klayout.db as db
from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits, overlays, props
from klayout_tools.schematic import constraints, template
from klayout_tools.verify import receipt
from klayout_tools.verify import template as check
from tests.schematic.test_template import FILES


class Cell:
    """The example template of ``pdk`` drawn, each pin and pad on a device: a diffusion under it, with the cuts and
    metals of the stack between."""

    def __init__(self, pdk):
        self.t, self.table = template.load(FILES[pdk]), pdk_rules.get(pdk)
        self.ly = db.Layout()
        self.top = template.draw(self.ly, self.t)
        self.diff = self.table.gate[0]
        for s in self.t.shapes:
            self.wire(s)

    def draw(self, layer, *box):
        ld = self.table.layer(layer) if isinstance(layer, str) else layer
        return self.top.shapes(self.ly.layer(*ld)).insert(db.DBox(*box))

    def wire(self, s):
        x, y = (s.box[0] + s.box[2]) / 2, (s.box[1] + s.box[3]) / 2
        metals = limits.metals(self.table)
        layers = [self.diff] + [c for a, c, b in self.table.connect if a == self.diff and b == metals[0]]
        for metal, cut, *_ in self.table.stack[:metals.index(s.layer)]:
            layers += [metal, cut]
        for name in layers + [s.layer]:
            self.draw(name, x - 0.1, y - 0.1, x + 0.1, y + 0.1)

    def shape(self, name):
        return next(s for s in self.t.shapes if s.name == name)

    def erase(self, ld, name=None):
        shapes = self.top.shapes(self.ly.layer(*ld))
        for sh in list(shapes.each()):
            if name is None or (sh.is_text() and sh.text.string == name):
                shapes.erase(sh)

    def rules(self, **kw):
        return check.counts(check.check(self.ly, self.top, self.t, **kw))


class TestCheck(unittest.TestCase):
    def cells(self):
        return [Cell(pdk) for pdk in FILES]

    def test_fits(self):
        for c in self.cells():
            self.assertEqual(c.rules(), {})

    def test_overlays_and_the_layouts_own_limits_do_not_count(self):
        for c in self.cells():
            c.draw(overlays.ROOM, -20, -20, 100, 70)
            limits.put(c.ly, {"forbid": ["mine"]})
            self.assertEqual(c.rules(), {})
            self.assertEqual(limits.get(c.ly), {"forbid": ["mine"]})

    def test_name_and_outline(self):
        for c in self.cells():
            c.ly.rename_cell(c.top.cell_index(), "other")
            c.erase(c.table.outline)
            c.draw(c.table.outline, 0, 0, 80, 51)
            self.assertEqual(c.rules(), {"template: the cell is other, not %s" % c.t.name: 1,
                                         "template: the outline is not 80 x 50 um from (0, 0)": 1})
            c.erase(c.table.outline)
            self.assertIn("template: no outline on %d/%d" % c.table.outline, c.rules())

    def test_outside(self):
        for c in self.cells():
            metal = limits.metals(c.table)[1]
            c.draw(metal, 79, 20, 81, 21)
            sub = c.ly.create_cell("sub")
            sub.shapes(c.ly.layer(*c.table.layer(metal))).insert(db.DBox(0, 0, 1, 1))
            sub.shapes(c.ly.layer(*c.table.outline)).insert(db.DBox(0, 0, 1, 1))      # as Magic's devices have
            sub.shapes(c.ly.layer(*overlays.UNIT_LABEL)).insert(db.DBox(-50, 0, 1, 1))
            for y in (-2, 10):                       # the second one is inside, but for its overlay
                c.top.insert(db.DCellInstArray(sub.cell_index(), db.DTrans(db.DVector(20, y))))
            found = check.check(c.ly, c.top, c.t)
            self.assertEqual(sorted((r, str(s if isinstance(s, db.DBox) else s.bbox())) for r, s in found),
                             sorted([("template: %s outside the outline" % metal, "(80,20;81,21)"),
                                     ("template: sub outside the outline", "(20,-2;21,-1)")]))

    def test_limits(self):
        for c in self.cells():
            metals = limits.metals(c.table)
            cut = c.table.stack[metals.index(c.t.limits["top_metal"])][1]      # leads above the highest metal
            limits.put(c.ly, {})
            for k in range(3):
                c.draw(cut, 20 + 0.6 * k, 20, 20.3 + 0.6 * k, 20.3)
            self.assertEqual([n for r, n in c.rules().items() if cut in r], [1])     # the row of cuts, once
            sub = c.ly.create_cell("sky130_fd_pr__cap_mim_m3_1__kmp_1")
            sub.shapes(c.ly.layer(*c.table.layer(metals[1]))).insert(db.DBox(0, 0, 1, 1))
            c.top.insert(db.DCellInstArray(sub.cell_index(), db.DTrans(db.DVector(30, 20))))
            self.assertEqual(sum("cap_mim" in r for r in c.rules()), 1)

    def test_pins(self):
        for c in self.cells():
            s = c.shape("EN")
            c.erase(c.table.label[s.layer], "EN")
            want = {"template: EN: no label EN on its %s" % s.layer: 1}
            self.assertEqual(c.rules(), want)
            c.top.shapes(c.ly.layer(*c.table.label[s.layer])).insert(db.DText("EN", 40, 30))      # not on the pin
            self.assertEqual(c.rules(), want)
        c = Cell("sky130A")
        c.erase(c.table.pin["met2"])
        self.assertEqual(c.rules(), {"template: %s: no met2 pin shape over its whole box" % s.name: 1
                                     for s in c.t.pins})

    def test_missing_metal(self):
        for c in self.cells():
            s = c.shape("VOUT")
            shapes = c.top.shapes(c.ly.layer(*c.table.layer(s.layer)))
            for sh in list(shapes.each()):
                if not sh.is_text() and sh.dbbox() == db.DBox(*s.box):
                    shapes.erase(sh)
            c.draw(s.layer, 78.5, 29.5, 80, 30.5)
            self.assertIn("template: VOUT: no %s over its whole box" % s.layer, c.rules())

    def test_connections(self):
        for c in self.cells():
            c.erase(c.table.layer(c.diff))
            self.assertEqual(c.rules(), {"template: %s is not connected to a device" % s.name: 1 for s in c.t.shapes})
            c.shape("VINP").role = "unused"
            self.assertEqual(len(c.rules()), len(c.t.shapes) - 1)
        for c in self.cells():
            c.draw(c.shape("VINP").layer, 0, 24.5, 1, 35.5)
            self.assertEqual(c.rules(), {"template: VINN is connected to VINP": 1})

    def test_power_pads(self):
        for c in self.cells():
            layer = c.shape("VDD").layer
            extra = template.Shape("VDD", layer, (5.0, 40.0, 75.0, 42.0), "supply")
            c.t.power.append(extra)
            c.draw(layer, *extra.box)
            label = c.table.label[layer]
            if c.table.pin[layer] != label:
                c.draw(c.table.pin[layer], *extra.box)
            c.top.shapes(c.ly.layer(*label)).insert(db.DText("VDD", 40, 41))
            c.wire(extra)
            self.assertEqual(c.rules(), {"template: VDD: its power pads are not connected to each other": 1})
            c.draw(layer, 5, 40, 6, 48)
            self.assertEqual(c.rules(), {})
            c.t.limits = {}
            above = limits.metals(c.table)[limits.metals(c.table).index(layer) + 1]
            c.draw(above, 30, 1, 32, 10)
            found = check.check(c.ly, c.top, c.t)
            self.assertEqual([(r, str(b)) for r, b in found],
                             [("template: VSS: %s over the power pad" % above, "(30,2;32,5)")])

    def test_matched_arrays(self):
        c = Cell("sky130A")
        c.t.matched_arrays = True
        self.assertEqual(c.rules(), {"template: matched_arrays needs a linked schematic with a constraint file": 1})
        with tempfile.TemporaryDirectory() as work:
            sch = os.path.join(work, "c.sch")
            constraints.save(constraints.Constraints(match=[{"devices": ["XM1", "XM2"]}]), constraints.path_for(sch))
            sidecar = {"source": {"path": sch}, "instances": {"XM1": {"kind": "mos"}, "XM2": {"kind": "mos"}}}
            rule = "template: XM1, XM2 matched but not in one CC_ARRAY"
            self.assertEqual(c.rules(sidecar=sidecar), {rule: 1})
            sidecar["instances"]["XM1+XM2"] = {"kind": "array", "devices": {"A": "XM1", "B": "XM2"}}
            self.assertEqual(c.rules(sidecar=sidecar), {rule: 1})        # split again: in the link, not placed
            sub = c.ly.create_cell("CC_ARRAY")
            inst = c.top.insert(db.DCellInstArray(sub.cell_index(), db.DTrans(db.DVector(30, 20))))
            inst.set_property(props.SDL_INSTANCE, "sdl:XM1+XM2")
            self.assertEqual(c.rules(sidecar=sidecar), {})


class TestFiles(unittest.TestCase):
    def test_command_line_and_receipt(self):
        with tempfile.TemporaryDirectory() as work:
            gds, rdb = os.path.join(work, "c.gds"), os.path.join(work, "c.lyrdb")
            c = Cell("sky130A")
            c.ly.write(gds)
            path = FILES["sky130A"]
            self.assertEqual(check.main([path, gds, "--rdb", rdb]), 0)
            c.draw("met1", 79, 20, 81, 21)
            c.ly.write(gds)
            self.assertEqual(check.main([path, gds, "--rdb", rdb]), 1)
            import klayout.rdb as krdb
            report = krdb.ReportDatabase()
            report.load(rdb)
            self.assertEqual([i.name() for i in report.each_category()], ["met1 outside the outline"])
            self.assertEqual(report.num_items(), 1)
            self.assertEqual(check.main([os.path.join(work, "none.yaml"), gds]), 2)

            drc = {e: {"violations": 0, "rules": {}} for e in receipt.DRC_ENGINES}
            lvs = {e: {"matched": True} for e in receipt.LVS_ENGINES}
            fits = receipt.drc_result(check.counts(check.check_file(path, gds)[2]))
            r = receipt.build("c", "sky130A", c.t.name, gds, gds, drc, lvs, template=path, template_result=fits)
            self.assertFalse(r["passed"])
            self.assertIn("template 1 (template: met1 outside the outline x1)", receipt.summary(r))
            self.assertIn("template", r["inputs"])
            r["template"] = receipt.drc_result({})
            self.assertTrue(receipt.passed(r))
            self.assertIn("template clean", receipt.summary(r))
            self.assertNotIn("template", receipt.build("c", "sky130A", c.t.name, gds, gds, drc, lvs))


if __name__ == "__main__":
    unittest.main()
