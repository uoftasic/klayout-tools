"""Schematic RTL instances, edge pin plans and the LibreLane round trip."""

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile

import klayout.db as db
from klayout_tools.core import overlay_store, overlays, props

from klayout_tools.schematic import extensions, rooms

from . import digital

SUPPLIES = ("VPWR", "VGND")
SCL = "sky130_fd_sc_hd"
SKY130_LIBRARIES = tuple(f"sky130_fd_sc_{suffix}" for suffix in ("hd", "hdll", "hs", "hvl", "lp", "ls", "ms"))
_LIBRARY_PATTERNS = {"sky130A": "sky130*_sc_*", "gf180mcuD": "gf180mcu*_sc_*", "ihp-sg13g2": "sg13g2_stdcell*"}
LIBRARY_CANDIDATES = {
    "sky130A": SKY130_LIBRARIES,
    "gf180mcuD": ("gf180mcu_as_sc_mcu7t3v3", "gf180mcu_fd_sc_mcu7t5v0", "gf180mcu_fd_sc_mcu9t5v0"),
    "ihp-sg13g2": ("sg13g2_stdcell", "sg13g2_stdcell_hv"),
}
BOUNDARY = (235, 4)
_RANGE = re.compile(r"(.+)\[(-?[0-9]+):(-?[0-9]+)\]")


def expand_ports(text):
    """Expand comma-separated names and bus ranges in the supplied order."""
    out = []
    for token in text.split(","):
        name = token.strip()
        match = _RANGE.fullmatch(name)
        if match:
            base, first, last = match.groups()
            first, last = int(first), int(last)
            step = 1 if first <= last else -1
            if abs(first - last) >= 16384:
                raise ValueError(f"RTL bus {name} has too many bits")
            out.extend(f"{base}[{i}]" for i in range(first, last + step, step))
        else:
            out.append(name)
    if len(set(out)) != len(out) or any(not re.fullmatch(digital._PORT, name) for name in out):
        raise ValueError("RTL ports must be unique names, bit names or bus ranges")
    return out


def verilog_ports(source, module):
    """Read real elaborated port directions and indices using Yosys."""
    if not re.fullmatch(digital._IDENT, module):
        raise ValueError(f"invalid RTL module name {module!r}")
    yosys = shutil.which("yosys")
    if yosys is None:
        raise ValueError("Yosys is required to read RTL ports")
    with tempfile.TemporaryDirectory(prefix="sdl_rtl_ports_") as work:
        # Yosys accepts source paths as argv entries. The script contains
        # only the validated module name and a file name we control.
        command = [yosys, "-Q", "-T", "-o", str(Path(work) / "ports.json"),
                   "-p", f"hierarchy -check -top {module}; proc", str(source)]
        try:
            result = subprocess.run(command, cwd=source.parent, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"Yosys timed out reading {source}") from error
        if result.returncode:
            raise ValueError(f"could not read RTL module {module}: {result.stderr.strip() or result.stdout[-800:]}")
        design = json.loads((Path(work) / "ports.json").read_text())["modules"][module]
    out = {}
    for name, info in design["ports"].items():
        width = len(info["bits"])
        direction = info["direction"].upper()
        attrs = design["netnames"].get(name, {}).get("attributes", {})
        if width == 1 and not info.get("offset") and not attrs.get("single_bit_vector"):
            out[name] = direction
        else:
            offset = info.get("offset", 0)
            out.update((f"{name}[{i}]", direction) for i in range(offset, offset + width))
    return out


def instance_spec(device, source, cache):
    if not source:
        raise ValueError("RTL instances need a schematic or netlist file to resolve their Verilog source")
    verilog = Path(device.params["verilog"].strip("'\""))
    path = (Path(source).resolve().parent / verilog).resolve()
    if not path.is_file():
        raise ValueError(f"Verilog source not found: {path}")
    key = (path, device.model)
    if key not in cache:
        cache[key] = verilog_ports(path, device.model)
    directions = cache[key]
    order_text = device.params.get("rtl_ports", "").strip("'\"")
    if not order_text:
        raise ValueError("include rtl_ports with the ordered symbol pins in the xschem format")
    order = expand_ports(order_text)
    if not (set(directions) <= set(order) <= set(directions) | set(SUPPLIES)):
        missing = sorted(set(directions) - set(order))
        extra = sorted(set(order) - set(directions) - set(SUPPLIES))
        raise ValueError(f"rtl_ports differs from {device.model}: missing {missing}, extra {extra}")
    if set(directions) & set(SUPPLIES):
        raise ValueError("use schematic-only supply pins for VPWR and VGND")
    missing_supplies = [s for s in SUPPLIES if s not in order]
    if missing_supplies:
        # RTL-1: the supplies are explicit pins on the symbol, so LVS sees how they are wired
        raise ValueError("add the supply pins %s to the RTL symbol (pins and rtl_ports): the block's supplies are "
                         "wired in the schematic" % " and ".join(missing_supplies))
    if len(order) != len(device.nodes):
        raise ValueError(f"rtl_ports has {len(order)} pins, the schematic connects {len(device.nodes)} nets")
    return {
        "model": device.model, "library": "", "cell": "", "kind": "digital", "params": {},
        "terminals": dict(zip(order, device.nodes)),
        "rtl": {"source": str(path), "directions": directions},
    }


def create_instance(layout, top, name, module):
    from klayout_tools.schematic.importer import GAP, PREFIX

    x0, y0, x1, y1 = _parking_box(top.dbbox(), GAP)
    cell = layout.create_cell(f"{module}$rtl")
    inst = top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(x0, y0)))
    inst.set_property(props.SDL_INSTANCE, PREFIX + name)
    inst.set_property(props.RTL_INSTANCE, "sdl:rtl")
    room = rooms._draw(layout, top, name, module, db.DBox(x0, y0, x1, y1))
    room["shape"].set_property(props.ROOM_OUTLINE, name)
    return inst


def _parking_box(occupied, gap):
    # 5 nm sky130 grid, including when an adjacent analog shape is off grid.
    x = math.floor((occupied.left if not occupied.empty() else 0) * 200) / 200
    y = math.floor(((occupied.bottom if not occupied.empty() else 0) - gap) * 200) / 200
    return x, y - 75.0, x + 77.0, y


def update_instance_spec(spec, inst):
    spec["cell"] = inst.cell.name
    if inst.cell.child_instances():
        spec["kind"] = "block"
        for supply in SUPPLIES:
            spec["terminals"].setdefault(supply, supply)


def room_instance(layout, top, sidecar, path):
    from klayout_tools.schematic.importer import instances_by_name

    spec = sidecar["instances"].get(path)
    if not spec or not spec.get("rtl"):
        raise ValueError(f"{path} is not an RTL instance")
    inst = instances_by_name(top).get(path)
    room = rooms.read(layout, top).get(path)
    if inst is None or room is None or not digital._rectangle(room["shape"]):
        raise ValueError(f"{path} needs a rectangular room and its placed RTL instance")
    if inst.is_complex() or inst.is_regular_array() or inst.trans.rot != db.Trans.R0.rot:
        raise ValueError("RTL rooms currently use an unrotated instance")
    return room["box"], inst, spec


def resize(layout, top, sidecar, path, box, grid):
    """Edit the proposed boundary without moving connected geometry."""
    previous, inst, _ = room_instance(layout, top, sidecar, path)
    digital._coords(box, round(grid * digital.UNITS), "room")
    # Older pin plans recorded only the metal and name. Capture any edge we
    # can identify before resizing makes its old location ambiguous.
    for layer, rect, shape in planned_pins(layout, inst).values():
        if shape.property(props.RTL_PIN_EDGE) is None:
            edge = _pin_edge(rect.moved(inst.dtrans.disp), layer, previous)
            if edge:
                shape.set_property(props.RTL_PIN_EDGE, edge)
    room = rooms.read(layout, top)[path]
    rooms._set_box(layout, top, room, box)
    room["shape"].set_property(props.ROOM_OUTLINE, path)


def _origin(box):
    return db.DVector(box.left, box.bottom)


def planned_pins(layout, inst):
    """{pin: (metal, DBox in the anchor cell, Shape)}: the pin plan, kept in the overlay cell named after the
    block's anchor cell (``core.overlay_store``), so it follows the instance."""
    li = overlay_store.find_layer(layout, overlays.RTL_PIN_PLAN)
    plan = overlay_store.cell(layout, inst.cell.name, create=False)
    pins = {}
    if li is not None and plan is not None:
        for shape in plan.shapes(li).each():
            value = shape.property(props.RTL_PIN)
            if shape.is_box() and isinstance(value, str):
                layer, sep, name = value.partition(" ")
                if sep:
                    pins[name] = (layer, shape.dbox, shape)
    return pins


def pdk_root():
    return Path(os.environ.get("PDK_ROOT", "/foss/pdks")).resolve()


def libraries(pdk="sky130A"):
    """Installed library candidates with the views needed for a LibreLane probe."""
    if pdk not in _LIBRARY_PATTERNS:
        raise ValueError(f"RTL library comparison does not support {pdk}")
    root = pdk_root() / pdk
    found = {}
    base = root / "libs.tech/librelane"
    config = base / "config.tcl"
    pdk_libs = _liberty_views(config) if pdk == "sky130A" else ()
    names = set(LIBRARY_CANDIDATES[pdk])
    names.update(directory.name for directory in base.glob(_LIBRARY_PATTERNS[pdk]) if directory.is_dir())
    for name in sorted(names):
        directory = base / name
        ref = root / "libs.ref" / name
        scl_config = directory / "config.tcl"
        required = [config, scl_config, directory / "tracks.info"]
        patterns = ["lef/*.lef", "gds/*.gds"]
        liberty = ()
        if pdk == "sky130A":
            required.extend(ref / "techlef" / f"{name}__{corner}.tlef" for corner in ("nom", "min", "max"))
            required.extend((ref / "cdl" / f"{name}.cdl", ref / "verilog" / f"{name}.v"))
            liberty = _liberty_views(scl_config) or pdk_libs
            required.extend(ref / "lib" / f"{name}{suffix}" for suffix in liberty)
            patterns.append("spice/*.spice")
        elif pdk == "gf180mcuD":
            patterns.extend(f"techlef/*__{corner}.tlef" for corner in ("nom", "min", "max"))
        else:
            required.extend((ref / "lef" / "sg13g2_tech.lef", ref / "lef" / f"{name}.lef"))
        if not liberty:
            patterns.append("lib/*.lib*")
        missing = [str(p.relative_to(root)) for p in required if not p.is_file()]
        for view in patterns:
            if not any(p.is_file() for p in ref.glob(view)):
                missing.append(str(ref.relative_to(root) / view))
        found[name] = ", ".join(missing)
    return found


