"""The 5T OTA with matched arrays (sky130A): the input pair and the pMOS mirror are common-centroid CC_ARRAYs.

    python3 designs/ota5t_cc/layout.py [out.gds]     # default: designs/ota5t_cc/sky130A/ota5t_cc.gds

The flow a user follows in KLayout, as a script: import the schematic, make a matched array of every
common-centroid group of the constraint file (``ota5t_cc.constraints.yaml``, as detected; Schematic > Make
matched arrays from constraints), place the arrays and the tail in a column, route every open with the
maze router, label the ports. Each array is routed inside itself (met2 row tracks, met3 trunks over its units,
a guard ring as its body pin); the router joins the trunks. Needs klayout-magic-pcells and Magic.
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
from klayout_tools.schematic import constraints, importer  # noqa: E402
from klayout_tools.schematic.session import Session  # noqa: E402

SOURCE = HERE / "sky130A"
GAP = 3.0           # um between the rows: mirror array, pair array, tail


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
    top = layout.create_cell("ota5t_cc")
    table = pdk_rules.get("sky130A")
    session = Session()
    report = session.import_netlist(layout, top, str(SOURCE / "ota5t_cc.sch"), path=str(output), pdk="sky130A")
    if report["unmapped"]:
        raise RuntimeError(report["unmapped"])
    sidecar = session.link(layout, str(output), top)["sidecar"]
    groups = constraints.load(str(SOURCE / "ota5t_cc.constraints.yaml"))
    made = {}
    for group in groups.match:
        if group.get("style") == "common_centroid":
            name, _ = session.make_array(layout, top, group["devices"], str(output))
            made[group["name"]] = name
    if sorted(made) != ["mirror_n1", "pair_vinp_vinn"]:
        raise RuntimeError("expected the pair and the mirror as arrays, made %s" % made)
    # a column, centred on x = 0: the mirror on top, the pair, the tail
    insts = importer.instances_by_name(top)
    y = 0.0
    for name in (made["mirror_n1"], made["pair_vinp_vinn"], "XM5"):
        inst = insts[name]
        if name == "XM5":
            inst.change_pcell_parameters({"conn_gates": 1, "botc": 0, "topc": 1})
        b = inst.dbbox()
        inst.transform(db.DTrans(round(-b.center().x / 0.005) * 0.005, round((y - b.top) / 0.005) * 0.005))
        y = inst.dbbox().bottom - GAP
    _, failed = route.route_opens(layout, top, sidecar, table)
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
    return made


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path, nargs="?", default=SOURCE / "ota5t_cc.gds")
    print(build(parser.parse_args().output))
