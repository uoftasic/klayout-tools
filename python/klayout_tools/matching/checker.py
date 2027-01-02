"""The constraint checker (roadmap MAT-2): the layout against its constraint file (``schematic.constraints``).

Every device is measured by its gates (diffusion under poly; a poly resistor by its body) in top coordinates:
their area-weighted centroid,
their total area, their bounding box and the direction of their stripes. Then:

* **match** groups: the devices' gate stripes run the same way; ``ratio`` (or equal sizes, without one) holds
  within 1 %; ``common_centroid``: every device's centroid within ``tol`` of the group's; ``interdigitated``:
  the devices' gate boxes overlap (their fingers are interleaved); ``adjacent``: next to each other, no more than
  ``gap`` apart;
* **symmetry**: one axis for the group (the mean of the pairs' midpoints and the devices on it); each pair's
  midpoint on it, its two devices level with each other, the same size; each ``self`` device centred on it;
* **net classes**: the net's own routing (the top cell's shapes, not the devices') no narrower than ``width``
  where it runs as a wire (at least twice that long: landing pads and via metal don't count), no closer than
  ``spacing`` to any other net on the same layer (the voltage-aware spacing of a high-voltage class), and
  ``vias`` cuts in every via; ``match_length``: the routed lengths of the class's nets within that fraction of
  each other; ``max_resistance``: pad to devices (``power.analysis.net``), when the net has a port;
* **shield**: the net's routing on the given layers flanked by the shield net: the share of a band around it
  (``band`` um wide, from the net's spacing rule when it has one) that the shield net covers, at least ``shield_cover``.

Each finding is (group, message, DBox); ``schematic.check`` adds them to its result (``constraints``) and to
its marker database, so the Verify tab and live check show them.

    from klayout_tools.matching import checker
    findings = checker.check(layout, top, sidecar, table, constraints)
"""

import klayout.db as db

from klayout_tools.schematic import extensions
from klayout_tools.schematic.terminals import gates_run_in_y

from . import res_arrays, res_string

TOL = 0.05              # um: centroids that coincide
GAP = 2.0               # um: "adjacent"
RATIO_TOL = 0.01
SHIELD_BAND = 0.6       # um around the shielded net
SHIELD_COVER = 0.6
MOS_KINDS = ("mos", "labels")
RESISTOR_KIND = "res"


class Device:
    """A placed device seen by its gates, in top coordinates."""

    part = "gate"           # what was measured, for messages

    def __init__(self, name, inst, layout, table, gates=None):
        """``gates``: the device's gate region in top coordinates, when it is not all of ``inst`` (a letter of a
        matched array)."""
        member, strips = gates is not None, None
        if gates is None:
            diff_l, poly_l = table.gate
            cell = layout.cell(inst.cell_index)
            reg = {}
            for n in (diff_l, poly_l):
                li = layout.find_layer(*table.layer(n))
                reg[n] = db.Region(cell.begin_shapes_rec(li)) if li is not None else db.Region()
            gates = (reg[diff_l] & reg[poly_l]).merged().transformed(inst.cplx_trans)
            strips = (reg[diff_l] - reg[poly_l]).merged().transformed(inst.cplx_trans).interacting(gates.sized(1))
        self.name, self.inst = name, inst
        dbu = layout.dbu
        self.box = gates.bbox().to_dtype(dbu) if member and not gates.is_empty() else inst.dbbox()
        self.area = gates.area() * dbu * dbu
        if gates.is_empty():
            self.centroid, self.gate_box, self.vertical = self.box.center(), self.box, None
            return
        sx = sy = 0.0
        for p in gates.each():
            for t in p.decompose_trapezoids():
                a = t.area()
                c = t.bbox().center()
                sx += a * c.x
                sy += a * c.y
        total = gates.area()
        self.centroid = db.DPoint(sx / total * dbu, sy / total * dbu)
        self.gate_box = gates.bbox().to_dtype(dbu)
        if strips is not None:
            self.vertical = gates_run_in_y(gates, strips)
        else:                                           # an array's units, in rows and columns: by the gates' shape
            self.vertical = sum(p.bbox().height() >= p.bbox().width() for p in gates.each()) * 2 >= gates.count()


