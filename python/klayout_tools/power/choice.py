"""Power device choice for one schematic FET: PWR_FINGER or HW_FET (roadmap SCH-2, the part REF-1 needs).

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
STANDARD = "standard"      # the device map's own cell (a Magic MOS, its m copies as separate instances)
CELLS = {"PWR_FINGER": "finger", "HW_FET": "waffle"}


def model_name(model):
    """The device map's short name of a SPICE model: ``nfet_01v8`` for ``sky130_fd_pr__nfet_01v8``."""
    return model.split("__")[-1].lower()


def device_rows(circuit, pdk, overrides=None):
    """[{"name", "model", "W" (um, W·m), "L", "m", "allowed" (kinds, STANDARD first), "kind", "body_on_source",
    "size" (a waffle's (nx, ny) or None)}] for every FET of ``circuit`` that a power cell can draw. Only sky130A
    draws them so far (PWR-7 and PWR-8 port the devices); elsewhere the list is empty."""
    from klayout_tools.schematic.devmap import DeviceMap
    if pdk != "sky130A":
        return []
    overrides = overrides or {}
    dm = DeviceMap.load(pdk)
    rows = []
    for dev in circuit.devices:
        short = model_name(dev.model)
        allowed = [k for k in KINDS if short in ALLOWED[k]]
        if not allowed or len(dev.nodes) < 4:
            continue
        vals = {k.lower(): v for k, v in dm.values(dev, circuit.scale).items()}
        m = int(round(vals.get("m", 1) or 1))
        current = overrides.get(dev.name) or {}
        fixed = current.get("fixed") or {}
        rows.append({"name": dev.name, "model": short, "W": round(vals.get("w", 0.0) * m, 6), "L": vals.get("l"), "m": m,
                     "w": vals.get("w", 0.0), "nf": int(round(vals.get("nf", 1) or 1)),
                     "allowed": [STANDARD] + allowed, "kind": CELLS.get(current.get("cell"), STANDARD),
                     "body_on_source": dev.nodes[3] == dev.nodes[2],
                     "size": (fixed["nx"], fixed["ny"]) if "nx" in fixed else None})
    return rows


def preview(row, kind):
    """What ``kind`` draws for one row: {"kind", "W", "nx", "ny", "error", "bbox_um"} for a waffle, {"kind",
    "W"} otherwise. ChoiceError when the kind cannot draw it (the model, the body, or no waffle near W)."""
    if kind not in row["allowed"]:
        raise ChoiceError("%s cannot be drawn as a %s" % (row["model"], kind))
    if kind != "waffle":
        return {"kind": kind, "W": row["W"]}
    if not row["body_on_source"]:
        raise ChoiceError("a waffle ties its body to its source; %s's bulk is another net" % row["name"])
    size = size_waffle(row["W"], row["model"], full=False)       # a dialog's preview: no full build
    return dict(size, kind=kind)


def overrides_for(rows, kinds, overrides=None):
    """``overrides`` with the power cells of ``kinds`` {device: kind} set: STANDARD drops a device's override,
    "finger" and "waffle" write one (``override``). Devices not in ``kinds`` keep what they had."""
    out = dict(overrides or {})
    by_name = {r["name"]: r for r in rows}
    for name, kind in kinds.items():
        row = by_name.get(name)
        if row is None:
            raise ChoiceError("%s is not a FET a power cell can draw" % name)
        if kind == STANDARD:
            out.pop(name, None)
            continue
        if kind == row["kind"] and name in out:
            continue
        if kind not in row["allowed"]:
            raise ChoiceError("%s cannot be drawn as a %s" % (row["model"], kind))
        out[name] = override(kind, row["model"], W=row["W"], body_on_source=row["body_on_source"])
    return out


def ron(row, kind, pixel=0.1):
    """The on resistance (ohm) of one row drawn as ``kind``: {"Ron", "R_ch", "R_metal", "R_contacts"}. The
    channel from ngspice (``sweep.channel``, at the row's L); the metal and contacts from the drawn cell's
    resistor network (``ron.ron_metal``) for a finger or a waffle. STANDARD has the channel only (its m copies
    are wired by the router, which no model here describes): R_metal and R_contacts are None."""
    from .analysis.sweep import channel
    L = row["L"] or 0.15
    if kind == STANDARD:
        r_ch, _ = channel(row["model"], L)
        return {"Ron": r_ch / row["W"], "R_ch": r_ch / row["W"], "R_metal": None, "R_contacts": None}
    preview(row, kind)
    if kind == "finger":
        from . import finger
        p = finger.point(row["model"], row["W"], w_finger=row["w"] / row["nf"], l=L,
                         bus_metals=("met2", "met3"), pixel=pixel)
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
