"""sky130A: layers, design rules and devices for this package's generators, in um.

Every value was checked on 2026-11-24/25 against the PDK as installed
(open_pdks 1689ac3): ``kl`` against libs.tech/klayout/drc/sky130A_mr.drc,
``mg``/``cif`` against libs.tech/magic/sky130A.tech, ``tcl`` against Magic's
device generator sky130A.tcl. Rules with a probe kind are re-checked by
tests/pdk (the deck must pass at the value and fail one grid step under).

This merges the tables that klayout_power_pcells, klayout_gen,
klayout_centroid and live_verify carried before version 0.9.
"""

from ._rule import R

NAME = "sky130A"
GRID = 0.005

LAYERS = {
    "nwell": (64, 20), "dnwell": (64, 18), "diff": (65, 20), "tap": (65, 44), "poly": (66, 20),
    "licon": (66, 44), "npc": (95, 20), "nsdm": (93, 44), "psdm": (94, 20), "hvi": (75, 20),
    "lvtn": (125, 44), "hvtp": (78, 44), "edid": (81, 57), "hvntm": (125, 20), "rpm": (86, 20),
    "urpm": (79, 20), "capm": (89, 44), "cap2m": (97, 44), "areaid_analog": (81, 79),
    "li": (67, 20), "mcon": (67, 44), "met1": (68, 20), "via": (68, 44), "met2": (69, 20),
    "via2": (69, 44), "met3": (70, 20), "via3": (70, 44), "met4": (71, 20), "via4": (71, 44),
    "met5": (72, 20), "poly_res": (66, 13),
    # resistor-body markers of the generic resistors (sky130_fd_pr__res_generic_*)
    "diff_res": (65, 13), "li_res": (67, 13), "met1_res": (68, 13), "met2_res": (69, 13), "met3_res": (70, 13),
    "met4_res": (71, 13), "met5_res": (72, 13),
}
PIN = {"li": (67, 16), "met1": (68, 16), "met2": (69, 16), "met3": (70, 16), "met4": (71, 16), "met5": (72, 16)}
OUTLINE = (235, 4)          # a cell's outline: prBoundary.boundary
LABEL = {"li": (67, 5), "met1": (68, 5), "met2": (69, 5), "met3": (70, 5), "met4": (71, 5), "met5": (72, 5)}

# Metal stack bottom to top: (metal, cut to the next metal or None, rule key of
# the cut's enclosure by this metal, by the next metal). The enclosures are the
# larger "two adjacent/opposite edges" values, which the generators use on all sides.
STACK = [("li", "mcon", "li_mcon_enc", "met1_mcon_enc1"), ("met1", "via", "via_enc1", "via_enc1"),
         ("met2", "via2", "via2_enc_lo", "via2_enc_hi"), ("met3", "via3", "via3_enc_lo", "via3_enc_hi"),
         ("met4", "via4", "via4_enc_lo", "via4_enc_hi"), ("met5", None, None, None)]

# Connectivity for net extraction (pdk_rules users: sdl.check): the conductors, the
# layer a MOS gate is cut from (diffusion minus poly gives the S/D strips), and
# (lower, cut, upper) for every contact or via.
CONDUCTORS = ("diff", "tap", "poly", "li", "met1", "met2", "met3", "met4", "met5")
GATE = ("diff", "poly")
CONNECT = [("diff", "licon", "li"), ("tap", "licon", "li"), ("poly", "licon", "li"), ("li", "mcon", "met1"),
           ("met1", "via", "met2"), ("met2", "via2", "met3"), ("met3", "via3", "met4"), ("met4", "via4", "met5")]
# Layers that touch to connect without a cut (butting diffusion and tap).
TOUCH = [("diff", "tap")]
# device bodies that are not wires: the poly, diffusion, li or metal of a resistor (66/13, 65/13, 67/13 to 72/13
# mark them), and the cuts that land on a MIM top plate (via3 on capm, via4 on cap2m) rather than on the metal
# under it; extraction subtracts them
CUT_OUT = [("poly", "poly_res"), ("diff", "diff_res"), ("li", "li_res"), ("met1", "met1_res"),
           ("met2", "met2_res"), ("met3", "met3_res"), ("met4", "met4_res"), ("met5", "met5_res"),
           ("via3", "capm"), ("via4", "cap2m")]

