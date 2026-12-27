"""Antennas of every gate (schematic.antennas) and the jumps that repair them (route.jumps, RTE-14), on hand-drawn
gates joined by wires of the router's.

    python3 -m unittest tests.route.test_jumps
"""

import unittest

from tests.power._util import needs_klayout

PDKS = ("sky130A", "gf180mcuD")


def gate(layout, top, table, metal, x, y=0.0, diode=0.0):
    """A transistor whose gate reaches a pad on ``metal`` at (x, y + 1.2) um, through a via stack. ``diode``: the side
    of an n+ diffusion on the same net, 3 um to its left. Returns the pad's centre."""
    import klayout.db as db
    diff, poly = table.gate
    contact = next(cut for a, cut, _ in table.connect if a == poly)

    def box(name, x0, y0, x1, y1):
        top.shapes(layout.layer(*table.layer(name))).insert(db.DBox(x + x0, y + y0, x + x1, y + y1))

    def cut(name, cx, cy):
        s = table.width_space(name)[0] / 2
        box(name, cx - s, cy - s, cx + s, cy + s)
    metals = [m for m, _, _, _ in table.stack]
    below = metals.index(metal)
    box(diff, -0.6, 0, 0.6, 0.6)
    box(poly, -0.15, -0.3, 0.15, 1.2)
    box(poly, -0.3, 0.9, 0.3, 1.5)
    for cx, size in [(0, 0.6)] + ([(-3, max(diode, 0.8))] if diode else []):
        cut(contact, cx, 1.2)
        for m in metals[:below + 1]:
            box(m, cx - size / 2, 1.2 - size / 2, cx + size / 2, 1.2 + size / 2)
        for _, via, _, _ in table.stack[:below]:
            cut(via, cx, 1.2)
    if diode:
        box(diff, -3 - diode / 2, 1.2 - diode / 2, -3 + diode / 2, 1.2 + diode / 2)
        box(metals[0], -3, 0.9, 0, 1.5)
    return db.DPoint(x, y + 1.2)


def wire(layout, top, table, metal, a, b, width=None):
    """The router's wire on ``metal`` from ``a`` to ``b``, with its centreline recorded."""
    from klayout_tools import route
    from klayout_tools.schematic.terminals import Terminal
    import klayout.db as db
    ends = [Terminal(name, "A", metal, p, db.DBox(p, p).enlarged(0.1, 0.1)) for name, p in (("X1", a), ("X2", b))]
    r = route.Router(layout, top, table, layers=[metal], width=width).route(*ends, "A", insert=True)
    return r


def pad(layout, top, table, metal, x, y):
    """A pad with no gate, for a wire to end on."""
    import klayout.db as db
    top.shapes(layout.layer(*table.layer(metal))).insert(db.DBox(x - 0.3, y - 0.3, x + 0.3, y + 0.3))
    return db.DPoint(x, y)


def setup(pdk):
    import klayout.db as db
    from klayout_tools import pdk as P
    layout = db.Layout()
    layout.dbu = 0.001
    return layout, layout.create_cell("top"), P.get(pdk)


