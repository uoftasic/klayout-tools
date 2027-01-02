"""gf180mcuD (3.3 V devices): layers and design rules for this package's
generators, in um, from the GF180MCU design rule manual (google/gf180mcu-pdk
de3240d). Rules with a probe kind are re-checked by tests/pdk against the
PDK's gf180mcu.drc (variant D); the generators that use them are tested
clean in that deck and in Magic.
"""

from ._rule import R

NAME = "gf180mcuD"
GRID = 0.005

LAYERS = {
    "nwell": (21, 0), "dnwell": (12, 0), "lvpwell": (204, 0), "comp": (22, 0), "poly2": (30, 0), "nplus": (32, 0),
    "pplus": (31, 0), "dualgate": (55, 0), "contact": (33, 0),
    "metal1": (34, 0), "via1": (35, 0), "metal2": (36, 0), "via2": (38, 0), "metal3": (42, 0),
    "via3": (40, 0), "metal4": (46, 0), "via4": (41, 0), "metal5": (81, 0),
    "res_mk": (110, 5), "fusetop": (75, 0), "sab": (49, 0), "resistor": (62, 0),
}
PIN = {"metal1": (34, 10), "metal2": (36, 10), "metal3": (42, 10), "metal4": (46, 10), "metal5": (81, 10)}
LABEL = dict(PIN)
OUTLINE = (0, 0)            # a cell's outline: PR_bndry

STACK = [("metal1", "via1", "via1_enc", "via1_enc"), ("metal2", "via2", "via2_enc", "via2_enc"),
         ("metal3", "via3", "via3_enc", "via3_enc"), ("metal4", "via4", "via4_enc", "via4_enc"),
         ("metal5", None, None, None)]

# Connectivity for net extraction (see sky130A.py).
CONDUCTORS = ("comp", "poly2", "metal1", "metal2", "metal3", "metal4", "metal5")
GATE = ("comp", "poly2")
CONNECT = [("comp", "contact", "metal1"), ("poly2", "contact", "metal1"), ("metal1", "via1", "metal2"),
           ("metal2", "via2", "metal3"), ("metal3", "via3", "metal4"), ("metal4", "via4", "metal5")]
TOUCH = []
# device bodies that are not wires: poly2 under RES_MK (a poly resistor), and via4 on FuseTop (the MIM top
# plate) rather than on metal4; extraction subtracts them
CUT_OUT = [("poly2", "res_mk"), ("via4", "fusetop")]

# MOS cells whose drain is drawn differently from their source (drift region, salicide block): source and drain can't
# be swapped
ONE_WAY = ("*_asym", "*_dss")

# The metal a MIM capacitor's top-plate terminal is on (``schematic.terminals.cap_terminals``: above the cut that lands
# on the plate), by Magic cell: the router and the flight lines reach up to it when the link has one
# (``schematic.check.routing_layers``). Magic's cap_mim_2p0fF is MIM option B, between metal4 and metal5.
MIM_TOP = {"cap_mim_2p0fF": "metal5"}

# What wiring keeps away from a MIM capacitor (see sky130A.py). MIMTM.1 also holds for metal4 joined to the virtual
# bottom plate (KLayout) and is measured from all the metal4 drawn in one piece with the plate (Magic).
MIM_KEEPOUT = {"fusetop": ("metal4", "fusetop_met4_s", {"via3": "fusetop_via3_s", "via4": "fusetop_via4_s"},
                           "fusetop_plate_grow", "fusetop_plate_s")}

# Antenna rules (see sky130A.py), from libs.tech/magic/gf180mcuD.tech
# The PDK's KLayout deck (rule_decks/antenna.rb, ANT.16_i) does not lift the limit for a diode as Magic's "none" does:
# the ratio is taken over the gate area plus 2 x the diode area (thin gates; thick gates get 15 x there, so this is
# stricter for them).
ANTENNA_DIODE = 2
ANTENNA = {
    "poly2": ("sidewall", 0.2, 200, None, 0), "contact": ("surface", 0, 10, None, 0),
    "metal1": ("sidewall", 0.55, 400, None, 0), "via1": ("surface", 0, 20, None, 0),
    "metal2": ("sidewall", 0.55, 400, None, 0), "via2": ("surface", 0, 20, None, 0),
    "metal3": ("sidewall", 0.55, 400, None, 0), "via3": ("surface", 0, 20, None, 0),
    "metal4": ("sidewall", 0.55, 400, None, 0), "via4": ("surface", 0, 20, None, 0),
    "metal5": ("sidewall", 1.0025, 400, None, 0),
}

