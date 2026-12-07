"""Following xschem's selection in the layout (roadmap SCH-1, the xschem-to-KLayout half of cross-probing).

KLayout asks a running xschem what is selected, a few times a second (``poll``), through the same Tcl server
``xprobe`` uses (``set xschem_listen_port 2021`` in the xschemrc). One query returns the schematic path (``.``
at the top, ``.x1.`` inside instance ``x1``), the highlighted nets (``xschem list_hilights ,``) and each selected
instance with its ``lab`` property: a net label or pin has one (its net), a device has none. ``targets`` maps
that onto the layout's names: xschem's ``M1`` is the layout's ``XM1`` (``xprobe.candidates`` the other way),
every copy of an ``m > 1`` device (``XM1#2``), the matched array holding it, a block instance, or a net.

Checked against xschem 3.4.8RC in the pinned image: ``selected_set``, ``getprop instance <i> lab``,
``list_hilights ,`` and ``get sch_path`` answer as used here. A selected wire carries no net name in xschem
(its ``lab`` is empty until netlisted), so a wire's net is followed when it is highlighted (``k`` in xschem).
"""

from dataclasses import dataclass

from . import xprobe

# one round trip: the path, then "#h<TAB>nets", then "<instance><TAB><lab>" per selected instance
QUERY = ('set o [xschem get sch_path]; append o "\\n#h\\t" [xschem list_hilights ,]; '
         'foreach i [xschem selected_set] {append o "\\n" $i "\\t" [xschem getprop instance $i lab]}; set o')
TIMEOUT = 0.3


@dataclass(frozen=True)
class Selection:
    path: tuple = ()            # instance names from the top schematic down
    instances: tuple = ()       # ((name, lab), ...): lab is the net of a label or pin, "" for a device
    hilights: tuple = ()        # highlighted net names

    @property
    def empty(self):
        return not self.instances and not self.hilights


def parse(text):
    """A Selection from the answer to ``QUERY``. Anything before the path's leading dot is dropped: the server
    sometimes leaves a stray character from an earlier reply in front."""
    lines = text.replace("\r", "").split("\n")
    first = lines[0]
    dot = first.find(".")
    path = tuple(p for p in (first[dot:] if dot >= 0 else ".").split(".") if p)
    instances, hilights = [], ()
    for line in lines[1:]:
        name, _, rest = line.partition("\t")
        if name == "#h":
            hilights = tuple(n for n in rest.split(",") if n)
        elif name:
            instances.append((name, rest.strip()))
    return Selection(path, tuple(sorted(instances)), hilights)


def poll(port=None, timeout=TIMEOUT):
    """xschem's selection now; raises ``xprobe.XschemUnavailable`` when nothing listens on the port."""
    return parse(xprobe.send(QUERY, port, timeout=timeout))


def _layout_names(name):
    """The layout's names for an xschem instance name: as written, and with the netlist's X in front."""
    return [name] if name[:1] in "xX" and not name[1:2].isalpha() else [name, "X" + name]


def targets(sel, instances, nets=()):
    """What to show for ``sel`` in a layout linked by a sidecar whose ``instances`` (name -> spec) and schematic
    ``nets`` are given: ("devices", [layout instance names]), ("net", name), or (None, reason). A selected label
    or pin wins over devices; with nothing selected, the last highlighted net."""
    prefix = "".join(p + "/" for p in sel.path)
    nets = set(nets)
    for name, lab in sel.instances:
        if lab:
            for net in (prefix + lab, lab) if prefix else (lab,):
                if not nets or net in nets:
                    return "net", net
    found = []
    for name, lab in sel.instances:
        if lab:
            continue
        hit = []
        for cand in (prefix + n for n in _layout_names(name)):
            hit += [k for k in instances if k == cand or k.startswith(cand + "#")]
            hit += [k for k, spec in instances.items()                    # a matched array holding the device
                    if cand in (spec.get("devices") or {}).values()]
            if hit:
                break
        if not hit and prefix:                     # inside a block: the block instance itself
            top = sel.path[0]
            hit = [k for k in instances if k == top]
        found += [h for h in hit if h not in found]
    if found:
        return "devices", found
    if sel.instances:
        return None, "%s not in the layout" % ", ".join(n for n, _ in sel.instances)
    for net in reversed(sel.hilights):
        for cand in (prefix + net, net) if prefix else (net,):
            if not nets or cand in nets:
                return "net", cand
    return None, "nothing selected in xschem"


def schematic_nets(sidecar):
    """Every net the sidecar's instances connect, and its ports."""
    out = set(sidecar.get("ports") or ())
    for spec in (sidecar.get("instances") or {}).values():
        out.update(v for v in (spec.get("terminals") or {}).values() if isinstance(v, str))
    return out


def match_paths(paths, instances):
    """Instance paths as xschem-tools sends them (``x2[1]/M1``, messages.md section 3) against a sidecar's
    ``instances``: (found paths, missing paths, layout instance names). Each path follows ``targets``' rules;
    a block instance flattened into the layout matches every device inside it."""
    found, missing, names = [], [], []
    for path in paths:
        *blocks, last = path.split("/")
        kind, hit = targets(Selection(tuple(blocks), ((last, ""),)), instances)
        if kind != "devices":
            inside = "/".join(blocks + [last]) + "/"
            hit = sorted(k for k in instances if k.startswith(inside))
        if hit:
            found.append(path)
            names += [h for h in hit if h not in names]
        else:
            missing.append(path)
    return found, missing, names
