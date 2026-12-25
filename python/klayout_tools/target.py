"""Run a target (roadmap TPO-6): the checks and outputs of one cell, listed in a file, with one command.

    python3 -m klayout_tools.target cell.target.yaml                 # every step, in order; exits 1 when one fails
    python3 -m klayout_tools.target cell.target.yaml --only drc,lvs  # some of them
    python3 -m klayout_tools.target cell.target.yaml --check         # read the file, run nothing

    format: 1
    pdk: sky130A
    layout: my_cell.gds
    top: my_cell
    schematic: my_cell.sch                # or a SPICE netlist
    steps:
      - export                            # the GDS without the tools' overlays; the steps after it use that file
      - drc
      - lvs
      - template: cell.yaml
      - extract: {mode: C}
      - cace: {datasheet: cace/my_cell.yaml}

A step that fails does not stop the ones after it, except those that need what it writes. ``<work>/target.json`` keeps
each step's result. Paths are relative to the target file. The steps and their options are in ``STEPS`` and in
docs/guide/target.md.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

from klayout_tools import pdk as pdk_rules

FORMAT = 1
RESULT = "target.json"
_KEYS = {"format", "pdk", "layout", "top", "schematic", "work", "design", "receipt", "steps"}


class TargetError(ValueError):
    def __init__(self, path, problems):
        self.problems = list(problems)
        super().__init__("%s: %s" % (path, "; ".join(self.problems)))


class StepFailed(RuntimeError):
    """What a step raises when it ran and did not pass: the text is its summary."""


class Target:
    def __init__(self, data, path):
        self.path = os.path.abspath(path)
        self.pdk, self.top = data["pdk"], data["top"]
        self.layout = self.file(data["layout"])
        self.schematic = self.file(data["schematic"]) if data.get("schematic") else None
        self.work = self.file(data.get("work", "build"))
        self.design = data.get("design", self.top)
        self.receipt = self.file(data["receipt"]) if data.get("receipt") else None
        self.steps = [_step(s) for s in data["steps"]]
        self.gds = self.layout            # what the steps read: the exported file once there is one
        self.exported = None              # None: no export step ran; False: it failed
        self.netlist = None
        self.results = {}                 # step name -> what it adds to target.json

    def file(self, name):
        return os.path.normpath(os.path.join(os.path.dirname(self.path), os.path.expanduser(name)))

    def folder(self, name):
        path = os.path.join(self.work, name)
        os.makedirs(path, exist_ok=True)
        return path

    def spice(self):
        """The schematic's netlist; a .sch is netlisted by xschem, once."""
        if self.netlist is None:
            if self.schematic.endswith(".sch"):
                from klayout_tools.schematic import xschem
                self.netlist = xschem.netlist(self.schematic, self.pdk, self.folder("netlist"))
            else:
                self.netlist = self.schematic
        return self.netlist


# -- the steps ------------------------------------------------------------------------------------------------
# each: (target, options) -> summary text; what it leaves in target.results[name] goes to target.json
def _export(t, opts):
    import klayout.db as db
    from klayout_tools.verify import tapeout
    t.exported = False
    layout = db.Layout()
    layout.read(t.layout)
    cell = layout.cell(t.top)
    if cell is None:
        raise StepFailed("no cell %s in %s" % (t.top, t.layout))
    out = t.file(opts["out"]) if opts.get("out") else os.path.join(t.folder("export"), t.top + ".gds")
    if os.path.abspath(out) == os.path.abspath(t.layout):
        raise StepFailed("out is the layout itself")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    report = tapeout.write(layout, cell, out, t.pdk)
    t.gds = t.exported = out
    t.results["export"] = {"gds": out, "removed": report.removed}
    return report.text()


def _drc(t, opts):
    from klayout_tools.verify import receipt
    t.results["drc"] = got = receipt.run_drc(t.gds, t.top, t.folder("drc"), t.pdk)
    return _judge(got, "drc", lambda r: r.get("violations") == 0)


def _lvs(t, opts):
    from klayout_tools.verify import receipt
    t.results["lvs"] = got = receipt.run_lvs(t.gds, t.top, t.spice(), t.folder("lvs"), t.pdk,
                                             opts.get("blackboxes", ()), opts.get("skip"))
    return _judge(got, "lvs", lambda r: "skipped" in r or r.get("matched") is True)


def _judge(got, kind, good):
    from klayout_tools.verify import receipt
    text = ", ".join("%s %s" % (e, receipt.cell(r, kind) + (": " + r["error"] if "error" in r else ""))
                     for e, r in got.items())
    if not all(good(r) for r in got.values()):
        raise StepFailed(text)
    return text


