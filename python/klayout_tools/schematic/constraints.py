"""The constraint file (roadmap MAT-1): what must match, what is symmetric, and how nets are routed.

It sits next to the schematic as ``<design>.constraints.yaml`` (``ota5t.sch`` → ``ota5t.constraints.yaml``),
written by hand or pre-filled by ``detect``, and read by the constraint checker (MAT-2), the power ERC (PWR-5)
and the router's per-net rules (RTE-7). Names are the schematic's (devices as in the netlist, ``XM1``; nets as
wired), compared without case, as SPICE does::

    version: 1
    match:                          # devices that must match
      - name: input_pair
        devices: [XM1, XM2]
        style: common_centroid      # common_centroid | interdigitated | adjacent (the default)
        ratio: [1, 1]               # optional: the intended size ratio
        dummies: true               # optional
    symmetry:                       # mirror-symmetric placement
      - name: core
        axis: vertical              # vertical | horizontal
        pairs: [[XM1, XM2], [XM3, XM4]]
        self: [XM5]                 # devices on the axis
    net_classes:                    # routing rules by net
      power: {nets: [VDD, VSS], width: 1.0, vias: 2}
      inputs: {nets: [VINP, VINN], match_length: 0.05}
    shield:                         # a net shielded by another
      - {net: VOUT, with: VSS, layers: [met2]}

Every entry may have a ``note``. Net-class values: ``width``, ``spacing`` (um), ``vias`` (cuts per via),
``match_length`` (largest relative length difference between the class's nets), ``max_resistance`` (ohm, pad
to devices: ``power.analysis.net``), ``voltage`` (V: the nets' DC level, for the power ERC's SOA check). ``load`` checks the keys, the values and, given the circuit, that every
device and net exists, and reports every problem at once with where it is.

    from klayout_tools.schematic import constraints
    c = constraints.detect(circuit)                     # pre-filled from the netlist
    constraints.save(c, constraints.path_for("ota5t.sch"))
    c = constraints.load(constraints.path_for("ota5t.sch"), circuit)
"""

import os
import re
from dataclasses import dataclass, field

VERSION = 1
SUFFIX = ".constraints.yaml"
STYLES = ("common_centroid", "interdigitated", "adjacent")
AXES = ("vertical", "horizontal")
CLASS_KEYS = {"nets": list, "width": float, "spacing": float, "vias": int, "match_length": float,
              "max_resistance": float, "voltage": float, "note": str}
MOS = re.compile(r"(^|_)[np]fet", re.I)


class ConstraintError(ValueError):
    def __init__(self, path, problems):
        self.problems = problems
        super().__init__("%s:\n  %s" % (path, "\n  ".join(problems)))


@dataclass
class Constraints:
    match: list = field(default_factory=list)
    symmetry: list = field(default_factory=list)
    net_classes: dict = field(default_factory=dict)
    shield: list = field(default_factory=list)
    path: str = None

    def as_dict(self):
        out = {"version": VERSION}
        for key in ("match", "symmetry", "net_classes", "shield"):
            if getattr(self, key):
                out[key] = getattr(self, key)
        return out

    def matched_with(self, device):
        """The match groups ``device`` is in."""
        d = device.upper()
        return [m for m in self.match if d in (x.upper() for x in m["devices"])]

    def net_class(self, net):
        """(class name, rules) of ``net``, or (None, {})."""
        n = net.upper()
        for name, rules in self.net_classes.items():
            if n in (x.upper() for x in rules.get("nets", ())):
                return name, rules
        return None, {}


def path_for(schematic):
    """The constraint file of a schematic (``.sch`` or a SPICE netlist): next to it, ``<stem>.constraints.yaml``."""
    stem, _ = os.path.splitext(schematic)
    return stem + SUFFIX


def for_layout(sidecar, layout_path):
    """The constraint file of a linked layout (from its sidecar's source), or None when there is none."""
    path = place(sidecar, layout_path)
    return path if path and os.path.isfile(path) else None


