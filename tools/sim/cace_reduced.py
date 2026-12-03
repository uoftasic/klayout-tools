#!/usr/bin/env python3
"""A reduced copy of a CACE datasheet for the rcx view (roadmap SIM-2).

An extracted RC netlist simulates about twenty times slower than the schematic, so the rcx view is run at the
typical process corner and temperature, over the supplies, with at most 5 Monte Carlo iterations:

    python3 tools/sim/cace_reduced.py designs/buck/sky130A/cace/buck.yaml  > out/buck.rcx.yaml

The copy goes to the standard output; put it next to the datasheet so its relative paths hold, run CACE on it
with ``--source rcx`` and delete it. The full grid is the schematic view.
"""

import sys

import yaml

ITERATIONS = 5


def reduced(sheet):
    for param in (sheet.get("parameters") or {}).values():
        cond = param.get("conditions") or {}
        for name, c in list(cond.items()):
            if not isinstance(c, dict):
                continue
            if name == "corner" and "enumerate" in c:
                typical = [v for v in c["enumerate"] if v in ("tt", "typical")]
                c["enumerate"] = typical or c["enumerate"][:1]
            elif name == "corner" and "minimum" in c:
                for k in ("minimum", "maximum"):
                    c.pop(k, None)
            elif name == "temperature":
                for k in ("minimum", "maximum", "step", "stepsize", "enumerate"):
                    c.pop(k, None)
            elif name == "iterations" and "maximum" in c:
                c["maximum"] = min(c["maximum"], ITERATIONS)
    return sheet


def main(argv):
    with open(argv[0]) as f:
        sheet = yaml.safe_load(f)
    yaml.safe_dump(reduced(sheet), sys.stdout, sort_keys=False, allow_unicode=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
