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


def plan(circuit, pdk, devmap=None, overrides=None, blocks=None, source=None):
    """(instances, unmapped): instances = {name: {model, library, cell, params, terminals, kind}}.

    ``overrides`` {netlist device name: entry} puts another cell in for one device, e.g. one PWR_FINGER for a
    pass device the schematic draws as m parallel transistors:
    {"XMP": {"library": "sky130_power", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
             "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"}, "fixed": {"device": "pfet_01v8"}}}
    An entry without ``count`` gives one instance; ``kind`` "labels" finds its terminals from the cell's labels.

    A device that is a kept block instance (``Device.block``, see ``import_file``) becomes an instance of its
    layout cell: ``blocks`` {block name (lower case): {"cell", "ports"}}, kind "block", terminals = the block's
    ports, in order, on the instance's nets."""
    dm = devmap or DeviceMap.load(pdk)
    overrides = overrides or {}
    blocks = blocks or {}
    out, unmapped = {}, []
    rtl_cache = {}
    for dev in circuit.devices:
        if dev.name[:1].upper() == "X" and "verilog" in dev.params:
            from .rtl import instance_spec
            try:
                out[dev.name] = instance_spec(dev, source, rtl_cache)
            except (OSError, ValueError) as e:
                raise ValueError(f"RTL instance {dev.name}: {e}") from e
            continue
        if getattr(dev, "block", False):
            b = blocks.get(dev.model.lower())
            if b is None:
                unmapped.append(dev.name + " (" + dev.model + ": no cell)")
                continue
            out[dev.name] = {"model": dev.model, "library": "", "cell": b["cell"], "kind": "block",
                             "params": dict(dev.params), "terminals": dict(zip(b["ports"], dev.nodes))}
            continue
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


def block_of(name):
    """The top-level block instance a device belongs to (``x2`` for ``x2/XM1`` and ``x2/x1/XM1``), "" for the
    top's own devices."""
    return name.split("/", 1)[0] if "/" in name else ""


def _park(layout, top, cells):
    """Positions (um) for new cells, below whatever the cell already holds: one group per top-level block instance
    (the top's own devices first), groups side by side; within a group, rows of p-type, then n-type, then the
    rest, left to right."""
    import klayout.db as db
    box = top.dbbox()
    y0 = (box.bottom if not box.empty() else 0.0) - GAP
    groups = {}
    for name, cell, spec in cells:
        groups.setdefault(block_of(name), []).append((name, cell, spec))
    pos = {}
    x0 = box.left if not box.empty() else 0.0
    for key in sorted(groups, key=lambda k: (k != "", k)):
        rows = {"p": [], "n": [], "": []}
        for name, cell, spec in groups[key]:
            kind = "p" if spec["kind"] == "mos" and "pfet" in spec["cell"] else ("n" if spec["kind"] == "mos" else "")
            rows[kind].append((name, cell))
        y, right = y0, x0
        for kind in ("p", "n", ""):
            if not rows[kind]:
                continue
            h = max(c.dbbox().height() for _, c in rows[kind])
            x = x0
            for name, cell in rows[kind]:
                b = cell.dbbox()
                pos[name] = db.DTrans(x - b.left, y - b.top)
                x += b.width() + GAP
            right = max(right, x)
            y -= h + GAP
        x0 = right + 3 * GAP
    return pos


def apply(layout, top, circuit, pdk, devmap=None, overrides=None, blocks=None, source=None, planned=None):
    """Create or update ``top`` from ``circuit``. Returns the report:
    {"added", "updated", "unchanged", "removed", "unmapped"} (instance names)."""
    import klayout.db as db
    want, unmapped = planned if planned is not None else plan(circuit, pdk, devmap, overrides, blocks, source)
    have = instances_by_name(top)
    from .rtl import INSTANCE_PROPERTY
    for name in have.keys() & want.keys():
        if (have[name].property(INSTANCE_PROPERTY) == "sdl:rtl") != ("rtl" in want[name]):
            raise ValueError(f"{name} changed between RTL and analog. Rename the new schematic instance.")
    report = {"added": [], "updated": [], "unchanged": [], "removed": sorted(set(have) - set(want)),
              "unmapped": unmapped}
    new = []
    for name, spec in want.items():
        inst = have.get(name)
        if "rtl" in spec:
            continue
        if spec["kind"] == "block":
            if inst is not None:
                report["unchanged"].append(name)              # a block cell changes in its own cell
            else:
                new.append((name, layout.cell(spec["cell"]), spec))
            continue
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
    rtl_names = [name for name, spec in want.items() if "rtl" in spec]
    if rtl_names:
        from . import rtl
        import pdk_rules

        table = pdk_rules.get(pdk)
        for name in rtl_names:
            spec = want[name]
            inst = have.get(name)
            if inst is None:
                inst = rtl.create_instance(layout, top, name, spec["model"])
                report["added"].append(name)
            else:
                rtl.reconcile_pins(layout, inst, table, spec["rtl"]["directions"])
                report["unchanged"].append(name)
            rtl.update_instance_spec(spec, inst)
    return report, want


