"""Placed resistors of a schematic as one RES_STRING (``arrays.propose`` and ``arrays.make`` come here for them).

The resistors' nets say what the strings are: resistors end to end are one string, and a net between two of them that
nothing else uses needs no tap, so the units on either side of it are one segment. A feedback divider of XRT and two
series units XRB1, XRB2 becomes ``segments`` "1,2" with the taps VOUT, FB and VSS. Where more than two ends meet, or
at a second string (two matched resistors of several units each), another string starts; a net on several pins of the
block is joined by the router like any other.

Every schematic resistor is one unit, so all of them need the same device and size: LVS compares them one by one.
Copies (m > 1) are parallel units.

The link entry is a matched array's (kind ``array``) with ``units``: {unit number: device}.
"""

from collections import defaultdict

from . import res_string, rules as rules_mod
from .res_string import StringError

CELL = "RES_STRING"


def is_string(spec):
    return bool(spec) and spec.get("kind") == "array" and spec.get("cell") == CELL


def _trails(edges):
    """``edges`` [(name, net, net)] as trails [[(name, from, to), ...]] that use each edge once and are as few as the
    ends allow. In the order given, so the same schematic always gives the same strings."""
    at = defaultdict(list)
    for i, (_, a, b) in enumerate(edges):
        at[a].append(i)
        at[b].append(i)
    used = set()

    def walk(net):
        trail = []
        while True:
            i = next((i for i in at[net] if i not in used), None)
            if i is None:
                return trail
            used.add(i)
            name, a, b = edges[i]
            other = b if net == a else a
            trail.append((name, net, other))
            net = other

    out = []
    order = [net for _, a, b in edges for net in (a, b)]
    for odd in (True, False):           # the ends of chains first, then closed loops
        for net in dict.fromkeys(order):
            while any(i not in used for i in at[net]) and (
                    not odd or sum(i not in used for i in at[net]) % 2):
                out.append(walk(net))
    return out


def _tapped(sidecar, members, edges):
    """The nets of ``edges`` that need a tap: ports, nets of other devices, and where not just two ends meet."""
    ends = defaultdict(int)
    for _, a, b in edges:
        ends[a] += 1
        ends[b] += 1
    out = {net for net, n in ends.items() if n != 2} | (set(sidecar.get("ports", ())) & set(ends))
    for name, spec in sidecar["instances"].items():
        if name not in members and spec.get("kind") != "array":
            out |= set(spec.get("terminals", {}).values()) & set(ends)
    out |= {s["terminals"].get("B") for n, s in sidecar["instances"].items() if n in members} & set(ends)
    return out


def strings(sidecar, names, copies):
    """([segments per string], [device per unit], {pin: net}) of the resistors ``names``."""
    specs = sidecar["instances"]
    edges = [(c, specs[c]["terminals"]["P"], specs[c]["terminals"]["M"]) for n in names for c in copies(specs, n)]
    shorted = [name for name, a, b in edges if a == b]
    if shorted:
        raise StringError("%s has both ends on one net" % shorted[0])
    tapped = _tapped(sidecar, {name for name, _, _ in edges}, edges)
    segments, units, nets = [], [], []
    for trail in _trails(edges):
        counts, pins, run = [], [trail[0][1]], 0
        for i, (name, _, net) in enumerate(trail):
            units.append(name)
            run += 1
            if net in tapped or i == len(trail) - 1:
                counts.append(run)
                pins.append(net)
                run = 0
        segments.append(counts)
        nets.append(pins)
    letters = res_string.LETTERS if len(segments) > 1 else "T"
    if len(segments) > len(letters):
        raise StringError("the resistors make %d separate strings: at most %d" % (len(segments), len(letters)))
    pins = {"%s%d" % (letter, i): net for letter, ns in zip(letters, nets) for i, net in enumerate(ns)}
    return segments, units, pins


def _text(segments):
    """[[1, 1, 1], [1, 2]] -> "3x1/1,2"."""
    return "/".join("%dx%d" % (len(s), s[0]) if len(s) > 2 and len(set(s)) == 1 else ",".join(map(str, s))
                    for s in segments)


def _spread(p):
    """How far apart the centres of a plan's segments (or strings) are, in units."""
    centres = []
    for us in p.groups.values():
        centres.append(sum(p.rows[0].index(u) for u in us) / len(us))
    return max(centres) - min(centres)


