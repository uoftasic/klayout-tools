"""Device maps: which PCell a netlist device becomes, and with which parameters.

One JSON file per PDK in ``maps/``. Each entry:

    "sky130_fd_pr__nfet_01v8": {
        "library": "sky130_magic", "cell": "sky130_fd_pr__nfet_01v8", "kind": "mos",
        "terminals": ["D", "G", "S", "B"],              # the netlist's node order
        "params": {"w": "W / nf", "l": "L", "nf": "nf"},  # PCell parameter: expression
        "count": "m"                                     # copies (the multiplier)
    }

``limits`` {PCell parameter: [smallest, largest]} (um, MIM capacitors) is the range the PDK's cell draws. Magic
draws a size outside it at the nearest one it can, so the import refuses such a device (``size_problem``).

Standard cells (SCH-4) are not listed: a model named after a cell of one of the rule table's ``STDCELLS``
libraries maps to that cell (``pdk.stdcells.entry``).

Expressions use the netlist's parameter names (any case). Lengths (``W``, ``L``
and the names in the file's ``lengths`` list) are converted to um first, so
``W=4`` with ``.option scale=1e-6`` and ``W=4u`` both read as 4; other values are
plain numbers. Unlike a copy-only mapping this can express Magic's per-finger
width (``W / nf``).
"""

import ast
import json
import math
import operator
import os

from klayout_tools.pdk import stdcells

from . import netlist

HERE = os.path.dirname(os.path.abspath(__file__))
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Pow: operator.pow}
_CALLS = {"sqrt": lambda x: max(x, 0.0) ** 0.5, "abs": abs, "min": min, "max": max}


def _eval(expr, names):
    """A small arithmetic expression over ``names``: numbers, + - * / **, and sqrt / abs / min / max."""
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name):
            if n.id.lower() not in names:
                raise KeyError(n.id)
            return names[n.id.lower()]
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _CALLS and not n.keywords:
            return _CALLS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError("unsupported expression: %s" % expr)
    return ev(ast.parse(str(expr), mode="eval"))


class DeviceMap:
    def __init__(self, data):
        self.pdk = data["pdk"]
        self.lengths = {n.lower() for n in data.get("lengths", ["w", "l"])}
        # length unit of a bare value when the netlist has no .option scale (sky130: the models set 1e-6)
        self.netlist_scale = float(data.get("netlist_scale", 1.0))
        self.defaults = {k.lower(): v for k, v in data.get("defaults", {}).items()}
        self.entries = {k.lower(): v for k, v in data["devices"].items()}

    @classmethod
    def load(cls, pdk):
        with open(os.path.join(HERE, "maps", pdk + ".json")) as f:
            return cls(json.load(f))

    def entry(self, model):
        return self.entries.get(model.lower()) or self.stdcell(model)

    def stdcell(self, model):
        """The entry of a standard cell of one of the map's libraries, else None."""
        return stdcells.entry(self.pdk, model)

    def values(self, dev, scale):
        """{name: number} of a netlist device, lengths in um, defaults filled in.
        ``scale``: the netlist's .option scale, or None for the PDK's default."""
        scale = self.netlist_scale if scale is None else scale
        out = {}
        for k, v in dict(self.defaults, **dev.params).items():
            try:
                out[k] = netlist.to_um(v, scale) if k in self.lengths else netlist.si(v)
            except ValueError:
                continue
        return out

    def resolve(self, dev, scale, entry=None):
        """(entry, {pcell param: value}, copies) for a netlist device, or None if unmapped.
        ``entry`` replaces the map's entry (an override); its ``fixed`` values are copied as they are."""
        e = entry or self.entry(dev.model)
        if e is None:
            return None
        vals = self.values(dev, scale)
        params = {}
        for p, expr in e.get("params", {}).items():
            v = _eval(expr, vals)
            params[p] = int(round(v)) if p in e.get("int_params", ["nf", "m", "nx", "ny"]) else round(v, 6)
        params.update(e.get("fixed", {}))
        copies = int(round(_eval(e["count"], vals))) if e.get("count") else 1
        return e, params, max(copies, 1)

    def size_problem(self, e, params, copies, grid=0.005):
        """Why the entry's cell can't draw a device at ``params`` (its ``limits``), else "". A capacitor that is
        too large gets the equal units that replace it in the schematic: LVS compares each unit's size in both
        engines, so the layout can't be split on its own."""
        limits = e.get("limits") or {}
        if all(lo - 1e-6 <= params[p] <= hi + 1e-6 for p, (lo, hi) in limits.items()):
            return ""
        size = " x ".join("%g" % params[p] for p in limits)
        text = "%s um, the cell draws %s um" % (size, " x ".join("%g to %g" % tuple(v) for v in limits.values()))
        if any(params[p] < lo - 1e-6 for p, (lo, _) in limits.items()):
            return text
        units, parts = [], copies * params.get("m", 1)          # m: a cell that holds the copies (DECAP)
        for p, (_, hi) in limits.items():
            n = math.ceil(params[p] / hi - 1e-6)
            units.append("%g" % round(round(params[p] / n / grid) * grid, 6))
            parts *= n
        return "%s; in the schematic, use %d units of %s um" % (text, parts, " x ".join(units))

    def nets(self, dev, e):
        """{terminal: net} of a device, from the entry's node order."""
        return dict(zip(e["terminals"], dev.nodes))