RULES = {
    "comp_w": R(0.22, "DF.1a", "drm", kind="width", on="comp"),
    "comp_s": R(0.28, "DF.3a", "drm", kind="space", on="comp"),
    "fet_w_min": R(0.22, "DF.2a", "drm", note="minimum channel width (a finger's W), 3.3 V"),
    "fet_w_min_hv": R(0.30, "DF.2a", "drm", note="minimum channel width (a finger's W), 5 V/6 V column"),
    "lu_max": R(20.0, "DF.13/DF.14", "drm", note="LV active to well or substrate tap"),
    "lu_max_mv": R(15.0, "DF.13_MV/DF.14_MV", "drm", note="MV (5 V/6 V) active to well or substrate tap"),
    "ndiff_nwell_s": R(0.43, "DF.16", "drm", note="LV n-active to unrelated n-well"),
    "ndiff_nwell_s_mv": R(0.60, "DF.16_MV", "drm", note="5 V/6 V n-active to unrelated n-well"),
    "ptap_nwell_s": R(0.12, "DF.17", "drm", note="LV p-active outside the n-well to n-well"),
    "ptap_nwell_s_mv": R(0.16, "DF.17_MV", "drm", note="5 V/6 V p-active outside the n-well to n-well"),
    "diff_tap_s_mv": R(0.36, "DF.3a_MV", "drm", note="5 V/6 V active spacing"),
    "nwell_comp_enc": R(0.12, "DF.4c", "drm", note="n-well around an n-tap"),
    "poly2_w": R(0.18, "PL.1", "drm", kind="width", on="poly2"),
    "poly2_s": R(0.24, "PL.3a", "drm", kind="space", on="poly2"),
    "contact": R(0.22, "CO.1", "drm", kind="exact", on="contact"),
    "contact_s": R(0.25, "CO.2a", "drm", kind="space", on="contact"),
    "comp_contact_enc": R(0.07, "CO.4", "drm"),
    "metal1_contact_enc": R(0.06, "CO.6a", "drm", note="CO.6 0.005; CO.6a 0.06 on two opposite sides, used all round"),
    "sdm_enc": R(0.16, "NP.5a", "drm", note="also PP.5a"),
    "nplus_s": R(0.40, "NP.2", "drm", kind="space", on="nplus"),
    "pplus_s": R(0.40, "PP.2", "drm", kind="space", on="pplus"),
    "dualgate_s": R(0.44, "DV.2", "drm", kind="space", on="dualgate"),
    "sab_s": R(0.42, "SB.2", "drm", kind="space", on="sab", note="salicide block over a poly resistor body"),
    # high-value poly resistors (ppolyf_u_1k: Poly2 under SAB and the RESISTOR marker, 62/0)
    "resistor_s": R(0.40, "HRES.1", "drm", note="RESISTOR markers of high-value resistors; closer ones are merged, "
                    "as the rule says; needs a resistor under it, no probe"),
    "hres_comp_s": R(0.30, "HRES.6", "drm", note="RESISTOR marker to COMP; needs a resistor around it, no probe"),
    "hres_diff_s": R(0.70, "HRES.4/HRES.5", "mg",
                     note="Magic grows the whole resistor poly, contact heads included, by 0.7 um and flags any "
                          "diffusion in it (\"High value resistor spacing to diffusion\"); stricter than the "
                          "KLayout deck's HRES.6"),
    "nwell_w": R(0.86, "NW.1a", "drm", kind="width", on="nwell"),
    "nwell_s": R(0.60, "NW.2a", "drm", note="same potential (the placer merges n-wells closer than this); "
                 "two separate n-wells are different potential to the deck (NW.2b 1.4), so no probe"),
    "nwell_s_diff": R(1.40, "NW.2b", "drm", kind="space", on="nwell", probe_ids=("NW.2b_LV",),
                      note="different potential"),
    "nwell_s_diff_mv": R(1.70, "NW.2b_MV", "drm", note="5 V/6 V n-wells (dualgate), different potential"),
    "metal1_w": R(0.23, "M1.1", "drm", kind="width", on="metal1"),
    "metal1_s": R(0.23, "M1.2a", "drm", kind="space", on="metal1"),
    "metal1_s_wide": R(0.30, "M1.2b", "drm", kind="space", on="metal1", wide=10.005, note="metal wider than 10 um"),
    "metal1_area": R(0.1444, "M1.3", "drm", kind="area", on="metal1"),
    "metal1_w_max_unslotted": R(30.0, "MSLOT.1", "drm", note="maximum width without slot markers"),
    "via1": R(0.26, "V1.1", "drm", kind="exact", on="via1"),
    "via1_s": R(0.26, "V1.2a", "drm", kind="space", on="via1"),
    "via1_s_array": R(0.36, "V1.2b", "drm", kind="space", on="via1", wide=4,
                       note="arrays of 4 x 4 cuts or more (wide: cuts on a side); route via arrays, RTE-11"),
    "via1_enc": R(0.06, "V1.4a", "drm", note="V1.3c/V1.4a, the two-sided value used all round"),
    "via1_enc_side": R(0.01, "V1.3/V1.4", "drm",
                       note="beside a via1: metal1 0.00 (Vn.3), metal2 0.01 (Vn.4); metal under 0.34 wide keeps "
                            "via1_enc (0.06) at its line ends"),
    "metal2_w": R(0.28, "M2.1", "drm", kind="width", on="metal2"),
    "metal2_s": R(0.28, "M2.2a", "drm", kind="space", on="metal2"),
    "metal2_s_wide": R(0.30, "M2.2b", "drm", kind="space", on="metal2", wide=10.005),
    "metal2_area": R(0.1444, "M2.3", "drm", kind="area", on="metal2"),
    "metal2_w_max_unslotted": R(30.0, "MSLOT.1", "drm", note="maximum width without slot markers"),
    "via2": R(0.26, "V2.1", "drm", kind="exact", on="via2"),
    "via2_s": R(0.26, "V2.2a", "drm", kind="space", on="via2"),
    "via2_s_array": R(0.36, "V2.2b", "drm", kind="space", on="via2", wide=4,
                       note="arrays of 4 x 4 cuts or more (wide: cuts on a side); route via arrays, RTE-11"),
    "via2_enc": R(0.06, "V2.4a", "drm"),
    "metal3_w": R(0.28, "M3.1", "drm", kind="width", on="metal3"),
    "metal3_s": R(0.28, "M3.2a", "drm", kind="space", on="metal3"),
    "metal3_s_wide": R(0.30, "M3.2b", "drm", kind="space", on="metal3", wide=10.005),
    "metal3_area": R(0.1444, "M3.3", "drm", kind="area", on="metal3"),
    "metal3_w_max_unslotted": R(30.0, "MSLOT.1", "drm", note="maximum width without slot markers"),
    "via3": R(0.26, "V3.1", "drm", kind="exact", on="via3"),
    "via3_s": R(0.26, "V3.2a", "drm", kind="space", on="via3"),
    "via3_s_array": R(0.36, "V3.2b", "drm", kind="space", on="via3", wide=4,
                       note="arrays of 4 x 4 cuts or more (wide: cuts on a side); route via arrays, RTE-11"),
    "via3_enc": R(0.06, "V3.4a", "drm"),
    "metal4_w": R(0.28, "M4.1", "drm", kind="width", on="metal4"),
    "metal4_s": R(0.28, "M4.2a", "drm", kind="space", on="metal4"),
    "metal4_s_wide": R(0.30, "M4.2b", "drm", kind="space", on="metal4", wide=10.005),
    "metal4_area": R(0.1444, "M4.3", "drm", kind="area", on="metal4"),
    "metal4_w_max_unslotted": R(30.0, "MSLOT.1", "drm", note="maximum width without slot markers"),
    "via4": R(0.26, "V4.1", "drm"),
    "via4_s": R(0.26, "V4.2a", "drm"),
    "via4_s_array": R(0.36, "V4.2b", "drm", wide=4, note="arrays of 4 x 4 cuts or more (wide: cuts on a side)"),
    "via4_enc": R(0.06, "V4.4a", "drm"),
    "metal5_w": R(0.44, "MT.1", "drm", note="top metal 9K and 11K; 0.36 at 6K"),
    "metal5_s": R(0.46, "MT.2a", "drm", note="top metal 9K and 11K; 0.38 at 6K"),
    "metal5_s_wide": R(0.60, "MT.2b", "drm", wide=10.005, note="metal wider than 10 um, as in Magic"),
    "metal5_area": R(0.5625, "MT.4", "drm"),
    "metal5_w_max_unslotted": R(30.0, "MSLOT.1", "drm", note="maximum width without slot markers"),
    # MIM option B (FuseTop between metal4 and metal5; Magic's cap_mim_2p0fF)
    "fusetop_via4_enc": R(0.40, "MIMTM.2", "drm", note="the bottom plate round a via4 within 1.06 um of any MIM cap"),
    "fusetop_s": R(0.60, "MIMTM.6", "drm", note="between two MIM caps' top plates"),
    "fusetop_via3_s": R(0.66, "MIMTM.3", "mg", note="via3 in a bottom plate to the MIM cap: Magic counts only "
                        "plain metal4, not a via3 contact, as the plate's 0.6 um enclosure of FuseTop; 0.6 plus a "
                        "margin for the contact"),
    "fusetop_plate_grow": R(1.06, "MIMTM.1", "drm", note="the virtual bottom plate: FuseTop grown by this, corners "
                            "square"),
    "fusetop_plate_s": R(1.2, "MIMTM.1", "drm", note="metal4 to the bottom plate, virtual or drawn"),
    "fusetop_via4_s": R(1.06, "MIMTM.2", "drm", note="via4 on the bottom plate to the MIM cap: MIMTM.5 needs 0.4, but "
                        "within 1.06 um of FuseTop a via4 also needs metal4 0.4 um round it, more than a wire has"),
    "fusetop_met4_s": R(2.26, "MIMTM.1", "drm", note="the bottom plate (FuseTop grown by 1.06 um) to other metal4 "
                        "1.2 um: 2.26 um from FuseTop"),
    "fusetop_bottom_s": R(1.66, "MIMTM.1", "drm", note="between two units' metal4 bottom plates: 1.2 um from the "
                          "virtual bottom plate (FuseTop + 1.06), and Magic draws metal4 0.6 um round FuseTop"),
    # PWR_FINGER (roadmap PWR-7)
    "finger_ring_clear": R(0.5, "", "use", note="PWR_FINGER: the device's outline to its guard ring's tap"),
    "finger_gate_via_x": R(0.5, "", "use", note="PWR_FINGER: the gate bar's via1, left of the first gate pad"),
    # Magic's MOS check (gf180mcu.tcl, the nf/m loop before drawing): a cell whose x extent (l + 1.0) nf + 1.1 and
    # y extent (w + 3.0) m are both over 40 um (twice DF.13/DF.14's tap distance) has its nf, then m, cut
    "magic_fet_extent": R(40.0, "", "tcl", note="the most a MOS cell may span both ways before Magic cuts nf or m"),
    "magic_fet_x_add": R(1.0, "", "tcl", note="... the x extent per finger is l plus this"),
    "magic_fet_x_end": R(1.1, "", "tcl", note="... plus this once"),
    "magic_fet_y_add": R(3.0, "", "tcl", note="... the y extent per m is w plus this"),
    "finger_w_min": R(0.72, "", "use",
                      note="PWR_FINGER: the narrowest finger it draws clean; below it each strip's metal1 is under "
                           "metal1_area (M1.3). Swept 0.6-3.0 um in steps of 0.05 on all four devices in both decks"),
}

