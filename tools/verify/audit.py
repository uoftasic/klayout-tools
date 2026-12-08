#!/usr/bin/env python3
"""Signoff health of the reference designs (roadmap VER-8), read from their signoff receipts.

Every layout in TARGETS has a receipt next to its GDS, ``designs/<design>/<pdk>/<layout>.signoff.json``, written
by ``klayout_tools.verify.receipt``. This tool runs the signoff that writes them and turns them into the table
between the ``signoff`` markers in ``designs/README.md``:

    python3 tools/verify/audit.py run [ota5t/sky130A ...]   sign off (all, or the named design/pdk or layout/pdk),
                                                            write the receipts; needs the pinned image
    python3 tools/verify/audit.py                           rewrite the table in designs/README.md
    python3 tools/verify/audit.py --check                   exit 1 if the table is out of date
    python3 tools/verify/audit.py --strict                  exit 1 unless every layout has a passing receipt
                                                            whose GDS and schematic are unchanged since

Run it in the image: ``scripts/in_image.sh 'python3 tools/verify/audit.py run'``.
"""

import argparse
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "python"))

from klayout_tools.verify import receipt as rc  # noqa: E402

DESIGNS = os.path.join(REPO, "designs")
README = os.path.join(DESIGNS, "README.md")
BEGIN = "<!-- signoff:begin (written by tools/verify/audit.py) -->"
END = "<!-- signoff:end -->"

# (design folder, pdk, layout (the GDS file's name), top cell, LVS schematic, black boxes,
#  LVS engines left out with the reason)
NETGEN_DUMMIES = "the layout's dummy devices are dropped only by the KLayout deck"
TARGETS = [
    ("ota5t", "sky130A", "ota5t", "ota5t", "ota5t.spice", (), {}),
    ("ota5t", "gf180mcuD", "ota5t", "ota5t", "ota5t.spice", (), {}),
    ("ota5t_cc", "sky130A", "ota5t_cc", "ota5t_cc", "ota5t_cc.spice", (), {"netgen": NETGEN_DUMMIES}),
    ("ldo", "sky130A", "ldo", "ldo", "ldo.spice", (), {}),
    ("ldo", "gf180mcuD", "ldo", "ldo", "ldo.spice", (), {}),
    ("buck", "sky130A", "buck", "buck", "buck.spice", (), {}),
    ("buck", "gf180mcuD", "buck", "buck", "buck.spice", (), {}),
    ("buck", "sky130A", "buck_hw", "buck", "buck_hw.spice", (), {}),     # same top cell, HW_FET low side
    ("ota_miller", "sky130A", "ota_miller", "ota_miller", "ota_miller.spice", (), {}),
    ("bandgap", "sky130A", "bandgap", "bandgap", "bandgap.spice", (), {}),
    ("cdac6", "sky130A", "cdac6", "cdac6", "cdac6.spice", (), {}),
    ("twophase", "sky130A", "twophase", "twophase", "twophase.spice", (), {}),
    ("rtl_box", "sky130A", "mixed_top", "mixed_top", "mixed_top_lvs.spice", ("thermometer",), {}),
    ("buck", "sky130A", "buck_ctrl", "buck_ctrl", "buck_ctrl_lvs.spice", ("pwm_dt",), {}),
]


def paths(target, root=REPO):
    design, pdk, layout, _, schematic = target[:5]
    folder = os.path.join(root, "designs", design, pdk)
    return (os.path.join(folder, layout + ".gds"), os.path.join(folder, schematic),
            os.path.join(folder, layout + ".signoff.json"))


def select(names, targets=TARGETS):
    """The targets named ``design/pdk`` or ``layout/pdk`` (all when ``names`` is empty)."""
    if not names:
        return list(targets)
    chosen = [t for t in targets if "%s/%s" % (t[0], t[1]) in names or "%s/%s" % (t[2], t[1]) in names]
    known = {"%s/%s" % (t[i], t[1]) for t in targets for i in (0, 2)}
    missing = [n for n in names if n not in known]
    if missing:
        raise SystemExit("unknown layout: %s (have: %s)" % (", ".join(missing), ", ".join(sorted(known))))
    return chosen


