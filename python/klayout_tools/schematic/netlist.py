"""Read the top subcircuit of a SPICE netlist as xschem writes it (LVS mode).

Only what schematic-driven layout needs: the ports and, per device line
(``X``/``M``/``R``/``C``/``D``/``Q`` elements), its name, nodes, model and
parameters. Values are kept as written; ``to_um`` turns a value into
micrometres given the netlist's length unit (sky130 netlists write W=4 meaning
4 um through ``.option scale=1e-6``; gf180 netlists write W=4u). A quoted value
is an expression over SPICE numbers (gf180's diodes: ``area='1u * 1u '``);
``si`` evaluates it.

``.param`` lines are read: at file level they are global, inside a subcircuit they are local to it (xschem's
parameter symbol writes one there), and device values over them are substituted like a subcircuit's defaults.
``read_file`` follows ``.include`` (and ``.inc``) files, relative to the including file; their subcircuits come
after the file's own, so they never become the default top.

CDL (as Virtuoso or Calibre write it) reads too: the ``/`` before an instance's subcircuit name, a ``$[model]``
on a resistor or capacitor, ``$name=value`` device values (layout positions ``$X``, ``$Y``, ``$T``, ``$D`` are
dropped), and ``*.PININFO`` / ``*.SCALE`` lines, which are comments here.
"""

import os

import re
from dataclasses import dataclass, field

_SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15,
           "a": 1e-18, "mil": 25.4e-6}
_NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|[tgkmunpfa])?[a-z]*$", re.I)


_TOKEN = re.compile(r"(?<![\w.])((?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|[tgkmunpfa])?[a-z]*", re.I)
_QUOTES = "'\"{"


def _quoted(value):
    v = str(value).strip()
    return len(v) >= 2 and v[0] in _QUOTES and v[-1] in "'\"}"


def si(value):
    """A SPICE number as a float (``4u`` -> 4e-6, ``2.5`` -> 2.5, ``1mil`` -> 25.4e-6), or a quoted expression over
    such numbers (``'2*1u + 2*1u'``); ValueError otherwise (a division by zero included)."""
    v = str(value).strip()
    if _quoted(v):
        from .devmap import _eval
        expr = _TOKEN.sub(lambda m: repr(float(m.group(1)) * _SUFFIX.get((m.group(2) or "").lower(), 1.0)),
                          v[1:-1])
        try:
            return float(_eval(expr, {}))
        except (KeyError, SyntaxError, ZeroDivisionError, TypeError, OverflowError) as e:
            raise ValueError("not a number: %r (%s: %s)" % (value, type(e).__name__, e))
    m = _NUM.match(v)
    if not m:
        raise ValueError("not a number: %r" % value)
    return float(m.group(1)) * _SUFFIX.get((m.group(2) or "").lower(), 1.0)


def has_suffix(value):
    v = str(value).strip()
    if _quoted(v):
        return any(m.group(2) for m in _TOKEN.finditer(v[1:-1]))
    m = _NUM.match(v)
    return bool(m and m.group(2))


def _split(line):
    """Whitespace-separated tokens, a quoted value (``area='1u * 1u '``) kept whole."""
    out, cur, quote = [], "", None
    for ch in line:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in "'\"":
            cur += ch
            quote = ch
        elif ch == "{":
            cur += ch
            quote = "}"
        elif ch.isspace():
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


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
    block: bool = False                           # an instance of a block kept as a layout cell (flatten keep=)


@dataclass
class Circuit:
    name: str
    ports: list
    devices: list
    scale: float = None         # .option scale, None when the netlist sets none
    params: dict = field(default_factory=dict)     # the .subckt line's defaults (lower-case names, as written)
    local: dict = field(default_factory=dict)      # .param lines inside the subcircuit (lower-case, as written)
    hierarchy: dict = field(default_factory=dict)  # after flatten: instance path -> block (subcircuit) name
    flattened: dict = field(default_factory=dict)  # after flatten with keep=: path -> why it was not kept


class HierarchyError(ValueError):
    pass


MAX_DEPTH = 32
_IDENT = re.compile(r"(?<![\w.])([A-Za-z_]\w*)")


def _bare(value):
    """A value without its quotes or braces (``'WN/2'``, ``{WN*2}``)."""
    v = str(value).strip()
    return v[1:-1].strip() if len(v) >= 2 and v[0] in "'\"{" and v[-1] in "'\"}" else v


def subst(value, scope):
    """``value`` with the names of ``scope`` ({lower-case name: value as written}) put in: a bare name becomes
    that value as written (``W=WN`` with ``WN=1u`` is ``1u``); an expression over names becomes a quoted
    expression (``'(1u)*2'``), which ``si`` evaluates keeping the units. Names not in scope stay."""
    inner = _bare(value)
    if inner.lower() in scope:
        return scope[inner.lower()]
    found = [m.group(1) for m in _IDENT.finditer(inner) if m.group(1).lower() in scope]
    if not found:
        return value
    return "'%s'" % _IDENT.sub(lambda m: "(%s)" % _bare(scope[m.group(1).lower()])
                               if m.group(1).lower() in scope else m.group(1), inner)


