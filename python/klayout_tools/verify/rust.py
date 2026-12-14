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

ENGINES = {"drc": "RustDRC", "lvs": "RustLVS"}
PDKS = ("sky130A", "gf180mcuD", "ihp-sg13g2")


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
# * a W or L without a unit is in metres, where sky130 netlists and the standard-cell CDL give microns;
# * W is the width of one finger (it multiplies W by nf), where W in these netlists is the total of all fingers;
# * every device parameter it reads must match the layout, which gives no area or perim (the standard-cell CDL has them).
# reference_netlist() writes a copy that says the same thing in RustLVS's terms; the PDK netlist is not changed.
_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$", re.I)
_MOS_KEEP = {"w", "l", "nf", "m"}
_STDCELL = re.compile(r"\b(sky130_fd_sc_\w+?)__\w+|\b(gf180mcu_fd_sc_\w+?)__\w+", re.I)


def _lines(text):
    """SPICE lines with "+" continuations joined."""
    out = []
    for line in text.splitlines():
        if line.startswith("+") and out:
            out[-1] += " " + line[1:].strip()
        else:
            out.append(line)
    return out


def _device_line(line):
    words = line.split()
    if not words or words[0][0].lower() not in "mx":
        return line
    is_mos = "fet" in [w for w in words if "=" not in w][-1].lower()
    out = []                         # words, a parameter as [key, value]
    for w in words:
        if "=" in w:
            key, value = w.split("=", 1)
            if is_mos and key.lower() not in _MOS_KEEP:
                continue
            w = [key, value]
        out.append(w)
    params = {w[0].lower(): w for w in out if isinstance(w, list)}
    for key in ("w", "l"):           # microns without a unit: a W or L over 0.1 mm is never meant as metres
        if key in params and _NUMBER.match(params[key][1]) and float(params[key][1]) > 1e-4:
            params[key][1] += "u"
    nf = params["nf"][1] if "nf" in params else ""
    if is_mos and "w" in params and _NUMBER.match(nf) and float(nf) > 1:
        m = re.match(r"^([0-9.eE+-]+)([a-zA-Z]*)$", params["w"][1])
        if m:
            params["w"][1] = "%.6g%s" % (float(m.group(1)) / float(nf), m.group(2))
    return " ".join("%s=%s" % tuple(w) if isinstance(w, list) else w for w in out)


def rustlvs_netlist(text):
    """``text`` (SPICE or CDL) with W and L in RustLVS's terms (see above)."""
    return "\n".join(_device_line(line) for line in _lines(text)) + "\n"


def stdcell_cdl(text, pdk):
    """The standard-cell CDL files of the libraries ``text`` instantiates, under $PDK_ROOT/<pdk>/libs.ref."""
    root = Path(os.environ.get("PDK_ROOT", "/foss/pdks")) / pdk / "libs.ref"
    libraries = sorted({(m.group(1) or m.group(2)).lower() for m in _STDCELL.finditer(text)})
    return [path for path in (root / lib / "cdl" / f"{lib}.cdl" for lib in libraries) if path.is_file()]


def reference_netlist(schematic, pdk, work):
    """Write RustLVS's copy of ``schematic`` into ``work``; return the arguments that pass it (and the standard
    cells' CDL, also converted, when it instantiates any)."""
    work = Path(work)
    text = Path(schematic).read_text(errors="replace")
    reference = work / "rustlvs_reference.spice"
    reference.write_text(rustlvs_netlist(text))
    args = ["--schematic", str(reference)]
    cdl = stdcell_cdl(text, pdk)
    if cdl:
        cells = work / "stdcells.cdl"
        cells.write_text("".join(rustlvs_netlist(path.read_text(errors="replace")) for path in cdl))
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
