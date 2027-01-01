"""Testbenches from a cell template's ports (roadmap TPO-5): a CACE datasheet that every cell made from the template
can run.

    python3 -m klayout_tools.sim.testbench cell.yaml            # writes cace/ and the symbol next to the template

A pin's role says what drives it: a ``supply`` the PDK's supply, ``ground`` 0 V, an ``enable`` the supply or 0 V, a
``bias`` its current, an ``input`` a DC voltage (half the supply unless given); an ``output`` gets the load, and an
``inout`` without a voltage and an ``unused`` pin 1 Gohm to ground. The template's ``testbench`` section holds the
values and limits. The datasheet has the operating point over the PDK's corners, supplies and temperatures (each
supply's current, each output's voltage, and the supply currents with every enable off) and its supply
current in Monte Carlo. Described in docs/guide/simulation.md, Testbenches from a cell template.

``kpex_view`` hands CACE a kpex netlist where it keeps its own extracted one (``cace --source pex``).
"""

import argparse
import os
import re
import sys

from klayout_tools.schematic import template

from . import config, pvt

# The corners a datasheet runs, by the PDK's model names, slow to fast; ``libs`` are the lines that load one
_SKY = "CACE\\{PDK_ROOT\\}/CACE\\{PDK\\}/libs.tech"
_GF = _SKY + "/ngspice/sm141064.ngspice"
_GF_FIXED = [".lib %s %s" % (_GF, s) for s in ("res_typical", "mimcap_typical", "moscap_typical")]
MODELS = {
    "sky130A": {
        "corners": ["ss", "tt", "ff"], "typical": "tt",
        "libs": [".lib %s/ngspice/sky130.lib.spice CACE\\{corner\\}" % _SKY],
        # the ngspice library's mc section loads no device models (upstream finding 35)
        "mc_corner": "mc", "mc": [".lib %s/combined/sky130.lib.spice CACE\\{corner\\}" % _SKY],
    },
    "gf180mcuD": {
        "corners": ["ss", "typical", "ff"], "typical": "typical",
        "libs": [".include %s/ngspice/design.ngspice" % _SKY, ".lib %s CACE\\{corner\\}" % _GF,
                 ".lib %s bjt_CACE\\{corner\\}" % _GF, ".lib %s diode_CACE\\{corner\\}" % _GF] + _GF_FIXED,
        "mc_corner": "statistical",
        "mc": [".include %s/ngspice/design.ngspice" % _SKY, ".param sw_stat_global=1 sw_stat_mismatch=1",
               ".lib %s CACE\\{corner\\}" % _GF, ".lib %s bjt_typical" % _GF, ".lib %s diode_typical" % _GF] + _GF_FIXED,
    },
}
ITERATIONS = 20
_PIN = re.compile(r"^B 5 (\S+) (\S+) (\S+) (\S+) \{(.*)\}", re.M)
_HEAD = "v {xschem version=3.4.5 file_version=1.2\n}\nG {}\nK {}\nV {}\nS {}\nE {}\n"
XSCHEMRC = """# The PDK's xschemrc, then this folder and the cell's (for its symbol)
if {![info exists PDK]} {
    source $env(PDK_ROOT)/$env(PDK)/libs.tech/xschem/xschemrc
}
append XSCHEM_LIBRARY_PATH :[file dirname [info script]]
append XSCHEM_LIBRARY_PATH :[file normalize [file dirname [info script]]/../..]
"""


class BenchError(ValueError):
    pass


def _id(name):
    """A pin's name as an ngspice vector and CACE variable: ``D[3]`` is ``d_3``."""
    return re.sub(r"\W+", "_", name).strip("_").lower()


