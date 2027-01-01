"""Power and general ERC (roadmap PWR-5): what DRC and LVS don't catch.

On the layout (``layout_checks``):

* **latch-up / missing taps:** every diffusion within ``lu_max`` (sky130A LU.2/LU.3, 15 um; gf180mcuD DF.13/DF.14,
  20 um, and ``lu_max_mv``, 15 um, under DUALGATE) of a tap of its kind: n-diffusion of a p-tap in the same p-well
  (the substrate, or an isolated p-well in a deep n-well), p-diffusion of an n-tap in the same n-well. What is further
  is reported as a box (the uncovered diffusion);
* **floating wells:** an n-well with no n-tap in it.

On the schematic (``netlist_checks``), with the constraint file's net voltages (a net class's ``voltage``, V):

* **floating gates:** a net that reaches only gates (and capacitor plates), with no port and nothing driving it;
* **SOA:** every MOS's |Vgs|, |Vds|, |Vgd| and |Vbs| against its device's rating (``RATINGS``) for the nets
  with a voltage; a net without one is taken anywhere between the lowest and the highest given voltage, and
  a pair that could then exceed the rating is a separate "worst case" finding (a 1.8 V device on a 3.3 V
  rail is one, whatever its other nets do).

Voltage-aware spacing is the constraint checker's net-class ``spacing`` (MAT-2), set on the high-voltage class.
With a simulation's raw file (``wave_checks``), the same limits are checked at every time point of every net the
file has: overshoot, a switch node below ground during dead time, start-up.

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


# The PDK's own names of the latch-up rules: (n-diffusion to p-tap, p-diffusion to n-tap), thin and thick oxide
RULE_NAMES = {"sky130A": {"n": ("LU.2", "LU.2"), "p": ("LU.3", "LU.3")},
              "gf180mcuD": {"n": ("DF.14_LV", "DF.14_MV"), "p": ("DF.13_LV", "DF.13_MV")}}
# PDKs whose substrate rule measures a p-tap's distance straight, across n-wells: gf180mcuD's DF.14 is a separation
# (Magic's sky130A LU.2 grows around n-wells). Isolated p-wells are kept apart on both.
STRAIGHT = {"gf180mcuD"}
STEP = 0.5      # um a tap's reach grows by at a time: less than any n-well's width or spacing, so it never jumps one
OCTAGON = 1     # Region.sized's corner mode: grown step by step, a tap's reach stays close to a circle


def _diffusions(layout, top, table):
    """The regions both layout checks work on: {"ntap", "ptap", "ndiff", "pdiff", "nwell", "pwell" (isolated p-wells,
    inside a deep n-well), "thick"}, or None when the rule table has not the layers."""
    d = {n: _region(layout, top, table, n) for n in ("diff", "tap", "nsdm", "psdm", "comp", "nplus", "pplus", "nwell",
                                                     "dnwell", "lvpwell", "res_mk", "dualgate")}
    if all(n in table.layers for n in ("diff", "tap", "nsdm", "psdm")):
        nwell, pwell = d["nwell"], d["dnwell"] - d["nwell"]
        n, p = d["diff"] & d["nsdm"], d["diff"] & d["psdm"]
        ntap, ptap = d["tap"] & d["nsdm"], d["tap"] & d["psdm"]
    elif all(n in table.layers for n in ("comp", "nplus", "pplus")):
        # no tap layer: a diffusion of its well's own kind is one. Deep n-well is n-well where no LVPWELL is drawn
        nwell = (d["nwell"] + (d["dnwell"] - d["lvpwell"])).merged()
        pwell = (d["dnwell"] & d["lvpwell"]) - d["nwell"]
        n, p = d["comp"] & d["nplus"], d["comp"] & d["pplus"]
        ntap, ptap = n - d["res_mk"], p - d["res_mk"]
    else:
        return None
    return {"nwell": nwell.merged(), "pwell": pwell.merged(), "thick": d["dualgate"], "ntap": ntap & nwell,
            "ptap": ptap - nwell, "pdiff": p & nwell, "ndiff": n - nwell}


def _uncovered(groups, taps, dbu, inside=None, outside=None):
    """What of ``groups`` ([(diffusion, limit in um)]) lies further than its limit from ``taps``, each a merged Region.
    The reach grows step by step within ``inside``, or anywhere but ``outside``, so it goes around a well's edge and
    not across it (as Magic's sky130A rules and gf180mcuD's DF.13 measure it)."""
    left = [diff.merged() for diff, _ in groups]
    reach = taps.merged()
    steps = [int(round(limit / STEP)) for _, limit in groups]
    for k in range(max(steps) + 1):
        if k:
            reach = reach.sized(int(round(STEP / dbu)), OCTAGON).merged()
            reach = reach & inside if inside is not None else reach - outside
        left = [region - reach if k <= n and not region.is_empty() else region for region, n in zip(left, steps)]
        if all(region.is_empty() for region in left):
            break
    return [region.merged() for region in left]


def layout_checks(layout, top, table, limit=None):
    """[(check, message, DBox)] of latch-up and floating wells. ``limit``: one distance (um) in place of the rule
    table's."""
    d = _diffusions(layout, top, table)
    if d is None:
        return [("ERC", "latch-up and well checks need diffusion and implant layers; %s has none" % table.name, None)]
    dbu = layout.dbu
    thin = limit if limit is not None else table.um("lu_max")
    thick = limit if limit is not None else table.um("lu_max_mv") if "lu_max_mv" in table.rules else thin
    names = RULE_NAMES.get(table.name, {"n": ("latch-up",) * 2, "p": ("latch-up",) * 2})
    out = []

    def check(kind, diff, taps, **where):
        mv = diff.merged().interacting(d["thick"])
        limits = (thin, thick)
        for name, um, far in zip(names[kind], limits, _uncovered([(diff.merged() - mv, thin), (mv, thick)], taps, dbu,
                                                                 **where)):
            what = "%s: %s-diffusion further than %g um from %s" % (
                name, kind, um, "an n-tap in its n-well" if kind == "p" else "a p-tap" if "outside" in where
                else "a p-tap in its isolated p-well")
            out.extend(("latch-up", what, p.bbox().to_dtype(dbu)) for p in far.each())

    walls = d["pwell"] if table.name in STRAIGHT else (d["nwell"] + d["pwell"]).merged()
    check("n", d["ndiff"] - d["pwell"], d["ptap"] - d["pwell"], outside=walls)
    if not d["pwell"].is_empty():
        check("n", d["ndiff"] & d["pwell"], d["ptap"] & d["pwell"], inside=d["pwell"])
    check("p", d["pdiff"], d["ntap"], inside=d["nwell"])
    for well in d["nwell"].not_interacting(d["ntap"]).each():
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


