#!/usr/bin/env python3
"""HW_FET vs PWR_FINGER Ron x Qg with the gate wiring counted (roadmap PWR-13).

    KMP_PDKS=sky130A python3 tools/power/compare_qg.py [case ...]

Each case is ``nx[:runner_style[:P]]`` as in compare_ron.py. Ron is ``point``'s (channel, metal, contacts); Qg is
the model's charge per um x W plus the gate net's kpex capacitance x Vgs (``qg.add_wiring``). The finger FET has
5 um fingers and 2 um met2 + met3 buses at the HW_FET's W. Prints a Markdown table.
"""

import argparse
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "python"))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path.insert(0, os.path.join(KMP, "python"))

CASES = ["4:diag45", "8:diag45", "16:diag45", "16:planes"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="*", default=CASES)
    a = ap.parse_args(argv)
    import klayout_magic_pcells as kmp
    kmp.register("sky130A")
    from klayout_tools.power import finger
    from klayout_tools.power.analysis import sweep
    from klayout_tools.power.waffle import WaffleParams
    print("| HW_FET | W (um) | C_G per um (fF): HW / finger | Qg (pC), model → with wiring: HW / finger "
          "| Ron (Ω): HW / finger | Ron·Qg (mΩ·nC), model → with wiring: HW / finger | HW / finger Ron·Qg |")
    print("|---|---|---|---|---|---|---|")
    for case in a.cases:
        bits = case.split(":")
        nx, style = int(bits[0]), bits[1] if len(bits) > 1 else "diag45"
        P = float(bits[2]) if len(bits) > 2 else None
        p = WaffleParams(device="nfet_01v8", nx=nx, ny=nx, P=P, runners=("met3", "met4"), runner_style=style)
        hw = sweep.point(p, wiring=True)
        f = finger.point("nfet_01v8", W=hw["W_um"], w_finger=5.0, l=0.15, bus_metals=("met2", "met3"), wiring=True)

        def rq_model(r):
            return r["Ron"] * 1e3 * r["Qg_model_nC"]
        print("| nx %d, %s | %.0f | %.2f / %.2f | %.3f → %.3f / %.3f → %.3f | %.3f / %.3f | %.3f → %.3f / %.3f → %.3f "
              "| %.2f → %.2f |"
              % (nx, style, hw["W_um"], hw["C_G_per_um_fF"], f["C_G_per_um_fF"],
                 hw["Qg_model_nC"] * 1e3, hw["Qg_nC"] * 1e3, f["Qg_model_nC"] * 1e3, f["Qg_nC"] * 1e3,
                 hw["Ron"], f["Ron"], rq_model(hw), hw["Ron_Qg_mohm_nC"], rq_model(f), f["Ron_Qg_mohm_nC"],
                 rq_model(hw) / rq_model(f), hw["Ron_Qg_mohm_nC"] / f["Ron_Qg_mohm_nC"]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
