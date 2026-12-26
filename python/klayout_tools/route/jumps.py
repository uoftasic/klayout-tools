"""Repair an antenna: a jump to the metal above, next to the gate (roadmap RTE-14).

While a metal is etched, all of it that is already joined to a gate collects charge. Broken next to the gate and
bridged on the metal above, a long wire is not joined to the gate yet when its own metal is etched, and the netlist
stays as it was.

    done, failed = repair(layout, cell, table)
    done      # [JumpPlan]: the jumps drawn
    failed    # [(antennas.Antenna, reason)]: what is left

The antennas come from ``schematic.antennas``, which measures every gate, and are measured again after each round of
jumps: with gates at both ends of a wire, the first jump frees one of them and the next the other. A jump goes into a
routed wire whose centreline is recorded or can be read from its shapes (``drag.chains``): the wire is drawn again
(``drag.redraw``) with "up, across, down" added, on a copy of the layout, and checked as a drag is.
"""

from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.core import limits
from klayout_tools.schematic import antennas

from . import drag
from .branches import ownership

STEP = 2.0              # um between the places tried along a run, besides those near its ends (at most 40 a run)
NEAR = (0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0, 1.5)      # um from a run's end
TRIES = 24              # places drawn and checked, best first
ROUNDS = 50


class JumpError(ValueError):
    pass


@dataclass
class JumpPlan:
    chain: object                  # drag.Chain: the wire that is drawn again
    nodes: list                    # its centreline with the jump
    metal: str                     # the metal of the antenna
    over: str                      # the metal the jump is on
    at: object                     # DPoint: the middle of the jump, um
    freed: int                     # gates within the limit on ``metal`` after it
    shapes: dict = field(default_factory=dict)


def _chains(layout, cell, table, antenna):
    """The wires (``drag.chains``) with a run on the antenna's metal, joined to its gates."""
    metal, li = antenna.regions[antenna.layer], layout.find_layer(*table.layer(antenna.layer))
    keys = {tag[0] for shape in cell.shapes(li).each()
            if (tag := ownership(shape)) is not None and not (db.Region(shape.polygon) & metal).is_empty()}
    return [c for key in sorted(keys) for c in drag.chains(layout, cell, table, key)
            if any(c.nodes[i][0] == antenna.layer for i in c.runs())]


