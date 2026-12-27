"""Resistance of any net, from a pad to the devices on it (roadmap PWR-3).

``ron`` solves the metal of one HW_FET or PWR_FINGER. ``net_resistance`` does the same for any net of a layout
linked to its schematic (``schematic`` sidecar): the net's shapes come from the connectivity extraction
(``schematic.check.extract``), the device terminals on it from the link (``schematic.terminals``), and the same
mesh (``ron.Mesh``: li to met5, the cuts, and poly with its contacts when a gate is on the net) is solved with
the pad held at 0 V and current going into the terminals:

* a MOS source or drain strip takes its share at its licon cuts, on li;
* a gate takes it on the poly over its channel (``gate`` does the RC of a FET's own gate; this is the routing
  that feeds the gates);
* a device found by its labels (PWR_FINGER, HW_FET) takes it over the net's metal on its pin's layer within
  the device (its bus, which the fingers or squares feed all along), not at the label;
* body ties (B) carry no current and are left out unless asked for;
* the pad is the net's port label, or a point or box given (``pad``), on the topmost layer of the net there.

The result is the power-equivalent resistance ``sum I_k V_k / I²`` of the net from the pad, each terminal's
voltage for 1 A (or for ``currents``, absolute, when given: the IR drop), and with ``heatmap`` the current
density per layer as a PNG, as ``ron`` draws it.

    from klayout_tools.power.analysis import net
    r = net.net_resistance(layout, top, sidecar, table, "VDD", pixel=0.1, heatmap="vdd.png")
    r["R"], r["worst"]                  # ohm; (instance, terminal, volts) furthest from the pad

sky130A only, like ``ron`` (its sheet and contact values come from sky130A's Magic tech file).
"""

import klayout.db as db

from . import gate, ron

METALS = [m for m, _ in ron.SKY130A["metals"]]
CUTS = [c[0] for c in ron.SKY130A["cuts"]]
MAX_NODES = 3_000_000


def _net_shapes(layout, top, table, net, sidecar):
    """({layer: Region of the net}, [Terminal on the net], [port Terminal]) from the link and the layout."""
    from klayout_tools.schematic import check, terminals
    l2n, regions = check.extract(layout, top, table)
    terms = [t for t in terminals.terminals(layout, top, sidecar, table, (l2n, regions))
             if sidecar["instances"][t.instance]["terminals"].get(t.name) == net]
    pins = check.port_terminals(layout, top, [net], table)
    probe = None
    for t in pins + terms:
        reg = regions.get(t.layer)
        probe = l2n.probe_net(reg, t.at) if reg is not None else None
        if probe is not None:
            break
    if probe is None:
        raise ron.RonError("%s: no terminal or port label of the net touches its layout" % net)
    want = METALS + CUTS + ["poly", "licon"]
    shapes = {layer: l2n.shapes_of_net(probe, regions[layer], True).merged()
              for layer in want if layer in regions}
    # terminals the extraction puts on another net are left out (an open), and said so
    keep, cut_off = [], []
    for t in terms:
        reg = regions.get(t.layer)
        n = l2n.probe_net(reg, t.at) if reg is not None else None
        (keep if n is not None and n.cluster_id == probe.cluster_id else cut_off).append(t)
    return shapes, keep, cut_off, pins


