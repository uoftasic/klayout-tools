"""Cell templates (roadmap TPO-2): a cell's outline, pins, power pads and limits in one YAML file.

    t = template.load("cell.yaml")               # TemplateError lists everything wrong with the file
    cell = template.draw(layout, t)              # the outline, pins and pads in a new cell, and the layout's limits
    template.write_symbol(t, "cell.sym")         # the xschem symbol with the same pins

    python3 -m klayout_tools.schematic.template cell.yaml --gds cell.gds --sym cell.sym

Pins and pads carry a label on their metal's label layer, so a schematic imported into the cell links to them
(``check.port_terminals``). The format is described in docs/guide/schematic.md, Cell templates.
"""

import argparse
import os
import re
import sys
from dataclasses import dataclass, field

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits

FORMAT = 1
EDGES = ("left", "right", "bottom", "top")
# role -> the direction of the symbol's pin. The roles tell what a testbench drives (TPO-5).
ROLES = {"input": "in", "enable": "in", "bias": "in", "output": "out", "inout": "inout", "unused": "inout",
         "supply": "inout", "ground": "inout"}
POWER_ROLES = ("supply", "ground")

_KEYS = {"format", "name", "pdk", "size", "limits", "pins", "power", "matched_arrays", "testbench"}
_PIN_KEYS = {"name", "edge", "at", "layer", "size", "role"}
_POWER_KEYS = {"name", "layer", "box", "role"}
_LIMIT_KEYS = {"top_metal", "forbid"}
_BENCH_KEYS = {"supplies", "inputs", "bias", "active_low", "load", "limits"}
_BENCH_LIMITS = {"supply_current", "disabled_current", "outputs"}
_CELL_NAME = re.compile(r"[A-Za-z_]\w*")
_PIN_NAME = re.compile(r"[A-Za-z_]\w*(\[\d+\])?")


class TemplateError(ValueError):
    def __init__(self, path, problems):
        self.problems = list(problems)
        super().__init__("%s: %s" % (path, "; ".join(self.problems)))


@dataclass
class Shape:
    """A pin or a power pad: its metal and its box (left, bottom, right, top), um. ``edge``: a pin's, else None."""
    name: str
    layer: str
    box: tuple
    role: str
    edge: str = None


@dataclass
class Template:
    name: str
    pdk: str
    size: tuple                                 # (width, height), um; the lower left corner is (0, 0)
    pins: list = field(default_factory=list)
    power: list = field(default_factory=list)
    limits: dict = field(default_factory=dict)  # as ``core.limits.get`` returns them
    matched_arrays: bool = False                # the check wants each matched group in one CC_ARRAY
    testbench: dict = field(default_factory=dict)       # as in the file, its numbers as floats (``_testbench``)
    path: str = None

    @property
    def shapes(self):
        return self.pins + self.power

    @property
    def ports(self):
        """[(name, role)]: the pins, then the power nets, each once."""
        return list(dict((s.name, s.role) for s in self.shapes).items())


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e6


def _numbers(value, n):
    return isinstance(value, (list, tuple)) and len(value) == n and all(_number(v) for v in value)


def _pin_box(edge, at, along, into, w, h):
    if edge in ("left", "right"):
        x0 = 0 if edge == "left" else w - into
        box = (x0, at - along / 2, x0 + into, at + along / 2)
    else:
        y0 = 0 if edge == "bottom" else h - into
        box = (at - along / 2, y0, at + along / 2, y0 + into)
    return tuple(round(v, 6) for v in box)


def _unknown(entry, known, what, problems):
    for key in sorted(set(map(str, entry)) - known):
        problems.append("%s: unknown key %r (have: %s)" % (what, key, ", ".join(sorted(known))))


