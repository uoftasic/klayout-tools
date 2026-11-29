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
import tempfile

import klayout.db as db

from . import digital, rooms

PIN_PLAN_LAYER = (255, 21)
PIN_PROPERTY = 2
PIN_EDGE_PROPERTY = 5
INSTANCE_PROPERTY = 3
SUPPLIES = ("VPWR", "VGND")
SCL = "sky130_fd_sc_hd"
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
    if len(order) != len(device.nodes):
        raise ValueError(f"rtl_ports has {len(order)} pins, the schematic connects {len(device.nodes)} nets")
    return {
        "model": device.model, "library": "", "cell": "", "kind": "digital", "params": {},
        "terminals": dict(zip(order, device.nodes)),
        "rtl": {"source": str(path), "directions": directions},
    }


def create_instance(layout, top, name, module):
    from .importer import GAP, PREFIX, PROP

    x0, y0, x1, y1 = _parking_box(top.dbbox(), GAP)
    cell = layout.create_cell(f"{module}$rtl")
    inst = top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(x0, y0)))
    inst.set_property(PROP, PREFIX + name)
    inst.set_property(INSTANCE_PROPERTY, "sdl:rtl")
    room = rooms._draw(layout, top, name, module, db.DBox(x0, y0, x1, y1))
    room["shape"].set_property(rooms.OUTLINE_PROPERTY, name)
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
    from .importer import instances_by_name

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
        if shape.property(PIN_EDGE_PROPERTY) is None:
            edge = _pin_edge(rect.moved(inst.dtrans.disp), layer, previous)
            if edge:
                shape.set_property(PIN_EDGE_PROPERTY, edge)
    room = rooms.read(layout, top)[path]
    rooms._set_box(layout, top, room, box)
    room["shape"].set_property(rooms.OUTLINE_PROPERTY, path)


def _origin(box):
    return db.DVector(box.left, box.bottom)


def planned_pins(layout, inst):
    li = layout.find_layer(*PIN_PLAN_LAYER)
    pins = {}
    if li is not None:
        for shape in inst.cell.shapes(li).each():
            value = shape.property(PIN_PROPERTY)
            if shape.is_box() and isinstance(value, str):
                layer, sep, name = value.partition(" ")
                if sep:
                    pins[name] = (layer, shape.dbox, shape)
    return pins


def pdk_root():
    return Path(os.environ.get("PDK_ROOT", "/foss/pdks")).resolve()


def libraries():
    """Installed library candidates with the views needed for a LibreLane probe."""
    pdk = pdk_root() / "sky130A"
    found = {}
    for directory in sorted((pdk / "libs.tech/librelane").glob("sky130*_sc_*")):
        name = directory.name
        ref = pdk / "libs.ref" / name
        missing = [str(p) for p in (directory / "config.tcl", directory / "tracks.info",
                                    ref / "techlef" / f"{name}__nom.tlef") if not p.is_file()]
        for view in ("lef/*.lef", "lib/*.lib*", "gds/*.gds"):
            if not any(ref.glob(view)):
                missing.append(view)
        found[name] = ", ".join(missing)
    return found


def io_tracks(library=SCL):
    installed = libraries()
    if library not in installed or installed[library]:
        raise ValueError(f"Standard-cell library {library} has incomplete PDK views")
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
    proposed = edge_pins(box, table, tracks if tracks is not None else io_tracks(), point, names, pitch_tracks)
    offset = _origin(box) - inst.dtrans.disp
    proposed = [(name, layer, rect.moved(offset)) for name, layer, rect in proposed]
    return _set_pins(layout, inst, table, box, proposed)


def _check_pin_clearance(table, previous, proposed):
    moving = {name for name, _, _ in proposed}
    others = [(name, layer, rect) for name, (layer, rect, _) in previous.items() if name not in moving]
    for i, (name, layer, rect) in enumerate(proposed):
        _, space = table.width_space(layer)
        for other_name, other_layer, other in others + proposed[:i]:
            if layer == other_layer and rect.enlarged(space - 1e-9, space - 1e-9).touches(other):
                raise ValueError(f"{name} is too close to {other_name} on {layer}")


def _set_pins(layout, inst, table, box, proposed):
    previous = planned_pins(layout, inst)
    _check_pin_clearance(table, previous, proposed)
    shapes = inst.cell.shapes(layout.layer(*PIN_PLAN_LAYER))
    for name, layer, rect in proposed:
        if name in previous:
            previous[name][2].delete()
        shape = shapes.insert(rect)
        shape.set_property(PIN_PROPERTY, f"{layer} {name}")
        edge = _pin_edge(rect.moved(inst.dtrans.disp), layer, box)
        if edge:
            shape.set_property(PIN_EDGE_PROPERTY, edge)
    if not inst.cell.child_instances():
        _draw_placeholder(layout, inst, table)
    return [name for name, _, _ in proposed]


def _matching_edges(rect, layer, box):
    edges = {"met3": ("left", "right"), "met2": ("bottom", "top")}
    return [edge for edge in edges.get(layer, ()) if abs(getattr(rect, edge) - getattr(box, edge)) < 1e-6]


def _pin_edge(rect, layer, box):
    edges = _matching_edges(rect, layer, box)
    return edges[0] if len(edges) == 1 else None