def _rated(circuit):
    """[(device, model without the PDK's prefix, its rating, {"d", "g", "s", "b": net})] of the MOS devices with a
    rating, and the findings for those without."""
    out, unrated = [], []
    for d in circuit.devices:
        if not MOS.search(d.model or "") or len(d.nodes) < 4:
            continue
        r = rating(d.model)
        if r is None:
            unrated.append(("SOA", "%s: no rating for %s, its voltages are not checked" % (d.name, d.model), None))
        else:
            out.append((d, re.sub(r"^sky130_fd_pr__", "", d.model), r, dict(zip("dgsb", d.nodes[:4]))))
    return out, unrated


def netlist_checks(circuit, constraints=None, simulated=()):
    """[(check, message, None)] of floating gates and, with net voltages, SOA. ``simulated``: names of devices whose
    voltages come from a simulation (``wave_checks``), which need no worst case."""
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
    rated, unrated = _rated(circuit)
    out += unrated
    for d, model, r, nets in rated:
        nets = {k: n.upper() for k, n in nets.items()}
        for n in nets.values():
            if n not in volts and n not in ("0", "GND") and d.name not in simulated:
                unknown.add(n)
        v = {k: (0.0 if n in ("0", "GND") else volts.get(n)) for k, n in nets.items()}
        for pair, (a, b) in (("gs", "gs"), ("ds", "ds"), ("gd", "gd"), ("bs", "bs")):
            if v[a] is not None and v[b] is not None:
                got = abs(v[a] - v[b])
                if got > r[pair] + 1e-9:
                    out.append(("SOA", "%s (%s): |V%s| %.3g V over its %.3g V (%s %g V, %s %g V)" % (
                        d.name, model, pair, got, r[pair], nets[a], v[a], nets[b], v[b]), None))
                continue
            if nets[a] == nets[b] or d.name in simulated:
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


