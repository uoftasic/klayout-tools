"""``PWR_FINGER`` in the ``sky130_tools`` and ``gf180mcu_tools`` libraries: the metallised multi-finger
power FET of ``finger.draw`` as a PCell (roadmap Phase 4.5).

Magic's multi-finger device (sky130_magic, guard ring, gates joined on top),
every source/drain strip widened to take a via1 row and a met2 finger, source
fingers up to a source bus above the device, drain fingers down to a drain bus
below (optionally doubled on met3), the gate bar out to a met1 pad on the
left. Pins are labelled S, D (top bus metal), G (met1) and B (the ring, li),
or, with ``body_to_source``, the ring is tied to the source fingers and there
is no B pin.

On gf180mcuD (roadmap PWR-7) it is the same device with metal2 (or metal2+metal3) buses over a metal1 ring: one
tile, the four 3.3 V and 5 V devices Magic draws.

Like HW_FET it never raises: values that can't be drawn give a 1 x 1 um box
and an ``HW_ERROR PWR_FINGER: <reason>`` text on 255/0.
"""

import klayout.db as db
from klayout_tools import pdk as pdk_rules
from klayout_tools.core import overlays

from . import finger
from .rules import PDKS

PCELL_NAME = "PWR_FINGER"
PDK = "sky130A"
BUS_CHOICES = {"sky130A": ("met2", "met2,met3"), "gf180mcuD": ("metal2", "metal2,metal3")}
EDITABLE = ("device", "W", "w_finger", "L", "bus_w", "bus_metals", "body_to_source", "tiles", "rows", "grid_w")


def devices(pdk=PDK):
    """The devices Magic draws as plain multi-finger cells (not the 16 V LDMOS)."""
    if pdk == "gf180mcuD":
        return list(pdk_rules.get(pdk).devices)
    return [n for n, d in PDKS[pdk]["devices"].items() if not d.get("ld")]


def lmin(device, pdk=PDK):
    if pdk == "gf180mcuD":
        return pdk_rules.get(pdk).devices[device]["lmin"] / 1000.0
    return PDKS[pdk]["devices"][device]["lmin"] / 1000.0


def wmin(device, pdk=PDK):
    """A finger's smallest W, um: the rule table's ``fet_w_min`` (``fet_w_min_hv`` for a 5 V device where the PDK
    has one), or ``finger_w_min`` where the drawing needs more (gf180mcuD: room for a via1 row on each strip)."""
    return finger.w_finger_min(device, pdk)


def check(v, pdk=PDK):
    """The reason ``v`` (parameter values) can't be drawn, or None."""
    if pdk == "gf180mcuD":
        if v["tiles"] not in (0, 1):
            return "tiles %d: gf180mcuD draws one tile" % v["tiles"]
        if v["rows"] != 1 or v["grid_w"]:
            return "rows and the met3/met4 grid: sky130A only"
    if v["device"] not in devices(pdk):
        return "device %s: not a multi-finger device here (16 V LDMOS: use HW_FET)" % v["device"]
    if v["w_finger"] < wmin(v["device"], pdk) - 1e-9:
        return "finger width %.3f um: at least %.3f" % (v["w_finger"], wmin(v["device"], pdk))
    if v["rows"] < 1:
        return "rows %d: at least 1" % v["rows"]
    if v["W"] < v["w_finger"] * v["rows"]:
        return "W %.3f um is less than one finger of %d rows (%.3f um)" % (v["W"], v["rows"], v["w_finger"] * v["rows"])
    gmin = finger.grid_w_min(pdk_rules.get(pdk)) if v["grid_w"] else 0.0
    if v["grid_w"] and not gmin - 1e-6 <= v["grid_w"] <= finger.GRID_W_MAX + 1e-6:
        return "grid stripes %.3f um: 0 (no grid) or %.3f (a via3 with its enclosure) to %.1f" % (
            v["grid_w"], gmin, finger.GRID_W_MAX)
    if v["L"] and v["L"] < lmin(v["device"], pdk):
        return "L %.3f um: %s needs at least %.3f" % (v["L"], v["device"], lmin(v["device"], pdk))
    if v["tiles"] >= 0 and (v["tiles"] or pdk == "gf180mcuD"):   # tiles 0: draw() checks the tiles it picks
        tiles = 1 if pdk == "gf180mcuD" else v["tiles"]
        _, nf, wf = finger.plan(v["W"], v["w_finger"], v["rows"], tiles)
        why = finger.check_w_finger(v["device"], wf, pdk, tiles)
        if why:
            return why
        if pdk == "gf180mcuD":
            l = v["L"] or lmin(v["device"], pdk)
            most = finger.gf180_max_nf(wf, l, pdk_rules.get(pdk))
            if most is not None and nf > most:
                return finger._gf180_too_many(nf, wf, l, most)
    if v["bus_w"] < 0.5:
        return "bus width %.3f um: at least 0.5" % v["bus_w"]
    if v["tiles"] < 0:
        return "tiles %d: 0 (automatic) or more" % v["tiles"]
    if v["tiles"] and v["W"] / v["rows"] / v["w_finger"] / v["tiles"] > 400:
        return "%d fingers per tile: at most 400 in one cell (more tiles, or 0 for automatic)" % round(
            v["W"] / v["rows"] / v["w_finger"] / v["tiles"])
    return None