def _template(t, opts):
    from klayout_tools.verify import receipt
    from klayout_tools.verify import template
    path = t.file(opts["file"])
    _, _, found = template.check_file(path, t.gds, t.top, link=t.layout)
    rdb = template.write_rdb(found, t.top, os.path.join(t.folder("template"), "template.lyrdb"))
    t.results["template"] = dict(receipt.drc_result(template.counts(found)), file=path, rdb=rdb)
    if found:
        raise StepFailed("%d findings: %s" % (len(found), "; ".join(template.counts(found))))
    return "fits %s" % os.path.basename(path)


def _density(t, opts):
    from klayout_tools.verify import fill
    d = fill.density(t.gds, t.top, t.pdk)
    t.results["density"] = {"windows": d.checked_windows, "errors": len(d.errors),
                            "rdb": d.write_rdb(os.path.join(t.folder("density"), "density.lyrdb"))}
    if d.ok:
        return "within the limits"
    what = "%s outside the limits" % ", ".join(dict.fromkeys(e[0] for e in d.errors))
    if d.checked_windows or opts.get("chip"):
        raise StepFailed("%s, %d places" % (what, len(d.errors)))
    return "%s, not judged: they are for a whole chip (chip: true judges them)" % what


def _antenna(t, opts):
    from klayout_tools.verify import antenna
    a = antenna.check(t.gds, t.top, t.folder("antenna"), t.pdk)
    t.results["antenna"] = {"violations": len(a.violations),
                            "rdb": a.write_rdb(os.path.join(t.folder("antenna"), "antenna.lyrdb"))}
    if not a.ok:
        raise StepFailed(a.summary())
    return a.summary()


def _extract(t, opts):
    from klayout_tools.verify import pex
    r = pex.run(t.gds, t.top, t.folder("extract"), t.pdk, t.spice() if t.schematic else None, opts.get("mode", "RC"),
                reduce=opts.get("reduce"))
    t.results["extract"] = {"netlist": r["netlist"], "warnings": r["warnings"], "problems": r["problems"]}
    if r["problems"]:
        raise StepFailed("; ".join(map(str, r["problems"])))
    return "%s" % r["netlist"]


def _cace(t, opts):
    if shutil.which("cace") is None:
        raise StepFailed("cace is not installed")
    from klayout_tools.sim import datasheet
    sheet = t.file(opts["datasheet"])
    runs = t.folder("cace")
    source, extracted = opts.get("source", "schematic"), None
    if source == "kpex":
        source, extracted = "pex", _kpex_view(t, sheet)
    try:
        return _run_cace(t, opts, sheet, runs, source, datasheet)
    finally:
        if extracted:
            os.remove(extracted)          # or CACE would go on using it as its own extraction


def _kpex_view(t, sheet):
    """The extract step's netlist, where CACE looks for its extracted one."""
    from klayout_tools.sim import config, testbench
    netlist = t.results.get("extract", {}).get("netlist")
    if not netlist:
        raise StepFailed("source kpex needs the netlist of an extract step before it")
    subckts = config.read_subckts(t.spice())
    if t.top not in subckts:
        raise StepFailed("no subcircuit %s in %s" % (t.top, t.spice()))
    return testbench.kpex_view(sheet, netlist, subckts[t.top][0], testbench.ground_pin(sheet))


def _run_cace(t, opts, sheet, runs, source, datasheet):
    from klayout_tools.core.threads import tool_threads
    jobs = tool_threads()                 # KT_DECK_THREADS: that many simulations at once, one thread each
    cmd = ["cace", datasheet.limited(sheet, runs) if jobs else sheet, "--source", source,
           "--no-plot", "--no-progress-bar", "--run-path", runs]
    if opts.get("parameters"):
        cmd += ["-p"] + opts["parameters"]
    if jobs:
        cmd += ["-j", str(jobs)]
    # the datasheet's own root is relative to the folder CACE starts in: the design's, one above cace/
    folder = os.path.dirname(sheet)
    p = subprocess.run(cmd, cwd=os.path.dirname(folder) if os.path.basename(folder) == "cace" else folder,
                       env=dict(os.environ, PDK=t.pdk), capture_output=True, text=True, stdin=subprocess.DEVNULL)
    log = os.path.join(runs, "cace.log")
    out = p.stdout + p.stderr
    with open(log, "w") as f:
        f.write(out)
    passed, failed = len(re.findall(r"\bPass\b", out)), len(re.findall(r"\bFail\b", out))
    t.results["cace"] = {"passed": passed, "failed": failed, "exit_code": p.returncode, "log": log}
    if p.returncode or failed or not passed:
        raise StepFailed("%d results pass, %d fail, cace's exit code %d (%s)" % (passed, failed, p.returncode, log))
    return "%d results pass" % passed


