"""Power-stage testbench templates (roadmap SIM-3): efficiency against load, a loss split, dead time and gate-drive
energy for a half bridge, from its schematic or (through ``sim.config``) its extracted layout.

The cell under test is a subcircuit with an input supply, a ground, a switch node and one gate-drive input per
switch (``PowerStage``; the inputs turn their switch on when high, as the buck reference's driver chains do).
Optionally it has a separate driver supply, whose power is then the gate-drive power. The template drives the
two inputs with non-overlapping pulses (``dead`` between them), filters the switch node with an LC filter into a
resistive load, starts the inductor and capacitor at the expected steady state, and measures the last
``periods`` switching periods:

* ``pin``, ``pout``, ``eff``, ``vout_avg``, ``ripple``, ``iout``: input and output power, efficiency, output voltage,
  its peak-to-peak ripple and the load current. ``pout`` is the load's power plus what the filter stored over
  the window (``de``), so a window shorter than the LC's own period still gives the efficiency right;
* ``sw_tr``, ``sw_tf``: the switch node's 10-90% rise and fall times in the last period, of its on level
  ``sw_on`` (the supply less the high side's drop);
* ``t_diode``: the time per period the switch node spends below ground or above the supply by more than 0.3 V,
  that is, on a body diode (too much dead time), and ``sw_min``, ``sw_max``;
* ``p_drv``: the driver supply's power, when the cell has one;
* with ``Point(currents=True)``, ``currents``: every MOS terminal's average, RMS and peak current
  (``sim.currents``), for the EM and IR checks (``power.analysis.em``).

``sweep`` runs one point per load (in parallel), and ``loss_split`` fits the loss ``pin - pout`` against the
load current as ``a + b I + c I²``: ``a`` is the loss that does not depend on the load (gate drive, the switch
node's capacitance charged every cycle, the drivers' shoot-through, and the inductor's ripple current through
the switches, which flows at any load), ``b I`` grows with the current switched
(voltage and current overlapping in the transitions, the diode), ``c`` is the effective conduction resistance.
``dead_sweep`` runs one load over several dead times.

    from klayout_tools.sim import power_stage as ps
    stage = ps.PowerStage("buck", "designs/buck/sky130A/buck.spice", vin="VIN", gnd="PGND", sw="SW", hs="HSON",
                          ls="LSON")
    points = ps.sweep(stage, loads=[36, 18, 9, 4.5], work=work)       # ohm
    ps.loss_split(points)                                             # {"a_W", "b_V", "c_ohm", ...}
"""

import math
import os
from dataclasses import dataclass, field

from . import config as configs
from . import currents as device_currents
from . import pvt



@dataclass
class PowerStage:
    cell: str
    netlist: str                 # the SPICE file with the cell's subcircuit (the schematic view)
    vin: str
    gnd: str
    sw: str
    hs: str                      # high-side gate-drive input, high = on
    ls: str                      # low-side gate-drive input, high = on
    drv: str = None              # a separate driver supply, if the cell has one
    pdk: str = "sky130A"
    layout: str = None           # the layout the extracted views come from (default: <cell>.gds by the netlist)


@dataclass
class Point:
    vin: float = 1.8
    freq: float = 5e6
    duty: float = 0.5
    dead: float = 5e-9           # between one input falling and the other rising
    edge: float = 1e-9           # input rise and fall time
    vdrv: float = None           # driver supply (default: vin)
    load: float = 9.0            # ohm
    L: float = 1e-6
    C: float = 1e-6
    periods: int = 20            # measured
    settle: int = 30             # before measuring
    corner: str = "tt"           # MOS corner, by sim.pvt's names (tt, ss, ff, sf, fs) on every PDK
    temp: float = None           # C (default: ngspice's 27)
    step: float = None           # maximum time step (default: period / 1000)
    currents: bool = False       # measure every MOS's drain current (sim.currents): result["currents"]
    extra: dict = field(default_factory=dict)