def from_dict(data, path="template"):
    """The Template in ``data`` (a loaded YAML file). TemplateError with every problem found."""
    if not isinstance(data, dict):
        raise TemplateError(path, ["not a template (a YAML mapping)"])
    problems = []
    _unknown(data, _KEYS, "template", problems)
    if data.get("format") != FORMAT:
        problems.append("format: %r is not supported (this version reads format: %d)" % (data.get("format"), FORMAT))
    if data.get("pdk") not in pdk_rules.NAMES:
        problems.append("pdk: %r is not one of %s" % (data.get("pdk"), ", ".join(pdk_rules.NAMES)))
    name = data.get("name")
    if not isinstance(name, str) or not _CELL_NAME.fullmatch(name):
        problems.append("name: %r is not a cell name (letters, digits and _)" % (name,))
    size = data.get("size")
    if not _numbers(size, 2) or min(size) <= 0:
        problems.append("size: [width, height] in um, both above 0")
    if problems:
        raise TemplateError(path, problems)               # nothing below can be judged without these

    table = pdk_rules.get(data["pdk"])
    t = Template(name, data["pdk"], (float(size[0]), float(size[1])), path=path)
    if not _on_grid(table, t.size):
        problems.append("size: not on the %g um grid" % table.grid)
    t.matched_arrays = data.get("matched_arrays", False)
    if not isinstance(t.matched_arrays, bool):
        problems.append("matched_arrays: true or false")
    t.limits = _limits(data.get("limits"), table, problems)
    for group, known in (("pins", _PIN_KEYS), ("power", _POWER_KEYS)):
        entries = data.get(group) or []
        if not isinstance(entries, list):
            problems.append("%s: not a list" % group)
            continue
        for k, entry in enumerate(entries):
            what = "%s[%d]" % (group, k)
            if not isinstance(entry, dict):
                problems.append("%s: not a mapping" % what)
                continue
            _unknown(entry, known, what, problems)
            shape = _shape(entry, group, what, t, table, problems)
            if shape is not None:
                getattr(t, group).append(shape)
    _names(t, problems)
    _spacing(t, table, problems)
    t.testbench = _testbench(data.get("testbench"), t, problems)
    if problems:
        raise TemplateError(path, problems)
    return t


def _on_grid(table, values):
    return all(abs(v / table.grid - round(v / table.grid)) < 1e-6 for v in values)


def _limits(data, table, problems):
    if data is None:
        return {}
    if not isinstance(data, dict):
        problems.append("limits: not a mapping")
        return {}
    _unknown(data, _LIMIT_KEYS, "limits", problems)
    out = {}
    top, forbid = data.get("top_metal"), data.get("forbid") or []
    if top is not None:
        if top in limits.metals(table):
            out["top_metal"] = top
        else:
            problems.append("limits: top_metal %r is not one of %s" % (top, ", ".join(limits.metals(table))))
    if isinstance(forbid, list) and all(isinstance(n, str) for n in forbid):
        if forbid:
            out["forbid"] = forbid
    else:
        problems.append("limits: forbid is a list of cell names, quoted when they start with *")
    return out


