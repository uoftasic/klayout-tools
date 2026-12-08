"""The PDK's standard-cell libraries as files (SCH-4): which netlist models are standard cells, their ports, their
SPICE definitions and their sizes. KLayout-free; ``schematic.stdcells`` places the cells, ``verify.signoff``
gives LVS their definitions.

The libraries are the rule table's ``STDCELLS`` ({cell-name prefix: {"library", "tap", "endcap", "lu_rule"}}),
read from ``$PDK_ROOT/<pdk>/libs.ref/<library>/`` (``spice/``, ``lef/``, ``techlef/``, ``gds/``).
"""

import os
import re

from klayout_tools.core import pdk as core_pdk

MARK = "* standard cells (klayout_tools.pdk.stdcells)"     # the comment before the definitions with_definitions adds
_PORTS = {}        # spice path -> {cell name (lower case): (cell name, [ports])}; ("texts", path) -> definitions


def libraries(pdk):
    """{cell-name prefix: library settings} of a PDK ({} for a PDK without a table)."""
    from . import NAMES, get
    return get(pdk).stdcells if pdk in NAMES else {}


def library_of(pdk, name):
    """The settings of the library whose cells are named like ``name`` (its ``library`` among them), or None."""
    low = name.lower()
    return next((lib for prefix, lib in libraries(pdk).items() if low.startswith(prefix.lower())), None)


def library_folder(pdk, library):
    return os.path.join(core_pdk.root(), pdk, "libs.ref", library)


def spice_path(pdk, library):
    return os.path.join(library_folder(pdk, library), "spice", library + ".spice")


def gds_path(pdk, library):
    return os.path.join(library_folder(pdk, library), "gds", library + ".gds")


_SUBCKT = re.compile(r"^\s*\.subckt\s+(\S+)(.*)$", re.I)


def read_ports(path):
    """{cell name (lower case): (cell name, [ports])} of every ``.subckt`` in a SPICE file (continuation lines
    joined, parameters ``k=v`` left out)."""
    if path in _PORTS:
        return _PORTS[path]
    out = {}
    with open(path) as f:
        lines = f.read().splitlines()
    i = 0
    while i < len(lines):
        m = _SUBCKT.match(lines[i])
        i += 1
        if m is None:
            continue
        rest = m.group(2)
        while i < len(lines) and lines[i].startswith("+"):
            rest += " " + lines[i][1:]
            i += 1
        ports = [t for t in rest.split() if "=" not in t]
        out[m.group(1).lower()] = (m.group(1), ports)
    _PORTS[path] = out
    return out


def entry(pdk, model):
    """The device-map entry of a standard cell (``kind`` "stdcell", no parameters, one instance), or None when
    ``model`` is not a cell of one of the PDK's libraries or the PDK does not have it installed."""
    lib = library_of(pdk, model)
    if lib is None:
        return None
    path = spice_path(pdk, lib["library"])
    if not os.path.isfile(path):
        return None
    got = read_ports(path).get(model.lower())
    if got is None:
        return None
    return {"library": lib["library"], "cell": got[0], "kind": "stdcell", "terminals": list(got[1]), "params": {}}


_LEF = {}          # (pdk, library) -> ({cell name: (width, height)}, (site width, row height))


def lef(pdk, library):
    """({cell name: (width, height) um}, (site width, row height)) from the library's LEF and tech LEF: each
    MACRO's SIZE, and the SITE most of the cells use."""
    key = (pdk, library)
    if key in _LEF:
        return _LEF[key]
    folder = library_folder(pdk, library)
    sizes, used = {}, {}
    with open(os.path.join(folder, "lef", library + ".lef")) as f:
        name = None
        for line in f:
            tok = line.split()
            if not tok:
                continue
            if tok[0] == "MACRO":
                name = tok[1]
            elif name and tok[0] == "SIZE" and len(tok) >= 4:
                sizes[name] = (float(tok[1]), float(tok[3]))
            elif name and tok[0] == "SITE":
                used[tok[1].rstrip(";")] = used.get(tok[1].rstrip(";"), 0) + 1
            elif name and tok[0] == "END" and len(tok) > 1 and tok[1] == name:
                name = None
    sites = {}
    tech = os.path.join(folder, "techlef")
    for fn in sorted(os.listdir(tech)) if os.path.isdir(tech) else ():
        with open(os.path.join(tech, fn)) as f:
            site = None
            for line in f:
                tok = line.split()
                if tok[:1] == ["SITE"]:
                    site = tok[1]
                elif site and tok[:1] == ["SIZE"] and site not in sites:
                    sites[site] = (float(tok[1]), float(tok[3]))
                elif tok[:1] == ["END"]:
                    site = None
    common = max((s for s in used if s in sites), key=lambda s: used[s], default=None)
    if common is None:
        raise RuntimeError("standard-cell library %s: no SITE size in %s" % (library, tech))
    _LEF[key] = (sizes, sites[common])
    return _LEF[key]


def subckt_texts(path):
    """{cell name (lower case): its ``.subckt`` ... ``.ends`` text} of a SPICE file."""
    key = ("texts", path)
    if key in _PORTS:
        return _PORTS[key]
    out, cur, name = {}, None, None
    with open(path) as f:
        for line in f:
            low = line.lstrip().lower()
            if low.startswith(".subckt"):
                name, cur = line.split()[1].lower(), [line]
            elif cur is not None:
                cur.append(line)
                if low.startswith(".ends"):
                    out[name] = "".join(cur)
                    cur = None
    _PORTS[key] = out
    return out


def _models(text):
    """(subcircuits defined, models of the X lines) of a SPICE text, continuation lines joined, lower case."""
    joined = []
    for line in text.splitlines():
        if line.startswith("+") and joined:
            joined[-1] += " " + line[1:]
        else:
            joined.append(line)
    defined, used = set(), set()
    for line in joined:
        tok = line.split()
        if not tok:
            continue
        if tok[0].lower() == ".subckt" and len(tok) > 1:
            defined.add(tok[1].lower())
        elif tok[0][:1] in "xX":
            pos = [t for t in tok[1:] if "=" not in t]
            if pos:
                used.add(pos[-1].lower())
    return defined, used


def with_definitions(text, pdk):
    """``text`` (a SPICE netlist) with the ``.subckt`` definitions of the standard cells it instantiates but does
    not define appended, from their libraries' SPICE (and those of the cells they use in turn), for LVS: the
    layout holds the cells, so both engines need their transistors on the schematic side too. ``text`` unchanged
    when it uses none."""
    if not libraries(pdk):
        return text
    defined, used = _models(text)
    added = []
    todo = sorted(used - defined)
    while todo:
        model = todo.pop(0)
        e = entry(pdk, model)
        if e is None or model in defined:
            continue
        body = subckt_texts(spice_path(pdk, e["library"]))[model]
        defined.add(model)
        added.append(body.rstrip("\n"))
        todo.extend(sorted(_models(body)[1] - defined))
    if not added:
        return text
    lines = text.rstrip("\n").splitlines()
    end = []
    if lines and lines[-1].strip().lower() == ".end":    # the definitions go before the netlist's .end
        end = [lines.pop()]
    return "\n".join(lines + ["", MARK] + added + end) + "\n"