# MOS cells whose drain is drawn differently from their source (drain-extended): source and drain can't be swapped
ONE_WAY = ("*g5v0d16v0",)

# The metal a MIM capacitor's top-plate terminal is on (``schematic.terminals.cap_terminals``: above the cut that lands
# on the plate), by Magic cell: the router and the flight lines reach up to it when the link has one
# (``schematic.check.routing_layers``).
MIM_TOP = {"sky130_fd_pr__cap_mim_m3_1": "met4", "sky130_fd_pr__cap_mim_m3_2": "met5"}

# What wiring keeps away from a MIM capacitor (``route.maze``), by capacitor layer: (bottom-plate metal, rule of that
# metal on another net, {cut: rule}, growth, joined). The cuts keep away on every net: they would land on the capacitor.
# growth: the bottom plate the decks measure from, past the capacitor with square corners; the rest of the metal's rule
# is counted from there. joined: the rule for metal in one piece with the plate, or None.
MIM_KEEPOUT = {"capm": ("met3", "capm_met3_s", {"via2": "capm_via2_s", "via3": "capm_via3_s"},
                        "capm_plate_grow", None),
               "cap2m": ("met4", "cap2m_met4_s", {"via3": "cap2m_via3_s", "via4": "cap2m_via4_s"},
                         "cap2m_plate_grow", None)}