def _liberty_views(config):
    if not config.is_file():
        return ()
    # SKY130's Tcl configs name the Liberty files explicitly, including the compression suffix.
    return re.findall(r"(?m)^\s*[^#\s]\S*/lib/\$::env\(STD_CELL_LIBRARY\)(__[\w]+\.lib(?:\.gz)?)(?=[\s\\\"]|$)",
                      config.read_text())


def io_tracks(library=SCL):
    missing = libraries().get(library)
    if missing is None:
        raise ValueError(f"Unknown SKY130 standard-cell library {library!r}")
    if missing:
        raise ValueError(f"Standard-cell library {library} has incomplete PDK views: {missing}")
    path = pdk_root() / "sky130A" / "libs.tech" / "librelane" / library / "tracks.info"
    tracks = {}
    for line in path.read_text().splitlines():
        if line.strip():
            layer, axis, offset, pitch = line.split()
            tracks[layer, axis] = (float(offset), float(pitch))
    return tracks


def edge_pins(box, table, tracks, point, names, pitch_tracks=1):
    """Project a click onto the nearest edge and snap the pin group to tracks."""
    if table.name != "sky130A":
        raise ValueError("RTL edge pin placement currently supports sky130A")
    if pitch_tracks < 1:
        raise ValueError("pin group pitch must be at least one track")
    distances = [abs(point.x - box.left), abs(point.x - box.right),
                 abs(point.y - box.bottom), abs(point.y - box.top)]
    edge = min(range(4), key=distances.__getitem__)
    horizontal = edge < 2
    layer, axis = ("met3", "Y") if horizontal else ("met2", "X")
    offset, pitch = tracks[layer, axis]
    grid = table.grid
    width, _ = table.width_space(layer)
    width = round(math.ceil((width / (2 * grid)) - 1e-9) * 2 * grid, 6)
    length = math.ceil((max(width, table.um(f"{layer}_area") / width) / grid) - 1e-9) * grid
    along = point.y - box.bottom if horizontal else point.x - box.left
    start = offset + round((along - offset) / pitch) * pitch
    end = start + (len(names) - 1) * pitch_tracks * pitch
    span = box.height() if horizontal else box.width()
    depth = box.width() if horizontal else box.height()
    if start - width / 2 < -1e-9 or end + width / 2 > span + 1e-9 or length > depth + 1e-9:
        raise ValueError("pin group does not fit on this edge")
    bounds = [(0, length), (depth - length, depth)]
    low, high = bounds[edge % 2]
    pins = []
    for i, name in enumerate(names):
        center = start + i * pitch_tracks * pitch
        a, b = center - width / 2, center + width / 2
        rect = db.DBox(low, a, high, b) if horizontal else db.DBox(a, low, b, high)
        pins.append((name, layer, rect))
    return pins


def place_pins(layout, top, sidecar, table, path, names, point, pitch_tracks=1, tracks=None):
    box, inst, spec = room_instance(layout, top, sidecar, path)
    names = list(names)
    if not names or len(set(names)) != len(names) or not set(names) <= spec["rtl"]["directions"].keys():
        raise ValueError("Select one or more distinct RTL signal ports")
    if tracks is None:
        tracks = io_tracks((spec["rtl"].get("settings") or {}).get("library", SCL))
    proposed = edge_pins(box, table, tracks, point, names, pitch_tracks)
    offset = _origin(box) - inst.dtrans.disp
    proposed = [(name, layer, rect.moved(offset)) for name, layer, rect in proposed]
    return _set_pins(layout, inst, table, box, proposed)


# -- supply pins on the power straps (RTL-6) ---------------------------------------------------------------------
def _pdn_config(settings, library=None):
    config = pdn_defaults(library or (settings or {}).get("library", SCL))
    config.update((settings or {}).get("extra") or {})
    return config


def strap_pairs(width, height, settings):
    """The room's VPWR / VGND strap pairs as the power grid draws them (``pdn_plan``, nominal, room frame):
    {"vertical": [(vpwr DBox, vgnd DBox)], "horizontal": [...], "layers": (vertical layer, horizontal layer)}.
    Each pair is a pitch's two straps, VPWR first (as LibreLane's PDN draws them; the RTL-1 edge run hardened
    with its pins there). Horizontal straps only with a multilayer grid. Raises ValueError for a core ring,
    which stops the straps inside the room, where an edge pin can't reach them."""
    config = _pdn_config(settings)
    if config.get("PDN_CORE_RING"):
        raise ValueError("Supply pins on the edge need straps that reach it, and a core ring ends them inside the "
                         "room: choose vertical or multilayer straps in Set up RTL power grid")
    plan = pdn_plan(width, height, (settings or {}).get("extra"), (settings or {}).get("library", SCL))
    core = plan["core"]
    if core is None:
        raise ValueError(plan["warnings"][0] if plan["warnings"] else "The room has no core for a power grid")
    v_layer, h_layer = config["PDN_VERTICAL_LAYER"], config["PDN_HORIZONTAL_LAYER"]
    vertical = [r for layer, r in plan["straps"] if layer == v_layer and r.height() >= core.height() - 1e-6
                and r.bottom >= core.bottom - 1e-6]
    horizontal = [r for layer, r in plan["straps"] if layer == h_layer and r.width() >= core.width() - 1e-6
                  and r.left >= core.left - 1e-6] if config.get("PDN_MULTILAYER") else []
    return {"vertical": list(zip(vertical[0::2], vertical[1::2])),
            "horizontal": list(zip(horizontal[0::2], horizontal[1::2])), "layers": (v_layer, h_layer)}


def _snap(v, grid):
    return round(round(v / grid) * grid, 9)


def supply_pin_pair(box, table, settings, point, edge=None, pair=None):
    """VPWR and VGND pins (room frame: [(name, layer, DBox)]) on the strap pair nearest ``point`` (a DPoint in the
    room frame) at the room edge nearest it, or at ``edge`` / strap ``pair`` index when given: across each strap,
    its width, from the edge inwards, deep enough for the layer's minimum area and twice the strap width. With
    the straps extended to the boundary (``PDN_EXTEND_TO``, set at harden) each pin lands on its strap."""
    if table.name != "sky130A":
        raise ValueError("RTL supply pins currently support sky130A")
    w, h = box.width(), box.height()
    straps = strap_pairs(w, h, settings)
    if edge is None:
        distances = {"left": point.x, "right": w - point.x, "bottom": point.y, "top": h - point.y}
        edge = min(distances, key=distances.get)
    side = edge in ("left", "right")
    pairs = straps["horizontal" if side else "vertical"]
    layer = straps["layers"][1 if side else 0]
    if not pairs:
        raise ValueError("No horizontal straps for the %s edge: choose multilayer straps in Set up RTL power grid, "
                         "or put the supplies on the top or bottom edge" % edge if side else
                         "No vertical straps fit the room: check Set up RTL power grid")

    def centre(p):
        c = (p[0].center() + p[1].center()) * 0.5
        return c.y if side else c.x
    if pair is None:
        at = point.y if side else point.x
        pair = min(range(len(pairs)), key=lambda k: abs(centre(pairs[k]) - at))
    elif not 0 <= pair < len(pairs):
        raise ValueError("The room has %d strap pairs now; place the supply pins again" % len(pairs))
    grid = table.grid
    width = (pairs[pair][0].height() if side else pairs[pair][0].width())
    area = table.rules.get(layer + "_area")
    depth = max(2 * width, (area.value / width) if area else 0.0)
    depth = math.ceil(depth / grid - 1e-9) * grid
    if depth > (w if side else h) / 2:
        raise ValueError("The room is too small for supply pins %g µm deep" % depth)
    out = []
    for name, strap in zip(SUPPLIES, pairs[pair]):
        a, b = (_snap(strap.bottom, grid), _snap(strap.top, grid)) if side else \
            (_snap(strap.left, grid), _snap(strap.right, grid))
        lo, hi = {"left": (0, depth), "right": (w - depth, w), "bottom": (0, depth), "top": (h - depth, h)}[edge]
        out.append((name, layer, db.DBox(lo, a, hi, b) if side else db.DBox(a, lo, b, hi)))
    return out


def place_supply_pins(layout, top, sidecar, table, path, point, settings=None):
    """Plan VPWR and VGND as edge pins on the strap pair nearest ``point`` (a DPoint in the top cell), in one
    step. Hardening then extends the straps to the room edge. Returns the pin names."""
    box, inst, spec = room_instance(layout, top, sidecar, path)
    settings = spec["rtl"].get("settings") or {} if settings is None else settings
    local = supply_pin_pair(box, table, settings, point - _origin(box))
    offset = _origin(box) - inst.dtrans.disp
    return _set_pins(layout, inst, table, box, [(n, layer, rect.moved(offset)) for n, layer, rect in local])


def clear_supply_pins(layout, top, sidecar, table, path):
    """Remove the planned supply pins, leaving the supplies to LibreLane again. Returns the names removed."""
    box, inst, _ = room_instance(layout, top, sidecar, path)
    plan = planned_pins(layout, inst)
    removed = [name for name in SUPPLIES if name in plan]
    for name in removed:
        plan[name][2].delete()
    if removed and not inst.cell.child_instances():
        _draw_placeholder(layout, inst, table)
    return removed


def _supply_place(pin, die, settings):
    """(edge, strap pair index) of a planned supply pin in the room frame ``die``, or (None, None) when it sits
    on no strap of the right net at an edge."""
    try:
        straps = strap_pairs(die.width(), die.height(), settings)
    except ValueError:
        return None, None
    which = SUPPLIES.index(pin.name)
    for edge in _matching_edges(pin.box, pin.layer, die):
        side = edge in ("left", "right")
        for k, pair in enumerate(straps["horizontal" if side else "vertical"]):
            s = pair[which]
            span = (s.bottom, s.top) if side else (s.left, s.right)
            got = (pin.box.bottom, pin.box.top) if side else (pin.box.left, pin.box.right)
            if abs(span[0] - got[0]) < 0.0051 and abs(span[1] - got[1]) < 0.0051:
                return edge, k
    return None, None


