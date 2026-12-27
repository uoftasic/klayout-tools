"""ngspice raw files, and which of their vectors are a cell's nets (roadmap PWR-5).

``read(path)`` gives every analysis in the file (binary or ASCII) as a ``Plot``: its name, its scale (time, or what a DC
sweep steps) and its real vectors by lower-case name. AC and noise analyses are complex and are left out.

A cell's net has another name in the testbench: a port is the net the testbench connects it to, any other net is
``<instance path>.<net>``. ``net_maps(circuit, plot, cell, bench)`` finds the names for each instance of ``cell`` that
``bench`` (the testbench's netlist) simulates; without one, ports are looked up by their own names and the instance is
the one whose nets are in the file. ``bench_of(raw)`` finds the netlist beside a raw file whose control block writes
it.

    plots = raw.read("tb.raw")
    maps = raw.net_maps(circuit, plots[0], "buck", raw.bench_of("tb.raw"))     # {"x1": {"SW": "sw", "N1": "x1.n1"}}
"""

import os
import re
from dataclasses import dataclass, field


@dataclass
class Plot:
    name: str                                       # "Transient Analysis"
    scale: str                                      # "time", "v-sweep"; "" for an operating point
    vectors: dict = field(default_factory=dict)     # lower-case name: numpy array; a node's voltage under its own name

    @property
    def points(self):
        return len(next(iter(self.vectors.values()))) if self.vectors else 0

    def voltage(self, node):
        """The node's voltage, zero for ground, None when the file has not got it."""
        import numpy as np
        if node.lower() in ("0", "gnd"):
            return np.zeros(self.points)
        return self.vectors.get(node.lower())


def _header(data, at):
    """(fields, [name], start of the values, whether they are binary) of the plot at byte ``at``, or None."""
    marks = [(data.find(m, at), len(m), m == b"Binary:\n") for m in (b"Binary:\n", b"Values:\n")]
    marks = [m for m in marks if m[0] >= 0]
    if not marks:
        return None
    end, size, binary = min(marks)
    fields, names = {}, []
    for line in data[at:end].decode("utf-8", "replace").splitlines():
        if re.match(r"\s+\d+\s", line):
            words = line.split()
            names.append(words[1].lower())
        elif ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip().lower()] = value.strip()
    return fields, names, end + size, binary


def read(path):
    """[Plot] of every real analysis in ``path``. Raises ValueError when it is not a raw file or is cut short."""
    import numpy as np
    with open(path, "rb") as f:
        data = f.read()
    plots, at = [], 0
    while (head := _header(data, at)) is not None:
        fields, names, start, binary = head
        try:
            count, points = int(fields["no. variables"]), int(fields["no. points"].split()[0])
        except (KeyError, ValueError, IndexError):
            raise ValueError("%s: not an ngspice raw file" % path) from None
        width = 2 if "complex" in fields.get("flags", "") else 1
        if count != len(names):
            raise ValueError("%s: %d variables announced, %d listed" % (path, count, len(names)))
        if binary:
            at = start + 8 * width * count * points
            if at > len(data):
                raise ValueError("%s is cut short (is the simulation still running?)" % path)
            values = np.frombuffer(data, dtype="<f8", count=width * count * points, offset=start)
        else:
            end = data.find(b"Title:", start)
            at = end if end >= 0 else len(data)
            words = data[start:at].split()
            if len(words) != (count + 1) * points:            # each point starts with its number
                raise ValueError("%s is cut short (is the simulation still running?)" % path)
            if width == 1:
                values = np.array([float(w) for w in words]).reshape(points, count + 1)[:, 1:]
        if width == 2 or not points:
            continue
        table = values.reshape(points, count)
        plot = Plot(fields.get("plotname", ""), "")
        names = [re.sub(r"^v\((.+)\)$", r"\1", name) for name in names]
        plot.vectors = {name: table[:, k] for k, name in enumerate(names)}
        if names[0] == "time" or names[0].endswith("-sweep"):       # else a node: an operating point has no scale
            plot.scale = names[0]
        plots.append(plot)
    if not plots and at == 0:
        raise ValueError("%s: not an ngspice raw file" % path)
    return plots


def bench_of(path):
    """The netlist beside ``path`` whose control block writes it, or None when there is none or more than one."""
    from .pvt import raw_files
    folder, name = os.path.split(os.path.abspath(path))
    found = []
    for entry in sorted(os.listdir(folder)):
        if entry.lower().endswith((".spice", ".spi", ".sp", ".cir", ".ckt", ".net")):
            try:
                with open(os.path.join(folder, entry), errors="replace") as f:
                    if name in (os.path.basename(r) for r in raw_files(f.read())):
                        found.append(os.path.join(folder, entry))
            except OSError:
                continue
    return found[0] if len(found) == 1 else None


def instances(bench, cell):
    """{instance path: [the nets its ports are on, top-level names]} of each ``cell`` in the netlist ``bench``, at any
    depth. A deck of ``sim.config`` names a view ``<cell>__<view>``, which counts too."""
    from . import config
    subckts = {k.lower(): v for k, v in config.read_subckts(bench).items()}
    want = re.compile(re.escape(cell.lower()) + r"(__\w+)?")
    out = {}

    def walk(lines, prefix, nets, stack):
        for line in lines:
            if not config._is_instance(line):
                continue
            words = [w for w in line.split() if "=" not in w and w.lower() != "params:"]
            name, model = words[0].lower(), words[-1].lower()
            if model not in subckts or model in stack:
                continue
            on = [nets.get(w.lower(), w.lower() if not prefix or w == "0" else prefix + w.lower()) for w in words[1:-1]]
            if want.fullmatch(model):
                out[prefix + name] = on
            else:
                ports, body, _ = subckts[model]
                walk(body, prefix + name + ".", dict(zip((p.lower() for p in ports), on)), stack + (model,))

    top, inside = [], False
    with open(bench) as f:
        for line in config.logical_lines(f.read()):
            head = line.split()[0].lower() if line.split() else ""
            inside = inside or head == ".subckt"
            if not inside:
                top.append(line)
            elif head.startswith(".ends"):
                inside = False
    walk(top, "", {}, ())
    return out


def net_maps(circuit, plot, cell, bench=None):
    """{instance path: {net of ``circuit``: its name in ``plot``}} for each instance of ``cell``; ``circuit``: its
    flattened schematic. A net the file has no voltage for is left out of its map."""
    ports = {p.lower() for p in circuit.ports}
    nets = {n for d in circuit.devices for n in d.nodes}
    # a net of a block copied with m=2 (x1#2/n) is one net in the simulation
    inner = {n: re.sub(r"#\d+", "", n).replace("/", ".").lower() for n in nets
             if n.lower() not in ports and n.lower() not in ("0", "gnd")}
    if bench:
        found = {path: dict(zip((p.lower() for p in circuit.ports), on)) for path, on in instances(bench, cell).items()}
    else:
        tail = next(iter(sorted(inner.values())), None)
        paths = [v[:-len(tail) - 1] for v in plot.vectors if v.endswith("." + tail)] if tail else [""]
        found = {path: {p: p for p in ports} for path in paths
                 if all("%s.%s" % (path, name) in plot.vectors for name in inner.values())}
    out = {}
    for path, on in found.items():
        names = {n: on[n.lower()] if n.lower() in on else "%s.%s" % (path, inner[n]) if n in inner else "0"
                 for n in nets}
        out[path] = {n: name for n, name in names.items() if plot.voltage(name) is not None}
    return out
