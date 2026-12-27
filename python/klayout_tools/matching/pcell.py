"""The ``centroid`` KLayout library: ``CC_ARRAY``, a common-centroid array
of unit cells from a ``*_magic`` library (klayout-magic-pcells).

The pattern comes from pattern.py (common centroid checked exactly before
anything is drawn), the placement from placer.py. The form shows the
letter grid and a one-line report; values that can't be drawn put an
error icon on the parameter to blame and draw a 1 x 1 um box with a
``CC_ERROR`` text on 255/0, like HW_FET.
"""

import functools
import logging

import klayout.db as db
from klayout_tools.core import overlays

from . import rules as rules_mod
from .metrics import evaluate, summary_line
from .pattern import DUMMY, STYLES, PatternError, build, parse_devices
from .placer import place
from .variation import QUANTITIES, mismatch_lines, parse_variation

log = logging.getLogger("klayout_centroid")

LIBRARY_NAME = "sky130_tools"     # the default PDK's; klayout_tools.libraries has one per PDK
PCELL_NAME = "CC_ARRAY"
DUMMY_CHOICES = (("full ring of dummy units", "ring"), ("dummy columns left and right", "edge"),
                 ("none (only the grid's own . cells)", "none"))
EDITABLE = ("unit", "unit_params", "devices", "style", "rows", "cols", "override", "centroid", "dummies",
            "gap_x", "gap_y", "seed", "labels", "route", "source", "dummy_tie", "variation", "array_ring", "trunks",
            "share", "overlap_guards", "guard_met1", "gate", "diode")
ROUTE_CHOICES = (("no routing (place only)", "none"),
                 ("met2 row tracks + met3 trunks (MOS units)", "tracks"),
                 ("common bottom plate + met5 top-plate trunks (MIM units)", "mim"),
                 ("common top plate + per-device bottom plates, for a capacitor DAC (MIM units)", "mim_top"),
                 ("poly resistor units in series per device", "res_series"),
                 ("poly resistor units in parallel per device", "res_parallel"))
RESISTOR_ROUTES = ("res_series", "res_parallel")
CENTROID_CHOICES = (("nearest when exact is impossible, with a warning", "near"),
                    ("exact only: refuse otherwise", "exact"))
SOURCE_CHOICES = (("common source (pin S)", "common"), ("a source per device (pins <dev>_S)", "separate"))
GATE_CHOICES = (("a gate pin per device (pins <dev>_G)", "separate"), ("one common gate (pin G)", "common"))
# Connection presets: what picking one fills into Sources, Gates, Diode-connected and Dummies. "first" is the
# first device of the Devices field (the reference of a mirror).
CONNECTION_CHOICES = (("custom (set the fields below)", "custom"),
                      ("diff pair / common source: shared source, a gate pin per device", "pair"),
                      ("current mirror: shared source and gate, first device diode-connected", "mirror"),
                      ("common gate / cascode: shared gate, a source per device", "cascode"),
                      ("diode-connected devices: a source per device, each gate on its drain", "diodes"))
CONNECTION_PRESETS = {"pair": ("common", "separate", False, "S"), "mirror": ("common", "common", True, "S"),
                      "cascode": ("separate", "common", False, "DUM"), "diodes": ("separate", "separate", True, "DUM")}
TIE_CHOICES = (("dummies off, tied to the source", "S"), ("dummies off, on their own pin DUM", "DUM"))
TRUNK_CHOICES = (("left of the array", "left"), ("over the units (no extra area)", "over"),
                 ("left of the array, guard ring round the units only", "beside"))
SHARE_CHOICES = (("no: each unit its own diffusion", "none"),
                 ("sources shared between neighbours in a row (MOS, common source)", "source"))
RING_CHOICES = (("none", "none"), ("p-tap for n-type units, n-tap for p-type (auto)", "auto"), ("p-tap", "ptap"),
                ("n-tap", "ntap"))
RING_CLEARANCE = 0.4        # um from the array (units and routing) to the ring


