#!/usr/bin/env python3
"""Give an extracted netlist's top ``.subckt`` the port order of the schematic's (roadmap SIM-2).

    python3 tools/sim/subckt_order.py designs/rtl_box/sky130A/cace_netlist/rcx/mixed_top.spice \
        designs/rtl_box/sky130A/cace_netlist/schematic/mixed_top.spice mixed_top

CACE's testbenches place the design by its symbol, so ports are positional. Magic's extraction of
``mixed_top`` lists AIN last where the schematic lists it first, so the extracted view is simulated with its
input and clock swapped unless the header is reordered. CACE skips extraction while the netlist is newer than the
layout, so run this after its first extraction and then run CACE again. The file is rewritten in place.
"""

import re
import sys


def ports(text, top):
    """The port names of ``.subckt top``, with its ``+`` continuation lines."""
    m = re.search(r"^\.subckt\s+%s\b(.*?)(?=^[^+])" % re.escape(top), text, re.M | re.S | re.I)
    if not m:
        raise ValueError("no .subckt %s" % top)
    return m, m.group(1).replace("+", " ").split()


def reorder(text, top, order):
    """``text`` with the ports of ``.subckt top`` in ``order`` (the same set of names)."""
    m, have = ports(text, top)
    if sorted(have) != sorted(order):
        raise ValueError("the two netlists name different ports: %s" % sorted(set(have) ^ set(order)))
    return text[:m.start()] + ".subckt %s %s\n" % (top, " ".join(order)) + text[m.end():]


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    if len(a) != 3:
        sys.exit(__doc__)
    extracted, schematic, top = a
    with open(schematic) as f:
        _, order = ports(f.read(), top)
    with open(extracted) as f:
        text = f.read()
    with open(extracted, "w") as f:
        f.write(reorder(text, top, order))
    return 0


if __name__ == "__main__":
    sys.exit(main())