def _site(t, shapes, dbu, pixel, spread=None):
    """(layer, Region) where terminal ``t`` takes its current. ``spread`` (DBox): a device found by its labels
    takes it over the net's metal on the label's layer within this box (its bus, fed all along by the device),
    not at the label point."""
    half = max(pixel, 2 * dbu)
    if spread is not None and t.layer in shapes:
        bus = shapes[t.layer] & db.Region(spread.to_itype(dbu))
        if not bus.is_empty():
            return (t.layer, bus)
    small = db.DBox(t.at.x - half, t.at.y - half, t.at.x + half, t.at.y + half).to_itype(dbu)
    if t.layer == "sd":
        lic = shapes.get("licon", db.Region()) & db.Region(t.box.to_itype(dbu))
        if not lic.is_empty() and "li" in shapes:
            return ("li", lic & shapes["li"])
        raise ron.RonError("%s.%s: no licon on its diffusion strip" % (t.instance, t.name))
    if t.layer == "poly":
        return ("poly", db.Region(small) & shapes.get("poly", db.Region()))
    for layer in [t.layer] + METALS:
        if layer in shapes and not (shapes[layer] & db.Region(small)).is_empty():
            return (layer, shapes[layer] & db.Region(small))
    raise ron.RonError("%s.%s: no conductor of the net at its terminal" % (t.instance, t.name))


def _pad(pad, shapes, pins, dbu, pixel):
    """[(layer, Region)] held at 0 V: ``pad`` (DPoint or DBox) or the net's port labels, on the topmost layer
    of the net there."""
    if pad is None:
        if not pins:
            raise ron.RonError("the net has no port label: give the pad (a point or box on the net)")
        points = [db.DBox(t.at, t.at) for t in pins]
    else:
        points = [pad if isinstance(pad, db.DBox) else db.DBox(pad, pad)]
    out = []
    half = max(pixel, 2 * dbu)
    for b in points:
        box = db.Region(b.enlarged(half, half).to_itype(dbu))
        for layer in reversed(METALS):
            hit = shapes.get(layer, db.Region()) & box
            if not hit.is_empty():
                out.append((layer, hit))
                break
    if not out:
        raise ron.RonError("the pad is not on the net")
    return out


def net_resistance(layout, top, sidecar, table, net, pad=None, currents=None, pixel=None, heatmap=None,
                   bulk=False, density=False):
    """{"R" (ohm), "terminals": [(instance, terminal, V)], "worst", "cut_off": [(instance, terminal)], "nodes",
    "pixel"} of ``net``. ``currents``: {(instance, terminal): A} for the terminals (others none; a device's
    current is shared between its strips): the voltages are then the IR drop for those currents, else for 1 A
    shared equally between the terminals. ``pixel`` (um; None: the finest that
    keeps the mesh under ``MAX_NODES``). Body terminals (B) carry no current and are left out unless ``bulk``.
    ``density``: also "density" {layer: [iy][ix] A/um for the currents (or 1 A)} and "extent" (um)."""
    if table.name != "sky130A":
        raise ron.RonError("ron's sheet and contact values are sky130A's only")
    shapes, terms, cut_off, pins = _net_shapes(layout, top, table, net, sidecar)
    if not bulk:
        terms = [t for t in terms if t.name != "B"]
    if not terms:
        raise ron.RonError("%s: no device terminal on the net" % net)
    if pixel is None:
        area = sum(shapes[m].area() for m in METALS if m in shapes) * layout.dbu ** 2
        pixel = max(0.05, round((area / MAX_NODES) ** 0.5 + 0.005, 2))
    if currents is not None:
        terms = [t for t in terms if (t.instance, t.name) in currents]
        if not terms:
            raise ron.RonError("%s: none of the currents is on a terminal of the net" % net)
    regions = {k: v for k, v in shapes.items() if k in METALS + CUTS and not v.is_empty()}
    extra_m, extra_c = [], []
    if any(t.layer == "poly" for t in terms):
        regions["poly"] = shapes["poly"]
        regions["licon_poly"] = shapes.get("licon", db.Region()) & shapes["poly"]
        extra_m, extra_c = gate.POLY, gate.PCON
    from klayout_tools.schematic.importer import instances_by_name
    insts = instances_by_name(top)
    labelled = {name for name, spec in sidecar["instances"].items() if spec.get("kind") == "labels"}
    sites = [_site(t, shapes, layout.dbu, pixel, insts[t.instance].dbbox() if t.instance in labelled else None)
             for t in terms]
    weights = None
    if currents:
        # a key's current is shared between its sites (an instance's several strips or gate stripes)
        count = {}
        for t in terms:
            count[(t.instance, t.name)] = count.get((t.instance, t.name), 0) + 1
        weights = [abs(currents[(t.instance, t.name)]) / count[(t.instance, t.name)] for t in terms]
    pads = _pad(pad, shapes, pins, layout.dbu, pixel)
    res = ron.solve(regions, {net: sites}, {net: pads}, pixel, layout.dbu,
                    want_currents=bool(heatmap) or density, weights={net: weights} if weights else None,
                    extra_metals=extra_m, extra_cuts=extra_c)
    scale = sum(weights) if weights else 1.0
    volts = [(t.instance, t.name, v * scale) for t, v in zip(terms, res["V"][net])]
    out = {"R": res["R"][net], "terminals": volts, "worst": max(volts, key=lambda x: x[2]),
           "cut_off": [(t.instance, t.name) for t in cut_off], "nodes": res["nodes"], "pixel": pixel,
           "pads": [r.bbox().to_dtype(layout.dbu) for _, r in pads]}
    if density:
        out["density"] = {m: d * scale for m, d in res["density"].items()}
        out["extent"] = res["extent"]
    if heatmap:
        if currents:
            res = dict(res, density={m: d * scale for m, d in res["density"].items()})
        ron._plot(res, heatmap, "%s: R %.4g ohm from the pad, %d terminals%s" % (
            net, out["R"], len(terms), ", A/um for the currents" if currents else ""))
    return out


