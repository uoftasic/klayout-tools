"""Place a netlist's devices as PCells, and update them when the netlist changes.

The link between layout and schematic is kept twice:

* on each instance, user property 1 = ``"sdl:<instance name>"``. An integer key,
  because GDS drops string-keyed properties (OASIS keeps both);
* in a sidecar ``<layout>.sdl.json`` (``sidecar``): the schematic's path and
  hash, the ports, and per instance its model, PCell, parameters and the net on
  each terminal. ``sdl.check`` reads it.

Updates match instances by name: changed parameters are applied in place (the
placement stays), new devices are parked in rows below the cell, and devices
no longer in the netlist are reported, never deleted.
"""

import hashlib
import json
import os

from . import netlist as nl
from .devmap import DeviceMap

PROP = 1
PREFIX = "sdl:"
FORMAT = "sdl1"
GAP = 2.0          # um between parked devices


def instance_name(inst):
    v = inst.property(PROP)
    return v[len(PREFIX):] if isinstance(v, str) and v.startswith(PREFIX) else None


def instances_by_name(top):
    return {n: i for i in top.each_inst() for n in (instance_name(i),) if n}


def _differs(a, b):
    try:
        return abs(float(a) - float(b)) > 1e-9
    except (TypeError, ValueError):
        return str(a) != str(b)


def _names(dev, copies):
    return [dev.name] if copies == 1 else ["%s#%d" % (dev.name, k + 1) for k in range(copies)]


def plan(circuit, pdk, devmap=None, overrides=None):
    """(instances, unmapped): instances = {name: {model, library, cell, params, terminals, kind}}.

    ``overrides`` {netlist device name: entry} puts another cell in for one device, e.g. one PWR_FINGER for a
    pass device the schematic draws as m parallel transistors:
    {"XMP": {"library": "sky130_power", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
             "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"}, "fixed": {"device": "pfet_01v8"}}}
    An entry without ``count`` gives one instance; ``kind`` "labels" finds its terminals from the cell's labels."""
    dm = devmap or DeviceMap.load(pdk)
    overrides = overrides or {}
    out, unmapped = {}, []
    for dev in circuit.devices:
        try:
            r = dm.resolve(dev, circuit.scale, overrides.get(dev.name))
        except KeyError as e:                       # a parameter the map's expressions need is not on the line
            unmapped.append("%s (%s: no %s)" % (dev.name, dev.model, e.args[0]))
            continue
        if r is None:
            unmapped.append(dev.name + " (" + dev.model + ")")
            continue
        e, params, copies = r
        for name in _names(dev, copies):
            out[name] = {"model": dev.model, "library": e["library"], "cell": e["cell"], "kind": e.get("kind", ""),
                         "params": params, "terminals": dm.nets(dev, e)}
            for k in ("rings", "labels"):           # how the terminal finder reads this cell
                if k in e:
                    out[name][k] = e[k]
    return out, unmapped


def _park(layout, top, cells):
    """Positions (um) for new cells: rows below whatever the cell already holds,
    p-type first, then n-type, then the rest, left to right."""
    import klayout.db as db
    box = top.dbbox()
    y = (box.bottom if not box.empty() else 0.0) - GAP
    rows = {"p": [], "n": [], "": []}
    for name, cell, spec in cells:
        key = "p" if spec["kind"] == "mos" and "pfet" in spec["cell"] else ("n" if spec["kind"] == "mos" else "")
        rows[key].append((name, cell))
    pos = {}
    for key in ("p", "n", ""):
        if not rows[key]:
            continue
        h = max(c.dbbox().height() for _, c in rows[key])
        x = box.left if not box.empty() else 0.0
        for name, cell in rows[key]:
            b = cell.dbbox()
            pos[name] = db.DTrans(x - b.left, y - b.top)
            x += b.width() + GAP
        y -= h + GAP
    return pos


def apply(layout, top, circuit, pdk, devmap=None, overrides=None):
    """Create or update ``top`` from ``circuit``. Returns the report:
    {"added", "updated", "unchanged", "removed", "unmapped"} (instance names)."""
    import klayout.db as db
    want, unmapped = plan(circuit, pdk, devmap, overrides)
    have = instances_by_name(top)
    report = {"added": [], "updated": [], "unchanged": [], "removed": sorted(set(have) - set(want)),
              "unmapped": unmapped}
    new = []
    for name, spec in want.items():
        inst = have.get(name)
        if inst is not None:
            cur = inst.pcell_parameters_by_name() if inst.is_pcell() else {}
            diff = {k: v for k, v in spec["params"].items() if k not in cur or _differs(cur[k], v)}
            if diff:
                inst.change_pcell_parameters(diff)
                report["updated"].append(name)
            else:
                report["unchanged"].append(name)
            continue
        cell = layout.create_cell(spec["cell"], spec["library"], spec["params"])
        if cell is None:
            raise RuntimeError("library %s has no PCell %s (is it registered?)" % (spec["library"], spec["cell"]))
        new.append((name, cell, spec))
    pos = _park(layout, top, new)
    for name, cell, spec in new:
        inst = top.insert(db.DCellInstArray(cell.cell_index(), pos[name]))
        inst.set_property(PROP, PREFIX + name)
        report["added"].append(name)
    return report, want


