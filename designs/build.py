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
        # passives: symbol, model, attribute text (W, L in um; m), the fixed or minimum width
        "r": ("sky130_fd_pr/res_xhigh_po_0p35.sym", "res_xhigh_po_0p35",
              "L=%(L)g\nmodel=%(model)s\nspiceprefix=X\nmult=%(m)d", 0.35),       # 2 kohm/sq, W fixed by the model
        "c": ("sky130_fd_pr/cap_mim_m3_1.sym", "cap_mim_m3_1",
              "model=%(model)s\nW=%(W)g\nL=%(L)g\nMF=%(m)d\nspiceprefix=X", 2.0),  # 2 fF/um2
        # standard cells (SCH-4): the PDK's xschem symbol of each cell, its supplies set as attributes
        "g": ("sky130_stdcells/%s.sym", "sky130_fd_sc_hd__",
              {"VGND": "n", "VNB": "n", "VPB": "p", "VPWR": "p"}),
    },
    "gf180mcuD": {
        "n": ("symbols/nfet_03v3.sym", "nfet_03v3"),
        "p": ("symbols/pfet_03v3.sym", "pfet_03v3"),
        "unit": "u",
        "lmin": 0.28,
        "r": ("symbols/ppolyf_u_1k.sym", "ppolyf_u_1k",
              "W=%(W)ge-6\nL=%(L)ge-6\nmodel=%(model)s\nspiceprefix=X\nm=%(m)d", 1.0),   # 1 kohm/sq; W, L in m
        "c": ("symbols/cap_mim_2p0fF.sym", "cap_mim_2f0fF",
              "W=%(W)ge-6\nL=%(L)ge-6\nmodel=%(model)s\nspiceprefix=X\nm=%(m)d", 5.0),   # 2 fF/um2
    },
}
PIN_XY = {"n": {"D": (20, -30), "G": (-20, 0), "S": (20, 30), "B": (20, 0)},
          "p": {"D": (20, 30), "G": (-20, 0), "S": (20, -30), "B": (20, 0)},
          # resistors: P (top), M (bottom), body B; capacitors: P (top pin), M (bottom pin)
          "r": {"P": (0, -30), "M": (0, 30), "B": (-20, 0)},
          "c": {"P": (0, -30), "M": (0, 30)}}

