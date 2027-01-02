"""Rooms: one region per block instance of a hierarchical schematic, after
PCB tools' rooms (SDL_HIERARCHY_PLAN.md step 3).

A room is a rectangle on an annotation layer (``core.overlays.ROOM``, 255/20: no mask
or marker layer of either PDK, read by no deck) in the top cell, with a text
inside it naming the instance and its block (``x1 (inv)``). The rectangle in
the layout is the room: move or resize it like any box. The sidecar's
``rooms`` lists the instance paths that have one.

* ``create``: a room round each top-level block instance's devices (at import);
* ``absorb``: devices an update added to an instance moved into its room;
* ``placement``: devices outside their own room, or inside another one;
* ``fit``: rooms resized to their devices plus the margin (after Place again made one too small);
* ``wires``: the top-level metal in a room that belongs to it (the nets of its
  devices), cut at the room's edge;
* ``reconnect``: after a room was moved with its wires, the nets crossing its edge routed again;
* ``copy``: one room's placement and wires repeated onto other rooms of the
  same block (devices matched by their path inside the block: ``x1/XM1`` is
  ``x2/XM1``), as is or mirrored; what no longer fits is reported.
"""

import re

import klayout.db as db
from klayout_tools.core import overlay_store, overlays, props

from . import abut, extensions, fold

MARGIN = 1.0           # um round a new room's devices
_TEXT = re.compile(r"^(\S+) \((\S+)\)$")


def _li(layout):
    return overlay_store.layer(layout, overlays.ROOM)


def _cell(layout, top, create=True):
    """The overlay cell holding ``top``'s rooms (``core.overlay_store``: rooms are not in the design)."""
    return overlay_store.cell(layout, top.name, create)


def read(layout, top):
    """{path: {"block", "box" (DBox), "shape", "text"}} of ``top``'s rooms (shapes in its overlay cell)."""
    li = overlay_store.find_layer(layout, overlays.ROOM)
    cell = _cell(layout, top, create=False)
    if li is None or cell is None:
        return {}
    texts, boxes = [], []
    for sh in cell.shapes(li).each():
        if sh.is_text():
            m = _TEXT.match(sh.text.string)
            if m:
                texts.append((m.group(1), m.group(2), sh))
        elif sh.is_box() or sh.is_polygon():
            boxes.append(sh)
    out = {}
    for path, block, t in texts:
        p = t.dtext.position()
        owned = [b for b in boxes if b.property(props.ROOM_OUTLINE) == path]
        inside = owned or [b for b in boxes if not b.property(props.ROOM_OUTLINE) and b.dbbox().contains(p)]
        if inside:
            box = min(inside, key=lambda b: b.dbbox().width() * b.dbbox().height())
            out[path] = {"block": block, "box": box.dbbox(), "shape": box, "text": t}
    return out


def _draw(layout, top, path, block, box):
    li = _li(layout)
    shapes = _cell(layout, top).shapes(li)
    shape = shapes.insert(box)
    text = shapes.insert(db.DText("%s (%s)" % (path, block), db.DTrans(box.left + 0.1, box.bottom + 0.1)))
    return {"block": block, "box": box, "shape": shape, "text": text}


def _set_box(layout, top, room, box):
    room["shape"].dbox = box
    room["text"].dtext = db.DText(room["text"].text.string, db.DTrans(box.left + 0.1, box.bottom + 0.1))
    room["box"] = box


def members(sidecar, path):
    """The device names under instance ``path``."""
    return [n for n, spec in sidecar["instances"].items() if n.startswith(path + "/") and "rtl" not in spec]


def missing(layout, top, sidecar):
    """Paths the sidecar lists as rooms that ``top`` has none of: the sidecar's room shapes were lost (an old
    layout saved by Magic, which dropped layer 255/20, or a sidecar edited by hand)."""
    return sorted(set(sidecar.get("rooms", [])) - set(read(layout, top)))


def top_level(sidecar):
    """{path: block} of the top-level block instances."""
    return {p: b for p, b in (sidecar.get("hierarchy") or {}).items() if "/" not in p}


