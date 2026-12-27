"""Where a cell's power goes: each device's average power in a simulation, on the layout (roadmap PWR-6).

``sim.device_power`` gives the power per schematic device; ``on_layout`` puts it on the layout's instances of them. The
copies of a device (m > 1) share its power equally, a matched array dissipates what its devices do, and a block kept
as a cell what is inside it. The density is over the box around the instance's diffusion (its polysilicon for a
resistor, all of it for anything else), which is where the heat starts, not over the guard ring.

    from klayout_tools.power.analysis import loss
    r = loss.run(layout, top, sidecar, table, "tb_buck.spice", work, start=10e-6, stop=20e-6)
    print(loss.report(r))
    loss.to_rdb(r, "power.lyrdb", top.name)
"""

import re
from dataclasses import dataclass, field

import klayout.db as db

from klayout_tools.power import erc

UNSTEADY = 0.1      # the halves of the window differ by more than this part of the total: said in the report


@dataclass
class Spot:
    name: str                   # the layout's instance
    power: float                # W
    box: db.DBox

    @property
    def density(self):
        """W per mm² of the box."""
        return self.power / (self.box.area() * 1e-6) if self.box.area() else 0.0


@dataclass
class Loss:
    total: float                # W, all devices
    spots: list                 # [Spot], most power first
    unplaced: dict              # {device: W} without a layout instance
    start: float
    stop: float
    instance: str               # of the cell in the testbench
    halves: tuple = (0.0, 0.0)
    others: dict = field(default_factory=dict)      # {other instance of the cell: its total}


def _active(layout, cell, table):
    """The box of ``cell`` that heats up, in um."""
    d = erc._diffusions(layout, cell, table)
    active = d["ndiff"] + d["pdiff"] if d else db.Region()
    if active.is_empty():
        poly = next((n for n in ("poly", "poly2") if n in table.layers), None)
        active = erc._region(layout, cell, table, poly) if poly else active
    return active.bbox().to_dtype(layout.dbu) if not active.is_empty() else cell.dbbox()


def _plain(name):
    return re.sub(r"#\d+", "", name).lower()


def on_layout(layout, top, sidecar, table, power):
    """([Spot], {device: W} left over) for ``power`` ({schematic device: W})."""
    from klayout_tools.schematic import importer
    left = {_plain(name): (name, p) for name, p in power.items()}
    shares = {}                                         # schematic device or block: the layout instances it is in
    placed = importer.instances_by_name(top)
    for name in placed:
        spec = sidecar.get("instances", {}).get(name, {})
        for device in spec.get("devices", {}).values() if spec.get("kind") == "array" else [name]:
            shares.setdefault(_plain(device), []).append(name)
    got = {name: 0.0 for name in placed}
    for device, names in shares.items():
        mine = [k for k in left if k == device or k.startswith(device + "/")]
        p = sum(left.pop(k)[1] for k in mine)
        for name in names:
            got[name] += p / len(names)
    boxes, spots = {}, []
    for name, inst in placed.items():
        if inst.cell_index not in boxes:
            boxes[inst.cell_index] = _active(layout, inst.cell, table)
        spots.append(Spot(name, got[name], boxes[inst.cell_index].transformed(inst.dcplx_trans)))
    spots.sort(key=lambda s: (-s.power, s.name))
    return spots, dict(left.values())


def run(layout, top, sidecar, table, testbench, work, start=None, stop=None, instance=None, threads=None):
    """Simulate ``testbench`` and put the cell's power on ``layout``: a ``Loss``. With several instances of the cell in
    the testbench, ``instance`` picks one (default: the one that dissipates most)."""
    from klayout_tools.sim import device_power
    r = device_power.run(testbench, sidecar.get("top") or top.name, work, start, stop, threads=threads)
    totals = {path: sum(p.values()) for path, p in r.power.items()}
    path = instance.lower() if instance else max(totals, key=totals.get)
    if path not in totals:
        raise ValueError("no instance %s of the cell in the testbench, only %s" % (instance, ", ".join(totals)))
    spots, unplaced = on_layout(layout, top, sidecar, table, r.power[path])
    return Loss(totals.pop(path), spots, unplaced, r.start, r.stop, path, r.halves[path], totals)


def report(r, most=20):
    """The text the command line prints: the ``most`` devices that dissipate most."""
    e = erc._engineering
    lines = ["%s dissipates %s on average from %s to %s" % (
        r.instance, e(r.total, "W"), e(r.start, "s"), e(r.stop, "s"))]
    if abs(r.halves[1] - r.halves[0]) > UNSTEADY * max(abs(r.total), 1e-15):
        lines.append("not settled, or not whole periods: %s in the first half of that, %s in the second" % (
            e(r.halves[0], "W"), e(r.halves[1], "W")))
    for path, total in sorted(r.others.items()):
        lines.append("another instance, %s: %s" % (path, e(total, "W")))
    lines.append("%-24s %10s %7s %12s   %s" % ("instance", "power", "part", "W/mm2", "box (um)"))
    for s in r.spots[:most]:
        lines.append("%-24s %10s %6.1f%% %12.4g   %s" % (
            s.name, e(s.power, "W"), 100 * s.power / r.total if r.total else 0, s.density, s.box))
    if len(r.spots) > most:
        lines.append("%d more, %s together" % (len(r.spots) - most, e(sum(s.power for s in r.spots[most:]), "W")))
    for name, p in sorted(r.unplaced.items()):
        lines.append("not in the layout: %s, %s" % (name, e(p, "W")))
    return "\n".join(lines)


def to_rdb(r, path, top_name):
    """Write a KLayout marker database: a box for each instance, in categories by density, the densest first."""
    import math

    import klayout.rdb as rdb
    out = rdb.ReportDatabase("Power map")
    out.description = "Power map: %s in %s" % (erc._engineering(r.total, "W"), top_name)
    cell, categories = out.create_cell(top_name), {}
    for s in sorted(r.spots, key=lambda s: -s.density):
        if s.density <= 0:
            continue
        decade = math.floor(math.log10(s.density))
        if decade not in categories:
            categories[decade] = out.create_category("%g to %g W/mm2" % (10.0 ** decade, 10.0 ** (decade + 1)))
        item = out.create_item(cell.rdb_id(), categories[decade].rdb_id())
        item.add_value(s.box)
        item.add_value("%s: %s, %.4g W/mm2, %.1f %% of the total" % (
            s.name, erc._engineering(s.power, "W"), s.density, 100 * s.power / r.total if r.total else 0))
    out.save(path)
    return path