FAMILY_ORDER = ("mos", "mim_cap", "varactor", "res", "diode", "fixed", "photodiode")
FAMILY_LABEL = {"mos": "MOS", "mim_cap": "MIM cap", "varactor": "varactor", "res": "resistor", "diode": "diode",
                "fixed": "fixed cell", "photodiode": "photodiode"}
# the parameters offered in the unit-parameter field when a unit is picked
SIZE_PARAMS = ("w", "l", "nf", "nx", "ny", "guard")
DEFAULT_UNIT = "sky130_magic/sky130_fd_pr__nfet_01v8"
DEFAULT_UNIT_PARAMS = "w=1 l=0.5 nf=2 guard=1"
GF180_UNIT = "gf180mcu_magic/nfet_03v3"
GF180_UNIT_PARAMS = "w=5 l=1 nf=2 guard=1"
LAST_UNIT = "last_unit"

# value -> (label, suggested unit parameters); filled by unit_catalog()
_catalog = {}


def _manifest(pdk):
    import json
    import os
    try:
        import klayout_magic_pcells
        path = os.path.join(os.path.dirname(klayout_magic_pcells.__file__), "data", "manifest-%s.json" % pdk)
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def unit_catalog(libs=None):
    """[(label, value)] for the unit dropdown: the devices (not the
    box-paint generators) of the ``*_magic`` libraries that are registered,
    or of every PDK with a manifest if none is. value = "<library>/<pcell>"."""
    if libs is None:
        libs = [lib for lib in rules_mod.LIBRARY_PDK if db.Library.library_by_name(lib) is not None]
        if not libs:
            libs = list(rules_mod.LIBRARY_PDK)
    rows = []
    for lib in libs:
        man = _manifest(rules_mod.LIBRARY_PDK[lib])
        if not man:
            continue
        for d in man.get("devices", []):
            name, fam = d["name"], d.get("family", "")
            short = name.split("__", 1)[1] if "__" in name else name
            label = "%s: %s" % (FAMILY_LABEL.get(fam, fam or "device"), short)
            if len(libs) > 1:
                label = "%s %s" % (rules_mod.LIBRARY_PDK[lib], label)
            defaults = dict((k, v) for k, v in (d.get("defaults") or []))
            if fam == "mos" and "w" in defaults and "l" in defaults:
                # Magic's minimum-size defaults break m1.6 (met1 area) on their own
                # and match poorly: offer a matching-sized unit instead
                defaults["w"] = max(float(defaults["w"]), 1.0)
                defaults["l"] = max(float(defaults["l"]), 0.5)
                if "nf" in defaults:
                    defaults["nf"] = max(int(float(defaults["nf"])), 2)
            sugg = " ".join("%s=%s" % (k, _num(defaults[k])) for k in SIZE_PARAMS if k in defaults)
            value = "%s/%s" % (lib, name)
            fo = FAMILY_ORDER.index(fam) if fam in FAMILY_ORDER else len(FAMILY_ORDER)
            rows.append(((libs.index(lib), fo, short), label, value, sugg))
    rows.sort()
    # one table for every PDK's library: registering one PDK's CC_ARRAY must not drop another's suggestions
    for _, label, value, sugg in rows:
        _catalog[value] = (label, sugg)
    for unit, params in ((DEFAULT_UNIT, DEFAULT_UNIT_PARAMS), (GF180_UNIT, GF180_UNIT_PARAMS)):
        if unit in _catalog:
            _catalog[unit] = (_catalog[unit][0], params)
    return [(label, value) for _, label, value, _ in rows]


def _num(v):
    try:
        f = float(v)
        return ("%g" % f) if f != int(f) or "." in str(v) else str(int(f))
    except (TypeError, ValueError):
        return str(v)


def suggested_params(value):
    """The unit-parameter text offered when ``value`` is picked."""
    if not _catalog:
        unit_catalog()
    return _catalog.get(value, ("", ""))[1]


