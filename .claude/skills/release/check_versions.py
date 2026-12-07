#!/usr/bin/env python3
"""Check that every place the package version and the klayout-magic-pcells pin are written agrees.

    python3 .claude/skills/release/check_versions.py                 # report; exit 1 on a mismatch
    python3 .claude/skills/release/check_versions.py --expect 0.14.0 # also require this package version
    python3 .claude/skills/release/check_versions.py --kmp 0.6.5     # also require this dependency pin

The package version: grain.xml <version>, both __version__ strings, the roadmap's "Package version", the
bug form's example. The dependency pin: grain.xml <depends><version>, the roadmap's component table, the README's
manual install line, the plugins workflow's KMP_REF, the bug form's example.
"""

import argparse
import os
import re
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
V = r"(\d+\.\d+\.\d+)"

# (label, file, regex whose group 1 is the version)
PACKAGE = [
    ("grain.xml <version>", "grain.xml", r"<salt-grain>.*?\n <version>" + V),
    ("klayout_tools.__version__", "python/klayout_tools/__init__.py", r'__version__ = "' + V),
    ("klayout_tools.power.__version__", "python/klayout_tools/power/__init__.py", r'__version__ = "' + V),
    ("ROADMAP Package version", "docs/ROADMAP.md", r"Package version " + V),
    ("bug form example", ".github/ISSUE_TEMPLATE/bug.yml", r"klayout-tools " + V),
    ("CHANGELOG newest entry", "CHANGELOG.md", r"\n## " + V + r" \("),
]
KMP = [
    ("grain.xml <depends>", "grain.xml", r"<depends>.*?<version>" + V),
    ("ROADMAP component table", "docs/ROADMAP.md", r"klayout-magic-pcells\]\([^)]*\) " + V),
    ("README manual install", "README.md", r"klayout-magic-pcells checkout v" + V),
    ("plugins.yml KMP_REF", ".github/workflows/plugins.yml", r"KMP_REF: v" + V),
    ("bug form example", ".github/ISSUE_TEMPLATE/bug.yml", r"klayout-magic-pcells " + V),
]


def read(group):
    found = []
    for label, path, rx in group:
        try:
            with open(os.path.join(REPO, path), encoding="utf-8") as f:
                m = re.search(rx, f.read(), re.S)
        except OSError:
            m = None
        found.append((label, path, m.group(1) if m else None))
    return found


def report(title, found, expect):
    values = [v for _, _, v in found if v]
    want = expect or (max(set(values), key=values.count) if values else None)   # else the majority
    ok = True
    print(title + ("" if expect else " (most places: %s)" % want))
    for label, path, v in found:
        bad = v is None or v != want
        ok &= not bad
        print("  %-4s %-32s %-10s %s" % ("BAD" if bad else "ok", label, v or "not found", path))
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", help="the package version every place must hold")
    ap.add_argument("--kmp", help="the klayout-magic-pcells version every place must hold")
    a = ap.parse_args(argv)
    ok = report("klayout-tools version", read(PACKAGE), a.expect)
    ok &= report("klayout-magic-pcells pin", read(KMP), a.kmp)
    print("all agree" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
