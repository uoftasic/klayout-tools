"""Place a netlist's devices as PCells, and update them when the netlist changes.

The link between layout and schematic is kept twice:

* on each instance, user property 1 (``core.props.SDL_INSTANCE``) = ``"sdl:<instance name>"``. An integer key,
  because GDS drops string-keyed properties (OASIS keeps both);
* in a sidecar ``<layout>.kt.json`` (``sidecar``): the schematic's path and
  hash, the ports, and per instance its model, PCell, parameters and the net on
  each terminal. ``sdl.check`` reads it.

Updates match instances by name: changed parameters are applied in place (the
placement stays), new devices are parked in rows below the cell, and devices
no longer in the netlist are reported, never deleted.
"""

import hashlib
import os

from klayout_tools.core import props
from klayout_tools.core import sidecar as sidecar_file

from . import extensions, stdcells, xschem
from . import netlist as nl
from .devmap import DeviceMap

PREFIX = "sdl:"
FORMAT = "sdl1"
GAP = 2.0          # um between parked devices
PLACEMENTS = ("park", "schematic", "connectivity")     # initial placement modes (PLC-1)


def instance_name(inst):
    v = inst.property(props.SDL_INSTANCE)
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
    {"XMP": {"library": "sky130_tools", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
             "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"}, "fixed": {"device": "pfet_01v8"}}}
    An entry without ``count`` gives one instance; ``kind`` "labels" finds its terminals from the cell's labels.
    An entry whose name matches no device does nothing here; ``apply`` reports it (``unused_overrides``).

    A device that is a kept block instance (``Device.block``, see ``import_file``) becomes an instance of its
    layout cell: ``blocks`` {block name (lower case): {"cell", "ports"}}, kind "block", terminals = the block's
    ports, in order, on the instance's nets."""
    from klayout_tools import pdk as pdk_rules
    dm = devmap or DeviceMap.load(pdk)
    grid = pdk_rules.get(pdk).grid
    overrides = overrides or {}
    blocks = blocks or {}
    out, unmapped = {}, []
    rtl_cache = {}
    for dev in circuit.devices:
        if dev.name[:1].upper() == "X" and "verilog" in dev.params:
            try:
                out[dev.name] = extensions.get("rtl").instance_spec(dev, source, rtl_cache)
            except (OSError, ValueError) as e:
                raise ValueError(f"RTL instance {dev.name}: {e}") from e
            continue
        if getattr(dev, "block", False) and dm.stdcell(dev.model) is None:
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
        problem = dm.size_problem(e, params, copies, grid) or (_joined(dev, e) if dev.name in overrides else "")
        if problem:
            unmapped.append("%s (%s: %s)" % (dev.name, dev.model, problem))
            continue
        for name in _names(dev, copies):
            out[name] = {"model": dev.model, "library": e["library"], "cell": e["cell"], "kind": e.get("kind", ""),
                         "params": params, "terminals": dm.nets(dev, e)}
            for k in ("rings", "labels"):           # how the terminal finder reads this cell
                if k in e:
                    out[name][k] = e[k]
    return out, unmapped


def _joined(dev, e):
    """Why an override's cell can't be ``dev``: it has one terminal for pins the schematic has on different nets (a
    decap rewired since, a waffle whose body is not its source), else ""."""
    nets = {}
    for term, net in zip(e["terminals"], dev.nodes):
        if nets.setdefault(term, net).lower() != net.lower():
            return "chosen as %s, whose %s is one net, not %s and %s; choose another in Device setup" % (
                e["cell"], term, nets[term], net)
    return ""


def unused_overrides(circuit, overrides):
    """{override name: the device it may mean, or ""} of the ``overrides`` that name no device of ``circuit``: a
    typing slip, or a device the schematic renamed or dropped. Names are compared as written, so a name that
    differs only in case is not used either; the device it may mean is then the one spelled the other way."""
    names = {dev.name for dev in circuit.devices}
    by_case = {n.lower(): n for n in sorted(names)}
    return {n: by_case.get(n.lower(), "") for n in sorted(overrides or {}) if n not in names}