# name -> (function, {option: type}, the option a plain value sets, needs the schematic)
STEPS = {
    "export": (_export, {"out": str}, "out", False),
    "drc": (_drc, {}, None, False),
    "lvs": (_lvs, {"blackboxes": list, "skip": dict}, None, True),
    "template": (_template, {"file": str}, "file", False),
    "density": (_density, {"chip": bool}, None, False),
    "antenna": (_antenna, {}, None, False),
    "extract": (_extract, {"mode": str, "reduce": str}, "mode", False),
    "cace": (_cace, {"datasheet": str, "source": str, "parameters": list}, "datasheet", False),
}
SOURCES = ("schematic", "kpex", "layout", "pex", "rcx", "best")       # of cace; kpex is the extract step's netlist
_REQUIRED = {"template": "file", "cace": "datasheet"}
_FILES = {"template": "file", "cace": "datasheet"}


def _step(entry):
    """(name, options) of an entry of ``steps``: ``drc``, ``template: cell.yaml`` or ``lvs: {skip: ...}``."""
    if isinstance(entry, str):
        return entry, {}
    (name, value), = entry.items()
    if value is None:
        return name, {}
    return name, value if isinstance(value, dict) else {STEPS[name][2]: value}


# -- reading the file -----------------------------------------------------------------------------------------
def _step_problems(k, entry, data):
    where = "steps[%d]" % k
    if not isinstance(entry, str) and not (isinstance(entry, dict) and len(entry) == 1):
        return ["%s: a step's name, or its name and options" % where]
    name = entry if isinstance(entry, str) else next(iter(entry))
    if name not in STEPS:
        return ["%s: no step %r (have: %s)" % (where, name, ", ".join(STEPS))]
    _, known, short, needs_schematic = STEPS[name]
    value = None if isinstance(entry, str) else entry[name]
    if value is not None and not isinstance(value, dict) and short is None:
        return ["%s: %s takes %s" % (where, name, "the options %s" % ", ".join(known) if known else "no options")]
    _, opts = _step(entry)
    out = ["%s: %s has no option %r%s" % (where, name, o, " (have: %s)" % ", ".join(known) if known else "")
           for o in opts if o not in known]
    kinds = {str: "text", list: "a list", dict: "a mapping", bool: "true or false"}
    out += ["%s: %s: %s is not %s" % (where, name, o, kinds[known[o]])
            for o, v in opts.items() if o in known and not isinstance(v, known[o])]
    if name in _REQUIRED and _REQUIRED[name] not in opts:
        out.append("%s: %s needs %s" % (where, name, _REQUIRED[name]))
    if needs_schematic and not data.get("schematic"):
        out.append("%s: %s needs a schematic" % (where, name))
    if out:
        return out
    if name == "lvs":
        from klayout_tools.verify.receipt import LVS_ENGINES
        out += ["%s: lvs: no engine %r to skip (have: %s)" % (where, e, ", ".join(LVS_ENGINES))
                for e in opts.get("skip", {}) if e not in LVS_ENGINES]
    if name == "cace" and opts.get("source", "schematic") not in SOURCES:
        out.append("%s: cace: source %r is not one of %s" % (where, opts["source"], ", ".join(SOURCES)))
    if name == "extract":
        from klayout_tools.verify import pex
        if opts.get("mode", "RC") not in pex.MODES:
            out.append("%s: extract: mode %r is not one of %s" % (where, opts["mode"], ", ".join(pex.MODES)))
    return out


def from_dict(data, path):
    """The Target in ``data``. TargetError with every problem found, missing input files included."""
    if not isinstance(data, dict):
        raise TargetError(path, ["not a target (a YAML mapping)"])
    problems = ["unknown key %r (have: %s)" % (k, ", ".join(sorted(_KEYS))) for k in data if k not in _KEYS]
    if data.get("format") != FORMAT:
        problems.append("format: %r is not supported (this version reads format: %d)" % (data.get("format"), FORMAT))
    if data.get("pdk") not in pdk_rules.NAMES:
        problems.append("pdk: %r is not one of %s" % (data.get("pdk"), ", ".join(pdk_rules.NAMES)))
    for key in ("layout", "top", "schematic", "work", "design", "receipt"):
        if key in data or key in ("layout", "top"):
            if not isinstance(data.get(key), str) or not data[key]:
                problems.append("%s: missing or not text" % key)
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        problems.append("steps: a list with at least one step")
        steps = []
    for k, entry in enumerate(steps):
        problems += _step_problems(k, entry, data)
    if problems:
        raise TargetError(path, problems)
    t = Target(data, path)
    names = [n for n, _ in t.steps]
    problems += ["steps: %s is there twice" % n for n in sorted({n for n in names if names.count(n) > 1})]
    if dict(t.steps).get("cace", {}).get("source") == "kpex":
        if "extract" not in names[:names.index("cace")]:
            problems.append("steps: cace with source kpex needs an extract step before it")
        if not t.schematic:
            problems.append("steps: cace with source kpex needs a schematic, for the order of the ports")
    if "export" in names[1:]:
        problems.append("steps: export goes first, so that every other step checks what it writes")
    if t.receipt and not {"drc", "lvs"} <= set(names):
        problems.append("receipt: needs the steps drc and lvs")
    files = [t.layout] + ([t.schematic] if t.schematic else []) + [t.file(o[_FILES[n]]) for n, o in t.steps if n in _FILES]
    problems += ["no file %s" % f for f in files if not os.path.isfile(f)]
    if problems:
        raise TargetError(path, problems)
    return t