class Bench:
    """What is measured on ``t`` (a ``template.Template``): variable names, and the sources that drive each pin."""

    def __init__(self, t):
        self.t = t
        known = t.testbench or template._testbench({}, t, [])
        self.values = known
        by = lambda *roles: [n for n, r in t.ports if r in roles]  # noqa: E731
        self.supplies, self.enables, self.outputs = by("supply"), by("enable"), by("output")
        missing = [n for n in by("bias") if n not in known["bias"]]
        problems = ["%s: its current is missing (testbench: bias: {%s: 10u})" % (n, n) for n in missing]
        if not self.supplies:
            problems.append("no pin has the role supply")
        ids = [_id(n) for n, _ in t.ports]
        problems += ["the pins called %s differ only in punctuation or case" % i
                     for i in sorted(set(ids)) if ids.count(i) > 1]
        if problems:
            raise BenchError("%s: %s" % (t.name, "; ".join(problems)))
        low, self.nominal, high = pvt.table(t.pdk)["supply"]
        self.supply_range = (low, self.nominal, high)

    @property
    def currents(self):
        return ["i_" + _id(n) for n in self.supplies]

    @property
    def variables(self):
        """The operating point's, in the order the testbench writes them."""
        return self.currents + (["ioff_" + _id(n) for n in self.supplies] if self.enables else []) \
            + ["v_" + _id(n) for n in self.outputs]

    def level(self, name):
        """The DC value of a supply, which follows the ``vdd`` condition in proportion."""
        given = self.values["supplies"].get(name)
        if given is None or abs(given - self.nominal) < 1e-9:
            return "CACE\\{vdd\\}"
        return "CACE[CACE\\{vdd\\} * %.12g]" % (given / self.nominal)

    def sources(self):
        """[(symbol, element name, net, value)]: one element from each pin's net to ground."""
        out = []
        for name, role in self.t.ports:
            net, given = "n_" + _id(name), self.values["inputs"].get(name)
            if role == "supply":
                out.append(("vsource", "V" + net, net, self.level(name)))
            elif role == "ground":
                out.append(("vsource", "V" + net, net, "0"))
            elif role == "enable":
                out.append(("vsource", "V" + net, net, "0" if name in self.values["active_low"] else "CACE\\{vdd\\}"))
            elif role == "input" or given is not None:
                out.append(("vsource", "V" + net, net, "CACE[CACE\\{vdd\\} / 2]" if given is None else "%.12g" % given))
            elif role == "bias":
                # a current source's current flows from its first node through it: a negative one goes into the pin
                out.append(("isource", "I" + net, net, "%.12g" % -self.values["bias"][name]))
            elif role == "output":
                out.append(("capa", "C" + net, net, "%.12g" % self.values["load"]))
            else:
                out.append(("res", "R" + net, net, "1G"))
        return out

    def control(self, monte_carlo):
        lines = [".control", "op"]
        lines += ["let i_%s = -i(vn_%s)" % (_id(n), _id(n)) for n in self.supplies]
        if not monte_carlo:
            lines += ["let v_%s = v(n_%s)" % (_id(n), _id(n)) for n in self.outputs]
        names = self.currents if monte_carlo else self.variables
        plot = "op1."
        if self.enables and not monte_carlo:
            lines += ["alter vn_%s dc = %s" % (_id(n), "CACE\\{vdd\\}" if n in self.values["active_low"] else "0")
                      for n in self.enables]
            lines += ["op"] + ["let ioff_%s = -i(vn_%s)" % (_id(n), _id(n)) for n in self.supplies]
        lines.append("echo %s > CACE\\{simpath\\}/CACE\\{filename\\}_CACE\\{N\\}.data" % " ".join(
            "$&%s%s" % ("op2." if n.startswith("ioff_") else plot, n) for n in names))
        return lines + [".endc"]


# -- the xschem testbench -------------------------------------------------------------------------------------
def symbol_pins(path):
    """{pin name: (x, y)} of an xschem symbol."""
    with open(path, encoding="utf-8") as f:
        found = _PIN.findall(f.read())
    out = {}
    for x1, y1, x2, y2, attributes in found:
        name = re.search(r"(?:^|\s)name=(\S+)", attributes)
        if name:
            out[name[1]] = ((float(x1) + float(x2)) / 2, (float(y1) + float(y2)) / 2)
    return out


def _label(n, x, y, net):
    return "C {devices/lab_pin.sym} %g %g 0 0 {name=l%d sig_type=std_logic lab=%s}" % (x, y, n, net)


def _code(name, x, y, lines):
    return "C {devices/code_shown.sym} %d %d 0 0 {name=%s\nsimulator=ngspice\nonly_toplevel=false\nvalue=\"\n%s\n\"}" % (
        x, y, name, "\n".join(lines))


