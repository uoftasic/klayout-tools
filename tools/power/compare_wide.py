#!/usr/bin/env python3
"""HW_FET vs PWR_FINGER with long fingers, as a switch drawn between two pads (roadmap S-18).

    KMP_PDKS=sky130A python3 tools/power/compare_wide.py [--pixel 0.05] [--seg 20] [--grid 2] [case ...]

Each case is ``nx[:runner_style[:P]]``: an HW_FET (nfet_01v8, L 0.15, met3/met4 runners) and, at its W, finger FETs
whose fingers run from the S bus to the D bus over ``length`` um (50, 100, 150, 200): as one Magic row fed from its
top end (plain), and cut into rows of ``--seg`` um with the met3/met4 grid of ``--grid`` um stripes (rows + grid).
Ron = r_ch / W + R_S + R_D (``ron_sd``: diffusion, contacts and metal in one solve), gate R_eq and the slowest
Elmore delay from ``gate``, Qg from the model (q_g x W). Prints a Markdown table. HW_FET's Ron is a lower bound
(PWR-1).
"""

import argparse
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path.insert(0, os.path.join(KMP, "python"))

CASES = ["16:planes", "24:planes", "32:planes"]
LENGTHS = (50, 100, 150, 200)


def row(label, W, ron, r_ch, area, g, qg):
    total = r_ch + ron["R_S"] + ron["R_D"]
    return ("| %s | %.0f | %.3f: %.3f / %.3f / %.3f | %.0f | %.2f | %.1f | %.0f | %.2f |"
            % (label, W, total, r_ch, ron["R_S"], ron["R_D"], area, total * area * 1e-3, g["R_eq_ohm"],
               g["elmore_max_ps"], total * 1e3 * qg))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pixel", type=float, default=0.05)
    ap.add_argument("--seg", type=float, default=20.0, help="poly segment (row) length, um")
    ap.add_argument("--grid", type=float, default=2.0, help="grid stripe width, um")
    ap.add_argument("--lengths", default=",".join(str(n) for n in LENGTHS))
    ap.add_argument("--no-plain", action="store_true", help="leave out the one-row finger FETs")
    ap.add_argument("cases", nargs="*", default=CASES)
    a = ap.parse_args(argv)
    import klayout_magic_pcells as kmp
    kmp.register("sky130A")
    from klayout_tools.power import finger
    from klayout_tools.power.analysis import gate, ron, sweep
    from klayout_tools.power.waffle import WaffleParams
    r_ch_um, q = sweep.channel("nfet_01v8", 0.15)
    print("| Device | W (um) | Ron (ohm): ch / R_S / R_D | area (um2) | Ron·A (mΩ·mm²) | gate R_eq (ohm) "
          "| Elmore max (ps) | Ron·Qg (mΩ·nC) |")
    print("|---|---|---|---|---|---|---|---|")
    for case in a.cases:
        bits = case.split(":")
        nx, style = int(bits[0]), bits[1] if len(bits) > 1 else "planes"
        P = float(bits[2]) if len(bits) > 2 else None
        p = WaffleParams(device="nfet_01v8", nx=nx, ny=nx, P=P, runners=("met3", "met4"), runner_style=style)
        pt = sweep.point(p)
        W = pt["W_um"]
        qg = q * W * 1e-6
        print(row("HW_FET %dx%d %s" % (nx, nx, style), W, ron.ron_sd(p, pixel=a.pixel), pt["R_ch"],
                  pt["area_um2"], gate.gate_delay(p, pixel=a.pixel), qg), flush=True)
        for length in (float(x) for x in a.lengths.split(",")):
            rows = max(1, int(round(length / a.seg)))
            kinds = [] if a.no_plain else [("plain", dict(w_finger=length, bus_metals=("met2", "met3")))]
            kinds.append(("%d rows + grid %g" % (rows, a.grid), dict(w_finger=length / rows, rows=rows,
                                                                    grid_w=a.grid)))
            for label, kw in kinds:
                f = finger.build("nfet_01v8", W=W, l=0.15, **kw)
                g = gate.finger_delay("nfet_01v8", W=W, l=0.15, pixel=a.pixel, **kw)
                print(row("finger %g um, %s" % (length, label), f.W, finger.ron_sd(f, pixel=a.pixel), r_ch_um / f.W,
                          f.area_um2, g, qg), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