def _fits(value, text):
    """True if every name in ``text`` is a parameter of the unit ``value``
    (True too when the unit's library isn't registered: nothing to check)."""
    lib_name, name = split_unit(value)
    lib = db.Library.library_by_name(lib_name)
    decl = lib.layout().pcell_declaration(name) if lib is not None else None
    if decl is None:
        return True
    try:
        parse_unit_params(text, decl)
        return True
    except PatternError:
        return False


def params_for_new_unit(unit, last, text):
    """The unit-parameter text after the unit changed from ``last`` to
    ``unit``: the new unit's suggestion when ``text`` is still the old
    unit's suggestion (or empty, or doesn't fit the new unit); else
    ``text`` as typed."""
    sugg = suggested_params(unit)
    if not sugg:
        return text
    old = suggested_params(last)
    if not text.strip() or " ".join(text.split()) == " ".join(old.split()) or not _fits(unit, text):
        return sugg
    return text


def split_unit(value):
    """(library, pcell) of a dropdown value. A bare PCell name is looked up
    in the registered *_magic libraries."""
    value = (value or "").strip()
    if "/" in value:
        lib, name = value.split("/", 1)
        return lib, name
    for lib in rules_mod.LIBRARY_PDK:
        L = db.Library.library_by_name(lib)
        if L is not None and L.layout().pcell_declaration(value) is not None:
            return lib, value
    return "sky130_magic", value


def _msg(level, text):
    try:
        from klayout_magic_pcells import _kl
        getattr(_kl, level)(text)
    except Exception:
        getattr(log, "warning" if level == "warn" else level)(text)


def parse_unit_params(text, decl):
    """{name: value} from "w=1 l=0.5 nf=2", typed after the unit PCell's
    declaration ``decl``."""
    types = {p.name: p.type for p in decl.get_parameters()} if decl else {}
    out = {}
    for tok in (text or "").replace(",", " ").split():
        if "=" not in tok:
            raise PatternError("unit parameter %r is not name=value" % tok, "unit_params")
        k, v = tok.split("=", 1)
        k = k.strip()
        if decl and k not in types:
            if k.lower() == "area" or k.lower() in QUANTITIES:
                raise PatternError(f"Enter {k} under Mismatch inputs.", "unit_params")
            raise PatternError("the unit cell has no parameter %r" % k, "unit_params")
        t = types.get(k)
        try:
            if t == db.PCellParameterDeclaration.TypeInt:
                out[k] = int(float(v))
            elif t == db.PCellParameterDeclaration.TypeDouble:
                out[k] = float(v)
            elif t == db.PCellParameterDeclaration.TypeBoolean:
                out[k] = v.lower() in ("1", "true", "yes", "on")
            else:
                out[k] = v
        except ValueError:
            raise PatternError("unit parameter %s=%s: not a number" % (k, v), "unit_params")
    return out


@functools.lru_cache(maxsize=256)
def _pattern(devices, rows, cols, style, override, seed, aspect, centroid="near"):
    return build(devices, rows, cols, style, aspect=aspect, seed=seed, override=override or None,
                 centroid=centroid)


def pattern_of(v, aspect=1.0):
    devs = tuple(parse_devices(v["devices"]))
    if v["rows"] < 0 or v["cols"] < 0:
        raise PatternError("rows and cols: 0 (auto) or more", "rows")
    return _pattern(devs, int(v["rows"]), int(v["cols"]), v["style"], (v["override"] or "").strip(),
                    int(v["seed"]), round(aspect, 3), v.get("centroid") or "near")


def _unit_parameters(unit_value, unit_params):
    lib_name, name = split_unit(unit_value)
    lib = db.Library.library_by_name(lib_name)
    if lib is None:
        raise PatternError("library %s is not registered (is klayout-magic-pcells installed, "
                           "and its PDK in KMP_PDKS?)" % lib_name, "unit")
    decl = lib.layout().pcell_declaration(name)
    if decl is None:
        raise PatternError("library %s has no PCell %s" % (lib_name, name), "unit")
    return lib_name, name, parse_unit_params(unit_params, decl)


