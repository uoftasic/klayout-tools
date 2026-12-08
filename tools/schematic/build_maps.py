"""Write python/klayout_tools/schematic/maps/<pdk>.json from klayout-magic-pcells' device manifests.

    python3 tools/schematic/build_maps.py [--kmp ../klayout-magic-pcells]

MOS devices (family "mos" with w/l/nf parameters): the netlist model is the
device name, xschem's W is the total width and Magic's ``w`` the width per
finger, so ``w = W / nf``.

Passives (PASSIVES below): the precision poly resistors and the MIM
capacitors. xschem writes resistors as ``X.. M P B model`` (bottom pin, top
pin, body): sky130 with ``L`` only (the width is in the model name),
gf180mcuD with ``r_width``/``r_length`` in metres. Capacitors are ``X.. top
bottom model``: sky130 ``W``/``L``, gf180mcuD ``c_width``/``c_length`` with the
model ``cap_mim_2f0fF`` for Magic's ``cap_mim_2p0fF``.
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

RES_SKY = ["sky130_fd_pr__res_%s_po_%s" % (k, w) for k in ("high", "xhigh")
           for w in ("0p35", "0p69", "1p41", "2p85", "5p73")]
PASSIVES = {
    "sky130A": dict(
        {m: {"cell": m, "kind": "res", "terminals": ["M", "P", "B"], "params": {"l": "L"}, "count": "m"}
         for m in RES_SKY},
        **{m: {"cell": m, "kind": "cap", "terminals": ["P", "M"], "params": {"w": "W", "l": "L"}, "count": "m"}
           for m in ("sky130_fd_pr__cap_mim_m3_1", "sky130_fd_pr__cap_mim_m3_2")}),
    "gf180mcuD": dict(
        {m: {"cell": m, "kind": "res", "terminals": ["M", "P", "B"], "params": {"w": "r_width", "l": "r_length"},
             "count": "m"}
         for m in ("ppolyf_u_1k", "ppolyf_u_1k_6p0", "ppolyf_u", "ppolyf_s", "npolyf_u", "npolyf_s")},
        cap_mim_2f0fF={"cell": "cap_mim_2p0fF", "kind": "cap", "terminals": ["P", "M"],
                       "params": {"w": "c_width", "l": "c_length"}, "count": "m"}),
}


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
    cells = {e["name"] for e in man["devices"]}
    for model, e in PASSIVES[pdk].items():
        if e["cell"] not in cells:
            raise KeyError("%s: no Magic cell %s" % (pdk, e["cell"]))
        devices[model] = dict({"library": LIBRARY[pdk]}, **e)
    return {
        "pdk": pdk,
        "source": "klayout-magic-pcells manifest-%s.json (%s)" % (pdk, man.get("code_digest", "")[:12]),
        "lengths": ["w", "l", "r_width", "r_length", "c_width", "c_length"],
        "netlist_scale": NETLIST_SCALE[pdk],
        "defaults": {"nf": 1, "m": 1},
        "devices": dict(sorted(devices.items())),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kmp", default=os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO),
                                                                                 "klayout-magic-pcells"))
    a = ap.parse_args(argv)
    out = os.path.join(REPO, "python", "klayout_tools", "schematic", "maps")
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