_PARAM = re.compile(r"([A-Za-z_]\w*)\s*=\s*('[^']*'|\{[^}]*\}|\"[^\"]*\"|\S+)")


def _param_line(line):
    """{lower-case name: value as written} of a ``.param`` line (``.param a=1 b = 'a*2'``)."""
    parts = line.split(None, 1)          # ".param" then the rest, after a space or a tab
    return {k.lower(): v for k, v in _PARAM.findall(parts[1] if len(parts) > 1 else "")}


def scope_of(outer, defaults, local=None):
    """The parameter scope inside a subcircuit: ``outer`` (global ``.param`` values), its ``defaults`` (the
    .subckt line's, overlaid by an instance's, already resolved), then its own ``.param`` lines, each resolved
    against what comes before it."""
    scope = dict(outer)
    for k, v in defaults.items():
        scope[k] = subst(v, scope)
    for k, v in (local or {}).items():
        scope[k] = subst(v, scope)
    return scope


def flatten(circuits, top, globals_=(), keep=None, params=None):
    """``top`` with every instance of a subcircuit of ``circuits`` expanded into it, recursively: devices named by
    instance path (``x2/XM1``, ``x3/x1/XM1``; copies of an instance with ``m=2`` as ``x1#1/...``), a block's port
    nets joined to the parent's nets, its other nets named by path (``x2/n1``), node 0 and ``globals_`` kept
    global; parameters per instance: the block's defaults overlaid by the instance's values, substituted into
    the devices' (``subst``), over the global ``params`` and each block's local ``.param`` values.
    ``hierarchy`` maps each instance path to its block.

    ``keep(path, block, params)`` decides per instance whether it stays an instance (a ``Device`` with
    ``block`` set, model the block's name, parameters as the instance sees them): True keeps it, a string is
    the reason it is flattened (in ``flattened``), None/False flattens it without a word."""
    by = {c.name.lower(): c for c in circuits}
    glob = {g.lower() for g in globals_} | {"0"}
    out = Circuit(top.name, list(top.ports), [], top.scale, dict(top.params))

    def expand(c, prefix, netmap, scope, stack):
        if len(stack) > MAX_DEPTH:
            raise HierarchyError("hierarchy deeper than %d levels at %s" % (MAX_DEPTH, prefix.rstrip("/")))

        def net(n):
            if n.lower() in netmap:                 # a port: SPICE names are case-insensitive
                return netmap[n.lower()]
            return n if n.lower() in glob or not prefix else prefix + n

        for d in c.devices:
            block = by.get(d.model.lower()) if d.name[:1].upper() == "X" and "verilog" not in d.params else None
            if block is None:
                params = {k: subst(v, scope) for k, v in d.params.items()}
                out.devices.append(Device(prefix + d.name, d.model, [net(n) for n in d.nodes], params))
                continue
            if block.name.lower() in stack:
                raise HierarchyError("%s instantiates itself (%s)" % (block.name, " > ".join(stack + [block.name])))
            if len(d.nodes) != len(block.ports):
                raise HierarchyError("%s%s: %d nodes for %s's %d ports" % (prefix, d.name, len(d.nodes),
                                                                          block.name, len(block.ports)))
            values = {k: subst(v, scope) for k, v in d.params.items()}
            copies = values.pop("m", "1")
            try:
                copies = max(int(round(si(copies))), 1)
            except ValueError:
                raise HierarchyError("%s%s: m=%s is not a number" % (prefix, d.name, copies))
            inner = {k: subst(v, gparams) for k, v in block.params.items()}
            inner.update(values)
            block_scope = scope_of(gparams, inner, block.local)
            for k in range(copies):
                path = prefix + d.name + ("#%d" % (k + 1) if copies > 1 else "")
                out.hierarchy[path] = block.name
                verdict = keep(path, block.name, inner) if keep else None
                if verdict is True:
                    out.devices.append(Device(path, block.name, [net(n) for n in d.nodes], dict(inner), True))
                    continue
                if verdict:
                    out.flattened[path] = verdict
                expand(block, path + "/", {p.lower(): net(n) for p, n in zip(block.ports, d.nodes)}, block_scope,
                       stack + [block.name.lower()])

    gparams = dict(params or {})
    expand(top, "", {}, scope_of(gparams, top.params, top.local), [top.name.lower()])
    return out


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


_CDL_DROP = {"x", "y", "t", "d", "flip", "pins"}
_CDL_T = re.compile(r"\$T=\S+(?:\s+-?[\d.]+){0,3}", re.I)    # a placement: $T=x y angle mirror


