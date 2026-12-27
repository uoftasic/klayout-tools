"""Command line: python3 -m klayout_tools.power <command> ...

  doctor                          settings, tools, one timed drawing
  devices                         the devices and HW_FET's parameters
  check [k=v ...]                 what the form makes of these values: the summary, or why not
  generate [k=v ...] -o out.gds   place one HW_FET (through the library) in TOP and write a file
  hw [k=v ...] -o out.gds         draw the FET as a flat cell, no library
  verify [k=v ...]                draw it, then KLayout DRC, Magic DRC and netgen LVS
  ron [k=v ...] [--pixel 0.1] [--heatmap out.png]
                                  metal resistance R_S + R_D (Phase 2.1)
  gate [k=v ...] [--pixel 0.05] [--rdrive 0] [--cox C] [--compare out.png] [--finger]
                                  gate RC: Elmore delay spread, t50/t90, R_eq; --finger: of PWR_FINGER
                                  (values device, W, w_finger, l, tiles)
  sweep [--P 0,4,6] [--nx 2,4,6] [--device nfet_01v8] -o out (.csv and .png)
                                  Ron x area, Ron x Qg and W/area vs a multi-finger baseline (Phase 2.3)
  net LAYOUT NET [--pad X,Y] [--gate] [--current INST.T=A ...] [--pixel P] [--heatmap out.png]
                                  any net of a layout linked to its schematic: resistance from the pad (its
                                  port label, else --pad) to the device terminals, IR drop for --current,
                                  Elmore delays of a gate net with --gate (PWR-3)
  erc LAYOUT [--rdb out.lyrdb] [--raw tb.raw [--testbench tb.spice]]
                                  power ERC of a linked layout: latch-up, floating wells and gates, SOA
                                  with the constraint file's net voltages and a simulation's waveforms (PWR-5)
  loss LAYOUT --testbench TB [--from 10u --to 20u] [--instance x1] [--rdb power.lyrdb]
                                  simulate TB and put each device's average power and power density on the
                                  linked layout (PWR-6)
  audit FILE [--regen]            report the HW_FET cells in a file
  cache {stats,prune,clear}       this package's disk cache

Values are HW_FET's parameters (devices lists them), e.g.
  device=pfet_01v8 nx=6 ny=6 P=4 gate_strap=frame_only runners=met3,met4 bus=none guard_ring=0
P, L, N and bus_w of 0 mean "the minimum"; runner_w=0 the widest stripe that fits.
check also prints the minimums (and ranges) these values allow.

Exit status: 0 when the FET is drawn (and, for verify, DRC and LVS pass),
1 when it isn't or a check fails, 2 for a value that isn't a number or not
one of the choices.
"""

import argparse
import os
import sys
import tempfile
import time


def _decl():
    from .pcell import HWFetPCell
    return HWFetPCell()


def _kv(items):
    """{name: value} from name=value words, typed as the PCell declares
    them; exits 2 on a bad value."""
    import klayout.db as db
    decl = {p.name: p for p in _decl().get_parameters() if not p.hidden and not p.readonly}
    out = {}
    for it in items:
        if "=" not in it:
            raise SystemExit("error: expected name=value, got %r" % it)
        k, v = it.split("=", 1)
        if k not in decl:
            raise SystemExit("error: HW_FET has no parameter %r (try: devices)" % k)
        p = decl[k]
        try:
            if p.type == db.PCellParameterDeclaration.TypeInt:
                out[k] = int(v)
            elif p.type == db.PCellParameterDeclaration.TypeDouble:
                out[k] = float(v)
            elif p.type == db.PCellParameterDeclaration.TypeBoolean:
                if v.lower() not in ("0", "1", "true", "false"):
                    raise ValueError("not 0 or 1")
                out[k] = v.lower() in ("1", "true")
            else:
                choices = list(p.choice_values())
                if choices and v not in choices:
                    raise ValueError("not one of %s" % ", ".join(choices))
                out[k] = v
        except ValueError as e:
            sys.stderr.write("error: %s=%r: %s\n" % (k, v, e))
            raise SystemExit(2)
    return out


def _params(vals):
    from .pcell import EDITABLE, params_of_values
    full = {p.name: p.default for p in _decl().get_parameters()}
    full.update(vals)
    return params_of_values({n: full[n] for n in EDITABLE})


