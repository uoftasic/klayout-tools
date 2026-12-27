"""Abutment of Magic's MOS cells (roadmap PLC-3, stage A; docs/design/layout-features.md section 1).

Two linked MOS devices that share a net on an end source/drain strip are placed so the strips coincide: one
diffusion, the two cells' contact columns on top of each other, as CC_ARRAY's shared sources do (MAT-2, clean in
both DRC decks and matching in both LVS engines). Magic's cells have no per-side contact option, so the shared strip
stays contacted (stage B, a multi-gate row of our own, would drop it).

* ``ends``: a device's two end strips, each with its box and its net;
* ``abut``: device ``b`` moved (and mirrored left to right when that puts the shared net on the facing end) so its
  end strip lands on ``a``'s, on whichever side moves it least; recorded on both instances (``props.ABUT``), so
  an undo of the move takes the record back with it (``records``; the link's ``abut`` list of older files is
  read while no instance carries one);
* ``chain``: several devices of one type in one row, in the order that shares the most diffusion (an Euler trail
  over the S/D nets), each abutted to the one before; a break where no order can share;
* ``broken``: the recorded abutments whose strips no longer coincide (a device moved, or an update changed its
  width), for the check to report;
* ``row_of``, ``fills_of``, ``rejoin``: the devices a device is abutted to, directly or through others, their
  implant fills, and the bookkeeping when some of them move (Move Routed, ``route.snap``).

Both devices must be MOS of the same cell and the same width, without their own guard ring, with gates that run up
and down (not rotated by 90 degrees). Moving them is one undo step in the GUI (``ui``).
"""

import json

import klayout.db as db
from klayout_tools.core import props

from .importer import instances_by_name
from . import source_drain
from .terminals import _body, _region, mos_terminals, placed

FILL = "ABUT_FILL_"           # the cells with the implant fills beside shared strips
KEY = "abut"                  # older link key: [[a, a's end terminal, b, b's end terminal], ...]
MIRROR = db.DCplxTrans(1.0, 180.0, True, 0, 0)      # x -> -x about the cell's origin


class AbutError(ValueError):
    pass


def _strips(layout, inst, name, table, turned=()):
    """[(DBox, "D"|"S")] of a MOS instance's S/D strips, left to right, in the parent's coordinates, those of the
    devices ``turned`` with source and drain exchanged (``source_drain``: wired so). The box is
    the strip's contact column where it has one (that is what two abutted cells must share exactly: a contact
    half on another is a cut of the wrong size), else the diffusion strip."""
    out = []
    li = layout.find_layer(*table.layer(table.extract["sd_contact"]["layer"])) if table.extract else None
    cuts = _flat(layout, inst, li) if li is not None else db.Region()
    for t in source_drain.turn(mos_terminals(layout, inst, name, table), turned):
        if t.layer != "sd":
            continue
        inside = cuts & db.Region(t.box.to_itype(layout.dbu))
        out.append((inside.bbox().to_dtype(layout.dbu) if not inside.is_empty() else t.box, t.name))
    return sorted(out, key=lambda s: s[0].center().x)


def _check_device(layout, inst, name, sidecar, table):
    spec = sidecar["instances"].get(name)
    if spec is None:
        raise AbutError("%s is not a linked device" % name)
    if spec.get("kind") != "mos":
        raise AbutError("%s is not a MOS device (only MOS cells abut)" % name)
    t = inst.dcplx_trans
    if abs(round(t.angle) % 180) != 0:
        raise AbutError("%s is rotated by 90 degrees: abutment needs gates running up and down" % name)
    cell = layout.cell(inst.cell_index)
    diff_l, poly_l = table.gate
    diff = _region(layout, cell, table.layer(diff_l)).merged()
    poly = _region(layout, cell, table.layer(poly_l)).merged()
    gates = (diff & poly).merged()
    if _body(layout, cell, table, (diff - poly).merged(), gates):
        raise AbutError("%s has its own guard ring: abut devices drawn without one (guard=0)" % name)
    return spec