def supply_status(pins, die, settings):
    """{name: status} of the planned supply pins (``digital.Pin`` in the room frame ``die``): "Ready" on its
    strap at an edge, "Off the power strap", or "Unplaced" for one of the two placed without the other."""
    placed = {p.name: p for p in pins if p.name in SUPPLIES}
    if not placed:
        return {}
    out = {}
    for name in SUPPLIES:
        if name not in placed:
            out[name] = "Unplaced"
        else:
            out[name] = "Ready" if _supply_place(placed[name], die, settings)[0] else "Off the power strap"
    return out


def _split_supplies(pins):
    return [p for p in pins if p.name not in SUPPLIES], [p for p in pins if p.name in SUPPLIES]


def _resupply(old_die, new_die, pins, settings, table):
    """``pins`` for the outline ``new_die``: supply pins placed again on the same edge and strap pair (the
    straps move with the room's size), the others as they are."""
    supplies = [p for p in pins if p.name in SUPPLIES]
    if not supplies:
        return list(pins)
    edge, pair = _supply_place(supplies[0], old_die, settings)
    if edge is None:
        raise ValueError("Re-place the supply pins: they are off the power straps")
    placed = supply_pin_pair(new_die, table, settings, None, edge, pair)
    return [p for p in pins if p.name not in SUPPLIES] + [
        digital.Pin(name, layer, rect, "INOUT", "POWER" if name == SUPPLIES[0] else "GROUND")
        for name, layer, rect in placed]


def _check_pin_clearance(table, previous, proposed):
    moving = {name for name, _, _ in proposed}
    others = [(name, layer, rect) for name, (layer, rect, _) in previous.items() if name not in moving]
    for i, (name, layer, rect) in enumerate(proposed):
        _, space = table.width_space(layer)
        for other_name, other_layer, other in others + proposed[:i]:
            if layer == other_layer and rect.enlarged(space - 1e-9, space - 1e-9).touches(other):
                raise ValueError(f"{name} is too close to {other_name} on {layer}")


def _carry_labels(layout, top, table, moves):
    """Top-level port labels, and Label ports' pin shapes, that sit on an RTL pin moved from one rectangle to
    another (``moves``: [(metal, old DBox, new DBox)] in ``top``'s coordinates) go with it: left behind, a label
    floats or lands on another pin (a short)."""
    picked = []
    for metal, old, new in moves:
        if old == new:
            continue
        delta = (new.center() - old.center())
        near = old.enlarged(0.001, 0.001)
        for ld in (table.label.get(metal), table.pin.get(metal)):
            li = layout.find_layer(*ld) if ld else None
            if li is None:
                continue
            for shape in top.shapes(li).each_touching(near.to_itype(layout.dbu)):
                inside = near.contains(shape.dtext.position()) if shape.is_text() else \
                    near.contains(shape.dbbox().p1) and near.contains(shape.dbbox().p2)
                if inside:
                    picked.append((shape, delta))
    for shape, delta in picked:                  # collected first: a moved label must not be moved twice
        shape.transform(db.DTrans(delta))


def _lift_labels(layout, top, table, ports, olds):
    """Take away the top-level port labels and Label ports' pin shapes that touch an RTL pin's old rectangle
    (``olds``: [(metal, DBox)]): Label ports draws its pin over the net's metal next to the pin too, so after the
    pin moves they would float or touch another pin. Returns the port names to label again."""
    names, doomed = set(), []
    for metal, old in olds:
        near = old.enlarged(0.001, 0.001).to_itype(layout.dbu)
        li_label = layout.find_layer(*table.label[metal]) if metal in table.label else None
        pin_ld = table.pin.get(metal)
        li_pin = layout.find_layer(*pin_ld) if pin_ld and tuple(pin_ld) != tuple(table.label.get(metal, ())) else None
        area = db.Region(near)
        if li_pin is not None:
            for shape in top.shapes(li_pin).each_touching(near):
                if not shape.is_text() and not db.Region(shape.polygon).interacting(db.Region(near)).is_empty():
                    area += db.Region(shape.polygon)
                    doomed.append(shape)
        if li_label is not None:
            for shape in top.shapes(li_label).each_touching(area.bbox()):
                if shape.is_text() and shape.text.string in ports and \
                        not area.interacting(db.Region(db.Box(shape.text.trans.disp, shape.text.trans.disp)
                                                       .enlarged(1, 1))).is_empty():
                    names.add(shape.text.string)
                    doomed.append(shape)
    for shape in doomed:
        if shape.is_valid():
            shape.delete()
    return sorted(names)


def _set_pins(layout, inst, table, box, proposed):
    previous = planned_pins(layout, inst)
    _check_pin_clearance(table, previous, proposed)
    _carry_labels(layout, inst.parent_cell, table,
                  [(layer, previous[name][1].moved(inst.dtrans.disp), rect.moved(inst.dtrans.disp))
                   for name, layer, rect in proposed if name in previous])
    shapes = overlay_store.cell(layout, inst.cell.name).shapes(overlay_store.layer(layout, overlays.RTL_PIN_PLAN))
    for name, layer, rect in proposed:
        if name in previous:
            previous[name][2].delete()
        shape = shapes.insert(rect)
        shape.set_property(props.RTL_PIN, f"{layer} {name}")
        edge = _pin_edge(rect.moved(inst.dtrans.disp), layer, box)
        if edge:
            shape.set_property(props.RTL_PIN_EDGE, edge)
    if not inst.cell.child_instances():
        _draw_placeholder(layout, inst, table)
    return [name for name, _, _ in proposed]


def _matching_edges(rect, layer, box):
    edges = {"met3": ("left", "right"), "met2": ("bottom", "top"), "met4": ("bottom", "top"),
             "met5": ("left", "right")}
    return [edge for edge in edges.get(layer, ()) if abs(getattr(rect, edge) - getattr(box, edge)) < 1e-6]


def _pin_edge(rect, layer, box):
    edges = _matching_edges(rect, layer, box)
    return edges[0] if len(edges) == 1 else None


def flip_pins(layout, top, sidecar, table, path, names, tracks):
    """Move placed pins straight across the room, keeping their metal, size and track."""
    box, inst, spec = room_instance(layout, top, sidecar, path)
    pins = planned_pins(layout, inst)
    if not names or len(set(names)) != len(names) or not set(names) <= spec["rtl"]["directions"].keys():
        raise ValueError("Select one or more distinct RTL signal ports")
    # Work in the pin plan's coordinates. A resize can move the boundary relative to its anchor.
    die = box.moved(-inst.dtrans.disp)
    opposite = {"left": "right", "right": "left", "bottom": "top", "top": "bottom"}
    source = None
    proposed = []
    for name in names:
        if name not in pins:
            raise ValueError(f"Place {name} before flipping it")
        layer, rect, shape = pins[name]
        edge = _pin_edge(rect, layer, die)
        recorded = shape.property(props.RTL_PIN_EDGE)
        if not edge or (recorded and edge != recorded) or _pin_status(rect, layer, die, tracks) != "Ready":
            raise ValueError(f"Repair {name} with Check RTL pins before flipping it")
        if source is not None and source != edge:
            raise ValueError("Select pins placed on the same room edge")
        source = edge
        target = opposite[edge]
        shift = getattr(die, target) - getattr(rect, target)
        delta = db.DVector(shift, 0) if edge in ("left", "right") else db.DVector(0, shift)
        proposed.append((name, layer, rect.moved(delta)))
    _set_pins(layout, inst, table, box, proposed)
    return opposite[source]


# -- RTL-2: rotation to an adjacent edge, even spreading, named groups -------------------------------------------
_CLOCKWISE = {"left": "top", "top": "right", "right": "bottom", "bottom": "left"}


def _edge_geometry(die, table, edge, tracks):
    """(layer, track offset, pitch, pin width, pin depth, edge length) of signal pins on ``edge`` of ``die`` (a
    DBox in the pin plan's frame), as ``edge_pins`` draws them."""
    side = edge in ("left", "right")
    layer, axis = ("met3", "Y") if side else ("met2", "X")
    offset, pitch = tracks[layer, axis]
    grid = table.grid
    width, _ = table.width_space(layer)
    width = round(math.ceil((width / (2 * grid)) - 1e-9) * 2 * grid, 6)
    depth = math.ceil((max(width, table.um(f"{layer}_area") / width) / grid) - 1e-9) * grid
    return layer, offset, pitch, width, depth, (die.height() if side else die.width())


def _edge_rect(die, edge, along, width, depth):
    """A pin's rectangle on ``edge`` of ``die`` centred ``along`` it (from the edge's lower or left end)."""
    a, b = along - width / 2, along + width / 2
    if edge in ("left", "right"):
        x0 = die.left if edge == "left" else die.right - depth
        return db.DBox(x0, die.bottom + a, x0 + depth, die.bottom + b)
    y0 = die.bottom if edge == "bottom" else die.top - depth
    return db.DBox(die.left + a, y0, die.left + b, y0 + depth)


def _clockwise(edge, length, along):
    """Distance from ``edge``'s clockwise start corner, of a point ``along`` it (clockwise: up the left edge,
    right along the top, down the right, left along the bottom)."""
    return along if edge in ("left", "top") else length - along


def _placed_on_one_edge(pins, names, die, tracks, what):
    source = None
    for name in names:
        if name not in pins:
            raise ValueError(f"Place {name} before {what} it")
        layer, rect, shape = pins[name]
        edge = _pin_edge(rect, layer, die)
        recorded = shape.property(props.RTL_PIN_EDGE)
        if not edge or (recorded and edge != recorded) or _pin_status(rect, layer, die, tracks) != "Ready":
            raise ValueError(f"Repair {name} with Check RTL pins before {what} it")
        if source is not None and source != edge:
            raise ValueError("Select pins placed on the same room edge")
        source = edge
    return source