def schematic(bench, pins, monte_carlo=False):
    """The text of the testbench: the cell's symbol, a source or load on every pin, the models and the measurement.
    ``pins`` are the symbol's (``symbol_pins``)."""
    t, models = bench.t, MODELS[bench.t.pdk]
    out = ["T {%s of %s, written from its cell template. Change the template and write it again, or add testbenches of\n"
           "your own next to it.} -200 -%d 0 0 0.3 0.3 {}" % (
               "Supply current in Monte Carlo" if monte_carlo else "Operating point", t.name, 20 * len(t.ports) + 120),
           "C {%s.sym} 0 0 0 0 {name=x1}" % t.name]
    count = 0
    for name, _ in t.ports:
        count += 1
        out.append(_label(count, *pins[name], "n_" + _id(name)))
    y = 20 * len(t.ports) + 100
    for k, (kind, name, net, value) in enumerate(bench.sources()):
        x = -400 + 120 * k
        extra = {"vsource": " savecurrent=false", "isource": "", "capa": ' m=1 footprint=1206 device="ceramic capacitor"',
                 "res": " m=1 footprint=1206 device=resistor"}[kind]
        out += ["C {devices/%s.sym} %d %d 0 0 {name=%s value=\"%s\"%s}" % (kind, x, y, name, value, extra),
                _label(count + 1, x, y - 30, net),
                "C {devices/gnd.sym} %d %d 0 0 {name=l%d lab=GND}" % (x, y + 30, count + 2)]
        count += 2
    setup = list(models["mc" if monte_carlo else "libs"]) + [".include CACE\\{DUT_path\\}", ".temp CACE\\{temperature\\}"]
    if monte_carlo:
        setup.append(".option SEED=CACE[CACE\\{seed=12345\\} + CACE\\{iterations=0\\}]")
    setup.append(".option warn=1")
    out += [_code("SETUP", 350, -300, setup), _code("CONTROL", 350, 0, bench.control(monte_carlo))]
    return _HEAD + "\n".join(out) + "\n"


# -- the datasheet --------------------------------------------------------------------------------------------
_TYPES = {"supply": ("power", "inout"), "ground": ("ground", "inout"), "output": ("signal", "output"),
          "input": ("signal", "input"), "enable": ("signal", "input"), "bias": ("signal", "input")}


def datasheet(bench):
    """The CACE datasheet, as the mapping its YAML file holds."""
    t, models, limits = bench.t, MODELS[bench.t.pdk], bench.values["limits"]
    low, mid, high = bench.supply_range
    temps = pvt.table(t.pdk)["temps"]
    typical = pvt.nominal(t.pdk).temp
    pins = {}
    for name, role in t.ports:
        kind, direction = _TYPES.get(role, ("signal", "inout"))
        pins[name] = {"description": "%s pin of the template" % role, "type": kind, "direction": direction}
        if role == "supply":
            scale = bench.values["supplies"].get(name, mid) / mid
            pins[name].update(Vmin=round(low * scale, 6), Vmax=round(high * scale, 6))
    spec = {}
    for n in bench.supplies:
        i = _id(n)
        spec["i_" + i] = _entry("Current of %s" % n, "µA", None, limits.get("supply_current"))
        if bench.enables:
            spec["ioff_" + i] = _entry("Current of %s, disabled" % n, "µA", None, limits.get("disabled_current"))
    for n in bench.outputs:
        spec["v_" + _id(n)] = _entry("Voltage of %s" % n, "V", *limits["outputs"].get(n, (None, None)))
    spec = {k: spec[k] for k in bench.variables}

    def ngspice(sheet, names, **more):
        return {"ngspice": dict({"template": sheet}, format="ascii", suffix=".data", variables=names, **more)}

    return {
        "name": t.name, "description": "%s, characterized from its cell template" % t.name, "PDK": t.pdk,
        "cace_format": 5.2,
        "authorship": {"designer": "klayout-tools", "license": "Apache 2.0"},
        "paths": {"root": "..", "schematic": ".", "layout": ".", "netlist": "cace_netlist", "documentation": "cace_docs"},
        "pins": pins,
        "default_conditions": {
            "vdd": {"description": "Supply voltage", "display": "Vdd", "unit": "V", "typical": mid},
            "corner": {"description": "Process corner", "display": "Corner", "typical": models["typical"]},
            "temperature": {"description": "Ambient temperature", "display": "Temp", "unit": "°C", "typical": typical}},
        "parameters": {
            "operating_point": {
                "display": "Operating point", "spec": spec, "tool": ngspice("op.sch", bench.variables),
                "conditions": {"corner": {"enumerate": models["corners"]},
                               "vdd": {"minimum": low, "typical": mid, "maximum": high},
                               "temperature": {"minimum": min(temps), "typical": typical, "maximum": max(temps)}}},
            "supply_current_mc": {
                "display": "Supply current MC", "description": "Supply current, Monte Carlo (mismatch and process)",
                "spec": {k: _entry(spec[k]["description"], "µA", None, limits.get("supply_current"))
                         for k in bench.currents},
                "tool": ngspice("mc.sch", bench.currents, collate="iterations"),
                "conditions": {"iterations": {"description": "Monte Carlo iterations", "display": "Iterations", "minimum": 1,
                                              "maximum": ITERATIONS, "step": "linear", "stepsize": 1},
                               "corner": {"typical": models["mc_corner"]}}}}}


