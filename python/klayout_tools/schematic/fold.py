"""Fold (PLC-3): linked transistors redrawn with more fingers, so each fits a height such as a row's.

The schematic's total width and length stay; ``nf`` and the width per finger (``w = W / nf``) change. A device gets the
smallest even number of fingers that fits (both its end strips are then the same terminal, so either side can abut), an
odd one only where no even number that fits gives a width Magic can draw exactly. One that fits with the schematic's own
number of fingers is drawn that way, so folding again to a larger height unfolds.

The link keeps the schematic's parameters. The number of fingers a device is drawn with is on its instance
(``props.FOLD``), where an undo of the fold takes it back too. ``drawn_params`` gives the parameters an instance should
have; the update from the schematic and the check compare with those.

    report = fold(layout, top, sidecar, table, ["XM1", "XM2"], 6.0)
"""

import math

import klayout.db as db
from klayout_tools.core import props

MAX_FINGERS = 200


def split(params, fingers, grid):
    """``params`` (a MOS cell's ``w`` per finger, ``nf``, ...) with the same total width in ``fingers`` fingers, or
    None when a finger's width is then not a multiple of twice the ``grid``: Magic draws the finger about its middle and
    rounds the others up (1.505 um as 1.51)."""
    w = round(float(params["w"]) * int(params["nf"]), 4) / fingers
    if abs(w / (2 * grid) - round(w / (2 * grid))) > 1e-3:
        return None
    return dict(params, w=round(w, 6), nf=fingers)


def fingers(inst):
    """The number of fingers ``inst`` is folded to, or None when it is drawn as in the schematic."""
    try:
        return int(inst.property(props.FOLD))
    except (TypeError, ValueError):
        return None


def drawn_params(inst, spec, grid):
    """The PCell parameters the linked instance ``inst`` should have: the schematic's (``spec["params"]``), or those
    folded to the instance's own number of fingers. A schematic width that can't be drawn with that many fingers
    gives the schematic's again."""
    n = fingers(inst)
    params = spec.get("params", {})
    if n is None or spec.get("kind") != "mos" or "w" not in params or "nf" not in params:
        return params
    return split(params, n, grid) or params


def set_fold(inst, spec, n, grid):
    """Draw ``inst`` with ``n`` fingers (None, or the schematic's number: as in the schematic)."""
    if n is None or n == int(spec["params"]["nf"]):
        inst.delete_property(props.FOLD)
    else:
        inst.set_property(props.FOLD, str(n))
    want = drawn_params(inst, spec, grid)
    inst.change_pcell_parameters({k: want[k] for k in ("w", "nf")})


def height(inst):
    """The drawn height of ``inst``, um: along its fingers, whichever way it is turned."""
    return inst.layout().cell(inst.cell_index).dbbox().height()


def _min_width(table, cell):
    """The least width of a finger of MOS cell ``cell``."""
    high = "fet_w_min_hv" if any(v in cell for v in ("05v0", "06v0", "10v0")) else "fet_w_min"
    return table.um(high if high in table.rules else "fet_w_min")


class NotFolded(ValueError):
    pass


def _check_drawn(layout, cell, table, width, n):
    """Raise NotFolded unless ``cell`` has ``n`` gates across ``width`` um of diffusion and ``n`` + 1 source and drain
    strips. Magic widens the fingers of drain-extended cells to their own minimum, which would change the device."""
    from .terminals import _region
    diff, poly = (_region(layout, cell, table.layer(name)).merged() for name in table.gate)
    gates = (diff & poly).merged()
    strips = (diff - poly).merged().interacting(gates.sized(1))
    high = {round(g.bbox().height() * layout.dbu, 4) for g in gates.each()}
    if gates.count() != n or strips.count() != n + 1 or any(abs(h - width) > 2 * layout.dbu for h in high):
        raise NotFolded("its cell can't be drawn as %d fingers of %g um" % (n, width))