# Poly resistors: sheet resistance in ohm per square, as the KLayout LVS deck extracts R = rs * L / W (the
# electrical spec, 6.1A: ppolyf_u_1k 800 / 1000 / 1200 min / typ / max)
# (signoff rewrites xschem's subcircuit lines into R cards with this value)
RESISTORS = {"ppolyf_u_1k": 1000.0}

# MOS devices Magic draws (lmin in nm: PL.2, 0.28 at 3.3 V, 0.6 / 0.5 for the 5 V n / p devices)
# vdd: the gate drive Ron and Qg are taken at (power.analysis.sweep.channel); element: how sm141064.ngspice
# defines the device, M (a model) or X (the 5 V devices are subcircuits).
DEVICES = {
    "nfet_03v3": {"kind": "n", "hv": False, "lmin": 280, "vt": [], "vdd": 3.3},
    "pfet_03v3": {"kind": "p", "hv": False, "lmin": 280, "vt": [], "vdd": 3.3},
    "nfet_05v0": {"kind": "n", "hv": True, "lmin": 600, "vt": [], "vdd": 5.0, "element": "X"},
    "pfet_05v0": {"kind": "p", "hv": True, "lmin": 500, "vt": [], "vdd": 5.0, "element": "X"},
}
MODEL_PREFIX = ""