def cmd_doctor(args):
    from klayout_magic_pcells.config import Config
    from . import __version__, backend
    from klayout_tools.verify.signoff import tools
    from .waffle import WaffleParams, build, summary
    ok = True
    cfg = Config.load(pdk="sky130A")
    print("klayout_tools.power %s (generator code %s, rules %s)" % (__version__, backend.code_digest(),
                                                                     backend.rules_digest()))
    for name, val, src in cfg.describe():
        if name in ("pdk_root", "cache_dir", "cache_enabled", "lazy"):
            print("  %-14s %-60s %s" % (name, val, src))
    try:
        import klayout.db as kdb
        print("klayout module %s" % getattr(kdb, "__version__", "?"))
    except ImportError:
        ok = False
        print("PROBLEM: the klayout Python module is not importable")
    st = backend.start()
    print("stamp %s" % st.created_stamp)
    print("cache %s (%s)" % (st.cache.base, "on" if st.cache.enabled else "off: session only"))
    for t, path in tools().items():
        print("  %-8s %s" % (t, path or "not found (needed by verify only)"))
    t0 = time.time()
    try:
        w = build(WaffleParams(nx=3, ny=3))
        print("drew a 3x3 HW_FET in %.2f s: %s" % (time.time() - t0, summary(w)))
    except Exception as e:
        ok = False
        print("PROBLEM: drawing a 3x3 HW_FET failed: %s" % e)
    return 0 if ok else 1


def cmd_devices(args):
    from .rules import PDKS
    pdk = PDKS["sky130A"]
    print("HW_FET in sky130_tools (sky130A); devices:")
    for n, d in sorted(pdk["devices"].items()):
        print("  %-16s %sfet%s, L >= %.3f um%s" % (n, d["kind"], " thick oxide (hvi)" if d["hv"] else "",
                                                  d["lmin"] / 1000.0,
                                                  (", " + "+".join(d["vt"])) if d["vt"] else ""))
    print("parameters:")
    for p in _decl().get_parameters():
        if p.hidden:
            continue
        ch = list(p.choice_values())
        print("  %-12s %-38s default %-12s%s%s" % (p.name, p.description, p.default,
                                                   ("  one of " + ", ".join(ch)) if ch else "",
                                                   "  (read-only)" if p.readonly else ""))
    return 0


def cmd_check(args):
    from .waffle import WaffleError, build, limits, limits_text, summary, why_not
    p = _params(_kv(args.values))
    print("minimums: %s" % limits_text(limits(p)))
    try:
        w = build(p)
    except WaffleError as e:
        print("HW_FET: not drawn: %s (parameter %s)" % (why_not(e, p), e.param))
        return 1
    print("HW_FET: %s" % summary(w))
    return 0


def cmd_generate(args):
    import klayout.db as db
    from . import form_values, register
    from klayout_tools.core import overlays
    vals = _kv(args.values)
    if register() is None:
        return 1
    v = form_values(vals)
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(args.top)
    c = ly.create_cell("HW_FET", "sky130_tools", v)
    top.insert(db.CellInstArray(c.cell_index(), db.Trans()))
    ly.write(args.out)
    el = ly.find_layer(*overlays.PCELL_ERROR)
    if el is not None and not c.shapes(el).is_empty():
        texts = [s.text_string for s in c.shapes(el).each() if s.is_text()]
        print("wrote %s with the error marker: %s" % (args.out, texts[0] if texts else "?"))
        return 1
    print("%s: %s" % (args.out, v.get("info", "")))
    return 0


def cmd_hw(args):
    from .waffle import WaffleError, summary, write_gds
    try:
        w = write_gds(_params(_kv(args.values)), args.out, name=args.name)
    except WaffleError as e:
        print("error: %s (parameter %s)" % (e, e.param), file=sys.stderr)
        return 1
    print(summary(w))
    print("wrote %s (cell %s)" % (args.out, args.name))
    return 0