# Designs: ports {name: direction}, devices (name, n|p, {D, G, S, B: net}, W um, L um or "min", nf[, m])
# Standard cells: (name, g, {signal pin: net}, cell, None, None): the cell of the PDK's library (sky130A's
# sky130_fd_sc_hd, ``inv_2``), its supplies the design's ``supply`` nets.
# W is the total width of one device (nf fingers), m parallel devices; L "min" is the PDK's minimum.
# Passives: (name, r|c, {P, M[, B]: net}, W um or "min", L um, 1[, m]): r is the PDK's high-resistance
# poly resistor (sky130 xhigh_po, W fixed at 0.35; gf180 ppolyf_u_1k), c its MIM capacitor.
# sky130's ngspice models bin on the total W of an instance, up to 100 um: larger devices need m.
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
    # The 5T OTA laid out with matched arrays (roadmap MAT): the input pair and the mirror each one common-centroid
    # CC_ARRAY. The mirror is W 4 (not 2) so its unit fingers fit the array's routing tracks; arrays are routed on
    # sky130A only.
    "ota5t_cc": {
        "title": "5T OTA with common-centroid input pair and mirror",
        "pdks": ["sky130A"],
        "ports": {"VINP": "in", "VINN": "in", "VBIAS": "in", "VOUT": "out", "VDD": "inout", "VSS": "inout"},
        "supply": {"n": "VSS", "p": "VDD"},
        "devices": [
            ("M1", "n", {"D": "N1", "G": "VINP", "S": "TAIL", "B": "VSS"}, 4.0, 0.5, 2),
            ("M2", "n", {"D": "VOUT", "G": "VINN", "S": "TAIL", "B": "VSS"}, 4.0, 0.5, 2),
            ("M3", "p", {"D": "N1", "G": "N1", "S": "VDD", "B": "VDD"}, 4.0, 1.0, 2),
            ("M4", "p", {"D": "VOUT", "G": "N1", "S": "VDD", "B": "VDD"}, 4.0, 1.0, 2),
            ("M5", "n", {"D": "TAIL", "G": "VBIAS", "S": "VSS", "B": "VSS"}, 4.0, 2.0, 2),
        ],
    },
    # The 5T OTA as error amplifier driving a large pMOS pass device, feedback through a poly divider of three
    # equal units (one on top, two below): VOUT = 1.5 x VREF.
    "ldo": {
        "title": "LDO: 5T OTA error amplifier, pMOS pass device, poly divider (VOUT = 1.5 VREF)",
        "ports": {"VREF": "in", "VBIAS": "in", "VOUT": "out", "VIN": "inout", "VSS": "inout"},
        "devices": [
            ("M1", "n", {"D": "N1", "G": "FB", "S": "TAIL", "B": "VSS"}, 4.0, 0.5, 2),
            ("M2", "n", {"D": "PG", "G": "VREF", "S": "TAIL", "B": "VSS"}, 4.0, 0.5, 2),
            ("M3", "p", {"D": "N1", "G": "N1", "S": "VIN", "B": "VIN"}, 8.0, 0.5, 2),    # low |Vgs|: headroom at VIN 1.6 (sky130)
            ("M4", "p", {"D": "PG", "G": "N1", "S": "VIN", "B": "VIN"}, 8.0, 0.5, 2),
            ("M5", "n", {"D": "TAIL", "G": "VBIAS", "S": "VSS", "B": "VSS"}, 4.0, 2.0, 2),
            ("MP", "p", {"D": "VOUT", "G": "PG", "S": "VIN", "B": "VIN"}, 50.0, "min", 10, 8),     # 400 um
            ("RT", "r", {"P": "VOUT", "M": "FB", "B": "VSS"}, "min", 20.0, 1),
            ("RB1", "r", {"P": "FB", "M": "RM", "B": "VSS"}, "min", 20.0, 1),
            ("RB2", "r", {"P": "RM", "M": "VSS", "B": "VSS"}, "min", 20.0, 1),
        ],
        # gf180mcuD: the mirror at L 1 um; at 0.5 um the drain and gate stubs of the diode device are 0.47 um apart
        # on the way to the same track (metal2.2a, 0.28 um)
        "L": {"gf180mcuD": {"M3": 1.0, "M4": 1.0}},
    },
    # 6-bit binary-weighted capacitor DAC (roadmap REF-3): one 5 x 5 um MIM unit for bit 0 up to 32 for bit 5, top
    # plates common (TOP, to a comparator), each bit's bottom plates on its own pin (to its switch). No termination
    # unit: full scale is 63/63 of the reference. The layout is one CC_ARRAY with a common top plate.
    "cdac6": {
        "title": "6-bit binary-weighted capacitor DAC: common top plate, one bottom-plate pin per bit",
        "pdks": ["sky130A"],
        "ports": {"B0": "in", "B1": "in", "B2": "in", "B3": "in", "B4": "in", "B5": "in", "TOP": "out"},
        "devices": [("C%d" % k, "c", {"P": "TOP", "M": "B%d" % k}, 5.0, 5.0, 1, 2 ** k) for k in range(6)],
    },
    # Synchronous buck power stage: pMOS high side, nMOS low side, each with a tapered inverter driver
    # (3 stages for the high side so HSON=1 turns it on, 2 for the low side). Dead time comes from the
    # two inputs; the LC filter and load are in the testbench.
    # Two-phase non-overlapping clock generator (SCH-4): standard cells make the phases, two cross-coupled NOR2s
    # each fed back through a delay gate; transistor inverters sized to drive the outputs' load. PH1 is high
    # while CLK is low, PH2 while it is high, never both. sky130A only: gf180mcuD's xschem has no symbols for
    # its standard cells.
    "twophase": {
        "title": "Two-phase non-overlapping clock: standard-cell NOR latch and delays, transistor output drivers",
        "pdks": ["sky130A"],
        "ports": {"CLK": "in", "PH1": "out", "PH2": "out", "VDD": "inout", "VSS": "inout"},
        "supply": {"n": "VSS", "p": "VDD"},
        "devices": [
            ("x1", "g", {"A": "CLK", "Y": "CLKB"}, "inv_1", None, None),
            ("x2", "g", {"A": "CLK", "B": "D2", "Y": "A1"}, "nor2_1", None, None),
            ("x3", "g", {"A": "A1", "Y": "A2"}, "inv_2", None, None),
            ("x4", "g", {"A": "A1", "X": "D1"}, "dlygate4sd3_1", None, None),
            ("x5", "g", {"A": "CLKB", "B": "D1", "Y": "B1"}, "nor2_1", None, None),
            ("x6", "g", {"A": "B1", "Y": "B2"}, "inv_2", None, None),
            ("x7", "g", {"A": "B1", "X": "D2"}, "dlygate4sd3_1", None, None),
            ("M1", "p", {"D": "PH1", "G": "A2", "S": "VDD", "B": "VDD"}, 8.0, "min", 4),
            ("M2", "n", {"D": "PH1", "G": "A2", "S": "VSS", "B": "VSS"}, 4.0, "min", 2),
            ("M3", "p", {"D": "PH2", "G": "B2", "S": "VDD", "B": "VDD"}, 8.0, "min", 4),
            ("M4", "n", {"D": "PH2", "G": "B2", "S": "VSS", "B": "VSS"}, 4.0, "min", 2),
        ],
    },
    "buck": {
        "title": "Buck power stage: pMOS high side, nMOS low side, tapered gate drivers",
        "ports": {"HSON": "in", "LSON": "in", "SW": "out", "VIN": "inout", "PGND": "inout"},
        "devices": [
            ("MHN1", "n", {"D": "H1", "G": "HSON", "S": "PGND", "B": "PGND"}, 1.0, "min", 1),
            ("MHP1", "p", {"D": "H1", "G": "HSON", "S": "VIN", "B": "VIN"}, 2.0, "min", 1),
            ("MHN2", "n", {"D": "H2", "G": "H1", "S": "PGND", "B": "PGND"}, 6.0, "min", 2),
            ("MHP2", "p", {"D": "H2", "G": "H1", "S": "VIN", "B": "VIN"}, 12.0, "min", 4),
            ("MHN3", "n", {"D": "PGH", "G": "H2", "S": "PGND", "B": "PGND"}, 36.0, "min", 6),    # 4.5 um fingers: sky130 bin with Pclm < 0
            ("MHP3", "p", {"D": "PGH", "G": "H2", "S": "VIN", "B": "VIN"}, 72.0, "min", 12),
            ("MLN1", "n", {"D": "L1", "G": "LSON", "S": "PGND", "B": "PGND"}, 2.0, "min", 1),
            ("MLP1", "p", {"D": "L1", "G": "LSON", "S": "VIN", "B": "VIN"}, 4.0, "min", 1),
            ("MLN2", "n", {"D": "NGL", "G": "L1", "S": "PGND", "B": "PGND"}, 20.0, "min", 4),
            ("MLP2", "p", {"D": "NGL", "G": "L1", "S": "VIN", "B": "VIN"}, 40.0, "min", 8),
            ("MPH", "p", {"D": "SW", "G": "PGH", "S": "VIN", "B": "VIN"}, 100.0, "min", 20, 20),  # 2000 um
            ("MNL", "n", {"D": "SW", "G": "NGL", "S": "PGND", "B": "PGND"}, 100.0, "min", 20, 10),  # 1000 um
        ],
        # gf180mcuD: the drivers at L 0.5; Magic's cell at the 0.28 minimum has metal1 corners 0.21 um apart
        # (M1.2a). The two switches (PWR_FINGER) stay at the minimum.
        "L": {"gf180mcuD": {n: 0.5 for n in ("MHN1", "MHP1", "MHN2", "MHP2", "MHN3", "MHP3", "MLN1", "MLP1",
                                             "MLN2", "MLP2")}},
    },
}