def _check_placement_inputs(v):
    lib_name, _, _ = _unit_parameters(v["unit"], v["unit_params"])
    rules = rules_mod.for_library(lib_name)
    _check_guard_options(v, rules)
    for gap in ("gap_x", "gap_y"):
        if rules is None and v[gap] <= 0:
            raise PatternError("Give positive gap x and gap y for this unit's PDK.", gap)
    routing = v["route"]
    if routing in RESISTOR_ROUTES:
        _check_resistor_inputs(v, lib_name)
    elif routing == "tracks" and not (rules and "route" in rules):
        raise PatternError("MOS track routing requires a sky130A unit.", "route")
    elif routing == "tracks":
        from .router import check_connections
        check_connections({n for n, _ in parse_devices(v["devices"])}, v.get("source", "common"),
                          v.get("gate", "separate"), tuple(diode_names(v.get("diode"))))
    elif routing in ("mim", "mim_top") and not (rules and "mim" in rules):
        raise PatternError("MIM routing requires a sky130A or gf180mcuD unit.", "route")


def _check_resistor_inputs(v, lib_name):
    if rules_mod.LIBRARY_PDK.get(lib_name) not in ("sky130A", "gf180mcuD"):
        raise PatternError("Resistor routing requires a sky130A or gf180mcuD unit.", "unit")
    if v.get("share", "none") != "none":
        raise PatternError("Resistor routing needs separate units.", "share")
    if v.get("array_ring", "none") != "none":
        raise PatternError("Resistor routing connects the unit guards to B. Set the array guard ring to none.",
                           "array_ring")
    if v.get("trunks", "left") != "left":
        raise PatternError("Resistor routing uses trunks left of the array.", "trunks")


def apply_connection(preset, devices, dummy_tie="S"):
    """(source, gate, diode, dummy_tie) that a connection preset stands for. The diode-connected device of a
    mirror is the first of the Devices field; "diodes" connects every device."""
    source, gate, diode, tie = CONNECTION_PRESETS[preset]
    try:
        names = [n for n, _ in parse_devices(devices)]
    except PatternError:
        names = ["A"]
    picked = (" ".join(names) if gate == "separate" else names[0]) if diode else ""
    return source, gate, picked, tie


def diode_names(text):
    """The device letters in a Diode-connected field ("A B", "A,B")."""
    names = text.replace(",", " ").split() if isinstance(text, str) else text or ()
    return list(dict.fromkeys(names))


def _check_guard_options(v, rules):
    if v.get("guard_met1") and rules is None:
        raise PatternError("Metal1 over the individual guards requires sky130A or gf180mcuD units.", "guard_met1")
    if not v.get("overlap_guards"):
        return
    if rules is None:
        raise PatternError("Guard-ring overlap requires sky130A or gf180mcuD units.", "overlap_guards")
    if v.get("route") in ("mim", "mim_top"):
        raise PatternError("MIM routing needs separate channels between the units.", "overlap_guards")
    if v.get("share", "none") != "none":
        raise PatternError("Guard-ring overlap needs separate device diffusion.", "overlap_guards")