def block_of(name):
    """The top-level block instance a device belongs to (``x2`` for ``x2/XM1`` and ``x2/x1/XM1``), "" for the
    top's own devices."""
    return name.split("/", 1)[0] if "/" in name else ""


def _park(box, cells, gap=GAP):
    """Positions (um) for new cells, below whatever the cell already holds: one group per top-level block instance
    (the top's own devices first), groups side by side; within a group, rows of p-type, then n-type, then the
    rest, left to right."""
    import klayout.db as db
    y0 = (box.bottom if not box.empty() else 0.0) - gap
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
                x += b.width() + gap
            right = max(right, x)
            y -= h + gap
        x0 = right + 3 * gap
    return pos


def channel(layout, top, cells, table):
    """The routing channel between placed devices, um: ``GAP``, or more where the rule table's n-well (and, when
    the layout or the new cells hold deep n-well, deep n-well) spacing needs it."""
    gap = max([GAP] + [table.um(key) for key in ("nwell_s", "nwell_s_diff", "nwell_s_hv") if key in table.rules])
    deep_well = layout.find_layer(*table.layer("dnwell"))
    if deep_well is not None and "dnwell_s" in table.rules:
        if not top.bbox(deep_well).empty() or any(not cell.bbox(deep_well).empty() for _, cell, _ in cells):
            gap = max(gap, table.um("dnwell_s"))
    return gap


def base_name(name):
    """The schematic device of an instance name: ``XM1`` for ``XM1#3`` (a copy of an m > 1 device)."""
    return name.rsplit("#", 1)[0] if "#" in name.rsplit("/", 1)[-1] else name


def _cell_of(inst, dm=None):
    """(library, cell) an instance was made from: the PCell or library cell's own name; for a standard cell of
    ``dm``'s libraries, that library."""
    c = inst.cell
    lib = c.library().name() if c.is_library_cell() and c.library() is not None else ""
    if not lib and dm is not None and not c.is_pcell_variant():
        e = dm.stdcell(c.name)
        if e is not None and e["cell"] == c.name:
            lib = e["library"]
    return lib, c.basic_name()


def _replace_changed(have, want, in_arrays, dm=None):
    """Devices whose cell changed (another cell chosen for them, SCH-2) or whose copies changed (m copies drawn
    as one, or back): their old instances are deleted here and ``have`` updated. Returns {device: DBox} of where
    each was, for ``_where_replaced``."""
    groups_want, groups_have = {}, {}
    for name, spec in want.items():
        if "rtl" not in spec and spec.get("kind") not in ("array", "block") and name not in in_arrays:
            groups_want.setdefault(base_name(name), set()).add(name)
    for name in have:
        groups_have.setdefault(base_name(name), set()).add(name)
    out = {}
    for base, names in sorted(groups_want.items()):
        old = groups_have.get(base)
        if not old or any(n in in_arrays for n in old):
            continue
        if old == names and all(_cell_of(have[n], dm) == (want[n]["library"], want[n]["cell"]) for n in names):
            continue
        if any(not have[n].is_pcell() and _cell_of(have[n], dm)[0] == "" for n in old):
            continue                    # a hand-made or block cell under a device's name: left to the user
        import json
        box, homes = None, {}
        for n in sorted(old):
            box = have[n].dbbox() if box is None else box + have[n].dbbox()
            try:
                homes.update(json.loads(have[n].property(props.DEVICE_HOME) or "{}"))
            except ValueError:
                pass
        lib, cell = _cell_of(have[sorted(old)[0]], dm)
        homes["%s/%s" % (lib, cell)] = [round(box.left, 6), round(box.top, 6)]   # where it was as that cell
        for n in old:
            have.pop(n).delete()
        out[base] = (box, homes)
    return out