RULES = {
    # ---- diffusion and tap
    "diff_w": R(0.15, "difftap.1", kind="width", on="diff"),
    "fet_w_min": R(0.42, "difftap.2", note="diffusion width inside a MOSFET (a finger's W)"),
    "tap_w": R(0.15, "difftap.1", kind="width", on="tap"),
    "diff_s": R(0.27, "difftap.3", kind="space", on="diff"),
    "tap_s": R(0.27, "difftap.3", kind="space", on="tap"),
    "diff_tap_s_mv": R(0.37, "diff/tap.15b", "mg", note="thick-oxide n-diffusion to p-tap"),
    "diff_s_mv": R(0.30, "diff/tap.15a", "mg", note="MV diffusion spacing"),
    "ndiff_nwell_s": R(0.34, "difftap.9", "drm", note="LV n-diffusion to unrelated n-well"),
    "ptap_nwell_s": R(0.13, "difftap.11", "drm", note="p-tap to n-well"),
    "ndiff_nwell_s_mv": R(0.43, "diff/tap.24", "mg", note="MV n-diffusion to n-well"),
    # ---- poly
    "poly_w": R(0.15, "poly.1a", kind="width", on="poly"),
    "poly_s": R(0.21, "poly.2", kind="space", on="poly"),
    "poly_diff_s": R(0.075, "poly.4", "mg"),
    "diff_past_gate": R(0.25, "poly.7", "mg"),
    "poly_past_diff": R(0.13, "poly.8", "mg"),
    # ---- licon
    "licon": R(0.17, "licon.1", kind="exact", on="licon"),
    "licon_s": R(0.17, "licon.2", kind="space", on="licon", probe_ids=("MR_licon.SP.1",)),
    "licon_diff_enc": R(0.04, "licon.5a", "mg"),
    "licon_diff_enc1": R(0.06, "licon.5c", "mg", note="one direction"),
    "licon_tap_enc1": R(0.12, "licon.7", "mg", note="one direction; klayout_gen uses it on all sides"),
    "licon_poly_enc": R(0.05, "licon.8", "mg"),
    "licon_poly_enc1": R(0.08, "licon.8a", "mg", note="one direction"),
    "licon_gate_s": R(0.055, "licon.11", "mg"),
    "pcon_diff_s": R(0.19, "licon.14", "mg"),
    "pcon_pdiff_s": R(0.235, "licon.9+psdm.5a", "mg", note="poly contact to p-diffusion"),
    "npc_enc": R(0.10, "", "cif", note="npc around a poly contact: cifoutput 'grow 100'"),
    "npc_w": R(0.27, "npc.1", kind="width", on="npc"),
    "npc_s": R(0.27, "npc.2", kind="space", on="npc"),
    # ---- li
    "li_w": R(0.17, "li.1", kind="width", on="li"),
    "li_s": R(0.17, "li.3", kind="space", on="li"),
    "li_enc1": R(0.08, "li.5", note="li around licon, one direction"),
    "li_area": R(0.0561, "li.6", kind="area", on="li"),
    "li_mcon_enc": R(0.0, "", "use", note="li under mcon: no enclosure rule (ct.? needs none)"),
    # ---- mcon and met1
    "mcon": R(0.17, "ct.1", kind="exact", on="mcon"),
    "mcon_s": R(0.19, "ct.2", kind="space", on="mcon"),
    "met1_mcon_enc": R(0.03, "m1.4", kind="enc", on=("met1", "mcon"), probe_ids=("791_m1.4",)),
    "met1_mcon_enc1": R(0.06, "m1.5", note="two adjacent edges"),
    "met1_w": R(0.14, "m1.1", kind="width", on="met1"),
    "met1_s": R(0.14, "m1.2", kind="space", on="met1"),
    "met1_s_wide": R(0.28, "m1.3ab", kind="space", on="met1", wide=3.005, near=True,
                     note="metal wider than 3 um; near: Magic's met1.3a, met2.3a, met3.3c, met4.5a"),
    "met1_area": R(0.083, "m1.6", kind="area", on="met1"),
    "met1_hole_area": R(0.14, "m1.7", note="minimum metal hole area in um2"),
    "met1_w_max_unslotted": R(4.0, "m1.11", note="maximum width after slotting"),
    # ---- via and met2
    "via": R(0.15, "via.1a", kind="exact", on="via"),
    "via_s": R(0.17, "via.2", kind="space", on="via"),
    "via_enc": R(0.055, "via.4a", kind="enc", on=("met1", "via"), note="also m2.4"),
    "via_enc1": R(0.085, "via.5a", note="two adjacent edges; also m2.5"),
    "met2_w": R(0.14, "m2.1", kind="width", on="met2"),
    "met2_s": R(0.14, "m2.2", kind="space", on="met2"),
    "met2_s_wide": R(0.28, "m2.3ab", kind="space", on="met2", wide=3.005, near=True),
    "met2_area": R(0.0676, "m2.6", kind="area", on="met2"),
    "met2_hole_area": R(0.14, "m2.7", note="minimum metal hole area in um2"),
    "met2_w_max_unslotted": R(4.0, "m2.11", note="maximum width after slotting"),
    # ---- via2 and met3
    "via2": R(0.20, "via2.1a", kind="exact", on="via2"),
    "via2_s": R(0.20, "via2.2", kind="space", on="via2"),
    "via2_enc_lo": R(0.085, "via2.5", note="via2.4 is 0.04; via2.5's 0.085 used on all sides"),
    "via2_enc_hi": R(0.085, "via2.5", note="m3.4 0.065, via2.5 0.085"),
    "via2_enc_side": R(0.04, "via2.4", note="met2 round via2 on the two sides where via2.5's 0.085 is not used"),
    "met3_w": R(0.30, "m3.1", kind="width", on="met3"),
    "met3_s": R(0.30, "m3.2", kind="space", on="met3"),
    "met3_s_wide": R(0.40, "m3.3cd", kind="space", on="met3", wide=3.005, near=True),
    "met3_area": R(0.24, "m3.6", kind="area", on="met3"),
    "met3_hole_area": R(0.2, "m3.7", note="minimum metal hole area in um2"),
    "met3_w_max_unslotted": R(4.0, "m3.11", note="maximum width after slotting"),
    # ---- via3 and met4
    "via3": R(0.20, "via3.1", kind="exact", on="via3"),
    "via3_s": R(0.20, "via3.2", kind="space", on="via3"),
    "via3_enc_lo": R(0.09, "via3.5", note="via3.4 0.06, via3.5 0.09"),
    "via3_enc_hi": R(0.065, "m4.3", kind="enc", on=("met4", "via3")),
    "met4_w": R(0.30, "m4.1", kind="width", on="met4"),
    "met4_s": R(0.30, "m4.2", kind="space", on="met4"),
    "met4_s_wide": R(0.40, "m4.5ab", kind="space", on="met4", wide=3.005, near=True),
    "met4_area": R(0.24, "m4.4a", kind="area", on="met4"),
    "met4_hole_area": R(0.2, "m4.7", note="minimum metal hole area in um2"),
    "met4_w_max_unslotted": R(10.0, "m4.11", note="maximum width after slotting"),
    # ---- via4 and met5
    "via4": R(0.80, "via4.1", kind="exact", on="via4"),
    "via4_s": R(0.80, "via4.2", kind="space", on="via4"),
    "via4_enc_lo": R(0.19, "via4.4", kind="enc", on=("met4", "via4")),
    "via4_enc_hi": R(0.31, "m5.3", kind="enc", on=("met5", "via4")),
    "met5_w": R(1.60, "m5.1", kind="width", on="met5"),
    "met5_s": R(1.60, "m5.2", kind="space", on="met5"),
    "met5_area": R(4.0, "m5.4", kind="area", on="met5"),
    # ---- implants and wells
    "sdm_enc": R(0.125, "nsd.5a", "cif", note="nsdm/psdm around diff: baseNSDM/basePSDM grow 125"),
    "nsdm_s": R(0.38, "nsd.2", kind="space", on="nsdm", probe_ids=("nsdm.1",),
                 note="the deck numbers nsdm spacing nsdm.1"),
    "psdm_s": R(0.38, "psd.2", kind="space", on="psdm", probe_ids=("psdm.1",),
                 note="the deck numbers psdm spacing psdm.1"),
    "nwell_pdiff_enc": R(0.18, "diff/tap.8", "mg"),
    "nwell_pdiff_enc_mv": R(0.33, "diff/tap.17", "mg"),
    "nwell_ntap_enc": R(0.18, "diff/tap.10", "mg"),
    "nwell_ntap_enc_mv": R(0.33, "diff/tap.19", "mg"),
    "nwell_w": R(0.84, "nwell.1", kind="width", on="nwell"),
    "nwell_s": R(1.27, "nwell.2a", kind="space", on="nwell"),
    "nwell_s_hv": R(2.0, "nwell.8", "mg", note="HV n-well spacing, notches included"),
    "dnwell_w": R(3.0, "dnwell.1", kind="width", on="dnwell"),
    "dnwell_s": R(6.3, "dnwell.2", kind="space", on="dnwell"),
    "nwell_dnwell_out": R(0.4, "nwell.5a", "mg", note="n-well past the deep n-well's edge, outside"),
    "nwell_dnwell_in": R(1.03, "nwell.6", note="... and inside; holes in the n-well this far in"),
    "hvi_w": R(0.6, "hvi.1", kind="width", on="hvi"),
    "hvi_s": R(0.7, "hvi.2a", kind="space", on="hvi"),
    "hvntm_w": R(0.7, "hvntm.1", kind="width", on="hvntm"),
    "hvntm_s": R(0.7, "hvntm.2", kind="space", on="hvntm"),
    "hvntm_enc": R(0.185, "", "cif", note="HVNTM around MV n diffusion and gates, and its gap to a p-tap: grow 185"),
    "lvtn_s": R(0.38, "lvtn.2", kind="space", on="lvtn"),
    "hvtp_s": R(0.38, "hvtp.2", kind="space", on="hvtp"),
    "rpm_w": R(1.27, "rpm.1a", note="minimum width of the poly resistor implant"),
    "urpm_w": R(1.27, "urpm.1a", note="minimum width of the high-value poly resistor implant"),
    "rpm_s": R(0.84, "rpm.2", kind="space", on="rpm"),
    "urpm_s": R(0.84, "urpm.2", kind="space", on="urpm"),
    "capm_s": R(0.84, "capm.2a", kind="space", on="capm"),
    "cap2m_s": R(0.84, "cap2m.2a", kind="space", on="cap2m"),
    "capm_bottom_s": R(1.2, "capm.2b", note="met3 bottom plates of MIM caps"),
    "capm_via2_s": R(0.14, "capm.8", "mg", note="via2 cut to capm, and no via2 under it: Magic checks 0.1 from its "
                     "via2 contact, the 0.2 cut grown by 0.04 (sky130A.tech m3cbase)"),
    "capm_plate_grow": R(0.14, "capm.3", note="the bottom plate past capm, as capm.2b takes it"),
    "capm_via3_s": R(0.14, "capm.5", note="a via3 on the bottom plate to capm"),
    "capm_met3_s": R(1.34, "capm.11", "mg", note="capm to unrelated met3"),
    "cap2m_bottom_s": R(1.2, "cap2m.2b", note="met4 bottom plates"),
    "cap2m_via3_s": R(0.14, "cap2m.8", "mg", note="via3 cut to cap2m, and no via3 under it: Magic checks 0.08 from "
                      "its via3 contact; taken as for via2 (capm.8), the cut grown by 0.06 at most"),
    "cap2m_plate_grow": R(0.14, "cap2m.3", note="the bottom plate past cap2m"),
    "cap2m_via4_s": R(0.20, "cap2m.5", note="a via4 on the bottom plate to cap2m"),
    "cap2m_met4_s": R(1.34, "cap2m.11", "mg", note="cap2m to unrelated met4"),
    "lu_max": R(15.0, "LU.2", "mg", note="diffusion within 15 um of a tap (LU.2/LU.3)"),
    # ---- extended-drain (LDMOS) devices, as Magic draws (sky130A.tcl draw_ldnmos_drain /
    #      draw_ldpmos_drain) and checks them (sky130A.tech "Extended drain rules")
    "ld_underlap": R(0.13, "", "tcl", note="diffusion stops this short of the poly's drain side"),
    "ld_drift_n": R(1.585, "ldbreak", "mg", note="drain tap to source diffusion, n"),
    "ld_drift_p": R(1.19, "ldbreak", "mg", note="... p"),
    "ld_n_well_past_diff": R(0.225, "", "tcl", note="n-LDMOS drift n-well under the gate past the diffusion: 0.54 - 0.315"),
    "ld_n_well_enc_tap": R(0.66, "", "tcl", note="... and around the drain tap: grow 0.66"),
    "ld_p_hole_past_diff": R(0.26, "", "tcl", note="p-LDMOS n-well hole under the gate: 0.38 - 0.12"),
    "ld_p_hole_enc_tap": R(0.86, "", "mg", note="... around the drain tap: extpwell grow 860"),
    "ld_wmin": R(5.0, "denmos.2", "mg", note="also depmos.2 and Magic's wmin"),
    "ld_drain_to_source_n": R(2.51, "denmos.6+denmos.3", "mg"),
    "ld_drain_to_source_p": R(2.11, "depmos.6+depmos.3", "mg"),
}

