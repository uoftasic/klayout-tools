"""Matched arrays in a schematic-driven layout: placed devices swapped for one CC_ARRAY.

After a schematic import every transistor is its own PCell. ``make`` takes two or more of them (a differential
pair, a mirror) out of the layout and puts one routed CC_ARRAY in their place, each device a letter of the array
(A, B, ...). ``split`` undoes it. The link keeps the schematic's devices as they are and adds the array as an
instance of its own, kind ``array``:

    "XM1+XM2": {"kind": "array", "library": "sky130_tools", "cell": "CC_ARRAY", "model": "CC_ARRAY",
                "params": {...CC_ARRAY parameters...}, "devices": {"A": "XM1", "B": "XM2"},
                "terminals": {"A_D": "N1", "A_G": "VINP", "B_D": "VOUT", "B_G": "VINN", "S": "TAIL", "B": "VSS"}}

The array's connections follow the devices' nets (``connections``): a shared source is the pin ``S``; shared
gates are the pin ``G``; a diode-connected device (gate on its own drain) has no gate pin, so a mirror whose
reference is ``XM1`` has ``A_D`` (also every gate), ``B_D`` and ``S``. The terminals are the array's pins (its met3
trunks and the ring's ``B`` label) on the members' nets, so the connectivity check, the router and Move with routing
take the array as one device. ``DUM`` (the dummies' own
pin, when the devices have separate sources) goes to the body net: the dummies are off either way. LVS
leaves out the dummies (``verify.dummies``: devices with source, gate and drain on one net), so the layout
matches a schematic without them.

    from klayout_tools.matching import arrays
    proposal = arrays.propose(sidecar, ["XM1", "XM2"])           # unit size, pattern, pins: nothing changed yet
    name, inst = arrays.make(layout, top, sidecar, ["XM1", "XM2"])
    arrays.split(layout, top, sidecar, name)

A device the schematic multiplies (``m=4``) is placed by the import as copies ``XM1#1`` .. ``XM1#4``. Any of them
picks the whole device: its letter is ``XM1`` (the schematic's name), its width all copies together, and Make
replaces every copy. ``copies`` gives a letter's placed instances.

The met3 trunks run over the units (CC_ARRAY ``trunks`` "over"), so the array is no larger than its units and
its guard ring; when the array is too narrow for one trunk pitch per net, they go left of it.

Units are sized so each device's total width is a whole number of units (``propose``): the fewest units with at
least two per device whose fingers are wide enough for the array's routing tracks. Routing is drawn on sky130A
only (``matching.rules``), so transistor arrays are made on sky130A.

Resistors become one RES_STRING instead, on both PDKs (``res_arrays``): same link entry, same ``split``.
"""

import math

import klayout.db as db

from klayout_tools.core import props

from . import res_arrays
from . import rules as rules_mod
from .pattern import PatternError, parse_devices
from .pcell import apply_connection, diode_names
from .res_string import StringError

KIND = "array"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_UNITS = 48              # per array, dummies not counted
MAX_SPLIT = 8               # the most units the smallest common width is cut into
GRID = 0.005


class ArrayError(ValueError):
    pass


def name_of(devices):
    """The array's instance name: its devices joined by ``+``."""
    return "+".join(devices)


def is_array(spec):
    return bool(spec) and spec.get("kind") == KIND


def _natural(name):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def placed(top, sidecar):
    """{array name: spec} of the link's arrays that ``top`` holds. The link keeps an array after Split (and an
    undone Make), so that undo and redo find it again: a device is a letter of an array only while it is placed."""
    from klayout_tools.schematic.importer import instances_by_name
    have = instances_by_name(top)
    return {n: s for n, s in sidecar["instances"].items() if is_array(s) and n in have}


def base(name):
    """The schematic device of an instance name: ``XM1#3`` (a copy, m > 1) is ``XM1``."""
    head, sep, k = name.rpartition("#")
    return head if sep and k.isdigit() else name