def _where_replaced(layout, top, cells, replaced, report):
    """Positions for the instances of replaced devices: the device's copies in a row from a top left corner:
    where the device last was as its new cell (``DEVICE_HOME`` remembers one corner per cell, so changing back
    restores it), else where its old instances were; a corner that overlaps another instance by less than
    ``GAP`` is skipped, and with none left the device is parked below the cell (``replaced_parked``)."""
    import json
    import klayout.db as db
    pos = {}
    groups = {}
    for name, cell, spec in sorted(cells, key=lambda c: c[0]):
        groups.setdefault(base_name(name), []).append((name, cell, spec))
    parked = []
    others = [i.dbbox() for i in top.each_inst()]
    homes = {}
    for base, items in sorted(groups.items()):
        old, memory = replaced[base]
        spec = items[0][2]
        # where the device last was as the cell it now becomes (changing back restores it), then where it was
        corners = [tuple(memory[k]) for k in ("%s/%s" % (spec["library"], spec["cell"]),) if k in memory]
        corners.append((round(old.left, 6), round(old.top, 6)))
        landed = None
        for corner in dict.fromkeys(corners):
            x, top_y = corner
            mine, area = {}, db.DBox()
            for name, cell, _ in items:
                b = cell.dbbox()
                mine[name] = db.DTrans(x - b.left, top_y - b.top)
                area += mine[name] * b
                x += b.width() + GAP
            if not any(area.enlarged(GAP - 1e-6, GAP - 1e-6).overlaps(o) for o in others):
                pos.update(mine)
                others.append(area)
                landed = corner
                break
        if landed is None:
            parked.extend(items)
        homes.update({name: json.dumps(memory, sort_keys=True) for name, _, _ in items})
    if parked:
        below = top.dbbox()
        for area in others:
            below += area
        pos.update(_park(below, parked))
        report["replaced_parked"] = sorted({base_name(n) for n, _, _ in parked})
    report["_homes"] = homes
    return pos


def match_groups(source, hierarchy=None, circuit=None):
    """Devices to place side by side (PLC-1): [[device, ...]] in schematic names with their instance path, from
    the constraint files (``constraints``: match groups and symmetry pairs) of the source and of each block
    (``<block>.constraints.yaml`` next to the source, its names under the block's path). Without a file for the
    source, and given its ``circuit``, the obvious pairs ``constraints.detect`` finds (kept within one block).
    Groups that share a device are merged."""
    from . import constraints as cons
    if not source:
        return []
    found = []

    def add(c, prefix):
        for m in c.match:
            found.append([prefix + d for d in m["devices"]])
        for sym in c.symmetry:
            found.extend([prefix + d for d in pair] for pair in sym.get("pairs", ()))

    def load(path):
        try:
            return cons.load(path)
        except (OSError, ValueError):
            return None

    top = cons.path_for(source)
    c = load(top) if os.path.isfile(top) else None
    if c is not None:
        add(c, "")
    elif circuit is not None:
        add(cons.detect(circuit), "")
        found = [g for g in found if len({block_of(d) for d in g}) == 1]
    folder = os.path.dirname(os.path.abspath(source))
    for path, block in sorted((hierarchy or {}).items()):
        f = os.path.join(folder, block + cons.SUFFIX)
        bc = load(f) if os.path.isfile(f) else None
        if bc is not None:
            add(bc, path + "/")
    # merge groups sharing a device (a pair that is also in a mirror's match group: one row)
    merged = []
    for g in found:
        g = list(dict.fromkeys(d for d in g))
        hit = [m for m in merged if {x.upper() for x in m} & {x.upper() for x in g}]
        for m in hit:
            merged.remove(m)
            g = list(dict.fromkeys(m + g))
        merged.append(g)
    return [g for g in merged if len(g) > 1]