class CCArrayPCell(db.PCellDeclarationHelper):
    """Common-centroid array of unit cells, with dummies."""

    def __init__(self, pdk=None):
        """``pdk``: offer the unit cells of that PDK's ``*_magic`` library only (one CC_ARRAY per PDK library);
        None: every PDK's."""
        super().__init__()
        libs = [lib for lib, p in rules_mod.LIBRARY_PDK.items() if p == pdk] if pdk else None
        choices = unit_catalog(libs)
        if not choices:
            choices = [("nfet_01v8 (sky130_magic)", DEFAULT_UNIT)]
        available = {value for _, value in choices}
        unit = next((u for u in (DEFAULT_UNIT, GF180_UNIT) if u in available), choices[0][1])
        params = suggested_params(unit)
        self.param("unit", self.TypeString, "Unit cell", default=unit, choices=choices)
        self.param("unit_params", self.TypeString, "Unit parameters (name=value ...; filled in when a unit is picked)",
                   default=params)
        self.param("devices", self.TypeString, "Devices (A:4,B:4 or a ratio 1:2:4:8)", default="A:4,B:4")
        self.param("style", self.TypeString, "Pattern style", default="optimized",
                   choices=[(s, s) for s in STYLES])
        self.param("rows", self.TypeInt, "Rows (0 = auto)", default=0)
        self.param("cols", self.TypeInt, "Columns (0 = auto)", default=0)
        self.param("override", self.TypeString, "Pattern override (ABBA/BAAB; . = dummy)", default="")
        self.param("centroid", self.TypeString, "Common centroid", default="near", choices=list(CENTROID_CHOICES))
        self.param("dummies", self.TypeString, "Dummies", default="ring",
                   choices=[c for c in DUMMY_CHOICES])
        self.param("gap_x", self.TypeDouble, "Gap x between units (0 = DRC minimum)", default=0.0, unit="um")
        self.param("gap_y", self.TypeDouble, "Gap y between units (0 = DRC minimum)", default=0.0, unit="um")
        self.param("overlap_guards", self.TypeBoolean, "Overlap individual guard rings on axes with zero gap",
                   default=False)
        self.param("guard_met1", self.TypeBoolean, "Metal1 over individual guard rings", default=False)
        self.param("seed", self.TypeInt, "Seed (optimized style)", default=1)
        self.param("route", self.TypeString, "Routing", default="none", choices=list(ROUTE_CHOICES))
        self.param("source", self.TypeString, "Sources (routing)", default="common", choices=list(SOURCE_CHOICES))
        self.param("connection", self.TypeString, "Connections preset (fills the three fields below)", default="custom",
                   choices=list(CONNECTION_CHOICES))
        self.param("gate", self.TypeString, "Gates (routing)", default="separate", choices=list(GATE_CHOICES))
        self.param("diode", self.TypeString, "Diode-connected devices (gate on own drain, e.g. A)", default="")
        self.param("dummy_tie", self.TypeString, "Dummies (routing)", default="S", choices=list(TIE_CHOICES))
        self.param("trunks", self.TypeString, "Trunks (routing)", default="left", choices=list(TRUNK_CHOICES))
        self.param("share", self.TypeString, "Diffusion between units", default="none",
                   choices=list(SHARE_CHOICES))
        self.param("array_ring", self.TypeString, "Guard ring around the array (pin B)", default="none",
                   choices=list(RING_CHOICES))
        self.param("labels", self.TypeBoolean, "Label each unit with its device (text only, on a layer "
                   "no extraction reads)", default=True)
        self.param(LAST_UNIT, self.TypeString, "Unit the parameters were filled in for", default=unit,
                   hidden=True)
        self.param("grid", self.TypeString, "Pattern", default="", readonly=True)
        self.param("info", self.TypeString, "Report", default="", readonly=True)
        self.param("variation", self.TypeString, "Mismatch inputs (optional, e.g. area=1 avt=3 abeta=1)",
                   default="")
        self.param("variation_info", self.TypeString, "Independent local mismatch by pair (1 sigma)",
                   default="", readonly=True)

    def _values(self, states=None):
        if states is not None:
            return {n: states.parameter(n).value for n in EDITABLE}
        return {n: getattr(self, n) for n in EDITABLE}

    def display_text_impl(self):
        return "CC_ARRAY(%s %s %s)" % (self.devices, self.style, split_unit(self.unit)[1])

    def coerce_parameters_impl(self):
        # A new unit picked in the form: offer its parameters. (KLayout's form
        # ignores values set in callback_impl, so this happens here.)
        unit, last = self.unit, getattr(self, LAST_UNIT)
        if unit != last:
            self.unit_params = params_for_new_unit(unit, last, self.unit_params)
            setattr(self, LAST_UNIT, unit)
        if self.connection != "custom":
            self.source, self.gate, self.diode, self.dummy_tie = apply_connection(
                self.connection, self.devices, self.dummy_tie)
            self.connection = "custom"
        self.variation_info = ""
        values = self._values()
        try:
            p = pattern_of(values)
            self.grid = " / ".join(p.grid)
            self.info = summary_line(evaluate(p))
            if p.notes:
                self.info += "  |  warning: " + "; ".join(p.notes)
        except Exception as e:
            self.grid = ""
            self.info = "not drawn: %s" % e
            return
        try:
            self.variation_info = "  |  ".join(mismatch_lines(p.devices, parse_variation(self.variation)))
        except ValueError as e:
            self.variation_info = str(e)
        try:
            _check_placement_inputs(values)
        except PatternError as e:
            self.info = "not drawn: %s" % e

    def callback_impl(self, name):
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in EDITABLE:
            st = states.parameter(n)
            st.icon = db.PCellParameterState.NoIcon
            st.tooltip = ""
        try:
            parse_variation(states.parameter("variation").value)
        except ValueError as e:
            st = states.parameter("variation")
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        try:
            values = self._values(states)
            pattern_of(values)
            _check_placement_inputs(values)
        except PatternError as e:
            st = states.parameter(e.param if e.param in EDITABLE else "devices")
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)

    def _unit_cell(self):
        return unit_cell(self.layout, self.unit, self.unit_params)

    def produce_impl(self):
        try:
            draw(self.layout, self.cell, self._values())
        except Exception as e:
            _msg("error", "%s %s: not drawn: %s" % (LIBRARY_NAME, PCELL_NAME, e))
            try:
                self.cell.clear_insts()
                self.cell.clear_shapes()
            except Exception:
                pass
            li = self.layout.layer(*overlays.PCELL_ERROR)
            self.cell.shapes(li).insert(db.DBox(-0.5, -0.5, 0.5, 0.5))
            self.cell.shapes(li).insert(db.DText(error_text(e), db.DTrans()))