# kind, thick oxide (hvi), minimum L in nm (Magic's _check of the same device),
# threshold-implant layers over the active area, "ld" for extended-drain devices.
# vdd: the gate drive Ron and Qg are taken at (power.analysis.sweep.channel); without one, the 1.8 V supply. The
# g5v0 devices (5 V gate, the extended-drain ones included) are driven at 5 V: their gate is rated 5.5 V (SkyWater's
# sky130 device documentation), and 1.8 V barely turns them on.
# cox: gate oxide capacitance, fF/um2, for the gate RC model (power.analysis.gate): eps_ox / toxe with eps_ox 3.9
# eps0 and toxe from the PDK's tt models (libs.ref/sky130_fd_pr/spice: 11.6 nm on the n and 16 V devices, 11.75 nm
# on pfet_g5v0d10v5). The 1.8 V devices (toxe 4.148 / 4.23 nm, 8.3 / 8.2 fF/um2) keep gate.COX_FF_UM2's 8.4.
DEVICES = {
    "nfet_01v8": {"kind": "n", "hv": False, "lmin": 150, "vt": []},
    "nfet_01v8_lvt": {"kind": "n", "hv": False, "lmin": 150, "vt": ["lvtn"]},
    "pfet_01v8": {"kind": "p", "hv": False, "lmin": 150, "vt": []},
    "pfet_01v8_lvt": {"kind": "p", "hv": False, "lmin": 350, "vt": ["lvtn"]},
    "pfet_01v8_hvt": {"kind": "p", "hv": False, "lmin": 150, "vt": ["hvtp"]},
    "nfet_g5v0d10v5": {"kind": "n", "hv": True, "lmin": 500, "vt": [], "vdd": 5.0, "cox": 2.98},
    "pfet_g5v0d10v5": {"kind": "p", "hv": True, "lmin": 500, "vt": [], "vdd": 5.0, "cox": 2.94},
    # denmos.1 1.055 um, on the 10 nm grid the waffle uses for L
    "nfet_g5v0d16v0": {"kind": "n", "hv": True, "lmin": 1060, "vt": [], "ld": True, "vdd": 5.0, "cox": 2.98},
    "pfet_g5v0d16v0": {"kind": "p", "hv": True, "lmin": 1050, "vt": [], "ld": True, "vdd": 5.0,   # depmos.1
                       "cox": 2.98},
}
MODEL_PREFIX = "sky130_fd_pr__"