def _initial_positions(layout, top, cells, pdk, symbols, report, mode=None, anchors=(), groups=()):
    mode = mode or ("park" if symbols is None else "schematic")
    if mode == "park" or not cells:
        return _park(top.dbbox(), cells)

    from klayout_tools import pdk as pdk_rules
    from . import placement, rooms

    table = pdk_rules.get(pdk)
    occupied = top.bbox()
    for room in rooms.read(layout, top).values():
        occupied += room["box"].to_itype(layout.dbu)
    gap = channel(layout, top, cells, table)
    if mode == "connectivity":
        return placement.connectivity(layout, table, cells, occupied, gap, symbols=symbols, anchors=anchors,
                                      room_margin=rooms.MARGIN, groups=groups)[0]
    positions, extent = placement.schematic(layout, table, cells, symbols, occupied, gap,
                                            room_margin=rooms.MARGIN, groups=groups)
    missing = [item for item in cells if item[0] not in positions]
    if missing:
        report["placement_parked"] = [name for name, _, _ in missing]
        positions.update(_park(extent.to_dtype(layout.dbu), missing, gap))
    return positions


def _has_pcell(layout, library, cell):
    """Whether ``layout.create_cell(cell, library, params)`` can make the PCell: the library is registered (for
    the layout's technology, else for any) and holds a PCell of that name."""
    import klayout.db as db
    for lib in (db.Library.library_by_name(library, layout.technology_name), db.Library.library_by_name(library)):
        if lib is not None and lib.layout().pcell_declaration(cell) is not None:
            return True
    return False


def check_before_editing(layout, have, want, devmap=None):
    """Raise what ``apply`` would otherwise raise half way through, before anything is changed: an instance that
    changed between RTL and analog, a device whose PCell no library has, a new block whose cell is missing.
    ``have``: {name: placed instance}; ``want``: the plan; ``devmap`` tells standard cells (copied from the
    library's GDS, not PCells) from other cells. Returns {instance name: array name} of the devices
    placed as letters of a matched array (``matching.arrays``), which ``apply`` leaves alone."""
    for name in have.keys() & want.keys():
        if (have[name].property(props.RTL_INSTANCE) == "sdl:rtl") != ("rtl" in want[name]):
            raise ValueError(f"{name} changed between RTL and analog. Rename the new schematic instance.")
    arrays_mod = extensions.get("arrays")
    in_arrays = arrays_mod.owners({n: s for n, s in want.items() if s.get("kind") == "array" and n in have}, want)
    for name, spec in sorted(want.items()):
        if "rtl" in spec or spec["kind"] == "array" or name in in_arrays:
            continue
        inst = have.get(name)
        if spec["kind"] == "block":
            if inst is None and layout.cell(spec["cell"]) is None:
                raise RuntimeError("block %s: the layout has no cell %s" % (name, spec["cell"]))
            continue
        if inst is not None and _cell_of(inst, devmap) == (spec["library"], spec["cell"]):
            continue                    # stays, only its parameters may change
        if spec["kind"] == stdcells.KIND:
            continue                    # loaded from the library's GDS by apply (stdcells.load)
        if not _has_pcell(layout, spec["library"], spec["cell"]):
            raise RuntimeError("library %s has no PCell %s (is it registered?)" % (spec["library"], spec["cell"]))
    return in_arrays