def by_wiring(layout, top, sidecar, table):
    """The devices in ``top`` that are wired with source and drain the other way round (``source_drain.swapped``)."""
    return source_drain.swapped(layout, top, sidecar, table, placed(layout, top, sidecar, table))


def ends(layout, top, sidecar, table, name, turned=()):
    """{"left": (DBox, terminal, net), "right": (...)} of device ``name``'s end strips (``turned``: see ``_strips``)."""
    inst = instances_by_name(top).get(name)
    if inst is None:
        raise AbutError("no device %s in %s" % (name, top.name))
    spec = _check_device(layout, inst, name, sidecar, table)
    strips = _strips(layout, inst, name, table, turned)
    if len(strips) < 2:
        raise AbutError("%s has no source/drain strips" % name)
    (lb, lt), (rb, rt) = strips[0], strips[-1]
    return {"left": (lb, lt, spec["terminals"].get(lt)), "right": (rb, rt, spec["terminals"].get(rt))}


def _same_size(a, b, tol):
    return abs(a.width() - b.width()) < tol and abs(a.height() - b.height()) < tol


def records(top, sidecar):
    """[[a, a's end terminal, b, b's end terminal]] of the abutments in ``top``: those recorded on the instances
    (``props.ABUT``, undone with the layout), else the link's ``abut`` list (files written before)."""
    out, seen = [], False
    for inst in top.each_inst():
        value = inst.property(props.ABUT)
        if value is None:
            continue
        seen = True
        try:
            found = json.loads(str(value))
        except ValueError:
            continue
        for r in found:
            if isinstance(r, list) and len(r) == 4 and r not in out:
                out.append(r)
    return out if seen else [list(r) for r in sidecar.get(KEY, [])]


def _write(top, found, sidecar=None):
    """Record the abutments ``found`` on their instances (each carries those it is in), in the open undo step. With
    none left while ``sidecar`` still has the older list, one instance keeps an empty record, so it isn't read again."""
    insts = instances_by_name(top)
    for name, inst in insts.items():
        mine = [r for r in found if name in (r[0], r[2])]
        value = json.dumps(mine) if mine else None
        old = inst.property(props.ABUT)
        if (str(old) if old is not None else None) == value:
            continue
        if value is None:
            inst.delete_property(props.ABUT)
        else:
            inst.set_property(props.ABUT, value)
    if not found and insts and (sidecar or {}).get(KEY):
        insts[min(insts)].set_property(props.ABUT, "[]")


def _swapped(inst):
    return str(inst.property(props.MOS_SWAP)) == "1"


def _set_swap(inst, on):
    if on:
        inst.set_property(props.MOS_SWAP, "1")
    else:
        inst.delete_property(props.MOS_SWAP)


def _flat(layout, inst, li, trans=None):
    """The instance's shapes on layer index ``li``, in its parent's coordinates (dbu); placed at ``trans`` (an
    ICplxTrans) instead of where it is, when given."""
    cell = layout.cell(inst.cell_index)
    return db.Region(cell.begin_shapes_rec(li)).transformed(trans or inst.cplx_trans)


def spacing_errors(layout, table, ia, ib, at_b=None):
    """[(layer, DEdgePair)] where the two abutted cells together break a layer's minimum spacing (poly and the two
    lowest routing metals): the facing gates' contact pads on short-channel cells come too close (sky130A at
    L 0.15 um with one finger: 0.20 um, poly.2 wants 0.21). Spacing each cell already breaks alone is left out.
    ``at_b``: where ``ib`` would be (an ICplxTrans), when it isn't there yet."""
    out = []
    for name in [table.gate[1]] + [m for m, _, _, _ in table.stack[:2]]:
        li = layout.find_layer(*table.layer(name))
        if li is None:
            continue
        space = table.width_space(name)[1]
        if not space:
            continue
        d = int(round(space / layout.dbu))
        ra, rb = _flat(layout, ia, li), _flat(layout, ib, li, at_b)
        alone = (ra.space_check(d).edges() + rb.space_check(d).edges())
        for ep in (ra + rb).merged().space_check(d).each():
            if not alone.interacting(db.Edges([ep.first, ep.second])).count():
                out.append((name, ep.to_dtype(layout.dbu)))
    return out


