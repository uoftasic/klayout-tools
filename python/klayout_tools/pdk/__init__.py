"""One rule table per PDK for this package's generators and checks.

KLayout-free: plain data plus a few accessors. Every generator
(klayout_power_pcells, klayout_gen, klayout_centroid) and live_verify's
tier-0 check read their numbers from here; ``mapped.glayout`` exports a table
in gLayout's MappedPDK schema; ``probe`` checks the values against the PDK's
own DRC deck (tests/pdk).

    from klayout_tools import pdk as pdk_rules
    t = pdk_rules.get("sky130A")
    t.um("met1_s")              # 0.14
    t.rule("met1_s").rule       # "m1.2"
    t.layer("met1")             # (68, 20)
"""

from importlib import import_module

from ._rule import KINDS, SOURCES, R, Rule  # noqa: F401

__version__ = "1.0"
NAMES = ("sky130A", "gf180mcuD")
ROUTING_LAYERS = {"sky130A": ("li", "met1", "met2", "met3"), "gf180mcuD": ("metal1", "metal2", "metal3")}
# The generic layer names the generators and schematic.abut use (``tap``, ``licon``, ``met1``, ``via`` ...) -> each
# PDK table's own layer name
GENERIC_LAYERS = {
    "sky130A": {"tap": "tap", "nwell": "nwell", "dnwell": "dnwell", "nsdm": "nsdm", "psdm": "psdm",
                "licon": "licon", "li": "li", "mcon": "mcon", "met1": "met1", "via": "via", "met2": "met2",
                "via2": "via2", "met3": "met3", "via3": "via3", "met4": "met4", "via4": "via4", "met5": "met5"},
    "gf180mcuD": {"tap": "comp", "nwell": "nwell", "dnwell": "dnwell", "nsdm": "nplus", "psdm": "pplus",
                  "licon": "contact", "met1": "metal1", "via": "via1", "met2": "metal2", "via2": "via2",
                  "met3": "metal3", "via3": "via3", "met4": "metal4", "via4": "via4", "met5": "metal5"},
}


class Table:
    """A PDK's table: layers, rules (``Rule`` records) and device data."""

    def __init__(self, mod):
        self.mod = mod
        self.name = mod.NAME
        self.grid = mod.GRID
        self.layers = dict(mod.LAYERS)
        self.pin = dict(mod.PIN)
        self.label = dict(mod.LABEL)
        self.outline = tuple(mod.OUTLINE)                      # (layer, datatype) of a cell's outline
        self.stack = list(mod.STACK)
        self.rules = dict(mod.RULES)
        self.devices = dict(mod.DEVICES)
        self.resistors = dict(getattr(mod, "RESISTORS", {}))   # poly resistor model: ohm per square
        self.extract = getattr(mod, "EXTRACT", None)            # sheet and contact resistances (power.analysis.ron)
        self.model_prefix = mod.MODEL_PREFIX
        self.allows_45_fet = mod.ALLOWS_45_FET
        self.allows_45_metal = mod.ALLOWS_45_METAL
        self.only_90 = tuple(getattr(mod, "ONLY_90", ()))       # conductors that may not have 45 degree edges
        self.drc_deck = mod.DRC_DECK
        self.em_ma_per_cut = dict(mod.EM_MA_PER_CUT)
        self.conductors = tuple(mod.CONDUCTORS)
        self.gate = tuple(mod.GATE)
        self.connect = list(mod.CONNECT)
        self.touch = list(mod.TOUCH)
        self.cut_out = list(getattr(mod, "CUT_OUT", []))
        self.one_way = tuple(getattr(mod, "ONE_WAY", ()))  # MOS cells (patterns) with a drain unlike their source
        self.mim_top = dict(getattr(mod, "MIM_TOP", {}))   # MIM cell -> metal of its top-plate terminal
        # capacitor layer -> (bottom-plate metal, rule to that metal on another net,
        # {cut: rule to the capacitor}, growth of the bottom plate, rule for metal joined to it or None)
        self.mim_keepout = dict(getattr(mod, "MIM_KEEPOUT", {}))
        self.decap = dict(getattr(mod, "DECAP", {}))     # devices and capacitance of power.decap
        self.density = getattr(mod, "DENSITY", None)     # pattern density rules (PLT-6); None where not ported
        self.antenna = dict(getattr(mod, "ANTENNA", {}))  # antenna limits by layer (schematic.antennas)
        self.antenna_diode = getattr(mod, "ANTENNA_DIODE", None)   # diode area counted as gate, times this (None: no)
        self.pvt = getattr(mod, "PVT", None)             # simulation corners, supply, temperatures (SIM-7)
        self.stdcells = dict(getattr(mod, "STDCELLS", {}))   # standard-cell libraries by cell prefix (SCH-4)

    def rule(self, key):
        return self.rules[key]

    def um(self, key):
        return self.rules[key].value

    def nm(self, key):
        return self.rules[key].nm

    def layer(self, name):
        return self.layers[name]

    def layer_name(self, ld):
        """The table's name of a (layer, datatype), or None."""
        return next((n for n, v in self.layers.items() if v == tuple(ld)), None)

    def mim_metal(self, cell, params=None):
        """The metal of a MIM capacitor cell's top-plate terminal (``MIM_TOP``), or None; also of a cell that holds
        MIM capacitors, by the ``device`` of its ``params`` (DECAP)."""
        device = (params or {}).get("device")
        return self.mim_top.get(cell) or (self.mim_top.get(self.model_prefix + device) if device else None)

    def allows_45(self, metal):
        """Whether wires on a routing metal may have 45 degree edges."""
        return self.allows_45_metal and metal not in self.only_90

    def width_space(self, layer):
        """(min width, min space) in um of a layer, from its ``<layer>_w`` /
        ``<layer>_s`` rules, or the cut size for a cut layer."""
        w = self.rules.get(layer + "_w") or self.rules.get(layer)
        s = self.rules.get(layer + "_s")
        return (w.value if w else None, s.value if s else None)

    def probed(self):
        """{key: Rule} of the rules a probe can check."""
        return {k: r for k, r in self.rules.items() if r.kind}

    def __repr__(self):
        return "<pdk_rules.Table %s: %d layers, %d rules>" % (self.name, len(self.layers), len(self.rules))


_CACHE = {}


def get(pdk):
    """The Table of a PDK; KeyError if there is none."""
    if pdk not in NAMES:
        raise KeyError("no rule table for PDK %r (have: %s)" % (pdk, ", ".join(NAMES)))
    if pdk not in _CACHE:
        _CACHE[pdk] = Table(import_module("." + pdk, __name__))
    return _CACHE[pdk]


def tables():
    return {n: get(n) for n in NAMES}