def edge_repairs(layout, top, sidecar, path, tracks):
    """Return placed pins grouped by their recorded side when that side needs repair."""
    box, inst, spec = room_instance(layout, top, sidecar, path)
    groups, affected = {}, set()
    for name, (layer, rect, shape) in planned_pins(layout, inst).items():
        if name not in spec["rtl"]["directions"]:
            continue
        edge = shape.property(PIN_EDGE_PROPERTY)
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

    first = min(along(rect) for _, _, rect in pins)
    shift = origin + offset + round((first - origin - offset) / pitch) * pitch - first
    proposed = []
    for name, metal, original in sorted(pins, key=lambda pin: along(pin[2])):
        if metal != layer:
            raise ValueError(f"{name} uses an incompatible layer for the {edge} edge")
        normal = getattr(box, edge) - getattr(original, edge)
        rect = original.moved(db.DVector(normal, shift) if vertical else db.DVector(shift, normal))
        problem = _pin_status(rect, layer, box, tracks)
        if problem != "Ready":
            raise ValueError(f"Cannot move the {edge} pins as a group: {name} is {problem.lower()}")
        digital._coords(rect, round(table.grid * digital.UNITS), name)
        proposed.append((name, layer, rect))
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
    removed = [shape for name, (_, _, shape) in planned_pins(layout, inst).items() if name not in directions]
    for shape in removed:
        shape.delete()
    if removed and not inst.cell.child_instances():
        _draw_placeholder(layout, inst, table)


def terminals(layout, inst, name, table, spec):
    from .terminals import labelled_terminals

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
    if set(plan) != set(directions):
        missing = ", ".join(sorted(set(directions) - set(plan))) or "none"
        extra = ", ".join(sorted(set(plan) - set(directions))) or "none"
        raise ValueError(f"pin plan differs from RTL. Missing: {missing}. Extra: {extra}.")
    source = Path(spec["rtl"]["source"])
    offset = inst.dtrans.disp - _origin(box)
    local_pins = [digital.Pin(name, plan[name][0], plan[name][1].moved(offset), directions[name])
                  for name in sorted(directions)]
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
        edge = shape.property(PIN_EDGE_PROPERTY)
        status = ("Off the edge" if edge and edge not in _matching_edges(absolute, layer, die) else
                  _pin_status(absolute, layer, die, tracks))
        rows.append((name, status, absolute))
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


def apply_candidate_pins(layout, top, sidecar, table, path, pins):
    box, inst, _ = room_instance(layout, top, sidecar, path)
    plan = planned_pins(layout, inst)
    offset = _origin(box) - inst.dtrans.disp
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
    check_tracks(pins, die, tracks)
    seen, candidates, rejected = set(), [], []
    for scale in sorted(set(scales)):
        outline, adjusted = candidate_outline(die, pins, scale, table.grid)
        if str(outline) in seen:
            continue
        seen.add(str(outline))
        try:
            check_tracks(adjusted, outline, tracks)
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
                                settings["input_delay"], settings["output_delay"])


def prepare_estimate(box, spec, parent, settings, target=None):
    """Prepare a template-free Classic floorplan, before pins are available."""
    if target is not None and not 0 < target <= 100:
        raise ValueError("Target utilization must be greater than 0 and at most 100%")
    clock, period = settings["clock"], settings["period"]
    sdc = timing_sdc(spec, settings)
    config = {
        "DESIGN_NAME": spec["model"], "VERILOG_FILES": [spec["rtl"]["source"]],
        "CLOCK_PORT": clock, "CLOCK_PERIOD": float(period), "PNR_SDC_FILE": "dir::constraints.sdc",
        "SIGNOFF_SDC_FILE": "dir::constraints.sdc", "VDD_NETS": [SUPPLIES[0]], "GND_NETS": [SUPPLIES[1]],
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
    (work / "constraints.sdc").write_text(sdc)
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


def launch(config, library=SCL, stop=None):
    exe = shutil.which("librelane")
    if exe is None:
        raise ValueError("LibreLane is required to harden RTL")
    log = config.parent / "run.log"
    command = [exe, "--manual-pdk", "--pdk-root", str(pdk_root()), "--pdk", "sky130A",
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


def accept_run(layout, top, sidecar, table, path, work, signature):
    inst, spec, current, die, pins = _snapshot(layout, top, sidecar, path)
    box = rooms.read(layout, top)[path]["box"]
    digital._coords(box, round(table.grid * digital.UNITS), "room")
    if signature != current:
        raise ValueError("RTL or pin plan changed during hardening. Run again with the current inputs.")
    imported, root, metrics = verified_output(work, spec["model"], table, die, pins)
    request = work / "request.json"
    settings = json.loads(request.read_text()) if request.is_file() else {}
    hardened = layout.create_cell(spec["model"])
    try:
        hardened.copy_tree(root)
    except Exception:
        layout.prune_cell(hardened.cell_index(), -1)
        raise
    old = list(inst.cell.each_inst())
    inst.cell.insert(db.CellInstArray(hardened.cell_index(), db.Trans()))
    for child in old:
        former = child.cell_index
        child.delete()
        if not layout.cell(former).caller_cells():
            layout.prune_cell(former, -1)
    _clear_placeholder(layout, inst, table)
    # Preserve the planned absolute pin positions when the accepted origin changes.
    for _, rect, shape in planned_pins(layout, inst).values():
        shape.dbox = rect.moved(inst.dtrans.disp - _origin(box))
    inst.dtrans = db.DTrans(box.left, box.bottom)
    update_instance_spec(spec, inst)
    spec["rtl"]["run"] = str(work)
    spec["rtl"]["settings"] = settings
    return metrics
