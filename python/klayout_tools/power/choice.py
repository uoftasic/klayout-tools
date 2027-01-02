"""The cell one schematic device is drawn as: PWR_FINGER or HW_FET for a FET (roadmap SCH-2), DECAP for a decoupling
capacitor (GEN-3).

The schematic importer puts another cell in for one device through an **override** entry in the layout's sidecar
(``schematic.importer.plan``, ``schematic.devmap``). An override's parameters are expressions over the device's
W, L, nf and m, which covers PWR_FINGER (W = W·m, w_finger = W/nf); a waffle's nx and ny are not a formula of W,
so ``override`` sizes it here and writes them as fixed values:

    from klayout_tools.power import choice
    choice.override("finger", "pfet_01v8")
    choice.override("waffle", "nfet_01v8", W=1000.0)           # nx, ny for the closest W_total

``size_waffle`` picks the (nx, ny) whose drawn W_total is closest to the target: the gate count of an nx × ny
waffle is 2·nx·ny − nx − ny, so a quick estimate ranks the candidates and the best few are drawn up to their poly
to get their exact W; the closest is then built in full (``full=False`` skips that, for a preview). The body of a waffle is always its source; ``override`` refuses a waffle for a device whose bulk is
another net (``body_on_source``).
"""

import math

from . import waffle as wf

KINDS = ("finger", "waffle")
# device models each kind can draw on sky130A (power-device-choice.md: 10.5 V only as fingers, 16 V LDMOS only as
# a waffle)
ALLOWED = {
    "finger": {"nfet_01v8", "pfet_01v8", "nfet_01v8_lvt", "pfet_01v8_lvt", "pfet_01v8_hvt", "nfet_g5v0d10v5",
               "pfet_g5v0d10v5"},
    "waffle": {"nfet_01v8", "pfet_01v8", "nfet_01v8_lvt", "pfet_01v8_lvt", "pfet_01v8_hvt", "nfet_g5v0d10v5",
               "pfet_g5v0d10v5", "pfet_g5v0d16v0"},
}


class ChoiceError(ValueError):
    pass


def gates(nx, ny):
    """Gate segments of an nx × ny waffle."""
    return 2 * nx * ny - nx - ny


def _w(params, steps=wf.STEPS):
    w = wf.build(params, steps)
    return w.report["W_total_um"], w


# the drawn W of a waffle is fixed once its diffusion and poly are drawn (waffle step "poly", milliseconds even
# for a 2000 um FET); the full cell (contacts, gate strap, runners, buses: about 30 s at 14 x 22) is built only to
# make sure the chosen size draws
_FAST = ("poly",)
_sizes = {}


def size_waffle(W, device="nfet_01v8", tol=0.05, P=4.0, max_n=60, check=3, full=True, **kw):
    """{"nx", "ny", "W", "error", "bbox_um"} of the waffle closest to ``W`` (µm): nx ≤ ny, near square. Raises
    ChoiceError when the closest is further than ``tol`` (relative) from the target. ``full=False``: the sizes
    are compared on the drawn diffusion and poly only (exact W, fast enough for a dialog's preview; ``bbox_um`` is
    then that of the diffusion and poly) and the full cell is not built; with ``full`` the closest size whose full
    cell draws is returned. Results are kept for the session."""
    key = (W, device, tol, P, max_n, check, full, tuple(sorted(kw.items())))
    if key not in _sizes:
        _sizes[key] = _size_waffle(W, device, tol, P, max_n, check, full, **kw)
    return dict(_sizes[key])


