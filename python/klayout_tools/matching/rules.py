"""Spacing rules the placer needs, per PDK: layer -> (space_um, mode).

mode "keep": shapes of neighbouring unit cells must stay at least
    ``space`` apart (conductors, diffusion, cuts: merging them would short
    devices). The auto pitch is chosen for these layers.
mode "merge": shapes of neighbours may touch, so gaps narrower than
    ``space`` are filled in (wells, implants, threshold and thick-oxide
    layers: same layer, same potential or no electrical meaning).

The values come from the shared table ``pdk_rules``, which cites each rule.
"""

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import overlays

# (layer name in the PDK table, its spacing rule key, mode), per PDK. Metals use
# their wide-metal spacing, which is conservative for unit cells.
_SPACING = {
    "sky130A": [
        ("diff", "diff_s", "keep"), ("tap", "tap_s", "keep"), ("poly", "poly_s", "keep"),
        ("licon", "licon_s", "keep"), ("li", "li_s", "keep"), ("mcon", "mcon_s", "keep"),
        ("met1", "met1_s_wide", "keep"), ("via", "via_s", "keep"), ("met2", "met2_s_wide", "keep"),
        ("via2", "via2_s", "keep"), ("met3", "met3_s_wide", "keep"), ("via3", "via3_s", "keep"),
        ("met4", "met4_s_wide", "keep"), ("via4", "via4_s", "keep"), ("met5", "met5_s", "keep"),
        ("nwell", "nwell_s", "merge"), ("dnwell", "dnwell_s", "merge"), ("nsdm", "nsdm_s", "merge"),
        ("psdm", "psdm_s", "merge"), ("npc", "npc_s", "merge"), ("lvtn", "lvtn_s", "merge"),
        ("hvtp", "hvtp_s", "merge"), ("hvi", "hvi_s", "merge"), ("hvntm", "hvntm_s", "merge"),
        ("rpm", "rpm_s", "merge"), ("urpm", "urpm_s", "merge"), ("capm", "capm_s", "keep"),
        ("cap2m", "cap2m_s", "keep"),
    ],
    "gf180mcuD": [
        ("comp", "comp_s", "keep"), ("poly2", "poly2_s", "keep"), ("contact", "contact_s", "keep"),
        ("metal1", "metal1_s_wide", "keep"), ("via1", "via1_s", "keep"), ("metal2", "metal2_s_wide", "keep"),
        ("via2", "via2_s", "keep"), ("metal3", "metal3_s_wide", "keep"),
        ("nwell", "nwell_s", "merge"), ("nplus", "nplus_s", "merge"), ("pplus", "pplus_s", "merge"),
        ("dualgate", "dualgate_s", "merge"),
        # a poly resistor's salicide block (kept apart: Magic reads SAB over Poly2 as part of the device) and its
        # RESISTOR marker (HRES.1 merges markers closer than its spacing)
        ("sab", "sab_s", "keep"), ("resistor", "resistor_s", "merge"),
    ],
}


def _spacing(t):
    return {t.layer(name): (t.um(key), mode) for name, key, mode in _SPACING[t.name]}