ERROR_LINE = 60            # characters per line of the error text drawn in the cell


def error_text(e):
    """The text a CC_ARRAY that can't be drawn shows in the layout: ``CC_ERROR CC_ARRAY:``, then the reason
    wrapped at ERROR_LINE characters, so it reads in the view instead of running off as one long line."""
    import textwrap
    reason = " ".join(str(e).split())[:600]
    return "\n".join(["CC_ERROR %s:" % PCELL_NAME] + textwrap.wrap(reason, ERROR_LINE))


def unit_cell(layout, unit_value, unit_params):
    """(unit cell variant in ``layout``, library name)."""
    lib_name, name, params = _unit_parameters(unit_value, unit_params)
    cell = layout.create_cell(name, lib_name, params)
    if cell is None:
        raise PatternError("could not create %s %s" % (lib_name, name), "unit")
    return cell, lib_name


def draw(layout, cell, v):
    """Place (and route) a CC_ARRAY into ``cell`` from the parameter values
    ``v`` (the EDITABLE names). Returns {"pattern", "placement", "route",
    "unit", "unit_params"}; raises on values that can't be drawn."""
    unit, lib_name = unit_cell(layout, v["unit"], v["unit_params"])
    bb = unit.dbbox()
    aspect = (bb.width() / bb.height()) if bb.height() > 0 else 1.0
    p = pattern_of(v, aspect)
    rules = rules_mod.for_library(lib_name)
    _check_guard_options(v, rules)
    pitch_x = _shared_pitch(layout, unit, v, rules) if v.get("share", "none") == "source" else None
    pitch_y = None
    if v.get("route", "none") in ("mim", "mim_top"):
        pitch_x = _mim_pitch(layout, unit, v, p, rules)
    gap_x, gap_y = v["gap_x"], v["gap_y"]
    resistor = v.get("route") in RESISTOR_ROUTES
    overlap_y = gap_y <= 0 and not resistor  # routed resistor rows need space for their buses
    if v.get("overlap_guards") and (gap_x <= 0 or overlap_y):
        from .guards import pitches
        pitch_x, pitch_y = pitches(layout, unit, rules_mod.LIBRARY_PDK[lib_name], rules, gap_x <= 0, overlap_y)
    if resistor:
        from . import res_router
        from .placer import auto_gaps, ring_cells
        _check_resistor_inputs(v, lib_name)
        _, columns, _, _ = ring_cells(len(p.grid), len(p.grid[0]), v["dummies"])
        pdk = rules_mod.LIBRARY_PDK[lib_name]
        auto_x, auto_y = auto_gaps(layout, unit, rules)
        column_gap = max(gap_x, auto_x) if pitch_x is None else pitch_x - bb.width()
        gap_x, route_y = res_router.minimum_gaps(layout, unit, pdk, columns, column_gap)
        if pitch_x is not None and gap_x > column_gap + 1e-9:
            raise PatternError("Overlapping guard rings leaves too little room for the resistor routing.",
                               "overlap_guards")
        gap_y = max(gap_y, auto_y, route_y)
    info = place(layout, cell, unit, p.grid, gap_x, gap_y, v["dummies"], rules, labels=v["labels"],
                 pitch_x=pitch_x, pitch_y=pitch_y, shared=False if v.get("overlap_guards") else None)
    rinfo = None
    trunks = v.get("trunks", "left")
    routed = v.get("route", "none") != "none"
    ring = None
    left_of = None
    if routed and trunks == "beside":
        # the ring round the units first, then the trunks left of it: the row tracks cross it on met2
        if v.get("array_ring", "none") in (None, "", "none"):
            raise PatternError("trunks beside a guard ring round the units need a guard ring (array_ring)",
                               "array_ring")
        ring, left_of = _array_ring(layout, cell, v["array_ring"], split_unit(v["unit"])[1], lib_name,
                                    extent=True)
    if resistor:
        rinfo = res_router.route(layout, cell, unit, info["units"], pdk, v["route"] == "res_series",
                                 v.get("dummy_tie", "S"))
    elif routed and v["route"] in ("mim", "mim_top"):
        from . import cap_router
        rinfo = cap_router.route(layout, cell, unit, info["units"], rules, v.get("dummy_tie", "S"),
                                 "top" if v["route"] == "mim_top" else "bottom")
    elif routed:
        from .router import route
        rinfo = route(layout, cell, unit, info["units"], rules, v.get("source", "common"), v.get("dummy_tie", "S"),
                      "left" if trunks == "beside" else trunks, left_of=left_of,
                      ends="S" if v.get("share", "none") == "source" else None,
                      gate=v.get("gate", "separate"), diode=tuple(diode_names(v.get("diode"))))
    if v.get("guard_met1"):
        from .guards import add_met1
        add_met1(layout, cell, unit, info["units"], rules_mod.LIBRARY_PDK[lib_name])
    if ring is None:
        ring = _array_ring(layout, cell, v.get("array_ring", "none"), split_unit(v["unit"])[1], lib_name)
    return {"pattern": p, "placement": info, "route": rinfo, "unit": unit, "lib": lib_name, "ring": ring}