def _num(x):
    return "%.6g" % x


def testbench(stage, p):
    """The testbench text for ``stage`` at operating point ``p``."""
    ports = configs.read_subckts(stage.netlist).get(stage.cell)
    if ports is None:
        raise configs.ConfigError("%s: no subcircuit %s" % (stage.netlist, stage.cell))
    ports = ports[0]
    vdrv = p.vdrv if p.vdrv is not None else p.vin
    roles = {stage.vin: "vin", stage.gnd: "0", stage.sw: "sw", stage.hs: "hs", stage.ls: "ls"}
    if stage.drv:
        roles[stage.drv] = "vdrv"
    missing = [r for r in roles if r not in ports]
    if missing:
        raise configs.ConfigError("%s has no port %s" % (stage.cell, ", ".join(missing)))
    nodes = [roles.get(port, "nc_" + port.lower()) for port in ports]
    T = 1.0 / p.freq
    t_on = p.duty * T
    hs_width = t_on - p.edge
    ls_start = t_on + p.dead
    ls_width = T - t_on - 2 * p.dead - p.edge
    if hs_width <= 0 or ls_width <= 0:
        raise ValueError("duty %.3g and dead time %.3g ns leave no on time at %.3g MHz" % (
            p.duty, p.dead * 1e9, p.freq / 1e6))
    vout = p.duty * p.vin
    t1 = (p.settle) * T
    t2 = (p.settle + p.periods) * T
    step = p.step or T / 1000
    models = pvt.Condition(p.corner, p.vin, 27.0 if p.temp is None else p.temp).model_lines(stage.pdk)
    if p.temp is not None:
        models.append(".temp %s" % _num(p.temp))
    lines = [
        "* power stage %s: %.3g MHz, D %.3g, dead %.3g ns, load %.4g ohm (klayout-tools sim.power_stage)" % (
            stage.cell, p.freq / 1e6, p.duty, p.dead * 1e9, p.load),
        *models,
        ".include %s" % os.path.abspath(stage.netlist),
        "VIN vin 0 %s" % _num(p.vin),
        "VHS hs 0 PULSE(0 %s 0 %s %s %s %s)" % (_num(vdrv), _num(p.edge), _num(p.edge), _num(hs_width), _num(T)),
        "VLS ls 0 PULSE(0 %s %s %s %s %s %s)" % (_num(vdrv), _num(ls_start), _num(p.edge), _num(p.edge),
                                                 _num(ls_width), _num(T)),
        "X1 %s %s" % (" ".join(nodes), stage.cell),
        "LF sw vout %s ic=%s" % (_num(p.L), _num(vout / p.load)),
        "CF vout 0 %s ic=%s" % (_num(p.C), _num(vout)),
        "RL vout 0 %s" % _num(p.load),
    ]
    if stage.drv:
        lines.insert(4, "VDRV vdrv 0 %s" % _num(vdrv))
    lines += ["%s %s" % (k, v) for k, v in p.extra.items()]
    w = "from=%s to=%s" % (_num(t1), _num(t2))
    lines += [
        ".control",
        "tran %s %s uic" % (_num(step), _num(t2 + 0.02 * T)),          # a little past the window: at= its end
        "let p_in = -i(VIN)*v(vin)",
        "meas tran pin avg p_in %s" % w,
        "let p_load = v(vout)*v(vout)/%s" % _num(p.load),
        "meas tran p_load avg p_load %s" % w,
        # energy stored in the filter at both ends of the window: what went into it counts as output, so a
        # window shorter than the LC's own period still measures the efficiency right
        "let il = i(LF)",
        "meas tran vc1 find v(vout) at=%s" % _num(t1),
        "meas tran vc2 find v(vout) at=%s" % _num(t2),
        "meas tran il1 find il at=%s" % _num(t1),
        "meas tran il2 find il at=%s" % _num(t2),
        "let de = (0.5*%s*(vc2*vc2 - vc1*vc1) + 0.5*%s*(il2*il2 - il1*il1)) / %s" % (_num(p.C), _num(p.L),
                                                                                      _num(t2 - t1)),
        "let pout = p_load + de",
        "print de",
        "print pout",
        "meas tran vout_avg avg v(vout) %s" % w,      # not "vout": a vector of that name hides the node
        "meas tran ripple pp v(vout) %s" % w,
        "meas tran sw_min min v(sw) %s" % w,
        "meas tran sw_max max v(sw) %s" % w,
        "let diode = (v(sw) < -0.3) + (v(sw) > %s)" % _num(p.vin + 0.3),
        "meas tran diode_time integ diode %s" % w,
        "let t_diode = diode_time / %d" % p.periods,
        "print t_diode",
        "let eff = pout / pin",
        "print eff",
        "let iout = vout_avg / %s" % _num(p.load),
        "print iout",
        # in the last period, 10-90% of the switch node's on level (under the supply by the high side's drop):
        # the rise when the high side turns on, the fall when it turns off
        "meas tran sw_on avg v(sw) from=%s to=%s" % (_num(t2 - T + 0.3 * t_on), _num(t2 - T + 0.7 * t_on)),
        "let sw_lo = 0.1 * sw_on",
        "let sw_hi = 0.9 * sw_on",
        "meas tran sw_tr trig v(sw) val=$&sw_lo td=%s rise=1 targ v(sw) val=$&sw_hi td=%s rise=1" % (
            _num(t2 - T), _num(t2 - T)),
        "meas tran sw_tf trig v(sw) val=$&sw_hi td=%s fall=1 targ v(sw) val=$&sw_lo td=%s fall=1" % (
            _num(t2 - T + t_on / 2), _num(t2 - T + t_on / 2)),
    ]
    if stage.drv:
        lines += ["let p_d = -i(VDRV)*v(vdrv)", "meas tran p_drv avg p_d %s" % w]
    if p.currents:
        lines.insert(lines.index(".control"), ".options savecurrents")
        lines += _probes(stage, p)[0]
    lines += [".endc", ".end", ""]
    return "\n".join(lines)


