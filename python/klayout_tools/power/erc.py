"""Power and general ERC (roadmap PWR-5): what DRC and LVS don't catch.

On the layout (``layout_checks``):

* **latch-up / missing taps:** every diffusion within ``lu_max`` (sky130A LU.2/LU.3, 15 um) of a tap of its
  kind: n-diffusion outside the n-wells of a p-tap, p-diffusion in an n-well of an n-tap in the same well. What
  is further is reported as a box (the uncovered diffusion);
* **floating wells:** an n-well with no n-tap in it.

On the schematic (``netlist_checks``), with the constraint file's net voltages (a net class's ``voltage``, V):

* **floating gates:** a net that reaches only gates (and capacitor plates), with no port and nothing driving it;
* **SOA:** every MOS's |Vgs|, |Vds|, |Vgd| and |Vbs| against its device's rating (``RATINGS``) for the nets
  with a voltage; a net without one is taken anywhere between the lowest and the highest given voltage, and
  a pair that could then exceed the rating is a separate "worst case" finding (a 1.8 V device on a 3.3 V
  rail is one, whatever its other nets do).

Voltage-aware spacing is the constraint checker's net-class ``spacing`` (MAT-2), set on the high-voltage class.
ESD clamp paths are not checked yet: the schematic import maps no ESD devices.

The ratings are the operating limits of SkyWater's sky130 device documentation (1.8 V devices 1.95 V; the 5 V
gate devices 5.5 V across the gate; the extended-drain devices 10.5 V and 16 V drain to source, the 16 V ones
2.0 V body to source). They are a table in this module, not in the PDK's rule table, and every report says which
rating it used. gf180mcuD's documentation publishes no operating limits for its MOS devices (its electrical spec
gives breakdown voltages only), so they have no rating: each is reported as unchecked rather than passed.

    from klayout_tools.power import erc
    findings = erc.layout_checks(layout, top, table) + erc.netlist_checks(circuit, constraints)
    print(erc.report(findings))
"""

import re

import klayout.db as db

# model (without the PDK's prefix) -> {"gs", "ds", "gd", "bs"} limits in V (sky130 device documentation)
RATINGS = {
    r"^[np]fet_01v8(_lvt|_hvt)?$": {"gs": 1.95, "ds": 1.95, "gd": 1.95, "bs": 1.95},
    r"^nfet_03v3_nvt$": {"gs": 3.6, "ds": 3.6, "gd": 3.6, "bs": 3.6},
    r"^nfet_05v0_nvt$": {"gs": 5.5, "ds": 5.5, "gd": 5.5, "bs": 5.5},
    r"^[np]fet_g5v0d10v5$": {"gs": 5.5, "ds": 10.5, "gd": 10.5, "bs": 5.5},
    # "10V/16V PMOS" and "11V/16V NMOS": Vds 16 V with the gate off (10 / 11 V on), Vgs 5.5 V, Vbs 2.0 V
    r"^[np]fet_g5v0d16v0$": {"gs": 5.5, "ds": 16.0, "gd": 16.0, "bs": 2.0},
}
MOS = re.compile(r"(^|_)[np]fet", re.I)


def rating(model):
    """The limits of ``model`` (with or without ``sky130_fd_pr__``), or None."""
    name = re.sub(r"^sky130_fd_pr__", "", (model or "").lower())
    for pattern, r in RATINGS.items():
        if re.match(pattern, name):
            return r
    return None


# -- layout ----------------------------------------------------------------------------------------------------
def _region(layout, top, table, name):
    if name not in table.layers:
        return db.Region()
    li = layout.find_layer(*table.layer(name))
    return db.Region(top.begin_shapes_rec(li)).merged() if li is not None else db.Region()


def layout_checks(layout, top, table, limit=None):
    """[(check, message, DBox)] of latch-up and floating wells. sky130A (its tap and implant layers)."""
    if not all(n in table.layers for n in ("diff", "tap", "nwell", "nsdm", "psdm")):
        return [("ERC", "latch-up and well checks need diff, tap, nwell and implant layers; %s has not" % table.name,
                 None)]
    limit = limit if limit is not None else table.um("lu_max")
    dbu = layout.dbu
    d = {n: _region(layout, top, table, n) for n in ("diff", "tap", "nwell", "nsdm", "psdm")}
    nwell = d["nwell"]
    ntap = d["tap"] & d["nsdm"] & nwell
    ptap = (d["tap"] & d["psdm"]) - nwell
    pdiff = (d["diff"] & d["psdm"]) & nwell
    ndiff = (d["diff"] & d["nsdm"]) - nwell
    out = []
    reach = int(round(limit / dbu))
    for kind, diff, taps, rule in (("n", ndiff, ptap, "LU.3: n-diffusion"), ("p", pdiff, ntap, "LU.2: p-diffusion")):
        if kind == "p":
            # an n-tap reaches only into its own well
            covered = db.Region()
            for well in nwell.each():
                w = db.Region(well)
                covered += taps.interacting(w).sized(reach) & w
        else:
            covered = taps.sized(reach)
        far = (diff - covered).merged()
        for p in far.each():
            out.append(("latch-up", "%s further than %g um from a %s-tap" % (rule, limit, "p" if kind == "n" else "n"),
                        p.bbox().to_dtype(dbu)))
    for well in nwell.each():
        if ntap.interacting(db.Region(well)).is_empty():
            out.append(("floating well", "n-well with no n-tap", well.bbox().to_dtype(dbu)))
    return out