def _sym_pins(sym):
    """{pin: (x, y)} of an xschem symbol of the PDK's library: the centres of its pin boxes (B 5 lines)."""
    import re
    with open(os.path.join(PDK_ROOT, "sky130A", "libs.tech", "xschem", sym)) as f:
        text = f.read()
    return {m.group(5): ((float(m.group(1)) + float(m.group(3))) / 2, (float(m.group(2)) + float(m.group(4))) / 2)
            for m in re.finditer(r"^B 5 (\S+) (\S+) (\S+) (\S+) \{name=(\w+)", text, re.M)}


HEADER = "v {xschem version=3.4.4 file_version=1.2\n}\nG {}\nK {}\nV {}\nS {}\nE {}\n"
PIN_SYM = {"in": "ipin.sym", "out": "opin.sym", "inout": "iopin.sym"}


def schematic(design, pdk):
    d, p = DESIGNS[design], PDKS[pdk]
    out = [HEADER, "T {%s (%s)} -120 -260 0 0 0.4 0.4 {}\n" % (d["title"], pdk)]
    n = 0
    for i, dev in enumerate(d["devices"]):
        name, kind, nets, w, l, nf = dev[:6]
        l = d.get("L", {}).get(pdk, {}).get(name, l)           # a PDK's own gate length for a device
        m = dev[6] if len(dev) > 6 else 1
        x, y = 200 * i, 0
        if kind == "g":
            sym, prefix, supplies = p["g"]
            sym = sym % w
            attrs = "".join("%s=%s\n" % (pin, d["supply"][side]) for pin, side in supplies.items())
            out.append("C {%s} %d %d 0 0 {name=%s\n%sprefix=%s\n}\n" % (sym, x, y, name, attrs, prefix))
            for pin, net in nets.items():
                px, py = _sym_pins(sym)[pin]
                n += 1
                out.append("C {lab_pin.sym} %g %g 0 %d {name=l%d sig_type=std_logic lab=%s}\n"
                           % (x + px, y + py, 1 if px > 0 else 0, n, net))
            continue
        if kind in ("r", "c"):
            sym, model, attrs, wmin = p[kind]
            W = wmin if w == "min" else w
            out.append("C {%s} %d %d 0 0 {name=%s\n%s\n}\n"
                       % (sym, x, y, name, attrs % {"W": W, "L": l, "m": m, "model": model}))
        else:
            sym, model = p[kind]
            L = p["lmin"] if l == "min" else l
            u = p["unit"]
            out.append("C {%s} %d %d 0 0 {name=%s\nL=%g%s\nW=%g%s\nnf=%d\nmult=%d\nm=%d\nmodel=%s\nspiceprefix=X\n}\n"
                       % (sym, x, y, name, L, u, w, u, nf, m, m, model))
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


def pdks(design):
    """The PDKs a design is drawn for (every one unless it names them)."""
    return DESIGNS[design].get("pdks", list(PDKS))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--netlist", action="store_true")
    ap.add_argument("--design", action="append")
    ap.add_argument("--pdk", action="append")
    a = ap.parse_args(argv)
    for design in a.design or DESIGNS:
        for pdk in a.pdk or pdks(design):
            print(write(design, pdk, a.netlist))
    return 0


if __name__ == "__main__":
    sys.exit(main())