def rotate_pins(layout, top, sidecar, table, path, names, tracks, clockwise=True):
    """Move placed pins of one edge to the adjacent edge, clockwise or not, so their order reads the same way
    round the room: the first pin (clockwise) keeps its share of the edge's length, the others keep their spacing
    in tracks, and the group moves inwards where it would run past the corner. The layer becomes the new side's
    (met3 left and right, met2 top and bottom). One undo step in the GUI. Returns the new edge."""
    box, inst, spec = room_instance(layout, top, sidecar, path)
    pins = planned_pins(layout, inst)
    if not names or len(set(names)) != len(names) or not set(names) <= spec["rtl"]["directions"].keys():
        raise ValueError("Select one or more distinct RTL signal ports")
    die = box.moved(-inst.dtrans.disp)
    source = _placed_on_one_edge(pins, names, die, tracks, "rotating")
    target = _CLOCKWISE[source] if clockwise else {v: k for k, v in _CLOCKWISE.items()}[source]
    _, s_off, s_pitch, _, _, s_len = _edge_geometry(die, table, source, tracks)
    layer, t_off, t_pitch, width, depth, t_len = _edge_geometry(die, table, target, tracks)
    side = source in ("left", "right")
    along = {n: (pins[n][1].center().y - die.bottom) if side else (pins[n][1].center().x - die.left) for n in names}
    order = sorted(names, key=lambda n: _clockwise(source, s_len, along[n]))
    s_index = {n: round((along[n] - s_off) / s_pitch) for n in names}
    gaps = [abs(s_index[b] - s_index[a]) for a, b in zip(order, order[1:])]
    first = _clockwise(source, s_len, along[order[0]]) / s_len * t_len
    step = 1 if target in ("left", "top") else -1          # tracks run clockwise up / right on these edges
    start = round((_clockwise(target, t_len, first) - t_off) / t_pitch)
    index = [start]
    for g in gaps:
        index.append(index[-1] + step * g)
    lowest = math.ceil((width / 2 - t_off) / t_pitch - 1e-9)
    highest = math.floor((t_len - width / 2 - t_off) / t_pitch + 1e-9)
    if max(index) - min(index) > highest - lowest or depth > (die.width() if target in ("left", "right") else
                                                              die.height()):
        raise ValueError(f"The {len(names)} pins do not fit on the {target} edge")
    shift = max(0, lowest - min(index)) - max(0, max(index) - highest)
    proposed = [(n, layer, _edge_rect(die, target, t_off + (i + shift) * t_pitch, width, depth))
                for n, i in zip(order, index)]
    _set_pins(layout, inst, table, box, proposed)
    return target


def spread_pins(layout, top, sidecar, table, path, names, edge, tracks):
    """Place ``names`` evenly over ``edge``'s free tracks, in the given order along the edge (left to right, bottom
    to top), keeping clear of the other pins there. For ports whose position does not matter: they are exact
    pins afterwards, so they show, route and harden like any other. (``IO_PIN_ORDER_CFG`` would leave them to
    LibreLane, but with a DEF template set LibreLane skips its own pin placement, so a room can't mix the two.)"""
    box, inst, spec = room_instance(layout, top, sidecar, path)
    if not names or len(set(names)) != len(names) or not set(names) <= spec["rtl"]["directions"].keys():
        raise ValueError("Select one or more distinct RTL signal ports")
    if edge not in _CLOCKWISE:
        raise ValueError("Pick the left, right, top or bottom edge")
    die = box.moved(-inst.dtrans.disp)
    layer, off, pitch, width, depth, length = _edge_geometry(die, table, edge, tracks)
    _, space = table.width_space(layer)
    others = [r for n, (l_, r, _) in planned_pins(layout, inst).items() if n not in names and l_ == layer]
    lowest = math.ceil((width / 2 - off) / pitch - 1e-9)
    highest = math.floor((length - width / 2 - off) / pitch + 1e-9)
    free = [i for i in range(lowest, highest + 1)
            if not any(_edge_rect(die, edge, off + i * pitch, width, depth).enlarged(space - 1e-9, space - 1e-9)
                       .touches(r) for r in others)]
    if len(free) < len(names):
        raise ValueError(f"The {edge} edge has {len(free)} free tracks for {len(names)} pins")
    picks = [free[int((k + 0.5) * len(free) / len(names))] for k in range(len(names))]
    proposed = [(n, layer, _edge_rect(die, edge, off + i * pitch, width, depth)) for n, i in zip(names, picks)]
    _set_pins(layout, inst, table, box, proposed)
    return [n for n, _, _ in proposed]


def pin_groups(spec):
    """The room's named pin groups: {name: [ports, in order]} (kept with the room in the sidecar)."""
    return dict(spec["rtl"].get("groups") or {})


def save_group(spec, name, ports):
    """Keep ``ports`` (in order) as the named group ``name``; an empty list deletes it. Ports must be the
    module's signal ports."""
    if not re.fullmatch(r"[A-Za-z_][\w.-]*", name or ""):
        raise ValueError("A group name starts with a letter and has letters, digits, _ . or - only")
    ports = list(ports)
    groups = pin_groups(spec)
    if not ports:
        groups.pop(name, None)
    else:
        unknown = [p for p in ports if p not in spec["rtl"]["directions"]]
        if unknown or len(set(ports)) != len(ports):
            raise ValueError("A group holds distinct signal ports of the module: not %s" % ", ".join(unknown or ports))
        groups[name] = ports
    spec["rtl"]["groups"] = groups
    return groups


def stale_groups(spec):
    """{group: [ports gone from the module]} after an ECO changed the ports."""
    return {g: [p for p in ports if p not in spec["rtl"]["directions"]]
            for g, ports in pin_groups(spec).items() if any(p not in spec["rtl"]["directions"] for p in ports)}


def edge_repairs(layout, top, sidecar, path, tracks):
    """Return placed pins grouped by their recorded side when that side needs repair."""
    box, inst, spec = room_instance(layout, top, sidecar, path)
    groups, affected = {}, set()
    for name, (layer, rect, shape) in planned_pins(layout, inst).items():
        if name not in spec["rtl"]["directions"]:
            continue
        edge = shape.property(props.RTL_PIN_EDGE)
        if edge not in ("top", "bottom", "left", "right"):
            continue
        absolute = rect.moved(inst.dtrans.disp)
        groups.setdefault(edge, []).append((name, layer, absolute))
        if _pin_status(absolute, layer, box, tracks) != "Ready" or edge not in _matching_edges(absolute, layer, box):
            affected.add(edge)
    return {edge: pins for edge, pins in groups.items() if edge in affected}


def preview_edge_repair(layout, top, sidecar, table, path, edge, tracks):
    box, inst, _ = room_instance(layout, top, sidecar, path)
    pins = edge_repairs(layout, top, sidecar, path, tracks).get(edge)
    if not pins:
        raise ValueError(f"No placed pins need moving on the {edge} edge")
    vertical = edge in ("left", "right")
    layer, axis = ("met3", "Y") if vertical else ("met2", "X")
    origin = box.bottom if vertical else box.left
    offset, pitch = tracks[layer, axis]

    def along(rect):
        return rect.center().y if vertical else rect.center().x

    ordered = sorted(pins, key=lambda pin: along(pin[2]))
    for name, metal, _ in ordered:
        if metal != layer:
            raise ValueError(f"{name} uses an incompatible layer for the {edge} edge")
    first = along(ordered[0][2])
    shift = origin + offset + round((first - origin - offset) / pitch) * pitch - first

    def moved(original, delta):
        normal = getattr(box, edge) - getattr(original, edge)
        return original.moved(db.DVector(normal, delta) if vertical else db.DVector(delta, normal))

    # the edge moved (a resize): one shift keeps the pins' spacing; the track grid changed (another cell library):
    # each pin to its nearest track, in order, one track apart at least and inside the edge. Pins that a smaller
    # room leaves off the edge are refused, not packed
    proposed = [(name, layer, moved(rect, shift)) for name, _, rect in ordered]
    statuses = {_pin_status(rect, layer, box, tracks) for _, _, rect in proposed}
    if "Off the track grid" in statuses and "Off the edge" not in statuses:
        half = max(min(rect.height(), rect.width()) for _, _, rect in ordered) / 2
        span = box.height() if vertical else box.width()
        low = math.ceil((half - offset) / pitch - 1e-9)
        high = math.floor((span - half - offset) / pitch + 1e-9)
        if high - low + 1 < len(ordered):
            raise ValueError(f"The {edge} edge has {max(0, high - low + 1)} tracks for {len(ordered)} pins")
        index = []
        for _, _, rect in ordered:
            k = max(low, round((along(rect) - origin - offset) / pitch))
            index.append(max(k, index[-1] + 1) if index else k)
        for i in reversed(range(len(index))):
            index[i] = min(index[i], high if i == len(index) - 1 else index[i + 1] - 1)
        proposed = [(name, layer, moved(rect, origin + offset + k * pitch - along(rect)))
                    for (name, _, rect), k in zip(ordered, index)]
    for name, _, rect in proposed:
        problem = _pin_status(rect, layer, box, tracks)
        if problem != "Ready":
            raise ValueError(f"Cannot move the {edge} pins as a group: {name} is {problem.lower()}")
        digital._coords(rect, round(table.grid * digital.UNITS), name)
    _check_pin_clearance(table, planned_pins(layout, inst),
                         [(name, metal, rect.moved(-inst.dtrans.disp)) for name, metal, rect in proposed])
    return proposed


def move_edge_pins(layout, top, sidecar, table, path, edge, tracks, preview):
    box, inst, _ = room_instance(layout, top, sidecar, path)
    proposed = preview_edge_repair(layout, top, sidecar, table, path, edge, tracks)
    if proposed != preview:
        raise ValueError("RTL pin plan changed since preview")
    return _set_pins(layout, inst, table, box,
                     [(name, layer, rect.moved(-inst.dtrans.disp)) for name, layer, rect in proposed])


def _clear_placeholder(layout, inst, table):
    for layer in set(table.layers.values()) | set(table.pin.values()) | set(table.label.values()):
        index = layout.find_layer(*layer)
        if index is not None:
            inst.cell.shapes(index).clear()


def _draw_placeholder(layout, inst, table):
    # Before hardening the anchor cell contains only the planned pins.
    _clear_placeholder(layout, inst, table)
    for name, (metal, rect, _) in planned_pins(layout, inst).items():
        inst.cell.shapes(layout.layer(*table.layer(metal))).insert(rect)
        inst.cell.shapes(layout.layer(*table.pin[metal])).insert(rect)
        at = rect.center()
        inst.cell.shapes(layout.layer(*table.label[metal])).insert(db.DText(name, db.DTrans(at.x, at.y)))


def reconcile_pins(layout, inst, table, directions):
    removed = [shape for name, (_, _, shape) in planned_pins(layout, inst).items()
               if name not in directions and name not in SUPPLIES]
    for shape in removed:
        shape.delete()
    if removed and not inst.cell.child_instances():
        _draw_placeholder(layout, inst, table)