def check_members(specs, names, one):
    """Raise StringError unless the resistors can be units of one block. ``one``: {name: its first copy's entry}."""
    pdk = rules_mod.LIBRARY_PDK.get(one[names[0]]["library"])
    first = one[names[0]]
    device = first["cell"].split("__")[-1]
    if device not in res_string.devices(pdk):
        raise StringError("%s is %s: resistor strings are made of %s" % (
            names[0], device, ", ".join(res_string.devices(pdk)) or "nothing on this PDK"))
    for n in names[1:]:
        if one[n]["cell"] != first["cell"]:
            raise StringError("%s is %s and %s is %s: a string's units are one device type" % (
                names[0], first["cell"], n, one[n]["cell"]))
        for key in ("w", "l"):
            a, b = (float(s["params"].get(key, 0)) for s in (first, one[n]))
            if abs(a - b) > 1e-9:
                raise StringError("%s has %s %g and %s %g: a string has equal units. Draw the longer one as several "
                                  "units in series" % (names[0], key.upper(), a, n, b))
    return pdk, device


def propose(sidecar, names, one, copies, layout=None):
    """``arrays.propose`` for resistors."""
    import klayout.db as db
    specs = sidecar["instances"]
    pdk, device = check_members(specs, names, one)
    segments, units, pins = strings(sidecar, names, copies)
    text = _text(segments)
    first = one[names[0]]
    params = {"device": device, "w": float(first["params"].get("w", 0) or 1.0), "l": float(first["params"]["l"]),
              "segments": text, "order": "line", "pattern": "", "rows": 1, "dummies": 1}
    values = {k: params[k] for k in ("segments", "order", "rows", "dummies", "pattern")}
    p = res_string.plan(**values)
    if 1 < len(p.groups) and "?" not in p.groups:
        mixed = res_string.plan(**dict(values, order="centroid"))
        if _spread(mixed) < _spread(p) - 1e-9:
            params["order"], p = "centroid", mixed
    scratch = layout if layout is not None else db.Layout()
    cell = scratch.create_cell("__kt_string_try")
    try:
        drawn = res_string.draw(scratch, cell, pdk=pdk, **params)
    finally:
        scratch.delete_cell(cell.cell_index())
    if first["terminals"].get("B"):
        pins["B"] = first["terminals"]["B"]
    return {"name": "+".join(names), "cell": CELL, "devices": {str(i + 1): n for i, n in enumerate(names)},
            "units": {str(i + 1): n for i, n in enumerate(units)}, "params": params, "terminals": pins,
            "grid": p.pattern.strip("."), "pdk": pdk, "note": res_string.summary(p, device, params["w"], params["l"],
                                                                                drawn["box"])}


def checked(layout, proposal, changes):
    """The proposal's parameters with ``changes`` (order, pattern, rows, dummies), drawn once to see that they work."""
    expected = proposal["params"]
    values = dict(expected, **changes)
    for key in ("device", "w", "l", "segments"):
        if values[key] != expected[key]:
            raise StringError("%s must match the linked schematic (%r)" % (key, expected[key]))
    cell = layout.create_cell("__kt_string_try")
    try:
        res_string.draw(layout, cell, pdk=proposal["pdk"], **values)
    finally:
        layout.delete_cell(cell.cell_index())
    return values


def reconnect(spec, want, names, copies, ports=()):
    """({pin: net} in the updated schematic ``want``, None), or (the old pins, why the block no longer fits it)."""
    try:
        segments, units, pins = strings({"instances": want, "ports": ports}, names, copies)
    except StringError as e:
        return spec["terminals"], str(e)
    if _text(segments) != spec["params"]["segments"] or {str(i + 1): n for i, n in enumerate(units)} != spec["units"]:
        return spec["terminals"], "the resistors' connections changed"
    body = want[copies(want, names[0])[0]]["terminals"].get("B")
    return dict(pins, **({"B": body} if body else {})), None


def unit_bodies(layout, inst, table, units):
    """{device: Region of its units' resistor bodies in the parent's coordinates} of a placed RES_STRING."""
    import klayout.db as db
    from klayout_tools.core import props
    out = {}
    for child in layout.cell(inst.cell_index).each_inst():
        tag = child.property(props.CC_UNIT)
        device = units.get(tag.split(";", 1)[0][len("device="):]) if isinstance(tag, str) else None
        if device:
            body = res_string.resistor_body(layout, child.cell, table)
            out.setdefault(device, db.Region()).insert(body.transformed(inst.cplx_trans * child.cplx_trans))
    return out