def _choose(inst, spec, table, limit):
    """(number of fingers, None) for ``inst`` to be at most ``limit`` um high, or (None, height of the flattest way
    to draw it). Raises NotFolded for a cell that is not drawn in plain fingers."""
    layout = inst.layout()
    scratch = db.Layout()
    scratch.technology_name = layout.technology_name
    scratch.dbu = layout.dbu
    now = inst.pcell_parameters_by_name()
    drawn = {}

    def tall(n):
        """The height with ``n`` fingers, None when it can't be drawn."""
        if n not in drawn:
            want = spec["params"] if n == own else split(spec["params"], n, table.grid)
            if want is None or (n != own and want["w"] < _min_width(table, spec["cell"]) - 1e-6):
                drawn[n] = None
            elif int(now["nf"]) == n and abs(float(now["w"]) - want["w"]) < 1e-6:
                drawn[n] = height(inst)
            else:
                cell = scratch.create_cell(spec["cell"], spec["library"], dict(now, w=want["w"], nf=n))
                if cell is None or cell.bbox().empty():
                    raise NotFolded("its cell could not be drawn with %d fingers" % n)
                _check_drawn(scratch, cell, table, want["w"], n)
                drawn[n] = cell.dbbox().height()
        return drawn[n]

    own = int(spec["params"]["nf"])
    total = float(spec["params"]["w"]) * own
    if tall(own) <= limit + 1e-6:
        return own, None
    most = min(MAX_FINGERS, int(total / _min_width(table, spec["cell"]) + 1e-6))
    # what a cell adds to its finger's width (gate contacts, guard ring) hardly depends on the width: start where
    # the width alone would do, so few cells have to be drawn
    room = limit - (tall(own) - total / own)
    first = max(own + 1, math.ceil(total / room - 1e-6)) if room > 0 else most + 1
    for parity in (0, 1):
        for n in range(first + (first + parity) % 2, most + 1, 2):
            h = tall(n)
            if h is not None and h <= limit + 1e-6:
                return n, None
    flattest = [n for n in range(most, own, -1) if split(spec["params"], n, table.grid)][:1]
    return None, min([tall(own)] + [tall(n) for n in flattest])


def foldable(top, sidecar, names=None):
    """({name: instance}, {name: why not}) of ``names`` (default: every linked MOS device of ``top``)."""
    from .importer import instances_by_name
    have = instances_by_name(top)
    specs = sidecar.get("instances", {})
    out, skipped = {}, {}
    for name in sorted(names if names is not None else (n for n in have if specs.get(n, {}).get("kind") == "mos")):
        inst, spec = have.get(name), specs.get(name, {})
        if inst is None:
            skipped[name] = "not in the layout"
        elif spec.get("kind") != "mos" or not {"w", "nf"} <= set(spec.get("params", {})):
            skipped[name] = "not a transistor drawn in fingers"
        elif not inst.is_pcell():
            skipped[name] = "a fixed cell"
        else:
            out[name] = inst
    return out, skipped


def fold(layout, top, sidecar, table, names, limit):
    """Draw the linked MOS devices ``names`` (None: all of them) with the fingers that make each at most ``limit`` um
    high, guard ring included, each about its own origin. Returns {"folded": {name: (fingers before, after)}, "kept":
    [names that fit as they are], "too_tall": {name: least height}, "skipped": {name: why}, "overlaps": [(name,
    name)] of folded devices that now overlap another device}. Wires stay where they are."""
    from .importer import instances_by_name
    devices, skipped = foldable(top, sidecar, names)
    specs = sidecar["instances"]
    rep = {"folded": {}, "kept": [], "too_tall": {}, "skipped": skipped, "overlaps": []}
    chosen = {}
    for name, inst in devices.items():
        try:
            n, least = _choose(inst, specs[name], table, limit)
        except NotFolded as why:
            skipped[name] = str(why)
            continue
        if n is None:
            rep["too_tall"][name] = least
        else:
            chosen[name] = n
    for name, n in chosen.items():                       # drawn only once every device has its number
        before = int(devices[name].pcell_parameters_by_name()["nf"])
        if n == before:
            rep["kept"].append(name)
        else:
            set_fold(devices[name], specs[name], n, table.grid)
            rep["folded"][name] = (before, n)
    have = instances_by_name(top)
    for a in rep["folded"]:
        for b, other in sorted(have.items()):
            if b != a and not (b in rep["folded"] and b < a) and (have[a].dbbox() & other.dbbox()).area() > 1e-6:
                rep["overlaps"].append((a, b))
    return rep
