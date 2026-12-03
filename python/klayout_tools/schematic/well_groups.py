"""Shared wells, implant fill and body taps for placed core MOS devices."""

import hashlib
import math

import klayout.db as db

from klayout_tools import pdk
from klayout_tools.core import props

from . import extensions
from .importer import instances_by_name

_MODELS = {
    "sky130A": {"sky130_fd_pr__pfet_01v8": "ntap", "sky130_fd_pr__nfet_01v8": "ptap"},
    "gf180mcuD": {"pfet_03v3": "ntap", "nfet_03v3": "ptap"},
}


def _signature(members, sidecar, group):
    table = pdk.get(sidecar["pdk"])
    inverse = group.cplx_trans.inverted()
    rows = []
    for name, inst in sorted(members.items()):
        spec = sidecar["instances"].get(name, {})
        frame = inverse * inst.cplx_trans
        active = tuple(_region(inst.cell, table.layer(layer)).area() for layer in table.gate)
        rows.append((name, spec.get("model"), spec.get("terminals", {}).get("B"), str(frame), str(inst.cell.bbox()),
                     active, tuple(sorted(spec.get("params", {}).items()))))
    layers = extensions.get("guard_ring").PDKS[table.name]["layers"]
    rows.append(tuple(_region(group.cell, layers[layer]).area() for layer in ("tap", "met1", "nwell")))
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:20]


def _groups(top):
    groups = {}
    for inst in top.each_inst():
        prop = inst.property(props.WELL_GROUP)
        if isinstance(prop, str) and ":" in prop:
            ident, signature = prop.split(":", 1)
            groups.setdefault(ident, []).append((inst, signature))
    return groups


def state(top, sidecar):
    """Return current (instance, members) groups and stale findings (name, reason, box)."""
    members = {}
    for name, inst in instances_by_name(top).items():
        group = inst.property(props.WELL_MEMBER)
        if group:
            members.setdefault(group, {})[name] = inst
    groups = _groups(top)
    current, stale = [], []
    for ident, entries in groups.items():
        attached = members.pop(ident, {})
        if len(entries) > 1:
            stale.extend((inst.cell.name, "duplicate shared tap instance", inst.dbbox()) for inst, _ in entries)
            continue
        inst, signature = entries[0]
        if (not attached or inst.is_regular_array() or
                _signature(attached, sidecar, inst) != signature):
            stale.append((inst.cell.name, "members or body nets changed; regenerate shared well and taps", inst.dbbox()))
        else:
            current.append((inst, attached))
    for attached in members.values():
        for name, inst in attached.items():
            stale.append((name, "shared well and taps are missing", inst.dbbox()))
    return current, stale


def body_terminals(layout, top, sidecar, table):
    """Each member's schematic body probes the shared ring's metal."""
    from .terminals import Terminal, inside_point

    current, _ = state(top, sidecar)
    if not current:
        return []
    metal = extensions.get("guard_ring").PDKS[table.name]["layers"]["met1"]
    terms = []
    for inst, members in current:
        conductors = _region(inst.cell, metal).transformed(inst.cplx_trans)
        for poly in conductors.each_merged():
            at = inside_point(poly, layout.dbu)
            bounds = poly.bbox().to_dtype(layout.dbu)
            terms.extend(Terminal(name, "B", table.layer_name(metal), at, bounds) for name in members)
    return terms


def _region(cell, layer):
    li = cell.layout().find_layer(*layer)
    return db.Region() if li is None else db.Region(cell.begin_shapes_rec(li)).merged()


def _outside(top, excluded, layer):
    li = top.layout().find_layer(*layer)
    if li is None:
        return db.Region()
    out = db.Region(top.shapes(li))
    for inst in top.each_inst():
        if inst not in excluded:
            region = _region(inst.cell, layer)
            for trans in inst.cell_inst.each_cplx_trans():
                out += region.transformed(trans)
    return out.merged()