def outlines(layout, top, sidecar):
    """(path, block, placed device bounds, state) for each flat room."""
    from .importer import instances_by_name
    blocks = top_level(sidecar)
    boxes = {}
    for name, inst in instances_by_name(top).items():
        path, separator, _ = name.partition("/")
        spec = sidecar["instances"].get(name)
        if separator and path in blocks and spec and "rtl" not in spec:
            bounds = inst.dbbox()
            if not bounds.empty():
                boxes[path] = boxes.get(path, db.DBox()) + bounds
    saved = read(layout, top)
    out = []
    for path, box in sorted(boxes.items()):
        state = "ok"
        if any((other & box).area() > 0 for name, other in boxes.items() if name != path):
            state = "overlap"
        elif path in saved and not box.inside(saved[path]["box"]):
            state = "outside"
        out.append((path, blocks[path], box, state))
    out.extend((path, room["block"], room["box"], "ok") for path, room in sorted(saved.items())
               if "rtl" in sidecar["instances"].get(path, {}))
    return out


def create(layout, top, sidecar, margin=MARGIN):
    """A room round each top-level block instance that has none yet, sized to its devices plus ``margin``.
    Returns the paths of the rooms made; the sidecar's ``rooms`` lists every room's path."""
    from .importer import instances_by_name
    have = read(layout, top)
    insts = instances_by_name(top)
    made = []
    for path, block in sorted(top_level(sidecar).items()):
        if path in have:
            continue
        box = db.DBox()
        for n in members(sidecar, path):
            if n in insts:
                box += insts[n].dbbox()
        if box.empty():
            continue
        _draw(layout, top, path, block, box.enlarged(margin, margin))
        made.append(path)
    sidecar["rooms"] = sorted(set(sidecar.get("rooms", [])) | set(made) | set(have))
    return made


def absorb(layout, top, sidecar, added, margin=MARGIN):
    """Devices just added to instances that have a room (an update from the schematic) moved into it: in a row
    along the room's bottom, right of what is there, the room grown to hold them. Returns the names moved."""
    from .importer import instances_by_name
    rooms = read(layout, top)
    insts = instances_by_name(top)
    moved = []
    for path, room in rooms.items():
        new = [n for n in members(sidecar, path) if n in added and n in insts]
        if not new:
            continue
        old = db.DBox()
        for n in members(sidecar, path):
            if n in insts and n not in new:
                old += insts[n].dbbox()
        x = (old.right if not old.empty() else room["box"].left + margin) + 2.0
        y = room["box"].bottom + margin
        for n in new:
            b = insts[n].dbbox()
            insts[n].dcplx_trans = db.DCplxTrans(x - b.left, y - b.bottom) * insts[n].dcplx_trans
            x += b.width() + 2.0
            moved.append(n)
        box = room["box"]
        for n in members(sidecar, path):
            if n in insts:
                box = box + insts[n].dbbox().enlarged(margin, margin)
        _set_box(layout, top, room, box)
    return moved


def fit(layout, top, sidecar, paths=None, margin=MARGIN):
    """Rooms ``paths`` (default: every room) resized to their devices' bounds plus ``margin``, so a room that
    Place again made too small (or that was drawn too large) fits what it holds again. Returns {"fitted":
    [path], "empty": [path] (no placed device: left as it was), "overlaps": [(path, path)] (rooms that now
    overlap: move one)}."""
    from .importer import instances_by_name
    have = read(layout, top)
    insts = instances_by_name(top)
    paths = sorted(have) if paths is None else list(paths)
    unknown = [p for p in paths if p not in have]
    if unknown:
        raise ValueError("No room %s in %s" % (", ".join(unknown), top.name))
    out = {"fitted": [], "empty": [], "overlaps": []}
    for path in paths:
        box = db.DBox()
        for n in members(sidecar, path):
            if n in insts:
                box += insts[n].dbbox()
        if path in insts:                      # an RTL block or a kept block cell: the room is its instance's
            box += insts[path].dbbox()
        if box.empty():
            out["empty"].append(path)
            continue
        _set_box(layout, top, have[path], box.enlarged(margin, margin))
        out["fitted"].append(path)
    names = sorted(have)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if (have[a]["box"] & have[b]["box"]).area() > 1e-9:
                out["overlaps"].append((a, b))
    return out