def terminals(layout, inst, name, table, spec):
    from klayout_tools.schematic.terminals import labelled_terminals

    child = next(inst.cell.each_inst(), None)
    if child is None:
        return labelled_terminals(layout, inst, name, table, tuple(spec["terminals"]))
    result = labelled_terminals(layout, child, name, table, tuple(spec["terminals"]))
    transform = inst.dcplx_trans
    for term in result:
        term.at, term.box = transform * term.at, transform * term.box
    return result


def _hdl_digest(source):
    """Fingerprint the top source and literal, source-relative includes."""
    digest = hashlib.sha256()
    seen = set()
    pending = [source]
    while pending:
        path = pending.pop().resolve()
        if path in seen:
            continue
        seen.add(path)
        digest.update(os.fsencode(path))
        if not path.is_file() and path != source:
            continue
        data = path.read_bytes()
        digest.update(data)
        for name in re.findall(rb'^\s*`include\s+"([^"]+)"', data, re.M):
            pending.append(path.parent / os.fsdecode(name))
    return digest.hexdigest()


def _snapshot(layout, top, sidecar, path):
    box, inst, spec = room_instance(layout, top, sidecar, path)
    directions = spec["rtl"]["directions"]
    plan = planned_pins(layout, inst)
    supplies = [name for name in SUPPLIES if name in plan]          # RTL-6: both or neither
    if set(plan) - set(supplies) != set(directions) or len(supplies) == 1:
        missing = ", ".join(sorted((set(directions) | (set(SUPPLIES) if supplies else set())) - set(plan))) or "none"
        extra = ", ".join(sorted(set(plan) - set(directions) - set(SUPPLIES))) or "none"
        raise ValueError(f"pin plan differs from RTL. Missing: {missing}. Extra: {extra}.")
    source = Path(spec["rtl"]["source"])
    offset = inst.dtrans.disp - _origin(box)
    local_pins = [digital.Pin(name, plan[name][0], plan[name][1].moved(offset), directions[name])
                  for name in sorted(directions)]
    local_pins += [digital.Pin(name, plan[name][0], plan[name][1].moved(offset), "INOUT",
                               "POWER" if name == SUPPLIES[0] else "GROUND") for name in supplies]
    local_die = db.DBox(0, 0, box.width(), box.height())
    signature = (spec["model"], str(source), _hdl_digest(source),
                 str(box), [(pin.name, pin.layer, str(pin.box), pin.direction) for pin in local_pins])
    return inst, spec, signature, local_die, local_pins


def _work_dir(parent):
    if parent is not None:
        Path(parent).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="rtl_", dir=parent))


def prepare_run(layout, top, sidecar, table, path, parent, settings):
    if table.name != "sky130A":
        raise ValueError("LibreLane RTL hardening currently supports sky130A")
    problems = [f"{name}: {status}" for name, status, _ in
                pin_preflight(layout, top, sidecar, path, io_tracks(settings.get("library", SCL)))
                if status != "Ready"]
    if problems:
        raise ValueError("RTL pin preflight failed. " + "; ".join(problems))
    _, spec, signature, die, pins = _snapshot(layout, top, sidecar, path)
    box = rooms.read(layout, top)[path]["box"]
    digital._coords(box, round(table.grid * digital.UNITS), "room")
    if verilog_ports(Path(spec["rtl"]["source"]), spec["model"]) != spec["rtl"]["directions"]:
        raise ValueError("RTL ports changed. Update from schematic before hardening.")
    work, config = write_hardening(parent, spec, table, die, pins, settings)
    return work, config, signature


def write_hardening(parent, spec, table, die, pins, settings):
    validate_extra(settings.get("extra", {}))
    work = _work_dir(parent)
    inputs = {key: value for key, value in settings.items() if key not in {"library", "reserve", "target"}}
    if any(pin.name in SUPPLIES for pin in pins):     # RTL-6: the straps run out to the edge pins
        inputs["extra"] = dict(inputs.get("extra") or {}, PDN_EXTEND_TO="boundary")
    config = digital.write_inputs(
        work, spec["model"], die, pins, [spec["rtl"]["source"]], grid=table.grid,
        vdd=SUPPLIES[0], gnd=SUPPLIES[1], **inputs,
    )
    (work / "request.json").write_text(json.dumps(settings) + "\n")
    return work, config


def validate_extra(extra):
    if extra.keys() & {"PDK", "STD_CELL_LIBRARY", "FP_TRACKS_INFO", "IO_PIN_H_LAYER", "IO_PIN_V_LAYER"}:
        raise ValueError("Select the library and track grid through RTL block settings")


def _pin_status(rect, layer, die, tracks):
    tolerance = 1e-6
    if (rect.empty() or rect.width() <= 0 or rect.height() <= 0 or
            not rect.inside(die.enlarged(tolerance, tolerance))):
        return "Off the edge"
    if not _matching_edges(rect, layer, die):
        return "Off the edge"
    if layer == "met3":
        axis, at = "Y", rect.center().y - die.bottom
    else:
        axis, at = "X", rect.center().x - die.left
    offset, pitch = tracks[layer, axis]
    index = (at - offset) / pitch
    return "Ready" if abs(index - round(index)) <= tolerance else "Off the track grid"


def pin_preflight(layout, top, sidecar, path, tracks):
    """Report the status and absolute rectangle of every signal pin."""
    die, inst, spec = room_instance(layout, top, sidecar, path)
    pins = planned_pins(layout, inst)
    rows = []
    for name in spec["rtl"]["directions"]:
        if name not in pins:
            rows.append((name, "Unplaced", None))
            continue
        layer, rect, shape = pins[name]
        absolute = rect.moved(inst.dtrans.disp)
        edge = shape.property(props.RTL_PIN_EDGE)
        status = ("Off the edge" if edge and edge not in _matching_edges(absolute, layer, die) else
                  _pin_status(absolute, layer, die, tracks))
        rows.append((name, status, absolute))
    planned = [digital.Pin(n, layer, rect.moved(inst.dtrans.disp - _origin(die)), "INOUT")
               for n, (layer, rect, _) in pins.items() if n in SUPPLIES]
    for name, status in supply_status(planned, db.DBox(0, 0, die.width(), die.height()),
                                      spec["rtl"].get("settings") or {}).items():
        rows.append((name, status, pins[name][1].moved(inst.dtrans.disp) if name in pins else None))
    return rows


def check_tracks(pins, die, tracks):
    for pin in pins:
        status = _pin_status(pin.box, pin.layer, die, tracks)
        if status != "Ready":
            raise ValueError(f"Re-place {pin.name}: {status}")


def candidate_outline(die, pins, scale, grid):
    """Resize at the lower left, carrying right and top pins with their edges."""
    width = round(round(die.width() * scale / grid) * grid, 9)
    height = round(round(die.height() * scale / grid) * grid, 9)
    target = db.DBox(0, 0, width, height)
    adjusted = []
    for pin in pins:
        dx = width - die.width() if pin.layer == "met3" and abs(pin.box.right - die.right) < 1e-6 else 0
        dy = height - die.height() if pin.layer == "met2" and abs(pin.box.top - die.top) < 1e-6 else 0
        adjusted.append(digital.Pin(pin.name, pin.layer, pin.box.moved(db.DVector(dx, dy)), pin.direction))
    return target, adjusted


def _pin_edge_local(pin, die):
    """left / right (met3) or bottom / top (met2) of a pin in the die's frame, or None."""
    eps = 1e-6
    if pin.layer == "met3":
        return "left" if abs(pin.box.left - die.left) < eps else "right" if abs(pin.box.right - die.right) < eps \
            else None
    return "bottom" if abs(pin.box.bottom - die.bottom) < eps else "top" if abs(pin.box.top - die.top) < eps \
        else None


def shrink_outline(die, pins, scale, grid, tracks, packing="proportional"):
    """A smaller outline (``scale`` of each side, at the lower left) with the pins moved inwards along their
    edges, on the track grid, in their order and one track apart at least: ``proportional`` scales each pin's
    position along its edge, ``packed`` puts an edge's pins at the minimum track pitch around their scaled
    centre (closer together than placed). Pins on the right and top edges go with their edge."""
    width = round(round(die.width() * scale / grid) * grid, 9)
    height = round(round(die.height() * scale / grid) * grid, 9)
    target = db.DBox(0, 0, width, height)
    groups = {}
    for pin in pins:
        groups.setdefault(_pin_edge_local(pin, die), []).append(pin)
    if None in groups:
        raise ValueError("Re-place %s: not on an edge" % groups[None][0].name)
    adjusted = []
    for edge, members in groups.items():
        vertical = edge in ("left", "right")              # met3 pins: positions along y
        layer = members[0].layer
        offset, pitch = tracks[layer, "Y" if vertical else "X"]
        length = height if vertical else width

        def at(pin):
            c = pin.box.center()
            return c.y if vertical else c.x

        def half(pin):
            return (pin.box.height() if vertical else pin.box.width()) / 2
        members = sorted(members, key=at)
        if packing == "packed":
            centre = sum(at(p) for p in members) / len(members) * scale
            want = [centre + (k - (len(members) - 1) / 2) * pitch for k in range(len(members))]
        else:
            want = [at(p) * scale for p in members]
        index = [round((w - offset) / pitch) for w in want]
        lowest = [math.ceil((half(p) - offset) / pitch - 1e-9) for p in members]
        highest = [math.floor((length - half(p) - offset) / pitch + 1e-9) for p in members]
        for k in range(len(index)):                       # in order, one track apart, inside the edge
            index[k] = max(index[k], lowest[k], index[k - 1] + 1 if k else lowest[k])
        for k in reversed(range(len(index))):
            index[k] = min(index[k], highest[k], index[k + 1] - 1 if k + 1 < len(index) else highest[k])
        if any(i < lo for i, lo in zip(index, lowest)):
            raise ValueError("the %s edge is too short for its %d pins" % (edge, len(members)))
        for pin, i in zip(members, index):
            move = offset + i * pitch - at(pin)
            shift = db.DVector(0, move) if vertical else db.DVector(move, 0)
            if edge == "right":
                shift += db.DVector(width - die.width(), 0)
            elif edge == "top":
                shift += db.DVector(0, height - die.height())
            adjusted.append(digital.Pin(pin.name, pin.layer, pin.box.moved(shift), pin.direction))
    return target, sorted(adjusted, key=lambda p: p.name)