def copies(instances, device):
    """The link's instances of schematic device ``device``: itself, or its copies ``device#k`` (m > 1)."""
    if device in instances:
        return [device]
    return sorted((n for n in instances if "#" in n and base(n) == device), key=_natural)


def members(spec, instances):
    """Every instance name the array ``spec`` stands for, all copies of each letter's device."""
    return [n for d in spec["devices"].values() for n in copies(instances, d)]


def owners(arrays_, instances):
    """{instance name: array name} of ``arrays_`` ({name: spec}), copies included; ``instances``: the link's."""
    return {n: name for name, spec in arrays_.items() for n in members(spec, instances)}


def _members(sidecar, names, top=None):
    """The schematic devices of ``names`` (copies of one device count once), checked; sorted."""
    specs = sidecar["instances"]
    taken = owners(placed(top, sidecar) if top is not None else
                   {n: s for n, s in specs.items() if is_array(s)}, specs)
    devices = []
    for n in names:
        d = n if n in specs and is_array(specs[n]) else base(n)
        if d not in devices:
            devices.append(d)
    names = sorted(devices, key=_natural)
    if len(names) < 2:
        raise ArrayError("Pick two or more devices for a matched array (copies of one device, m > 1, are one).")
    for n in names:
        spec = specs.get(n)
        if spec is not None and is_array(spec):
            raise ArrayError("%s is already a matched array." % n)
        cs = copies(specs, n)
        if not cs:
            raise ArrayError("%s is not a device of the schematic." % n)
        held = next((taken[c] for c in cs if c in taken), None)
        if held:
            raise ArrayError("%s is already in matched array %s." % (n, held))
    one = {n: specs[copies(specs, n)[0]] for n in names}
    kinds = {n: spec.get("kind") for n, spec in one.items()}
    resistors = all(kind == "res" for kind in kinds.values())
    if not resistors:
        other = next((n for n in names if kinds[n] != "mos"), None)
        if other:
            raise ArrayError("%s is not a transistor: an array is made of transistors, or of resistors only." % other)
        if len(names) > len(LETTERS):
            raise ArrayError("An array holds %d devices at most." % len(LETTERS))
    first = one[names[0]]
    for n in names[1:] if not resistors else ():
        s = one[n]
        if (s["library"], s["cell"]) != (first["library"], first["cell"]):
            raise ArrayError("%s is %s and %s is %s: an array's devices are one device type."
                             % (names[0], first["cell"], n, s["cell"]))
        if abs(float(s["params"].get("l", 0)) - float(first["params"].get("l", 0))) > 1e-9:
            raise ArrayError("%s has L %g and %s L %g: an array's devices have one length."
                             % (names[0], first["params"]["l"], n, s["params"]["l"]))
    bodies = {one[n]["terminals"].get("B") for n in names}
    if len(bodies) > 1:
        raise ArrayError("The devices' bodies are on %s: one array has one guard ring, so one body net."
                         % ", ".join(sorted(str(b) for b in bodies)))
    return names


def total_width(spec, count=1):
    """A MOS device's total width in um (Magic's ``w`` is per finger), times ``count`` copies."""
    p = spec["params"]
    return float(p["w"]) * int(p.get("nf", 1) or 1) * count


def _spec(specs, device):
    """The link entry of a schematic device (its first copy when m > 1)."""
    return specs[copies(specs, device)[0]]


def connections(sidecar, letters):
    """(source, gate, diode) the devices' nets ask of the array: ``source`` "common" if every source is one
    net, else "separate"; ``gate`` "common" if every gate is one net and at most one device is diode-connected
    (gate on its own drain), else "separate"; ``diode`` the letters of the diode-connected devices, as one
    string ("A", "A B")."""
    specs = sidecar["instances"]
    nets = {l: _spec(specs, n)["terminals"] for l, n in letters.items()}
    source = "common" if len({t["S"] for t in nets.values()}) == 1 else "separate"
    diode = sorted(l for l, t in nets.items() if t["G"] == t["D"])
    one_gate = len({t["G"] for t in nets.values()}) == 1
    gate = "common" if one_gate and len(diode) <= 1 else "separate"
    return source, gate, " ".join(diode)