def placement(layout, top, sidecar):
    """[(device, message, DBox)]: devices not inside their own room, and devices inside a room not theirs (but for the
    top's own decap blocks, which may fill a room's free space: ``power.fill``)."""
    from .importer import instances_by_name
    rooms = read(layout, top)
    if not rooms:
        return []
    insts = instances_by_name(top)
    out = []
    for name, inst in sorted(insts.items()):
        b = inst.dbbox()
        if b.empty():
            continue
        own = name if name in rooms else next((p for p in rooms if name.startswith(p + "/")), None)
        if own is not None and not (rooms[own]["box"].contains(b.p1) and rooms[own]["box"].contains(b.p2)):
            out.append((name, "outside its room %s" % own, b))
        if own is None and sidecar["instances"].get(name, {}).get("cell") == "DECAP":
            continue
        for p, r in rooms.items():
            if p != own and (r["box"] & b).area() > 1e-6:
                out.append((name, "inside room %s" % p, b))
    return out


# -- a room's wires -----------------------------------------------------------------------------------------
def _routing_layers(table):
    names = [m for m, cut, _, _ in table.stack] + [cut for _, cut, _, _ in table.stack if cut]
    return [n for n in names if n in table.layers]


_TAG_KEYS = (props.ROUTE_BRANCH, props.ROUTE_WIDTH)


def _tags(shape):
    """The Route tool's properties on ``shape`` (its branch and wire width), so a copy or a cut piece of a routed
    wire stays one that Unroute and Move Routed recognise."""
    return {k: v for k in _TAG_KEYS if (v := shape.property(k)) is not None}


def _insert(shapes, region, tags):
    if not tags:
        shapes.insert(region)
        return
    for poly in region.each():
        shapes.insert(db.PolygonWithProperties(poly, tags))


def _put_back(layout, top, table, left, inside):
    """Insert ``left`` [(layer name, Region, tags)], what the room's edge cut off its wires, into ``top`` without the
    parts that are narrower than the layer allows, together with the room's new wires ``inside`` {layer name:
    Region}: a bend at the edge leaves a sliver."""
    whole = {name: reg.dup() for name, reg in inside.items()}
    for name, reg, _ in left:
        whole.setdefault(name, db.Region()).insert(reg)
    for name, reg, tags in left:
        half = round(table.width_space(name)[0] / layout.dbu) // 2 - 1
        _insert(top.shapes(layout.layer(*table.layer(name))), reg & whole[name].merged().sized(-half).sized(half), tags)


def _new_branches(layout, top):
    """A function mapping a copied shape's tags to ones of a new branch: each source branch gets its own new
    branch (the next creation order, a new UUID), with its member numbers and width kept, so the copy is a
    route of its own and unrouting it leaves the source alone."""
    from uuid import uuid4
    ownership = props.route_ownership
    order = [1 + max((t[0][0] for li in layout.layer_indexes() for sh in top.shapes(li).each()
                      if (t := ownership(sh)) is not None), default=0)]
    seen = {}

    def retag(shape):
        tags = _tags(shape)
        own = ownership(shape)
        if own is None:
            tags.pop(props.ROUTE_BRANCH, None)
            return tags
        key, member = own
        if key not in seen:
            seen[key] = (order[0], uuid4().hex)
            order[0] += 1
        tags[props.ROUTE_BRANCH] = props.route_tag(seen[key][0], seen[key][1], member)
        return tags
    return retag


