"""Write python/sdl/maps/<pdk>.json from klayout-magic-pcells' device manifests.

    python3 tools/sdl/build_maps.py [--kmp ../klayout-magic-pcells]

MOS devices only so far (family "mos" with w/l/nf parameters): the netlist
model is the device name, xschem's W is the total width and Magic's ``w`` the
width per finger, so ``w = W / nf``.
"""

import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIBRARY = {"sky130A": "sky130_magic", "gf180mcuD": "gf180mcu_magic"}
# the length unit of a bare W/L in xschem's netlists: sky130's models set .option scale=1e-6
NETLIST_SCALE = {"sky130A": 1e-6, "gf180mcuD": 1.0}
SKIP = {"sky130_fd_bs_flash__special_sonosfet_star"}


def build(pdk, kmp):
    with open(os.path.join(kmp, "python", "klayout_magic_pcells", "data", "manifest-%s.json" % pdk)) as f:
        man = json.load(f)
    devices = {}
    for e in man["devices"]:
        names = {p if isinstance(p, str) else p.get("name") for p in e.get("params", [])}
        if e.get("family") != "mos" or e["name"] in SKIP or not {"w", "l", "nf"} <= names:
            continue
        devices[e["name"]] = {
            "library": LIBRARY[pdk], "cell": e["name"], "kind": "mos",
            "terminals": ["D", "G", "S", "B"],
            "params": {"w": "W / nf", "l": "L", "nf": "nf"},
            "count": "m",
        }
    return {
        "pdk": pdk,
        "source": "klayout-magic-pcells manifest-%s.json (%s)" % (pdk, man.get("code_digest", "")[:12]),
        "lengths": ["w", "l"],
        "netlist_scale": NETLIST_SCALE[pdk],
        "defaults": {"nf": 1, "m": 1},
        "devices": dict(sorted(devices.items())),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kmp", default=os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO),
                                                                                 "klayout-magic-pcells"))
    a = ap.parse_args(argv)
    out = os.path.join(REPO, "python", "sdl", "maps")
    os.makedirs(out, exist_ok=True)
    for pdk in LIBRARY:
        data = build(pdk, a.kmp)
        with open(os.path.join(out, pdk + ".json"), "w") as f:
            json.dump(data, f, indent=1)
            f.write("\n")
        print(pdk, len(data["devices"]), "devices")
    return 0


if __name__ == "__main__":
    sys.exit(main())