def prepare_shrink(layout, top, sidecar, table, path, scales, parent, settings, packing="proportional"):
    """Scratch configs for smaller rooms with the pins moved inwards (``shrink_outline``), smallest first.
    No layout changes are made."""
    if not 1 <= len(scales) <= 5 or any(not 0 < scale < 1 for scale in scales):
        raise ValueError("Enter one to five distinct percentages above 0 and below 100")
    _, spec, signature, die, pins = _snapshot(layout, top, sidecar, path)
    tracks = io_tracks(settings.get("library", SCL))
    signals, supplies = _split_supplies(pins)
    check_tracks(signals, die, tracks)
    seen, candidates, rejected = set(), [], []
    for scale in sorted(set(scales)):
        try:
            outline, adjusted = shrink_outline(die, signals, scale, table.grid, tracks, packing)
            if str(outline) in seen:
                continue
            seen.add(str(outline))
            check_tracks(adjusted, outline, tracks)
            adjusted = sorted(_resupply(die, outline, adjusted + supplies, settings, table), key=lambda p: p.name)
            work, config = write_hardening(parent, spec, table, outline, adjusted, settings)
        except ValueError as error:
            rejected.append(f"{scale:.0%}: {error}")
            continue
        candidates.append((work, config, outline, adjusted))
    return signature, candidates, rejected


def accept_candidate(layout, top, sidecar, table, path, work, die, pins, layout_path=None):
    """A verified size-search or shrink candidate made the room's block: the room resized to ``die`` (at its lower
    left), the pin plan moved to ``pins`` and the candidate's GDS imported after the same checks as a hardening
    run (``accept_run``). Returns its metrics."""
    box, inst, _ = room_instance(layout, top, sidecar, path)
    plan = planned_pins(layout, inst)
    moving = [(p.layer, plan[p.name][1].moved(inst.dtrans.disp)) for p in pins
              if p.name in plan and str(plan[p.name][1].moved(inst.dtrans.disp)) != str(p.box.moved(_origin(box)))]
    relabel = _lift_labels(layout, top, table, set(sidecar.get("ports", ())), moving)
    resize(layout, top, sidecar, path, die.moved(_origin(box)), table.grid)
    apply_candidate_pins(layout, top, sidecar, table, path, pins)
    _, _, current, now_die, now_pins = _snapshot(layout, top, sidecar, path)
    if (str(now_die) != str(db.DBox(0, 0, die.width(), die.height())) or
            sorted((p.name, p.layer, str(p.box)) for p in now_pins) != sorted((p.name, p.layer, str(p.box))
                                                                              for p in pins)):
        raise ValueError("the room or its pins differ from the verified candidate")
    metrics = accept_run(layout, top, sidecar, table, path, work, current, layout_path)
    if relabel:                     # the moved pins' ports labelled again on their nets' metal (Label ports)
        from klayout_tools.schematic import extensions
        try:
            extensions.get("label_named_ports")(layout, top, sidecar, table, relabel)
        except (ImportError, LookupError):
            pass
    return metrics


def apply_candidate_pins(layout, top, sidecar, table, path, pins):
    box, inst, _ = room_instance(layout, top, sidecar, path)
    plan = planned_pins(layout, inst)
    offset = _origin(box) - inst.dtrans.disp
    _carry_labels(layout, top, table, [(pin.layer, plan[pin.name][1].moved(inst.dtrans.disp),
                                        pin.box.moved(_origin(box))) for pin in pins if pin.name in plan])
    for pin in pins:
        plan[pin.name][2].dbox = pin.box.moved(offset)
    if not inst.cell.child_instances():
        _draw_placeholder(layout, inst, table)


def prepare_candidates(layout, top, sidecar, table, path, scales, parent, settings):
    """Make bounded scratch configs. No layout changes are made by the search."""
    if not 1 <= len(scales) <= 5 or any(not 0 < scale <= 1 for scale in scales):
        raise ValueError("Enter one to five distinct percentages above 0 and up to 100")
    _, spec, signature, die, pins = _snapshot(layout, top, sidecar, path)
    tracks = io_tracks(settings.get("library", SCL))
    signals, supplies = _split_supplies(pins)
    check_tracks(signals, die, tracks)
    seen, candidates, rejected = set(), [], []
    for scale in sorted(set(scales)):
        outline, adjusted = candidate_outline(die, signals, scale, table.grid)
        if str(outline) in seen:
            continue
        seen.add(str(outline))
        try:
            check_tracks(adjusted, outline, tracks)
            adjusted = _resupply(die, outline, adjusted + supplies, settings, table)
            work, config = write_hardening(parent, spec, table, outline, adjusted, settings)
        except ValueError as error:
            rejected.append(f"{scale:.1%}: {error}")
            continue
        candidates.append((work, config, outline, adjusted))
    return signature, candidates, rejected


def estimate_key(box, spec, settings):
    source = Path(spec["rtl"]["source"])
    return (str(source), spec["model"], _hdl_digest(source),
            box.width(), box.height(), json.dumps(settings, sort_keys=True))


def timing_sdc(spec, settings):
    directions = spec["rtl"]["directions"]
    pins = {n: digital.Pin(n, "", db.DBox(), d) for n, d in directions.items()}
    return digital._constraints(pins, settings["clock"], digital._number(settings["period"]),
                                settings["input_delay"], settings["output_delay"], settings.get("load"),
                                settings.get("slew"), settings.get("port_timing", ""))


def prepare_estimate(box, spec, parent, settings, target=None, *, pdk="sky130A"):
    """Prepare a template-free Classic floorplan, before pins are available."""
    if target is not None and not 0 < target <= 100:
        raise ValueError("Target utilization must be greater than 0 and at most 100%")
    clock, period = settings["clock"], settings["period"]
    sdc = timing_sdc(spec, settings)
    vdd, gnd = ("VDD", "VSS") if pdk == "gf180mcuD" else SUPPLIES
    config = {
        "DESIGN_NAME": spec["model"], "VERILOG_FILES": [spec["rtl"]["source"]],
        "CLOCK_PORT": clock, "CLOCK_PERIOD": float(period), "PNR_SDC_FILE": "dir::constraints.sdc",
        "SIGNOFF_SDC_FILE": "dir::constraints.sdc", "VDD_NETS": [vdd], "GND_NETS": [gnd],
        "PDN_MULTILAYER": False,
    }
    extra = settings.get("extra", {})
    validate_extra(extra)
    fixed = config.keys() - {"PDN_MULTILAYER"} | {
        "FP_SIZING", "DIE_AREA", "FP_DEF_TEMPLATE", "FP_TEMPLATE_MATCH_MODE", "FP_TEMPLATE_COPY_POWER_PINS",
    }
    if fixed & extra.keys():
        raise ValueError("Advanced settings override a fixed design, timing or outline setting")
    config.update(extra)
    if target is None:
        config.update(FP_SIZING="absolute", DIE_AREA=[0, 0, box.width(), box.height()])
    else:
        config.pop("CORE_AREA", None)
        config.update(FP_SIZING="relative", FP_CORE_UTIL=target, FP_ASPECT_RATIO=box.height() / box.width())
    work = _work_dir(parent)
    config.update(digital.sdc_files(work, sdc, clock, settings.get("pnr_sdc"), settings.get("signoff_sdc")))
    path = work / "config.json"
    path.write_text(json.dumps(config, indent=2, allow_nan=False) + "\n")
    return work, path


def read_estimate(work):
    run = work / "runs/harden"
    synth = next(run.glob("*-yosys-synthesis/state_out.json"))
    floor = next(run.glob("*-openroad-floorplan/state_out.json"))
    metrics = json.loads(floor.read_text())["metrics"]
    area = json.loads(synth.read_text())["metrics"]["design__instance__area"]
    config = json.loads((run / "resolved.json").read_text())
    return dict(area=area, core_area=metrics["design__core__area"],
                die=db.DBox(*map(float, metrics["design__die__bbox"].split())),
                core=db.DBox(*map(float, metrics["design__core__bbox"].split())), config=config)


def read_generated_pdn(work):
    exe = shutil.which("openroad-librelane") or shutil.which("openroad")
    if exe is None:
        raise ValueError("OpenROAD is required to preview generated PDN geometry")
    odb = next((work / "runs/harden").glob("*-openroad-generatepdn/*.odb"))
    command = [exe, "-no_init", "-no_splash", "-exit", "-db", str(odb),
               str(Path(__file__).with_name("rtl_pdn.tcl"))]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired as error:
        raise ValueError("OpenROAD timed out reading the generated PDN") from error
    if result.returncode:
        raise ValueError(f"Could not read generated PDN: {result.stderr.strip()}")
    lines = result.stdout.splitlines()
    dbu = next(float(line.split()[1]) for line in lines if line.startswith("RTL_DBU "))
    return [(fields[1], db.DBox(*(int(v) / dbu for v in fields[2:])))
            for line in lines if line.startswith("RTL_PDN ") for fields in [line.split()]]


def pdn_preview(core, config):
    """Nominal strap pairs in core coordinates. OpenROAD resolves the actual geometries."""
    out = []
    for axis in ("V", "H") if config.get("PDN_MULTILAYER") else ("V",):
        vertical = axis == "V"
        lower, upper = (core.left, core.right) if vertical else (core.bottom, core.top)
        width, pitch, offset, spacing = (float(config[f"PDN_{axis}{size}"])
                                         for size in ("WIDTH", "PITCH", "OFFSET", "SPACING"))
        if width <= 0 or pitch <= 0 or spacing < 0:
            raise ValueError("Invalid PDN width, pitch or spacing")
        first = lower + offset - width / 2
        count = min(1000, max(0, 1 + math.floor((upper - first - 2 * width - spacing) / pitch)))
        layer = config["PDN_VERTICAL_LAYER" if vertical else "PDN_HORIZONTAL_LAYER"]
        for i in range(count):
            for x in (first + i * pitch, first + i * pitch + width + spacing):
                rect = (db.DBox(x, core.bottom, x + width, core.top) if vertical else
                        db.DBox(core.left, x, core.right, x + width))
                out.append((layer, rect))
    if config.get("PDN_CORE_RING"):
        for side, offset, width, gap in (
            ("V", float(config["PDN_CORE_RING_VOFFSET"]), float(config["PDN_CORE_RING_VWIDTH"]),
             float(config["PDN_CORE_RING_VSPACING"])),
            ("H", float(config["PDN_CORE_RING_HOFFSET"]), float(config["PDN_CORE_RING_HWIDTH"]),
             float(config["PDN_CORE_RING_HSPACING"])),
        ):
            # Nominal ring centerlines with the corners extended to the adjacent stripes.
            orientation = "VERTICAL" if side == "V" else "HORIZONTAL"
            layer = config.get(f"PDN_CORE_{orientation}_LAYER") or config[f"PDN_{orientation}_LAYER"]
            for n in (offset, offset + width + gap):
                if side == "V":
                    out.extend((layer, db.DBox(x, core.bottom - n, x + width, core.top + n))
                               for x in (core.left - n - width, core.right + n))
                else:
                    out.extend((layer, db.DBox(core.left - n, y, core.right + n, y + width))
                               for y in (core.bottom - n - width, core.top + n))
    return out