def terminals(sidecar, letters, source, gate="separate", diode=""):
    """The array's pins on the members' nets: {pin: net}. A diode-connected device has no gate pin (its gate is
    its drain pin); a common gate is the one pin ``G``, or the diode device's drain pin."""
    specs = sidecar["instances"]
    diode = diode_names(diode)
    out = {}
    for letter, n in letters.items():
        t = _spec(specs, n)["terminals"]
        out["%s_D" % letter] = t["D"]
        if gate == "separate" and letter not in diode:
            out["%s_G" % letter] = t["G"]
        if source == "separate":
            out["%s_S" % letter] = t["S"]
    first = _spec(specs, next(iter(letters.values())))["terminals"]
    if gate == "common" and not diode:
        out["G"] = first["G"]
    if source == "common":
        out["S"] = first["S"]
    if first.get("B"):
        out["B"] = first["B"]
        if source == "separate":
            out["DUM"] = first["B"]
    return out


def _units(widths):
    """Candidate (unit width, {name: count}) by the number of units, fewest first."""
    q = [int(round(w / GRID)) for w in widths.values()]
    if min(q) <= 0:
        raise ArrayError("A device has no width.")
    g = 0
    for v in q:
        g = math.gcd(g, v)
    out = []
    for k in range(1, MAX_SPLIT + 1):
        if g % k:
            continue
        u = g // k
        counts = {n: int(round(w / GRID)) // u for n, w in widths.items()}
        if sum(counts.values()) <= MAX_UNITS:
            out.append((u * GRID, counts))
    return out


def _try(layout, params):
    """Draw ``params`` into a scratch cell; raises PatternError (or ValueError) with the reason it can't."""
    from .pcell import draw
    cell = layout.create_cell("__kt_array_try")
    try:
        return draw(layout, cell, params)
    finally:
        layout.delete_cell(cell.cell_index())


def base_params(unit, unit_params, devices, source, trunks="over", gate="separate", diode=""):
    return {"trunks": trunks, "unit": unit, "unit_params": unit_params, "devices": devices, "style": "optimized", "rows": 0,
            "cols": 0, "override": "", "dummies": "ring", "gap_x": 0.0, "gap_y": 0.0, "seed": 1, "labels": True,
            "route": "tracks", "source": source, "gate": gate, "diode": diode,
            "dummy_tie": "S" if source == "common" else "DUM", "variation": "", "array_ring": "auto"}


def propose(sidecar, names, layout=None, top=None):
    """What ``make`` would draw for ``names``, without changing anything: {"name", "devices" {letter: device},
    "params" (CC_ARRAY), "terminals" {pin: net}, "library", "grid", "note"}. Raises ArrayError when they can't
    be one array. ``top``: the cell, so that only arrays it holds count (else every array of the link)."""
    libraries = _libraries()
    names = _members(sidecar, names, top)
    specs = sidecar["instances"]
    first = _spec(specs, names[0])
    pdk = rules_mod.LIBRARY_PDK.get(first["library"])
    if first["kind"] == "res":
        try:
            return dict(res_arrays.propose(sidecar, names, {n: _spec(specs, n) for n in names}, copies, layout),
                        library=libraries.NAMES.get(pdk))
        except StringError as e:
            raise ArrayError("No resistor string of %s: %s" % (", ".join(names), e)) from e
    rules = rules_mod.for_library(first["library"])
    if not (rules and "route" in rules):
        raise ArrayError("Matched arrays are routed on sky130A only so far (%s is on %s)."
                         % (names[0], pdk or first["library"]))
    letters = dict(zip(LETTERS, names))
    nets = {n: _spec(specs, n)["terminals"] for n in names}
    source, gate, diode = connections(sidecar, letters)
    unit = "%s/%s" % (first["library"], first["cell"])
    l = float(first["params"]["l"])
    widths = {n: total_width(_spec(specs, n), len(copies(specs, n))) for n in names}
    scratch = layout if layout is not None else db.Layout()
    reasons = []
    for u, counts in _units(widths):
        if min(counts.values()) < 2 and sum(1 for c in counts.values() if c == 1) > 1:
            continue
        devices = ",".join("%s:%d" % (letter, counts[n]) for letter, n in letters.items())
        for nf in (1, 2):
            w = round(u / nf / GRID) * GRID
            if abs(w * nf - u) > 1e-9 or w < 0.42:
                continue
            drawn = None
            for trunks in ("over", "left"):        # over the units when they are wide enough for the trunks
                params = base_params(unit, "w=%g l=%g nf=%d guard=0" % (w, l, nf), devices, source, trunks, gate, diode)
                try:
                    drawn = _try(scratch, params)
                    break
                except (PatternError, ValueError) as e:
                    reasons.append("%d units of w %g nf %d, trunks %s: %s"
                                   % (sum(counts.values()), w, nf, trunks, e))
            if drawn is None:
                continue
            note = "%s: %s units of W %g (%s), trunks %s" % (
                ", ".join("%s %s" % (letter, n) for letter, n in letters.items()),
                "/".join(str(counts[n]) for n in names), u,
                "nf 1" if nf == 1 else "%d fingers of %g" % (nf, w),
                "over the units" if params["trunks"] == "over" else "left of the array")
            return {"name": name_of(names), "devices": letters, "params": params,
                    "terminals": terminals(sidecar, letters, source, gate, diode), "library": libraries.NAMES.get(pdk),
                    "grid": " / ".join(drawn["pattern"].grid), "note": note}
    raise ArrayError("No unit size draws an array of %s: %s" % (", ".join(names),
                                                              "; ".join(reasons[-3:]) or "the widths don't divide"))


def _error_cell(layout, cell):
    from klayout_tools.core import overlays
    li = layout.find_layer(*overlays.PCELL_ERROR)
    if li is None:
        return None
    for sh in cell.shapes(li).each():
        if sh.is_text():
            return sh.text.string
    return None


def make(layout, top, sidecar, names, params=None, at=None):
    """Replace the placed devices ``names`` in ``top`` by one CC_ARRAY (``propose``; ``params`` changes its
    CC_ARRAY parameters) centred where they were, or at ``at`` (a DPoint). Updates ``sidecar`` (the link's
    dict for ``top``) in place. The caller wraps it in an undo transaction. Returns (name, instance)."""
    libraries = _libraries()
    from klayout_tools.schematic.importer import GAP as GAP_UM, PREFIX, instance_name as importer_name, \
        instances_by_name
    proposal = propose(sidecar, names, layout, top)
    cell_name = proposal.get("cell", "CC_ARRAY")
    if params and cell_name == res_arrays.CELL:
        try:
            proposal["params"] = res_arrays.checked(layout, proposal, params)
        except StringError as e:
            raise ArrayError("The string can't be drawn: %s" % e) from e
    elif params:
        expected = proposal["params"]
        values = dict(expected, **params)
        preset = values.pop("connection", "custom")
        try:
            if preset != "custom":
                try:
                    source, gate, diode, tie = apply_connection(preset, values["devices"])
                except KeyError as e:
                    raise ValueError(f"Unknown connection preset {preset!r}") from e
                values.update(source=source, gate=gate, diode=diode, dummy_tie=tie)
            values["diode"] = " ".join(sorted(set(diode_names(values["diode"]))))
            if {letter for letter, _ in parse_devices(values["devices"])} != proposal["devices"].keys():
                raise ValueError("Device letters must match the linked schematic")
            for key in ("source", "gate", "diode", "dummy_tie", "route"):
                if values[key] != expected[key]:
                    raise ValueError(f"{key} must match the linked schematic ({expected[key]!r})")
            _try(layout, values)
        except (PatternError, ValueError) as e:
            raise ArrayError("The array can't be drawn: %s" % e) from e
        proposal["params"] = values
    libraries.register()
    have = instances_by_name(top)
    members_ = members(proposal, sidecar["instances"])
    box = db.DBox()
    for n in members_:
        if n in have:
            box += have[n].dbbox()
    cell = layout.create_cell(cell_name, proposal["library"], proposal["params"])
    if cell is None:
        raise ArrayError("Library %s has no %s: is klayout-tools registered?" % (proposal["library"], cell_name))
    err = _error_cell(layout, cell)
    if err:
        raise ArrayError(err)
    own = cell.dbbox()
    centre = at or (box.center() if not box.empty() else db.DPoint(0, 0))
    d = db.DVector(centre.x - own.center().x, centre.y - own.center().y)
    if at is None:
        # where the devices were, unless the (larger) array would overlap other cells: then parked below them,
        # as an import parks new devices
        others = db.DBox()
        for i in top.each_inst():
            if i.dbbox() is not None and importer_name(i) not in members_:
                others += i.dbbox()
        clear = GAP_UM
        if not others.empty() and own.moved(d).enlarged(clear, clear).overlaps(others):
            left = box.left if not box.empty() else others.left
            d = db.DVector(left - own.left, others.bottom - clear - own.top)
    d = db.DVector(round(d.x / GRID) * GRID, round(d.y / GRID) * GRID)
    inst = top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(d)))
    inst.set_property(props.SDL_INSTANCE, PREFIX + proposal["name"])
    for n in members_:
        if n in have:
            have[n].delete()
    # arrays of the link not placed (split, or made and undone) that share a device are dropped
    for other, spec in list(sidecar["instances"].items()):
        if is_array(spec) and other != proposal["name"] and set(spec["devices"].values()) & set(proposal["devices"].values()) \
                and other not in have:
            del sidecar["instances"][other]
    sidecar["instances"][proposal["name"]] = {
        "kind": KIND, "model": cell_name, "library": proposal["library"], "cell": cell_name,
        "params": proposal["params"], "devices": proposal["devices"], "terminals": proposal["terminals"],
        **({"units": proposal["units"]} if "units" in proposal else {})}
    return proposal["name"], inst


