"""PVT grid for sweeps (roadmap SIM-7): MOS corner x supply x temperature, with the extremes first.

A ``Condition`` is one (corner, supply, temperature), with a tag such as ``ss_v1620_t-40`` for file and folder
names. Corners use one set of names on every PDK (``tt``, ``ss``, ``ff``, ``sf``, ``fs``). ``MODELS`` below says,
per PDK, which model files and sections a corner loads (the xschem contract's sim-config.md shows the same table);
the PDK's rule table (``PVT`` in ``pdk/<pdk>.py``) gives its supply (low, nominal, high) and temperatures. A PDK
can have models without a rule table (ihp-sg13g2): it then has model lines but no grid.

``grid(pdk)`` is the full 5 x 3 x 3 grid, ordered so a sweep that fails at all fails early: the two classic
worst cases first (``ss`` at low supply and the highest temperature, then ``ff`` at high supply and the lowest),
then by how many of the three axes are away from nominal, the nominal condition last. ``apply`` puts a condition
on an existing testbench: the model library line, the named supply source and ``.temp``.

    from klayout_tools.sim import pvt
    for c in pvt.grid("sky130A"):
        deck = pvt.apply(open("tb_ota5t.spice").read(), c, "sky130A", supply="VDD")
        ...                                                    # write it as tb_ota5t.<c.tag>.spice and run it

CACE keeps the corners for datasheets (SIM-2); this grid is for SIM-4's layout-in-the-loop sweeps.
"""

import itertools
import os
import re
from dataclasses import dataclass

CORNERS = ("tt", "ss", "ff", "sf", "fs")


def _same(section):
    return {c: section for c in CORNERS}


def _follow(prefix, typical, slow, fast):
    """A non-FET active device's sections: slow at ss, fast at ff, typical at tt, sf and fs."""
    return {"tt": prefix + typical, "ss": prefix + slow, "ff": prefix + fast, "sf": prefix + typical,
            "fs": prefix + typical}


# The model lines of each PDK, for each corner (the xschem contract, sim-config.md, "Models"). A corner sets the
# FETs to it and the PDK's other active devices (diodes, BJTs) to the matching slow or fast section where the PDK
# names one; resistors and capacitors stay typical, as sky130's own corner sections do. "osdi": compiled models
# ngspice loads before reading the netlist (pre_osdi), "include": files included first, "lib": (file, section per
# corner), in this order. Paths are under $PDK_ROOT/<pdk>/.
MODELS = {
    "sky130A": {
        "osdi": (),
        "include": (),
        # one section holds every device at the corner, R and C typical
        "lib": (("libs.tech/ngspice/sky130.lib.spice", {c: c for c in CORNERS}),),
    },
    "gf180mcuD": {
        "osdi": (),
        # design.ngspice sets the switches the model sections read
        "include": ("libs.tech/ngspice/design.ngspice",),
        # the corner sections hold the FETs only; every other device family has its own section
        "lib": tuple(("libs.tech/ngspice/sm141064.ngspice", s) for s in (
            {"tt": "typical", "ss": "ss", "ff": "ff", "sf": "sf", "fs": "fs"},
            _follow("bjt_", "typical", "ss", "ff"),
            _follow("diode_", "typical", "ss", "ff"),
            _same("res_typical"),
            _same("mimcap_typical"),
            _same("moscap_typical"),
        )),
    },
    "ihp-sg13g2": {
        # the compact models are OSDI files (IHP's .spiceinit loads the same ones; loading them twice is harmless)
        "osdi": tuple("libs.tech/ngspice/osdi/%s.osdi" % m
                      for m in ("psp103", "psp103_nqs", "r3_cmc", "mosvar", "cap_cmomi", "cap_cmomf")),
        "include": (),
        # one file per device family; their own includes are relative to them
        "lib": (
            ("libs.tech/ngspice/models/cornerMOSlv.lib", {c: "mos_" + c for c in CORNERS}),
            ("libs.tech/ngspice/models/cornerMOShv.lib", {c: "mos_" + c for c in CORNERS}),
            # hbt_bcs / hbt_wcs are not documented as fast / slow: typical on every corner
            ("libs.tech/ngspice/models/cornerHBT.lib", _same("hbt_typ")),
            ("libs.tech/ngspice/models/cornerRES.lib", _same("res_typ")),
            ("libs.tech/ngspice/models/cornerCAP.lib", _same("cap_typ")),
            ("libs.tech/ngspice/models/cornerDIO.lib", _follow("dio_", "tt", "ss", "ff")),
            ("libs.tech/ngspice/models/cornerMOSCAP.lib", _same("moscap_tt")),
        ),
    },
}