def apply(layout, top, circuit, pdk, devmap=None, overrides=None, blocks=None, source=None, planned=None, *,
          symbol_positions=None, placement=None, groups=()):
    """Create or update ``top`` from ``circuit``. Returns the report:
    {"added", "updated", "unchanged", "removed", "unmapped"} (instance names). ``placement`` ("park",
    "schematic", "connectivity"; default: "schematic" when ``symbol_positions`` are given, else "park") places
    the new instances."""
    import klayout.db as db
    from klayout_tools import pdk as pdk_rules
    from . import fold
    devmap = devmap or DeviceMap.load(pdk)
    want, unmapped = planned if planned is not None else plan(circuit, pdk, devmap, overrides, blocks, source)
    have = instances_by_name(top)
    in_arrays = check_before_editing(layout, have, want, devmap)
    replaced = _replace_changed(have, want, in_arrays, devmap)
    report = {"added": [], "updated": [], "unchanged": [], "removed": sorted(set(have) - set(want)),
              "unmapped": unmapped, "replaced": sorted(replaced), "unfolded": [], "cautions": {},
              "overrides_unused": unused_overrides(circuit, overrides), "many_copies": {}}
    grid = pdk_rules.get(pdk).grid
    new = []
    for name, spec in want.items():
        inst = have.get(name)
        if "rtl" in spec:
            continue
        if spec["kind"] == "array" or name in in_arrays:
            continue
        if spec["kind"] == "block":
            if inst is not None:
                report["unchanged"].append(name)              # a block cell changes in its own cell
            else:
                new.append((name, layout.cell(spec["cell"]), spec))
            continue
        if spec["kind"] == stdcells.KIND:
            if inst is not None:
                report["unchanged"].append(name)              # a standard cell has no parameters
            else:
                new.append((name, stdcells.load(layout, pdk, spec["library"], spec["cell"]), spec))
            continue
        if inst is not None:
            cur = inst.pcell_parameters_by_name() if inst.is_pcell() else {}
            goal = fold.drawn_params(inst, spec, grid)
            if goal is spec["params"] and fold.fingers(inst) is not None:     # the new width can't be folded so
                inst.delete_property(props.FOLD)
                report["unfolded"].append(name)
            diff = {k: v for k, v in goal.items() if k not in cur or _differs(cur[k], v)}
            if inst.property(props.WELL_MEMBER):
                diff.pop("guard", None)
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
    anchors = []
    if placement == "connectivity":
        added = {name for name, _, _ in new}
        for name, inst in sorted(have.items()):
            terms = want.get(name, {}).get("terminals")
            if name not in added and isinstance(terms, dict):
                anchors.append((inst.dbbox().center(), {n for n in terms.values() if n}))
    pos = _initial_positions(layout, top, [c for c in new if base_name(c[0]) not in replaced], pdk,
                             symbol_positions, report, placement, anchors, groups)
    pos.update(_where_replaced(layout, top, [c for c in new if base_name(c[0]) in replaced], replaced, report))
    homes = report.pop("_homes", {})
    for name, cell, spec in new:
        inst = top.insert(db.DCellInstArray(cell.cell_index(), pos[name]))
        inst.set_property(props.SDL_INSTANCE, PREFIX + name)
        if homes.get(name):
            inst.set_property(props.DEVICE_HOME, homes[name])
        report["added"].append(name)
        entry = devmap.entry(spec["model"]) or {}
        if entry.get("caution") and entry.get("cell") == spec["cell"]:
            report["cautions"][name] = entry["caution"]
    try:            # devices just drawn as many separate copies that one power cell could draw (SCH-2)
        many = extensions.get("device_kinds").many_copies(circuit, pdk, overrides)
    except LookupError:
        many = {}
    drawn = {base_name(n) for n in report["added"]}
    report["many_copies"] = {n: m for n, m in many.items() if n in drawn}
    rtl_names = [name for name, spec in want.items() if "rtl" in spec]
    if rtl_names:
        rtl = extensions.get("rtl")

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
        shared = rtl.shared_supplies(want)
        if shared:
            report["rtl_supply_shared"] = shared       # a warning: the digital supply feeds analog devices too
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


def write_sidecar(data, path, limits=None):
    """Write the sidecar with schematic and Verilog paths relative to its folder."""
    out = _sidecar_for_disk(data, os.path.dirname(os.path.abspath(path)))
    sidecar_file.write(path, dict(out, limits=limits) if limits else out)


FORMAT2 = "sdl2"


def read_link(path):
    """{cell name: sidecar} of a link file: one cell (format sdl1, the cell named by ``top``) or several (sdl2:
    a top and the block cells it uses, each imported from its own schematic). Schematic and Verilog paths come
    back absolute (they are stored relative to the link file's folder)."""
    data = sidecar_file.read(path)
    data.pop("limits", None)              # the layout's, not a cell's: ``read_limits``
    if data.get("format") == FORMAT:
        cells = {data["top"]: data}
    elif data.get("format") == FORMAT2:
        cells = data["cells"]
    else:
        raise ValueError("%s: not an %s or %s sidecar" % (path, FORMAT, FORMAT2))
    folder = os.path.dirname(os.path.abspath(path))
    for cell in cells.values():
        src = cell.get("source")
        if src and src.get("path"):        # written relative to the link file's folder (``write_sidecar``)
            src["path"] = os.path.abspath(os.path.join(folder, src["path"]))
        for spec in cell["instances"].values():
            if spec.get("rtl"):
                spec["rtl"]["source"] = os.path.abspath(os.path.join(folder, spec["rtl"]["source"]))
    return cells


