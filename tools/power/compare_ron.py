#!/usr/bin/env python3
"""HW_FET vs PWR_FINGER Ron x area with the diffusion in both (roadmap PWR-1).

    KMP_PDKS=sky130A python3 tools/power/compare_ron.py [--pixel 0.05] [case ...]

Each case is ``nx[:runner_style[:P]]``. Ron = r_ch / W + R_S + R_D, where R_S and R_D are ``ron_sd``'s: diffusion
outside the channel, contacts and metal, solved the same way for both devices. The finger FET has 5 um fingers and
2 um met2 + met3 buses at the HW_FET's W. Prints a Markdown table.
"""

import argparse
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path.insert(0, os.path.join(KMP, "python"))

CASES = ["8:diag45", "16:diag45", "16:planes"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pixel", type=float, default=0.05)
    ap.add_argument("cases", nargs="*", default=CASES)
    a = ap.parse_args(argv)
    import klayout_magic_pcells as kmp
    kmp.register("sky130A")
    from klayout_tools.power import finger
    from klayout_tools.power.analysis import ron, sweep
    from klayout_tools.power.waffle import WaffleParams
    print("| HW_FET | W (um) | pixel | HW Ron (ohm): ch / R_S / R_D | HW Ron·A (mΩ·mm²) | finger Ron (ohm): ch / R_S / R_D "
          "| finger Ron·A | ratio |")
    print("|---|---|---|---|---|---|---|---|")
    for case in a.cases:
        bits = case.split(":")
        nx, style = int(bits[0]), bits[1] if len(bits) > 1 else "diag45"
        P = float(bits[2]) if len(bits) > 2 else None
        p = WaffleParams(device="nfet_01v8", nx=nx, ny=nx, P=P, runners=("met3", "met4"), runner_style=style)
        pt = sweep.point(p)                                  # W, area, r_ch / W
        hw = ron.ron_sd(p, pixel=a.pixel)
        f = finger.build("nfet_01v8", W=pt["W_um"], w_finger=5.0, l=0.15, bus_metals=("met2", "met3"))
        fr = finger.ron_sd(f, pixel=a.pixel)
        hw_ron = pt["R_ch"] + hw["R_total"]
        f_ron = pt["R_ch"] + fr["R_total"]
        hw_a = hw_ron * 1e3 * pt["area_um2"] * 1e-6
        f_a = f_ron * 1e3 * f.area_um2 * 1e-6
        print("| nx %d, %s | %.0f | %g | %.3f: %.3f / %.3f / %.3f | %.2f | %.3f: %.3f / %.3f / %.3f | %.2f | %.1f |"
              % (nx, style, pt["W_um"], a.pixel, hw_ron, pt["R_ch"], hw["R_S"], hw["R_D"], hw_a,
                 f_ron, pt["R_ch"], fr["R_S"], fr["R_D"], f_a, hw_a / f_a), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