# Decoupling capacitors (power.decap): the devices it draws and their typical capacitance.
# mos: fF per um2 of gate and fF per um of W, fitted to ngspice (tt, 27 C, 10 x 4 and 10 x 1 um) with the gate at
# 1.8 V (5 V on the g5v0 devices) from source, drain and body. mim: fF per um2 and fF per um of edge (the models'
# camimc and cpmimc). poly: ohm per square of the gate (sky130A.tech).
DECAP = {
    "mos": {"nfet_01v8": (7.84, 0.33), "nfet_01v8_lvt": (7.79, 0.32), "pfet_01v8": (7.49, 0.25),
            "pfet_01v8_lvt": (7.67, 0.22), "pfet_01v8_hvt": (7.46, 0.22), "nfet_g5v0d10v5": (2.91, 0.26),
            "pfet_g5v0d10v5": (2.87, 0.18)},
    "mim": {"cap_mim_m3_1": (2.0, 0.19), "cap_mim_m3_2": (2.0, 0.19)},
    "poly": 48.2,
}

# Sheet and contact resistances for power.analysis.ron's network solve: Magic's extraction values from the PDK's
# tech file (sky130A.tech, "extract" style ngspice). metals: (layer, ohm/sq); cuts: (cut, metal below, metal above,
# ohm per cut, cut size um); sd_contact: the cut from diffusion to the first metal, injected at ``inject``.
EXTRACT = {
    "metals": [("li", 12.8), ("met1", 0.125), ("met2", 0.125), ("met3", 0.047), ("met4", 0.047),
               ("met5", 0.029)],
    "cuts": [("mcon", "li", "met1", 9.3, 0.17), ("via", "met1", "met2", 4.5, 0.15),
             ("via2", "met2", "met3", 3.41, 0.20), ("via3", "met3", "met4", 3.41, 0.20),
             ("via4", "met4", "met5", 0.38, 0.80)],
    "sd_contact": {"layer": "licon", "inject": "li", "n": 185.0, "p": 585.0, "size": 0.17},
}