# -- netlist ---------------------------------------------------------------------------------------------------
def _voltages(constraints):
    out = {}
    for rules in (constraints.net_classes.values() if constraints else ()):
        if "voltage" in rules:
            for n in rules["nets"]:
                out[n.upper()] = float(rules["voltage"])
    return out


def netlist_checks(circuit, constraints=None):
    """[(check, message, None)] of floating gates and, with net voltages, SOA."""
    out = []
    ports = {p.upper() for p in circuit.ports}
    reach = {}
    for d in circuit.devices:
        mos = MOS.search(d.model or "") and len(d.nodes) >= 4
        for i, n in enumerate(d.nodes):
            kind = "gate" if mos and i == 1 else ("body" if mos and i == 3 else "other")
            reach.setdefault(n.upper(), set()).add(kind)
    for net, kinds in sorted(reach.items()):
        if net in ports or net in ("0", "GND"):
            continue
        if kinds == {"gate"}:
            out.append(("floating gate", "net %s reaches only gates and is not a port" % net, None))
    volts = _voltages(constraints)
    if not volts:
        return out
    unknown, maybe = set(), []
    lo, hi = min(list(volts.values()) + [0.0]), max(list(volts.values()) + [0.0])
    for d in circuit.devices:
        if not MOS.search(d.model or "") or len(d.nodes) < 4:
            continue
        r = rating(d.model)
        if r is None:
            out.append(("SOA", "%s: no rating for %s, its voltages are not checked" % (d.name, d.model), None))
            continue
        nets = dict(zip("dgsb", (n.upper() for n in d.nodes[:4])))
        for n in nets.values():
            if n not in volts and n not in ("0", "GND"):
                unknown.add(n)
        v = {k: (0.0 if n in ("0", "GND") else volts.get(n)) for k, n in nets.items()}
        model = re.sub(r"^sky130_fd_pr__", "", d.model)
        for pair, (a, b) in (("gs", "gs"), ("ds", "ds"), ("gd", "gd"), ("bs", "bs")):
            if v[a] is not None and v[b] is not None:
                got = abs(v[a] - v[b])
                if got > r[pair] + 1e-9:
                    out.append(("SOA", "%s (%s): |V%s| %.3g V over its %.3g V (%s %g V, %s %g V)" % (
                        d.name, model, pair, got, r[pair], nets[a], v[a], nets[b], v[b]), None))
                continue
            if nets[a] == nets[b]:
                continue
            # a net without a voltage lies somewhere between the lowest and the highest known ones
            ra = (v[a], v[a]) if v[a] is not None else (lo, hi)
            rb = (v[b], v[b]) if v[b] is not None else (lo, hi)
            worst = max(abs(ra[1] - rb[0]), abs(rb[1] - ra[0]))
            if worst > r[pair] + 1e-9:
                maybe.append(("SOA (worst case)", "%s (%s): |V%s| may reach %.3g V, over its %.3g V (%s, %s: nets "
                              "without a voltage taken anywhere from %g to %g V)" % (
                                  d.name, model, pair, worst, r[pair], nets[a], nets[b], lo, hi), None))
    out += maybe
    if unknown:
        out.append(("SOA", "nets without a voltage in the constraint file (taken between %g and %g V): %s" % (
            lo, hi, ", ".join(sorted(unknown))), None))
    return out


def report(findings):
    if not findings:
        return "ERC: nothing found"
    lines = ["ERC: %d findings" % len(findings)]
    for check, msg, box in findings:
        lines.append("  %-14s %s%s" % (check, msg, "" if box is None else "  at %s" % box))
    return "\n".join(lines)


def to_rdb(findings, path, top_name):
    import klayout.rdb as rdb
    r = rdb.ReportDatabase("Power ERC")
    r.description = "Power ERC"
    cell = r.create_cell(top_name)
    cats = {}
    for check, msg, box in findings:
        key = "%s: %s" % (check, msg if box is None else msg.split(" further")[0])
        if key not in cats:
            cats[key] = r.create_category(key)
        item = r.create_item(cell.rdb_id(), cats[key].rdb_id())
        item.add_value(box if box is not None else msg)
    r.save(path)
    return path


def run(layout, top, sidecar, table, layout_path=None, netlist_path=None):
    """Both checks for a linked layout: the layout's, and the schematic's with its constraint file's voltages
    (found next to the schematic the sidecar names). ``netlist_path``: a SPICE netlist of the schematic, when
    its source is an xschem ``.sch`` already netlisted (else it is netlisted here)."""
    import os
    from klayout_tools.schematic import constraints, netlist, xschem
    found = layout_checks(layout, top, table)
    cons = None
    path = constraints.for_layout(sidecar, layout_path)
    if path:
        try:
            cons = constraints.load(path)
        except constraints.ConstraintError as e:
            found += [("constraint file", p, None) for p in e.problems]
    src = netlist_path
    if src is None:
        s = (sidecar.get("source") or {}).get("path")
        if s and layout_path and not os.path.isabs(s):
            s = os.path.join(os.path.dirname(os.path.abspath(layout_path)), s)
        if s and os.path.isfile(s):
            src = xschem.netlist(s, sidecar.get("pdk", table.name), os.path.dirname(os.path.abspath(layout_path))
                                 + "/" + os.path.basename(layout_path) + ".kt") if xschem.is_schematic(s) else s
    if src:
        circuit = netlist.read_file(src, sidecar.get("top") or top.name)
        found += netlist_checks(circuit, cons)
    else:
        found.append(("ERC", "no schematic found for the netlist checks", None))
    return found