def devices(layout, top, sidecar, table):
    """{instance name (upper case): Device} of the linked devices in ``top``."""
    from klayout_tools.schematic.importer import instances_by_name
    out, resistors = {}, {}         # a resistor: [(its instance, its body in top, its own outline unless in a block)]
    for name, inst in instances_by_name(top).items():
        spec = sidecar["instances"].get(name)
        if spec and spec.get("kind") in MOS_KINDS:
            out[name.upper()] = Device(name, inst, layout, table)
        elif spec and spec.get("kind") == RESISTOR_KIND:
            body = res_string.resistor_body(layout, layout.cell(inst.cell_index), table)
            if not body.is_empty():
                resistors.setdefault(name.split("#")[0], []).append(
                    (inst, body.transformed(inst.cplx_trans), inst.dbbox()))
        elif spec and spec.get("kind") == "array":
            # each device of a matched array is its letter's units (matching.arrays)
            if res_arrays.is_string(spec):
                for member, body in res_arrays.unit_bodies(layout, inst, table, spec["units"]).items():
                    resistors.setdefault(member.split("#")[0], []).append((inst, body, None))
                continue
            from .arrays import unit_devices
            for letter, gates in unit_devices(layout, inst, table).items():
                member = spec["devices"].get(letter)
                if member:
                    out[member.upper()] = Device(member, inst, layout, table, gates)
    for name, copies in resistors.items():          # all copies of a resistor are one device
        bodies = db.Region()
        for _, body, _ in copies:
            bodies.insert(body)
        dev = out[name.upper()] = Device(name, copies[0][0], layout, table, bodies.merged())
        dev.part = "body"
        for _, _, outline in copies:
            dev.box += outline or dev.box
    return out


def _box_of(devs):
    b = db.DBox()
    for d in devs:
        b += d.box
    return b


def _lookup(group, names, devs, findings, what):
    out = []
    for n in names:
        d = devs.get(n.upper())
        if d is None:
            findings.append((group, "%s %s is not placed in the layout" % (what, n), None))
        else:
            out.append(d)
    return out


def _check_match(m, devs, findings, tol, gap):
    group = "match %s" % m.get("name", "")
    ds = _lookup(group, m["devices"], devs, findings, "device")
    if len(ds) < 2:
        return
    box = _box_of(ds)
    dirs = {d.vertical for d in ds if d.vertical is not None}
    if len(dirs) > 1:
        findings.append((group, "%s run both ways: %s" % (
            "gate stripes" if ds[0].part == "gate" else "resistors",
            ", ".join("%s %s" % (d.name, "vertical" if d.vertical else "horizontal") for d in ds)), box))
    ratio = m.get("ratio") or [1] * len(ds)
    if len(ratio) == len(ds) and all(d.area for d in ds):
        base = ds[0].area / ratio[0]
        off = [(d, d.area / r / base - 1) for d, r in zip(ds, ratio)]
        bad = [(d, e) for d, e in off if abs(e) > RATIO_TOL]
        if bad:
            findings.append((group, "%s area off the ratio %s: %s" % (
                ds[0].part, ":".join("%g" % r for r in ratio), ", ".join("%s %+.1f%%" % (d.name, 100 * e) for d, e in bad)),
                box))
    style = m.get("style", "adjacent")
    if style == "common_centroid":
        total = sum(d.area for d in ds) or 1.0
        cx = sum(d.centroid.x * d.area for d in ds) / total
        cy = sum(d.centroid.y * d.area for d in ds) / total
        worst = max(ds, key=lambda d: d.centroid.distance(db.DPoint(cx, cy)))
        dist = worst.centroid.distance(db.DPoint(cx, cy))
        if dist > tol:
            findings.append((group, "not a common centroid: %s's centroid is %.3f um from the group's" % (
                worst.name, dist), box))
    elif style == "interdigitated":
        for i, a in enumerate(ds):
            for b in ds[i + 1:]:
                if not a.gate_box.overlaps(b.gate_box):
                    findings.append((group, "not interdigitated: %s and %s do not interleave" % (a.name, b.name),
                                     box))
    else:
        for d in ds:
            others = [o for o in ds if o is not d]
            near = min(_distance(d.box, o.box) for o in others)
            if near > gap:
                findings.append((group, "not adjacent: %s is %.2f um from the nearest of the group" % (d.name, near),
                                 box))