def split(layout, top, sidecar, name):
    """Put the devices of array ``name`` back as their own PCells (every copy of a multiplied one), side by side
    where the array was, and remove the array from ``top``. The link keeps its entry (``placed``), so undoing the split brings it back whole.
    Returns the device names."""
    from klayout_tools.schematic.importer import GAP, PREFIX, instances_by_name
    spec = sidecar["instances"].get(name)
    inst = instances_by_name(top).get(name)
    if not is_array(spec) or inst is None:
        raise ArrayError("%s is not a matched array of this cell." % name)
    box = inst.dbbox() if inst is not None else db.DBox(0, 0, 0, 0)
    names = members(spec, sidecar["instances"])
    cells = []
    for n in names:
        m = sidecar["instances"][n]
        c = layout.create_cell(m["cell"], m["library"], m["params"])
        if c is None:
            raise ArrayError("Library %s has no PCell %s (is it registered?)" % (m["library"], m["cell"]))
        cells.append((n, c))
    width = sum(c.dbbox().width() for _, c in cells) + GAP * (len(cells) - 1)
    x = box.center().x - width / 2
    for n, c in cells:
        b = c.dbbox()
        t = db.DTrans(db.DVector(round((x - b.left) / GRID) * GRID,
                                 round((box.center().y - b.center().y) / GRID) * GRID))
        placed = top.insert(db.DCellInstArray(c.cell_index(), t))
        placed.set_property(props.SDL_INSTANCE, PREFIX + n)
        x += b.width() + GAP
    if inst is not None:
        inst.delete()
    return names


