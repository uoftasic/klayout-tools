"""PVT grid for sweeps (roadmap SIM-7): MOS corner x supply x temperature, with the extremes first.

A ``Condition`` is one (corner, supply, temperature), with a tag such as ``ss_v1620_t-40`` for file and folder
names. Corners use one set of names on every PDK (``tt``, ``ss``, ``ff``, ``sf``, ``fs``). ``MODELS`` below says,
per PDK, which model files and sections a corner loads (the xschem contract's sim-config.md shows the same table);
the PDK's rule table (``PVT`` in ``pdk/<pdk>.py``) gives its supply (low, nominal, high) and temperatures. A PDK
can have models without a rule table (ihp-sg13g2): it then has model lines but no grid.

``grid(pdk)`` is the full 5 x 3 x 3 grid, ordered so a sweep that fails at all fails early: the two classic
worst cases first (``ss`` at low supply and the highest temperature, then ``ff`` at high supply and the lowest),
then by how many of the three axes are away from nominal, the nominal condition last. ``apply`` puts a condition
on an existing testbench: the model library line, the named supply source and ``.temp``.

    from klayout_tools.sim import pvt
    for c in pvt.grid("sky130A"):
        deck = pvt.apply(open("tb_ota5t.spice").read(), c, "sky130A", supply="VDD")
        ...                                                    # write it as tb_ota5t.<c.tag>.spice and run it

CACE keeps the corners for datasheets (SIM-2); this grid is for SIM-4's layout-in-the-loop sweeps.

``python3 -m klayout_tools.sim.pvt <netlist> --config <tb>.sim.json`` (SIM-9) runs the grid on a testbench with its
config's views, one raw file per condition (``rename_raw``), and writes ``results.json`` for xschem-tools (the
xschem contract, pvt-results.md). ``run_batch`` does the same from Python.
"""

import itertools
import os
import re
from dataclasses import dataclass

CORNERS = ("tt", "ss", "ff", "sf", "fs")


def _same(section):
    return {c: section for c in CORNERS}


def _follow(prefix, typical, slow, fast):
    """A non-FET active device's sections: slow at ss, fast at ff, typical at tt, sf and fs."""
    return {"tt": prefix + typical, "ss": prefix + slow, "ff": prefix + fast, "sf": prefix + typical,
            "fs": prefix + typical}


# The model lines of each PDK, for each corner (the xschem contract, sim-config.md, "Models"). A corner sets the
# FETs to it and the PDK's other active devices (diodes, BJTs) to the matching slow or fast section where the PDK
# names one; resistors and capacitors stay typical, as sky130's own corner sections do. "osdi": compiled models
# ngspice loads before reading the netlist (pre_osdi), "include": files included first, "lib": (file, section per
# corner), in this order. Paths are under $PDK_ROOT/<pdk>/.
MODELS = {
    "sky130A": {
        "osdi": (),
        "include": (),
        # one section holds every device at the corner, R and C typical
        "lib": (("libs.tech/ngspice/sky130.lib.spice", {c: c for c in CORNERS}),),
    },
    "gf180mcuD": {
        "osdi": (),
        # design.ngspice sets the switches the model sections read
        "include": ("libs.tech/ngspice/design.ngspice",),
        # the corner sections hold the FETs only; every other device family has its own section
        "lib": tuple(("libs.tech/ngspice/sm141064.ngspice", s) for s in (
            {"tt": "typical", "ss": "ss", "ff": "ff", "sf": "sf", "fs": "fs"},
            _follow("bjt_", "typical", "ss", "ff"),
            _follow("diode_", "typical", "ss", "ff"),
            _same("res_typical"),
            _same("mimcap_typical"),
            _same("moscap_typical"),
        )),
    },
    "ihp-sg13g2": {
        # the compact models are OSDI files (IHP's .spiceinit loads the same ones; loading them twice is harmless)
        "osdi": tuple("libs.tech/ngspice/osdi/%s.osdi" % m
                      for m in ("psp103", "psp103_nqs", "r3_cmc", "mosvar", "cap_cmomi", "cap_cmomf")),
        "include": (),
        # one file per device family; their own includes are relative to them
        "lib": (
            ("libs.tech/ngspice/models/cornerMOSlv.lib", {c: "mos_" + c for c in CORNERS}),
            ("libs.tech/ngspice/models/cornerMOShv.lib", {c: "mos_" + c for c in CORNERS}),
            # hbt_bcs / hbt_wcs are not documented as fast / slow: typical on every corner
            ("libs.tech/ngspice/models/cornerHBT.lib", _same("hbt_typ")),
            ("libs.tech/ngspice/models/cornerRES.lib", _same("res_typ")),
            ("libs.tech/ngspice/models/cornerCAP.lib", _same("cap_typ")),
            ("libs.tech/ngspice/models/cornerDIO.lib", _follow("dio_", "tt", "ss", "ff")),
            ("libs.tech/ngspice/models/cornerMOSCAP.lib", _same("moscap_tt")),
        ),
    },
}


