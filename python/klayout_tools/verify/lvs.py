"""What an LVS report says is wrong, and where on the layout (roadmap VER-4).

``mismatches(lvs)`` reads a ``klayout.db.LayoutVsSchematic`` (a KLayout deck's .lvsdb, see
``klayout_power_pcells.verify.klayout_lvs_read``) and lists every net, device and pin that does not match, with
the layout side's bounding box where there is one, so a list can zoom to it. KLayout's netlist browser shows the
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


def mismatches(lvs):
    """[Mismatch] of the report, circuits first; nets, then devices, then pins within each circuit."""
    out = []
    x = lvs.xref()
    for cp in x.each_circuit_pair():
        a, b = cp.first(), cp.second()
        status = _status(cp.status())
        if status in GOOD:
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
