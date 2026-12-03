"""The buck power stage with its PWM and dead-time controller, sky130A (roadmap RTL-12, milestone M5).

    python3 designs/buck/buck_ctrl.py [out.gds]      # default: designs/buck/sky130A/buck_ctrl.gds (about 15 minutes)

The schematic (``sky130A/buck_ctrl.sch``) has two instances: ``xstage``, the buck stage (``buck.sch``), and
``x1``, the RTL block ``pwm_dt`` (``pwm_dt.v``: a 4-bit PWM counter with one clock of dead time on each edge),
whose ``hs_on`` and ``ls_on`` drive the stage's HSON and LSON. Its digital supply is DVDD; its ground is the
stage's PGND.

1. The stage is drawn by ``layout.py`` (two PWR_FINGER switches and their drivers) as cell ``buck``.
2. ``buck_ctrl`` is imported above it: ``xstage`` is kept as an instance of that cell (a block), ``x1`` becomes an
   RTL room.
3. The room stands left of the stage's drivers, its outputs on its right edge facing the HSON and LSON tracks,
   its inputs on its left edge. LibreLane hardens it and the verified GDS replaces the room's placeholder.
4. The top level is routed by the Route tool's engine, DVDD lands on a met4 extension of the macro's supply
   strap (as in ``rtl_box/mixed_top.py``), and the ports are labelled.

The stage's drivers run from VIN: with VIN at the controller's 1.8 V the logic levels match; a higher VIN needs
level shifters.
"""

import argparse
import importlib.util
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
KMP = Path(os.environ.get("KMP_REPO", REPO.parent / "klayout-magic-pcells"))
sys.path[:0] = [str(REPO / "python"), str(KMP / "python")]

import klayout.db as db  # noqa: E402

import klayout_magic_pcells as kmp  # noqa: E402
from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools import route  # noqa: E402
from klayout_tools.core import sidecar as sidecar_file  # noqa: E402
from klayout_tools.rtl import blocks as rtl  # noqa: E402
from klayout_tools.schematic import importer  # noqa: E402
from klayout_tools.schematic.session import Session  # noqa: E402

SOURCE = HERE / "sky130A"
SETTINGS = {
    "clock": "clk", "period": 20, "input_delay": 2, "output_delay": 2,
    "extra": {"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]},
}
ROOM = db.DBox(-110, -30, -60, 20)          # left of the stage's drivers (they start at x = -39)


def _stage_module():
    spec = importlib.util.spec_from_file_location("buck_layout", HERE / "layout.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(output):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("KMP_PDKS", "sky130A")
    if kmp.register("sky130A") is None:
        raise RuntimeError("sky130A Magic PCells are unavailable")
    table = pdk_rules.get("sky130A")

    # 1. the stage, as cell "buck" with its link, in the output file
    stage = _stage_module().BuckLayout("sky130A").build(str(SOURCE / "buck.spice"))
    stage.ly.write(str(output))
    importer.write_sidecar(stage.sidecar, sidecar_file.path(str(output)))

    # 2. the top above it
    layout = db.Layout()
    layout.read(str(output))
    session = Session()
    session.link(layout, str(output), layout.cell("buck"))
    cell = layout.create_cell("buck_ctrl")
    report = session.import_netlist(layout, cell, str(SOURCE / "buck_ctrl.sch"), path=str(output), pdk="sky130A")
    if report["unmapped"]:
        raise RuntimeError(report["unmapped"])
    if report.get("kept") != {"xstage": "buck"}:
        raise RuntimeError("expected the stage kept as the buck cell: %s" % report)
    sidecar = session.link(layout, str(output), cell)["sidecar"]
    importer.instances_by_name(cell)["xstage"].dcplx_trans = db.DCplxTrans(0, 0)

    # 3. the controller's room and pins, hardened
    rtl.resize(layout, cell, sidecar, "x1", ROOM, table.grid)
    terms = route.net_terminals(layout, cell, sidecar, table)
    hs = next(t for t in terms["HS_ON"] if t.instance == "xstage")
    ls = next(t for t in terms["LS_ON"] if t.instance == "xstage")
    rtl.place_pins(layout, cell, sidecar, table, "x1", ["hs_on", "ls_on"],
                   db.DPoint(ROOM.right, max(hs.at.y, ls.at.y)), 4)
    rtl.place_pins(layout, cell, sidecar, table, "x1", rtl.expand_ports("clk,rst_n,duty[3:0]"),
                   db.DPoint(ROOM.left, ROOM.center().y + 8), 3)
    runs = Path(sidecar_file.work_dir(str(output)))       # <layout>.kt, out of git
    runs.mkdir(parents=True, exist_ok=True)
    work, config, signature = rtl.prepare_run(layout, cell, sidecar, table, "x1", runs, SETTINGS)
    print("LibreLane run: %s" % work, flush=True)
    if rtl.launch(config).wait() != 0:
        raise RuntimeError("LibreLane failed. See %s" % (work / "run.log"))
    rtl.accept_run(layout, cell, sidecar, table, "x1", work, signature)

    # 4. the top level
    layers = [*pdk_rules.ROUTING_LAYERS["sky130A"], "met4"]
    _, failed = route.route_opens(layout, cell, sidecar, table, layers=layers)
    if failed:
        raise RuntimeError("unrouted connections: %s" % failed)
    terms = route.net_terminals(layout, cell, sidecar, table)
    supply = next(t for t in terms["DVDD"] if t.instance == "x1")
    room = rtl.room_instance(layout, cell, sidecar, "x1")[1].dbbox()
    feed = db.DBox(supply.box.left, supply.at.y, supply.box.right, room.top + 8)
    cell.shapes(layout.layer(*table.layer(supply.layer))).insert(feed)
    cell.shapes(layout.layer(*table.label[supply.layer])).insert(db.DText("DVDD", supply.at.x, room.top + 4))
    cell.shapes(layout.layer(*table.pin[supply.layer])).insert(db.DBox(feed.left, room.top, feed.right, feed.top))
    router = route.Router(layout, cell, table, layers=layers)
    route.label_ports(router, terms, [name for name in sidecar["ports"] if name != "DVDD"])
    route.fix_min_area(router)
    result = session.check(layout, cell, str(output))
    if not result.clean:
        raise RuntimeError(result.summary())
    layout.write(str(output))
    session.save(layout, str(output))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("output", type=Path, nargs="?", default=SOURCE / "buck_ctrl.gds")
    print(build(parser.parse_args().output))
