"""Opt-in RustDRC and RustLVS trial runs on a layout file."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from klayout_tools.schematic import devmap, netlist

ENGINES = {"drc": "RustDRC", "lvs": "RustLVS"}
PDKS = ("sky130A", "gf180mcuD", "ihp-sg13g2")


def layout_pdk(obj, linked=None):
    """Resolve the checker technology, with the layout's explicit technology first."""
    from klayout_tools.core import pdk

    technology = pdk.technology_of(obj) or linked or os.environ.get("PDK")
    resolved = pdk.name(technology) or ("ihp-sg13g2" if technology == "sg13g2" else technology)
    if resolved not in PDKS:
        raise ValueError(f"Choose a supported layout technology ({', '.join(PDKS)})")
    if linked and linked != resolved:
        raise ValueError(f"The schematic uses {linked}, but the layout uses {resolved}")
    return resolved


def work_dir(parent=None):
    if parent is not None:
        parent = Path(parent).resolve()
        parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="rust_verify_", dir=parent))


def executable(check):
    binary = ENGINES[check].lower()
    home = Path(os.environ.get("KLAYOUT_HOME") or Path.home() / ".klayout")
    config = home / "klayout-tools" / "rust-tools.json"
    if config.is_file():
        try:
            installed = Path(json.loads(config.read_text())[check])
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ValueError(f"Could not read the Rust checker registration in {config}: {exc}") from exc
        if not installed.is_absolute() or not installed.is_file() or not os.access(installed, os.X_OK):
            raise ValueError(f"The registered {binary} is unavailable at {installed}. "
                             "Run scripts/install.sh --rust-from with your RustEDA checkout.")
        return str(installed)
    path = shutil.which(binary)
    if path is None:
        raise ValueError(f"{binary} was not found on PATH")
    return str(Path(path).absolute())


# RustLVS (RustEDA a8486dd) reads a reference netlist differently from the PDKs' own netlists, which netgen and the
# KLayout decks follow:
# * a W or L without a unit is in metres, where sky130 netlists and the standard-cell CDL give microns, and .option
#   (scale) is an error;
# * W is the width of one finger (it multiplies W by nf), where W in these netlists is the total of all fingers;
# * every device parameter it reads must match the layout, which gives no area or perim (the standard-cell CDL has
#   them), and must be a number or plain arithmetic (gf180's simulation netlists have int() in ad and as);
# * nothing after .end is read.
# reference_netlist() writes a copy that says the same thing in RustLVS's terms; the PDK netlist is not changed.
_MOS_KEEP = {"w", "l", "nf", "m"}
_PARAM = re.compile(r"\$?" + netlist._PARAM.pattern)       # CDL writes some as $name=value
_DROP = re.compile(r"\.(option|options|end)\b", re.I)
_STDCELL = re.compile(r"\b(sky130_fd_sc_\w+?)__\w+|\b(gf180mcu_fd_sc_\w+?)__\w+", re.I)
_SUBCKT = re.compile(r"\.subckt\s+(\S+)", re.I)


def _model(line):
    """The last word before the parameters: the model or subcircuit of an X or M line."""
    words = [w for w in _PARAM.sub(" ", netlist._CDL_T.sub("", line)).split() if w.lower() != "params:"]
    return words[-1].lower()


def _number(value):
    try:
        return netlist.si(value)
    except ValueError:
        return None


