"""Where a dragged transistor can share a source/drain strip with its neighbours (roadmap PLC-3, for Move Routed).

``find`` lists, for the devices about to move, every translation that puts an end strip of one of them exactly on an
end strip of a transistor that stays, on the same net (``schematic.abut.candidates``, without mirroring: a drag does
not turn a device). ``nearest`` picks the one within reach of the cursor. ``move.plan_move(..., snap=...)`` then plans
the move with that overlap allowed, and records the abutment.

A device with an even number of fingers has the same terminal at both ends. It can have source and drain swapped to
share the other one, but only while nothing is wired to either: a wire would end on the wrong net. Such a place is
listed with the devices in the way (``Snap.wired``), for ``refusal`` to name.
"""

from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.schematic import abut
from klayout_tools.schematic.importer import instance_name, instances_by_name
from klayout_tools.schematic.terminals import mos_terminals

from . import hier


@dataclass
class Snap:
    delta: object                                   # db.Vector, from where the devices are
    joins: list = field(default_factory=list)       # [(a that stays, its terminal, b that moves, its terminal)]
    nets: list = field(default_factory=list)        # the net each join shares
    strips: list = field(default_factory=list)      # the DBox of each shared strip
    swaps: frozenset = frozenset()                  # devices whose source and drain are swapped for it
    turned: frozenset = frozenset()                 # devices of the joins wired with source and drain swapped
    wired: tuple = ()                               # those of them connected to something there: not possible

    def text(self):
        return ", ".join("%s shares %s with %s" % (b, net, a) for (a, _, b, _), net in zip(self.joins, self.nets))


def wired(layout, cell, table, name):
    """Whether anything is connected to a source or drain strip of the transistor ``name``: wiring, a via, a label
    or another cell's metal in ``cell``, or wiring in a cell that places it."""
    inst = instances_by_name(cell)[name]
    strips = db.Region([t.box.to_itype(layout.dbu) for t in mos_terminals(layout, inst, name, table)
                        if t.layer == "sd"])
    box = inst.bbox()
    others = [o for o in cell.each_touching_inst(box) if o != inst and instance_name(o) is None]
    own, near = {}, hier.drawn(layout, cell, table, box)
    for layer in hier.stack(table)[0]:
        li = layout.find_layer(*table.layer(layer))
        if li is None:
            continue
        own[layer] = db.Region(inst.cell.begin_shapes_rec(li)).transformed(inst.cplx_trans).merged().interacting(strips)
        for other in others:
            metal = db.Region(other.cell.begin_shapes_rec(li)).transformed(other.cplx_trans)
            if not metal.is_empty():
                near[layer] = near.get(layer, db.Region()) + metal
    return bool(hier.landing(near, own, table) or hier.landing(hier.above(layout, cell, table, box), own, table))


def find(layout, cell, sidecar, table, moved):
    """{(x, y) in dbu: Snap} for the devices ``moved`` (names), which move together."""
    insts, specs = instances_by_name(cell), sidecar["instances"]
    mos = [n for n in insts if specs.get(n, {}).get("kind") == "mos"]
    abutted = {n for r in abut.records(cell, sidecar) for n in (r[0], r[2])}
    turned = abut.by_wiring(layout, cell, sidecar, table) if mos else frozenset()
    has_wires = {}

    def may_swap(name):
        if name not in has_wires:
            has_wires[name] = name in abutted or wired(layout, cell, table, name)
        return not has_wires[name]

    found = {}                                      # (x, y) -> {(moved device swapped, those stuck): Snap}
    for b in (n for n in mos if n in moved):
        for a in (n for n in mos if n not in moved):
            if (specs[a]["cell"], specs[a].get("library")) != (specs[b]["cell"], specs[b].get("library")):
                continue
            try:
                ways = abut.candidates(layout, cell, sidecar, table, a, b, flips=(False,), turned=turned)
            except abut.AbutError:                  # another width, a guard ring of its own, rotated
                continue
            for _, trans, side, term_a, term_b, net, swap_a, swap_b in ways:
                stuck = tuple(n for n, on in ((a, swap_a), (b, swap_b)) if on and not may_swap(n))
                delta = (trans.disp - insts[b].dcplx_trans.disp).to_itype(layout.dbu)
                there = found.setdefault((delta.x, delta.y), {})
                snap = there.setdefault((swap_b and b, stuck), Snap(delta, wired=stuck))
                if any(j[0] == a and j[2] == b for j in snap.joins):
                    continue
                strip = abut.ends(layout, cell, sidecar, table, a)[side][0]
                snap.joins.append((a, term_a, b, term_b))
                snap.nets.append(net)
                snap.strips.append(strip)
                snap.swaps |= {n for n, on in ((a, swap_a), (b, swap_b)) if on}
                snap.turned |= turned & {a, b}
    out = {}
    for at, ways in found.items():
        snap = min(ways.values(), key=lambda s: (len(s.wired), -len(s.joins), len(s.swaps)))
        if at != (0, 0) and not _lands_on(cell, insts, moved, snap):
            out[at] = snap
    return out


def _lands_on(cell, insts, moved, snap):
    """The device that stays and that ``snap`` would put a moved one on, besides those it shares a strip with."""
    shared = {(j[0], j[2]) for j in snap.joins}
    for b in moved:
        box = insts[b].bbox().moved(snap.delta)
        for a, inst in insts.items():
            if a not in moved and (a, b) not in shared and (box & inst.bbox()).area() > 0:
                return a
    return None


def nearest(snaps, delta, reach):
    """The Snap closest to ``delta`` (a Vector) and at most ``reach`` (dbu) from it, or None."""
    away, at = min((((s.delta - delta).sq_length(), at) for at, s in snaps.items()), default=(None, None))
    return snaps[at] if at is not None and away <= reach * reach else None


def refusal(layout, cell, table, snap):
    """Why the devices can't share a strip at ``snap`` (a source or drain that would have to be swapped is connected,
    facing gate contacts too close), or None."""
    if snap.wired:
        return ("%s only with source and drain of %s swapped, and they are connected already: unroute them first, or "
                "abut before routing" % (snap.text(), " and ".join(snap.wired)))
    insts = instances_by_name(cell)
    for a, _, b, _ in snap.joins:
        errors = abut.spacing_errors(layout, table, insts[a], insts[b],
                                     db.ICplxTrans(db.Trans(snap.delta)) * insts[b].cplx_trans)
        if errors:
            return abut.too_close(table, a, b, *errors[0])
    return None