def _places(a, b, length, pitch, dbu):
    """[(start, end)] of the jumps ``length`` (dbu) long on the run from ``a`` to ``b``."""
    span = abs(b.x - a.x) + abs(b.y - a.y)
    if span < length:
        return []
    ux, uy = (b.x > a.x) - (b.x < a.x), (b.y > a.y) - (b.y < a.y)
    near = [int(round(d / dbu / pitch)) * pitch for d in NEAR]
    step = max(int(round(STEP / dbu)), span // 40) // pitch * pitch
    offsets = {o for o in near + [span - length - o for o in near] + list(range(0, span - length, step))
               if 0 <= o <= span - length and o % pitch == 0}
    return [(db.Point(a.x + ux * o, a.y + uy * o), db.Point(a.x + ux * (o + length), a.y + uy * (o + length)))
            for o in sorted(offsets)]


def _freed(antenna, table, names, gap, dbu):
    """(gates within the limit, the highest ratio over the limit among their groups) once ``gap`` (a Box) is cut out of
    the antenna's metal."""
    regions = dict(antenna.regions)
    regions[antenna.layer] = regions[antenna.layer] - db.Region(gap)
    l2n = antennas.netlist(dbu, regions, table, names)
    seen, gates, worst = set(), 0, 0.0
    for poly in regions["gate"].each_merged():
        net = l2n.probe_net(regions["gate"], drag.inside_point(poly, dbu))
        if net.cluster_id in seen:
            continue
        seen.add(net.cluster_id)
        shapes = antennas.group(l2n, regions, table, names, net)
        ratio, limit = antennas.ratio_of(table, antenna.layer, shapes, dbu)
        if limit is None or ratio <= limit:
            gates += sum(1 for _ in shapes["gate"].each_merged())
            worst = max(worst, ratio / limit if limit else 0.0)
    return gates, worst


def plan_jump(layout, cell, table, antenna):
    """The JumpPlan that brings the most of ``antenna``'s gates within the limit. The live layout is not changed.
    JumpError says why there is none."""
    metals = [m for m, _, _, _ in table.stack]
    metal = antenna.layer
    if metal not in metals:
        raise JumpError("too much %s on the gate: a jump does not change that" % metal)
    if metal == metals[-1]:
        raise JumpError("%s is the top metal: there is none above it to jump to" % metal)
    level = metals.index(metal)
    over, cut = metals[level + 1], table.stack[level][1]
    reason = limits.metal_reason(layout, table, over)
    if reason:
        raise JumpError("the jump would need %s: %s" % (over, reason))
    chains = _chains(layout, cell, table, antenna)
    if not chains:
        raise JumpError("no wire the router drew on %s: route it again with the Route tool, or draw the jump by hand"
                        % metal)
    dbu = layout.dbu
    pitch = int(round(drag.PITCH / dbu))
    names = dict(antennas.levels(table))[metal]
    width, space = table.width_space(metal)
    pads = table.um(cut) + 2 * max(table.um(key) for key in table.stack[level][2:])
    cuts = db.Region()                       # a via on top of another one: Magic counts the metal above it
    for name in (table.stack[level - 1][1] if level else None, cut):
        if name in antenna.regions:
            cuts += antenna.regions[name]
    found = []
    for chain in chains:
        side = max(chain.width or width, width, pads)
        length = -(-int(round((side + space) / dbu)) // pitch) * pitch
        half = int(round(side / 2 / dbu))
        for i in chain.runs():
            if chain.nodes[i][0] != metal or drag.slanted(chain.nodes[i][1], chain.nodes[i + 1][1]):
                continue
            for start, end in _places(chain.nodes[i][1], chain.nodes[i + 1][1], length, pitch, dbu):
                gap = db.Box(start, end).enlarged(*((-half, half) if start.y == end.y else (half, -half)))
                gates, worst = _freed(antenna, table, names, gap, dbu)
                if gates:
                    ends = db.Region([db.Box(p, p).enlarged(half, half) for p in (start, end)])
                    stacked = not (cuts & ends).is_empty()
                    found.append((-gates, stacked, worst, start.x, start.y, chain, i, start, end))
    if not found:
        raise JumpError("no place on the %s wires where a jump separates enough metal from the gate" % metal)
    found.sort(key=lambda f: f[:5])
    allowed = limits.allowed(layout, table, metals)
    last = ""
    for gates, _, _, _, _, chain, i, start, end in found[:TRIES]:
        name = metal
        nodes = drag._simplify(chain.nodes[:i + 1] + [(name, start), (over, start), (over, end), (name, end)]
                               + chain.nodes[i + 1:])
        used = [metals.index(n) for n, _ in nodes]
        layers = [m for m in metals[min(used):max(used) + 1] if m in allowed or m in {n for n, _ in nodes}]
        try:
            shapes, problems = drag.redraw(layout, cell, table, chain, nodes, layers=layers)
        except drag.DragError as e:
            last = str(e)
            continue
        if problems:
            last = problems[0][0]
            continue
        middle = db.Point((start.x + end.x) // 2, (start.y + end.y) // 2).to_dtype(dbu)
        return JumpPlan(chain, nodes, metal, over, middle, -gates, shapes)
    raise JumpError("no room for a jump to %s near the gate (%s)" % (over, last))


def commit(layout, cell, table, plan):
    """Replace the wire by the one with the jump, in the same branch. Returns the new (layer name, Shape) handles."""
    labels = drag.labels(layout, cell, table, plan.chain, plan.nodes, plan.shapes)
    return drag.commit(layout, cell, table, drag.DragPlan(plan.chain, 0, None, plan.nodes, plan.shapes, labels=labels))


def repair(layout, cell, table, within=None):
    """([JumpPlan], [(Antenna, reason)]): jumps drawn until every gate of ``cell`` is within its antenna limits, and
    the antennas no jump helps. ``within``: {layer name: Region} (dbu), only antennas whose metal overlaps it."""
    done, failed = [], {}

    def key(a):
        return a.layer, tuple(sorted(str(g) for g in a.gates))

    for _ in range(ROUNDS):
        changed = {}                        # layer name -> Region: the wires redrawn in this round
        for a in antennas.violations(layout, cell, table):
            if key(a) in failed or (within is not None and not any(
                    n in within and not (r & within[n]).is_empty() for n, r in a.regions.items())):
                continue
            if any(n in changed and not (r & changed[n]).is_empty() for n, r in a.regions.items()):
                continue                    # measured before the jump: again in the next round
            try:
                plan = plan_jump(layout, cell, table, a)
            except JumpError as e:
                failed[key(a)] = (a, str(e))
                continue
            for li, shape in plan.chain.shapes:
                name = table.layer_name((layout.get_info(li).layer, layout.get_info(li).datatype))
                changed.setdefault(name, db.Region()).insert(shape.polygon)
            commit(layout, cell, table, plan)
            done.append(plan)
        if not changed:
            break
    return done, list(failed.values())