class _Reference:
    """What the lines of one netlist share: the device map, the length unit, and the parameters given with a unit."""

    def __init__(self, lines, pdk):
        self.map = devmap.DeviceMap.load(pdk) if pdk in ("sky130A", "gf180mcuD") else None
        self.scale = None                        # .option scale, None when the netlist sets none
        self.blocks = {m.group(1).lower() for m in map(_SUBCKT.match, lines) if m}
        self.with_unit = set()                   # names of parameters written like WN=4u
        self.without_unit = set()                # ... and like WN=4
        for line in lines:
            params = _PARAM.findall(line)
            if re.match(r"\.options?\b", line, re.I):
                scale = [_number(v) for k, v in params if k.lower() == "scale"]
                self.scale = scale[-1] if scale else self.scale
            elif line[0] == "." or (line[0] in "xX" and self.kind(line) is None):
                self.with_unit |= {k.lower() for k, v in params if netlist.has_suffix(v)}
                self.without_unit |= {k.lower() for k, v in params
                                      if _number(v) is not None and not netlist.has_suffix(v)}

    def kind(self, line):
        """"mos", another kind of the device map, or None for a line that is not a PDK device."""
        model = _model(line)
        if self.map is None or model in self.blocks:
            return None
        entry = self.map.entries.get(model)
        if entry:
            return entry["kind"]
        return "mos" if "fet" in model else None         # the standard cells' CDL: nfet_01v8

    def length(self, value):
        """A W or L in metres: a number, or an expression (str) when it names parameters."""
        number = _number(value)
        if number is None:
            scale = self.map.netlist_scale if self.scale is None else self.scale
            inner = netlist._bare(value)
            names = {m.group(1).lower() for m in netlist._IDENT.finditer(inner)}
            united = netlist.has_suffix("'%s'" % inner) or names & self.with_unit
            if scale != 1 and united:
                if names & self.with_unit & self.without_unit:
                    raise ValueError("%s mixes values with and without a unit" % value)
                scale = 1                        # WN=4u: already in metres
            return "(%s)*%g" % (inner, scale)
        if netlist.has_suffix(value):
            return number
        if self.scale is not None:
            return number * self.scale
        return number * 1e-6 if number > 1e-4 else number     # a W or L over 0.1 mm is never meant as metres

    def device(self, line):
        """An X or M line in RustLVS's terms."""
        kind = self.kind(line)
        if kind is None:
            return line
        line = netlist._CDL_T.sub("", line)
        params = {k.lower(): v for k, v in _PARAM.findall(line)}
        try:
            new = {k: self.length(params[k]) for k in ("w", "l") if k in params}
        except ValueError as e:
            raise ValueError("Cannot convert %s for RustLVS: %s" % (line.split()[0], e)) from e
        if kind == "mos":
            nf = params.get("nf", "1")
            fingers = _number(nf)
            if fingers is not None:
                new["nf"] = "%.10g" % fingers
            if "w" in new and fingers != 1:
                if fingers and not isinstance(new["w"], str):
                    new["w"] /= fingers
                else:
                    w = new["w"] if isinstance(new["w"], str) else "%.10g" % new["w"]
                    new["w"] = "%s/(%s)" % (w, netlist._bare(nf))

        def written(m):
            key = m.group(1)
            value = new.get(key.lower(), m.group(2))
            if kind == "mos" and key.lower() not in _MOS_KEEP:
                return ""
            if key.lower() in ("w", "l"):
                value = "'%s'" % value if isinstance(value, str) else "%.10gu" % (value * 1e6)
            return "%s=%s" % (key, value)
        return " ".join(_PARAM.sub(written, line).split())


def rustlvs_netlist(text, pdk):
    """``text`` (SPICE or CDL) with W and L in RustLVS's terms (see above)."""
    lines = netlist._lines(text)
    reference = _Reference(lines, pdk)
    return "\n".join(reference.device(line) if line[0] in "mMxX" else line
                     for line in lines if not _DROP.match(line)) + "\n"


def stdcell_cdl(text, pdk):
    """The standard-cell CDL files, under $PDK_ROOT/<pdk>/libs.ref, of the libraries ``text`` instantiates without
    defining the cells itself."""
    root = Path(os.environ.get("PDK_ROOT", "/foss/pdks")) / pdk / "libs.ref"
    defined = {name.lower() for name in _SUBCKT.findall(text)}
    libraries = sorted({(m.group(1) or m.group(2)).lower() for m in _STDCELL.finditer(text)
                        if m.group(0).lower() not in defined})
    return [path for path in (root / lib / "cdl" / f"{lib}.cdl" for lib in libraries) if path.is_file()]


