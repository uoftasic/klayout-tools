"""Write the reference designs' xschem schematics and netlists (roadmap §1i).

Each design is a list of devices, every pin tied to a named net by a net
label at the pin, so no wires are drawn: the schematic is for netlisting and
for reading, not for looks. One description gives the sky130A and the
gf180mcuD schematic.

    python3 designs/build.py            # writes designs/<design>/<pdk>/<design>.sch
    python3 designs/build.py --netlist  # ... and <design>.spice through xschem (LVS netlist)

The netlist step needs xschem and the PDK's xschemrc under $PDK_ROOT.
"""

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")

# per PDK: MOS symbols (same pin geometry in both PDKs: D/S at x=20, y=-/+30 (nfet) or +/-30 (pfet),
# G at (-20, 0), B at (20, 0)), the model names, and how W/L are written
PDKS = {
    "sky130A": {
        "n": ("sky130_fd_pr/nfet_01v8.sym", "nfet_01v8"),
        "p": ("sky130_fd_pr/pfet_01v8.sym", "pfet_01v8"),
        "unit": "",            # W=4 L=0.5: the models set .option scale=1e-6
        "lmin": 0.15,
    },
    "gf180mcuD": {
        "n": ("symbols/nfet_03v3.sym", "nfet_03v3"),
        "p": ("symbols/pfet_03v3.sym", "pfet_03v3"),
        "unit": "u",
        "lmin": 0.28,
    },
}
PIN_XY = {"n": {"D": (20, -30), "G": (-20, 0), "S": (20, 30), "B": (20, 0)},
          "p": {"D": (20, 30), "G": (-20, 0), "S": (20, -30), "B": (20, 0)}}

# Designs: ports {name: direction}, devices (name, n|p, {D, G, S, B: net}, W um, L um or "min", nf)
# W is the total width; L "min" is the PDK's minimum.
DESIGNS = {
    "ota5t": {
        "title": "5T OTA: nMOS diff pair, pMOS current-mirror load, nMOS tail",
        "ports": {"VINP": "in", "VINN": "in", "VBIAS": "in", "VOUT": "out", "VDD": "inout", "VSS": "inout"},
        "supply": {"n": "VSS", "p": "VDD"},
        "devices": [
            ("M1", "n", {"D": "N1", "G": "VINP", "S": "TAIL", "B": "VSS"}, 4.0, 0.5, 2),
            ("M2", "n", {"D": "VOUT", "G": "VINN", "S": "TAIL", "B": "VSS"}, 4.0, 0.5, 2),
            ("M3", "p", {"D": "N1", "G": "N1", "S": "VDD", "B": "VDD"}, 2.0, 1.0, 2),
            ("M4", "p", {"D": "VOUT", "G": "N1", "S": "VDD", "B": "VDD"}, 2.0, 1.0, 2),
            ("M5", "n", {"D": "TAIL", "G": "VBIAS", "S": "VSS", "B": "VSS"}, 4.0, 2.0, 2),   # L 1 with 2 um fingers hits a sky130 bin with Dsub < 0
        ],
    },
}

HEADER = "v {xschem version=3.4.4 file_version=1.2\n}\nG {}\nK {}\nV {}\nS {}\nE {}\n"
PIN_SYM = {"in": "ipin.sym", "out": "opin.sym", "inout": "iopin.sym"}


def schematic(design, pdk):
    d, p = DESIGNS[design], PDKS[pdk]
    out = [HEADER, "T {%s (%s)} -120 -260 0 0 0.4 0.4 {}\n" % (d["title"], pdk)]
    n = 0
    for i, (name, kind, nets, w, l, nf) in enumerate(d["devices"]):
        x, y = 200 * i, 0
        sym, model = p[kind]
        L = p["lmin"] if l == "min" else l
        u = p["unit"]
        out.append("C {%s} %d %d 0 0 {name=%s\nL=%g%s\nW=%g%s\nnf=%d\nmult=1\nm=1\nmodel=%s\nspiceprefix=X\n}\n"
                   % (sym, x, y, name, L, u, w, u, nf, model))
        for pin, net in nets.items():
            px, py = PIN_XY[kind][pin]
            n += 1
            out.append("C {lab_pin.sym} %d %d 0 %d {name=l%d sig_type=std_logic lab=%s}\n"
                       % (x + px, y + py, 1 if pin != "G" else 0, n, net))
    for j, (port, direction) in enumerate(d["ports"].items()):
        n += 1
        out.append("C {%s} %d %d 0 0 {name=p%d lab=%s}\n" % (PIN_SYM[direction], -200, 60 * j - 150, n, port))
    return "".join(out)


def write(design, pdk, netlist=False):
    folder = os.path.join(HERE, design, pdk)
    os.makedirs(folder, exist_ok=True)
    sch = os.path.join(folder, design + ".sch")
    with open(sch, "w") as f:
        f.write(schematic(design, pdk))
    if netlist:
        rc = os.path.join(PDK_ROOT, pdk, "libs.tech", "xschem", "xschemrc")
        cmd = ["xschem", "--rcfile", rc, "-q", "-x", "-r", "-n", "-o", folder,
               "--tcl", "set lvs_netlist 1; set top_is_subckt 1", sch]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=folder)
        spice = os.path.join(folder, design + ".spice")
        if not os.path.isfile(spice):
            raise RuntimeError("xschem wrote no netlist: %s" % (p.stdout + p.stderr)[-800:])
    return sch


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--netlist", action="store_true")
    ap.add_argument("--design", action="append")
    ap.add_argument("--pdk", action="append")
    a = ap.parse_args(argv)
    for design in a.design or DESIGNS:
        for pdk in a.pdk or PDKS:
            print(write(design, pdk, a.netlist))
    return 0


if __name__ == "__main__":
    sys.exit(main())