def models(pdk):
    if pdk not in MODELS:
        raise ValueError("no model lines for %s (have %s)" % (pdk, ", ".join(MODELS)))
    return MODELS[pdk]


def _pdk_root():
    return os.environ.get("PDK_ROOT", "/foss/pdks")


# Supply and temperatures of a PDK that has model lines but no rule table yet (PDK-1). ihp-sg13g2: the 1.2 V core
# supply at -10 / 0 / +10 %, the supplies and extremes its standard cells are characterized at
# (sg13g2_stdcell_{slow_1p08V_125C,typ_1p20V_25C,fast_1p32V_m40C}.lib); 27 C nominal as on the other PDKs.
PVT_WITHOUT_RULE_TABLE = {
    "ihp-sg13g2": {"supply": (1.08, 1.2, 1.32), "temps": (-40.0, 27.0, 125.0)},
}


def table(pdk):
    """``pdk``'s PVT table: the rule table's ``PVT``, else ``PVT_WITHOUT_RULE_TABLE``'s."""
    from klayout_tools import pdk as pdks
    try:
        pvt = pdks.get(pdk).pvt
    except KeyError:
        pvt = PVT_WITHOUT_RULE_TABLE.get(pdk)
    if not pvt:
        raise ValueError("no PVT table for %s" % pdk)
    return pvt