def reference_netlist(schematic, pdk, work):
    """Write RustLVS's copy of ``schematic``, with the files it includes, into ``work``; return the arguments that
    pass it (and the standard cells' CDL, also converted, when it instantiates any)."""
    work = Path(work)
    text = netlist._with_includes(str(schematic))
    reference = work / "rustlvs_reference.spice"
    reference.write_text(rustlvs_netlist(text, pdk))
    args = ["--schematic", str(reference)]
    cdl = stdcell_cdl(text, pdk)
    if cdl:
        cells = work / "stdcells.cdl"
        cells.write_text("".join(rustlvs_netlist(path.read_text(errors="replace"), pdk) for path in cdl))
        args += ["--cell-cdl", str(cells)]
    return args


def command(check, layout, top, pdk, work, schematic=None):
    if pdk not in PDKS:
        raise ValueError(f"Choose a supported PDK ({', '.join(PDKS)})")
    binary = executable(check)
    work = Path(work).resolve()
    layout = str(Path(layout).resolve())
    common = ["--top", top, "--pdk", pdk, "--json", "--timing"]
    if check == "drc":
        return [binary, "check", "--gds", layout, "--suite", "main",
                "--out-rdb", str(work / "drc.lyrdb"), *common]
    if schematic is None:
        raise ValueError("RustLVS needs a reference netlist")
    return [binary, "compare", "--layout", layout, *reference_netlist(Path(schematic).resolve(), pdk, work), *common]


def _reason(report):
    """The reason in an unverified report: RustLVS writes it under "error", RustDRC under "diagnostic"."""
    reason = report.get("error") or report.get("diagnostic") or ""
    if isinstance(reason, dict):
        return reason.get("message") or json.dumps(reason)
    return str(reason)


def finish(check, work, code, stdout, stderr):
    """Save tool output and return a summary of the trial verdict."""
    work = Path(work)
    (work / "stderr.log").write_text(stderr)
    try:
        report = json.loads(stdout)
        if not isinstance(report, dict):
            raise ValueError("expected a JSON object")
    except ValueError:
        (work / "stdout.log").write_text(stdout)
        report = None
    else:
        (work / "result.json").write_text(stdout)
    if code not in (0, 1):
        detail = stderr.strip() or (_reason(report) if report else "")
        raise ValueError(f"{ENGINES[check]} could not verify the layout (exit {code})"
                         + (f". {detail[-500:]}" if detail else ""))
    if report is None:
        raise ValueError(f"{ENGINES[check]} returned invalid JSON")
    if check == "drc":
        if not (work / "drc.lyrdb").is_file():
            raise ValueError("RustDRC did not write a marker database")
        return "RustDRC clean" if code == 0 else "RustDRC found violations"
    return "RustLVS match" if code == 0 else "RustLVS mismatch"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=ENGINES)
    parser.add_argument("layout", help="GDS or OASIS for DRC, GDS or an extracted netlist for LVS")
    parser.add_argument("--top", required=True)
    parser.add_argument("--pdk", required=True, choices=PDKS)
    parser.add_argument("--schematic", help="Reference SPICE/CDL for LVS")
    parser.add_argument("--work", help="Parent directory for the run artifacts")
    args = parser.parse_args(argv)
    if args.check == "lvs" and not args.schematic:
        parser.error("lvs requires --schematic")
    try:
        work = work_dir(args.work)
        print(f"Files: {work}", flush=True)
        cmd = command(args.check, args.layout, args.top, args.pdk, work, args.schematic)
        start = time.monotonic()
        proc = subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace")
        message = finish(args.check, work, proc.returncode, proc.stdout, proc.stderr)
        print(f"{message} ({time.monotonic() - start:.2f} s)")
        return proc.returncode
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
