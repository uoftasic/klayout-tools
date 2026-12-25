"""Signoff receipts (roadmap VER-8): one JSON record per signed-off layout.

``signoff()`` runs KLayout DRC, Magic DRC, KLayout LVS and Magic + netgen LVS on a GDS (the helpers in
``verify.signoff``) and returns what it found as a receipt; with ``out=`` it also writes it. A receipt holds:

* ``design``, ``pdk``, ``top``, ``blackboxes`` and the UTC ``date``;
* ``inputs``: the GDS and the LVS schematic, each with its path, size and SHA-256;
* ``drc``: per engine, ``{"violations": n, "rules": {rule: count}}``, or ``{"error": text}`` when the run failed;
* ``lvs``: per engine, ``{"matched": bool}`` (KLayout adds ``circuits``), ``{"error": text}``, or
  ``{"skipped": reason}`` for an engine left out on purpose;
* ``template``: with a cell template (``verify.template``), ``{"violations": n, "rules": {rule: count}}`` or an error,
  and the template among the ``inputs``;
* ``versions``: klayout-tools, its git revision, KLayout, Magic, netgen and the image (``KMP_IMAGE``, which
  ``scripts/in_image.sh`` sets to the pinned digest);
* ``passed``: every DRC run clean, every LVS run matched and the template, if any, met (a skipped engine does not count against it).

Paths inside the repository are written relative to it, so receipts committed next to a design read the same
on every machine. ``tools/verify/audit.py`` reads them into the health table in ``designs/README.md``.

    python3 -m klayout_tools.verify.receipt GDS TOP SCHEMATIC [--pdk sky130A] [--blackbox NAME] [--template FILE]
        [--out FILE]
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

import klayout_tools

SCHEMA = 1
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DRC_ENGINES = ("klayout", "magic")
LVS_ENGINES = ("klayout", "netgen")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rel(path, root=REPO):
    """``path`` relative to ``root`` when it lies inside it, else absolute, with ``/`` separators."""
    path = os.path.abspath(path)
    inside = os.path.commonpath([path, root]) == root
    return (os.path.relpath(path, root) if inside else path).replace(os.sep, "/")


def file_record(path, root=REPO):
    return {"path": rel(path, root), "size": os.path.getsize(path), "sha256": sha256(path)}


def _first_line(cmd, pattern, timeout=30):
    """The first match of ``pattern`` in what ``cmd`` prints, or None (not installed, hung, no match)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(pattern, p.stdout + p.stderr)
    return m.group(1) if m else None


def git_revision(root=REPO):
    """The checked-out commit, with ``-dirty`` when tracked files have changes; None outside git."""
    rev = _first_line(["git", "-C", root, "rev-parse", "HEAD"], r"([0-9a-f]{40})")
    if rev and _first_line(["git", "-C", root, "status", "--porcelain", "--untracked-files=no"], r"(\S)"):
        rev += "-dirty"
    return rev


def versions():
    return {
        "klayout_tools": klayout_tools.__version__,
        "git": git_revision(),
        "klayout": _first_line(["klayout", "-b", "-v"], r"KLayout\s+(\S+)"),
        "magic": _first_line(["magic", "--version"], r"(\d+\.\d+\.\d+)"),
        "netgen": _first_line(["netgen", "-batch", "quit"], r"Netgen\s+(\S+)"),
        "image": os.environ.get("KMP_IMAGE") or os.environ.get("IIC_OSIC_TOOLS_VERSION"),
    }


def _error(exc):
    return {"error": ("%s: %s" % (type(exc).__name__, exc))[-800:]}


def drc_result(rules):
    return {"violations": sum(rules.values()), "rules": dict(sorted(rules.items()))}


def passed(receipt):
    """True when every DRC run is clean and every LVS run matched; engines marked skipped are left out."""
    drc = receipt.get("drc", {})
    lvs = receipt.get("lvs", {})
    if any(drc.get(e) is None for e in DRC_ENGINES) or any(lvs.get(e) is None for e in LVS_ENGINES):
        return False
    if "template" in receipt and receipt["template"].get("violations") != 0:
        return False
    return (all(drc[e].get("violations") == 0 for e in DRC_ENGINES)
            and all("skipped" in lvs[e] or lvs[e].get("matched") is True for e in LVS_ENGINES))


def build(design, pdk, top, gds, schematic, drc, lvs, blackboxes=(), root=REPO, now=None,
          template=None, template_result=None):
    """A receipt from results already in hand (``drc``/``lvs``: {engine: result} as described above; ``template``: the
    template file, with its ``template_result``)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    receipt = {
        "schema": SCHEMA,
        "design": design,
        "pdk": pdk,
        "top": top,
        "blackboxes": list(blackboxes),
        "date": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inputs": {"gds": file_record(gds, root), "schematic": file_record(schematic, root)},
        "drc": drc,
        "lvs": lvs,
        "versions": versions(),
    }
    if template:
        receipt["inputs"]["template"] = file_record(template, root)
        receipt["template"] = template_result
    receipt["passed"] = passed(receipt)
    return receipt


def write(path, receipt):
    """Write ``receipt`` to ``path`` atomically (a temporary file in the same folder, then ``os.replace``)."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".receipt.", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(receipt, f, indent=2, sort_keys=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return path


def read(path):
    with open(path) as f:
        receipt = json.load(f)
    if receipt.get("schema") != SCHEMA:
        raise ValueError("%s: receipt schema %r, expected %d" % (path, receipt.get("schema"), SCHEMA))
    return receipt