# Edge angles (OFFGRID-ANGLES): x.2 keeps poly, diff, tap and the cuts at
# 0/90 degrees; x.3a allows 45 on li, the metals, wells and implants.
ALLOWS_45_FET = False
ALLOWS_45_METAL = True
ONLY_90 = ("li",)               # Magic's deck has x.2 for li too: right angles only

# The PDK's DRC deck: (path under the PDK, top-cell variable, {variable: value}).
DRC_DECK = ("libs.tech/klayout/drc/sky130A_mr.drc", "top_cell",
            {"feol": "true", "beol": "true", "offgrid": "true", "floating_met": "false", "seal": "false"})
# EM limits (mA per cut): the open PDK publishes none (x.4 names the guideline only).
EM_MA_PER_CUT = {}

# Antenna rules, from the ``antenna`` and ``height`` lines of libs.tech/magic/sky130A.tech
# (``tests/pdk/test_antenna.py`` compares them): layer -> (how the metal is counted, thickness um, limit, then what a
# net joined to a diffusion adds to the limit: a constant, or None for no limit, and an amount per um2 of diffusion).
# ``sidewall``: perimeter x thickness of the layer joined to the gate, over the gate area; ``surface``: the area of the
# cuts over it.
ANTENNA = {
    "poly": ("sidewall", 0.18, 50, None, 0), "licon": ("surface", 0, 3, None, 0),
    "li": ("sidewall", 0.10, 75, 0, 450), "mcon": ("surface", 0, 3, 0, 18),
    "met1": ("sidewall", 0.36, 400, 2200, 400), "via": ("surface", 0, 3, 0, 18),
    "met2": ("sidewall", 0.36, 400, 2200, 400), "via2": ("surface", 0, 6, 0, 36),
    "met3": ("sidewall", 0.845, 400, 2200, 400), "via3": ("surface", 0, 6, 0, 36),
    "met4": ("sidewall", 0.845, 400, 2200, 400), "via4": ("surface", 0, 6, 0, 36),
    "met5": ("sidewall", 1.26, 400, 2200, 400),
}