def _entry(text, unit, low, high):
    """A result's entry. ngspice writes amperes; CACE wants the limits in the entry's unit."""
    scale = 1e6 if unit == "µA" else 1
    low, high = (None if v is None else float("%.9g" % (v * scale)) for v in (low, high))
    out = {"display": text, "description": text, "unit": unit, "typical": {"value": "any"}}
    if low is not None:
        out["minimum"] = {"value": low}
    if high is not None:
        out["maximum"] = {"value": high}
    return out


def write(t, folder):
    """Write ``cace/<name>.yaml``, its testbenches and, when they are missing, the symbol and the testbenches'
    xschemrc under ``folder``: the paths.
    BenchError when the template or the symbol that is there does not allow it."""
    import yaml
    bench = Bench(t)
    symbol = os.path.join(folder, t.name + ".sym")
    text = datasheet(bench)
    if os.path.exists(symbol):
        pins, want = symbol_pins(symbol), {n for n, _ in t.ports}
        if set(pins) != want:
            raise BenchError("%s has not the template's pins: %s" % (symbol, ", ".join(sorted(want ^ set(pins)))))
    templates = os.path.join(folder, "cace", "templates")
    os.makedirs(templates, exist_ok=True)
    if not os.path.exists(symbol):
        template.write_symbol(t, symbol)
        pins = symbol_pins(symbol)
    sheet = os.path.join(folder, "cace", t.name + ".yaml")
    files = {sheet: "# Written from the cell template by klayout_tools.sim.testbench; run it from the folder above:\n"
                    "#   cace cace/%s.yaml --source schematic\n" % t.name
                    + yaml.safe_dump(text, sort_keys=False, allow_unicode=True),
             os.path.join(templates, "op.sch"): schematic(bench, pins),
             os.path.join(templates, "mc.sch"): schematic(bench, pins, True)}
    rc = os.path.join(templates, "xschemrc")
    if not os.path.exists(rc):                           # an xschemrc is never rewritten (contract environment.md)
        files[rc] = XSCHEMRC
    for path, content in files.items():
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    return [symbol] + list(files)


# -- the kpex view --------------------------------------------------------------------------------------------
def ground_pin(sheet):
    """The datasheet's ground pin, which the substrate is tied to; None when it has none or several."""
    from . import datasheet as sheets
    names = [n for n, pin in (sheets.load(sheet).get("pins") or {}).items() if pin.get("type") == "ground"]
    return names[0] if len(names) == 1 else None


def kpex_view(sheet, netlist, ports, substrate=None):
    """Write ``netlist`` (kpex's) where ``cace <sheet> --source pex`` looks for its extracted netlist, with the
    schematic's ``ports`` in their order and the substrate on ``substrate`` (the ground pin). CACE uses it,
    as it is newer than the layout. Returns the path."""
    from . import datasheet as sheets
    data = sheets.load(sheet)
    name = data["name"]
    text = config.wrapper(name, "pex", ports, config._Extracted(netlist), substrate)
    text = re.sub(r"\b%s__pex\b" % re.escape(name), name, text)
    paths = data["paths"]
    folder = os.path.join(os.path.dirname(os.path.abspath(sheet)), paths.get("root", "."), paths["netlist"], "pex")
    os.makedirs(folder, exist_ok=True)
    path = os.path.normpath(os.path.join(folder, name + ".spice"))
    with open(path, "w") as f:
        f.write(text)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.sim.testbench",
                                 description="Write a CACE datasheet and its testbenches from a cell template")
    ap.add_argument("template")
    ap.add_argument("--out", help="the folder with the cell's schematic (default: the template's)")
    a = ap.parse_args(argv)
    try:
        t = template.load(a.template)
        written = write(t, a.out or os.path.dirname(os.path.abspath(a.template)))
    except template.TemplateError as e:
        print("%s:" % a.template, *e.problems, sep="\n  ", file=sys.stderr)
        return 1
    except (BenchError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    print(*written, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
