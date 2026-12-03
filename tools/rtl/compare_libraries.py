"""Compare synthesis area and fixed floorplan utilization across one PDK's libraries."""

import argparse
from pathlib import Path
import sys

import klayout.db as db

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))

from klayout_tools.rtl import blocks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdk", choices=blocks.LIBRARY_CANDIDATES)
    parser.add_argument("source", type=Path)
    parser.add_argument("module")
    parser.add_argument("directory", type=Path, help="parent directory for the LibreLane runs")
    parser.add_argument("--library", action="append", help="limit to this library, repeat to select more")
    parser.add_argument("--size", type=float, nargs=2, metavar=("WIDTH", "HEIGHT"), default=(77, 75))
    parser.add_argument("--clock", default="clk")
    parser.add_argument("--period", type=float, default=20)
    parser.add_argument("--input-delay", type=float, default=2)
    parser.add_argument("--output-delay", type=float, default=2)
    args = parser.parse_args()
    width, height = args.size
    if not (0 < width < float("inf") and 0 < height < float("inf")):
        parser.error("the width and height must be finite and positive")
    candidates = blocks.libraries(args.pdk)
    names = dict.fromkeys(args.library or candidates)
    for name in names:
        if name not in candidates:
            parser.error(f"unknown {args.pdk} library {name!r}")
    source = args.source.resolve()
    settings = dict(clock=args.clock, period=args.period, input_delay=args.input_delay, output_delay=args.output_delay)
    try:
        directions = blocks.verilog_ports(source, args.module)
        spec = {"model": args.module, "rtl": {"source": str(source), "directions": directions}}
        blocks.timing_sdc(spec, settings)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    box = db.DBox(0, 0, width, height)
    print(f"{args.pdk} · {width:g} × {height:g} µm", flush=True)
    complete, failed = 0, 0
    for name in names:
        if candidates[name]:
            print(f"{name}  Missing required views: {candidates[name]}", flush=True)
            failed += bool(args.library)
            continue
        directory = args.directory.resolve() / name
        try:
            work, config = blocks.prepare_estimate(box, spec, directory, settings, pdk=args.pdk)
            print(f"{name}  {work / 'run.log'}", flush=True)
            task = blocks.launch(config, name, "OpenROAD.Floorplan", pdk=args.pdk)
            try:
                if task.wait():
                    raise ValueError("LibreLane failed. See the run log.")
            except KeyboardInterrupt:
                blocks.cancel(task, force=True)
                task.wait()
                return 130
            result = blocks.read_estimate(work)
        except (OSError, ValueError, KeyError, StopIteration) as error:
            print(f"{name}  {error or 'LibreLane produced incomplete results. See the run log.'}", flush=True)
            failed += 1
            continue
        area, core = result["area"], result["core_area"]
        utilization = f"{area / core:.1%}" if core > 0 else "—"
        print(f"  Cell area {area:.2f} µm²  Core area {core:.2f} µm²  Utilization {utilization}  "
              f"Site {result['config']['PLACE_SITE']}  Corner {result['config']['DEFAULT_CORNER']}", flush=True)
        complete += 1
    return int(bool(failed) or not complete)


if __name__ == "__main__":
    sys.exit(main())