def plan_text(v, pdk):
    """The result line from the parameters alone (fingers, tiles when set, rows, grid, W, L): what the form can
    show before the cell is drawn. With automatic tiles (0) the count is the one before tiling."""
    tiles = 1 if pdk == "gf180mcuD" else int(v["tiles"])
    _, nf, wf = finger.plan(v["W"], v["w_finger"], v["rows"], tiles or 1)
    more = " in %d tiles" % tiles if tiles > 1 else ""
    more += " and %d rows" % v["rows"] if v["rows"] > 1 else ""
    more += ", met3/met4 grid of %g um" % v["grid_w"] if v["grid_w"] else ""
    text = "%d fingers of %.3f um%s, W %.2f um, L %.3f um" % (nf, wf, more, v["W"], v["L"] or lmin(v["device"], pdk))
    if not tiles:
        # auto_tiles needs Magic's cell; drawing may round the count up to a multiple of the tiles it picks
        text += " (count before automatic tiling)"
    return text


# the full result line (area, tap distance) of the last cell drawn for each set of parameters: produce_impl
# can't change a parameter (KLayout drops it), so it is kept here for coerce_parameters_impl to show
_drawn = {}


def _key(v, pdk):
    return (pdk,) + tuple(sorted(v.items()))


def info_text(f):
    tiles = " in %d tiles" % f.tiles if f.tiles > 1 else ""
    tiles += " and %d rows" % f.rows if f.rows > 1 else ""
    tiles += ", met3/met4 grid of %g um" % f.grid_w if f.grid_w else ""
    tap = "; diffusion within %.2f um of a tap" % f.tap_um if f.tap_um is not None else ""
    return "%d fingers of %.3f um%s, W %.2f um, L %.3f um, %.1f um2 (W/area %.3f)%s" % (
        f.nf, f.w_finger, tiles, f.W, f.l, f.area_um2, f.W / f.area_um2, tap)


class FingerPCell(db.PCellDeclarationHelper):
    def __init__(self, pdk=PDK):
        super().__init__()
        self._pdk = pdk
        devs = devices(pdk)
        buses = BUS_CHOICES[pdk]
        self.param("device", self.TypeString, "Device", default=devs[0], choices=[(n, n) for n in devs])
        self.param("W", self.TypeDouble, "Total width W", default=40.0, unit="um")
        self.param("w_finger", self.TypeDouble, "Finger width (about; W / fingers exactly)", default=5.0, unit="um")
        self.param("L", self.TypeDouble, "Gate length L (0 = device minimum)", default=0.0, unit="um")
        self.param("bus_w", self.TypeDouble, "S/D bus width", default=2.0, unit="um")
        self.param("bus_metals", self.TypeString, "S/D buses on", default=buses[0],
                   choices=[(c, c) for c in buses])
        self.param("body_to_source", self.TypeBoolean, "Body tied to the source (no B pin)", default=False)
        self.param("tiles", self.TypeInt, "Tiles sharing tap runners (0 = as few as latch-up needs)", default=0)
        self.param("rows", self.TypeInt, "Rows along the fingers (each with its gate bar)", default=1)
        self.param("grid_w", self.TypeDouble, "met3/met4 grid stripe width (0 = no grid; buses then on met2-4)",
                   default=0.0, unit="um")
        self.param("info", self.TypeString, "Result", default="", readonly=True)

    def _values(self):
        return {n: getattr(self, n) for n in EDITABLE}

    def display_text_impl(self):
        return "PWR_FINGER(%s W=%g wf=%g)" % (self.device, self.W, self.w_finger)

    def coerce_parameters_impl(self):
        v = self._values()
        why = check(v, self._pdk)
        if why:
            self.info = "not drawn: " + why
            return
        self.info = _drawn.get(_key(v, self._pdk)) or plan_text(v, self._pdk)

    def produce_impl(self):
        v = self._values()
        try:
            why = check(v, self._pdk)
            if why:
                raise ValueError(why)
            f = finger.draw(self.layout, self.cell, v["device"], v["W"], v["w_finger"],
                            v["L"] or lmin(v["device"], self._pdk),
                            v["bus_w"], tuple(v["bus_metals"].split(",")), self._pdk,
                            body_to_source=bool(v["body_to_source"]), tiles=int(v["tiles"]),
                            rows=int(v["rows"]), grid_w=float(v["grid_w"]))
            _drawn[_key(v, self._pdk)] = info_text(f)
        except Exception as e:
            try:
                self.cell.clear_shapes()
                self.cell.clear_insts()
            except Exception:
                pass
            li = self.layout.layer(*overlays.PCELL_ERROR)
            self.cell.shapes(li).insert(db.DBox(-0.5, -0.5, 0.5, 0.5))
            self.cell.shapes(li).insert(db.DText("HW_ERROR %s: %s" % (PCELL_NAME, " ".join(str(e).split())[:400]),
                                                 db.DTrans()))