def load(path):
    import yaml
    with open(path, encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise TargetError(path, ["not valid YAML: %s" % e]) from None
    return from_dict(data, path)


# -- running it -----------------------------------------------------------------------------------------------
def run(t, only=None, log=print):
    """Run the steps of ``t`` (those in ``only``, and export when it is a step). Returns, and writes to
    ``<work>/target.json``, {"target", "top", "pdk", "ok", "steps": [{"name", "ok", "summary", "seconds", ...}]}."""
    os.makedirs(t.work, exist_ok=True)
    out = {"target": t.path, "top": t.top, "pdk": t.pdk, "ok": False, "steps": []}
    result = os.path.join(t.work, RESULT)
    if os.path.exists(result):
        os.remove(result)
    for name, opts in t.steps:
        if only and name not in only and name != "export":
            continue
        start = time.monotonic()
        if t.exported is False:
            ok, summary = False, "not run: export failed"
        else:
            try:
                ok, summary = True, STEPS[name][0](t, opts)
            except StepFailed as e:
                ok, summary = False, str(e)
            except Exception as e:  # noqa: BLE001 - one step's trouble does not hide the others' results
                ok, summary = False, "%s: %s" % (type(e).__name__, str(e)[-800:])
        out["steps"].append(dict(t.results.get(name, {}), name=name, ok=ok, summary=summary,
                                 seconds=round(time.monotonic() - start, 1)))
        log("%-4s %-9s %s" % ("ok" if ok else "FAIL", name, summary))
    out["ok"] = bool(out["steps"]) and all(s["ok"] for s in out["steps"])
    if t.receipt and not only and {"drc", "lvs"} <= set(t.results):
        out["receipt"] = _receipt(t, {s["name"]: s["summary"] for s in out["steps"]})
    with open(result, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    return out


def _receipt(t, summaries):
    """Write the signoff receipt of a whole run; a template step that broke is an error in it."""
    from klayout_tools.verify import receipt
    steps = dict(t.steps)
    lvs, sheet, fits = steps["lvs"], steps.get("template"), t.results.get("template")
    if fits is not None:
        fits = {k: fits[k] for k in ("violations", "rules")}
    elif sheet:
        fits = {"error": summaries["template"]}
    r = receipt.build(t.design, t.pdk, t.top, t.gds, t.spice(), t.results["drc"], t.results["lvs"],
                      lvs.get("blackboxes", ()), template=sheet and t.file(sheet["file"]),
                      template_result=fits)
    return receipt.write(t.receipt, r)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.target", description="Run a cell's checks and outputs")
    ap.add_argument("target")
    ap.add_argument("--only", metavar="STEP[,STEP]", help="run these steps only (export, when there is one, always runs)")
    ap.add_argument("--check", action="store_true", help="read the file and run nothing")
    a = ap.parse_args(argv)
    try:
        t = load(a.target)
    except TargetError as e:
        print("%s:" % a.target, *e.problems, sep="\n  ", file=sys.stderr)
        return 2
    except OSError as e:
        print(e, file=sys.stderr)
        return 2
    names = [n for n, _ in t.steps]
    only = [n for n in (a.only or "").split(",") if n]
    if set(only) - set(names):
        print("no step %s in %s (have: %s)" % (", ".join(sorted(set(only) - set(names))), a.target, ", ".join(names)),
              file=sys.stderr)
        return 2
    if a.check:
        print("%s: %s, %s" % (a.target, t.top, ", ".join(names)))
        return 0
    out = run(t, only, log=lambda text: print(text, flush=True))
    bad = [s["name"] for s in out["steps"] if not s["ok"]]
    print("%s: %s" % (t.top, "failed: " + ", ".join(bad) if bad else "every step passed"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
