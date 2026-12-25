"""CACE datasheets of the reference designs (roadmap SIM-2): are their conditions the PDK's PVT grid?

A datasheet sits next to its design as ``designs/<name>/<pdk>/cace/<name>.yaml``. Its supply, temperature and
corner conditions are the ones ``sim.pvt`` (roadmap SIM-7) gives sweeps, taken from the PDK's rule table, so a
datasheet and a sweep of the same design cover the same corners:

* ``corner``: the names in the PDK's ``PVT`` table (``tt``, ``ss``, ``ff``, ``sf``, ``fs``), or ``mc`` for the
  Monte Carlo parameters;
* ``vdd``: low, typical and high are the table's supply;
* ``temperature``: minimum and maximum are the table's coldest and hottest, typical is its middle value; a list
  (``enumerate``) stays inside that range;
* a power pin's ``Vmin`` and ``Vmax`` are the supply's low and high.

    from klayout_tools.sim import datasheet
    datasheet.problems("designs/ldo/sky130A/cace/ldo.yaml")      # [] when it follows the table
    datasheet.sheets()                                            # every datasheet in designs/

CACE (``cace <name>.yaml --source schematic``) runs the datasheet; this module only checks it.
"""

import glob
import os
import re

import yaml

from . import pvt

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def sheets(root=None):
    """Paths of every CACE datasheet under ``designs/`` (``designs/<design>/<pdk>/cace/<design>.yaml``)."""
    root = root or os.path.join(REPO, "designs")
    return sorted(glob.glob(os.path.join(root, "*", "*", "cace", "*.yaml")))


def load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def limited(path, work, threads=1):
    """A copy in ``work`` of the datasheet ``path`` whose ngspice runs use ``threads`` threads each: its path. The
    PDK's ngspice start file sets 8 for every run, whatever ``OMP_NUM_THREADS`` says, and CACE's ``-j`` only limits how
    many run at once; the copy names a start file of its own."""
    data = load(path)
    source = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), data["PDK"], "libs.tech", "ngspice", "spinit")
    text = ""
    if os.path.isfile(source):
        with open(source) as f:
            text = f.read()
    line = "set num_threads=%d" % threads
    text, n = re.subn(r"(?m)^set num_threads=\d+", line, text)
    os.makedirs(work, exist_ok=True)
    init = os.path.join(os.path.abspath(work), "spiceinit")
    with open(init, "w") as f:
        f.write(text if n else "%s\n%s\n" % (text, line))
    data["paths"]["root"] = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)),
                                                          data["paths"].get("root", ".")))
    for parameter in data["parameters"].values():
        tool = parameter.get("tool")
        if isinstance(tool, dict) and "ngspice" in tool:
            tool["ngspice"]["spiceinit_path"] = init
    out = os.path.join(os.path.abspath(work), os.path.basename(path))
    with open(out, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)
    return out


def _same(a, b):
    return abs(float(a) - float(b)) < 1e-9


def _value(spec, key):
    """A condition's ``minimum``, ``typical`` or ``maximum``; CACE also accepts ``{value: x}`` forms."""
    v = spec.get(key)
    return v.get("value") if isinstance(v, dict) else v


def problems(path):
    """What differs between the datasheet at ``path`` and its PDK's PVT table: a list of sentences, empty when
    the conditions agree."""
    sheet = load(path)
    pdk = sheet.get("PDK")
    try:
        table = pvt.table(pdk)
    except (ValueError, KeyError, ImportError) as e:
        return ["%s: no PVT table for PDK %r (%s)" % (os.path.basename(path), pdk, e)]
    low, mid, high = table["supply"]
    temps = table["temps"]
    cold, hot = min(temps), max(temps)
    nominal = pvt.nominal(pdk)
    out = []
    for name, pin in (sheet.get("pins") or {}).items():
        if pin.get("type") == "power" and ("Vmin" in pin or "Vmax" in pin):
            if not (_same(pin.get("Vmin", low), low) and _same(pin.get("Vmax", high), high)):
                out.append("pin %s: Vmin/Vmax %s/%s, the table's supply is %s/%s"
                           % (name, pin.get("Vmin"), pin.get("Vmax"), low, high))
    defaults = sheet.get("default_conditions") or {}
    if "vdd" in defaults and not _same(defaults["vdd"].get("typical", mid), mid):
        out.append("default vdd %s, the table's nominal supply is %s" % (defaults["vdd"].get("typical"), mid))
    for pname, param in (sheet.get("parameters") or {}).items():
        conds = param.get("conditions") or {}
        c = conds.get("corner")
        if c:
            names = list(c.get("enumerate") or [])
            if c.get("typical") is not None:
                names.append(c["typical"])
            for n in names:
                if n != "mc" and n not in pvt.CORNERS:
                    out.append("%s: corner %r is not one of %s" % (pname, n, ", ".join(pvt.CORNERS)))
        v = conds.get("vdd")
        if v:
            for key, want in (("minimum", low), ("typical", mid), ("maximum", high)):
                if _value(v, key) is not None and not _same(_value(v, key), want):
                    out.append("%s: vdd %s is %s, the table's is %s" % (pname, key, _value(v, key), want))
            for x in v.get("enumerate") or []:
                if not low - 1e-9 <= float(x) <= high + 1e-9:
                    out.append("%s: vdd %s is outside the table's %s to %s" % (pname, x, low, high))
        t = conds.get("temperature")
        if t:
            for key, want in (("minimum", cold), ("maximum", hot), ("typical", nominal.temp)):
                if _value(t, key) is not None and not _same(_value(t, key), want):
                    out.append("%s: temperature %s is %s, the table's is %s" % (pname, key, _value(t, key), want))
            for x in t.get("enumerate") or []:
                if not cold - 1e-9 <= float(x) <= hot + 1e-9:
                    out.append("%s: temperature %s is outside the table's %s to %s" % (pname, x, cold, hot))
    return out
