"""Build a sky130A interface example with separate analog and digital supplies."""

import argparse
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
KMP = Path(os.environ.get("KMP_REPO", REPO.parent / "klayout-magic-pcells"))
sys.path[:0] = [str(REPO / "python"), str(KMP / "python")]

import klayout.db as db

import klayout_magic_pcells as kmp
from klayout_tools import pdk as pdk_rules
from klayout_tools import route
from klayout_tools.rtl import blocks as rtl
from klayout_tools.schematic import importer
from klayout_tools.schematic.session import Session

SOURCE = HERE / "sky130A"
SETTINGS = {
    "clock": "clk", "period": 20, "input_delay": 2, "output_delay": 2,
    "extra": {"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]},
}


def build(output):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if kmp.register("sky130A") is None:
        raise RuntimeError("sky130A Magic PCells are unavailable")
    layout = db.Layout()
    layout.dbu = 0.001
    cell = layout.create_cell("mixed_top")
    session = Session()
    table = pdk_rules.get("sky130A")
    report = session.import_netlist(layout, cell, str(SOURCE / "mixed_top.sch"),
                                    path=str(output), pdk="sky130A")
    if report["unmapped"]:
        raise RuntimeError(report["unmapped"])
    sidecar = session.link(layout, str(output), cell)["sidecar"]
    devices = importer.instances_by_name(cell)
    for name, y in (("XMP", 31), ("XMN", 21)):
        devices[name].dcplx_trans = db.DCplxTrans(-16, y)
    box = db.DBox(0, 0, 77, 75)
    rtl.resize(layout, cell, sidecar, "x1", box, table.grid)
    rtl.place_pins(layout, cell, sidecar, table, "x1", rtl.expand_ports("thermometer_in[14:0],clk"),
                   db.DPoint(0, 16.66), 3)
    rtl.place_pins(layout, cell, sidecar, table, "x1", rtl.expand_ports("code[3:0]"),
                   db.DPoint(28.75, 75), 4)
    work, config, signature = rtl.prepare_run(layout, cell, sidecar, table, "x1", output.parent, SETTINGS)
    print(f"LibreLane run: {work}", flush=True)
    if rtl.launch(config).wait() != 0:
        raise RuntimeError(f"LibreLane failed. See {work / 'run.log'}")
    rtl.accept_run(layout, cell, sidecar, table, "x1", work, signature)

    _, failed = route.route_opens(layout, cell, sidecar, table)
    if failed:
        raise RuntimeError(f"Unrouted connections: {failed}")
    terminals = route.net_terminals(layout, cell, sidecar, table)
    supply, = terminals["DVDD"]
    # Extend the first generated strap beyond the macro for a top-level power landing.
    feed = db.DBox(supply.box.left, supply.at.y, supply.box.right, box.top + 8)
    cell.shapes(layout.layer(*table.layer(supply.layer))).insert(feed)
    cell.shapes(layout.layer(*table.label[supply.layer])).insert(db.DText("DVDD", supply.at.x, box.top + 4))
    cell.shapes(layout.layer(*table.pin[supply.layer])).insert(
        db.DBox(feed.left, box.top, feed.right, feed.top)
    )
    router = route.Router(layout, cell, table)
    route.label_ports(router, terminals, [name for name in sidecar["ports"] if name != "DVDD"])
    route.fix_min_area(router)
    result = session.check(layout, cell, str(output))
    if not result.clean:
        raise RuntimeError(result.summary())
    layout.write(str(output))
    session.save(layout, str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