def _size_waffle(W, device, tol, P, max_n, check, full, **kw):
    probe_n = 4
    w_probe, _ = _w(wf.WaffleParams(device=device, nx=probe_n, ny=probe_n, P=P, **kw), _FAST)
    per_gate = w_probe / gates(probe_n, probe_n)
    cands = []
    for nx in range(1, max_n + 1):
        for ny in range(nx, min(max_n, 2 * nx + 1) + 1):           # no more than 2:1
            est = per_gate * gates(nx, ny)
            cands.append((abs(est - W) / W, nx, ny))
    cands.sort()
    sized = []
    for _, nx, ny in cands[:check]:
        try:
            got, w = _w(wf.WaffleParams(device=device, nx=nx, ny=ny, P=P, **kw), _FAST)
        except wf.WaffleError:
            continue
        sized.append(((got - W) / W, nx, ny, got, w.report["bbox_um"]))
    sized.sort(key=lambda c: abs(c[0]))
    best = None
    for err, nx, ny, got, bbox in sized:
        if full:
            try:
                _, w = _w(wf.WaffleParams(device=device, nx=nx, ny=ny, P=P, **kw))
            except wf.WaffleError:
                continue
            bbox = w.report["bbox_um"]
        best = {"nx": nx, "ny": ny, "W": got, "error": err, "bbox_um": bbox}
        break
    if best is None:
        raise ChoiceError("no waffle of %s draws near W %.4g um" % (device, W))
    if abs(best["error"]) > tol:
        raise ChoiceError("the closest waffle of %s to W %.4g um is %dx%d with W %.4g um (%+.1f%%)" % (
            device, W, best["nx"], best["ny"], best["W"], 100 * best["error"]))
    return best


def override(kind, device, W=None, body_on_source=True, size=None, **waffle_kw):
    """The sidecar override entry that draws one FET as ``kind``. ``W`` (µm, the device's W·m) is needed for a
    waffle. ``body_on_source``: whether the netlist ties the device's bulk to its source. ``size``: a waffle's
    (nx, ny) when already known (it is built once to check it is within the tolerance of ``W``)."""
    if kind not in KINDS:
        raise ChoiceError("power device kind must be one of %s, not %r" % (", ".join(KINDS), kind))
    if device not in ALLOWED[kind]:
        raise ChoiceError("%s cannot be drawn as a %s" % (device, kind))
    if kind == "finger":
        return {"library": "sky130_tools", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
                "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"},
                "fixed": {"device": device, "bus_metals": "met2,met3", "body_to_source": bool(body_on_source)}}
    if not body_on_source:
        raise ChoiceError("a waffle ties its body to its source; this %s's bulk is another net" % device)
    if W is None:
        raise ChoiceError("a waffle needs the device's W (W·m)")
    if size is not None:
        nx, ny = size
        got, w = _w(wf.WaffleParams(device=device, nx=nx, ny=ny, **{k: v for k, v in waffle_kw.items()
                                                                   if k not in ("tol", "max_n", "check")}))
        err = (got - W) / W
        if abs(err) > waffle_kw.get("tol", 0.05):
            raise ChoiceError("a %dx%d waffle of %s has W %.4g um, %+.1f%% from %.4g" % (nx, ny, device, got,
                                                                                         100 * err, W))
        size = {"nx": nx, "ny": ny, "W": got, "error": err, "bbox_um": w.report["bbox_um"]}
    else:
        size = size_waffle(W, device, **waffle_kw)
    fixed = {"device": device, "nx": size["nx"], "ny": size["ny"]}
    fixed.update({k: v for k, v in waffle_kw.items() if k in ("P",)})
    return {"library": "sky130_tools", "cell": "HW_FET", "kind": "labels", "terminals": ["D", "G", "S", "S"],
            "params": {"L": "L"}, "fixed": fixed, "choice": {"kind": "waffle", "W_target": W, "W": size["W"],
                                                              "error": round(size["error"], 4)}}


# -- the chooser (SCH-2): one row per FET of a linked schematic ------------------------------------------------
MANY = 20                  # copies from which the import report points to Device setup
# the shape of a cell: a finger cell's (None, 1 and 0 draw the schematic's own fingers) and a decap's (None, 0 and 1:
# fingers of about 10 um, in the rows that make the block about square)
SHAPES = {"finger": ("w_finger", "rows", "grid_w"), "decap": ("w_finger", "rows", "aspect")}
STANDARD = "standard"      # the device map's own cell (a Magic MOS, its m copies as separate instances)
CELLS = {"PWR_FINGER": "finger", "HW_FET": "waffle", "DECAP": "decap"}


def model_name(model):
    """The device map's short name of a SPICE model: ``nfet_01v8`` for ``sky130_fd_pr__nfet_01v8``."""
    return model.split("__")[-1].lower()