def _mim_roles(t, cap, bot, top, bcut, tcut, trunk, dcut, dmet, rules):
    """A MIM unit's layers by role, for ``cap_router``'s common-top-plate routing: the cap layer, the bottom-plate
    metal and the metal the top plate is contacted on, the cut between them under the bottom-plate strip, the
    cut from the top-plate metal up to the trunk metal (None: the trunk is the top-plate metal itself), and the
    cut and metal under the bottom plates. ``rules``: role value -> the PDK table's rule key; widths, spacings
    and cut sizes come from the layer names."""
    out = {"r_cap": t.layer(cap), "r_bot": t.layer(bot), "r_top": t.layer(top), "r_bcut": t.layer(bcut),
           "r_tcut": t.layer(tcut) if tcut else None, "r_trunk": t.layer(trunk), "r_dcut": t.layer(dcut),
           "r_dmet": t.layer(dmet),
           "r_trunk_pin": t.pin[trunk], "r_trunk_label": t.label[trunk], "r_bot_pin": t.pin[bot],
           "r_bot_label": t.label[bot],
           "top_w": t.um(top + "_w"), "trunk_w": t.um(trunk + "_w"), "trunk_s": t.um(trunk + "_s"),
           "dcut": t.um(dcut), "dcut_s": t.um(dcut + "_s"), "dmet_w": t.um(dmet + "_w"),
           "dmet_s": t.um(dmet + "_s"), "bot_w": t.um(bot + "_w"), "bot_s": t.um(bot + "_s"),
           "bot_area": t.um(bot + "_area")}
    if tcut:
        out.update({"tcut": t.um(tcut), "tcut_s": t.um(tcut + "_s")})
    out.update({k: t.um(v) for k, v in rules.items()})
    return out


_S = pdk_rules.get("sky130A")
SKY130A = {
    "grid": _S.grid,
    # where the device-name labels go: an overlay layer (core.overlays.UNIT_LABEL, 255/30) that no deck or
    # extraction reads, so the texts can't become net names, and Save tapeout GDS leaves out
    "label_layer": overlays.UNIT_LABEL,
    "layers": _spacing(_S),
    # a MIM cap's bottom plate needs more space than plain metal:
    # cap layer present in the unit -> (metal, its spacing then)
    "bottom_plates": {_S.layer("capm"): (_S.layer("met3"), _S.um("capm_bottom_s")),
                      _S.layer("cap2m"): (_S.layer("met4"), _S.um("cap2m_bottom_s"))},
    # the router's metal stack (um): via1 on met1 pins, met2 row tracks,
    # via2 to met3 trunks. enc = all sides, enc2 = the larger enclosure on
    # two opposite sides. The track widths (met2_w, met3_w) and the trunk
    # margin are the router's choices, wider than the minimum.
    "route": {
        "met1": _S.layer("met1"), "via1": _S.layer("via"), "met2": _S.layer("met2"), "via2": _S.layer("via2"),
        "met3": _S.layer("met3"), "met3_label": _S.label["met3"], "met3_pin": _S.pin["met3"],
        "diff": _S.layer("diff"), "poly": _S.layer("poly"),
        "pin_labels": [_S.label["li"], _S.label["met1"]],
        "via1_size": _S.um("via"), "via1_m1_enc": _S.um("via_enc"), "via1_m1_enc2": _S.um("via_enc1"),
        "met2_w": 0.30, "met2_s": _S.um("met2_s"),
        "via2_size": _S.um("via2"), "via2_m2_enc2": _S.um("via2_enc_lo"),
        "met3_w": 0.40, "met3_s": _S.um("met3_s"),
        "trunk_margin": 0.50,
    },
    # MIM capacitor routing (matching.cap_router): met3 bottom-plate sheet, met5 trunks with via4 onto the
    # met4 top-plate contacts, met4 buses above the array; or, with a common top plate, one met5 trunk per channel
    # and a met5 bus above, met2 bottom-plate trunks under the units and met3 buses below
    "mim": {
        "capm": _S.layer("capm"), "met3": _S.layer("met3"), "via3_layer": _S.layer("via3"), "met4": _S.layer("met4"),
        "via4_layer": _S.layer("via4"), "met5": _S.layer("met5"),
        "met2": _S.layer("met2"), "via2_layer": _S.layer("via2"),
        "met3_pin": _S.pin["met3"], "met3_label": _S.label["met3"],
        "met4_pin": _S.pin["met4"], "met4_label": _S.label["met4"],
        "met5_pin": _S.pin["met5"], "met5_label": _S.label["met5"],
        **{k: _S.um(k) for k in ("via3", "via3_s", "via3_enc_lo", "via3_enc_hi", "met4_w", "met4_s_wide", "via4",
                                 "via4_s", "via4_enc_lo", "via4_enc_hi", "met5_w", "met5_s", "met2_w", "met2_s",
                                 "via2", "via2_s", "via2_enc_hi", "via2_enc_side", "met3_w", "met3_s",
                                 "capm_via2_s", "capm_met3_s", "capm_bottom_s")},
        "bus_margin": 1.0, "plate_clear": 0.1, "tab_overlap": 0.5,
        **_mim_roles(_S, cap="capm", bot="met3", top="met4", bcut="via3", tcut="via4", trunk="met5", dcut="via2",
                     dmet="met2", rules={"tcut_enc_lo": "via4_enc_lo", "tcut_enc_hi": "via4_enc_hi",
                                         "top_s": "met4_s_wide", "dcut_enc_bot": "via2_enc_hi",
                                         "dcut_enc_side": "via2_enc_side", "cap_dcut_s": "capm_via2_s",
                                         "cap_bot_s": "capm_met3_s", "plate_bottom_s": "capm_bottom_s"}),
    },
    # cap_mim_m3_2: bottom plate on met4, top plate contacted on met5, the top metal. The top plates' tabs, trunks
    # and bus are met5 itself (no metal above), so only the common-top-plate topology (one net on met5)
    "mim_m4": {
        "metal5_top": True, "bus_margin": 1.0, "plate_clear": 0.1, "tab_overlap": 0.5,
        **_mim_roles(_S, cap="cap2m", bot="met4", top="met5", bcut="via4", tcut=None, trunk="met5", dcut="via3",
                     dmet="met3", rules={"top_s": "met5_s", "dcut_enc_bot": "via3_enc_hi",
                                         "dcut_enc_side": "via3_enc_lo", "cap_dcut_s": "cap2m_via3_s",
                                         "cap_bot_s": "cap2m_met4_s", "plate_bottom_s": "cap2m_bottom_s"}),
    },
    # implants that must not overlap each other after filling
    "exclusive": [(_S.layer("nsdm"), _S.layer("psdm"))],
}