def sidecar(circuit, want, pdk, schematic=None, overrides=None):
    """The sidecar dict for a layout made from ``circuit``."""
    src = {}
    if schematic and os.path.isfile(schematic):
        with open(schematic, "rb") as f:
            src = {"path": os.path.abspath(schematic), "sha256": hashlib.sha256(f.read()).hexdigest()}
    out = {"format": FORMAT, "pdk": pdk, "top": circuit.name, "source": src, "ports": list(circuit.ports),
           "instances": want}
    if overrides:
        out["overrides"] = overrides
    return out


def sidecar_path(layout_path):
    return layout_path + ".sdl.json"


def write_sidecar(data, path):
    """Write the sidecar; the schematic's path is stored relative to the sidecar's folder."""
    src = data.get("source") or {}
    if src.get("path") and os.path.isabs(src["path"]):
        data = dict(data, source=dict(src, path=os.path.relpath(src["path"], os.path.dirname(os.path.abspath(path)))))
    with open(path, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")


def read_sidecar(path):
    with open(path) as f:
        data = json.load(f)
    if data.get("format") != FORMAT:
        raise ValueError("%s: not an %s sidecar" % (path, FORMAT))
    return data


def import_file(layout, top, netlist_path, pdk, devmap=None, subckt=None, overrides=None):
    """Read a netlist file and apply it; returns (report, sidecar dict). ``overrides``: see ``plan``."""
    circuit = nl.read_file(netlist_path, subckt)
    report, want = apply(layout, top, circuit, pdk, devmap, overrides)
    return report, sidecar(circuit, want, pdk, netlist_path, overrides)


def net_changes(old, new):
    """What a schematic change does to the nets, from two sidecars' instances.

    Returns {"renamed": {old net: new net}, "rewired": [(instance, terminal, old net, new net)]}:
    a net is *renamed* when every terminal it had now carries the same new name and no
    terminal of another old net does; any other change of a terminal's net is *rewired*.
    Instances only in one of the two sidecars are left out (added or removed).
    """
    pairs = []
    for name, spec in new.items():
        if name not in old:
            continue
        for term, net in spec["terminals"].items():
            was = old[name]["terminals"].get(term)
            if was is not None:
                pairs.append((name, term, was, net))
    by_old, by_new = {}, {}
    for _, _, a, b in pairs:
        by_old.setdefault(a, set()).add(b)
        by_new.setdefault(b, set()).add(a)
    renamed = {a: next(iter(bs)) for a, bs in by_old.items()
               if len(bs) == 1 and a != next(iter(bs)) and by_new[next(iter(bs))] == {a}}
    rewired = [(n, t, a, b) for n, t, a, b in pairs if a != b and renamed.get(a) != b]
    return {"renamed": renamed, "rewired": sorted(rewired)}


def eco(layout, top, old_sidecar, netlist_path, pdk, devmap=None, subckt=None, overrides=None):
    """Re-import a changed schematic onto a placed (and routed) layout.

    Placement and routing stay: matched instances keep their position and only get
    the changed parameters, new devices are parked below the cell, removed ones are
    reported and kept. Returns (report, new sidecar); the report adds ``renamed`` and
    ``rewired`` (``net_changes``) and ``changed_params`` {instance: {param: (old, new)}}.
    Run ``sdl.check`` with the new sidecar to see what routing the change broke.
    ``overrides`` default to the old sidecar's.
    """
    if overrides is None:
        overrides = old_sidecar.get("overrides")
    circuit = nl.read_file(netlist_path, subckt)
    report, want = apply(layout, top, circuit, pdk, devmap, overrides)
    old = old_sidecar["instances"]
    report.update(net_changes(old, want))
    report["changed_params"] = {
        n: {k: (old[n]["params"].get(k), v) for k, v in spec["params"].items() if old[n]["params"].get(k) != v}
        for n, spec in want.items() if n in old and old[n]["params"] != spec["params"]}
    return report, sidecar(circuit, want, pdk, netlist_path, overrides)