def device_rows(circuit, pdk, overrides=None):
    """[{"name", "model", "W" (um, W·m; a MIM capacitor's of one unit), "L", "m", "allowed" (kinds, STANDARD first),
    "kind", "body_on_source", "size" (a waffle's (nx, ny) or None), "shape" (a finger cell's or a decap's,
    ``shape_of``, or None), "decap" (the override that draws it as a DECAP, or None)}] for every device of
    ``circuit`` that another cell can draw: on sky130A the FETs of the power cells (PWR-7 and PWR-8 port the devices),
    on both PDKs the MIM capacitors and the FETs wired as decoupling capacitors."""
    from klayout_tools.schematic.devmap import DeviceMap

    from . import decap
    overrides = overrides or {}
    dm = DeviceMap.load(pdk)
    rows = []
    for dev in circuit.devices:
        short = model_name(dev.model)
        allowed = [k for k in KINDS if pdk == "sky130A" and len(dev.nodes) >= 4 and short in ALLOWED[k]]
        entry, block = dm.entry(dev.model), None
        if entry and decap.kind_of(entry.get("cell", "")[len(decap.pdk_rules.get(pdk).model_prefix):], pdk):
            try:
                block = decap.override(entry, dev.nodes, pdk)
                allowed.append("decap")
            except decap.DecapError:            # not wired as one
                pass
        current = overrides.get(dev.name) or {}
        if not allowed and current.get("cell") != "DECAP":      # a decap rewired since is listed, to change it back
            continue
        fixed = current.get("fixed") or {}
        row = {"name": dev.name, "model": short, "pdk": pdk, "allowed": [STANDARD] + allowed,
               "kind": CELLS.get(current.get("cell"), STANDARD), "decap": block,
               "size": (fixed["nx"], fixed["ny"]) if "nx" in fixed else None, "shape": shape_of(current)}
        if block and len(dev.nodes) < 4:        # a MIM capacitor, its parameters as the map names them
            v = dm.resolve(dev, circuit.scale, block)[1]
            row.update(W=v["w"], L=v["l"], m=v["m"], w=v["w"], nf=1, body_on_source=False)
        else:
            vals = {k.lower(): v for k, v in dm.values(dev, circuit.scale).items()}
            m = int(round(vals.get("m", 1) or 1))
            row.update(W=round(vals.get("w", 0.0) * m, 6), L=vals.get("l"), m=m, w=vals.get("w", 0.0),
                       nf=int(round(vals.get("nf", 1) or 1)), body_on_source=dev.nodes[3] == dev.nodes[2])
        rows.append(row)
    return rows


def shape_of(entry):
    """The shape an override draws, with the keys of ``SHAPES``: {"w_finger" (um; None: the schematic's W / nf, or a
    decap's automatic one), "rows", "grid_w" or "aspect"}, or None for a cell without one."""
    kind = CELLS.get((entry or {}).get("cell"))
    if kind not in SHAPES:
        return None
    fixed = entry.get("fixed") or {}
    if kind == "decap":
        return full_shape({"w_finger": fixed.get("finger_w"), "rows": fixed.get("rows"),
                           "aspect": fixed.get("aspect")}, kind)
    return full_shape({k: fixed.get(k) for k in SHAPES[kind]}, kind)


def full_shape(shape=None, kind="finger"):
    """``shape`` with every key of ``SHAPES[kind]``, the missing ones at their defaults."""
    s = dict(shape or {})
    unknown = set(s) - set(SHAPES[kind])
    if unknown:
        raise ChoiceError("the shape of a %s has %s, not %s" % (
            "finger cell" if kind == "finger" else kind, ", ".join(SHAPES[kind]), ", ".join(sorted(unknown))))
    out = {"w_finger": float(s["w_finger"]) if s.get("w_finger") else None}
    if kind == "decap":
        return dict(out, rows=int(s.get("rows") or 0), aspect=float(s.get("aspect") or 1.0))
    return dict(out, rows=int(s.get("rows") or 1), grid_w=float(s.get("grid_w") or 0.0))


def shape_for(shape, kind):
    """``shape`` if it can be one of ``kind``; None when it is another kind's (set before the kind was changed)."""
    other = {k for keys in SHAPES.values() for k in keys} - set(SHAPES.get(kind, ()))
    return None if shape is None or set(shape) & other else shape