@needs_klayout
class TestAntennas(unittest.TestCase):
    def test_every_gate_is_measured(self):
        """Two gates that only the second metal joins: the long first-metal wire on the second one is found."""
        import klayout.db as db
        from klayout_tools.schematic import antennas
        for pdk in PDKS:
            with self.subTest(pdk=pdk):
                layout, top, table = setup(pdk)
                metals = [m for m, _, _, _ in table.stack]
                low = "met1" if "met1" in metals else metals[0]
                over = metals[metals.index(low) + 1]
                near, far = gate(layout, top, table, over, 0), gate(layout, top, table, over, 0, y=5)
                top.shapes(layout.layer(*table.layer(over))).insert(db.DBox(near, far).enlarged(0.3, 0.3))
                self.assertEqual(antennas.violations(layout, top, table), [])
                top.shapes(layout.layer(*table.layer(low))).insert(db.DBox(0, 5.9, 300, 6.5))
                (a,) = antennas.violations(layout, top, table)
                self.assertEqual((a.layer, a.limit, len(a.gates)), (low, 400, 1))
                self.assertAlmostEqual(a.gates[0].center().y, 5.3)
                thick = table.antenna[low][1]
                self.assertAlmostEqual(a.ratio, 2 * (300.3 + 0.6) * thick / (0.3 * 0.6), delta=0.01)

    def test_a_diffusion_raises_the_limit(self):
        import klayout.db as db
        from klayout_tools.schematic import antennas
        layout, top, table = setup("sky130A")
        gate(layout, top, table, "met1", 0, diode=1.0)
        li = layout.layer(*table.layer("met1"))
        top.shapes(li).insert(db.DBox(0, 0.9, 600, 1.5))            # ratio about 2400: over 400, under 400 + 2200 + 400
        self.assertEqual(antennas.violations(layout, top, table), [])
        top.shapes(li).insert(db.DBox(599, 0.9, 1200, 1.5))
        (a,) = antennas.violations(layout, top, table)
        self.assertAlmostEqual(a.limit, 400 + 2200 + 400 * 1.0)
        # gf180mcuD, as its KLayout deck (ANT.16_i) has it: the diode counts twice its area as gate, the limit stays
        layout, top, table = setup("gf180mcuD")
        gate(layout, top, table, "metal1", 0, diode=1.0)
        li = layout.layer(*table.layer("metal1"))
        top.shapes(li).insert(db.DBox(0, 0.9, 300, 1.5))             # ratio about 150
        self.assertEqual(antennas.violations(layout, top, table), [])
        top.shapes(li).insert(db.DBox(299, 0.9, 1200, 1.5))
        (a,) = antennas.violations(layout, top, table)
        side = (2 * 1200.6 + 2 * 0.6) * 0.55                         # the wire and the pads it joins, about
        self.assertEqual((a.layer, a.limit), ("metal1", 400))
        self.assertAlmostEqual(a.ratio, side / (0.18 + 2 * 1.0), delta=0.02 * a.ratio)

    def test_too_many_cuts(self):
        import klayout.db as db
        from klayout_tools.schematic import antennas
        layout, top, table = setup("sky130A")
        gate(layout, top, table, "met2", 0)
        for name, r in (("met1", 6), ("met2", 6)):
            top.shapes(layout.layer(*table.layer(name))).insert(db.DBox(0, 0.9, r, 6.9))
        s = table.width_space("via")[0]
        for i in range(25):
            top.shapes(layout.layer(*table.layer("via"))).insert(db.DBox(0.5 + 0.2 * i, 2, 0.5 + 0.2 * i + s, 3 + s))
        (a,) = antennas.violations(layout, top, table)
        self.assertEqual((a.layer, a.limit), ("via", 3))


