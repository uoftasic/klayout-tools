"""Read the top subcircuit of a SPICE netlist as xschem writes it (LVS mode).

Only what schematic-driven layout needs: the ports and, per device line
(``X``/``M``/``R``/``C`` elements), its name, nodes, model and parameters. Values
are kept as written; ``to_um`` turns a value into micrometres given the
netlist's length unit (sky130 netlists write W=4 meaning 4 um through
``.option scale=1e-6``; gf180 netlists write W=4u).
"""

import re
from dataclasses import dataclass, field

_SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15,
           "a": 1e-18}
_NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|[tgkmunpfa])?[a-z]*$", re.I)


def si(value):
    """A SPICE number as a float (``4u`` -> 4e-6, ``2.5`` -> 2.5); ValueError otherwise."""
    m = _NUM.match(str(value).strip())
    if not m:
        raise ValueError("not a number: %r" % value)
    return float(m.group(1)) * _SUFFIX.get((m.group(2) or "").lower(), 1.0)


def has_suffix(value):
    m = _NUM.match(str(value).strip())
    return bool(m and m.group(2))


def to_um(value, scale=1e-6):
    """A length in um: a value with a suffix is SI (``4u``); a bare value is in
    units of ``scale`` metres (the netlist's ``.option scale``, 1e-6 on sky130)."""
    v = si(value)
    return v * 1e6 if has_suffix(value) else v * scale * 1e6


@dataclass
class Device:
    name: str            # as in the netlist, with its element letter: XM1, M1, XR3
    model: str
    nodes: list
    params: dict = field(default_factory=dict)   # lower-case names, values as written


@dataclass
class Circuit:
    name: str
    ports: list
    devices: list
    scale: float = None         # .option scale, None when the netlist sets none


def _lines(text):
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("*"):
            continue
        line = line.split(" $ ")[0].split(";")[0].rstrip()
        if line.startswith("+") and out:
            out[-1] += " " + line[1:].strip()
        else:
            out.append(line)
    return out


def read(text, top=None):
    """The subcircuit ``top`` (default: the last one) of a netlist."""
    scale = None
    circuits, cur = [], None
    for line in _lines(text):
        low = line.lower()
        if low.startswith(".option"):
            m = re.search(r"\bscale\s*=\s*(\S+)", low)
            if m:
                scale = si(m.group(1))
            continue
        if low.startswith(".subckt"):
            tok = line.split()
            cur = Circuit(tok[1], [t for t in tok[2:] if "=" not in t], [])
            circuits.append(cur)
            continue
        if low.startswith(".ends"):
            cur = None
            continue
        if cur is None or line.startswith("."):
            continue
        tok = line.split()
        params = {}
        pos = []
        for t in tok[1:]:
            if "=" in t:
                k, v = t.split("=", 1)
                params[k.lower()] = v
            else:
                pos.append(t)
        kind = tok[0][0].upper()
        if kind in "XM":
            model, nodes = pos[-1], pos[:-1]
        elif kind in "RC" and len(pos) >= 3 and not _NUM.match(pos[2]):
            model, nodes = pos[2], pos[:2]
        else:
            model, nodes = kind, pos[:2]
        cur.devices.append(Device(tok[0], model, nodes, params))
    if not circuits:
        raise ValueError("no .subckt in the netlist")
    c = next((c for c in circuits if c.name.lower() == top.lower()), None) if top else circuits[-1]
    if c is None:
        raise ValueError("no subcircuit %r (have: %s)" % (top, ", ".join(x.name for x in circuits)))
    c.scale = scale
    return c


def read_file(path, top=None):
    with open(path) as f:
        return read(f.read(), top)