def read_limits(path):
    """The layout's layer and device limits in a link file (``core.limits``), {} without any."""
    return sidecar_file.read(path).get("limits") or {}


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


def write_link(cells, path, limits=None):
    """Write {cell name: sidecar}, using sdl1 when its top name is sufficient, and the layout's ``limits``
    (``core.limits``). A layout with limits and no schematic has a file without cells."""
    if len(cells) == 1:
        name, data = next(iter(cells.items()))
        if name == data.get("top"):
            write_sidecar(data, path, limits)
            return
    folder = os.path.dirname(os.path.abspath(path))
    out = {name: _sidecar_for_disk(data, folder) for name, data in cells.items()}
    whole = {"format": FORMAT2, "cells": out}
    sidecar_file.write(path, dict(whole, limits=limits) if limits else whole)


def _read(path, pdk, subckt, work, keep=None, *, symbol_positions=None):
    """(circuit, netlist path or None) of a netlist file or an xschem schematic (netlisted into ``work``, a
    temporary folder when None)."""
    if xschem.is_schematic(path):
        if work is None:
            import tempfile
            work = tempfile.mkdtemp(prefix="sdl_xschem_")
        spice = xschem.netlist(path, pdk, work, positions=symbol_positions)
        return nl.read_file(spice, subckt, keep=keep), spice
    return nl.read_file(path, subckt, keep=keep), None


def _same(a, b):
    try:
        x, y = nl.si(a), nl.si(b)
        return abs(x - y) <= 1e-9 * max(abs(x), abs(y), 1e-30)
    except ValueError:
        return str(a).strip() == str(b).strip()


def block_rule(layout, blocks, flatten=(), devmap=None):
    """(keep function for ``netlist.flatten``, {block name (lower case): {"cell", "ports"}}) for the block cells
    ``blocks`` ({cell name: its sidecar}) that ``layout`` holds: an instance of a subcircuit with a cell of that
    name is kept, unless its path is in ``flatten`` or its parameters differ from those the cell is drawn with.
    A standard cell of ``devmap``'s libraries is always kept (a netlist that includes the library's SPICE defines
    it as a subcircuit)."""
    cells = {n.lower(): (n, sc) for n, sc in (blocks or {}).items() if layout.has_cell(n)}
    found = {k: {"cell": n, "ports": list(sc.get("ports", []))} for k, (n, sc) in cells.items()}

    def keep(path, block, params):
        if devmap is not None and devmap.stdcell(block) is not None:
            return True
        if not cells:
            return None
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
    from klayout_tools import pdk as pdk_rules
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
                flatten=(), previous=None, *, placement="park", grouped_taps=False):
    """Read a netlist file, or an xschem ``.sch`` (netlisted by xschem into ``work``), and apply it; returns
    (report, sidecar dict). ``overrides``: see ``plan``.

    ``previous``: the cell's linked instances from an earlier import, whose matched arrays are kept.
    ``placement`` places the new instances: "park" (rows), "schematic" (the xschem sheet's symbol positions) or
    "connectivity" (by their nets, starting from the symbol positions when the source is an xschem sheet).
    ``grouped_taps`` tries shared wells and taps for compatible new MOS devices.

    ``blocks`` {cell name: sidecar} are block cells of the layout, each imported from its own schematic: an
    instance of a subcircuit of that name becomes an instance of the cell (its pins: the port labels in the cell)
    instead of being flattened, unless its path is in ``flatten`` or its parameters differ from the cell's. The
    report says which were kept (``kept``), which flattened and why (``flattened_blocks``), and which kept
    blocks have ports without a label (``unlabelled``)."""
    if placement not in PLACEMENTS:
        raise ValueError(f"Unknown initial placement mode {placement!r}")
    symbol_positions = None
    sheet = xschem.is_schematic(netlist_path) and subckt is None
    if placement == "schematic" and not sheet:
        raise ValueError("Schematic placement requires the top sheet of an xschem .sch file")
    if placement != "park" and sheet:
        symbol_positions = {}
    devmap = devmap or DeviceMap.load(pdk)
    keep, found = block_rule(layout, blocks, flatten, devmap)
    circuit, spice = _read(netlist_path, pdk, subckt, work, keep, symbol_positions=symbol_positions)
    planned = plan(circuit, pdk, devmap, overrides, found, netlist_path)
    broken = {}
    if previous:            # the cell's instances before: its matched arrays stay (matching.arrays)
        arrays = extensions.get("arrays")
        broken = arrays.carry(previous, planned[0], set(instances_by_name(top)), circuit.ports)
    groups = match_groups(netlist_path, getattr(circuit, "hierarchy", None), circuit) if placement != "park" else ()
    report, want = apply(layout, top, circuit, pdk, devmap, overrides, found, netlist_path, planned=planned,
                         symbol_positions=symbol_positions, placement=placement, groups=groups)
    report["arrays_broken"] = broken
    _block_report(layout, report, circuit, found, pdk)
    sc = sidecar(circuit, want, pdk, netlist_path, overrides, spice)
    if grouped_taps:
        from klayout_tools import pdk as pdk_rules
        from . import well_groups

        report["well_groups"], report["well_groups_refused"] = well_groups.group_new(
            layout, top, sc, pdk_rules.get(pdk), report["added"])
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