def usable_core_area(core, config):
    """Rectangular core minus the union of hard placement obstructions."""
    scale = 1 / digital.UNITS
    usable = db.Region(core.to_itype(scale))
    for bounds in config.get("FP_OBSTRUCTIONS") or ():
        usable -= db.Region(db.DBox(*map(float, bounds)).to_itype(scale))
    return usable.area() * scale * scale


def preview_core(box, config):
    """Snap a resized preview core to the selected library's complete sites."""
    site = config["PLACE_SITE"]
    size = None
    for path in dict.fromkeys(config["TECH_LEFS"].values()):
        text = Path(path).read_text()
        entry = re.search(rf"(?ms)^\s*SITE\s+{re.escape(site)}\s*$(.*?)^\s*END\s+{re.escape(site)}\b", text)
        if entry:
            size = re.search(r"\bSIZE\s+([\d.]+)\s+BY\s+([\d.]+)", entry[1])
            if size:
                break
    if not size:
        raise ValueError(f"Cannot find dimensions for site {site}")
    width, height = map(float, size.groups())
    explicit = config.get("CORE_AREA")
    if explicit:
        left, bottom, right, top = map(float, explicit)
    else:
        left, bottom = config["LEFT_MARGIN_MULT"] * width, config["BOTTOM_MARGIN_MULT"] * height
        right = box.width() - config["RIGHT_MARGIN_MULT"] * width
        top = box.height() - config["TOP_MARGIN_MULT"] * height
    left, bottom = math.ceil(left / width - 1e-9) * width, math.ceil(bottom / height - 1e-9) * height
    right = math.floor(min(right, box.width()) / width + 1e-9) * width
    top = math.floor(min(top, box.height()) / height + 1e-9) * height
    if left >= right or bottom >= top:
        raise ValueError("Resized outline has no complete placement sites inside its margins")
    return db.DBox(left, bottom, right, top)


