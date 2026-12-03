"""EM and IR from simulated currents (roadmap PWR-4).

A simulation gives every device terminal's current (``sim.currents``; ``sim.power_stage`` with
``Point(currents=True)``). ``check`` puts them on a net of the layout (``net.net_resistance``: the net's metal
from its pad to the device terminals) and reports

* **IR drop:** each terminal's voltage from the pad for its peak current, and the worst;
* **current density** per layer, from the average current (electromigration) and from the RMS current (Joule
  heating), in mA per um of width, the largest and where (away from the pad: see ``pad_halo``);
* **EM violations** against limits given as an input, each a box on the layout where the density is over the
  layer's limit (``to_rdb`` writes them as a marker database for KLayout).

The open PDKs publish no EM limits, so there are none built in: the limits are a JSON file the designer gives,
and every result says they are unverified::

    {"source": "my estimate from ...", "avg_mA_per_um": {"li": 0.1, "met1": 1.0, "met2": 1.0, "met3": 2.0},
     "rms_mA_per_um": {"met1": 3.0}}

The currents are magnitudes, all flowing between the pad and the terminals: right on a supply or ground net.
On a net that devices both feed and draw from (a switch node), the result is an upper bound on the IR drop, and
the density is not exact.

    from klayout_tools.power.analysis import em
    r = em.check(layout, top, sidecar, table, "VIN", point["currents"], limits=em.load_limits("em.json"))
    print(em.report(r))
"""

import json

import klayout.db as db

from . import net as netmod


def load_limits(path):
    with open(path) as f:
        data = json.load(f)
    unknown = set(data) - {"source", "avg_mA_per_um", "rms_mA_per_um"}
    if unknown:
        raise ValueError("%s: unknown keys %s" % (path, ", ".join(sorted(unknown))))
    return data


def _boxes(mask, extent, pixel):
    """DBoxes (um) around the connected groups of True pixels in ``mask`` ([iy][ix] over ``extent``)."""
    from scipy import ndimage
    labels, n = ndimage.label(mask)
    left, _, bottom, _ = extent
    out = []
    for sl in ndimage.find_objects(labels):
        ys, xs = sl
        out.append(db.DBox(left + xs.start * pixel, bottom + ys.start * pixel, left + xs.stop * pixel,
                           bottom + ys.stop * pixel))
    return out


def _density(layout, top, sidecar, table, net, currents, stat, pad, pixel):
    amps = {k: v[stat] for k, v in currents.items() if v.get(stat)}
    if not amps:
        return None
    return netmod.net_resistance(layout, top, sidecar, table, net, pad, amps, pixel, density=True)


def check(layout, top, sidecar, table, net, currents, limits=None, pad=None, pixel=None, heatmap=None,
          pad_halo=1.0):
    """{"net", "ir": {"terminals", "worst"}, "density": {stat: {layer: (max mA/um, DPoint)}}, "violations":
    [(stat, layer, mA/um, limit, DBox)], "limits_source", "unverified": True}. ``currents``: {(instance,
    terminal): {"avg", "rms", "peak"}} (A). ``limits``: ``load_limits``' dict, or None for no EM check.
    ``pad_halo`` (um): the density within this distance of the pad is left out: the pad is a point or a
    label's box, where the current converges as it would not into a real pad or via stack."""
    import numpy as np
    out = {"net": net, "density": {}, "violations": [], "unverified": True,
           "limits_source": (limits or {}).get("source", "none given")}
    peak = netmod.net_resistance(layout, top, sidecar, table, net, pad,
                                 {k: v["peak"] for k, v in currents.items() if v.get("peak")}, pixel, heatmap)
    out["ir"] = {"terminals": peak["terminals"], "worst": peak["worst"], "R": peak["R"]}
    out["pixel"] = pixel = peak["pixel"]
    for stat in ("avg", "rms"):
        res = _density(layout, top, sidecar, table, net, currents, stat, pad, pixel)
        if res is None:
            continue
        left, _, bottom, _ = res["extent"]
        ny, nx = next(iter(res["density"].values())).shape
        ys = bottom + (np.arange(ny) + 0.5) * pixel
        xs = left + (np.arange(nx) + 0.5) * pixel
        near = np.zeros((ny, nx), dtype=bool)
        for b in res["pads"]:
            b = b.enlarged(pad_halo, pad_halo)
            near |= ((ys >= b.bottom) & (ys <= b.top))[:, None] & ((xs >= b.left) & (xs <= b.right))[None, :]
        per = {}
        for layer, d in res["density"].items():
            j = np.where(near, 0.0, np.nan_to_num(d)) * 1e3     # mA/um, the pad's halo left out
            if not j.size or j.max() <= 0:
                continue
            iy, ix = np.unravel_index(np.argmax(j), j.shape)
            per[layer] = (float(j.max()), db.DPoint(left + (ix + 0.5) * pixel, bottom + (iy + 0.5) * pixel))
            limit = ((limits or {}).get("%s_mA_per_um" % stat) or {}).get(layer)
            if limit is not None:
                for box in _boxes(j > limit, res["extent"], pixel):
                    sub = j[int(round((box.bottom - bottom) / pixel)):int(round((box.top - bottom) / pixel)),
                            int(round((box.left - left) / pixel)):int(round((box.right - left) / pixel))]
                    out["violations"].append((stat, layer, float(sub.max()), float(limit), box))
        out["density"][stat] = per
    return out


def report(r):
    """Text of ``check``'s result."""
    lines = ["%s: EM and IR from simulated currents (limits: %s; UNVERIFIED, the PDK publishes none)" % (
        r["net"], r["limits_source"])]
    inst, term, v = r["ir"]["worst"]
    lines.append("  IR drop at the peak currents: worst %s.%s %.4g mV (R %.4g ohm from the pad)" % (
        inst, term, v * 1e3, r["ir"]["R"]))
    for stat, per in r["density"].items():
        what = "average (EM)" if stat == "avg" else "RMS (heating)"
        for layer, (j, at) in sorted(per.items()):
            lines.append("  %-14s %-5s max %.4g mA/um at (%.2f, %.2f)" % (what, layer, j, at.x, at.y))
    if r["violations"]:
        lines.append("  over the limits:")
        for stat, layer, j, limit, box in r["violations"]:
            lines.append("    %s %s: %.4g mA/um > %.4g at %s" % (stat, layer, j, limit, box))
    elif r["limits_source"] != "none given":
        lines.append("  nothing over the limits")
    return "\n".join(lines)


def to_rdb(results, path, top_name, dbu=0.001):
    """Write the violations of several ``check`` results as a KLayout marker database (one category per stat
    and layer)."""
    import klayout.rdb as rdb
    r = rdb.ReportDatabase("EM (unverified limits)")
    cell = r.create_cell(top_name)
    cats = {}
    for res in results:
        for stat, layer, j, limit, box in res["violations"]:
            key = "%s %s %s" % (res["net"], stat, layer)
            if key not in cats:
                cats[key] = r.create_category("EM %s: %s current on %s over %.4g mA/um (unverified)" % (
                    res["net"], stat, layer, limit))
            item = r.create_item(cell.rdb_id(), cats[key].rdb_id())
            item.add_value(box)
            item.add_value("%.4g mA/um" % j)
    r.save(path)
    return path
