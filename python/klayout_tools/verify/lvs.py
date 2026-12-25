"""What an LVS report says is wrong, and where on the layout (roadmap VER-4).

``mismatches(lvs)`` reads a ``klayout.db.LayoutVsSchematic`` (a KLayout deck's .lvsdb, see
``klayout_power_pcells.verify.klayout_lvs_read``) and lists every net, device and pin that does not match, with
the layout side's bounding box where there is one, so a list can zoom to it. ``open_ports(lvs, top)`` lists the
schematic's ports that no net of the layout carries, which the comparison itself passes. KLayout's netlist browser shows the
same report with full cross-highlighting.
"""

from dataclasses import dataclass

import klayout.db as db

GOOD = ("Match", "Skipped")


@dataclass
class Mismatch:
    kind: str           # "net", "device", "pin", "circuit"
    layout: str         # the layout side's name, "" when the layout has none
    schematic: str      # the schematic side's name, "" when the schematic has none
    status: str         # Mismatch, NoMatch, MatchWithWarning, ...
    box: object = None  # DBox on the layout, None when the layout has no such object

    def text(self):
        if self.layout and self.schematic:
            what = self.layout if self.layout == self.schematic else "%s (schematic %s)" % (self.layout,
                                                                                            self.schematic)
        else:
            what = "%s only in the %s" % (self.layout or self.schematic, "layout" if self.layout else "schematic")
        return "%s %s: %s" % (self.kind, what, self.status)


def _status(s):
    return str(s).split(".")[-1]


def _net_box(lvs, net):
    box = db.Box()
    for name in lvs.layer_names():
        reg = lvs.layer_by_name(name)
        if reg is not None:
            box += lvs.shapes_of_net(net, reg, True).bbox()
    return box.to_dtype(lvs.internal_layout().dbu) if not box.empty() else None


def _device_box(lvs, device):
    layout = lvs.internal_layout()
    abstract = device.device_abstract
    if abstract is not None:
        cell = layout.cell(abstract.cell_index())
        if cell is not None and not cell.bbox().empty():
            return cell.dbbox().transformed(device.trans)
    at = device.trans.disp
    return db.DBox(at.x - 0.5, at.y - 0.5, at.x + 0.5, at.y + 0.5)


def open_ports(lvs, top):
    """[(port, layout pin or "")]: the ports of the schematic's circuit ``top`` that no pin of that name in the layout
    stands for. The label is missing, or is on metal that no device is connected to: KLayout drops such a net and still
    reports a match, with the port on the schematic's side only or paired by the circuit's structure with a pin of
    another name (a label inside a device cell, a swapped pair). Not listed: a port the schematic itself leaves
    unconnected, and one on the deck's own substrate net."""
    from klayout_tools.verify.pex import SUBSTRATE
    out = []
    x = lvs.xref()
    for cp in x.each_circuit_pair():
        a, b = cp.first(), cp.second()
        if a is None or b is None or a.name.upper() != top.upper():
            continue
        for pp in x.each_pin_pair(cp):
            p, q = pp.first(), pp.second()
            if q is None:
                continue
            port, pin = q.expanded_name(), p.expanded_name() if p is not None else ""
            if port.upper() in pin.upper().split(",") or pin in SUBSTRATE.values():       # "A,B": a net with two labels
                continue
            net = b.net_for_pin(q.id())
            if net is not None and net.terminal_count() + net.subcircuit_pin_count() > 0:
                out.append((port, pin))
    return sorted(out)


def mismatches(lvs, top=None):
    """[Mismatch] of the report, circuits first; nets, then devices, then pins within each circuit. ``top``: the
    circuit whose ``open_ports`` are listed too when it otherwise matches."""
    out = []
    x = lvs.xref()
    for cp in x.each_circuit_pair():
        a, b = cp.first(), cp.second()
        status = _status(cp.status())
        if status in GOOD:
            if top is not None and a is not None and a.name.upper() == top.upper():
                out += [Mismatch("pin", pin, port, "the port is not connected or not labelled")
                        for port, pin in open_ports(lvs, top)]
            continue
        out.append(Mismatch("circuit", a.name if a else "", b.name if b else "", status))
        for np in x.each_net_pair(cp):
            if _status(np.status()) in GOOD:
                continue
            n, m = np.first(), np.second()
            out.append(Mismatch("net", n.expanded_name() if n else "", m.expanded_name() if m else "",
                                _status(np.status()), _net_box(lvs, n) if n else None))
        for dp in x.each_device_pair(cp):
            if _status(dp.status()) in GOOD:
                continue
            d, e = dp.first(), dp.second()
            out.append(Mismatch("device", d.expanded_name() if d else "", e.expanded_name() if e else "",
                                _status(dp.status()), _device_box(lvs, d) if d else None))
        for pp in x.each_pin_pair(cp):
            if _status(pp.status()) in GOOD:
                continue
            p, q = pp.first(), pp.second()
            out.append(Mismatch("pin", p.name() if p else "", q.name() if q else "", _status(pp.status())))
    return out
