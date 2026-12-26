"""Transistors wired with source and drain the other way round (roadmap SCH-12).

A MOS transistor's source and drain are the same thing drawn twice, and both LVS engines accept them swapped. The
schematic names them, so a strip has a net before anything is wired: a wire of the source's net on a drain strip would
be a short. ``swapped`` reads from the wiring which devices are wired the other way round; ``terminals.terminals`` then
names their strips accordingly, and the check, the flight lines, the router and the moves follow. Nothing is stored:
take the wires away and the device is as the schematic has it again.

What decides, starting from the metal whose net is known (port labels, gates, bodies, resistors, blocks, devices that
can't be swapped):

* a device with a strip on metal of another net, where all of its strips would be right the other way round, is
  swapped; one that is right as the schematic has it stays;
* its strips then tell the net of the metal they are on, which may decide the next device, until nothing changes;
* a device nothing decides, or that is wrong either way, stays as the schematic has it, and so does one whose swap
  would leave as many shorts as before.

Left out: matched devices (``matched``), where the current has to flow the same way; abutted ones, whose shared strips
fix it (``props.MOS_SWAP``); CC_ARRAY and the power cells, which are no plain transistors; and the models whose drain
is drawn differently from their source (``Table.one_way``).
"""

from collections import defaultdict
from dataclasses import replace
from fnmatch import fnmatchcase

OTHER = {"D": "S", "S": "D"}


def turn(terms, names):
    """``terms`` with source and drain of the devices ``names`` exchanged."""
    if not names:
        return terms
    return [replace(t, name=OTHER[t.name]) if t.instance in names and t.name in OTHER else t for t in terms]


def symmetric(spec, table):
    """Whether the linked device ``spec`` is a plain transistor whose source and drain are drawn alike, on two nets."""
    if (spec or {}).get("kind") != "mos":
        return False
    nets = spec["terminals"].get("D"), spec["terminals"].get("S")
    return None not in nets and nets[0] != nets[1] and not any(fnmatchcase(spec["cell"], p) for p in table.one_way)


def matched(sidecar):
    """The linked devices whose matching fixes the way their current flows: the match groups and symmetric pairs of
    the constraint files (``importer.match_groups``), or, when the schematic has none, the ones ``_obvious`` finds."""
    from . import constraints
    from .importer import base_name, match_groups
    groups = match_groups((sidecar.get("source") or {}).get("path"), sidecar.get("hierarchy"))
    file = constraints.for_layout(sidecar, None)
    try:
        have = file is not None and constraints.load(file) is not None
    except (OSError, ValueError):                   # the check reports what is wrong with it
        have = False
    names = {n.upper() for g in groups + ([] if have else _obvious(sidecar)) for n in g}
    return {n for n in sidecar["instances"] if base_name(n).upper() in names}


def _obvious(sidecar):
    """[[device, ...]]: the current mirrors and differential pairs ``constraints.detect`` finds within one block. It
    takes any two equal transistors with their sources on one net for a pair, two inverters' too: here that net has to
    be neither a port nor the body of another transistor."""
    from . import constraints, netlist
    from .importer import base_name, block_of
    devices = {}                                    # one per schematic device, whatever its number of copies
    for name, spec in sidecar["instances"].items():
        if (spec or {}).get("kind") == "mos":
            devices.setdefault(base_name(name), netlist.Device(
                base_name(name), spec["cell"], [spec["terminals"].get(t) for t in "DGSB"], dict(spec["params"])))
    ports, out = set(sidecar.get("ports", ())), []
    for group in constraints.detect(netlist.Circuit("", list(ports), list(devices.values()))).match:
        names = group["devices"]
        source = devices[names[0]].nodes[2]
        bodies = {d.nodes[3] for d in devices.values() if d.name not in names}
        mirror = any(devices[n].nodes[0] == devices[n].nodes[1] for n in names)
        if len({block_of(n) for n in names}) == 1 and (mirror or source not in ports | bodies):
            out.append(names)
    return out


def _decide(fixed, on, nets):
    """The devices of ``on`` ({name: (clusters of its D strips, of its S strips)}, with the ``nets`` {name: (D's, S's)})
    that are wired the other way round, given the nets ``fixed`` ({cluster: {net}}) of the other metal."""
    known = {c: set(names) for c, names in fixed.items()}
    left, out = sorted(on), set()

    def wrong(name, there):
        """Whether a strip of ``name`` is on metal of other nets, with its nets ``there`` for (D, S)."""
        return any(known.get(c) and net not in known[c] for strips, net in zip(on[name], there) for c in strips)

    while True:
        found = {}
        for name in left:
            as_drawn, other = wrong(name, nets[name]), wrong(name, nets[name][::-1])
            if as_drawn or other:                   # neither: nothing known yet, or nothing against either
                found[name] = as_drawn and not other
        if not found:
            return out
        left = [n for n in left if n not in found]
        for name, other in found.items():           # all decided from the same state, whatever their order
            out |= {name} if other else set()
            for strips, net in zip(on[name], nets[name][::-1] if other else nets[name]):
                for c in strips:
                    known.setdefault(c, set()).add(net)


def _shorts(fixed, on, nets, names):
    """How many nets too many the metal carries with the devices ``names`` swapped."""
    have = {c: set(found) for c, found in fixed.items()}
    for name, strips in on.items():
        for clusters, net in zip(strips, nets[name][::-1] if name in names else nets[name]):
            for c in clusters:
                have.setdefault(c, set()).add(net)
    return sum(len(found) - 1 for found in have.values() if found)


def swapped(layout, top, sidecar, table, terms, extracted=None):
    """The names of the linked devices in ``top`` that are wired with source and drain swapped. ``terms``: every
    terminal, named by its place (``terminals.placed``). ``extracted``: (LayoutToNetlist, {layer: Region}) of ``top``,
    when there is one already."""
    specs = sidecar["instances"]
    nets = {n: (specs[n]["terminals"]["D"], specs[n]["terminals"]["S"]) for n in {t.instance for t in terms}
            if symmetric(specs.get(n), table)}
    if not nets:
        return frozenset()
    from . import abstract, abut
    from .check import port_terminals
    l2n, regions = extracted or abstract.extract(layout, top, table)
    fixed, on = defaultdict(set), {n: (set(), set()) for n in nets}
    for t in list(terms) + port_terminals(layout, top, set(sidecar.get("ports", ())), table):
        net = t.name if t.instance is None else specs[t.instance]["terminals"].get(t.name)
        at = l2n.probe_net(regions[t.layer], t.at) if net is not None and t.layer in regions else None
        if at is None:
            continue
        if t.instance in nets and t.name in OTHER:
            on[t.instance][t.name == "S"].add(at.cluster_id)
        else:
            fixed[at.cluster_id].add(net)
    if not _shorts(fixed, on, nets, ()):
        return frozenset()
    stay = {n for r in abut.records(top, sidecar) for n in (r[0], r[2])} | matched(sidecar)
    for name in stay & set(on):
        for clusters, net in zip(on.pop(name), nets[name]):
            for c in clusters:
                fixed[c].add(net)
    out = _decide(fixed, on, nets)
    while True:                                     # a swap that leaves as many shorts as before is not one
        have = _shorts(fixed, on, nets, out)
        useless = next((n for n in sorted(out) if _shorts(fixed, on, nets, out - {n}) <= have), None)
        if useless is None:
            return frozenset(out)
        out.discard(useless)