def run(targets, root=REPO):
    failed = 0
    for t in targets:
        design, pdk, layout, top, _, blackboxes, skip = t
        gds, schematic, out = paths(t, root)
        with tempfile.TemporaryDirectory(prefix="signoff_%s_" % layout) as work:
            r = rc.signoff(gds, top, schematic, work, pdk, design=design, blackboxes=blackboxes, skip=skip,
                           out=out, root=root)
        print("%s %s/%s: %s" % ("PASS" if r["passed"] else "FAIL", layout, pdk, rc.summary(r)), flush=True)
        failed += not r["passed"]
    return failed


def status(target, root=REPO):
    """(receipt or None, problem or None) for one layout: no receipt, failed, or inputs changed since."""
    gds, schematic, out = paths(target, root)
    if not os.path.isfile(out):
        return None, "no receipt"
    r = rc.read(out)
    changed = [name for name, path in (("GDS", gds), ("schematic", schematic))
               if not os.path.isfile(path) or rc.sha256(path) != r["inputs"][name.lower()]["sha256"]]
    if changed:
        return r, "%s changed since" % " and ".join(changed)
    if not r["passed"]:
        return r, "failed"
    return r, None


def table(targets=TARGETS, root=REPO):
    rows = ["| Layout | PDK | KLayout DRC | Magic DRC | KLayout LVS | netgen LVS | Inputs | Signed off |",
            "|---|---|---|---|---|---|---|---|"]
    for t in targets:
        r, problem = status(t, root)
        name = "`%s`" % t[2]
        if r is None:
            rows.append("| %s | %s | — | — | — | — | no receipt | — |" % (name, t[1]))
            continue
        cells = [rc.cell(r["drc"].get(e), "drc") for e in rc.DRC_ENGINES]
        cells += [rc.cell(r["lvs"].get(e), "lvs") for e in rc.LVS_ENGINES]
        inputs = problem if problem and problem.endswith("since") else "unchanged"
        rev = (r["versions"].get("git") or "")[:8]
        when = r["date"][:10] + (" `%s`" % rev if rev else "")
        rows.append("| %s | %s | %s | %s | %s |" % (name, t[1], " | ".join(cells), inputs, when))
    return "\n".join(rows) + "\n"


def splice(text, body):
    """``text`` with the part between the markers replaced by ``body``."""
    try:
        head, rest = text.split(BEGIN, 1)
        _, tail = rest.split(END, 1)
    except ValueError:
        raise SystemExit("designs/README.md has no %s ... %s block" % (BEGIN, END))
    return head + BEGIN + "\n" + body + END + tail


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", nargs="?", choices=["run", "table"], default="table")
    ap.add_argument("layouts", nargs="*", help="design/pdk or layout/pdk (run only)")
    ap.add_argument("--check", action="store_true", help="exit 1 if designs/README.md is out of date")
    ap.add_argument("--strict", action="store_true", help="exit 1 unless every layout has a passing current receipt")
    a = ap.parse_args(argv)
    if a.command == "run":
        failed = run(select(a.layouts))
        a.check = False
    elif a.layouts:
        ap.error("layouts are for run")
    else:
        failed = 0
    with open(README) as f:
        old = f.read()
    new = splice(old, table())
    if a.check:
        if new != old:
            print("designs/README.md: signoff table out of date; run python3 tools/verify/audit.py", file=sys.stderr)
            return 1
    elif new != old:
        with open(README, "w") as f:
            f.write(new)
        print("wrote the signoff table in designs/README.md")
    if a.strict:
        problems = [(t, status(t)[1]) for t in TARGETS]
        problems = [(t, p) for t, p in problems if p]
        for t, p in problems:
            print("%s/%s: %s" % (t[2], t[1], p), file=sys.stderr)
        failed += len(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