def _engineering(value, unit):
    """12.3 ns, 1.5 us, 0.2 V: ``value`` with three digits and an SI prefix."""
    for scale, prefix in ((1.0, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n")):
        if abs(value) >= 0.9995 * scale:             # else three digits round it up to 1000 of the next
            return "%.3g %s%s" % (value / scale, prefix, unit)
    return "%.3g p%s" % (value / 1e-12, unit)


def wave_checks(circuit, raw_path, cell=None, bench=None):
    """SOA over a simulation: ([(check, message, None)], names of the devices it covers completely).

    Every rated MOS of ``circuit`` (the flattened schematic of ``cell``) is checked at every time point or sweep step of
    every analysis in the ngspice raw file, in each instance of ``cell`` that the testbench simulates. ``bench``: the
    testbench's netlist; by default the one beside the raw file that writes it (``sim.raw``). There is one finding for
    each device and pair of terminals: the largest voltage of all analyses, when it occurs and, for a transient, how
    long the rating is exceeded in all. Copies of a block (``m=2``) are one instance in the simulation, and here."""
    import os

    import numpy as np

    from klayout_tools.sim import raw
    name, cell = os.path.basename(raw_path), cell or circuit.name
    rated, out = _rated(circuit)
    bench = bench or raw.bench_of(raw_path)
    seen, missing, runs, worst = {}, set(), 0, {}
    for plot in raw.read(raw_path):
        for path, nets in raw.net_maps(circuit, plot, cell, bench).items():
            runs += 1
            for d, model, r, on in rated:
                gone = {n for n in on.values() if n not in nets}
                missing |= gone
                seen[d.name] = seen.get(d.name, True) and not gone
                v = {k: plot.voltage(nets[n]) for k, n in on.items() if n in nets}
                device = re.sub(r"#\d+", "", d.name)
                for a, b in ("gs", "ds", "gd", "bs"):
                    if a not in v or b not in v or nets[on[a]] == nets[on[b]]:
                        continue
                    across, most = np.abs(v[a] - v[b]), r[a + b]
                    k = int(np.argmax(across))
                    key = (path, device, a + b)
                    if across[k] <= max(most * (1 + 1e-6), worst.get(key, (0.0, ""))[0]):
                        continue
                    where = long = ""
                    if plot.scale == "time":
                        t = plot.vectors["time"]
                        above = (across > most).astype(float)
                        over = float(np.sum(np.diff(t) * (above[1:] + above[:-1]) / 2))
                        where = " at " + _engineering(t[k], "s")
                        long = ", for %s of %s" % (_engineering(over, "s"), _engineering(t[-1] - t[0], "s"))
                    elif plot.scale:
                        where = " at %s = %.4g" % (plot.scale, plot.vectors[plot.scale][k])
                    nodes = ["%s %.3g V" % (re.sub(r"#\d+", "", on[x]), v[x][k]) for x in (a, b)]
                    worst[key] = (across[k], "%s (%s): |V%s%s| reaches %.3g V%s, over its %.3g V%s (%s; %s of %s)" % (
                        device, model, a, b, across[k], where, most, long, ", ".join(nodes), path or "top level", name))
    out += [("SOA (simulation)", message, None) for _, message in worst.values()]
    if not runs:
        out.append(("SOA (simulation)", "%s: no instance of %s found in it%s" % (
            name, cell, "" if bench else "; name the testbench's netlist too"), None))
    elif missing:
        out.append(("SOA (simulation)", "%s has no voltage for these nets, their devices are not fully checked: %s" % (
            name, ", ".join(sorted(missing))), None))
    return out, {n for n, whole in seen.items() if whole}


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


def run(layout, top, sidecar, table, layout_path=None, netlist_path=None, raw_path=None, bench=None):
    """Both checks for a linked layout: the layout's, and the schematic's with its constraint file's voltages
    (found next to the schematic the sidecar names). ``netlist_path``: a SPICE netlist of the schematic, when
    its source is an xschem ``.sch`` already netlisted (else it is netlisted here). ``raw_path``: an ngspice raw file
    whose voltages the SOA check uses too, ``bench`` its testbench's netlist (``wave_checks``)."""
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
        waves, simulated = wave_checks(circuit, raw_path, bench=bench) if raw_path else ([], set())
        found += netlist_checks(circuit, cons, simulated)
        found += [f for f in waves if f not in found]
    else:
        found.append(("ERC", "no schematic found for the netlist checks", None))
    return found