def place(sidecar, layout_path):
    """Where the constraint file of a linked layout is, or would be; None when the link names no schematic."""
    src = (sidecar.get("source") or {}).get("path")
    if not src:
        return None
    if not os.path.isabs(src) and layout_path:
        src = os.path.join(os.path.dirname(os.path.abspath(layout_path)), src)
    return path_for(src)


# -- checking ------------------------------------------------------------------------------------------------
def _names(circuit):
    devices = {d.name.upper() for d in circuit.devices}
    nets = {p.upper() for p in circuit.ports}
    for d in circuit.devices:
        nets.update(n.upper() for n in d.nodes)
    return devices, nets


def _check(data, circuit):
    problems = []
    devices, nets = _names(circuit) if circuit is not None else (None, None)

    def keys(where, entry, allowed, required=()):
        if not isinstance(entry, dict):
            problems.append("%s: expected a mapping" % where)
            return False
        for k in set(entry) - set(allowed):
            problems.append("%s: unknown key %r (have %s)" % (where, k, ", ".join(sorted(allowed))))
        for k in required:
            if k not in entry:
                problems.append("%s: %s is missing" % (where, k))
        return True

    def names(where, values, known, what, minimum=1):
        if not isinstance(values, list) or len(values) < minimum or not all(isinstance(v, str) for v in values):
            problems.append("%s: expected a list of at least %d %s names" % (where, minimum, what))
            return
        if known is not None:
            missing = [v for v in values if v.upper() not in known]
            if missing:
                problems.append("%s: %s not in the schematic: %s" % (where, what, ", ".join(missing)))

    keys("the file", data, ("version", "match", "symmetry", "net_classes", "shield"))
    if data.get("version", VERSION) != VERSION:
        problems.append("version %r: this klayout-tools reads version %d" % (data.get("version"), VERSION))
    seen = {}
    for i, m in enumerate(data.get("match") or []):
        where = "match[%d]" % i
        if not keys(where, m, ("name", "devices", "style", "ratio", "dummies", "note"), ("devices",)):
            continue
        where = "match %s" % m.get("name", i)
        names(where + " devices", m.get("devices"), devices, "device", 2)
        if m.get("style", "adjacent") not in STYLES:
            problems.append("%s: style %r is not one of %s" % (where, m.get("style"), ", ".join(STYLES)))
        ratio = m.get("ratio")
        if ratio is not None and (not isinstance(ratio, list) or len(ratio) != len(m.get("devices") or [])
                                  or not all(isinstance(r, (int, float)) and r > 0 for r in ratio)):
            problems.append("%s: ratio needs one positive number per device" % where)
        for d in m.get("devices") or []:
            if isinstance(d, str) and d.upper() in seen:
                problems.append("%s: %s is already in match %s" % (where, d, seen[d.upper()]))
            elif isinstance(d, str):
                seen[d.upper()] = m.get("name", i)
    for i, s in enumerate(data.get("symmetry") or []):
        where = "symmetry[%d]" % i
        if not keys(where, s, ("name", "axis", "pairs", "self", "note"), ("pairs",)):
            continue
        where = "symmetry %s" % s.get("name", i)
        if s.get("axis", "vertical") not in AXES:
            problems.append("%s: axis %r is not one of %s" % (where, s.get("axis"), ", ".join(AXES)))
        pairs = s.get("pairs")
        if not isinstance(pairs, list) or not all(isinstance(p, list) and len(p) == 2 for p in pairs):
            problems.append("%s: pairs must be a list of [a, b]" % where)
        else:
            for p in pairs:
                names(where + " pair", p, devices, "device", 2)
        if "self" in s:
            names(where + " self", s["self"], devices, "device")
    classes = data.get("net_classes") or {}
    if not isinstance(classes, dict):
        problems.append("net_classes: expected a mapping of class name to rules")
        classes = {}
    in_class = {}
    for name, rules in classes.items():
        where = "net class %s" % name
        if not keys(where, rules, CLASS_KEYS, ("nets",)):
            continue
        names(where + " nets", rules.get("nets"), nets, "net")
        for k, kind in CLASS_KEYS.items():
            if k in rules and k not in ("nets", "note"):
                v = rules[k]
                low = 0 if k == "voltage" else 1e-12          # a voltage may be 0 (ground); the rest positive
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v < low or (kind is int and v != int(v)):
                    problems.append("%s: %s must be a positive %s" % (where, k, "integer" if kind is int else
                                                                     "number"))
        for n in rules.get("nets") or []:
            if isinstance(n, str):
                if n.upper() in in_class:
                    problems.append("%s: %s is already in class %s" % (where, n, in_class[n.upper()]))
                in_class[n.upper()] = name
    for i, s in enumerate(data.get("shield") or []):
        where = "shield[%d]" % i
        if not keys(where, s, ("net", "with", "layers", "note"), ("net", "with")):
            continue
        names(where, [s.get("net"), s.get("with")], nets, "net", 2)
        if "layers" in s and (not isinstance(s["layers"], list) or not all(isinstance(x, str) for x in s["layers"])):
            problems.append("%s: layers must be a list of layer names" % where)
    return problems