def carry(old, want, placed_names=None, ports=()):
    """Keep the arrays of ``old`` (a link's instances before a schematic update) in ``want`` (after it), their
    pins on the members' new nets. Returns {array: reason} for placed arrays (``placed_names``; default: all)
    the update broke (a member gone, or one whose size, length or body changed): they stay placed, and the
    report asks to split and make them again. ``ports``: the schematic's, which a resistor string needs a tap for."""
    broken = {}
    for name, spec in old.items():
        if not is_array(spec):
            continue
        if placed_names is not None and name not in placed_names:
            if all(copies(want, n) for n in spec["devices"].values()):
                want[name] = dict(spec)          # kept for undo and redo, not checked
            continue
        devices = list(spec["devices"].values())
        gone = [n for n in devices if not copies(want, n)]
        if gone:
            broken[name] = "%s no longer in the schematic" % ", ".join(gone)
        else:
            def size(specs, n):
                cs = copies(specs, n)
                return (len(cs), specs[cs[0]].get("params"), specs[cs[0]].get("cell")) if cs else None
            changed = [n for n in devices if size(old, n) != size(want, n)]
            if changed:
                broken[name] = "%s changed size" % ", ".join(changed)
            bodies = {_spec(want, n)["terminals"].get("B") for n in devices}
            if len(bodies) > 1:
                broken[name] = "the bodies are now on %s" % ", ".join(sorted(str(b) for b in bodies))
        kept = dict(spec)
        present = {letter: n for letter, n in spec["devices"].items() if copies(want, n)}
        if not gone and res_arrays.is_string(spec):
            kept["terminals"], why = res_arrays.reconnect(spec, want, devices, copies, ports)
            if why:
                broken.setdefault(name, why)
        elif not gone:
            now = connections({"instances": want}, present)
            params = spec["params"]
            saved = (params.get("source", "common"), params.get("gate", "separate"),
                     " ".join(sorted(set(diode_names(params.get("diode"))))))
            if "gate" in params and now != saved:
                broken[name] = "the devices' source, gate or diode connections changed"
            kept["terminals"] = terminals({"instances": want}, present, spec["params"].get("source", "common"),
                                          spec["params"].get("gate", "separate"), spec["params"].get("diode", ""))
        want[name] = kept
    return broken