def _distance(a, b):
    dx = max(0.0, max(a.left, b.left) - min(a.right, b.right))
    dy = max(0.0, max(a.bottom, b.bottom) - min(a.top, b.top))
    return (dx * dx + dy * dy) ** 0.5


def _check_symmetry(s, devs, findings, tol):
    group = "symmetry %s" % s.get("name", "")
    vertical = s.get("axis", "vertical") == "vertical"
    pairs = []
    for a, b in s["pairs"]:
        got = _lookup(group, [a, b], devs, findings, "device")
        if len(got) == 2:
            pairs.append(tuple(got))
    selfs = _lookup(group, s.get("self") or [], devs, findings, "device")
    along = (lambda p: p.x) if vertical else (lambda p: p.y)
    across = (lambda p: p.y) if vertical else (lambda p: p.x)
    centres = [(along(a.box.center()) + along(b.box.center())) / 2 for a, b in pairs] + \
              [along(d.box.center()) for d in selfs]
    if not centres:
        return
    axis = sum(centres) / len(centres)
    where = "x = %.3f" % axis if vertical else "y = %.3f" % axis
    for a, b in pairs:
        box = _box_of([a, b])
        mid = (along(a.box.center()) + along(b.box.center())) / 2
        if abs(mid - axis) > tol:
            findings.append((group, "%s/%s: their midpoint is %.3f um off the axis (%s)" % (
                a.name, b.name, mid - axis, where), box))
        if abs(across(a.box.center()) - across(b.box.center())) > tol:
            findings.append((group, "%s/%s: not level, %.3f um apart across the axis" % (
                a.name, b.name, across(a.box.center()) - across(b.box.center())), box))
        if a.inst == b.inst:
            # two letters of one matched array interleave (ABBA): the same gate area, mirrored, is the test
            if a.area and abs(a.area - b.area) > RATIO_TOL * a.area:
                findings.append((group, "%s/%s: different gate areas in their array (%.3f and %.3f um2)" % (
                    a.name, b.name, a.area, b.area), box))
        elif abs(a.box.width() - b.box.width()) > tol or abs(a.box.height() - b.box.height()) > tol:
            findings.append((group, "%s/%s: different sizes (%.3f x %.3f and %.3f x %.3f um)" % (
                a.name, b.name, a.box.width(), a.box.height(), b.box.width(), b.box.height()), box))
    for d in selfs:
        off = along(d.box.center()) - axis
        if abs(off) > tol:
            findings.append((group, "%s is %.3f um off the axis (%s)" % (d.name, off, where), d.box))


def _routing(layout, top, table, l2n, regions, net_name, ports, terms):
    """{layer: Region} of the net's own routing: the top cell's shapes on the net, by layer name."""
    from klayout_tools.schematic.check import port_terminals
    probe = None
    for t in port_terminals(layout, top, [net_name], table) + terms:
        reg = regions.get(t.layer)
        if reg is not None:
            probe = l2n.probe_net(reg, t.at)
            if probe is not None:
                break
    if probe is None:
        return None
    out = {}
    for layer, reg in regions.items():
        li = layout.find_layer(*table.layer(layer)) if layer in table.layers else None
        if li is None:
            continue
        own = db.Region(top.shapes(li))
        if own.is_empty():
            continue
        out[layer] = (l2n.shapes_of_net(probe, reg, True) & own).merged()
    return out