def launch(config, library=SCL, stop=None, *, pdk="sky130A"):
    exe = shutil.which("librelane")
    if exe is None:
        raise ValueError("LibreLane is required to harden RTL")
    log = config.parent / "run.log"
    command = [exe, "--manual-pdk", "--pdk-root", str(pdk_root()), "--pdk", pdk,
               "--scl", library, "--condensed", "--run-tag", "harden"]
    if stop:
        command.extend(("--to", stop))
    command.append(str(config))
    with log.open("w") as stream:
        task = subprocess.Popen(command, cwd=config.parent, stdout=stream, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    return task


def cancel(task, force=False):
    if force or task.poll() is None:
        try:
            os.killpg(task.pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            pass


def _validated_gds(gds, module, table, die, pins):
    imported = db.Layout()
    imported.read(str(gds))
    root = imported.cell(module)
    if root is None or not root.is_top():
        raise ValueError(f"hardened GDS has no top cell {module}")
    li = imported.find_layer(*BOUNDARY)
    boundary = [] if li is None else list(root.shapes(li).each())
    outline = die.to_itype(imported.dbu)
    if len(boundary) != 1 or not digital._rectangle(boundary[0]) or boundary[0].bbox() != outline:
        raise ValueError("hardened GDS boundary differs from the RTL room")
    if not root.bbox().inside(outline):
        raise ValueError("hardened GDS contains geometry outside the RTL room")
    labels = {}
    for metal, ld in table.label.items():
        li = imported.find_layer(*ld)
        if li is not None:
            for shape in root.shapes(li).each():
                if shape.is_text():
                    labels.setdefault(shape.text.string, []).append((metal, shape.text.trans.disp))
    # Read the exact pin markers, independent of the larger connected wires.
    for pin in pins:
        ld = imported.find_layer(*table.layer(pin.layer))
        markers = imported.find_layer(*table.pin[pin.layer])
        bounds = pin.box.to_itype(imported.dbu)
        found = labels.get(pin.name, [])
        if (len(found) != 1 or found[0][0] != pin.layer or not bounds.contains(found[0][1]) or
                markers is None or ld is None or not any(
                digital._rectangle(s) and s.bbox() == bounds
                for s in root.shapes(markers).each_touching(bounds)) or not (
                    db.Region(bounds) - db.Region(root.shapes(ld))).is_empty()):
            raise ValueError(f"hardened GDS pin {pin.name} differs from the planned rectangle")
    for supply in SUPPLIES:
        if not labels.get(supply):
            raise ValueError(f"hardened GDS is missing the {supply} label")
    return imported, root


def verified_output(work, module, table, die, pins):
    final = work / "runs" / "harden" / "final"
    gds = final / "gds" / f"{module}.gds"
    metrics = json.loads((final / "metrics.json").read_text())
    for key in ("route__drc_errors", "magic__drc_error__count", "klayout__drc_error__count",
                "design__lvs_error__count", "design__power_grid_violation__count"):
        if metrics.get(key) != 0:
            raise ValueError(f"LibreLane did not verify {key} as zero. See {work / 'run.log'}")
    imported, root = _validated_gds(gds, module, table, die, pins)
    return imported, root, metrics


class BlockLibrary(db.Library):
    """A hardened RTL block file as a KLayout library: the layout places its top cell as a library cell, so the
    block file stays the source and the saved GDS keeps a copy of its shapes (readable without the library)."""

    def __init__(self, name, gds):
        super().__init__()
        self.description = "RTL block " + str(gds)
        self.layout().read(str(gds))
        self.register(name)


def block_file(layout_path, module):
    """Where a layout keeps a hardened block: ``<layout folder>/<layout stem>.blocks/<module>.gds``."""
    layout_path = Path(layout_path)
    return layout_path.parent / (layout_path.stem + ".blocks") / f"{module}.gds"


def block_library(gds):
    """The library name of a block file (its module and content), registered on first use. A block file that
    changes gets a new name, so a layout never binds silently to other geometry than it was saved with."""
    data = Path(gds).read_bytes()
    module = Path(gds).stem
    name = f"kt_rtl_{module}_{hashlib.sha256(data).hexdigest()[:12]}"
    if db.Library.library_by_name(name) is None:
        _libraries[name] = BlockLibrary(name, gds)
    return name


_libraries = {}                      # name -> BlockLibrary, kept alive for the session


def resolve(layout_path, stored):
    """An absolute path from a path the link stores relative to the layout's folder (or an older absolute one)."""
    if not stored:
        return None
    stored = Path(stored)
    if stored.is_absolute() or layout_path is None:
        return stored
    return (Path(layout_path).parent / stored).resolve()


def _relative(layout_path, target):
    return os.path.relpath(target, Path(layout_path).parent) if layout_path else str(target)


def register_blocks(cells, layout_path, layout=None):
    """Register the block library of every RTL instance of the link ``cells`` ({cell: sidecar}) whose block
    file is there, and re-bind ``layout``'s cells to them (``Layout.refresh``). Returns the library names."""
    names = []
    for data in cells.values():
        for spec in data.get("instances", {}).values():
            block = resolve(layout_path, (spec.get("rtl") or {}).get("block"))
            if block is not None and block.is_file():
                names.append(block_library(block))
    if names and layout is not None:
        layout.refresh()
    return names


def externalize(layout, top, sidecar, path, layout_path):
    """A hardened block copied into the layout (older layouts) moved to its own file and placed back as a library
    cell, the link's run path made relative. Returns the block file, or None when there was nothing to move."""
    _, inst, spec = room_instance(layout, top, sidecar, path)
    children = list(inst.cell.each_inst())
    if len(children) != 1 or children[0].cell.is_proxy():
        if spec["rtl"].get("run"):
            spec["rtl"]["run"] = _relative(layout_path, resolve(layout_path, spec["rtl"]["run"]))
        return None
    block = children[0]
    target = block_file(layout_path, spec["model"])
    target.parent.mkdir(parents=True, exist_ok=True)
    options = db.SaveLayoutOptions()
    options.select_cell(block.cell_index)
    layout.write(str(target), options)
    library = block_library(target)
    former = block.cell_index
    trans = block.cplx_trans
    block.delete()
    layout.prune_cell(former, -1)
    placed = layout.create_cell(spec["model"], library)
    if placed.name != spec["model"] and not layout.has_cell(spec["model"]):
        placed.name = spec["model"]
    inst.cell.insert(db.CellInstArray(placed.cell_index(), trans))
    spec["rtl"]["block"] = _relative(layout_path, target)
    if spec["rtl"].get("run"):
        spec["rtl"]["run"] = _relative(layout_path, resolve(layout_path, spec["rtl"]["run"]))
    return target


def accept_run(layout, top, sidecar, table, path, work, signature, layout_path=None):
    """A verified run made the room's block. With a saved layout (``layout_path``) the block is kept as its
    own file, ``block_file``, placed as a library cell (``block_library``), and the link stores it and the run
    relative to the layout; without one it is copied into the layout as before."""
    inst, spec, current, die, pins = _snapshot(layout, top, sidecar, path)
    box = rooms.read(layout, top)[path]["box"]
    digital._coords(box, round(table.grid * digital.UNITS), "room")
    if signature != current:
        raise ValueError("RTL or pin plan changed during hardening. Run again with the current inputs.")
    imported, root, metrics = verified_output(work, spec["model"], table, die, pins)
    request = work / "request.json"
    settings = json.loads(request.read_text()) if request.is_file() else {}
    library = None
    if layout_path:                  # the block file first: a failed write leaves the layout as it was
        target = block_file(layout_path, spec["model"])
        target.parent.mkdir(parents=True, exist_ok=True)
        options = db.SaveLayoutOptions()
        options.select_cell(root.cell_index())
        imported.write(str(target), options)
        library = block_library(target)
    for child in list(inst.cell.each_inst()):     # the previous block out: its names come free
        former = child.cell_index
        child.delete()
        if not layout.cell(former).caller_cells():
            layout.prune_cell(former, -1)
    if library:
        hardened = layout.create_cell(spec["model"], library)
        spec["rtl"]["block"] = _relative(layout_path, target)
    else:
        hardened = layout.create_cell(spec["model"])
        try:
            hardened.copy_tree(root)
        except Exception:
            layout.prune_cell(hardened.cell_index(), -1)
            raise
        spec["rtl"].pop("block", None)
    inst.cell.insert(db.CellInstArray(hardened.cell_index(), db.Trans()))
    # LVS finds the black box by the module's name
    if hardened.name != spec["model"] and not layout.has_cell(spec["model"]):
        hardened.name = spec["model"]
    _clear_placeholder(layout, inst, table)
    # Preserve the planned absolute pin positions when the accepted origin changes.
    for _, rect, shape in planned_pins(layout, inst).values():
        shape.dbox = rect.moved(inst.dtrans.disp - _origin(box))
    inst.dtrans = db.DTrans(box.left, box.bottom)
    update_instance_spec(spec, inst)
    spec["rtl"]["run"] = _relative(layout_path, work)
    spec["rtl"]["settings"] = settings
    return metrics


def shared_supplies(want):
    """{RTL instance: [devices]} for RTL blocks whose positive supply net also feeds non-RTL devices: the digital
    supply should be a net of its own, apart from the analog supply (RTL-1). A shared ground is normal."""
    rtl_names = {name for name, spec in want.items() if "rtl" in spec}
    nets = {}
    for name, spec in want.items():
        if name in rtl_names:
            continue
        for net in spec.get("terminals", {}).values():
            nets.setdefault(net, []).append(name)
    out = {}
    for name in sorted(rtl_names):
        net = want[name]["terminals"].get(SUPPLIES[0])
        if net in nets:
            out[name] = sorted(nets[net])
    return out


# schematic-driven layout places, updates and connects RTL instances through this module (schematic.extensions)
extensions.register("rtl", sys.modules[__name__])


# LibreLane's own errors, as one plain sentence and what to do about it: (pattern on the error text, headline
# (may use the pattern's groups), advice). The first match wins.
_BIGGER = "Make the RTL room bigger (Resize RTL room), or let Suggest RTL size / Find verified RTL size pick one."
FAILURES = [
    (r"GPL-0301\].*?Utilization ([\d.]+) ?% exceeds 100%",
     "The logic does not fit: it needs {0}% of the room's core area.", _BIGGER),
    (r"GPL-0302\]|target density",
     "Placement cannot spread the cells at the target density: the room is too full.", _BIGGER),
    (r"DPL-\d+\]",
     "The cells could not be placed legally: the room is too full.", _BIGGER),
    (r"IFP-0002\] (\S+) \(([\d.]+)um, ([\d.]+)um\) does not fit",
     "The room is too small: a {1} × {2} µm cell does not fit in its core.", _BIGGER),
    (r"IFP-\d+\]",
     "The floorplan could not be made for this room size.", _BIGGER),
    (r"PDN-0185\] Insufficient width \(([\d.]+) um\) to add\s+straps on layer (\S+)",
     "The room is too small for the power straps on {1} ({0} µm available).", _BIGGER),
    (r"PDN-\d+\]",
     "The power grid could not be built in this room.", _BIGGER),
    (r"PPL-\d+\].*?(?:exceeds|not enough|available positions)",
     "There are more pins than the room's edges have tracks for.",
     "Make the room bigger, or place pins on more edges (Place RTL pins)."),
    (r"GRT-\d+\].*?[Cc]ongestion|congestion",
     "Routing is too congested.", "Make the room bigger, or lower the utilization target in RTL block settings."),
    (r"[Ss]etup violations|SetupViolations",
     "Timing is not met: setup violations.",
     "Use a longer clock period or looser I/O delays in RTL block settings, or simplify the logic."),
    (r"[Hh]old violations|HoldViolations",
     "Timing is not met: hold violations.", "Check the I/O delays in RTL block settings."),
    (r"Magic DRC|DRC error|TrDRC|KLayoutDRC",
     "The hardened block has DRC errors.", "Open the run's log; a bigger room or a lower utilization usually helps."),
    (r"LVS",
     "The hardened block does not match its netlist (LVS).", "Open the run's log."),
    (r"(?:Parser|syntax) error.*?line (\d+)|ERROR: .*?line (\d+)",
     "The Verilog has an error.", "Fix the RTL file and harden again."),
    (r"[Mm]odule .*? is not part of the design|referenced in module",
     "The Verilog uses a module that is not in its files.", "Add the missing file to the RTL symbol."),
    (r"no files matched glob pattern \"([^\"]+)\"",
     "A file LibreLane needs is missing: {0}.",
     "Check the standard-cell library in RTL block settings and the PDK installation."),
]


def explain_failure(log_text):
    """A failed LibreLane run in plain words: {"headline", "advice", "step", "detail"} from its log (the step
    that failed and its error, from LibreLane's closing message, else the last error line)."""
    lines = []                      # the condensed log: a source location at the right, wrapped lines indented
    for line in log_text.splitlines():
        line = re.sub(r"\s+[\w.]+\.py:\d+\s*$", "", line.rstrip())
        if lines and re.match(r"\s{8,}\S", line):
            lines[-1] += " " + line.strip()
        else:
            lines.append(line)
    flat = re.sub(r"[ \t]+", " ", "\n".join(lines))
    step, detail = None, None
    m = list(re.finditer(r"encountered while running the flow: (\S+) failed with the following errors?: (.*?)"
                         r"(?:\n|\[\d\d:\d\d:\d\d\]|$)", flat))
    if m:
        step, detail = m[-1].group(1), m[-1].group(2).strip()
    else:
        errors = re.findall(r"\[E\] (.*)", flat) or re.findall(r"(?m)^(?:ERROR|Error)[: ].*$", flat)
        detail = errors[-1].strip() if errors else None
    out = {"headline": "LibreLane stopped%s." % (" in " + step if step else ""), "advice": "Open the run's log.",
           "step": step, "detail": detail}
    text = " ".join(x for x in (step, detail) if x) or flat[-2000:]
    for pattern, headline, advice in FAILURES:
        found = re.search(pattern, text, re.S)
        if found:
            groups = [g for g in found.groups() if g is not None] if found.groups() else []
            try:
                out["headline"] = headline.format(*groups)
            except IndexError:
                out["headline"] = headline
            out["advice"] = advice
            break
    return out


# LibreLane's own defaults for what the PDK's config.tcl leaves out (its resolved config, sky130A, hd)
_PDN_BUILTIN = {"LEFT_MARGIN_MULT": 12, "RIGHT_MARGIN_MULT": 12, "TOP_MARGIN_MULT": 4, "BOTTOM_MARGIN_MULT": 4,
                "PDN_MULTILAYER": False, "PDN_CORE_RING": False}


def pdn_defaults(library=SCL):
    """The PDN and floorplan values LibreLane starts from for ``library``: the PDK's config.tcl and the
    library's, over LibreLane's own; plus ``site`` (width, height) of the placement site."""
    out = dict(_PDN_BUILTIN)
    base = pdk_root() / "sky130A" / "libs.tech" / "librelane"
    for path in (base / "config.tcl", base / library / "config.tcl"):
        if path.is_file():
            for key, value in re.findall(r"(?m)^\s*set\s+::env\((\w+)\)\s+\"?([^\"\s]+)\"?", path.read_text()):
                try:
                    out[key] = float(value) if "." in value or value.isdigit() else value
                except ValueError:
                    out[key] = value
    site = out.get("PLACE_SITE", "unithd")
    lef = pdk_root() / "sky130A" / "libs.ref" / library / "techlef" / f"{library}__nom.tlef"
    size = None
    if lef.is_file():
        entry = re.search(rf"(?ms)^\s*SITE\s+{re.escape(site)}\s*$(.*?)^\s*END\s+{re.escape(site)}\b", lef.read_text())
        size = entry and re.search(r"\bSIZE\s+([\d.]+)\s+BY\s+([\d.]+)", entry[1])
    out["site"] = tuple(map(float, size.groups())) if size else (0.46, 2.72)
    return out


def pdn_plan(width, height, extra, library=SCL):
    """What a room of ``width`` × ``height`` µm gets with the PDN settings ``extra`` (LibreLane keys over
    ``pdn_defaults``): {"die", "core", "straps": [(layer, DBox)], "warnings": [text]}."""
    config = pdn_defaults(library)
    config.update(extra or {})
    site_w, site_h = config["site"]
    die = db.DBox(0, 0, width, height)
    left = math.ceil(config["LEFT_MARGIN_MULT"] * site_w / site_w - 1e-9) * site_w
    bottom = math.ceil(config["BOTTOM_MARGIN_MULT"] * site_h / site_h - 1e-9) * site_h
    right = math.floor((width - config["RIGHT_MARGIN_MULT"] * site_w) / site_w + 1e-9) * site_w
    top = math.floor((height - config["TOP_MARGIN_MULT"] * site_h) / site_h + 1e-9) * site_h
    warnings = []
    if left >= right or bottom >= top:
        return {"die": die, "core": None, "straps": [],
                "warnings": ["The margins leave no core: make the room bigger or the margins smaller."]}
    core = db.DBox(left, bottom, right, top)
    try:
        straps = pdn_preview(core, config)
    except ValueError as error:
        return {"die": die, "core": core, "straps": [], "warnings": [str(error)]}
    vertical = [r for layer, r in straps if layer == config["PDN_VERTICAL_LAYER"] and r.height() >= core.height()]
    if not vertical:
        warnings.append("No vertical strap fits: the first strap (offset %g µm) lies beyond the core; lower the "
                        "offset or the pitch." % float(config["PDN_VOFFSET"]))
    if config.get("PDN_CORE_RING"):
        outside = [r for _, r in straps if not die.contains(r.p1) or not die.contains(r.p2)]
        if outside:
            warnings.append("The core ring extends past the room: lower its offset or width, or widen the margins.")
    return {"die": die, "core": core, "straps": straps, "warnings": warnings}


def openroad_gui(run):
    """(command, working folder) that opens a hardened run's final database in the OpenROAD GUI, to inspect the
    block (placement, routing, power grid, timing): ``openroad -gui`` on a script that reads the ODB."""
    exe = shutil.which("openroad")
    if exe is None:
        raise ValueError("OpenROAD is not installed (or not on PATH)")
    run = Path(run)
    odb = next(iter(sorted(run.glob("runs/*/final/odb/*.odb"))), None)
    if odb is None:
        raise ValueError(f"No final OpenROAD database in {run}: harden the block first")
    script = run / "open_in_openroad.tcl"
    script.write_text("read_db {%s}\n" % odb)
    return [exe, "-gui", str(script)], run