def file_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def sidecar(circuit, want, pdk, schematic=None, overrides=None, netlist_path=None):
    """The sidecar dict for a layout made from ``circuit``. ``schematic``: what the user imported (a netlist, or an
    xschem ``.sch``); ``netlist_path``: the netlist xschem wrote for a ``.sch``, whose hash is kept too."""
    src = {}
    if schematic and os.path.isfile(schematic):
        src = {"path": os.path.abspath(schematic), "sha256": file_hash(schematic)}
        if netlist_path and os.path.isfile(netlist_path):
            src["netlist_sha256"] = file_hash(netlist_path)
    out = {"format": FORMAT, "pdk": pdk, "top": circuit.name, "source": src, "ports": list(circuit.ports),
           "instances": want}
    if getattr(circuit, "params", None):
        out["parameters"] = dict(circuit.params)          # what a block cell is drawn with
    if getattr(circuit, "hierarchy", None):
        out["hierarchy"] = dict(circuit.hierarchy)       # instance path -> block, for the GUI and rooms
    if overrides:
        out["overrides"] = overrides
    return out


def sidecar_path(layout_path):
    return layout_path + ".sdl.json"


def _relative_source(path, folder):
    return os.path.relpath(path, folder) if os.path.isabs(path) else path


def _sidecar_for_disk(data, folder):
    src = data.get("source") or {}
    if src.get("path"):
        data = dict(data, source=dict(src, path=_relative_source(src["path"], folder)))
    instances = data["instances"]
    if any(spec.get("rtl") for spec in instances.values()):
        instances = {
            name: dict(spec, rtl=dict(spec["rtl"], source=_relative_source(spec["rtl"]["source"], folder)))
            if spec.get("rtl") else spec for name, spec in instances.items()
        }
        data = dict(data, instances=instances)
    return data


def write_sidecar(data, path):
    """Write the sidecar with schematic and Verilog paths relative to its folder."""
    with open(path, "w") as f:
        json.dump(_sidecar_for_disk(data, os.path.dirname(os.path.abspath(path))), f, indent=1, sort_keys=True)
        f.write("\n")


FORMAT2 = "sdl2"


def read_link(path):
    """{cell name: sidecar} of a link file: one cell (format sdl1, the cell named by ``top``) or several (sdl2:
    a top and the block cells it uses, each imported from its own schematic)."""
    with open(path) as f:
        data = json.load(f)
    if data.get("format") == FORMAT:
        cells = {data["top"]: data}
    elif data.get("format") == FORMAT2:
        cells = data["cells"]
    else:
        raise ValueError("%s: not an %s or %s sidecar" % (path, FORMAT, FORMAT2))
    folder = os.path.dirname(os.path.abspath(path))
    for cell in cells.values():
        for spec in cell["instances"].values():
            if spec.get("rtl"):
                spec["rtl"]["source"] = os.path.abspath(os.path.join(folder, spec["rtl"]["source"]))
    return cells


def default_cell(cells):
    """The name of the link's top: the cell no other cell of the link places as a block (else the first)."""
    used = {spec["cell"] for sc in cells.values() for spec in sc["instances"].values() if spec.get("kind") == "block"}
    tops = [n for n in cells if n not in used]
    return (tops or list(cells))[0] if cells else None


def read_sidecar(path, cell=None):
    """The sidecar of ``cell`` (default: the link's top) in a link file."""
    cells = read_link(path)
    name = cell or default_cell(cells)
    if name not in cells:
        raise KeyError("%s: no link for cell %s" % (path, name))
    return cells[name]


def write_link(cells, path):
    """Write {cell name: sidecar}, using sdl1 when its top name is sufficient."""
    if len(cells) == 1:
        name, data = next(iter(cells.items()))
        if name == data.get("top"):
            write_sidecar(data, path)
            return
    folder = os.path.dirname(os.path.abspath(path))
    out = {name: _sidecar_for_disk(data, folder) for name, data in cells.items()}
    with open(path, "w") as f:
        json.dump({"format": FORMAT2, "cells": out}, f, indent=1, sort_keys=True)
        f.write("\n")