def _check_clearance(top, table, excluded, generated, inside):
    """Protect unrelated devices, wells and existing wiring before replacing any PCell."""
    diff = table.gate[0]
    tap = "tap" if "tap" in table.layers else diff
    landings = {(layer, cut) for lower, cut, upper in table.connect for layer in (lower, upper)
                if layer in generated}
    layers = {diff, tap, "nwell", "dnwell"} | generated.keys() | {cut for _, cut in landings}
    base = {n: _outside(top, excluded, table.layer(n)) for n in layers}
    box = db.Region(inside)
    for n in (diff, tap, "nwell", "dnwell"):
        if not (box & base[n]).is_empty():
            raise ValueError(f"The group encloses unrelated {n} geometry. Select a smaller or separate group.")
    for name, new in generated.items():
        gap = table.rules.get(name + "_s")
        if name == "nwell":
            gap = table.rules.get("nwell_s_diff", gap)
        margin = math.ceil(gap.value / top.layout().dbu) if gap else 0
        if not (new.sized(margin) & base[name]).is_empty():
            raise ValueError(f"The shared well or tap is too close to existing {name} geometry.")
    for layer, cut in sorted(landings):
        if not generated[layer].interacting(base[cut]).is_empty():
            raise ValueError(f"The shared {layer} would land on an existing {cut} cut.")
    implant_pair = ("nsdm", "psdm") if "nsdm" in table.layers else ("nplus", "pplus")
    a, b = implant_pair
    if not ((generated[a] & base[b]) + (generated[b] & base[a]) + (generated[a] & generated[b])).is_empty():
        raise ValueError("Shared implant fill would overlap an opposite implant.")
    well = generated.get("nwell", db.Region())
    margin = math.ceil(table.um("ndiff_nwell_s") / top.layout().dbu)
    if not (well.sized(margin) & (base[diff] + base[tap])).is_empty():
        raise ValueError("The shared n-well is too close to unrelated active or taps.")
    if not (generated[tap].sized(margin) & (base["nwell"] + base["dnwell"])).is_empty():
        raise ValueError("The shared tap is too close to an unrelated well.")