def nominal(pdk):
    pvt = table(pdk)
    temps = pvt["temps"]
    return Condition("tt", pvt["supply"][1], 27.0 if 27.0 in temps else temps[len(temps) // 2])


@dataclass(frozen=True)
class Condition:
    corner: str
    vdd: float           # V; None: the supply is left as the testbench has it
    temp: float          # C

    @property
    def tag(self):
        """``ss_v1620_t-40``: the supply in mV, the temperature in whole degrees (tenths when not whole);
        ``ss_t-40`` without a supply."""
        t = self.temp
        temp = "%d" % round(t) if abs(t - round(t)) < 1e-9 else ("%.1f" % t).replace(".", "p")
        if self.vdd is None:
            return "%s_t%s" % (self.corner, temp)
        return "%s_v%d_t%s" % (self.corner, round(self.vdd * 1000), temp)

    def section(self, pdk):
        """The FETs' section for this corner on ``pdk`` (the first model library's)."""
        return self.sections(pdk)[0][1]

    def sections(self, pdk):
        """(file, section) for each of ``pdk``'s model libraries at this corner, in the order they are loaded."""
        if self.corner not in CORNERS:
            raise ValueError("corner %r: %s has %s" % (self.corner, pdk, ", ".join(CORNERS)))
        return [(f, s[self.corner]) for f, s in models(pdk)["lib"]]

    def model_lines(self, pdk, root=None):
        """The lines that load ``pdk``'s models at this corner: a ``.control`` block with ``pre_osdi`` for its
        compiled models (ihp-sg13g2), its ``.include`` files, then one ``.lib`` per model library."""
        m = models(pdk)
        root = root or _pdk_root()
        lines = []
        if m["osdi"]:
            lines += [".control"] + ["pre_osdi %s" % os.path.join(root, pdk, o) for o in m["osdi"]] + [".endc"]
        lines += [".include %s" % os.path.join(root, pdk, inc) for inc in m["include"]]
        lines += [".lib %s %s" % (os.path.join(root, pdk, f), s) for f, s in self.sections(pdk)]
        return lines

    def spice(self, pdk, root=None):
        """Model lines, ``.temp`` and ``.param vdd`` for a testbench written from scratch."""
        lines = self.model_lines(pdk, root) + [".temp %s" % _num(self.temp)]
        return lines + ([] if self.vdd is None else [".param vdd=%s" % _num(self.vdd)])


def _num(x):
    return "%.6g" % x


def _extremeness(c, nom, pvt):
    lo_v, _, hi_v = pvt["supply"]
    temps = pvt["temps"]
    classic = 0
    if c.corner == "ss" and c.vdd == lo_v and c.temp == max(temps):
        classic = 2
    elif c.corner == "ff" and c.vdd == hi_v and c.temp == min(temps):
        classic = 1
    away = (c.corner != nom.corner) + (c.vdd != nom.vdd) + (c.temp != nom.temp)
    return classic, away


def grid(pdk, corners=CORNERS, supplies=None, temps=None, order="extremes"):
    """Every (corner, supply, temperature) for ``pdk``; supplies and temperatures default to its table.
    ``supplies=(None,)`` leaves the supply out: one supply, conditions tagged ``ss_t125``.

    ``order="extremes"`` puts the classic worst cases first, then by the number of axes off nominal, the
    nominal last (stable within a rank); ``order="grid"`` keeps corner-major order."""
    pvt = table(pdk)
    supplies = tuple(pvt["supply"] if supplies is None else supplies)
    temps = tuple(pvt["temps"] if temps is None else temps)
    for c in corners:
        Condition(c, 0, 0).sections(pdk)             # an unknown corner fails here, not in ngspice
    conds = [Condition(c, None if v is None else float(v), float(t))
             for c, v, t in itertools.product(corners, supplies, temps)]
    if order == "grid":
        return conds
    if order != "extremes":
        raise ValueError("order: 'extremes' or 'grid', not %r" % order)
    nom = nominal(pdk)
    given = [v for v in supplies if v is not None]
    span = {"supply": (min(given), 0, max(given)) if given else (None, 0, None), "temps": temps}
    return sorted(conds, key=lambda c: tuple(-k for k in _extremeness(c, nom, span)))


_LIB = re.compile(r"^(\s*\.lib\s+)(\S+)(\s+)(\S+)(\s*)$", re.I)


def _family(pdk, path, section):
    """The index in MODELS[pdk]["lib"] of the model library a ``.lib path section`` line loads, or None."""
    path = path.replace("\\", "/")
    for i, (f, sections) in enumerate(models(pdk)["lib"]):
        if path.endswith(f) and section in sections.values():
            return i
    return None


def apply(text, cond, pdk, supply=None):
    """``text`` (a testbench) at ``cond``: each ``.lib`` line of one of ``pdk``'s model libraries gets the corner's
    section for its device family (lines the testbench doesn't have are not added), ``.temp`` is set (added before
    ``.control``/``.end`` when missing), and when ``supply`` names a voltage source its DC value becomes
    ``cond.vdd``. Raises when no model library line or the source is missing."""
    if supply and cond.vdd is None:
        raise ValueError("supply %s named, but the condition has no supply value" % supply)
    sections = cond.sections(pdk)
    out, found_lib, found_src, has_temp = [], False, supply is None, False
    for line in text.splitlines():
        m = _LIB.match(line)
        i = _family(pdk, m.group(2), m.group(4)) if m else None
        if i is not None:
            line = m.group(1) + m.group(2) + m.group(3) + sections[i][1] + m.group(5)
            found_lib = True
        elif re.match(r"^\s*\.temp\b", line, re.I):
            line = ".temp %s" % _num(cond.temp)
            has_temp = True
        elif supply and _is_source(line, supply):
            line = _set_dc(line, cond.vdd)
            found_src = True
        out.append(line)
    if not found_lib:
        raise ValueError("no .lib line for %s's %s" % (pdk, models(pdk)["lib"][0][0]))
    if not found_src:
        raise ValueError("no voltage source %s" % supply)
    if not has_temp:
        at = next((i for i, ln in enumerate(out) if re.match(r"^\s*\.(control|end)\b", ln, re.I)), len(out))
        out.insert(at, ".temp %s" % _num(cond.temp))
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def _is_source(line, name):
    words = line.split()
    return bool(words) and words[0].lower() == name.lower() and name[:1].lower() == "v"


def _set_dc(line, value):
    """A voltage source line with its DC value set: ``V1 a b 1.8``, ``V1 a b DC 1.8 AC 1`` and so on."""
    words = line.split()
    rest = words[3:]
    if rest and rest[0].lower() == "dc" and len(rest) > 1:
        rest[1] = _num(value)
    elif rest and not re.match(r"^(ac|pulse|sin|pwl|exp|sffm)\b", rest[0], re.I):
        rest[0] = _num(value)
    else:
        rest = ["DC", _num(value)] + rest
    return " ".join(words[:3] + rest)


_WRITE = re.compile(r"^(\s*write\s+)(\"[^\"]+\"|'[^']+'|\S+)(.*)$", re.I)


def rename_raw(text, tag):
    """``text`` with each ``write <name>.raw`` of its control blocks writing ``<name>.<tag>.raw`` instead, so the
    decks of one batch run side by side in one folder keep their own waveforms (the xschem contract,
    pvt-results.md)."""
    out, inside = [], False
    for line in text.splitlines():
        head = line.split()[0].lower() if line.split() else ""
        if head == ".control":
            inside = True
        elif head == ".endc":
            inside = False
        elif inside:
            m = _WRITE.match(line)
            if m:
                q = m.group(2)[0] if m.group(2)[0] in "\"'" else ""
                name = m.group(2).strip("\"'")
                root, ext = os.path.splitext(name)
                line = "%s%s%s.%s%s%s%s" % (m.group(1), q, root, tag, ext, q, m.group(3))
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def raw_files(text):
    """The raw files the control blocks of ``text`` write, as named there, in order and without repeats."""
    out, inside = [], False
    for line in text.splitlines():
        head = line.split()[0].lower() if line.split() else ""
        if head in (".control", ".endc"):
            inside = head == ".control"
        elif inside:
            m = _WRITE.match(line)
            if m and m.group(2).strip("\"'") not in out:
                out.append(m.group(2).strip("\"'"))
    return out



# -- a batch from the command line (the xschem contract, pvt-results.md) ------------------------------------------
RESULTS = "results.json"
_NAME = re.compile(r"^[a-z_][a-z0-9_.]*$")


class BatchError(ValueError):
    """Nothing ran: bad arguments or config."""


def _config_pdk(cfg, path):
    pdk = (getattr(cfg, "contract", {}).get("models") or {}).get("pdk")
    if not pdk:
        raise BatchError("%s: no models.pdk, so the PDK of the grid is unknown" % path)
    return pdk


def _unique(values):
    out = []
    for v in values:
        if v not in out:
            out.append(v)
    return out


def write_decks(testbench, config_path, work, corners=None, supply=None, supplies=None, temps=None,
                extract=False):
    """Assemble ``testbench`` with the config at ``config_path`` (its view bindings, SIM-8) in ``work``, and write
    one deck per condition there, ``<stem>.<tag>.spice``, with its own raw files: (header, [(Condition, deck)])
    where the header is the start of ``results.json``."""
    from . import config as configs
    from .record import views as deck_views
    from klayout_tools.schematic.listener import CONTRACT_VERSION
    from klayout_tools.verify import receipt as rc
    testbench, config_path, work = (os.path.abspath(p) for p in (testbench, config_path, work))
    if not os.path.isfile(testbench):
        raise BatchError("no testbench netlist %s" % testbench)
    cfg = configs.Config.load(config_path)
    pdk = _config_pdk(cfg, config_path)
    if supplies is not None and not supply:
        raise BatchError("--supplies needs --supply, the source they set")
    pvt = table(pdk)
    corners = _unique(corners or CORNERS)
    temps = _unique(float(t) for t in (pvt["temps"] if temps is None else temps))
    if supply:
        supplies = _unique(float(v) for v in (pvt["supply"] if supplies is None else supplies))
    else:
        supplies = [None]
    conds = grid(pdk, corners, supplies, temps)
    seen = {}
    for c in conds:
        other = seen.setdefault(c.tag, c)
        if other is not c:          # the tag rounds the supply to 1 mV and the temperature to 0.1 C
            raise BatchError("conditions %s and %s share the tag %s (supplies are tagged to 1 mV, temperatures "
                             "to 0.1 C): use values that differ by more" % (_describe(other), _describe(c), c.tag))
    base, _ = configs.assemble(testbench, cfg, work, label="pvt", extract=extract)
    with open(base) as f:
        text = f.read()
    stem = os.path.splitext(os.path.basename(testbench))[0]
    decks = []
    for c in conds:
        deck = os.path.join(work, "%s.%s.spice" % (stem, c.tag))
        new = _one_thread(rename_raw(apply(text, c, pdk, supply=supply), c.tag))
        old = None
        if os.path.isfile(deck):
            with open(deck) as f:
                old = f.read()
        if new != old:                      # an unchanged deck keeps its hash, so its run record resumes
            with open(deck, "w") as f:
                f.write(new)
        decks.append((c, deck))
    header = {
        "version": CONTRACT_VERSION,
        "testbench": testbench,
        "config": {"path": config_path, "sha256": rc.sha256(config_path)},
        "pdk": pdk,
        "supply": supply or None,
        "axes": {"corner": corners, "supply": supplies, "temperature": temps},
        "views": {k: v for k, v in deck_views(base).items() if v != "schematic"},
    }
    return header, decks


def _describe(c):
    return "%s %s%g C" % (c.corner, "" if c.vdd is None else "%g V " % c.vdd, c.temp)


def _one_thread(text):
    """``text`` with ``set num_threads=1`` at the start of its first control block, as ``sim.runner`` runs it
    (``sim.config.simulate`` adds the line when it is missing, which would change the deck's hash)."""
    if "\nset num_threads=" in text:
        return text
    return re.sub(r"(?im)^\.control[ \t]*$", ".control\nset num_threads=1", text, count=1)


def _raw_paths(deck):
    """The raw files ``deck`` writes, as paths next to it."""
    with open(deck) as f:
        return [os.path.join(os.path.dirname(deck), n) for n in raw_files(f.read())]


def remove_raw(deck):
    """Remove the raw files ``deck`` writes, before it runs: one left from an earlier run must not be reported as
    this run's when ngspice writes none (``run_batch`` passes this to ``sim.runner.run_many``)."""
    for p in _raw_paths(deck):
        if os.path.isfile(p):
            os.remove(p)


def condition_entry(cond, deck, outcome, folder):
    """``results.json``'s entry for one condition, from its ``sim.runner.Outcome`` and run record; paths relative
    to ``folder``. ``raw``: the deck's raw file if there is one; ``run_batch`` removes it before a condition runs,
    so for a condition that ran it is this run's, and for a resumed one the run its record describes."""
    from . import record
    r = record.read(deck) or {}
    raw = next((p for p in _raw_paths(deck) if os.path.isfile(p)), None)
    error = outcome.error
    if error is not None and not str(error).strip():
        error = "ngspice failed"
    return {
        "tag": cond.tag,
        "corner": cond.corner,
        "supply": cond.vdd,
        "temperature": cond.temp,
        "status": "ok" if outcome.ok else "failed",
        "resumed": bool(outcome.resumed),
        "seconds": r.get("seconds"),
        "error": None if outcome.ok else str(error),
        "results": {k.lower(): float(v) for k, v in (outcome.results or {}).items()
                    if _NAME.match(k.lower()) and isinstance(v, (int, float))} if outcome.ok else {},
        "deck": os.path.relpath(deck, folder),
        "raw": os.path.relpath(raw, folder) if raw else None,
        "record": os.path.relpath(record.path_of(deck), folder),
    }


def run_batch(testbench, config_path, work=None, corners=None, supply=None, supplies=None, temps=None,
              parallel=None, resume=True, extract=False):
    """Run the PVT grid on ``testbench`` and write ``results.json`` in ``work`` (default ``<netlist>.kt/pvt``):
    its path and contents. Raises BatchError or ``sim.config.ConfigError`` (bad arguments or config), or
    ``sim.runner.SmokeFailed``, when nothing ran."""
    import datetime
    from . import runner
    from klayout_tools.verify import receipt as rc
    work = os.path.abspath(work or os.path.join(os.path.abspath(testbench) + ".kt", "pvt"))
    os.makedirs(work, exist_ok=True)
    header, decks = write_decks(testbench, config_path, work, corners, supply, supplies, temps, extract)
    # a failed meas leaves only that measurement out (pvt-results.md, Conditions: results)
    outcomes = runner.run_many([d for _, d in decks], parallel=parallel, resume=resume, require_results=False,
                               before_run=remove_raw, failed_measures="drop")
    doc = dict(header)
    doc["date"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc["conditions"] = [condition_entry(c, d, o, work) for (c, d), o in zip(decks, outcomes)]
    path = os.path.join(work, RESULTS)
    rc.write(path, doc)
    return path, doc


def _floats(text):
    try:
        return [float(x) for x in text.split(",") if x.strip()]
    except ValueError:
        raise BatchError("not a list of numbers: %r" % text)


def main(argv=None):
    """``python3 -m klayout_tools.sim.pvt``: exit 0 when every condition ran, 1 when one failed (results.json is
    written either way), 2 when nothing ran."""
    import argparse
    import sys
    from . import config as configs
    from . import runner
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.sim.pvt",
                                 description="Run a PVT grid (corner x supply x temperature) on a testbench "
                                             "netlist and write results.json (the xschem contract, "
                                             "pvt-results.md).")
    ap.add_argument("testbench", help="xschem's netlist of the testbench")
    ap.add_argument("--config", required=True, help="the testbench's <tb>.sim.json")
    ap.add_argument("--corners", help="corners, comma separated (default: all five)")
    ap.add_argument("--supply", help="the voltage source whose DC value is the supply (default: left as it is)")
    ap.add_argument("--supplies", help="supply values in V, comma separated (default: the PDK's table)")
    ap.add_argument("--temps", help="temperatures in C, comma separated (default: the PDK's table)")
    ap.add_argument("--parallel", type=int, help="ngspice runs side by side (default: a quarter of the cores)")
    ap.add_argument("--work", help="folder for the decks and results.json (default: <netlist>.kt/pvt)")
    ap.add_argument("--no-resume", action="store_true", help="run every condition again")
    ap.add_argument("--extract", action="store_true", help="extract missing or stale views with kpex")
    # "--temps -40,27,125": argparse takes a value starting with "-" for an option; join it to its option
    argv = list(sys.argv[1:] if argv is None else argv)
    for i in range(len(argv) - 2, -1, -1):
        if argv[i] in ("--temps", "--supplies") and argv[i + 1].startswith("-"):
            argv[i:i + 2] = ["%s=%s" % (argv[i], argv[i + 1])]
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        path, doc = run_batch(
            a.testbench, a.config, a.work,
            corners=a.corners.split(",") if a.corners else None, supply=a.supply,
            supplies=_floats(a.supplies) if a.supplies else None, temps=_floats(a.temps) if a.temps else None,
            parallel=a.parallel, resume=not a.no_resume, extract=a.extract)
    except (BatchError, configs.ConfigError, runner.SmokeFailed, ValueError, OSError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    failed = [c for c in doc["conditions"] if c["status"] != "ok"]
    for c in doc["conditions"]:
        print("%-16s %s%s" % (c["tag"], c["status"], " (resumed)" if c["resumed"] else ""))
    if failed:
        print("%d of %d conditions failed" % (len(failed), len(doc["conditions"])), file=sys.stderr)
    print(path)
    return 1 if failed else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