@needs_klayout
class TestJumps(unittest.TestCase):
    def nets(self, layout, top, table, points, metal):
        from klayout_tools import route
        r = route.Router(layout, top, table)
        return {r.l2n.probe_net(r.regions[metal], p).cluster_id for p in points}

    def test_gates_at_both_ends(self):
        """One jump at each gate, still one net, no metal of the first wire's left loose."""
        from klayout_tools.route import jumps
        from klayout_tools.schematic import antennas
        for pdk in PDKS:
            for k in (0, 1, 2):
                layout, top, table = setup(pdk)
                metals = [m for m, _, _, _ in table.stack]
                metal = metals[metals.index("met1") + k] if "met1" in metals else metals[k]
                with self.subTest(pdk=pdk, metal=metal):
                    pads = [gate(layout, top, table, metal, x) for x in (0, 300)]
                    self.assertEqual(wire(layout, top, table, metal, *pads).violations, [])
                    (a,) = antennas.violations(layout, top, table)
                    self.assertEqual((a.layer, len(a.gates)), (metal, 2))
                    done, failed = jumps.repair(layout, top, table)
                    self.assertEqual(failed, [])
                    self.assertEqual([(p.metal, p.over, p.freed) for p in done],
                                     [(metal, metals[metals.index(metal) + 1], 1)] * 2)
                    for x, p in zip((0, 300), sorted(done, key=lambda p: p.at.x)):
                        self.assertLess(abs(p.at.x - x), 3)
                    self.assertEqual(antennas.violations(layout, top, table), [])
                    self.assertEqual(len(self.nets(layout, top, table, pads, metal)), 1)
                    self.assertEqual(jumps.repair(layout, top, table), ([], []))

    def test_a_label_where_the_jump_goes(self):
        """A port's label on the part that goes up to the next metal moves to the metal that stays."""
        import klayout.db as db
        from klayout_tools.route import jumps
        from klayout_tools.schematic import check
        for pdk in PDKS:
            with self.subTest(pdk=pdk):
                at = None
                for _ in range(2):                          # once to see where the jump goes, once with the label there
                    layout, top, table = setup(pdk)
                    metal = [m for m, _, _, _ in table.stack if m in ("met1", "metal1")][0]
                    a = gate(layout, top, table, metal, 0)
                    wire(layout, top, table, metal, a, pad(layout, top, table, metal, 300, a.y))
                    if at is not None:
                        top.shapes(layout.layer(*table.label[metal])).insert(db.DText("G", at.x, at.y))
                    (done,), failed = jumps.repair(layout, top, table)
                    self.assertEqual(failed, [])
                    at = done.at
                port, = check.port_terminals(layout, top, ["G"], table)
                self.assertGreater(port.at.distance(at), 0.1)
                self.assertEqual(len(self.nets(layout, top, table, [port.at, a], metal)), 1)

    def test_a_wide_wire(self):
        from klayout_tools.route import jumps
        from klayout_tools.route.branches import widths
        layout, top, table = setup("sky130A")
        pads = [gate(layout, top, table, "met1", x) for x in (0, 300)]
        wire(layout, top, table, "met1", *pads, width=0.6)
        done, failed = jumps.repair(layout, top, table)
        self.assertEqual((len(done), failed), (2, []))
        self.assertEqual(set(widths(layout, top).values()), {0.6})

    def test_a_wire_without_a_record(self):
        """As the reference designs' wires, made editable from their shapes: the centreline is read from them."""
        from klayout_tools.core import props
        from klayout_tools.route import jumps
        for width in (None, 0.6):
            with self.subTest(width=width):
                layout, top, table = setup("sky130A")
                pads = [gate(layout, top, table, "met1", x) for x in (0, 300)]
                wire(layout, top, table, "met1", *pads, width=width)
                gone = 0
                for shape in top.shapes(layout.layer(*table.layer("met1"))).each():
                    if shape.property(props.ROUTE_PATH) is not None:
                        shape.set_property(props.ROUTE_PATH, None)
                        gone += 1
                self.assertEqual(gone, 1)
                done, failed = jumps.repair(layout, top, table)
                self.assertEqual((len(done), failed), (2, []))

    def test_only_the_wires_asked_for(self):
        import klayout.db as db
        from klayout_tools.route import jumps
        from klayout_tools.schematic import antennas
        layout, top, table = setup("sky130A")
        for y in (0, 10):
            a = gate(layout, top, table, "met1", 0, y=y)
            wire(layout, top, table, "met1", a, pad(layout, top, table, "met1", 300, a.y))
        self.assertEqual(len(antennas.violations(layout, top, table)), 2)
        done, failed = jumps.repair(layout, top, table, within={"met1": db.Region(db.Box(100000, 0, 110000, 5000))})
        self.assertEqual((len(done), failed), (1, []))
        (left,) = antennas.violations(layout, top, table)
        self.assertGreater(left.gates[0].bottom, 9)

    def test_what_a_jump_cannot_do(self):
        """The reasons: metal not drawn by the router, the layout's highest metal, no room. The layout stays as it
        was."""
        import klayout.db as db
        from klayout_tools.core import limits
        from klayout_tools.route import jumps

        def content(layout, top):
            return {(li, str(s)) for li in layout.layer_indexes() for s in top.shapes(li).each()}
        layout, top, table = setup("sky130A")
        a = gate(layout, top, table, "met1", 0)
        top.shapes(layout.layer(*table.layer("met1"))).insert(db.DBox(0, 0.9, 300, 1.5))
        done, ((_, why),) = jumps.repair(layout, top, table)
        self.assertEqual(done, [])
        self.assertIn("no wire the router drew on met1", why)

        layout, top, table = setup("sky130A")
        a = gate(layout, top, table, "met1", 0)
        wire(layout, top, table, "met1", a, pad(layout, top, table, "met1", 300, a.y))
        limits.set(layout, table, "met1")
        done, ((_, why),) = jumps.repair(layout, top, table)
        self.assertIn("above this layout's highest metal", why)
        limits.set(layout, table)
        top.shapes(layout.layer(*table.layer("met2"))).insert(db.DBox(-1, -5, 301, 5))           # another net's plate
        before = content(layout, top)
        done, ((_, why),) = jumps.repair(layout, top, table)
        self.assertEqual(done, [])
        self.assertIn("no room for a jump to met2", why)
        self.assertEqual(content(layout, top), before)


if __name__ == "__main__":
    unittest.main()
