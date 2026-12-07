#!/usr/bin/env python3
"""Re-sum the Effort table in docs/ROADMAP.md from the workstream item rows.

    python3 .claude/skills/ship-item/effort_sum.py          # print the table the rows give, and the differences
    python3 .claude/skills/ship-item/effort_sum.py --check  # exit 1 if the table in the roadmap differs

Rows are read from the `### XYZ:` tables between `## Workstreams` and `## Investigations` (backlog and
investigations are not counted). Effort is `—`, a number, or a range `a–b`. A workstream's "Must items" are its
items with priority Must whose status is not Done; the Total row sums the Must items' effort.
"""

import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
ROADMAP = os.path.join(REPO, "docs", "ROADMAP.md")
DASH = "–"   # en dash, as the roadmap writes ranges


def parse_effort(text):
    text = text.strip()
    if text in ("—", "-", ""):
        return (0.0, 0.0)
    parts = re.split(r"\s*[–-]\s*", text)
    lo = float(parts[0])
    hi = float(parts[-1])
    return (lo, hi)


def fmt_num(x):
    s = ("%.2f" % x).rstrip("0").rstrip(".")
    return s


def fmt_range(lo, hi):
    if abs(lo - hi) < 1e-9:
        return fmt_num(lo)
    return fmt_num(lo) + DASH + fmt_num(hi)


def read_rows(lines):
    """{workstream: [(id, status, priority, (lo, hi))]} in roadmap order."""
    out = {}
    in_ws = False
    ws = None
    for line in lines:
        if line.startswith("## "):
            in_ws = line.strip() == "## Workstreams"
            ws = None
            continue
        if not in_ws:
            continue
        m = re.match(r"### ([A-Z]+):", line)
        if m:
            ws = m.group(1)
            out.setdefault(ws, [])
            continue
        if ws and re.match(r"\|\s*%s-\d+" % ws, line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            # count from the right: Item may hold a '|' in prose
            status, priority, effort = cells[-5], cells[-4], cells[-3]
            out[ws].append((cells[0], status, priority, parse_effort(effort)))
    return out


def computed_table(rows):
    table = {}
    must_lo = must_hi = tot_lo = tot_hi = 0.0
    for ws, items in rows.items():
        lo = sum(e[0] for _, s, _, e in items if s != "Done")
        hi = sum(e[1] for _, s, _, e in items if s != "Done")
        must = [(i, e) for i, s, p, e in items if p == "Must" and s != "Done"]
        table[ws] = (fmt_range(lo, hi), ", ".join(i for i, _ in must) or "—")
        tot_lo += lo
        tot_hi += hi
        must_lo += sum(e[0] for _, e in must)
        must_hi += sum(e[1] for _, e in must)
    total = ("about " + fmt_range(tot_lo, tot_hi), fmt_range(must_lo, must_hi))
    return table, total


def roadmap_table(lines):
    table, total = {}, None
    in_eff = False
    for line in lines:
        if line.startswith("## "):
            in_eff = line.strip() == "## Effort"
            continue
        if not in_eff or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or cells[0] in ("Workstream",) or set(cells[0]) <= set("-"):
            continue
        if cells[0] == "**Total**":
            total = (cells[1].strip("*"), cells[2].strip("*"))
        else:
            table[cells[0]] = (cells[1], cells[2])
    return table, total


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    with open(ROADMAP, encoding="utf-8") as f:
        lines = f.read().splitlines()
    want, want_total = computed_table(read_rows(lines))
    have, have_total = roadmap_table(lines)

    print("| Workstream | Remaining (weeks) | Must items |")
    print("|---|---|---|")
    for ws, (rem, must) in want.items():
        print("| %s | %s | %s |" % (ws, rem, must))
    print("| **Total** | **%s** | **%s** |" % want_total)

    diffs = []
    for ws in sorted(set(want) | set(have)):
        if want.get(ws) != have.get(ws):
            diffs.append("%s: roadmap %s, rows give %s" % (ws, have.get(ws), want.get(ws)))
    if want_total != have_total:
        diffs.append("Total: roadmap %s, rows give %s" % (have_total, want_total))
    print()
    if diffs:
        print("Differs from docs/ROADMAP.md:")
        for d in diffs:
            print("  " + d)
    else:
        print("The Effort table matches the rows.")
    return 1 if (diffs and "--check" in argv) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