def with_shape(entry, shape):
    """A PWR_FINGER or DECAP override set to ``shape``; the rest of it stays. A decap's defaults are written only over
    a value it had, so a shape set on the block itself survives an update."""
    kind = CELLS[entry["cell"]]
    s = full_shape(shape, kind)
    params, fixed = dict(entry["params"]), dict(entry["fixed"])
    if kind == "decap":
        for name, v, default in (("finger_w", s["w_finger"] or 0.0, 0.0), ("rows", s["rows"], 0),
                                 ("aspect", s["aspect"], 1.0)):
            if v != default or name in fixed:
                fixed[name] = v
        return dict(entry, fixed=fixed)
    fixed.update(rows=s["rows"], grid_w=s["grid_w"])
    if s["w_finger"]:
        params.pop("w_finger", None)
        fixed["w_finger"] = s["w_finger"]
    else:
        fixed.pop("w_finger", None)
        params["w_finger"] = "W / nf"
    return dict(entry, params=params, fixed=fixed)


def decap_size(row, shape=None):
    """``decap.sized`` of one row drawn as a DECAP of ``shape``: ChoiceError when it can't be."""
    from . import decap
    s = full_shape(shape, "decap")
    if row["decap"] is None:
        raise ChoiceError("%s is not wired as a decoupling capacitor" % row["name"])
    device = row["decap"]["fixed"]["device"]
    if s["w_finger"] and decap.kind_of(device, row["pdk"]) == "mim":
        raise ChoiceError("a MIM capacitor has no fingers: its units stay as in the schematic")
    try:
        return decap.sized(device, row["w"], row["L"], row["m"], row["pdk"], finger_w=s["w_finger"] or 0.0,
                           rows=s["rows"], aspect=s["aspect"])
    except decap.DecapError as e:
        raise ChoiceError(str(e)) from e


def finger_size(row, shape=None):
    """``finger.size`` of one row drawn as a PWR_FINGER of ``shape``. ChoiceError for a shape it can't draw."""
    from . import finger, finger_pcell
    s = full_shape(shape)
    v = {"device": row["model"], "W": row["W"], "w_finger": s["w_finger"] or row["w"] / row["nf"],
         "L": row["L"] or 0.0, "bus_w": 2.0, "tiles": 0, "rows": s["rows"], "grid_w": s["grid_w"]}
    why = finger_pcell.check(v)
    if why:
        raise ChoiceError(why)
    try:
        return finger.size(v["device"], v["W"], v["w_finger"], v["L"] or finger_pcell.lmin(v["device"]), v["rows"])
    except ValueError as e:
        raise ChoiceError(str(e)) from e


def suggested_kind(row):
    """The one cell to draw all of a device's copies as: a decap when it is wired as one, else a finger cell (None:
    neither can draw it)."""
    return next((k for k in ("decap", "finger") if k in row["allowed"]), None)


def suggest_shape(row, kind="finger"):
    """A shape to start from. A decap's default: about square. A finger cell's: one that makes it about as wide as it
    is high: the schematic's finger, kept within 5 to 20 um, in as many rows as that takes, and a 2 um met3/met4 grid
    once the whole finger is over 20 um, where the met2 fingers alone would set Ron. It says nothing about the pads'
    places."""
    if kind == "decap":
        return full_shape(None, kind)
    wf = min(max(row["w"] / row["nf"], 5.0), 20.0)
    try:
        w, h = finger_size(row, {"w_finger": wf})["bbox_um"]
    except ChoiceError:
        return full_shape()             # less than one such finger
    about = int(math.sqrt(w / h))       # n rows are about n times as high and as much narrower
    best = None
    for rows in range(max(1, about - 1), about + 3):
        try:
            w, h = finger_size(row, {"w_finger": wf, "rows": rows})["bbox_um"]
        except ChoiceError:
            break
        off = max(w / h, h / w)
        if best is None or off < best[0]:
            best = (off, rows)
    shape = full_shape({"w_finger": wf, "rows": best[1]})
    if wf * shape["rows"] > 20.0:
        shape["grid_w"] = 2.0
    return shape


def many_copies(circuit, pdk, overrides=None):
    """{device: m} of the devices drawn as ``MANY`` or more separate copies that one cell could draw."""
    return {r["name"]: r["m"] for r in device_rows(circuit, pdk, overrides) if r["kind"] == STANDARD and r["m"] >= MANY}