def _probe_of(l2n, regions, layout, top, table, net_name, terms):
    from klayout_tools.schematic.check import port_terminals
    for t in port_terminals(layout, top, [net_name], table) + terms:
        reg = regions.get(t.layer)
        if reg is not None:
            probe = l2n.probe_net(reg, t.at)
            if probe is not None:
                return probe
    return None


def _length(region):
    """The routed length of wires: half their perimeter, less their width, summed."""
    total = 0
    for p in region.each():
        b = p.bbox()
        total += max(b.width(), b.height())
    return total


def _check_class(name, rules, layout, top, table, sidecar, l2n, regions, terms_of, findings, metals, cuts):
    group = "net class %s" % name
    dbu = layout.dbu
    lengths = {}
    for net in rules["nets"]:
        routing = _routing(layout, top, table, l2n, regions, net, sidecar.get("ports", []), terms_of(net))
        if routing is None:
            findings.append((group, "net %s is not in the layout" % net, None))
            continue
        if "width" in rules:
            w = int(round(rules["width"] / dbu))
            for layer in metals:
                r = routing.get(layer)
                if r is None or r.is_empty():
                    continue
                narrow = r.width_check(w, False, db.Metrics.Projection).polygons(1)
                for p in narrow.merged().each():
                    b = p.bbox()
                    if max(b.width(), b.height()) < 2 * w:
                        continue                 # a landing pad or a via's metal, not a wire
                    findings.append((group, "%s on %s narrower than %.3f um" % (net, layer, rules["width"]),
                                     b.to_dtype(dbu)))
        if "spacing" in rules:
            sp = int(round(rules["spacing"] / dbu))
            for layer in metals:
                r = routing.get(layer)
                if r is None or r.is_empty():
                    continue
                li = layout.find_layer(*table.layer(layer))
                everything = db.Region(top.begin_shapes_rec(li)).merged()
                own = l2n.shapes_of_net(_probe_of(l2n, regions, layout, top, table, net, terms_of(net)),
                                        regions[layer], True)
                others = everything - own.sized(1)
                close = r.separation_check(others, sp, False, db.Metrics.Projection).polygons(1)
                for p in close.merged().each():
                    findings.append((group, "%s on %s closer than %.3f um to another net" % (
                        net, layer, rules["spacing"]), p.bbox().to_dtype(dbu)))
        if "vias" in rules:
            for cut in cuts:
                r = routing.get(cut)
                if r is None or r.is_empty():
                    continue
                try:
                    space = table.um(cut + "_s")
                except (KeyError, ValueError):
                    space = 0.3
                halo = int(round(space / dbu / 2)) + 2
                for cluster in r.sized(halo).merged().each():
                    n = r.interacting(db.Region(cluster)).count()
                    if n < rules["vias"]:
                        findings.append((group, "%s: a %s via of %d cut%s, the class wants %d" % (
                            net, cut, n, "" if n == 1 else "s", rules["vias"]), cluster.bbox().to_dtype(dbu)))
        lengths[net] = sum(_length(routing[m]) for m in metals if m in routing) * dbu
    if "match_length" in rules and len(lengths) >= 2:
        lo, hi = min(lengths.values()), max(lengths.values())
        if hi > 0 and (hi - lo) / hi > rules["match_length"]:
            findings.append((group, "routed lengths differ by %.0f%% (%s), the class allows %.0f%%" % (
                100 * (hi - lo) / hi, ", ".join("%s %.2f um" % kv for kv in sorted(lengths.items())),
                100 * rules["match_length"]), None))


