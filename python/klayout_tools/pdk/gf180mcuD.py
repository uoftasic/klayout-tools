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
    "nwell": (21, 0), "dnwell": (12, 0), "comp": (22, 0), "poly2": (30, 0), "nplus": (32, 0),
    "pplus": (31, 0), "dualgate": (55, 0), "contact": (33, 0),
    "metal1": (34, 0), "via1": (35, 0), "metal2": (36, 0), "via2": (38, 0), "metal3": (42, 0),
    "via3": (40, 0), "metal4": (46, 0), "via4": (41, 0), "metal5": (81, 0),
    "res_mk": (110, 5), "fusetop": (75, 0),
}
PIN = {"metal1": (34, 10), "metal2": (36, 10), "metal3": (42, 10), "metal4": (46, 10), "metal5": (81, 10)}
LABEL = dict(PIN)

STACK = [("metal1", "via1", "via1_enc", "via1_enc"), ("metal2", "via2", "via2_enc", "via2_enc"),
         ("metal3", "via3", "via3_enc", "via3_enc"), ("metal4", None, None, None)]

# Connectivity for net extraction (see sky130A.py).
CONDUCTORS = ("comp", "poly2", "metal1", "metal2", "metal3", "metal4", "metal5")
GATE = ("comp", "poly2")
CONNECT = [("comp", "contact", "metal1"), ("poly2", "contact", "metal1"), ("metal1", "via1", "metal2"),
           ("metal2", "via2", "metal3"), ("metal3", "via3", "metal4"), ("metal4", "via4", "metal5")]
TOUCH = []
# device bodies that are not wires: poly2 under RES_MK (a poly resistor), and via4 on FuseTop (the MIM top
# plate) rather than on metal4; extraction subtracts them
CUT_OUT = [("poly2", "res_mk"), ("via4", "fusetop")]

RULES = {
    "comp_w": R(0.22, "DF.1a", "drm", kind="width", on="comp"),
    "comp_s": R(0.28, "DF.3a", "drm", kind="space", on="comp"),
    "lu_max": R(20.0, "DF.13/DF.14", "drm", note="LV active to well or substrate tap"),
    "ndiff_nwell_s": R(0.43, "DF.16", "drm", note="LV n-active to unrelated n-well"),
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
    "nwell_w": R(0.86, "NW.1a", "drm", kind="width", on="nwell"),
    "nwell_s": R(0.60, "NW.2a", "drm", note="same potential (the placer merges n-wells closer than this); "
                 "two separate n-wells are different potential to the deck (NW.2b 1.4), so no probe"),
    "nwell_s_diff": R(1.40, "NW.2b", "drm", kind="space", on="nwell", probe_ids=("NW.2b_LV",),
                      note="different potential"),
    "metal1_w": R(0.23, "M1.1", "drm", kind="width", on="metal1"),
    "metal1_s": R(0.23, "M1.2a", "drm", kind="space", on="metal1"),
    "metal1_s_wide": R(0.30, "M1.2b", "drm", kind="space", on="metal1", wide=10.5, note="metal wider than 10 um"),
    "metal1_area": R(0.1444, "M1.3", "drm", kind="area", on="metal1"),
    "via1": R(0.26, "V1.1", "drm", kind="exact", on="via1"),
    "via1_s": R(0.26, "V1.2a", "drm", kind="space", on="via1"),
    "via1_s_array": R(0.36, "V1.2b", "drm", kind="space", on="via1", wide=4,
                       note="arrays of 4 x 4 cuts or more (wide: cuts on a side); route via arrays, RTE-11"),
    "via1_enc": R(0.06, "V1.4a", "drm", note="V1.3c/V1.4a, the two-sided value used all round"),
    "metal2_w": R(0.28, "M2.1", "drm", kind="width", on="metal2"),
    "metal2_s": R(0.28, "M2.2a", "drm", kind="space", on="metal2"),
    "metal2_s_wide": R(0.30, "M2.2b", "drm", kind="space", on="metal2", wide=10.5),
    "metal2_area": R(0.1444, "M2.3", "drm", kind="area", on="metal2"),
    "via2": R(0.26, "V2.1", "drm", kind="exact", on="via2"),
    "via2_s": R(0.26, "V2.2a", "drm", kind="space", on="via2"),
    "via2_s_array": R(0.36, "V2.2b", "drm", kind="space", on="via2", wide=4,
                       note="arrays of 4 x 4 cuts or more (wide: cuts on a side); route via arrays, RTE-11"),
    "via2_enc": R(0.06, "V2.4a", "drm"),
    "metal3_w": R(0.28, "M3.1", "drm", kind="width", on="metal3"),
    "metal3_s": R(0.28, "M3.2a", "drm", kind="space", on="metal3"),
    "metal3_s_wide": R(0.30, "M3.2b", "drm", kind="space", on="metal3", wide=10.5),
    "metal3_area": R(0.1444, "M3.3", "drm", kind="area", on="metal3"),
    "via3": R(0.26, "V3.1", "drm", kind="exact", on="via3"),
    "via3_s": R(0.26, "V3.2a", "drm", kind="space", on="via3"),
    "via3_s_array": R(0.36, "V3.2b", "drm", kind="space", on="via3", wide=4,
                       note="arrays of 4 x 4 cuts or more (wide: cuts on a side); route via arrays, RTE-11"),
    "via3_enc": R(0.06, "V3.4a", "drm"),
    "metal4_w": R(0.28, "M4.1", "drm", kind="width", on="metal4"),
    "metal4_s": R(0.28, "M4.2a", "drm", kind="space", on="metal4"),
    "metal4_area": R(0.1444, "M4.3", "drm", kind="area", on="metal4"),
}

DEVICES = {}
MODEL_PREFIX = ""
ALLOWS_45_FET = True     # PL.7
ALLOWS_45_METAL = True

DRC_DECK = ("libs.tech/klayout/tech/drc/gf180mcu.drc", "topcell",
            {"decks": "all,-density", "variant": "D", "run_mode": "deep"})
EM_MA_PER_CUT = {}

# Simulation conditions (roadmap SIM-7), as in sky130A's table: sm141064.ngspice names its typical section
# "typical", and the design parameters come from design.ngspice, included first. 3.3 V devices at -10 / 0 / +10 %.
PVT = {
    "lib": "libs.tech/ngspice/sm141064.ngspice",
    "include": ("libs.tech/ngspice/design.ngspice",),
    "corners": {"tt": "typical", "ss": "ss", "ff": "ff", "sf": "sf", "fs": "fs"},
    "supply": (2.97, 3.3, 3.63),
    "temps": (-40.0, 27.0, 125.0),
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
