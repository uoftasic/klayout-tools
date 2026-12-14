"""Opt-in RustDRC and RustLVS trial runs on a layout file."""

import argparse
import json
import os
from pathlib import Path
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
    return [binary, "compare", "--layout", layout, "--schematic", str(Path(schematic).resolve()), *common]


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