def wires(layout, top, sidecar, table, path):
    """[(layer name, Shape)] of the top cell's metal and cuts that belong to room ``path``: shapes touching its
    rectangle on a net of its devices (found by extraction)."""
    from .check import extract
    from .terminals import inside_point, placed
    room = read(layout, top)[path]
    l2n, regions = extract(layout, top, table)
    ours = set()
    for t in placed(layout, top, sidecar, table):         # whatever their names
        if t.instance == path or t.instance.startswith(path + "/"):
            reg = regions.get(t.layer)
            net = l2n.probe_net(reg, t.at) if reg is not None else None
            if net is not None:
                ours.add(net.cluster_id)
    out = []
    rect = room["box"].to_itype(layout.dbu)
    for name in _routing_layers(table):
        li = layout.find_layer(*table.layer(name))
        if li is None or name not in regions:
            continue
        for sh in top.shapes(li).each():
            if sh.is_text() or not sh.bbox().overlaps(rect):
                continue
            poly = sh.polygon
            pts = (db.Region(poly) & db.Region(rect))
            if pts.is_empty():
                continue
            # a point on the metal: the centre of an L-shaped wire's box is off it (the wire was left behind)
            inside = inside_point(next(iter(pts.each())), layout.dbu)
            net = l2n.probe_net(regions[name], inside)
            if net is not None and net.cluster_id in ours:
                out.append((name, sh))
    return out


def copy(layout, top, sidecar, table, src, dst, mirror=False):
    """Room ``src``'s placement and wires repeated onto room ``dst`` (same block), as is or ``mirror``ed left to
    right: each device of ``dst`` placed where its counterpart is in ``src``, relative to the room, with its
    abutments and folds; ``dst``'s own
    wires removed and ``src``'s copied, cut at the room's edge; ``dst`` resized to ``src``. Returns a report:
    {"placed": [...], "missing": [relative names with no counterpart], "wires": n, "removed": n,
    "overlaps": [(device, device)]}."""
    from .importer import instances_by_name
    if any("rtl" in sidecar["instances"].get(path, {}) for path in (src, dst)):
        raise ValueError("Place or move RTL pins with Place RTL Pins")
    rooms = read(layout, top)
    if src not in rooms or dst not in rooms:
        raise KeyError("no room %s" % (src if src not in rooms else dst))
    if rooms[src]["block"] != rooms[dst]["block"]:
        raise ValueError("rooms %s (%s) and %s (%s) are different blocks" % (
            src, rooms[src]["block"], dst, rooms[dst]["block"]))
    sb, db_ = rooms[src]["box"], rooms[dst]["box"]
    frame = db.DCplxTrans(db_.left, db_.bottom)
    if mirror:
        frame = frame * db.DCplxTrans(1.0, 180.0, True, sb.width(), 0)
    t = frame * db.DCplxTrans(-sb.left, -sb.bottom)
    insts = instances_by_name(top)
    rep = {"placed": [], "missing": [], "wires": 0, "removed": 0, "overlaps": []}
    # both rooms' wires as they are now, before any device moves (moving changes what they touch)
    old_wires = wires(layout, top, sidecar, table, dst)
    retag = _new_branches(layout, top)
    new_wires = [(name, db.Region(sh.polygon), sh.bbox(), retag(sh))
                 for name, sh in wires(layout, top, sidecar, table, src)]
    for name in members(sidecar, src):
        rel = name[len(src) + 1:]
        other = dst + "/" + rel
        if name not in insts:
            continue
        if other not in insts:
            rep["missing"].append(rel)
            continue
        insts[other].dcplx_trans = t * insts[name].dcplx_trans
        specs = [sidecar["instances"][n] for n in (name, other)]
        if fold.fingers(insts[name]) != fold.fingers(insts[other]) and specs[0]["params"] == specs[1]["params"]:
            fold.set_fold(insts[other], specs[1], fold.fingers(insts[name]), table.grid)
        rep["placed"].append(other)
    abut.carry(layout, top, top, sidecar, {src + p[len(dst):]: p for p in rep["placed"]}, t)
    # the target's own wires out (a wire leaving the room keeps its part outside), the source's in, cut at the
    # room's edge; vias only whole
    cuts = {cut for _, cut, _, _ in table.stack if cut}
    drect = db.Region(db_.to_itype(layout.dbu))
    left, drawn = [], {}
    for name, sh in old_wires:
        if not sh.is_valid():
            continue
        outside = db.Region(sh.polygon) - drect
        if not outside.is_empty() and name not in cuts:
            left.append((name, outside, _tags(sh)))
        sh.delete()
        rep["removed"] += 1
    rect = db.Region(sb.to_itype(layout.dbu))
    it = t.to_itrans(layout.dbu)
    for name, poly, bbox, tags in new_wires:
        inner = sb.to_itype(layout.dbu)
        if name in cuts and not (inner.contains(bbox.p1) and inner.contains(bbox.p2)):
            continue
        piece = (poly & rect).transformed(it)
        _insert(top.shapes(layout.layer(*table.layer(name))), piece, tags)
        drawn.setdefault(name, db.Region()).insert(piece)
        rep["wires"] += 1
    _put_back(layout, top, table, left, drawn)
    _set_box(layout, top, read(layout, top)[dst], t * sb)
    # devices of the target that now overlap anything else, other than the partner they are abutted to
    insts = instances_by_name(top)
    shared = {frozenset((r[0], r[2])) for r in abut.records(top, sidecar)}
    placed = set(rep["placed"])
    for a in sorted(placed):
        for b, ib in insts.items():
            if b == a or (b in placed and b < a) or frozenset((a, b)) in shared:
                continue
            if (insts[a].dbbox() & ib.dbbox()).area() > 1e-6:
                rep["overlaps"].append((a, b))
    return rep


