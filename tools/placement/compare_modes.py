"""Compare the initial placement modes (PLC-1) on reference designs: import each schematic into a blank cell
with each mode, then route every open with the maze router. Prints, per design and mode: wirelength (signal
nets, half-perimeter of device centres), placement area, routes, failures, wire length, routing time, whether
the connectivity check is clean.

    python3 tools/placement/compare_modes.py [design/pdk/sheet.sch ...]
"""

import argparse
from pathlib import Path
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))

import klayout.db as db  # noqa: E402

DEFAULT = ["ota5t/sky130A/ota5t.sch", "ota5t/gf180mcuD/ota5t.sch", "ldo/sky130A/ldo.sch", "ldo/gf180mcuD/ldo.sch",
           "hier_inv/sky130A/top.sch", "ota_miller/sky130A/ota_miller.sch", "bandgap/sky130A/bandgap.sch"]


def hpwl(top, sidecar):
    from klayout_tools.schematic import importer, placement
    weight = placement.net_weights(sidecar["instances"].values())
    nets = {}
    for name, inst in importer.instances_by_name(top).items():
        for net in placement._nets(sidecar["instances"].get(name)):
            nets.setdefault(net, []).append(inst.dbbox().center())
    return sum(max(p.x for p in ps) - min(p.x for p in ps) + max(p.y for p in ps) - min(p.y for p in ps)
               for net, ps in nets.items() if len(ps) > 1 and weight(net) == 1)


def run(sch, mode, work):
    import klayout_magic_pcells as kmp
    from klayout_tools import pdk, route
    from klayout_tools.schematic.session import Session
    name = sch.parent.name
    kmp.register(name)
    layout = db.Layout()
    layout.dbu = 0.001
    top = layout.create_cell(sch.stem)
    session = Session()
    path = str(Path(work) / f"{sch.stem}_{mode}.gds")
    t0 = time.time()
    session.import_netlist(layout, top, sch, path, pdk=name, placement=mode)
    placed = time.time() - t0
    data = session.link(layout, path, top)["sidecar"]
    wl, area = hpwl(top, data), top.dbbox().area()
    t0 = time.time()
    routes, failures = route.route_opens(layout, top, data, pdk.get(name))
    routed = time.time() - t0
    length = sum(getattr(r, "length", 0) or 0 for r in routes)
    clean = session.check(layout, top, path).clean
    layout.write(path)
    return wl, area, placed, len(routes), len(failures), length, routed, clean


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sheets", nargs="*", default=DEFAULT)
    ap.add_argument("--modes", default="park,schematic,connectivity")
    ap.add_argument("--keep", metavar="DIR", help="write the routed layouts here")
    a = ap.parse_args()
    work = a.keep or tempfile.mkdtemp(prefix="plc_compare_")
    print(f"{'design':<34} {'mode':<13} {'HPWL um':>8} {'area um2':>9} {'place s':>7} {'routes':>6} "
          f"{'failed':>6} {'wire um':>8} {'route s':>7} clean", flush=True)
    for sheet in a.sheets:
        sch = (REPO / "designs" / sheet) if not Path(sheet).is_absolute() else Path(sheet)
        for mode in a.modes.split(","):
            try:
                wl, area, placed, n, failed, length, routed, clean = run(sch, mode, work)
            except Exception as e:     # noqa: BLE001 - reported per row
                print(f"{sheet:<34} {mode:<13} error: {e}", flush=True)
                continue
            print(f"{sheet:<34} {mode:<13} {wl:8.1f} {area:9.0f} {placed:7.1f} {n:6d} {failed:6d} {length:8.1f} "
                  f"{routed:7.1f} {'yes' if clean else 'no'}", flush=True)


if __name__ == "__main__":
    main()