def _renamed(name, renames, old):
    """The name the device ``name`` of the link ``old`` has after the block renames ``renames`` (as ``eco``)."""
    for was, now in renames.items():
        if name in old and name.startswith(was + "/"):
            return now + name[len(was):]
    return name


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
    devmap = devmap or DeviceMap.load(pdk)
    keep, found = block_rule(layout, blocks, flatten, devmap)
    circuit, spice = _read(netlist_path, pdk, subckt, work, keep)
    old = dict(old_sidecar["instances"])
    # block instances renamed in the schematic: their devices are renamed in the layout first, so they keep
    # their placement and routing
    planned = plan(circuit, pdk, devmap, overrides, found, netlist_path)
    arrays = extensions.get("arrays")
    arrays_broken = arrays.carry(old, planned[0], set(instances_by_name(top)), circuit.ports)
    renames = instance_renames(old, planned[0])
    # what apply would raise, checked on the layout as it will be after the renames, before anything is renamed
    # or deleted: a failed update leaves the layout as it was
    have = instances_by_name(top)
    check_before_editing(layout, {_renamed(n, renames, old): inst for n, inst in have.items()}, planned[0], devmap)
    if renames:
        for was, now in renames.items():
            for name in [n for n in old if n.startswith(was + "/")]:
                new_name = now + name[len(was):]
                if name in have:
                    have[name].set_property(props.SDL_INSTANCE, PREFIX + new_name)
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
    report["arrays_broken"] = arrays_broken
    replaced = set(report.get("replaced", ()))
    report["changed_params"] = {
        n: {k: (old[n]["params"].get(k), v) for k, v in spec["params"].items() if old[n]["params"].get(k) != v}
        for n, spec in want.items() if n in old and old[n]["params"] != spec["params"] and spec["kind"] != "array"
        and base_name(n) not in replaced}           # a replaced device is another cell, reported as replaced
    sc = sidecar(circuit, want, pdk, netlist_path, overrides, spice)
    if sc.get("hierarchy") or any("rtl" in spec for spec in want.values()):
        from . import rooms
        sc["rooms"] = list(old_sidecar.get("rooms", []))
        report["moved_into_rooms"] = rooms.absorb(layout, top, sc, report["added"])
        report["rooms"] = rooms.create(layout, top, sc)
    return report, sc