_SUFFIXES = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "": 1}
_VALUE = re.compile(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(meg|[tgkmunpf])?", re.I)


def _spice(value):
    """A number, or text such as ``10u``, as a float; None when it is neither."""
    if _number(value):
        return float(value)
    m = _VALUE.fullmatch(value) if isinstance(value, str) else None
    return float(m[1]) * _SUFFIXES[(m[2] or "").lower()] if m else None


def _testbench(data, t, problems):
    """The ``testbench`` section, what ``sim.testbench`` drives the ports with, its values as floats."""
    if data is None:
        return {}
    if not isinstance(data, dict):
        problems.append("testbench: not a mapping")
        return {}
    _unknown(data, _BENCH_KEYS, "testbench", problems)
    roles, out = dict(t.ports), {}

    def values(section, key, allowed, where, read=_spice, what="a number, such as 0.9 or 10u"):
        entries = section.get(key) or {}
        if not isinstance(entries, dict):
            problems.append("%s: %s is not a mapping" % (where, key))
            return {}
        good = {}
        for name, value in entries.items():
            v = read(value)
            if roles.get(name) not in allowed:
                problems.append("%s: %s: %s is not a pin with the role %s" % (where, key, name, " or ".join(allowed)))
            elif v is None:
                problems.append("%s: %s: %s is not %s" % (where, key, name, what))
            else:
                good[name] = v
        return good

    out["supplies"] = values(data, "supplies", ("supply",), "testbench")
    out["inputs"] = values(data, "inputs", ("input", "inout"), "testbench")
    out["bias"] = values(data, "bias", ("bias",), "testbench")
    problems += ["testbench: supplies: %s is not above 0 V" % n for n, v in out["supplies"].items() if v <= 0]
    low = data.get("active_low") or []
    if not isinstance(low, list) or any(roles.get(n) != "enable" for n in low):
        problems.append("testbench: active_low is a list of pins with the role enable")
        low = []
    out["active_low"] = low
    out["load"] = _spice(data.get("load", 1e-12))
    if out["load"] is None or out["load"] < 0:
        problems.append("testbench: load is a capacitance, such as 1p")
    wanted = data.get("limits") or {}
    if not isinstance(wanted, dict):
        problems.append("testbench: limits: not a mapping")
        wanted = {}
    _unknown(wanted, _BENCH_LIMITS, "testbench: limits", problems)
    out["limits"] = {}
    for key in ("supply_current", "disabled_current"):
        if key in wanted:
            out["limits"][key] = _spice(wanted[key])
            if out["limits"][key] is None or out["limits"][key] <= 0:
                problems.append("testbench: limits: %s is a current above 0, such as 100u" % key)
    if "disabled_current" in wanted and "enable" not in roles.values():
        problems.append("testbench: limits: disabled_current needs a pin with the role enable")
    pair = lambda v: v if _numbers(v, 2) and v[0] < v[1] else None  # noqa: E731
    out["limits"]["outputs"] = values(wanted, "outputs", ("output",), "testbench: limits", pair, "[lowest, highest] in V")
    return out


def _shape(entry, group, what, t, table, problems):
    """The Shape of one entry, or None with what is wrong added to ``problems``."""
    before = len(problems)
    name = entry.get("name")
    if isinstance(name, bool):
        problems.append("%s: YAML reads this name as true or false; put it in quotes" % what)
    elif not isinstance(name, str) or not _PIN_NAME.fullmatch(name):
        problems.append("%s: %r is not a pin name" % (what, name))
    else:
        what = name
    metals = limits.metals(table)
    layer = entry.get("layer")
    if layer not in metals:
        problems.append("%s: layer %r is not one of %s" % (what, layer, ", ".join(metals)))
    elif t.limits.get("top_metal") and metals.index(layer) > metals.index(t.limits["top_metal"]):
        problems.append("%s: %s is above the template's top_metal, %s" % (what, layer, t.limits["top_metal"]))
    roles = [r for r in ROLES if r not in POWER_ROLES] if group == "pins" else list(POWER_ROLES)
    role = entry.get("role", "inout" if group == "pins" else None)
    if role not in roles:
        problems.append("%s: role %r is not one of %s" % (what, role, ", ".join(roles)))
    box = edge = None
    if group == "power":
        box = entry.get("box")
        if not _numbers(box, 4) or box[0] >= box[2] or box[1] >= box[3]:
            problems.append("%s: box is [left, bottom, right, top] in um" % what)
            box = None
    else:
        edge, at, size = entry.get("edge"), entry.get("at"), entry.get("size")
        if edge not in EDGES:
            problems.append("%s: edge %r is not one of %s" % (what, edge, ", ".join(EDGES)))
        if not _number(at):
            problems.append("%s: at is the pin's centre along its edge, in um" % what)
        if not _numbers(size, 2) or min(size) <= 0:
            problems.append("%s: size is [along the edge, into the cell] in um, both above 0" % what)
        if len(problems) == before:
            box = _pin_box(edge, at, size[0], size[1], *t.size)
    if box is not None:
        if min(box[:2]) < 0 or box[2] > t.size[0] or box[3] > t.size[1]:
            problems.append("%s: outside the outline" % what)
        if not _on_grid(table, box):
            problems.append("%s: its box %s is not on the %g um grid" % (what, list(box), table.grid))
    if len(problems) > before:
        return None
    _metal_rules(what, layer, box, table, problems)
    return Shape(name, layer, tuple(float(v) for v in box), role, edge)


def _metal_rules(what, layer, box, table, problems):
    w, h = box[2] - box[0], box[3] - box[1]
    least = table.width_space(layer)[0]
    if min(w, h) < least - 1e-9:
        problems.append("%s: %g um is under %s's minimum width, %g" % (what, min(w, h), layer, least))
    area = table.rules.get(layer + "_area")
    if area is not None and w * h < area.value - 1e-9:
        problems.append("%s: %.4g um2 is under %s's minimum area, %g" % (what, w * h, layer, area.value))
    most = table.rules.get(layer + "_w_max_unslotted")
    if most is not None and min(w, h) > most.value + 1e-9:
        problems.append("%s: %g um is over %s's maximum width without slots, %g" % (what, min(w, h), layer, most.value))


def _names(t, problems):
    pins = [s.name for s in t.pins]
    for name in sorted({n for n in pins if pins.count(n) > 1}):
        problems.append("%s: more than one pin has this name" % name)
    roles = {}
    for s in t.power:
        if s.name in pins:
            problems.append("%s: is both a pin and a power pad" % s.name)
        if roles.setdefault(s.name, s.role) != s.role:
            problems.append("%s: its power pads have different roles" % s.name)


def _spacing(t, table, problems):
    """Shapes of different nets on one metal closer than its spacing, the wide-metal one beside wide metal."""
    for k, a in enumerate(t.shapes):
        for b in t.shapes[k + 1:]:
            if a.layer != b.layer or a.name == b.name:
                continue
            need = table.width_space(a.layer)[1]
            wide = table.rules.get(a.layer + "_s_wide")
            if wide is not None and any(min(s.box[2] - s.box[0], s.box[3] - s.box[1]) >= wide.wide for s in (a, b)):
                need = max(need, wide.value)
            dx = max(a.box[0] - b.box[2], b.box[0] - a.box[2], 0)
            dy = max(a.box[1] - b.box[3], b.box[1] - a.box[3], 0)
            if (dx * dx + dy * dy) ** 0.5 < need - 1e-9:
                problems.append("%s and %s: closer than %s's spacing, %g um" % (a.name, b.name, a.layer, need))


def load(path):
    """The Template in a YAML file. TemplateError with every problem, OSError when it cannot be read."""
    import yaml
    with open(path, encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise TemplateError(path, ["not valid YAML: %s" % e]) from None
    return from_dict(data, path)


def draw(layout, t):
    """A new cell ``t.name`` in ``layout`` with the outline, the pins and the power pads, and the layout's limits
    set. ValueError when the layout has a cell of that name."""
    import klayout.db as db
    if layout.cell(t.name) is not None:
        raise ValueError("the layout already has a cell %s" % t.name)
    table = pdk_rules.get(t.pdk)
    cell = layout.create_cell(t.name)
    cell.shapes(layout.layer(*table.outline)).insert(db.DBox(0, 0, *t.size))
    for s in t.shapes:
        box = db.DBox(*s.box)
        label = table.label[s.layer]
        cell.shapes(layout.layer(*table.layer(s.layer))).insert(box)
        if table.pin[s.layer] != label:                   # as ``route.label_ports``: gf180mcuD has one layer for both
            cell.shapes(layout.layer(*table.pin[s.layer])).insert(box)
        cell.shapes(layout.layer(*label)).insert(db.DText(s.name, box.center().x, box.center().y))
    limits.put(layout, t.limits)
    return cell


def symbol(t):
    """The text of the xschem symbol: inputs on the left, everything else on the right, pins in ``t.ports`` order."""
    left = [n for n, role in t.ports if ROLES[role] == "in"]
    right = [n for n, role in t.ports if ROLES[role] != "in"]
    rows = max(len(left), len(right), 1)
    half = 10 * rows + 10
    out = ["v {xschem version=3.4.8RC file_version=1.3}",
           'K {type=subcircuit\nformat="@name @pinlist @symname"\ntemplate="name=x1"\n}',
           "T {@symname} -60 -6 0 0 0.3 0.3 {}",
           "T {@name} 135 %d 0 0 0.2 0.2 {}" % (-half - 12),
           "P 4 5 130 %d -130 %d -130 %d 130 %d 130 %d {}" % (-half, -half, half, half, -half)]
    for name, role in t.ports:
        on_left = ROLES[role] == "in"
        side = left if on_left else right
        y = 20 * side.index(name) - 10 * (len(side) - 1)
        x = -150 if on_left else 150
        out += ["B 5 %g %g %g %g {name=%s dir=%s}" % (x - 2.5, y - 2.5, x + 2.5, y + 2.5, name, ROLES[role]),
                "L %d %d %d %d %d {}" % (7 if role in POWER_ROLES else 4, min(x, x * 13 // 15), y,
                                         max(x, x * 13 // 15), y),
                "T {%s} %d %d 0 %d 0.2 0.2 {}" % (name, -125 if on_left else 125, y - 4, 0 if on_left else 1)]
    return "\n".join(out) + "\n"


def write_symbol(t, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write(symbol(t))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.schematic.template",
                                 description="Check a cell template, and write its layout and xschem symbol")
    ap.add_argument("template")
    ap.add_argument("--gds", help="write the layout with the outline, pins and pads, and its sidecar with the limits")
    ap.add_argument("--sym", help="write the xschem symbol")
    a = ap.parse_args(argv)
    try:
        t = load(a.template)
    except TemplateError as e:
        print("%s:" % a.template, *e.problems, sep="\n  ", file=sys.stderr)
        return 1
    print("%s: %s, %g x %g um, %d pins, %d power pads" % (t.name, t.pdk, *t.size, len(t.pins), len(t.power)))
    if a.gds:
        import klayout.db as db
        from .session import Session
        layout = db.Layout()
        layout.dbu = 0.001
        draw(layout, t)
        layout.write(a.gds)
        session = Session()
        session.set_limits(layout, pdk_rules.get(t.pdk), t.limits.get("top_metal"), t.limits.get("forbid", ()),
                           os.path.abspath(a.gds))
    if a.sym:
        write_symbol(t, a.sym)
    return 0


if __name__ == "__main__":
    sys.exit(main())