def run_drc(gds, top, work, pdk="sky130A"):
    """{engine: result} of both DRC engines; a run that raises is recorded as an error."""
    from klayout_tools.verify import signoff as so
    out = {}
    for engine, run in (("klayout", so.klayout_drc), ("magic", so.magic_drc)):
        folder = os.path.join(work, engine + "_drc")
        os.makedirs(folder, exist_ok=True)
        try:
            out[engine] = drc_result(run(gds, top, folder, pdk))
        except Exception as exc:  # noqa: BLE001 - recorded in the receipt
            out[engine] = _error(exc)
    return out


def run_lvs(gds, top, schematic, work, pdk="sky130A", blackboxes=(), skip=None):
    """{engine: result} of both LVS engines, but those ``skip`` ({engine: reason}) leaves out."""
    from klayout_tools.verify import signoff as so
    skip = dict(skip or {})
    unknown = set(skip) - set(LVS_ENGINES)
    if unknown:
        raise ValueError("unknown LVS engine to skip: %s" % ", ".join(sorted(unknown)))
    out = {}
    for engine, run in (("klayout", so.klayout_lvs), ("netgen", so.netgen_compare)):
        if engine in skip:
            out[engine] = {"skipped": skip[engine]}
            continue
        try:
            matched, info = run(gds, top, schematic, os.path.join(work, engine + "_lvs"), pdk, blackboxes=blackboxes)
            out[engine] = {"matched": bool(matched)}
            if engine == "klayout":
                out[engine]["circuits"] = info["circuits"]
        except Exception as exc:  # noqa: BLE001
            out[engine] = _error(exc)
    return out


def signoff(gds, top, schematic, work, pdk="sky130A", *, design=None, blackboxes=(), skip=None, out=None,
            root=REPO, template=None):
    """Run both DRCs and both LVS engines on ``gds`` and return the receipt (written to ``out`` if given).

    A run that raises is recorded as an error rather than stopping the others. ``skip`` maps an LVS engine to the
    reason it is left out (``{"netgen": "..."}``). ``template``: a cell template file the layout has to fit."""
    work = os.path.abspath(work)
    lvs = run_lvs(gds, top, schematic, work, pdk, blackboxes, skip)
    drc = run_drc(gds, top, work, pdk)
    fits = None
    if template:
        from klayout_tools.verify import template as template_check
        try:
            fits = drc_result(template_check.counts(template_check.check_file(template, gds, top)[2]))
        except Exception as exc:  # noqa: BLE001
            fits = _error(exc)
    receipt = build(design or top, pdk, top, gds, schematic, drc, lvs, blackboxes, root, template=template,
                    template_result=fits)
    if out:
        write(out, receipt)
    return receipt


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.verify.receipt", description=__doc__.split("\n")[0])
    ap.add_argument("gds")
    ap.add_argument("top")
    ap.add_argument("schematic", help="the LVS netlist (SPICE) with a .subckt named like TOP")
    ap.add_argument("--pdk", default=os.environ.get("PDK", "sky130A"))
    ap.add_argument("--design", help="design name in the receipt (default: TOP)")
    ap.add_argument("--blackbox", action="append", default=[], help="macro compared by its pins (repeatable)")
    ap.add_argument("--skip-netgen", metavar="REASON", help="leave netgen out, with this reason")
    ap.add_argument("--template", help="a cell template (YAML) the layout has to fit")
    ap.add_argument("--work", help="folder for the runs (default: a temporary folder)")
    ap.add_argument("--out", help="receipt file (default: <gds folder>/<top>.signoff.json)")
    a = ap.parse_args(argv)
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.gds)), a.top + ".signoff.json")
    skip = {"netgen": a.skip_netgen} if a.skip_netgen else None
    with tempfile.TemporaryDirectory(prefix="signoff_") as tmp:
        r = signoff(a.gds, a.top, a.schematic, a.work or tmp, a.pdk, design=a.design, blackboxes=a.blackbox,
                    skip=skip, out=out, template=a.template)
    print("%s %s/%s: %s -> %s" % ("PASS" if r["passed"] else "FAIL", r["design"], r["pdk"], summary(r), out))
    return 0 if r["passed"] else 1


def cell(result, kind):
    """A short text for one engine's result: ``clean``, ``3 (m1.2 x2, ...)``, ``match``, ``mismatch``,
    ``error``, ``skipped`` or ``—`` when absent."""
    if result is None:
        return "—"
    if "error" in result:
        return "error"
    if "skipped" in result:
        return "skipped"
    if kind == "drc":
        n = result.get("violations", 0)
        if not n:
            return "clean"
        top = sorted(result.get("rules", {}).items(), key=lambda kv: -kv[1])[:2]
        return "%d (%s)" % (n, ", ".join("%s x%d" % kv for kv in top))
    return "match" if result.get("matched") else "mismatch"


def summary(receipt):
    parts = ["%s DRC %s" % (e, cell(receipt["drc"].get(e), "drc")) for e in DRC_ENGINES]
    parts += ["%s LVS %s" % (e, cell(receipt["lvs"].get(e), "lvs")) for e in LVS_ENGINES]
    if "template" in receipt:
        parts.append("template %s" % cell(receipt["template"], "drc"))
    return ", ".join(parts)


if __name__ == "__main__":
    sys.exit(main())
