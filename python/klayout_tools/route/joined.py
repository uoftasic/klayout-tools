"""The layout's connectivity while wires are added, without extracting it again after each (RTE-6).

A finished wire joins pieces of one net and touches nothing else. ``Joined`` stands in for the LayoutToNetlist of an
extraction (``probe_net``, ``shapes_of_net``) and is told about each wire: the pieces it joins are one from then on, and
its metal is theirs, and is added to ``regions``. Route all extracts again once at the end, which also checks this (``maze.route_opens``).
"""

import klayout.db as db


class Joined:
    def __init__(self, l2n, regions):
        self._l2n, self._extracted = l2n, regions       # only these regions name a layer of ``l2n``
        self.regions = dict(regions)                    # for callers: with the wires, in copies
        self._above = {}            # cluster id -> the one it was joined to
        self._nets = {}             # the id a joined piece goes by -> the extracted nets in it, its own first
        self._metal = {}            # the same id -> {layer name: Region} of the wires
        self._wires = {}            # the same id -> how many wires it has: it changed when this did

    def __getattr__(self, name):
        return getattr(self._l2n, name)

    def _id(self, net):
        at = net.cluster_id
        while at in self._above:
            at = self._above[at]
        return at

    def _name(self, region):
        return next(n for n, r in self.regions.items() if r is region)

    def wires(self, net):
        """How many wires were added to the piece ``net`` belongs to."""
        return self._wires.get(self._id(net), 0)

    def join(self, nets, shapes):
        """A wire (``shapes`` {layer name: Region}) connects the pieces that ``nets`` belong to."""
        ids = list(dict.fromkeys(self._id(n) for n in nets))
        first = ids[0]
        mine = self._nets.setdefault(first, [next(n for n in nets if self._id(n) == first)])
        metal = self._metal.setdefault(first, {})
        for other in ids[1:]:
            self._above[other] = first
            mine += self._nets.pop(other, None) or [next(n for n in nets if n.cluster_id == other)]
            for name, region in self._metal.pop(other, {}).items():
                metal[name] = metal.get(name, db.Region()) + region
        self._wires[first] = sum(self._wires.pop(i, 0) for i in ids) + 1
        for name, region in shapes.items():
            if name in self.regions:
                metal[name] = metal.get(name, db.Region()) + region
                if self.regions[name] is self._extracted[name]:
                    self.regions[name] = db.Region() + self._extracted[name]
                self.regions[name].insert(region)

    def probe_net(self, region, at):
        name = self._name(region)
        net = self._l2n.probe_net(self._extracted[name], at)
        if net is not None:
            joined = self._nets.get(self._id(net))
            return joined[0] if joined else net
        here = db.Region(db.DBox(at, at).enlarged(0.001, 0.001).to_itype(self._l2n.internal_layout().dbu))
        for i, metal in self._metal.items():
            if name in metal and not metal[name].interacting(here).is_empty():
                return self._nets[i][0]
        return None

    def shapes_of_net(self, net, region, *more):
        i, name = self._id(net), self._name(region)
        region = self._extracted[name]
        if i not in self._nets:
            return self._l2n.shapes_of_net(net, region, *more)
        out = db.Region()
        for n in self._nets[i]:
            out += self._l2n.shapes_of_net(n, region, *more)
        if name in self._metal[i]:
            out += self._metal[i][name]
        return out.merged()
