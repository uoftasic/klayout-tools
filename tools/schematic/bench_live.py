"""Time what live connectivity does per tick and per check on a linked layout (headless, klayout.db only).

    python tools/schematic/bench_live.py designs/buck/sky130A/buck.gds
    python tools/schematic/bench_live.py designs/buck/sky130A/buck.gds --profile   # cProfile of one check

The layout must have its sidecar (``<layout>.kt.json``) next to it. See docs/design/live-performance.md.
"""

import argparse
import cProfile
import os
import pstats
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "python"))

import klayout.db as db  # noqa: E402
from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.verify import dirty  # noqa: E402
from klayout_tools.schematic import abstract, check as chk, rooms, session as sess  # noqa: E402
from klayout_tools.schematic.terminals import terminals as find_terminals  # noqa: E402


def best_of(fn, n):
    best = None
    for _ in range(n):
        start = time.perf_counter()
        fn()
        took = time.perf_counter() - start
        best = took if best is None else min(best, took)
    return best * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gds")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--profile", action="store_true")
    args = ap.parse_args()

    ly = db.Layout()
    ly.read(args.gds)
    s = sess.Session()
    ln = s.link(ly, args.gds, None)
    if ln is None:
        sys.exit("no sidecar next to %s" % args.gds)
    cell = ly.cell(ln["cell"])
    sc, table = ln["sidecar"], pdk_rules.get(ln["pdk"])
    flat = sum(1 for li in ly.layer_indexes() for _ in cell.begin_shapes_rec(li))
    own = sum(cell.shapes(li).size() for li in ly.layer_indexes())
    print("%s: %d cells, %d flat shapes (%d in the top cell), %d linked instances, bbox %s"
          % (cell.name, ly.cells(), flat, own, len(sc["instances"]), cell.dbbox()))

    abstract.clear()
    start = time.perf_counter()
    abstract.extract(ly, cell, table)
    print("%-32s %8.1f ms" % ("first check: abstracts built", (time.perf_counter() - start) * 1000))
    snap = dirty.snapshot(ly, cell, cell.dbbox())
    steps = [
        ("tick: dirty.fingerprint", lambda: dirty.fingerprint(ly, cell)),
        ("on edit: dirty.snapshot", lambda: dirty.snapshot(ly, cell, cell.dbbox())),
        ("on edit: dirty.changed", lambda: dirty.changed(snap, snap, ly.dbu)),
        ("tick: port_terminals", lambda: chk.port_terminals(ly, cell, set(sc.get("ports", [])), table)),
        ("tick: rooms.outlines", lambda: rooms.outlines(ly, cell, sc)),
        ("check: terminals", lambda: find_terminals(ly, cell, sc, table)),
        ("check: extract, flat", lambda: chk.extract(ly, cell, table)),
        ("check: extract, abstracts (warm)", lambda: abstract.extract(ly, cell, table)),
        ("check: total", lambda: chk.check(ly, cell, sc, table)),
    ]
    for name, fn in steps:
        print("%-32s %8.1f ms" % (name, best_of(fn, args.repeat)))

    if args.profile:
        prof = cProfile.Profile()
        prof.runcall(chk.check, ly, cell, sc, table)
        pstats.Stats(prof).sort_stats("cumulative").print_stats(20)


if __name__ == "__main__":
    main()