def _fill_name(a, b):
    return FILL + "%s_%s" % (a.replace("/", "_"), b.replace("/", "_"))


def _fill(layout, top, a, b):
    """The implant fill cell of the abutment of ``a`` and ``b`` in ``top``, or None. Another cell of the layout may
    have one for devices of the same names: KLayout then calls it ``<name>$1``."""
    name = _fill_name(a, b)
    for index in top.each_child_cell():
        cell = layout.cell(index)
        if cell.name == name or (cell.name.startswith(name + "$") and cell.name[len(name) + 1:].isdigit()):
            return cell
    return None


def remove_fill(layout, top, a, b):
    """Delete the implant fill cell of the abutment of ``a`` and ``b`` (and its instance), if there is one."""
    cell = _fill(layout, top, a, b)
    if cell is not None:
        layout.delete_cell(cell.cell_index())


def carry(layout, source, target, sidecar, names, trans):
    """The abutments among the devices ``names`` ({device in cell ``source``: device in cell ``target``}), whose
    instances ``trans`` moves from one to the other (a room copied, a room made a block): which devices have source and
    drain swapped, the records, and the implant fills. The target devices' own are dropped first."""
    have, goal = instances_by_name(source), instances_by_name(target)
    names = {a: b for a, b in names.items() if a in have and b in goal}
    kept, mine = [], set(names.values())
    for r in records(target, sidecar if source is target else {}):
        if mine & {r[0], r[2]}:
            remove_fill(layout, target, r[0], r[2])
        else:
            kept.append(r)
    for a, b in names.items():
        _set_swap(goal[b], _swapped(have[a]))
    for a, ta, b, tb in records(source, sidecar):
        if a not in names or b not in names:
            continue
        kept.append([names[a], ta, names[b], tb])
        fill = _fill(layout, source, a, b)
        if fill is not None:
            cell = layout.create_cell(_fill_name(names[a], names[b]))
            for li in layout.layer_indexes():
                cell.shapes(li).insert(db.Region(fill.shapes(li)).transformed(trans.to_itrans(layout.dbu)))
            target.insert(db.CellInstArray(cell.cell_index(), db.Trans()))
    _write(target, kept, sidecar if source is target else None)


def fill_implants(layout, top, table, a, ia, b, ib):
    """Close the notches the two cells' implants and wells leave beside the shared strip (gf180mcuD: Magic's n+
    stops 0.06 um short at each end, NP.2 wants 0.4): each layer's union closed by half its minimum spacing, near
    the shared strip only, put in a cell of its own (``ABUT_FILL_<a>_<b>``) placed in ``top``. Returns the number
    of layers filled."""
    from klayout_tools import pdk as pdk_rules
    remove_fill(layout, top, a, b)
    names = pdk_rules.GENERIC_LAYERS.get(table.name, {})
    near = db.Box(ia.bbox() & ib.bbox())
    fills = {}
    for generic in ("nsdm", "psdm", "nwell"):
        name = names.get(generic)
        rule = table.rules.get(name + "_s") if name else None
        li = layout.find_layer(*table.layer(name)) if name in table.layers else None
        if rule is None or li is None:
            continue
        half = int(round(rule.value / 2 / layout.dbu))
        union = (_flat(layout, ia, li) + _flat(layout, ib, li)).merged()
        fill = (union.sized(half).sized(-half) - union) & db.Region(near.enlarged(2 * half, 2 * half))
        if not fill.is_empty():
            fills[li] = fill
    if fills:
        cell = layout.create_cell(_fill_name(a, b))
        for li, fill in fills.items():
            cell.shapes(li).insert(fill)
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans()))
    return len(fills)