def _shared_pitch(layout, unit, v, rules):
    """The column pitch at which neighbouring units share their outer S/D stripe (MAT-2): from the first stripe's
    centre to the last's. Only where every unit's edge stripes are the one common source net: an even number of
    fingers, its end stripes made the source (``analyze_unit(ends="S")``), a common source, dummies tied to it; and units without their own guard ring."""
    from .router import analyze_unit
    if not rules or "route" not in rules:
        raise PatternError("no S/D sharing rules for this PDK yet", "share")
    if v.get("source", "common") != "common":
        raise PatternError("shared diffusion joins neighbours' sources: it needs a common source", "share")
    if v.get("dummy_tie", "S") != "S" and v.get("dummies", "ring") != "none":
        raise PatternError("shared diffusion joins the dummies' edges to the source: tie the dummies to S",
                           "share")
    params = dict(tok.split("=", 1) for tok in (v.get("unit_params") or "").split() if "=" in tok)
    if str(params.get("guard", "0")).strip() not in ("0", "false", "False", ""):
        raise PatternError("shared diffusion needs units without their own guard ring (guard=0); use the array "
                           "guard ring", "share")
    stripes = analyze_unit(layout, unit, rules["route"], ends="S")["stripes"]
    if stripes[0][1] != "S" or stripes[-1][1] != "S":
        raise PatternError("shared diffusion needs units whose two end stripes are one terminal (an even nf); "
                           "this unit's are %s and %s" % (stripes[0][1], stripes[-1][1]), "share")
    return stripes[-1][0].center().x - stripes[0][0].center().x