# Decoupling capacitors (power.decap, see sky130A.py), with the gate at 3.3 V (5 V on the 6 V devices); the MIM's c_cox
# and c_capsw. The 5 V devices are left out: Magic draws them at L 0.7 / 0.55 um at most.
# mim_common: the most MIM area (um2) on one bottom plate (MIMTM.11). both_ends: gates whose poly needs its contact
# pads at both ends (one end alone breaks NP.12 and PP.3cii).
DECAP = {
    "mos": {"nfet_03v3": (3.95, 0.40), "pfet_03v3": (4.04, 0.40), "nfet_06v0": (2.08, 0.42), "pfet_06v0": (2.06, 0.40)},
    "mim": {"cap_mim_2p0fF": (1.99, 0.238)},
    "mim_common": 10000.0,
    "both_ends": ("pfet_03v3",),
    "poly": 7.3,
}

# Sheet and contact resistances for power.analysis.ron's network solve (as sky130A's EXTRACT): Magic's extraction
# values from gf180mcuD.tech (style ngspice), the same as the electrical spec's typical values (5.1, 5.2):
# metal1-4 90 mohm/sq, metal5 (9 kA top metal) 40; M1 to N+ 6.3 ohm, to P+ 5.2 ohm per 0.22 um contact; via1-4
# 4.5 ohm per 0.26 um via. No li: a strip's contacts land on metal1.
EXTRACT = {
    "metals": [("metal1", 0.09), ("metal2", 0.09), ("metal3", 0.09), ("metal4", 0.09), ("metal5", 0.04)],
    "cuts": [("via1", "metal1", "metal2", 4.5, 0.26), ("via2", "metal2", "metal3", 4.5, 0.26),
             ("via3", "metal3", "metal4", 4.5, 0.26), ("via4", "metal4", "metal5", 4.5, 0.26)],
    "sd_contact": {"layer": "contact", "inject": "metal1", "n": 6.3, "p": 5.2, "size": 0.22},
}
ALLOWS_45_FET = True     # PL.7
ALLOWS_45_METAL = True

