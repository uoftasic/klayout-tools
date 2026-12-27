"""The power each device of a cell dissipates in a transient simulation (roadmap PWR-6).

``prepare`` writes a copy of a testbench in which the cell has a 0 V source in series with every device terminal, so a
device's power is the sum of v·i over its terminals. That holds for any device and any model (a MOS with its
junctions, a resistor, a BJT, a standard cell), and the devices' powers add up to what flows into the cell's ports.
Averaged over whole periods, the energy its capacitances store cancels and what is left is heat.

    r = device_power.run("tb_buck.spice", "buck", work, start=10e-6, stop=20e-6)
    r.power["x1"]["XMPH"]           # W, average over the window

Blocks inside the cell are followed down to the PDK's devices and named as the schematic import names them (``x2/XM1``).
"""

import os
import re
from dataclasses import dataclass, field

from . import config

NODES = {"r": 2, "c": 2, "d": 2, "m": 4}        # terminals of SPICE's own elements; an X line has as many as it lists
SUFFIX = "__power"


@dataclass
class Result:
    start: float
    stop: float
    power: dict = field(default_factory=dict)   # {instance of the cell: {device: average power in W}}
    halves: dict = field(default_factory=dict)  # {instance: (total in the window's first half, in its second)}
    deck: str = ""


def _in_pdk(path):
    root = os.path.realpath(os.environ.get("PDK_ROOT", "/foss/pdks"))
    return os.path.realpath(path).startswith(root + os.sep)


def _split(line):
    """(name, nodes, the rest) of an element line, or None for a line without device terminals."""
    kind = line[:1].lower()
    words = line.split()
    if kind == "x":
        end = next((k for k, w in enumerate(words) if "=" in w or w.lower() == "params:"), len(words)) - 1
        # "l = 1": the word before a bare "=" is the parameter's name, not the model
        if end + 1 < len(words) and words[end + 1].startswith("="):
            end -= 1
    elif kind in NODES:
        end = NODES[kind] + 1
    else:
        return None
    return (words[0], words[1:end], words[end:]) if end > 1 else None


class _Cell:
    """The instrumented definitions of a cell and the blocks in it, and the devices found on the way."""

    def __init__(self, subckts, headers):
        self.subckts = {k.lower(): (k, v) for k, v in subckts.items()}
        self.headers = headers
        self.text, self.done = [], {}           # definitions; {block: [(name, "device", terminals) | (name, block)]}

    def block(self, model):
        """The definition of ``model`` when it is a block of the design, not of the PDK."""
        found = self.subckts.get(model.lower())
        return found if found and not _in_pdk(found[1][2]) else None

    def add(self, model):
        name, (_, body, _) = self.subckts[model.lower()]
        if name in self.done:
            return
        self.done[name] = parts = []
        lines = []
        for line in body:
            element = _split(line)
            if element is None:
                lines.append(line)
                continue
            device, nodes, rest = element
            if device[:1] in "xX" and self.block(rest[0]):
                inner = self.block(rest[0])[0]
                self.add(inner)
                parts.append((device, inner))
                lines.append(" ".join([device, *nodes, inner + SUFFIX, *rest[1:]]))
                continue
            tag = "kt%d" % len(parts)
            parts.append((device, "device", ["%s_%d" % (tag, k) for k in range(len(nodes))]))
            lines.append(" ".join([device, *parts[-1][2], *rest]))
            lines += ["V%s %s %s 0" % (inner, node, inner) for node, inner in zip(nodes, parts[-1][2])]
        self.text.append(".subckt %s%s %s\n%s\n.ends" % (name, SUFFIX, self.headers[name], "\n".join(lines)))

    def devices(self, model, path="", nodes=""):
        """[(device as the import names it, [its terminals' node and source names in the simulation])]."""
        out = []
        for part in self.done[self.subckts[model.lower()][0]]:
            if len(part) == 2:
                out += self.devices(part[1], path + part[0] + "/", nodes + part[0].lower() + ".")
            else:
                out.append((path + part[0], [(nodes + t, "i(v.%%s%sv%s)" % (nodes, t)) for t in part[2]]))
        return out


