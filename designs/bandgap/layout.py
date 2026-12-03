"""Build the hierarchical sky130A bandgap reference from xschem."""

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
from klayout_tools.gen import guard_ring
from klayout_tools import pdk as pdk_rules
from klayout_tools import route
from klayout_tools.schematic import importer
from klayout_tools.schematic.session import Session

SOURCE = HERE / "sky130A"
PLACEMENT = {
    "ota5t": {
        "XM1": (-5, 0), "XM2": (5, 0), "XM3": (-5, 8),
        "XM4": (5, 8), "XM5": (0, -8),
    },
    "bandgap_core": {
        "XMP1": (-15, 20), "XMP2": (0, 20), "XMPR1": (13, 20), "XMPR2": (22, 20),
        "XRBI1": (-38, 10), "XRBI2": (-36.5, 10), "XMB": (-26, 12),
        "XMSP": (31, 20), "XMSN": (31, 12), "XMS": (31, 4),
        "XQ1": (-18, -23), "XQ2": (0, -23), "XQR": (18, -23),
        # Both series strings use the same unit resistor and have centroid (0, 0).
        "XRA1": (-0.75, 0), "XRA2": (0.75, 0),
        **{f"XRB{i}": (x, 0) for i, x in enumerate((-5.25, -3.75, -2.25, 2.25, 3.75, 5.25), 1)},
    },
    "bandgap": {"xbandgap_core": (0, 0), "xota5t": (58, 4), "XCC": (48, 44)},
}


def surround_resistors(layout, cell, table, instances):
    """Merge each row's implant and give its resistor bodies a common VSS tap."""
    group = db.Box()
    for inst in instances:
        group += inst.bbox()
    for name in ("npc", "urpm"):
        layer = layout.layer(*table.layer(name))
        implant = db.Region(cell.begin_shapes_rec(layer)) & db.Region(group)
        cell.shapes(layer).insert(implant.bbox())
    regions = guard_ring.draw(layout, cell, group.to_dtype(layout.dbu), label="", kind="ptap", met1=True)
    cell.shapes(layout.layer(*table.layer("psdm"))).insert(regions["psdm"].bbox())
    ring = regions["met1"].bbox()
    half_width = round(guard_ring.min_width(guard_ring.PDKS["sky130A"]) / (2 * layout.dbu))
    tap = db.Point(ring.center().x, ring.bottom + half_width)
    cell.shapes(layout.layer(*table.label["met1"])).insert(db.Text("VSS", db.Trans(tap)))


def route_cell(layout, cell, sidecar, table, cap=None):
    layers = [*pdk_rules.ROUTING_LAYERS["sky130A"], "met4"] if cap is not None else None
    obstacles = []
    if cap is not None:
        # Keep via2 below and unrelated met3 alongside the MIM away from its plate.
        met2 = layout.layer(*table.layer("met2"))
        met3 = layout.layer(*table.layer("met3"))
        obstacles.append(cell.shapes(met2).insert(cap.bbox().enlarged(200, 200)))
        plate = cap.trans * db.Region(cap.cell.begin_shapes_rec(met3)).bbox()
        rim = db.Region(plate.enlarged(1800, 1800)) - db.Region(plate.enlarged(300, 300))
        for polygon in rim.each():
            obstacles.append(cell.shapes(met3).insert(polygon))
    try:
        _, failed = route.route_opens(layout, cell, sidecar, table, layers=layers)
    finally:
        for obstacle in obstacles:
            obstacle.delete()
    if failed:
        raise RuntimeError(f"{cell.name}: unrouted connections: {failed}")
    router = route.Router(layout, cell, table, layers=layers)
    route.label_ports(router, route.net_terminals(layout, cell, sidecar, table), sidecar["ports"])
    route.fix_min_area(router)


def build(output):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if kmp.register("sky130A") is None:
        raise RuntimeError("sky130A Magic PCells are unavailable")
    layout = db.Layout()
    layout.dbu = 0.001
    session = Session()
    table = pdk_rules.get("sky130A")
    for name, positions in PLACEMENT.items():
        print(f"Routing {name}", flush=True)
        cell = layout.create_cell(name)
        report = session.import_netlist(layout, cell, str(SOURCE / f"{name}.sch"),
                                        path=str(output), pdk="sky130A")
        if report["unmapped"]:
            raise RuntimeError(report["unmapped"])
        if name == "bandgap" and report["kept"] != {"xbandgap_core": "bandgap_core", "xota5t": "ota5t"}:
            raise RuntimeError(f"Expected both hierarchical cells: {report}")
        instances = importer.instances_by_name(cell)
        for path, inst in instances.items():
            if path.startswith("XM"):
                inst.change_pcell_parameters({"conn_gates": 1, "botc": 0, "topc": 1})
            elif path.startswith("XR"):
                inst.change_pcell_parameters({"guard": 0})
            inst.dcplx_trans = db.DCplxTrans(*positions[path])
        sidecar = session.link(layout, str(output), cell)["sidecar"]
        if name == "bandgap_core":
            matched = [inst for path, inst in instances.items() if path.startswith(("XRA", "XRB"))
                       and not path.startswith("XRBI")]
            bias = [instances["XRBI1"], instances["XRBI2"]]
            for row in (matched, bias):
                surround_resistors(layout, cell, table, row)
        route_cell(layout, cell, sidecar, table, instances.get("XCC"))
        result = session.check(layout, cell, str(output))
        if not result.clean:
            raise RuntimeError(f"{name}: {result.summary()}")
    layout.write(str(output))
    session.save(layout, str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=SOURCE / "bandgap.gds")
    build(parser.parse_args().output)