def from_dict(data, circuit=None, path=None):
    """Constraints from the file's content, checked (``ConstraintError`` lists every problem)."""
    data = data or {}
    problems = _check(data, circuit)
    if problems:
        raise ConstraintError(path or "constraints", problems)
    return Constraints(list(data.get("match") or []), list(data.get("symmetry") or []),
                       dict(data.get("net_classes") or {}), list(data.get("shield") or []), path)


def load(path, circuit=None):
    import yaml
    with open(path) as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ConstraintError(path, ["not valid YAML: %s" % e]) from None
    return from_dict(data, circuit, path)


def dumps(c, header=None):
    import yaml
    text = yaml.safe_dump(c.as_dict(), sort_keys=False, default_flow_style=None, width=110)
    lines = ["# Constraints (klayout-tools MAT-1): docs/guide/constraints.md"]
    if header:
        lines += ["# " + h for h in header.splitlines()]
    return "\n".join(lines) + "\n" + text


def with_net_classes(text, classes):
    """The constraint file ``text`` with ``classes`` ({name: rules}) as its net classes. Everything else stays as it is
    written, comments too, and so does each class that doesn't change. ``ConstraintError`` if the text isn't a
    constraint file or the classes have mistakes."""
    import yaml

    def read(source):
        try:
            return yaml.safe_load(source) or {}
        except yaml.YAMLError as e:
            raise ConstraintError("constraints", ["not valid YAML: %s" % e]) from None
    data = read(text)
    from_dict(data)
    have = data.get("net_classes") or {}
    want = dict(data, net_classes=classes)
    if not classes:
        del want["net_classes"]
    from_dict(want)
    if classes == have:
        return text
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"

    def key_lines(pattern, first, last):
        return [i for i in range(first, last) if re.match(pattern, lines[i])]
    tops = key_lines(r"[^\s#]", 0, len(lines))
    at = next((i for i in tops if re.match(r"""["']?net_classes["']?\s*:""", lines[i])), None)
    end = len(lines) if at is None else next((i for i in tops if i > at), len(lines))
    while at is not None and end > at + 1 and re.match(r"\s*$|#", lines[end - 1]):
        end -= 1                                    # what stands before the next key belongs to it
    kept = {}
    if at is not None and have and re.match(r"[^#]*:\s*(#.*)?$", lines[at]):       # one class after the other
        indent = next((re.match(r"\s+", lines[i]).group() for i in range(at + 1, end)
                       if re.match(r"\s+[^\s#]", lines[i])), None)
        starts = key_lines(re.escape(indent or "") + r"[^\s#]", at + 1, end) if indent else []
        if len(starts) == len(have):
            begin = at + 1
            for name, i, j in zip(have, starts, starts[1:] + [end]):
                while j < end and re.match(r"\s*(#|$)", lines[j - 1]) and j - 1 > i:
                    j -= 1                          # a comment above the next class is that one's
                kept[name] = "".join(lines[begin:j])
                begin = j
    block = ["net_classes:\n"] if at is None or not kept else [lines[at]]
    pad = re.match(r"\s*", kept[next(iter(kept))].split("\n")[-2]).group() if kept else "  "
    for name, rules in classes.items():
        if name in kept and have[name] == rules:
            block.append(kept[name])
        else:
            one = yaml.safe_dump({name: rules}, default_flow_style=True, sort_keys=False, width=float("inf"))
            block.append("%s%s\n" % (pad, one.strip()[1:-1]))      # name: {nets: [...], width: ...}
    if not classes:
        block = []
    out = "".join(lines[:at] + block + lines[end:]) if at is not None else "".join(lines + block)
    if read(out) != want:                           # written in a way this doesn't know: nothing is risked
        raise ConstraintError("constraints", ["the net classes can't be changed here: edit the file by hand"])
    return out


