"""Magic DRC and netgen LVS of one cell, as one background job (Verify > Sign off, ``workbench.signoff``).

    python3 -m klayout_tools.verify.signoff_run GDS TOP SCHEMATIC WORK PDK [--blackbox NAME ...]

Writes ``WORK/signoff.json``: {"magic_drc": {rule: count}, "netgen": {"matched": bool, "report": path},
"errors": {"magic_drc" | "netgen": message}}. Each check runs even when the other fails.
"""

import argparse
import json
import os
import sys

RESULT = "signoff.json"


def command(gds, top, schematic, work, pdk, blackboxes=()):
    """The argv that runs this module in a fresh Python with klayout-tools on its path."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    boot = "import sys; sys.path.insert(0, %r); from klayout_tools.verify import signoff_run; " \
           "sys.exit(signoff_run.main())" % here
    cmd = ["python3", "-c", boot, gds, top, schematic, work, pdk]
    for name in blackboxes:
        cmd += ["--blackbox", name]
    return cmd


def run(gds, top, schematic, work, pdk, blackboxes=()):
    from klayout_tools.verify import signoff
    os.makedirs(work, exist_ok=True)
    out = {"magic_drc": None, "netgen": None, "errors": {}}
    try:
        drc_work = os.path.join(work, "magic_drc")
        os.makedirs(drc_work, exist_ok=True)
        out["magic_drc"] = signoff.magic_drc(gds, top, drc_work, pdk)
    except Exception as e:     # noqa: BLE001 - reported to the user
        out["errors"]["magic_drc"] = str(e)
    try:
        matched, report = signoff.netgen_compare(gds, top, schematic, os.path.join(work, "netgen"), pdk,
                                                 blackboxes=tuple(blackboxes))
        out["netgen"] = {"matched": matched, "report": report}
    except Exception as e:     # noqa: BLE001
        out["errors"]["netgen"] = str(e)
    with open(os.path.join(work, RESULT), "w") as f:
        json.dump(out, f, indent=1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.verify.signoff_run")
    for name in ("gds", "top", "schematic", "work", "pdk"):
        ap.add_argument(name)
    ap.add_argument("--blackbox", action="append", default=[])
    a = ap.parse_args(argv)
    out = run(a.gds, a.top, a.schematic, a.work, a.pdk, a.blackbox)
    return 0 if not out["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
