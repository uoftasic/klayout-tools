"""The two-phase non-overlapping clock (sky130A): standard cells in a row, transistor drivers below (SCH-4).

    python3 designs/twophase/layout.py [out.gds]     # default: designs/twophase/sky130A/twophase.gds

The flow a user follows in KLayout, as a script: import the schematic (the standard cells come in as cells of
sky130_fd_sc_hd, the transistors as Magic PCells), Rooms > Place standard cells in rows (one row, with its
taps), the drivers in a row under it, route every open with the maze router, label the ports, check. Needs
klayout-magic-pcells and Magic.
"""

import argparse
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
KMP = Path(os.environ.get("KMP_REPO", REPO.parent / "klayout-magic-pcells"))
sys.path[:0] = [str(REPO / "python"), str(KMP / "python")]

import klayout.db as db  # noqa: E402

import klayout_magic_pcells as kmp  # noqa: E402
from klayout_tools import libraries, route  # noqa: E402
from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import importer, stdcells  # noqa: E402
from klayout_tools.schematic.session import Session  # noqa: E402

SOURCE = HERE / "sky130A"
GAP = 3.0                       # um between the cell row and the drivers, and between drivers
DRIVERS = ("XM1", "XM2", "XM3", "XM4")
STRAPS = {"conn_gates": 1, "botc": 0, "topc": 1}
# the row's order: the latch's ring (x2 > x4 > x5 > x7 > x2) together, each phase's last gate (x3, x6) towards
# its own end, over its driver pair
ORDER = ("x1", "x3", "x2", "x4", "x5", "x7", "x6")
# the latch's feedback first: D2 runs back over the row (routed after the short nets it finds no path)
PRIORITY = [["D2", "D1"]]


def build(output):
    output = output.resolve()
    if kmp.register("sky130A") is None:
        raise RuntimeError("sky130A Magic PCells are unavailable")
    libraries.register()
    for old in (output, Path(str(output) + ".kt.json")):
        if old.exists():
            old.unlink()
    layout = db.Layout()
    layout.dbu = 0.001
    top = layout.create_cell("twophase")
    table = pdk_rules.get("sky130A")
    session = Session()
    report = session.import_netlist(layout, top, str(SOURCE / "twophase.sch"), path=str(output), pdk="sky130A")
    if report["unmapped"]:
        raise RuntimeError(report["unmapped"])
    sidecar = session.link(layout, str(output), top)["sidecar"]
    insts = importer.instances_by_name(top)
    cells = [insts[n] for n in ORDER]
    for i, inst in enumerate(cells):            # ORDER, left to right, before Place in row
        inst.transform(db.DTrans(10.0 * i - inst.dbbox().left, -inst.dbbox().bottom))
    row = stdcells.place_in_row(layout, top, cells, "sky130A", rows=1, origin=(0.0, 0.0))["box"]
    for name in DRIVERS:
        insts[name].change_pcell_parameters(STRAPS)
    insts = importer.instances_by_name(top)     # the PCell changes replaced the instances
    x = row.left
    for name in DRIVERS:
        inst = insts[name]
        b = inst.dbbox()
        inst.transform(db.DTrans(round((x - b.left) / 0.005) * 0.005, round((row.bottom - GAP - b.top) / 0.005) * 0.005))
        x = inst.dbbox().right + GAP
    _, failed = route.route_opens(layout, top, sidecar, table, priority=PRIORITY)
    if failed:
        raise RuntimeError("unrouted connections: %s" % failed)
    router = route.Router(layout, top, table)
    route.label_ports(router, route.net_terminals(layout, top, sidecar, table), sidecar["ports"])
    route.fix_min_area(router)
    result = session.check(layout, top, str(output))
    if not result.clean:
        raise RuntimeError(result.summary())
    layout.write(str(output))
    session.save(layout, str(output))
    return result.summary()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path, nargs="?", default=SOURCE / "twophase.gds")
    print(build(parser.parse_args().output))