def _mim_pitch(layout, unit, v, p, rules):
    """The column pitch for MIM routing: the unit and its gap, or wider when the trunks of a column's devices
    need more room in the channel beside it (``cap_router.min_pitch``)."""
    from . import cap_router
    from .placer import auto_gaps
    C = cap_router.config(layout, unit, rules)
    if C["r_tcut"] is None and v.get("route") != "mim_top":
        raise PatternError("this capacitor's top plate is contacted on the top metal: route it with a common top "
                           "plate", "route")
    devices = {c for row in p.grid for c in row if c != DUMMY}
    n = len(devices) + (1 if v.get("dummy_tie", "S") == "DUM" and v.get("dummies", "ring") != "none" else 0)
    n_bottom = 0
    if v.get("route") == "mim_top":
        # one common top-plate trunk per channel; a bottom-plate trunk per device in a column, under the units or
        # beside them
        n = 1
        cols = [{c for c in col if c != DUMMY} for col in zip(*p.grid)]
        n_bottom = max((len(c) for c in cols), default=0) + (
            1 if v.get("dummy_tie", "S") == "DUM" and v.get("dummies", "ring") != "none" else 0)
    gx = v["gap_x"] if v["gap_x"] > 0 else auto_gaps(layout, unit, rules)[0]
    return max(unit.dbbox().width() + gx, cap_router.min_pitch(layout, unit, n, rules,
                                                              "top" if v.get("route") == "mim_top" else "bottom",
                                                              n_bottom))


def _array_ring(layout, cell, choice, unit_name, lib_name, extent=False):
    """A guard ring (``gen.guard_ring``, pin B) around everything in ``cell``: a p-tap ring ties the substrate
    of n-type units, an n-tap ring (on an n-well under the whole array, so the units' wells and the ring's are
    one) the well of p-type units. Their latch-up distance is then the ring's. Returns the kind, or None;
    ``extent``: (kind, the left edge in um of everything the ring drew)."""
    if choice in (None, "", "none"):
        return None
    kind = choice
    if choice == "auto":
        kind = "ntap" if "pfet" in unit_name.lower() else "ptap"
    from klayout_tools.gen import guard_ring
    pdk = rules_mod.LIBRARY_PDK.get(lib_name)
    if pdk not in guard_ring.PDKS:
        raise ValueError("no guard ring rules for %s yet" % (pdk or lib_name))
    box = cell.dbbox()
    regs = guard_ring.draw(layout, cell, box, label="B", kind=kind, clearance=RING_CLEARANCE, pdk=pdk)
    if kind == "ntap":
        R = guard_ring.PDKS[pdk]
        outer = regs["tap"].bbox().to_dtype(layout.dbu)
        e = R["nwell_ntap_enc"]
        cell.shapes(layout.layer(*R["layers"]["nwell"])).insert(outer.enlarged(e, e))
        left = outer.left - e
    else:
        left = min(r.bbox().left for r in regs.values() if not r.is_empty()) * layout.dbu
    return (kind, left) if extent else kind


def register():
    """Register every PDK's klayout-tools library, each with its own CC_ARRAY
    (``klayout_tools.libraries``); returns sky130A's, or the first."""
    # klayout_tools.libraries builds on this package: look it up at call time, not by an import
    import importlib
    libraries = importlib.import_module("klayout_tools.libraries")
    libs = libraries.register()
    return libs.get("sky130A") or next(iter(libs.values()), None)