def unit_devices(layout, inst, table):
    """{letter: Region of gates (diffusion under poly) in the parent's coordinates} of a placed CC_ARRAY, from
    its units' ``device=`` property (``placer``); ``table``: the PDK's rules (``klayout_tools.pdk``)."""
    cell = layout.cell(inst.cell_index)
    diff_l, poly_l = table.gate
    layers = [layout.find_layer(*table.layer(n)) for n in (diff_l, poly_l)]
    out = {}
    for child in cell.each_inst():
        tag = child.property(props.CC_UNIT)
        if not isinstance(tag, str) or not tag.startswith("device="):
            continue
        letter = tag.split(";", 1)[0][len("device="):]
        if letter == "dummy" or None in layers:
            continue
        diff, poly = (db.Region(child.cell.begin_shapes_rec(li)) for li in layers)
        out.setdefault(letter, db.Region()).insert((diff & poly).transformed(inst.cplx_trans * child.cplx_trans))
    return {k: v.merged() for k, v in out.items()}


# schematic reaches this module through its extension registry (it builds on schematic, not the other way round)
def _libraries():
    # klayout_tools.libraries builds on this package (its CC_ARRAY PCell): look it up at call time, not by an import
    import importlib
    return importlib.import_module("klayout_tools.libraries")


def _register():
    import sys
    from klayout_tools.schematic import extensions
    extensions.register("arrays", sys.modules[__name__])


_register()