def prepare(testbench, cell, work):
    """(deck, raw file it writes, [(device, terminals)]) for ``testbench`` with ``cell`` instrumented. ValueError when
    the testbench has no instance of the cell or no transient analysis."""
    testbench, work = os.path.abspath(testbench), os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    headers = {}
    subckts = config.read_subckts(testbench, headers=headers)
    made = _Cell(subckts, headers)
    if cell.lower() not in made.subckts:
        raise ValueError("%s has no subcircuit %s" % (os.path.basename(testbench), cell))
    made.add(cell)
    with open(testbench) as f:
        lines = config.logical_lines(f.read())
    stem = os.path.splitext(os.path.basename(testbench))[0]
    raw_path, deck = os.path.join(work, stem + ".power.raw"), os.path.join(work, stem + ".power.spice")
    out, inside, analysed, used, control = [], None, False, 0, False
    for line in lines[1:]:
        words = line.split()
        head = words[0].lower() if words else ""
        if head == ".subckt":
            inside = words[1].lower()
        elif head.startswith(".ends"):
            inside = None
        elif head in (".control", ".endc"):
            control = head == ".control"
        # the cell's own definition may stand in the testbench: its blocks keep their plain names there
        if config._is_instance(line) and inside != cell.lower() and (
                config.instance_cell(line) or "").lower() == cell.lower():
            line, used = config._retarget(line, made.subckts[cell.lower()][0] + SUFFIX), used + 1
        if control and not analysed and head in ("tran", "run"):
            out += ["save all", line, "write " + config._include_path(raw_path)]
            analysed = True
        elif head == ".end":
            if not analysed and any(re.match(r"\s*\.tran\b", other, re.I) for other in lines):
                out += [".control", "save all", "run", "write " + config._include_path(raw_path), ".endc"]
                analysed = True
            out.append(line)
        else:
            out.append(line)
    if not used:
        raise ValueError("%s does not instantiate %s itself" % (os.path.basename(testbench), cell))
    if not analysed:
        raise ValueError("%s has no transient analysis (a tran line in its control block, or .tran and .end)"
                         % os.path.basename(testbench))
    with open(deck, "w") as f:
        f.write("\n".join([lines[0], *made.text, *config._absolute_includes(out, os.path.dirname(testbench))]) + "\n")
    return deck, raw_path, made.devices(cell)


def average(time, values, start, stop):
    """The mean of ``values`` over [start, stop], the ends interpolated."""
    import numpy as np
    inside = (time > start) & (time < stop)
    t = np.concatenate(([start], time[inside], [stop]))
    y = np.concatenate(([np.interp(start, time, values)], values[inside], [np.interp(stop, time, values)]))
    return float(np.sum(np.diff(t) * (y[1:] + y[:-1]) / 2) / (stop - start))


def powers(plot, paths, devices, start=None, stop=None):
    """``Result`` of the transient ``plot`` for the instances ``paths`` of the cell. The window is the second half of
    the simulation by default: give whole periods of a settled circuit."""
    time = plot.vectors["time"]
    stop = float(time[-1]) if stop is None else stop
    start = float(time[0] + stop) / 2 if start is None else start
    if not time[0] <= start < stop <= time[-1] * (1 + 1e-9):
        raise ValueError("the window %g to %g s is not inside the simulation (%g to %g s)" % (
            start, stop, time[0], time[-1]))
    middle, out = (start + stop) / 2, Result(start, stop)
    for path in paths:
        out.power[path], first, second = {}, 0.0, 0.0
        for name, terminals in devices:
            p = sum(plot.vectors["%s.%s" % (path, node)] * plot.vectors[source % (path + ".")]
                    for node, source in terminals)
            a, b = average(time, p, start, middle), average(time, p, middle, stop)
            out.power[path][name] = (a + b) / 2
            first, second = first + a, second + b
        out.halves[path] = (first, second)
    return out


def run(testbench, cell, work, start=None, stop=None, threads=None, timeout=3600):
    """Simulate ``testbench`` with ``cell`` instrumented, in ``work``, and average each device's power: a ``Result``.
    ``threads``: ngspice's (default 2: a cell of this size runs slower on more)."""
    from klayout_tools.core.threads import tool_threads

    from . import raw
    deck, raw_path, devices = prepare(testbench, cell, work)
    if os.path.exists(raw_path):
        os.remove(raw_path)
    config.simulate(deck, timeout=timeout, threads=threads or tool_threads(2), record=False, require_results=False)
    if not os.path.isfile(raw_path):
        raise RuntimeError("ngspice wrote no waveforms: see %s.log" % deck)
    plot = next((p for p in raw.read(raw_path) if p.scale == "time"), None)
    if plot is None:
        raise ValueError("%s has no transient analysis" % os.path.basename(testbench))
    paths = sorted(raw.instances(deck, cell))
    out = powers(plot, paths, devices, start, stop)
    out.deck = deck
    return out