def _window(p):
    T = 1.0 / p.freq
    return p.settle * T, (p.settle + p.periods) * T


def _probes(stage, p):
    subckts = configs.read_subckts(stage.netlist)
    return device_currents.probes(subckts, stage.cell, "X1", *_window(p))


def _prepare_point(stage, p, cfg, work, label, extract):
    """Write the point's testbench and assemble its deck: (deck, notes)."""
    os.makedirs(work, exist_ok=True)
    tb = os.path.join(work, "%s_%s.spice" % (stage.cell, label))
    with open(tb, "w") as f:
        f.write(testbench(stage, p))
    cfg = cfg or configs.Config()
    if stage.cell not in cfg.layouts:
        gds = stage.layout or os.path.join(os.path.dirname(os.path.abspath(stage.netlist)), stage.cell + ".gds")
        if os.path.isfile(gds):
            cfg = configs.Config(cfg.default, cfg.cells, cfg.instances, dict(cfg.layouts, **{stage.cell: gds}),
                                 cfg.substrate, cfg.views, cfg.base)
    return configs.assemble(tb, cfg, os.path.join(work, label), label=cfg.default, extract=extract)


def _finish_point(stage, p, out, deck):
    out = dict(out)
    if p.currents:
        out["currents"] = device_currents.terminal_currents(out, _probes(stage, p)[1])
    out.update(load=p.load, dead=p.dead, freq=p.freq, deck=deck)
    if "p_drv" in out:
        out["e_gate"] = out["p_drv"] / p.freq
    return out


def _run_point(stage, p, cfg, work, label, extract, threads=None):
    deck, notes = _prepare_point(stage, p, cfg, work, label, extract)
    return _finish_point(stage, p, configs.simulate(deck, threads=threads), deck), notes