def candidates(layout, top, sidecar, table, a, b, flips=(False, True), turned=()):
    """Every way ``b`` can abut ``a``: [(distance moved, new transformation, side of a, a's terminal, b's
    terminal, net, swap a, swap b)], closest first. A device with an even number of fingers has one terminal on
    both ends; it can be swapped (``props.MOS_SWAP``) so that terminal is the source, ``b`` always, ``a`` while it
    is abutted to nothing yet. ``flips``: whether ``b`` may be as it is (False) and mirrored (True). ``turned``: the
    devices wired with source and drain swapped (``by_wiring``); a swap is then back to the schematic's."""
    insts = instances_by_name(top)
    ia, ib = insts[a], insts[b]
    sa, sb = sidecar["instances"][a], sidecar["instances"][b]
    if (sa["cell"], sa.get("library")) != (sb["cell"], sb.get("library")):
        raise AbutError("%s (%s) and %s (%s) are different devices" % (a, sa["cell"], b, sb["cell"]))
    ea = ends(layout, top, sidecar, table, a, turned)
    ends(layout, top, sidecar, table, b)                  # b's checks: MOS, not rotated, no own guard ring
    tol = 2 * layout.dbu
    here = ib.dcplx_trans
    to_cell = here.inverted()
    strips_b = _strips(layout, ib, b, table, turned)
    other = {"D": "S", "S": "D"}
    even_a = ea["left"][1] == ea["right"][1]
    even_b = strips_b[0][1] == strips_b[-1][1]
    free_a = even_a and not any(a in (r[0], r[2]) for r in records(top, sidecar))
    out = []
    for swap_a in ((False, True) if free_a else (False,)):
        for swap_b in ((False, True) if even_b else (False,)):
            for flip in flips:
                # b's strips for this orientation, about its own origin
                t0 = here * MIRROR if flip else here
                mine = sorted(((t0 * (to_cell * box), other[term] if swap_b else term) for box, term in strips_b),
                              key=lambda s: s[0].center().x)
                for side in ("right", "left"):
                    box_a, term_a, _ = ea[side]
                    if swap_a:
                        term_a = other[term_a]
                    net = sa["terminals"].get(term_a)
                    box_b, term_b = mine[0] if side == "right" else mine[-1]     # b's facing end
                    if net is None or sb["terminals"].get(term_b) != net:
                        continue
                    if not _same_size(box_a, box_b, tol):
                        raise AbutError("%s and %s have end contact columns of different sizes (%gx%g, %gx%g um): "
                                        "give them the same width" % (a, b, box_a.width(), box_a.height(), box_b.width(),
                                                            box_b.height()))
                    new = db.DCplxTrans(box_a.center() - box_b.center()) * t0
                    out.append(((new.disp - here.disp).length() + 1e-3 * (swap_a + swap_b), new, side, term_a,
                                term_b, net, swap_a, swap_b))
    return sorted(out, key=lambda c: c[0])


def too_close(table, a, b, layer, ep):
    """What to say about an error of ``spacing_errors``."""
    return ("%s and %s abutted break %s spacing (%.3g um at %s, %g wanted): the facing gate contacts are too close; "
            "use a longer L or devices with an even number of fingers" % (
                a, b, layer, ep.distance(), ep.bbox().center(), table.width_space(layer)[1]))