def shield_band(wires, shield, band, spacing, dbu):
    """The share of the band beside ``wires`` (Region) that ``shield`` (Region) covers: ``band`` um from the wires, or from
    the ``spacing`` (um) other nets keep to them by rule, where no shield can be. None without a band."""
    gap = wires.sized(int(round(spacing / dbu))) if spacing else wires
    ring = wires.sized(int(round((spacing + band) / dbu))) - gap
    return None if ring.is_empty() else (ring & shield).area() / ring.area()


def _check_shield(s, layout, top, table, sidecar, l2n, regions, terms_of, findings, metals, band, cover, spacing=0.0):
    group = "shield %s" % s["net"]
    net = _routing(layout, top, table, l2n, regions, s["net"], (), terms_of(s["net"]))
    shield = _routing(layout, top, table, l2n, regions, s["with"], (), terms_of(s["with"]))
    if net is None or shield is None:
        findings.append((group, "%s or %s is not in the layout" % (s["net"], s["with"]), None))
        return
    dbu = layout.dbu
    for layer in s.get("layers") or metals:
        r = net.get(layer)
        if r is None or r.is_empty():
            continue
        got = shield_band(r, shield.get(layer, db.Region()), band, spacing, dbu)
        if got is not None and got < cover:
            findings.append((group, "%s on %s: %.0f%% of a %.2f um band around it is %s" % (
                s["net"], layer, 100 * got, band, s["with"]), r.bbox().to_dtype(dbu)))


def check(layout, top, sidecar, table, constraints, l2n=None, regions=None, tol=TOL, gap=GAP,
          band=SHIELD_BAND, shield_cover=SHIELD_COVER):
    """[(group, message, DBox or None)]: where the layout breaks ``constraints``."""
    findings = []
    devs = devices(layout, top, sidecar, table)
    for m in constraints.match:
        _check_match(m, devs, findings, tol, gap)
    for s in constraints.symmetry:
        _check_symmetry(s, devs, findings, tol)
    if not (constraints.net_classes or constraints.shield):
        return findings
    if l2n is None:
        from klayout_tools.schematic.check import extract
        l2n, regions = extract(layout, top, table)
    from klayout_tools.schematic.terminals import terminals
    terms = terminals(layout, top, sidecar, table, (l2n, regions))

    def terms_of(net):
        return [t for t in terms if sidecar["instances"].get(t.instance, {}).get("terminals", {}).get(t.name, "")
                .upper() == net.upper()]
    # routing metals: what a cut lands on (li and up on sky130A, metal1 and up on gf180mcuD); cuts between them
    metals = []
    for _, _, b in table.connect:
        if b not in metals and b in regions:
            metals.append(b)
    cuts = [c for a, c, b in table.connect if a in metals and c in regions]
    for name, rules in constraints.net_classes.items():
        _check_class(name, rules, layout, top, table, sidecar, l2n, regions, terms_of, findings,
                     [m for m in metals if m in regions], cuts)
        if "max_resistance" in rules:
            from klayout_tools.power.analysis import net as netmod, ron
            for n in rules["nets"]:
                try:
                    r = netmod.net_resistance(layout, top, sidecar, table, n)
                except (ron.RonError, KeyError) as e:
                    findings.append(("net class %s" % name, "%s: no resistance (%s)" % (n, e), None))
                    continue
                if r["R"] > rules["max_resistance"]:
                    findings.append(("net class %s" % name, "%s: %.3f ohm from its pad, the class allows %.3f" % (
                        n, r["R"], rules["max_resistance"]), None))
    for s in constraints.shield:
        _check_shield(s, layout, top, table, sidecar, l2n, regions, terms_of, findings, metals, band,
                      shield_cover, max([0.0] + [float(c.get("spacing") or 0) for c in constraints.net_classes.values()
                                                 if s["net"].upper() in {n.upper() for n in c["nets"]}]))
    return findings


extensions.register("constraints", check)