def _read(path, pdk, subckt, work, keep=None):
    """(circuit, netlist path or None) of a netlist file or an xschem schematic (netlisted into ``work``, a
    temporary folder when None)."""
    from . import xschem
    if xschem.is_schematic(path):
        if work is None:
            import tempfile
            work = tempfile.mkdtemp(prefix="sdl_xschem_")
        spice = xschem.netlist(path, pdk, work)
        return nl.read_file(spice, subckt, keep=keep), spice
    return nl.read_file(path, subckt, keep=keep), None


def _same(a, b):
    try:
        x, y = nl.si(a), nl.si(b)
        return abs(x - y) <= 1e-9 * max(abs(x), abs(y), 1e-30)
    except ValueError:
        return str(a).strip() == str(b).strip()


def block_rule(layout, blocks, flatten=()):
    """(keep function for ``netlist.flatten``, {block name (lower case): {"cell", "ports"}}) for the block cells
    ``blocks`` ({cell name: its sidecar}) that ``layout`` holds: an instance of a subcircuit with a cell of that
    name is kept, unless its path is in ``flatten`` or its parameters differ from those the cell is drawn with."""
    cells = {n.lower(): (n, sc) for n, sc in (blocks or {}).items() if layout.has_cell(n)}
    found = {k: {"cell": n, "ports": list(sc.get("ports", []))} for k, (n, sc) in cells.items()}

    def keep(path, block, params):
        if path in flatten:
            return "flattened as asked"
        got = cells.get(block.lower())
        if got is None:
            return None
        drawn = {k.lower(): v for k, v in (got[1].get("parameters") or {}).items()}
        diff = [k for k in sorted(params) if k in drawn and not _same(params[k], drawn[k])]
        if diff:
            return "cell %s is drawn with %s; this instance has %s" % (
                got[0], ", ".join("%s=%s" % (k, drawn[k]) for k in diff),
                ", ".join("%s=%s" % (k, params[k]) for k in diff))
        return True
    return keep, found


def _block_report(layout, report, circuit, found, pdk):
    """Kept and flattened block instances, and kept blocks whose ports have no label in their cell."""
    report["kept"] = {d.name: found[d.model.lower()]["cell"] for d in circuit.devices
                      if getattr(d, "block", False) and d.model.lower() in found}
    report["flattened_blocks"] = dict(getattr(circuit, "flattened", {}))
    if not report["kept"]:
        return
    import pdk_rules
    from .terminals import labelled_terminals
    unlabelled = {}
    for cell_name in sorted(set(report["kept"].values())):
        info = next(v for v in found.values() if v["cell"] == cell_name)
        cell = layout.cell(cell_name)
        tmp = layout.create_cell("__sdl_block_probe")
        try:
            import klayout.db as db
            inst = tmp.insert(db.CellInstArray(cell.cell_index(), db.Trans()))
            got = {t.name for t in labelled_terminals(layout, inst, cell_name, pdk_rules.get(pdk),
                                                      tuple(info["ports"]))}
        finally:
            layout.delete_cell(tmp.cell_index())
        missing = [p for p in info["ports"] if p not in got]
        if missing:
            unlabelled[cell_name] = missing
    report["unlabelled"] = unlabelled


def import_file(layout, top, netlist_path, pdk, devmap=None, subckt=None, overrides=None, work=None, blocks=None,
                flatten=()):
    """Read a netlist file, or an xschem ``.sch`` (netlisted by xschem into ``work``), and apply it; returns
    (report, sidecar dict). ``overrides``: see ``plan``.

    ``blocks`` {cell name: sidecar} are block cells of the layout, each imported from its own schematic: an
    instance of a subcircuit of that name becomes an instance of the cell (its pins: the port labels in the cell)
    instead of being flattened, unless its path is in ``flatten`` or its parameters differ from the cell's. The
    report says which were kept (``kept``), which flattened and why (``flattened_blocks``), and which kept
    blocks have ports without a label (``unlabelled``)."""
    keep, found = block_rule(layout, blocks, flatten)
    circuit, spice = _read(netlist_path, pdk, subckt, work, keep if found else None)
    report, want = apply(layout, top, circuit, pdk, devmap, overrides, found, netlist_path)
    _block_report(layout, report, circuit, found, pdk)
    sc = sidecar(circuit, want, pdk, netlist_path, overrides, spice)
    if sc.get("hierarchy") or any("rtl" in spec for spec in want.values()):
        from . import rooms
        report["rooms"] = rooms.create(layout, top, sc)
    return report, sc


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


