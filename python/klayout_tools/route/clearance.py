"""The spacing round a shape while it is drawn or moved with KLayout's own tools (roadmap RTE-21).

``Clearance`` holds one layer of what is on the screen without the shapes that move. For a shape on that layer it tells
where its edge may not go (``shade``) and what it is too close to (``gaps``), from the same walls as the router and the
Route tool (``halo``): the layer's spacing, the wide-metal one, and MIM capacitors. What the shape touches it joins, so
that is no wall. Each layer is taken by itself; diffusion and taps count as one where the PDK has a rule for both.

``native_ui`` feeds it from KLayout's editor hooks and draws the result.
"""

from collections import Counter

import klayout.db as db

from . import halo, slant
from .maze import layer_rules, mim_rules

SHAPES = 20000          # a layer with more shapes than this on the screen is left alone
TOGETHER = ("diff", "tap")


def spaced(table):
    """The layers of ``table`` that have a spacing rule."""
    return [name for name in table.layers if table.width_space(name)[1]]


def device_layers(table):
    """Those to look at when whole devices move: wells, active, poly and metals."""
    return [name for name in spaced(table) if name == "nwell" or name in table.conductors]


def solid(region):
    """``region`` merged; a shape that has no area yet (the first click of a box) is one dbu around its point."""
    merged = region.merged()
    if not merged.is_empty() and not merged.area():
        return db.Region(region.bbox().enlarged(1, 1))
    return merged


class Clearance:
    def __init__(self, layout, cell, table, name, window, leave=None):
        """``window``: what is on the screen, a dbu Box; ``leave``: {layer: Region} with the shapes that move, where
        they are in the layout."""
        self.dbu, self.window = layout.dbu, window
        self.layer = layer_rules(table, name, layout.dbu)
        names = [n for n in TOGETHER if n in table.layers] if name in TOGETHER else [name]
        self.reach = max(self.layer.s, self.layer.s_wide)
        # a capacitor that moves (its device does) is no wall where it was
        self.mims = [(mim, self._read(layout, cell, table, mim.cap, mim.space) - (leave or {}).get(mim.cap, db.Region()))
                     for mim in mim_rules(table, layout.dbu) if mim.metal == name]
        shapes, moving = db.Region(), Counter()
        for n in names:
            shapes += self._read(layout, cell, table, n, self.reach)
            moving.update((leave or {}).get(n, db.Region()).each())
        self.crowded = shapes.count() > SHAPES
        if self.crowded:
            shapes = db.Region()
        elif moving:
            stay = db.Region()
            for poly in shapes.each():
                if moving[poly] > 0:
                    moving[poly] -= 1
                else:
                    stay.insert(poly)
            shapes = stay
        self.staying = shapes.merged()
        self._shaded = None, None               # what ``shade`` told last

    def _read(self, layout, cell, table, name, reach):
        li = layout.find_layer(*table.layer(name))
        return db.Region() if li is None else db.Region(
            cell.begin_shapes_rec_touching(li, self.window.enlarged(reach, reach)))

    def _wide(self, shape):
        box, thin = shape.bbox(), self.layer.wide // 2 - 1
        return min(box.width(), box.height()) >= self.layer.wide and not shape.sized(-thin).is_empty()

    def _walls(self, shape, others, touched):
        """The Walls of ``others`` for ``shape``, whose own width counts for the wide-metal spacing too."""
        self.layer.w = self.layer.wide if self._wide(shape) else self.layer.w_min
        out = list(halo.metal_walls(self.layer, others))
        for mim, caps in self.mims:
            out += halo.plate_walls(mim, caps.merged().not_interacting(touched + shape), self.staying)
        return out

    def shade(self, shape):
        """(key, Region): where the metal of ``shape`` (a merged Region) may not go. The key is the same as long as the
        Region is, so that it has to be drawn once only."""
        touched = self.staying.interacting(shape)
        key = tuple(sorted(p.bbox().to_s() for p in touched.each())), self._wide(shape)
        if key != self._shaded[0]:
            walls = self._walls(shape, self.staying.not_interacting(shape), touched)
            self._shaded = key, halo.halo(walls, self.window)
        return self._shaded

    def gaps(self, shape):
        """[halo.Gap]: what ``shape`` is too close to, the worst on each side, the shortest of all first."""
        near = shape.bbox().enlarged(self.reach, self.reach)
        touched = self.staying.interacting(shape)
        others = self.staying.interacting(db.Region(near)).not_interacting(shape)
        worst = {}
        walls = self._walls(shape, others, touched)
        for piece in slant.pieces(shape):
            box = piece.bbox()
            for wall in walls:
                if not wall.box.enlarged(wall.space, wall.space).touches(box):
                    continue
                if piece.is_box():
                    distance, a, b = wall.apart(box)
                else:
                    distance, p, q = slant.apart(piece, wall.shape or db.Polygon(wall.box), wall.square)
                    a, b = (p.x, p.y), (q.x, q.y)
                short = wall.space - distance
                side = tuple((v > 0) - (v < 0) for v in (b[0] - a[0], b[1] - a[1]))
                if short > 0.5 and (side not in worst or short > worst[side][0]):
                    worst[side] = short, halo.told(wall, self.layer.name, distance, a, b, self.dbu)
        return [gap for _, gap in sorted(worst.values(), key=lambda found: -found[0])]