# Pattern density (roadmap PLT-6), as libs.tech/magic/check_density.py checks it: cover per 70 um tile,
# averaged over every 700 x 700 um window stepped by 70 um, and over the whole layout. Each layer counts its
# drawn, pin and fill shapes (Magic's density style: fom_all = alldiff,fomfill and so on; fill layers from
# sky130A.tech's calma table). Limits in percent; POLY is reported with no limit, as the script does.
DENSITY = {
    "window": 700.0, "step": 70.0,
    "layers": {
        "FOM": (((65, 20), (65, 44), (23, 28)), (33.0, 57.0)),
        "POLY": (((66, 20), (66, 16), (28, 28)), None),
        "LI1": (((67, 20), (67, 16), (56, 28)), (35.0, 60.0)),
        "MET1": (((68, 20), (68, 16), (36, 28)), (35.0, 60.0)),
        "MET2": (((69, 20), (69, 16), (41, 28)), (35.0, 60.0)),
        "MET3": (((70, 20), (70, 16), (34, 28)), (35.0, 60.0)),
        "MET4": (((71, 20), (71, 16), (51, 28)), (35.0, 60.0)),
        "MET5": (((72, 20), (72, 16), (59, 28)), (45.0, 76.0)),
    },
    # The outline the windows tile: prBoundary when drawn, else the top cell's bounding box.
    "boundary": (235, 4),
    # fill: Magic's wafflefill, driven by verify.fill (the PDK's generate_fill.py writes an empty fill here)
    "fill": {"engine": "magic"},
}

# Simulation conditions (roadmap SIM-7): the 1.8 V core supply at -10 / 0 / +10 %, and the temperatures (C) of
# the PDK's datasheet range. sim.pvt.grid builds MOS corner x supply x temperature from these; the model lines per
# corner are in sim.pvt.MODELS.
PVT = {
    "supply": (1.62, 1.8, 1.98),
    "temps": (-40.0, 27.0, 125.0),
    # one MOSFET in a deck written from scratch: the models are subcircuits, W and L in um
    "mos": "XM1 {d} {g} {s} {b} {model} w={w} l={l}",
}

# standard-cell libraries (SCH-4, pdk.stdcells): by the prefix of their cell names; the well-tap cell Place in row
# adds (hvl's cells tap themselves)
STDCELLS = dict({"sky130_fd_sc_%s__" % k: {"library": "sky130_fd_sc_%s" % k, "tap": "sky130_fd_sc_%s__tapvpwrvgnd_1" % k}
                 for k in ("hd", "hdll", "hs", "lp", "ls", "ms")},
                sky130_fd_sc_hvl__={"library": "sky130_fd_sc_hvl"})