_G = pdk_rules.get("gf180mcuD")
GF180MCUD = {
    "grid": _G.grid,
    "label_layer": overlays.UNIT_LABEL,
    "layers": _spacing(_G),
    "bottom_plates": {_G.layer("fusetop"): (_G.layer("metal4"), _G.um("fusetop_bottom_s"))},
    # cap_mim_2p0fF (MIM option B): bottom plate on metal4, top plate contacted on metal5, the top metal: as
    # sky130A's cap_mim_m3_2, common top plate only
    "mim": {
        "metal5_top": True, "bus_margin": 1.0, "plate_clear": 0.1, "tab_overlap": 0.5,
        **_mim_roles(_G, cap="fusetop", bot="metal4", top="metal5", bcut="via4", tcut=None, trunk="metal5",
                     dcut="via3", dmet="metal3",
                     rules={"top_s": "metal5_s", "dcut_enc_bot": "via3_enc", "dcut_enc_side": "via3_enc",
                            "cap_dcut_s": "fusetop_via3_s", "cap_bot_s": "fusetop_met4_s",
                            "plate_bottom_s": "fusetop_bottom_s"}),
    },
    "exclusive": [(_G.layer("nplus"), _G.layer("pplus"))],
}

PDKS = {"sky130A": SKY130A, "gf180mcuD": GF180MCUD}

# which PDK a unit-cell library belongs to
LIBRARY_PDK = {"sky130_magic": "sky130A", "gf180mcu_magic": "gf180mcuD", "sg13g2_magic": "ihp-sg13g2",
               "sg13cmos5l_magic": "ihp-sg13cmos5l"}


def for_library(lib):
    """The rule table for a unit-cell library, or None if there is none yet
    (then the gaps must be given)."""
    return PDKS.get(LIBRARY_PDK.get(lib, ""))