def save(c, path, header=None):
    with open(path, "w") as f:
        f.write(dumps(c, header))
    c.path = path
    return path


# -- detection -------------------------------------------------------------------------------------------------
def _size(d):
    """(w, l, nf, m) of a MOS as numbers where they are numbers, else as written."""
    from .netlist import si
    out = []
    for k, default in (("w", None), ("l", None), ("nf", "1"), ("m", "1")):
        v = d.params.get(k, default)
        try:
            out.append(si(v) if v is not None else None)
        except (ValueError, TypeError):
            out.append(v)
    return tuple(out)


def _weight(d):
    """W·m/L: a schematic MOS's W is its total width (nf only splits it)."""
    w, l, nf, m = _size(d)
    try:
        return w * m / l
    except (TypeError, ZeroDivisionError):
        return None


def detect(circuit):
    """Constraints pre-filled from a flat circuit:

    * **differential pairs:** two MOS of the same model and size, sources on one net, gates and drains on
      different nets: matched in a common centroid, and a symmetric pair;
    * **current mirrors:** MOS of one model with gates and sources on one net, one of them diode-connected:
      matched (common centroid when equal, interdigitated with their size ratio otherwise); a mirror of two
      equal devices is a symmetric pair too;
    * **the tail:** a device whose drain is a differential pair's common source sits on the axis;
    * **power nets:** the nets the MOS bodies are on, in a class ``power``; the pairs' gate nets in ``inputs``.

    Each entry's ``note`` says why it was found. It is a first draft to edit, not a substitute for it."""
    mos = [d for d in circuit.devices if MOS.search(d.model or "") and len(d.nodes) >= 4]
    c = Constraints()
    used = set()
    pairs, tails = [], []
    for i, a in enumerate(mos):
        for b in mos[i + 1:]:
            if a.name in used or b.name in used:
                continue
            da, ga, sa, ba = a.nodes[:4]
            db_, gb, sb, bb = b.nodes[:4]
            if (a.model == b.model and _size(a) == _size(b) and sa == sb and ba == bb and ga != gb and da != db_
                    and sa not in (ga, gb)):
                pairs.append((a, b))
                used.update((a.name, b.name))
                c.match.append({"name": "pair_%s_%s" % (ga.lower(), gb.lower()), "devices": [a.name, b.name],
                                "style": "common_centroid",
                                "note": "detected: differential pair, sources on %s" % sa})
                tails += [d.name for d in mos if d.nodes[0] == sa and d.name not in (a.name, b.name)]
    groups = {}
    for d in mos:
        if d.name in used:
            continue
        groups.setdefault((d.model, d.nodes[1], d.nodes[2]), []).append(d)
    mirrors = []
    for (model, gate, source), ds in groups.items():
        if len(ds) < 2 or not any(d.nodes[0] == d.nodes[1] for d in ds):
            continue
        weights = [_weight(d) for d in ds]
        equal = len({_size(d) for d in ds}) == 1
        entry = {"name": "mirror_%s" % gate.lower(), "devices": [d.name for d in ds],
                 "style": "common_centroid" if equal else "interdigitated",
                 "note": "detected: current mirror, gates on %s, sources on %s" % (gate, source)}
        if not equal and all(w for w in weights):
            base = min(weights)
            entry["ratio"] = [round(w / base, 3) for w in weights]
        c.match.append(entry)
        used.update(d.name for d in ds)
        if equal and len(ds) == 2:
            mirrors.append((ds[0], ds[1]))
    sym = [[a.name, b.name] for a, b in pairs + mirrors]
    if sym:
        entry = {"name": "core", "axis": "vertical", "pairs": sym,
                 "note": "detected: the differential pairs and two-device mirrors"}
        if tails:
            entry["self"] = sorted(set(tails))
        c.symmetry.append(entry)
    power = []
    for d in mos:
        if d.nodes[3] not in power:
            power.append(d.nodes[3])
    if power:
        c.net_classes["power"] = {"nets": power, "note": "detected: the nets the transistor bodies are on"}
    inputs = []
    for a, b in pairs:
        for n in (a.nodes[1], b.nodes[1]):
            if n not in inputs and n not in power:
                inputs.append(n)
    if inputs:
        c.net_classes["inputs"] = {"nets": inputs, "note": "detected: the differential pairs' gates"}
    return c