def abut(layout, top, sidecar, table, a, b):
    """Move device ``b`` so it shares an end strip with ``a`` (``a`` stays). Returns {"side", "net", "flipped",
    "swapped": [names], "moved_um"}; raises AbutError with the reason when they can't share one, when ``b`` would
    land on another instance, or when the two cells together would break a spacing rule."""
    if a == b:
        raise AbutError("pick two devices")
    wired = by_wiring(layout, top, sidecar, table)
    cands = candidates(layout, top, sidecar, table, a, b, turned=wired)
    if not cands:
        ea = ends(layout, top, sidecar, table, a, wired)
        eb = ends(layout, top, sidecar, table, b, wired)
        raise AbutError("%s's end strips are on %s and %s, %s's on %s and %s: no net to share" % (
            a, ea["left"][2], ea["right"][2], b, eb["left"][2], eb["right"][2]))
    insts = instances_by_name(top)
    ia, ib = insts[a], insts[b]
    old = ib.dcplx_trans
    why = None
    for dist, new, side, term_a, term_b, net, swap_a, swap_b in cands:
        ib.dcplx_trans = new
        hit = _overlaps(top, ib, ia)
        if hit:
            why = "%s would land on %s next to %s: make room first" % (b, hit, a)
            continue
        errors = spacing_errors(layout, table, ia, ib)
        if errors:
            name, ep = errors[0]
            why = too_close(table, a, b, name, ep)
            continue
        flipped = abs(new.angle - old.angle) > 1e-6 or new.is_mirror() != old.is_mirror()
        swapped = []
        for inst, name, on in ((ia, a, swap_a), (ib, b, swap_b)):
            if on != (name in wired):               # from here on the abutment fixes it, no longer the wiring
                _set_swap(inst, not _swapped(inst))
            if on:
                swapped.append(name)
        kept = []
        for r in records(top, sidecar):
            if b in (r[0], r[2]):
                remove_fill(layout, top, r[0], r[2])
            else:
                kept.append(r)
        _write(top, kept + [[a, term_a, b, term_b]])
        filled = fill_implants(layout, top, table, a, ia, b, ib)
        return {"side": side, "net": net, "flipped": flipped, "swapped": swapped, "moved_um": dist,
                "filled": filled}
    ib.dcplx_trans = old
    raise AbutError(why)


def _overlaps(top, inst, partner):
    """The name (or cell) of another instance ``inst`` now overlaps, beyond its abutment partner."""
    from .importer import instance_name
    box = inst.dbbox()
    for other in top.each_inst():
        if other == inst or other == partner or other.cell.name.startswith(FILL):
            continue
        if (box & other.dbbox()).area() > 1e-6:
            return instance_name(other) or other.cell.name
    return None


def order(layout, top, sidecar, table, names):
    """``names`` in the row order that shares the most diffusion: the devices are edges between their S and D
    nets, and an Euler trail through each connected group is a chain without breaks (Uehara and van Cleemput,
    1981). Returns [[name, ...], ...]: one list per break-free run, the first the longest found from its start."""
    edges = {}
    for n in names:
        spec = sidecar["instances"][n]
        edges[n] = (spec["terminals"].get("S"), spec["terminals"].get("D"))
    left = set(names)
    chains = []
    while left:
        # start where a net has an odd number of unused devices (an Euler trail's end), else anywhere
        degree = {}
        for n in left:
            for net in edges[n]:
                degree[net] = degree.get(net, 0) + 1
        odd = sorted(net for net, d in degree.items() if d % 2)
        start = odd[0] if odd else edges[sorted(left)[0]][0]
        chain, net = [], start
        while True:
            nxt = sorted(n for n in left if net in edges[n])
            if not nxt:
                break
            n = nxt[0]
            left.discard(n)
            chain.append(n)
            s, d = edges[n]
            net = d if net == s else s
        chains.append(chain)
    return chains


def chain(layout, top, sidecar, table, names):
    """``names`` lined up in one row from the first of the order: each abutted to the one before on the net they
    share. Returns {"chains": [[names]], "breaks": n, "abutted": [(a, b, net)], "failed": [(a, b, why)]}. A
    break starts the next run beside the last device, 1 um clear."""
    runs = order(layout, top, sidecar, table, names)
    out = {"chains": runs, "breaks": len(runs) - 1, "abutted": [], "failed": []}
    insts = instances_by_name(top)
    prev = None
    for run in runs:
        for i, n in enumerate(run):
            if prev is not None and i == 0:
                # a break: the next run starts 1 um to the right of the last device, on the same row
                p, q = insts[prev].dbbox(), insts[n].dbbox()
                insts[n].dcplx_trans = db.DCplxTrans(db.DVector(p.right + 1.0 - q.left, p.bottom - q.bottom)) * \
                    insts[n].dcplx_trans
            elif prev is not None:
                try:
                    rep = abut(layout, top, sidecar, table, prev, n)
                    out["abutted"].append((prev, n, rep["net"]))
                except AbutError as e:
                    out["failed"].append((prev, n, str(e)))
            prev = n
    return out