def cmd_verify(args):
    from klayout_tools.verify.signoff import verify
    from .waffle import WaffleError, summary, write_gds
    work = args.keep or tempfile.mkdtemp(prefix="hw_verify_")
    os.makedirs(work, exist_ok=True)
    gds = os.path.join(work, "HW_FET.gds")
    try:
        w = write_gds(_params(_kv(args.values)), gds)
    except WaffleError as e:
        print("not drawn: %s (parameter %s)" % (e, e.param))
        return 1
    print(summary(w))
    res = verify(gds, w.report, work=work, lvs=not args.no_lvs)
    print("KLayout DRC (%s): %s" % ("sky130A_mr.drc", res["klayout"] or "clean"))
    print("Magic DRC (drc(full)): %s" % (res["magic"] or "clean"))
    if "devices" in res:
        print("extracted %d devices, W %.3f um; LVS against one device of W %.3f: %s"
              % (res["devices"], res["W_extracted_um"], w.report["W_total_um"],
                 {True: "match", False: "MISMATCH", None: "skipped (bus=none with stripes: one net per stripe)"}[res["lvs"]]))
    for p in res["problems"]:
        print("PROBLEM: " + p)
    if args.keep:
        print("files in %s" % work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
    return 1 if res["problems"] else 0


def cmd_audit(args):
    from .audit import audit, format_report
    rep = audit(args.file, regen=args.regen, notes=print)
    print(format_report(rep))
    return 1 if any(c["problems"] for c in rep["cells"]) or rep.get("file_problems") else 0


def cmd_cache(args):
    from klayout_magic_pcells.cache import GdsCache
    from klayout_magic_pcells.config import Config
    from . import backend
    cfg = Config.load(pdk="sky130A")
    root = os.path.join(cfg.cache_dir, "power")
    c = GdsCache.__new__(GdsCache)
    c.root = root
    if args.action == "stats":
        n = size = 0
        for d in c.version_dirs():
            for dp, _, files in os.walk(d):
                for fn in files:
                    n += fn.endswith(".gds")
                    size += os.path.getsize(os.path.join(dp, fn))
        print("cache %s: %d entries, %.1f MB, %d versions directories" % (root, n, size / 1e6, len(c.version_dirs())))
        return 0
    if args.action == "clear":
        c.clear()
        print("cleared %s" % root)
        return 0
    st = backend.start()
    removed, _other = st.cache.prune(current={"sky130A": st.cache.vdigest})
    print("pruned %d directories; kept %s" % (len(removed), st.cache.base))
    return 0


def cmd_ron(args):
    from .analysis.ron import RonError, ron_metal
    from .waffle import WaffleError
    try:
        r = ron_metal(_params(_kv(args.values)), pixel=args.pixel, heatmap=args.heatmap)
    except (WaffleError, RonError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    print("R_S %.4f ohm, R_D %.4f ohm, metal R_S + R_D %.4f ohm; licon contacts %.4f ohm"
          % (r["R_S"], r["R_D"], r["R_metal"], r["R_contacts"]))
    print("%d S and %d D squares, W %.2f um, %d nodes at %.3f um pixels"
          % (r["squares"][0], r["squares"][1], r["W_total_um"] or 0, r["nodes"], r["pixel"]))
    if args.heatmap:
        print("current density map: %s" % args.heatmap)
    return 0


def _gate_line(label, r):
    return ("%s: C_gate %.4g pF; Elmore %.3g..%.3g ps (mean %.3g); t50 %.3g..%.3g ps; t90 %.3g..%.3g ps; "
            "R_eq %.3g ohm" % (label, r["C_gate_pF"], r["elmore_min_ps"], r["elmore_max_ps"], r["elmore_mean_ps"],
                               r["t50_min_ps"], r["t50_max_ps"], r["t90_min_ps"], r["t90_max_ps"], r["R_eq_ohm"]))


def _finger_gate(args, vals):
    import klayout_magic_pcells as kmp
    from .analysis import gate
    from .analysis.ron import RonError
    kmp.register("sky130A")
    kw = {"device": vals.get("device", "nfet_01v8")}
    for k in ("W", "w_finger", "l"):
        if k in vals:
            kw[k] = float(vals[k])
    for k in ("tiles", "rows"):
        if k in vals:
            kw[k] = int(vals[k])
    if "grid_w" in vals:
        kw["grid_w"] = float(vals["grid_w"])
    try:
        r = gate.finger_delay(pixel=args.pixel, cox=args.cox, r_drive=args.rdrive, transient=True, **kw)
    except (RonError, RuntimeError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    print(_gate_line("PWR_FINGER %s W %g, %d fingers of %.3g um" % (kw["device"], kw.get("W", 100.0), r["nf"],
                                                                     r["w_finger"]), r))
    return 0


def cmd_gate(args):
    from .analysis import gate
    from .analysis.ron import RonError
    from .waffle import WaffleError
    if args.finger:
        return _finger_gate(args, dict(v.split("=", 1) for v in args.values if "=" in v))
    vals = _kv(args.values)
    try:
        straps = ("met1_mesh", "frame_only") if args.compare else (None,)
        res = []
        for st in straps:
            v = dict(vals)
            if st:
                v["gate_strap"] = st
            r = gate.gate_delay(_params(v), pixel=args.pixel, cox=args.cox, r_drive=args.rdrive, transient=True)
            r["label"] = st or v.get("gate_strap", "")
            res.append(r)
            print(_gate_line(r["label"] or "gate", r))
        if args.compare:
            gate.plot_compare(res, args.compare)
            print("maps: %s" % args.compare)
    except (WaffleError, RonError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    return 0


def cmd_sweep(args):
    from .analysis import sweep
    Ps = tuple(None if float(x) == 0 else float(x) for x in args.P.split(","))
    nxs = tuple(int(x) for x in args.nx.split(","))
    if not args.no_baseline:
        try:
            import klayout_magic_pcells
            klayout_magic_pcells.register()
        except Exception as e:
            print("no baseline (klayout_magic_pcells): %s" % e, file=sys.stderr)
    rows = sweep.sweep(args.device, Ps, nxs, pixel=args.pixel, baseline=not args.no_baseline,
                       progress=lambda m: print(m, file=sys.stderr))
    if not rows:
        print("no point could be drawn", file=sys.stderr)
        return 1
    sweep.write_csv(rows, args.out + ".csv")
    sweep.plot(rows, args.out + ".png", "sky130 %s" % args.device)
    print("wrote %s.csv and %s.png (%d points)" % (args.out, args.out, len(rows)))
    return 0


def cmd_net(args):
    import klayout.db as db
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import sidecar
    from klayout_tools.power import pcell
    from klayout_tools.power.analysis import net, ron
    from klayout_tools.schematic import importer
    try:
        import klayout_magic_pcells as kmp
        kmp.register("sky130A")
    except ImportError:
        pass
    pcell.register()
    ly = db.Layout()
    ly.read(args.layout)
    sc = importer.read_sidecar(sidecar.path(args.layout))
    top = ly.cell(sc.get("top") or "") or ly.top_cell()
    table = pdk_rules.get(sc.get("pdk", "sky130A"))
    pad = db.DPoint(*map(float, args.pad.split(","))) if args.pad else None
    try:
        if args.gate:
            r = net.gate_delays(ly, top, sc, table, args.net, pad, pixel=args.pixel, heatmap=args.heatmap)
            print("%s: C %.4g pF, R %.4g ohm; Elmore delay from the pad (ps):" % (args.net, r["C_total"] * 1e12,
                                                                               r["R"]))
            for inst, t, d in r["delays"]:
                print("  %-12s %s %8.3f" % (inst, t, d * 1e12))
            return 0
        currents = None
        if args.current:
            currents = {}
            for item in args.current:
                key, _, amps = item.partition("=")
                inst, _, term = key.rpartition(".")
                currents[(inst, term)] = float(amps)
        r = net.net_resistance(ly, top, sc, table, args.net, pad, currents, args.pixel, args.heatmap)
    except ron.RonError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    print("%s: R %.4g ohm from the pad (%d terminals, %.3g um pixels)" % (args.net, r["R"], len(r["terminals"]),
                                                                       r["pixel"]))
    unit, scale = ("mV", 1e3) if currents else ("V per A", 1.0)
    for inst, t, v in r["terminals"]:
        print("  %-12s %s %10.4g %s" % (inst, t, v * scale, unit))
    if r["cut_off"]:
        print("not connected to the net's layout: %s" % ", ".join("%s.%s" % k for k in r["cut_off"]))
    return 0


def _linked(path):
    """(layout, top cell, link, rule table) of a layout linked to its schematic."""
    import klayout.db as db
    from klayout_tools import pdk as pdk_rules
    from klayout_tools.core import sidecar
    from klayout_tools.power import pcell
    from klayout_tools.schematic import importer
    sc = importer.read_sidecar(sidecar.path(path))
    pdk = sc.get("pdk", "sky130A")
    try:
        import klayout_magic_pcells as kmp
        kmp.register(pdk)
    except ImportError:
        pass
    pcell.register()
    ly = db.Layout()
    ly.read(path)
    return ly, ly.cell(sc.get("top") or "") or ly.top_cell(), sc, pdk_rules.get(pdk)


def cmd_erc(args):
    from klayout_tools.power import erc
    ly, top, sc, table = _linked(args.layout)
    found = erc.run(ly, top, sc, table, args.layout, raw_path=args.raw, bench=args.testbench)
    print(erc.report(found))
    if args.rdb:
        print(erc.to_rdb(found, args.rdb, top.name))
    return 1 if any(not m.startswith("nets without a voltage") for _, m, _ in found) else 0


def cmd_loss(args):
    import os
    from klayout_tools.core import sidecar
    from klayout_tools.power.analysis import loss
    from klayout_tools.schematic import netlist
    ly, top, sc, table = _linked(args.layout)
    start, stop = (None if t is None else netlist.si(t) for t in (args.start, args.stop))
    work = args.work or os.path.join(sidecar.work_dir(args.layout), "power")
    r = loss.run(ly, top, sc, table, args.testbench, work, start, stop, args.instance)
    print(loss.report(r))
    if args.rdb:
        print(loss.to_rdb(r, args.rdb, top.name))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="klayout_power_pcells", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    sub.add_parser("devices")
    p = sub.add_parser("check")
    p.add_argument("values", nargs="*")
    p = sub.add_parser("generate")
    p.add_argument("values", nargs="*")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--top", default="TOP")
    p = sub.add_parser("hw")
    p.add_argument("values", nargs="*")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--name", default="HW_FET")
    p = sub.add_parser("verify")
    p.add_argument("values", nargs="*")
    p.add_argument("--no-lvs", action="store_true")
    p.add_argument("--keep", help="keep the GDS, reports and netlists in this directory")
    p = sub.add_parser("ron")
    p.add_argument("values", nargs="*")
    p.add_argument("--pixel", type=float, default=0.1, help="mesh pixel in um")
    p.add_argument("--heatmap", help="write a current-density PNG")
    p = sub.add_parser("gate")
    p.add_argument("values", nargs="*")
    p.add_argument("--pixel", type=float, default=0.05)
    p.add_argument("--rdrive", type=float, default=0.0, help="driver resistance, ohm")
    p.add_argument("--cox", type=float, default=None,
                   help="gate capacitance per area, fF/um2 (default: the device's; 8.4 on the 1.8 V devices)")
    p.add_argument("--compare", help="met1_mesh vs frame_only Elmore maps to this PNG")
    p.add_argument("--finger", action="store_true", help="PWR_FINGER instead of HW_FET")
    p = sub.add_parser("sweep")
    p.add_argument("--device", default="nfet_01v8")
    p.add_argument("--P", default="0,4,6", help="pitches in um, 0 = the minimum")
    p.add_argument("--nx", default="2,4,6")
    p.add_argument("--pixel", type=float, default=0.1)
    p.add_argument("--no-baseline", action="store_true")
    p.add_argument("-o", "--out", required=True, help="output path without extension")
    p = sub.add_parser("net")
    p.add_argument("layout")
    p.add_argument("net")
    p.add_argument("--pad", help="x,y in um: the point held at 0 V (default: the net's port label)")
    p.add_argument("--gate", action="store_true", help="Elmore delays of a gate net")
    p.add_argument("--current", nargs="*", help="INSTANCE.TERMINAL=AMPS: IR drop for these currents")
    p.add_argument("--pixel", type=float, help="mesh pixel in um (default: the finest that fits)")
    p.add_argument("--heatmap", help="write a current-density PNG")
    p = sub.add_parser("erc")
    p.add_argument("layout")
    p.add_argument("--rdb", help="write the findings as a KLayout marker database")
    p.add_argument("--raw", help="an ngspice raw file: check the voltages of its analyses too")
    p.add_argument("--testbench", help="the netlist that wrote --raw (default: the one beside it that does)")
    p = sub.add_parser("loss")
    p.add_argument("layout")
    p.add_argument("--testbench", required=True, help="a netlist with a transient of the layout's cell")
    p.add_argument("--from", dest="start", help="start of the averaging window (default: half the simulation)")
    p.add_argument("--to", dest="stop", help="its end (default: the end); give whole periods")
    p.add_argument("--instance", help="which instance of the cell, when the testbench has several (x1, xb.xdut)")
    p.add_argument("--work", help="folder for the simulation (default: beside the layout, <layout>.kt/power)")
    p.add_argument("--rdb", help="write the map as a KLayout marker database")
    p = sub.add_parser("audit")
    p.add_argument("file")
    p.add_argument("--regen", action="store_true")
    p = sub.add_parser("cache")
    p.add_argument("action", choices=("stats", "prune", "clear"))
    args = ap.parse_args(argv)
    return {"doctor": cmd_doctor, "devices": cmd_devices, "check": cmd_check, "generate": cmd_generate,
            "hw": cmd_hw, "verify": cmd_verify, "ron": cmd_ron, "gate": cmd_gate, "sweep": cmd_sweep, "net": cmd_net, "erc": cmd_erc, "loss": cmd_loss, "audit": cmd_audit, "cache": cmd_cache}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