def models(pdk):
    if pdk not in MODELS:
        raise ValueError("no model lines for %s (have %s)" % (pdk, ", ".join(MODELS)))
    return MODELS[pdk]


def _pdk_root():
    return os.environ.get("PDK_ROOT", "/foss/pdks")


def table(pdk):
    from klayout_tools import pdk as pdks
    pvt = pdks.get(pdk).pvt
    if not pvt:
        raise ValueError("no PVT table for %s" % pdk)
    return pvt


def nominal(pdk):
    pvt = table(pdk)
    temps = pvt["temps"]
    return Condition("tt", pvt["supply"][1], 27.0 if 27.0 in temps else temps[len(temps) // 2])


@dataclass(frozen=True)
class Condition:
    corner: str
    vdd: float           # V
    temp: float          # C

    @property
    def tag(self):
        """``ss_v1620_t-40``: the supply in mV, the temperature in whole degrees (tenths when not whole)."""
        t = self.temp
        temp = "%d" % round(t) if abs(t - round(t)) < 1e-9 else ("%.1f" % t).replace(".", "p")
        return "%s_v%d_t%s" % (self.corner, round(self.vdd * 1000), temp)

    def section(self, pdk):
        """The FETs' section for this corner on ``pdk`` (the first model library's)."""
        return self.sections(pdk)[0][1]

    def sections(self, pdk):
        """(file, section) for each of ``pdk``'s model libraries at this corner, in the order they are loaded."""
        if self.corner not in CORNERS:
            raise ValueError("corner %r: %s has %s" % (self.corner, pdk, ", ".join(CORNERS)))
        return [(f, s[self.corner]) for f, s in models(pdk)["lib"]]

    def model_lines(self, pdk, root=None):
        """The lines that load ``pdk``'s models at this corner: a ``.control`` block with ``pre_osdi`` for its
        compiled models (ihp-sg13g2), its ``.include`` files, then one ``.lib`` per model library."""
        m = models(pdk)
        root = root or _pdk_root()
        lines = []
        if m["osdi"]:
            lines += [".control"] + ["pre_osdi %s" % os.path.join(root, pdk, o) for o in m["osdi"]] + [".endc"]
        lines += [".include %s" % os.path.join(root, pdk, inc) for inc in m["include"]]
        lines += [".lib %s %s" % (os.path.join(root, pdk, f), s) for f, s in self.sections(pdk)]
        return lines

    def spice(self, pdk, root=None):
        """Model lines, ``.temp`` and ``.param vdd`` for a testbench written from scratch."""
        return self.model_lines(pdk, root) + [".temp %s" % _num(self.temp), ".param vdd=%s" % _num(self.vdd)]


def _num(x):
    return "%.6g" % x


def _extremeness(c, nom, pvt):
    lo_v, _, hi_v = pvt["supply"]
    temps = pvt["temps"]
    classic = 0
    if c.corner == "ss" and c.vdd == lo_v and c.temp == max(temps):
        classic = 2
    elif c.corner == "ff" and c.vdd == hi_v and c.temp == min(temps):
        classic = 1
    away = (c.corner != nom.corner) + (c.vdd != nom.vdd) + (c.temp != nom.temp)
    return classic, away


def grid(pdk, corners=CORNERS, supplies=None, temps=None, order="extremes"):
    """Every (corner, supply, temperature) for ``pdk``; supplies and temperatures default to its table.

    ``order="extremes"`` puts the classic worst cases first, then by the number of axes off nominal, the
    nominal last (stable within a rank); ``order="grid"`` keeps corner-major order."""
    pvt = table(pdk)
    supplies = tuple(pvt["supply"] if supplies is None else supplies)
    temps = tuple(pvt["temps"] if temps is None else temps)
    for c in corners:
        Condition(c, 0, 0).sections(pdk)             # an unknown corner fails here, not in ngspice
    conds = [Condition(c, float(v), float(t)) for c, v, t in itertools.product(corners, supplies, temps)]
    if order == "grid":
        return conds
    if order != "extremes":
        raise ValueError("order: 'extremes' or 'grid', not %r" % order)
    nom = nominal(pdk)
    span = {"supply": (min(supplies), 0, max(supplies)), "temps": temps}
    return sorted(conds, key=lambda c: tuple(-k for k in _extremeness(c, nom, span)))


_LIB = re.compile(r"^(\s*\.lib\s+)(\S+)(\s+)(\S+)(\s*)$", re.I)


def _family(pdk, path, section):
    """The index in MODELS[pdk]["lib"] of the model library a ``.lib path section`` line loads, or None."""
    path = path.replace("\\", "/")
    for i, (f, sections) in enumerate(models(pdk)["lib"]):
        if path.endswith(f) and section in sections.values():
            return i
    return None


def apply(text, cond, pdk, supply=None):
    """``text`` (a testbench) at ``cond``: each ``.lib`` line of one of ``pdk``'s model libraries gets the corner's
    section for its device family (lines the testbench doesn't have are not added), ``.temp`` is set (added before
    ``.control``/``.end`` when missing), and when ``supply`` names a voltage source its DC value becomes
    ``cond.vdd``. Raises when no model library line or the source is missing."""
    sections = cond.sections(pdk)
    out, found_lib, found_src, has_temp = [], False, supply is None, False
    for line in text.splitlines():
        m = _LIB.match(line)
        i = _family(pdk, m.group(2), m.group(4)) if m else None
        if i is not None:
            line = m.group(1) + m.group(2) + m.group(3) + sections[i][1] + m.group(5)
            found_lib = True
        elif re.match(r"^\s*\.temp\b", line, re.I):
            line = ".temp %s" % _num(cond.temp)
            has_temp = True
        elif supply and _is_source(line, supply):
            line = _set_dc(line, cond.vdd)
            found_src = True
        out.append(line)
    if not found_lib:
        raise ValueError("no .lib line for %s's %s" % (pdk, models(pdk)["lib"][0][0]))
    if not found_src:
        raise ValueError("no voltage source %s" % supply)
    if not has_temp:
        at = next((i for i, ln in enumerate(out) if re.match(r"^\s*\.(control|end)\b", ln, re.I)), len(out))
        out.insert(at, ".temp %s" % _num(cond.temp))
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def _is_source(line, name):
    words = line.split()
    return bool(words) and words[0].lower() == name.lower() and name[:1].lower() == "v"


def _set_dc(line, value):
    """A voltage source line with its DC value set: ``V1 a b 1.8``, ``V1 a b DC 1.8 AC 1`` and so on."""
    words = line.split()
    rest = words[3:]
    if rest and rest[0].lower() == "dc" and len(rest) > 1:
        rest[1] = _num(value)
    elif rest and not re.match(r"^(ac|pulse|sin|pwl|exp|sffm)\b", rest[0], re.I):
        rest[0] = _num(value)
    else:
        rest = ["DC", _num(value)] + rest
    return " ".join(words[:3] + rest)