def _geometry(layout, table, members, specs, kind):
    scratch = db.Layout()
    scratch.dbu = layout.dbu
    guard_ring = extensions.get("guard_ring")
    names = guard_ring.PDKS[table.name]["layers"]
    native = {ld: name for name, ld in table.layers.items()}
    active_name = table.gate[0]
    implant = "psdm" if kind == "ntap" else "nsdm"
    implant_name = native[names[implant]]
    box, active, implants = db.Box(), db.Region(), db.Region()
    for name, inst in members.items():
        spec = specs[name]
        params = dict(inst.pcell_parameters_by_name(), guard=0)
        variant = scratch.create_cell(spec["cell"], spec["library"], params)
        if variant is None or variant.bbox().empty():
            raise ValueError(f"Could not draw {name} without its individual guard ring.")
        if not _region(variant, table.layer("dnwell")).is_empty():
            raise ValueError(f"{name} has a deep well. Use its individual body contact.")
        trans = inst.cplx_trans
        diff = _region(variant, table.layer(active_name)).transformed(trans)
        if diff.is_empty():
            raise ValueError(f"No MOS active geometry found for {name}.")
        if not (active.sized(math.ceil(table.um(active_name + "_s") / layout.dbu)) & diff).is_empty():
            raise ValueError("Member devices are too close on active. Allow spacing before grouping.")
        active += diff
        implants += _region(variant, names[implant]).transformed(trans)
        box += trans * variant.bbox()

    grid = round(table.grid / layout.dbu)
    box = db.Box(box.left // grid * grid, box.bottom // grid * grid,
                 -(-box.right // grid) * grid, -(-box.top // grid) * grid)
    ring = guard_ring.ring(box.to_dtype(layout.dbu), layout.dbu, kind=kind, pdk=table.name)
    tap = ring["tap"]
    distance = math.floor(table.um("lu_max") / layout.dbu)
    if not (active - tap.sized(distance)).is_empty():
        raise ValueError("Some active is beyond the latch-up distance from the ring. Split into smaller groups.")
    if kind == "ntap":
        ring["nwell"] = db.Region(ring["nwell"].bbox())
    # Close narrow gaps between the device implants, leaving their PCell shapes intact.
    half = round(table.um(implant_name + "_s") / (2 * table.grid)) * grid
    ring[implant] = implants.sized(half).sized(-half) - implants
    return {native[names[n]]: reg for n, reg in ring.items()}, box


def make(layout, top, sidecar, table, names):
    """Replace individual guards with a shared contacted ring. Re-running rebuilds the same selected group."""
    placed = instances_by_name(top)
    names = set(names)
    members = {name: placed[name] for name in sorted(names) if name in placed}
    specs = sidecar["instances"]
    if not members or names != members.keys() or not members.keys() <= specs.keys():
        raise ValueError("Select linked core MOS devices.")
    kinds, nets, prior = set(), set(), set()
    for name, inst in members.items():
        spec = specs[name]
        kind = _MODELS.get(table.name, {}).get(spec.get("cell"))
        if (kind is None or spec.get("kind") != "mos" or not inst.is_pcell() or inst.is_regular_array() or
                inst.is_complex() or "guard" not in inst.pcell_parameters_by_name()):
            raise ValueError(f"{name} must be a placed core MOS PCell with a Manhattan transform.")
        kinds.add(kind)
        nets.add(spec["terminals"].get("B"))
        if group := inst.property(props.WELL_MEMBER):
            prior.add(group)
    if len(kinds) != 1 or len(nets) != 1 or not next(iter(nets)):
        raise ValueError("Select devices of one polarity with the same schematic body net.")
    if len(prior) > 1 or any(inst.property(props.WELL_MEMBER) in prior for name, inst in placed.items()
                            if name not in members):
        raise ValueError("Select all members of a single existing well group to regenerate it.")
    if not math.isclose(round(table.grid / layout.dbu) * layout.dbu, table.grid):
        raise ValueError("The layout database unit must represent the PDK grid for shared wells and taps.")
    ident = next(iter(prior), hashlib.sha256(repr(tuple(members)).encode()).hexdigest()[:12])
    existing = _groups(top).get(ident, [])
    if len(existing) > 1:
        raise ValueError("Remove the duplicate shared tap instance before regenerating this group.")
    old = existing[0] if existing else None
    if old and old[1] == _signature(members, sidecar, old[0]):
        return old[0]
    generated, inside = _geometry(layout, table, members, specs, next(iter(kinds)))
    excluded = list(members.values()) + ([old[0]] if old else [])
    _check_clearance(top, table, excluded, generated, inside)
    cell = layout.create_cell(f"well_group_{ident}")
    for layer, region in generated.items():
        cell.shapes(layout.layer(*table.layer(layer))).insert(region)
    for inst in members.values():
        inst.change_pcell_parameters({"guard": 0})
        inst.set_property(props.WELL_MEMBER, ident)
    new = top.insert(db.CellInstArray(cell.cell_index(), db.Trans()))
    new.set_property(props.WELL_GROUP, f"{ident}:{_signature(members, sidecar, new)}")
    if old:
        old_cell = old[0].cell
        old[0].delete()
        if not old_cell.caller_cells():
            layout.delete_cell(old_cell.cell_index())
    return new


def group_new(layout, top, sidecar, table, added):
    """Try a shared tap for each block, polarity and body net among the new devices."""
    from .importer import block_of

    groups = {}
    for name in added:
        spec = sidecar["instances"][name]
        kind = _MODELS.get(table.name, {}).get(spec.get("cell"))
        if kind and spec.get("kind") == "mos":
            groups.setdefault((block_of(name), kind, spec["terminals"].get("B")), []).append(name)
    made, refused = [], []
    for names in groups.values():
        if len(names) < 2:
            continue
        try:
            make(layout, top, sidecar, table, names)
            made.append(names)
        except ValueError as error:
            refused.append((names, str(error)))
    return made, refused