def in_room(path):
    """A test for terminals: whether one belongs to room ``path`` (its instance is the room or inside it)."""
    def ours(term):
        return term.instance is not None and (term.instance == path or term.instance.startswith(path + "/"))
    return ours


def joined_across(layout, top, sidecar, table, path):
    """The nets that connect room ``path`` to the rest of the cell now: a terminal inside and one outside, and no
    flight line between the two sides. Select room records them, so Reconnect joins only these again."""
    from .check import check
    from .terminals import by_net
    ours = in_room(path)
    res = check(layout, top, sidecar, table)
    open_across = {net for net, pairs in res.pairs.items() for a, b in pairs if ours(a) != ours(b)}
    both = {net for net, terms in by_net(layout, top, sidecar, table).items()
            if any(ours(t) for t in terms) and not all(ours(t) for t in terms)}
    return sorted(both - open_across)


def reconnect(layout, top, sidecar, table, path, width=None, nets=None, rules=None):
    """After room ``path`` was moved with its wires (Select room, then KLayout's Move): the nets that cross its
    edge joined again: each flight line between a terminal of the room and one outside it is routed, as Route all
    does, then the router's wires left hanging near the room are removed (``stubs.remove``). Flight lines with both
    ends inside or both outside are left alone. ``nets``: only these (``joined_across`` before the move), so a net
    that never crossed the edge is not routed now. ``width`` (um) and ``rules`` (the nets' own) as in Route all.
    Returns {"nets": [...], "routes": n, "failed": [(net, why)], "removed": n}."""
    return extensions.get("reconnect_room")(layout, top, sidecar, table, path, width=width, nets=nets, rules=rules)