def _why_broken(layout, insts, table, record, strips):
    """Why the abutment ``record`` no longer holds, or None while it does. ``strips``: {name: its strips} so far."""
    a, ta, b, tb = record
    if a not in insts or b not in insts:
        return "a device is gone"
    for n in (a, b):
        if n not in strips:
            strips[n] = _strips(layout, insts[n], n, table)
    ends_a, ends_b = [strips[a][0], strips[a][-1]], [strips[b][0], strips[b][-1]]
    tol = 2 * layout.dbu
    if not any(ta == t1 and tb == t2 and abs(b1.left - b2.left) < tol and abs(b1.right - b2.right) < tol and
               abs(b1.bottom - b2.bottom) < tol and abs(b1.top - b2.top) < tol
               for b1, t1 in ends_a for b2, t2 in ends_b):
        return "the shared strips no longer coincide"
    return None


def broken(layout, top, sidecar, table):
    """[(a, b, why)] of the recorded abutments that no longer hold: a device gone, or the two end strips no longer
    on top of each other (one moved, or an update changed its width)."""
    insts, strips = instances_by_name(top), {}
    found = [(r[0], r[2], _why_broken(layout, insts, table, r, strips)) for r in records(top, sidecar)]
    return [f for f in found if f[2]]


def row_of(layout, top, sidecar, table, name):
    """The devices ``name`` shares a strip with, directly or through others, itself included, left to right.
    Abutments that no longer hold don't count: the device at the other end is somewhere else."""
    insts, strips = instances_by_name(top), {}
    left, row, todo = records(top, sidecar), {name}, [name]
    while todo:
        n = todo.pop()
        for r in [r for r in left if n in (r[0], r[2])]:
            left.remove(r)
            other = r[2] if r[0] == n else r[0]
            if other not in row and _why_broken(layout, insts, table, r, strips) is None:
                row.add(other)
                todo.append(other)
    return sorted(row, key=lambda n: insts[n].dbbox().center().x)


def fills_of(layout, top, sidecar, names):
    """The instances in ``top`` of the implant fills between two of the devices ``names``: they move with them."""
    cells = {fill.cell_index() for r in records(top, sidecar) if r[0] in names and r[2] in names
             for fill in (_fill(layout, top, r[0], r[2]),) if fill is not None}
    return [i for i in top.each_inst() if i.cell_index in cells]


def rejoin(layout, top, sidecar, table, moved, joins=(), swaps=()):
    """The records and implant fills after the devices ``moved`` went to a new place together, in the open undo
    step: an abutment with a device that stayed is dropped with its fill, the devices ``swaps`` get source and drain
    swapped, and each of ``joins`` ([(a, a's terminal, b, b's terminal)], the strips now on top of each other) is
    recorded and filled. Returns the dropped abutments as [(a, b)]."""
    insts = instances_by_name(top)
    old = records(top, sidecar)
    gone = [r for r in old if (r[0] in moved) != (r[2] in moved)]
    for r in gone:
        remove_fill(layout, top, r[0], r[2])
    for name in swaps:
        _set_swap(insts[name], not _swapped(insts[name]))
    if gone or joins:
        _write(top, [r for r in old if r not in gone] + [list(j) for j in joins], sidecar)
    insts = instances_by_name(top)
    for a, _, b, _ in joins:
        fill_implants(layout, top, table, a, insts[a], b, insts[b])
    return [(r[0], r[2]) for r in gone]