def gate_capacitance(spec, cox=None, pdk="sky130A"):
    """A device's gate oxide capacitance (F) from its sidecar entry: C_ox × W × L (× m), or None when its
    parameters don't give W and L (an HW_FET: give it in ``caps``). ``cox`` None: the model's in ``pdk``'s rule
    table (``gate.cox_of``)."""
    if cox is None:
        cox = gate.cox_of(spec.get("model"), pdk)
    p = {k.lower(): v for k, v in (spec.get("params") or {}).items()}
    if "w" not in p or "l" not in p:
        return None
    w = float(p["w"])
    if spec.get("kind") == "mos":
        w *= float(p.get("nf", 1))                    # Magic's w is one finger's
    return cox * w * float(p["l"]) * float(p.get("m", 1)) * 1e-15


def gate_delays(layout, top, sidecar, table, net, pad=None, caps=None, cox=None, pixel=None,
                heatmap=None):
    """Elmore delays (s) from the pad over the routing of a gate net (``gate`` covers a FET's own gate): each
    device's gate capacitance (``gate_capacitance``, or ``caps`` {instance: F}) shared between its gate
    terminals, and the net's resistance between them. {"delays": [(instance, "G", s)], "worst", "C_total" (F),
    "R" (ohm, as ``net_resistance`` with the capacitances as weights)}. The driver's own resistance is not in
    it: add R_driver × C_total."""
    caps = dict(caps or {})
    terms = [t for t in _net_shapes(layout, top, table, net, sidecar)[1] if t.name == "G"]
    count = {}
    for t in terms:
        count[t.instance] = count.get(t.instance, 0) + 1
    currents = {}
    for name, n in count.items():
        c = caps.get(name, gate_capacitance(sidecar["instances"][name], cox, table.name))
        if c is None:
            raise ron.RonError("%s: its gate capacitance is not known from its parameters; give it in caps" % name)
        currents[(name, "G")] = c / n
    res = net_resistance(layout, top, sidecar, table, net, pad, {k: v * count[k[0]] for k, v in currents.items()},
                         pixel, heatmap)
    total = sum(v * count[k[0]] for k, v in currents.items())
    delays = [(i, t, v) for i, t, v in res["terminals"]]   # V for currents in farads is R × C: seconds
    return {"delays": delays, "worst": max(delays, key=lambda x: x[2]), "C_total": total, "R": res["R"]}