# -- a room made into a block cell ---------------------------------------------------------------------------
def make_block(layout, top, sidecar, table, path, block_sidecar):
    """Room ``path`` made into a cell named after its block, and every room of that block whose devices have the
    same parameters replaced by an instance of it (at the room's corner). ``block_sidecar``: the block imported
    on its own (``importer`` on its subcircuit, so its device names are the relative ones, ``XM1``); the room's
    devices must match it, parameters included. The rooms' devices and wires move into the cell (wires cut at
    the room's edge, parts outside kept in the top); the top's sidecar loses those devices and gets one "block"
    instance per room, its ports on the nets its devices had. Returns {"cell", "replaced": [paths], "kept":
    {path: why}}; raises ValueError when the room can't be made a block."""
    from .importer import PREFIX, instances_by_name
    rooms = read(layout, top)
    if path not in rooms:
        raise KeyError("no room %s" % path)
    block = rooms[path]["block"]
    if layout.has_cell(block):
        raise ValueError("a cell %s exists already: place it instead (import with blocks)" % block)
    want = block_sidecar["instances"]

    def matches(p):
        mine = {n[len(p) + 1:]: sidecar["instances"][n] for n in members(sidecar, p)}
        if set(mine) != set(want):
            return "its devices are not the block's"
        diff = [n for n in want if mine[n]["params"] != want[n]["params"] or mine[n]["cell"] != want[n]["cell"]]
        return "%s differ from the block's" % ", ".join(diff) if diff else None

    why = matches(path)
    if why:
        raise ValueError("room %s: %s" % (path, why))
    # the ports' nets, per room: through a device terminal on the block's net of that name
    port_at = {}
    for port in block_sidecar["ports"]:
        for dev, spec in want.items():
            term = next((t for t, n in spec["terminals"].items() if n == port), None)
            if term:
                port_at[port] = (dev, term)
                break
    cell = layout.create_cell(block)
    box = rooms[path]["box"]
    to_cell = db.DCplxTrans(-box.left, -box.bottom)
    insts = instances_by_name(top)
    old_wires = wires(layout, top, sidecar, table, path)
    for n in members(sidecar, path):
        inst = insts[n]
        new = cell.insert(db.DCellInstArray(inst.cell_index, db.DCplxTrans(to_cell * inst.dcplx_trans)))
        new.set_property(props.SDL_INSTANCE, PREFIX + n[len(path) + 1:])
        if fold.fingers(inst) is not None:
            new.set_property(props.FOLD, str(fold.fingers(inst)))
    abut.carry(layout, top, cell, sidecar, {n: n[len(path) + 1:] for n in members(sidecar, path)}, to_cell)
    abutted = abut.records(top, sidecar)
    rect = db.Region(box.to_itype(layout.dbu))
    it = to_cell.to_itrans(layout.dbu)
    cuts = {cut for _, cut, _, _ in table.stack if cut}
    for name, sh in old_wires:
        li = layout.layer(*table.layer(name))
        poly = db.Region(sh.polygon)
        if name in cuts and (poly - rect).is_empty():
            _insert(cell.shapes(li), poly.transformed(it), _tags(sh))
        elif name not in cuts:
            _insert(cell.shapes(li), (poly & rect).transformed(it), _tags(sh))
    out = {"cell": block, "replaced": [], "kept": {}}
    for p, r in sorted(rooms.items()):
        if r["block"] != block:
            continue
        why = matches(p) if p != path else None
        if why:
            out["kept"][p] = why
            continue
        nets = {port: sidecar["instances"]["%s/%s" % (p, dev)]["terminals"][term]
                for port, (dev, term) in port_at.items()}
        here = wires(layout, top, sidecar, table, p) if p != path else old_wires
        prect = db.Region(r["box"].to_itype(layout.dbu))
        left = []
        for name, sh in here:
            if sh.is_valid():
                rest = db.Region(sh.polygon) - prect
                if not rest.is_empty() and name in cuts:
                    continue                    # a cut across the room's edge stays in the top, joining both sides
                if not rest.is_empty():
                    left.append((name, rest, _tags(sh)))
                sh.delete()
        place = db.ICplxTrans(db.DCplxTrans(r["box"].left, r["box"].bottom), layout.dbu)
        _put_back(layout, top, table, left, {name: db.Region(cell.shapes(layout.layer(*table.layer(name)))).transformed(
            place) for name in {item[0] for item in left}})
        insts = instances_by_name(top)
        for a, _, b, _ in abutted:
            if a.startswith(p + "/") and b.startswith(p + "/"):
                abut.remove_fill(layout, top, a, b)
        for n in members(sidecar, p):
            if n in insts:
                insts[n].delete()
            del sidecar["instances"][n]
        inst = top.insert(db.DCellInstArray(cell.cell_index(), db.DCplxTrans(r["box"].left, r["box"].bottom)))
        inst.set_property(props.SDL_INSTANCE, PREFIX + p)
        sidecar["instances"][p] = {"model": block, "library": "", "cell": block, "kind": "block", "params": {},
                                   "terminals": {port: nets.get(port) for port in block_sidecar["ports"]}}
        r["shape"].delete()
        r["text"].delete()
        out["replaced"].append(p)
    sidecar["rooms"] = [p for p in sidecar.get("rooms", []) if p not in out["replaced"]]
    return out