def read(text, top=None, flat=True, keep=None):
    """The subcircuit ``top`` of a netlist; by default the root: the one no other subcircuit of the file
    instantiates, the first of several (xschem writes its top first and the blocks after it; Magic's extraction
    writes the top last). With ``flat`` (the default) the instances of the file's other subcircuits are expanded
    into it (``flatten``; ``keep`` passed on)."""
    scale = None
    globals_ = []
    gparams = {}
    circuits, cur = [], None
    for line in _lines(text):
        low = line.lower()
        if low.startswith(".param"):
            got = _param_line(line)
            if cur is None:
                for k, v in got.items():
                    gparams[k] = subst(v, gparams)
            else:
                cur.local.update(got)
            continue
        if low.startswith(".option"):
            m = re.search(r"\bscale\s*=\s*(\S+)", low)
            if m:
                scale = si(m.group(1))
            continue
        if low.startswith(".global"):
            globals_.extend(line.split()[1:])
            continue
        if low.startswith(".subckt"):
            tok = _split(line)
            ports = [t for t in tok[2:] if "=" not in t and t.lower() != "params:"]
            defaults = {t.split("=", 1)[0].lower(): t.split("=", 1)[1] for t in tok[2:] if "=" in t}
            cur = Circuit(tok[1], ports, [], params=defaults)
            circuits.append(cur)
            continue
        if low.startswith(".ends"):
            cur = None
            continue
        if cur is None or line.startswith("."):
            continue
        tok = _split(_CDL_T.sub("", line))
        params = {}
        pos = []
        cdl_model = None
        for t in tok[1:]:
            if t == "/":                                   # CDL: X1 a b / inv
                continue
            if t.startswith("$[") and t.endswith("]"):     # CDL: R1 a b $[rmodel]
                cdl_model = t[2:-1]
                continue
            if t.startswith("$"):                          # CDL: $W=1u, $SUB=VSS; $X/$Y/$T/$D are positions
                k, _, v = t[1:].partition("=")
                if v and k.lower() not in _CDL_DROP:
                    params[k.lower()] = v
                continue
            if "=" in t:
                k, v = t.split("=", 1)
                params[k.lower()] = v
            else:
                pos.append(t)
        kind = tok[0][0].upper()
        if cdl_model and kind in "RCD":
            model, nodes = cdl_model, [p for p in pos if not _NUM.match(p)][:2] if kind != "D" else pos[:2]
            if kind in "RC" and "sub" in params:          # CDL's $SUB=: the body, a resistor's third terminal
                nodes.append(params.pop("sub"))
        elif kind in "XMQ":
            model, nodes = pos[-1], pos[:-1]
        elif kind == "D" and len(pos) >= 3:
            model, nodes = pos[2], pos[:2]
        elif kind in "RC" and len(pos) >= 3 and not _NUM.match(pos[2]):
            model, nodes = pos[2], pos[:2]
        else:
            model, nodes = kind, pos[:2]
        cur.devices.append(Device(tok[0], model, nodes, params))
    if not circuits:
        raise ValueError("no .subckt in the netlist")
    c = next((c for c in circuits if c.name.lower() == top.lower()), None) if top else roots(circuits)[0]
    if c is None:
        raise ValueError("no subcircuit %r (have: %s)" % (top, ", ".join(x.name for x in circuits)))
    c.scale = scale
    if flat and any(d.name[:1].upper() == "X" and d.model.lower() in {x.name.lower() for x in circuits}
                    for d in c.devices):
        c = flatten(circuits, c, globals_, keep, gparams)
    elif c.params or c.local or gparams:   # the top's own defaults, .param values and globals in its devices' values
        scope = scope_of(gparams, c.params, c.local)
        for d in c.devices:
            d.params = {k: subst(v, scope) for k, v in d.params.items()}
    c.subckts = {x.name.lower(): x for x in circuits}      # every subcircuit of the file, as read
    return c


def roots(circuits):
    """The subcircuits no other one instantiates, in file order; all of them if every one is instantiated."""
    used = {d.model.lower() for c in circuits for d in c.devices
            if d.name[:1].upper() == "X" and "verilog" not in d.params}
    return [c for c in circuits if c.name.lower() not in used] or list(circuits)


_INCLUDE = re.compile(r"^\s*\.inc(?:lude)?\s+(\S+)", re.I)


def _with_includes(path, stack=()):
    """The text of ``path`` without its ``.include`` lines, then the included files' texts (recursively)."""
    real = os.path.realpath(path)
    if real in stack:
        raise ValueError("%s includes itself (%s)" % (path, " > ".join(stack + (real,))))
    with open(path) as f:
        text = f.read()
    own, included = [], []
    for line in text.splitlines():
        m = _INCLUDE.match(line)
        if m is None:
            own.append(line)
            continue
        name = m.group(1).strip("'\"")
        inc = name if os.path.isabs(name) else os.path.join(os.path.dirname(os.path.abspath(path)), name)
        if not os.path.isfile(inc):
            raise ValueError("%s: .include %s: no such file" % (path, name))
        included.append(_with_includes(inc, stack + (real,)))
    return "\n".join(own + included)


def read_file(path, top=None, flat=True, keep=None):
    return read(_with_includes(path), top, flat, keep)
