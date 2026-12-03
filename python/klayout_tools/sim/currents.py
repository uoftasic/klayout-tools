"""Device terminal currents from a transient simulation (roadmap PWR-4: what EM and IR checks map onto the
layout).

ngspice names a MOS inside a subcircuit instance ``@m.<path>.<instance>.m<model>[id]`` (the sky130 devices are
subcircuits around one BSIM model), and saves it with ``.options savecurrents``. ``probes`` writes, for every
MOS of the cell under test, measurements of its drain current over a window: the average (what electromigration
sees), the RMS (what heats the metal) and the largest magnitude (the worst IR drop). ``terminal_currents`` turns
the results back into {(instance, terminal): {"avg", "rms", "peak"}}, magnitudes: the source carries the drain
current (gate and body currents are left out). ngspice's sign of ``[id]`` is not a reliable direction across
device types (both switches of the buck read positive), so the EM and IR checks take magnitudes, which is right
on a supply net, where all the current flows between the pad and the devices.

    lines, names = currents.probes(subckts, "buck", "X1", t1, t2)  # into the testbench's control block
    currents.terminal_currents(results, names)                     # after simulating

``sim.power_stage`` does both with ``Point(currents=True)``.
"""

import re

from . import config as configs

MOS = re.compile(r"(^|_)[np]fet", re.I)


def devices(subckts, cell):
    """[(instance, model)] of the MOS in ``cell``'s schematic subcircuit (one level: what the layout's
    terminals are)."""
    _, body, _ = subckts[cell]
    out = []
    for line in body:
        if configs._is_instance(line):
            model = configs.instance_cell(line)
            if model and MOS.search(model) and model not in subckts:
                out.append((configs._words(line)[0], model))
    return out


def _name(instance, stat):
    return "i_%s_%s" % (re.sub(r"\W", "_", instance.lower()), stat)


def probes(subckts, cell, dut, t1, t2):
    """(control lines, {measurement name: (instance, stat)}) for every MOS of ``cell`` under the testbench
    instance ``dut`` (e.g. "X1"), over [t1, t2]."""
    lines, names = [], {}
    w = "from=%.6g to=%.6g" % (t1, t2)
    for inst, model in devices(subckts, cell):
        vec = "@m.%s.%s.m%s[id]" % (dut.lower(), inst.lower(), model.lower())
        tag = re.sub(r"\W", "_", inst.lower())
        lines.append("let id_%s = %s" % (tag, vec))
        lines.append("meas tran %s avg id_%s %s" % (_name(inst, "avg"), tag, w))
        lines.append("meas tran %s rms id_%s %s" % (_name(inst, "rms"), tag, w))
        lines.append("meas tran %s max id_%s %s" % (_name(inst, "max"), tag, w))
        lines.append("meas tran %s min id_%s %s" % (_name(inst, "min"), tag, w))
        for stat in ("avg", "rms", "max", "min"):
            names[_name(inst, stat)] = (inst, stat)
    return lines, names


def terminal_currents(results, names):
    """{(instance, "D" | "S"): {"avg", "rms", "peak"}} (A, into the terminal positive) from the measured
    ``results`` and ``probes``' names."""
    per = {}
    for key, (inst, stat) in names.items():
        if key in results:
            per.setdefault(inst, {})[stat] = results[key]
    out = {}
    for inst, s in per.items():
        if "avg" not in s:
            continue
        peak = max(abs(s.get("max", 0.0)), abs(s.get("min", 0.0)))
        d = {"avg": abs(s["avg"]), "rms": abs(s.get("rms", s["avg"])), "peak": peak}
        out[(inst, "D")] = d
        out[(inst, "S")] = dict(d)
    return out
