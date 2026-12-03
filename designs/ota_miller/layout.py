"""Build the sky130A Miller OTA from its three xschem schematics."""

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
from klayout_tools.schematic import importer
from klayout_tools.schematic.session import Session

SOURCE = HERE / "sky130A"
PLACEMENT = {
    "miller_input": {"XM1": (-5, 0), "XM2": (5, 0), "XM3": (-5, 8),
                     "XM4": (5, 8), "XM5": (0, -8)},
    "miller_output": {"XM6": (0, 8), "XM7": (0, -8)},
    "ota_miller": {"xinput": (0, 0), "xoutput": (37, 0), "XCC": (18, 41)},
}


def build(output):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if kmp.register("sky130A") is None:
        raise RuntimeError("sky130A Magic PCells are unavailable")
    layout = db.Layout()
    layout.dbu = 0.001
    session = Session()
    table = pdk_rules.get("sky130A")
    layers = [*pdk_rules.ROUTING_LAYERS["sky130A"], "met4"]
    for name, positions in PLACEMENT.items():
        cell = layout.create_cell(name)
        report = session.import_netlist(layout, cell, str(SOURCE / f"{name}.sch"),
                                        path=str(output), pdk="sky130A")
        if report["unmapped"]:
            raise RuntimeError(report["unmapped"])
        if name == "ota_miller" and report["kept"] != {"xinput": "miller_input", "xoutput": "miller_output"}:
            raise RuntimeError(f"Expected both stage cells to be kept: {report}")
        for path, inst in importer.instances_by_name(cell).items():
            if path.startswith("XM"):
                inst.change_pcell_parameters({"conn_gates": 1, "botc": 0, "topc": 1})
            inst.dcplx_trans = db.DCplxTrans(*positions[path])
        sidecar = session.link(layout, str(output), cell)["sidecar"]
        _, failed = route.route_opens(layout, cell, sidecar, table, layers=layers)
        if failed:
            raise RuntimeError(f"{name}: unrouted connections: {failed}")
        router = route.Router(layout, cell, table, layers=layers)
        route.label_ports(router, route.net_terminals(layout, cell, sidecar, table), sidecar["ports"])
        route.fix_min_area(router)
        result = session.check(layout, cell, str(output))
        if not result.clean:
            raise RuntimeError(f"{name}: {result.summary()}")
    layout.write(str(output))
    session.save(layout, str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=SOURCE / "ota_miller.gds")
    build(parser.parse_args().output)