def _points(stage, plist, cfg, work, labels, extract, parallel, resume=True):
    """Every point through ``sim.runner``: decks assembled one after another (an extraction happens once, for
    the first), then run side by side, one ngspice thread each (five runs at the installed 8 threads each took
    over 10 minutes on 22 cores, one run alone at one thread 38 s), after a smoke run, resuming points whose
    run records are current. Raises RuntimeError naming the points that failed."""
    from . import runner
    decks, notes = [], set()
    for k, (p, label) in enumerate(zip(plist, labels)):
        deck, ns = _prepare_point(stage, p, cfg, work, label, extract and k == 0)
        decks.append(deck)
        notes.update(ns)
    outcomes = runner.run_many(decks, parallel=parallel, resume=resume)
    failed = [(label, o.error) for label, o in zip(labels, outcomes) if not o.ok]
    if failed:
        raise RuntimeError("; ".join("%s: %s" % f for f in failed))
    return [_finish_point(stage, p, o.results, o.deck) for p, o in zip(plist, outcomes)], sorted(notes)


def sweep(stage, loads, work, point=None, cfg=None, extract=False, parallel=None):
    """One point per load (ohm): ([result], notes), results in the order of ``loads``."""
    point = point or Point()
    plist = [Point(**dict(point.__dict__, load=r)) for r in loads]
    return _points(stage, plist, cfg, work, ["load_%g" % r for r in loads], extract, parallel)


def dead_sweep(stage, deads, work, point=None, cfg=None, extract=False, parallel=None):
    """One point per dead time (s) at ``point``'s load: ([result], notes)."""
    point = point or Point()
    plist = [Point(**dict(point.__dict__, dead=d)) for d in deads]
    return _points(stage, plist, cfg, work, ["dead_%gns" % (d * 1e9) for d in deads], extract, parallel)


def loss_split(points):
    """Fit ``pin - pout = a + b I + c I²`` over the points (at least three loads), each term non-negative:
    {"a_W", "b_V", "c_ohm", "residual_W", "e_fixed_J"} (``e_fixed_J``: ``a`` per switching cycle). With few
    loads over a narrow range, ``a`` and ``b`` trade off; spread the loads, down to a light one."""
    import numpy as np
    if len(points) < 3:
        raise ValueError("the loss split needs at least three loads")
    i = np.array([p["iout"] for p in points])
    loss = np.array([p["pin"] - p["pout"] for p in points])
    from scipy.optimize import nnls
    A = np.vstack([np.ones_like(i), i, i * i]).T
    (a, b, c), _ = nnls(A, loss)           # each term is a loss: none is negative
    resid = float(np.max(np.abs(A @ np.array([a, b, c]) - loss)))
    return {"a_W": float(a), "b_V": float(b), "c_ohm": float(c), "residual_W": resid,
            "e_fixed_J": float(a) / points[0]["freq"]}


def table(points, keys=("load", "dead", "iout", "vout_avg", "pin", "pout", "eff", "sw_tr", "sw_tf", "t_diode", "sw_min",
                        "p_drv")):
    keys = [k for k in keys if any(k in p for p in points)]
    unit = {"dead": 1e9, "sw_tr": 1e9, "sw_tf": 1e9, "t_diode": 1e9, "pin": 1e3, "pout": 1e3, "p_drv": 1e3,
            "iout": 1e3}
    head = {"dead": "dead ns", "sw_tr": "tr ns", "sw_tf": "tf ns", "t_diode": "diode ns", "pin": "pin mW",
            "pout": "pout mW", "p_drv": "pdrv mW", "iout": "iout mA", "load": "load ohm", "vout_avg": "vout"}
    lines = ["".join("%11s" % head.get(k, k) for k in keys)]
    for p in points:
        lines.append("".join("%11s" % ("—" if k not in p or p[k] is None or (isinstance(p[k], float) and
                                                                               math.isnan(p[k]))
                                        else "%.4g" % (p[k] * unit.get(k, 1))) for k in keys))
    return "\n".join(lines)