def instance_renames(old, new):
    """{old instance path: new path} for block instances renamed in the schematic: every device under the old path
    is gone, the same relative names with the same cells and parameters appear under one new path, and no other
    old path claims it."""
    def under(names):
        out = {}
        for n in names:
            if "/" in n:
                path, rel = n.rsplit("/", 1)
                out.setdefault(path, {})[rel] = n
        return out
    gone = under(n for n in old if n not in new)
    came = under(n for n in new if n not in old)
    found = {}
    for path, rels in gone.items():
        for cand, crels in came.items():
            if set(rels) == set(crels) and all(old[rels[r]]["cell"] == new[crels[r]]["cell"] and
                                               old[rels[r]]["params"] == new[crels[r]]["params"] for r in rels):
                found.setdefault(path, []).append(cand)
    claimed = {}
    for path, cands in found.items():
        if len(cands) == 1:
            claimed.setdefault(cands[0], []).append(path)
    return {paths[0]: cand for cand, paths in claimed.items() if len(paths) == 1}


def eco(layout, top, old_sidecar, netlist_path, pdk, devmap=None, subckt=None, overrides=None, work=None,
        blocks=None, flatten=()):
    """Re-import a changed schematic onto a placed (and routed) layout.

    Placement and routing stay: matched instances keep their position and only get
    the changed parameters, new devices are parked below the cell, removed ones are
    reported and kept. Returns (report, new sidecar); the report adds ``renamed`` and
    ``rewired`` (``net_changes``) and ``changed_params`` {instance: {param: (old, new)}}.
    Run ``sdl.check`` with the new sidecar to see what routing the change broke.
    ``overrides`` default to the old sidecar's. ``netlist_path`` may be an xschem ``.sch`` (see ``import_file``).
    """
    if overrides is None:
        overrides = old_sidecar.get("overrides")
    keep, found = block_rule(layout, blocks, flatten)
    circuit, spice = _read(netlist_path, pdk, subckt, work, keep if found else None)
    old = dict(old_sidecar["instances"])
    # block instances renamed in the schematic: their devices are renamed in the layout first, so they keep
    # their placement and routing
    planned = plan(circuit, pdk, devmap, overrides, found, netlist_path)
    renames = instance_renames(old, planned[0])
    if renames:
        have = instances_by_name(top)
        for was, now in renames.items():
            for name in [n for n in old if n.startswith(was + "/")]:
                new_name = now + name[len(was):]
                if name in have:
                    have[name].set_property(PROP, PREFIX + new_name)
                old[new_name] = old.pop(name)
    report, want = apply(layout, top, circuit, pdk, devmap, overrides, found, planned=planned)
    report["rtl_ports_changed"] = {}
    for n, spec in want.items():
        previous = old.get(n, {}).get("rtl")
        if "rtl" in spec and previous:
            before, after = previous["directions"], spec["rtl"]["directions"]
            if before != after:
                report["rtl_ports_changed"][n] = (
                    sorted(after.keys() - before.keys()), sorted(before.keys() - after.keys()),
                    sorted(p for p in before.keys() & after.keys() if before[p] != after[p]),
                )
            for key in ("run", "settings"):
                if key in previous:
                    spec["rtl"][key] = previous[key]
    _block_report(layout, report, circuit, found, pdk)
    report.update(net_changes(old, want))
    # kept blocks whose ports changed (the block's own schematic gained or lost one)
    report["block_ports_changed"] = sorted(
        n for n, spec in want.items() if spec["kind"] == "block" and n in old and
        sorted(old[n]["terminals"]) != sorted(spec["terminals"]))
    report["renamed_instances"] = renames
    report["changed_params"] = {
        n: {k: (old[n]["params"].get(k), v) for k, v in spec["params"].items() if old[n]["params"].get(k) != v}
        for n, spec in want.items() if n in old and old[n]["params"] != spec["params"]}
    sc = sidecar(circuit, want, pdk, netlist_path, overrides, spice)
    if sc.get("hierarchy") or any("rtl" in spec for spec in want.values()):
        from . import rooms
        sc["rooms"] = list(old_sidecar.get("rooms", []))
        report["moved_into_rooms"] = rooms.absorb(layout, top, sc, report["added"])
        report["rooms"] = rooms.create(layout, top, sc)
    return report, sc