def preview(row, kind, shape=None):
    """What ``kind`` draws for one row: {"kind", "W", "nx", "ny", "error", "bbox_um"} for a waffle, {"kind", "W",
    "nf", "w_finger", "tiles", "rows", "bbox_um"} for a finger cell of ``shape`` (default: the row's), {"kind", "W",
    "bbox_um", "C_fF", "text"} for a decap of ``shape``, {"kind", "W"} otherwise. ChoiceError when
    the kind cannot draw it (the model, the nets, the shape, or no waffle near W)."""
    if kind not in row["allowed"]:
        raise ChoiceError("%s cannot be drawn as a %s" % (row["model"], kind))
    shape = shape_for(row.get("shape") if shape is None else shape, kind)
    if kind == "finger":
        return dict(finger_size(row, shape), kind=kind, W=row["W"])
    if kind == "decap":
        f = decap_size(row, shape)
        parts = "%d rows of %d fingers of %g µm" % (f.rows, f.cols, f.unit_w) if f.kind == "mos" else \
            "%d units in %d rows" % (row["m"], f.rows)
        return {"kind": kind, "W": row["W"], "bbox_um": (round(f.bbox.width(), 3), round(f.bbox.height(), 3)),
                "C_fF": f.C_fF, "text": "%.1f × %.1f µm, %.3g pF, %s" % (f.bbox.width(), f.bbox.height(),
                                                                       f.C_fF / 1000, parts)}
    if kind != "waffle":
        return {"kind": kind, "W": row["W"]}
    if not row["body_on_source"]:
        raise ChoiceError("a waffle ties its body to its source; %s's bulk is another net" % row["name"])
    size = size_waffle(row["W"], row["model"], full=False)       # a dialog's preview: no full build
    return dict(size, kind=kind)


def overrides_for(rows, kinds, overrides=None, shapes=None):
    """``overrides`` with the cells of ``kinds`` {device: kind} set: STANDARD drops a device's override, the others
    write one (``override``, ``decap.override``). Devices not in ``kinds`` keep what they had. ``shapes`` {device:
    shape}: of the finger cells and decaps (``with_shape``); one without keeps its own."""
    out = dict(overrides or {})
    by_name = {r["name"]: r for r in rows}
    for name, kind in kinds.items():
        row = by_name.get(name)
        if row is None:
            raise ChoiceError("%s is not a device another cell can draw" % name)
        if kind == STANDARD:
            out.pop(name, None)
            continue
        shape = (shapes or {}).get(name) if kind in SHAPES else None
        if kind == row["kind"] and name in out:
            if shape is not None:
                out[name] = with_shape(out[name], shape)
            continue
        if kind not in row["allowed"]:
            raise ChoiceError("%s cannot be drawn as a %s" % (row["model"], kind))
        out[name] = dict(row["decap"]) if kind == "decap" else override(
            kind, row["model"], W=row["W"], body_on_source=row["body_on_source"])
        if shape is not None:
            out[name] = with_shape(out[name], shape)
    return out


def ron(row, kind, pixel=0.1):
    """The on resistance (ohm) of one row drawn as ``kind``: {"Ron", "R_ch", "R_metal", "R_contacts"}. The
    channel from ngspice (``sweep.channel``, at the row's L); the metal and contacts from the drawn cell's
    resistor network (``ron.ron_metal``) for a finger or a waffle. STANDARD has the channel only (its m copies
    are wired by the router, which no model here describes): R_metal and R_contacts are None."""
    if kind == "decap":
        raise ChoiceError("a decap has a series resistance (power.decap.esr), not an on resistance")
    from .analysis.sweep import channel
    L = row["L"] or 0.15
    if kind == STANDARD:
        r_ch, _ = channel(row["model"], L)
        return {"Ron": r_ch / row["W"], "R_ch": r_ch / row["W"], "R_metal": None, "R_contacts": None}
    preview(row, kind)
    if kind == "finger":
        from . import finger
        shape = full_shape(shape_for(row.get("shape"), kind))
        p = finger.point(row["model"], row["W"], w_finger=shape["w_finger"] or row["w"] / row["nf"], l=L,
                         bus_metals=("met2", "met3"), pixel=pixel, rows=shape["rows"], grid_w=shape["grid_w"])
    else:
        from .analysis.sweep import point
        size = size_waffle(row["W"], row["model"])
        p = point(wf.WaffleParams(device=row["model"], nx=size["nx"], ny=size["ny"], L=L), pixel=pixel)
    return {k: p[k] for k in ("Ron", "R_ch", "R_metal", "R_contacts")}


def _register():
    import sys
    from klayout_tools.schematic import extensions
    extensions.register("device_kinds", sys.modules[__name__])


_register()
