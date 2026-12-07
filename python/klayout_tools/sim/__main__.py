"""python3 -m klayout_tools.sim TESTBENCH [--config FILE] [--view VIEW | --compare V1,V2,...] [--extract] [--deck-only]

Simulates a SPICE testbench with each cell in the view a config gives it (``sim.config``): ``--view`` sets the
default view, ``--compare`` runs the testbench once per view and prints the measurements side by side,
``--deck-only`` writes the assembled deck, prints its path and runs nothing (xschem-tools runs it itself).
"""

import argparse
import sys

from klayout_tools.sim import config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.sim", description=__doc__.split("\n\n")[1])
    ap.add_argument("testbench")
    ap.add_argument("--config", help="config JSON (cells, instances, layouts, substrate, views)")
    ap.add_argument("--view", choices=config.VIEWS, help="the default view")
    ap.add_argument("--compare", help="views to compare, comma separated (e.g. schematic,rc,c)")
    ap.add_argument("--extract", action="store_true", help="extract missing or stale views with kpex")
    ap.add_argument("--work", help="folder for the decks (default: <testbench>.kt next to it)")
    ap.add_argument("--deck-only", action="store_true", help="write the assembled deck, print its path, don't run it")
    a = ap.parse_args(argv)
    try:
        cfg = config.Config.load(a.config) if a.config else config.Config()
        if a.view:
            cfg.default = a.view
        if a.deck_only:
            if a.compare:
                raise config.ConfigError("--deck-only writes one deck: leave out --compare")
            deck, notes = config.assemble(a.testbench, cfg, a.work, extract=a.extract)
            print(deck)
        elif a.compare:
            results, notes = config.compare(a.testbench, a.compare.split(","), cfg, a.work, a.extract)
            print(config.table(results))
        else:
            deck, notes = config.assemble(a.testbench, cfg, a.work, extract=a.extract)
            results = config.simulate(deck)
            print(deck)
            for k, v in sorted(results.items()):
                print("%-16s %.6g" % (k, v))
    except (config.ConfigError, RuntimeError, OSError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    for n in notes:
        print("note: " + n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