# -- command line ----------------------------------------------------------------------------------------------
def circuit_of(schematic, pdk="sky130A", top=None, work=None):
    """The schematic's own circuit (its subcircuit instances kept as instances: constraints are per schematic,
    in its own names). An xschem ``.sch`` is netlisted first."""
    import tempfile
    from . import netlist, xschem
    src = schematic
    if xschem.is_schematic(schematic):
        src = xschem.netlist(schematic, pdk, work or tempfile.mkdtemp(prefix="kt_constraints_"))
    if top is None:
        top = os.path.splitext(os.path.basename(schematic))[0]
    try:
        return netlist.read_file(src, top, flat=False)
    except (KeyError, ValueError):
        return netlist.read_file(src, None, flat=False)


def main(argv=None):
    """python3 -m klayout_tools.schematic.constraints {detect,check} SCHEMATIC [--write] [--force] [--pdk P]

    detect: print the constraints found in the schematic (with --write, write them next to it as
    <stem>.constraints.yaml; an existing file is kept unless --force). check: read that file and check it
    against the schematic."""
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.schematic.constraints")
    ap.add_argument("action", choices=("detect", "check"))
    ap.add_argument("schematic")
    ap.add_argument("--pdk", default="sky130A")
    ap.add_argument("--top")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    circuit = circuit_of(a.schematic, a.pdk, a.top)
    path = path_for(a.schematic)
    if a.action == "check":
        try:
            c = load(path, circuit)
        except (OSError, ConstraintError) as e:
            print("error: %s" % e, file=sys.stderr)
            return 1
        print("%s: %d match groups, %d symmetry groups, %d net classes, %d shields: fine" % (
            path, len(c.match), len(c.symmetry), len(c.net_classes), len(c.shield)))
        return 0
    c = detect(circuit)
    text = dumps(c, "Pre-filled from %s by detection: check every entry." % os.path.basename(a.schematic))
    if not a.write:
        print(text, end="")
        return 0
    if os.path.exists(path) and not a.force:
        print("error: %s exists (--force replaces it)" % path, file=sys.stderr)
        return 1
    with open(path, "w") as f:
        f.write(text)
    print(path)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