DRC_DECK = ("libs.tech/klayout/tech/drc/gf180mcu.drc", "topcell",
            {"decks": "all,-density", "variant": "D", "run_mode": "deep"})
EM_MA_PER_CUT = {}

# Simulation conditions (roadmap SIM-7), as in sky130A's table: 3.3 V devices at -10 / 0 / +10 %. The model
# lines per corner (design.ngspice, then sm141064.ngspice's sections) are in sim.pvt.MODELS.
PVT = {
    "supply": (2.97, 3.3, 3.63),
    "temps": (-40.0, 27.0, 125.0),
    # one MOSFET in a deck written from scratch: W and L with their unit; {el} is the device's element (DEVICES)
    "mos": "{el}1 {d} {g} {s} {b} {model} w={w}u l={l}u",
}


# Pattern density and fill (roadmap PLT-6), as the PDK's KLayout deck checks it (libs.tech/klayout/tech/drc/
# rule_decks/density.rb): over the whole die only, no windows. Each layer counts its drawn and dummy (fill)
# shapes, the last entry being the fill layer. Limits in percent; a minimum alone has 100 as its maximum.
# Fill is the PDK's own KLayout script (fill_all.rb: COMP, Poly2 and Metal1-5 dummies into *_FILL cells over the
# top cell's bounding box, keeping away from the PMNDMY marker).
DENSITY = {
    "window": None, "step": 70.0,
    "layers": {
        "COMP": (((22, 0), (22, 4)), (25.0, 70.0)),        # DCF.1b, DCF.1d
        "POLY2": (((30, 0), (30, 4)), (14.0, 100.0)),      # PL.8
        "METAL1": (((34, 0), (34, 4)), (30.0, 100.0)),     # M1.4
        "METAL2": (((36, 0), (36, 4)), (30.0, 100.0)),     # M2.4
        "METAL3": (((42, 0), (42, 4)), (30.0, 100.0)),     # M3.4
        "METAL4": (((46, 0), (46, 4)), (30.0, 100.0)),     # M4.4
        "METALTOP": (((81, 0), (81, 4)), (30.0, 100.0)),   # MT.3
    },
    "boundary": None,          # the deck measures the layout's extent
    "fill": {"engine": "klayout", "script": "libs.tech/klayout/tech/scripts/fill_all.rb",
             "cells": ("COMP_FILL", "POLY2_FILL", "METAL1_FILL", "METAL2_FILL", "METAL3_FILL", "METAL4_FILL",
                       "METAL5_FILL"),
             # a keepout is drawn on NDMY: the script fills around it, and DCF.1a (every gap of 20 um or more
             # holds dummy COMP) excepts it, so the fill cell carries the marker into the merged layout
             "keepout_layer": (111, 5)},
}

# standard-cell libraries (SCH-4, pdk.stdcells): by the prefix of their cell names; the well-tap and end-cap cells
# Place in row adds, and the latch-up rule of their 5 V devices
STDCELLS = {"gf180mcu_fd_sc_%s__" % k: {"library": "gf180mcu_fd_sc_%s" % k, "tap": "gf180mcu_fd_sc_%s__filltie" % k,
                                       "endcap": "gf180mcu_fd_sc_%s__endcap" % k, "lu_rule": "lu_max_mv"}
            for k in ("mcu7t5v0", "mcu9t5v0")}
