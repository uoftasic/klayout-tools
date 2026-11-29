"""Export the fixed outline and pins of an RTL block for LibreLane."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

import klayout.db as db

from . import rooms


# DEF coordinates are integer nanometers. Check the manufacturing grid as well.
UNITS = 1000
_IDENT = r"[A-Za-z_][A-Za-z0-9_$]*"
_PORT = _IDENT + r"(?:\[-?\d+\])?"
_DIRECTIONS = {"INPUT", "OUTPUT", "INOUT"}
_USES = {"SIGNAL", "CLOCK", "POWER", "GROUND"}


@dataclass(frozen=True)
class Pin:
    """One port bit, with a rectangular metal shape in layout coordinates (µm)."""

    name: str
    layer: str
    box: db.DBox
    direction: str
    use: str = "SIGNAL"


def room_geometry(layout, top, table, path, directions):
    """Return a rectangular SDL room and its explicitly drawn pin rectangles.

    `directions` maps signal port names to DEF directions. An exact-name
    label on the PDK's label layer identifies its rectangle on the pin
    layer of the same metal. Geometry comes from the top cell.
    """
    room = rooms.read(layout, top).get(path)
    if room is None:
        raise ValueError(f"no room {path}")
    if not _rectangle(room["shape"]):
        raise ValueError(f"room {path} must be rectangular")
    box = room["box"]
    pins = {}
    for metal, pin_ld in table.pin.items():
        label_layer = layout.find_layer(*table.label[metal])
        if label_layer is None:
            continue
        pin_layer = layout.find_layer(*pin_ld)
        rectangles = [] if pin_layer is None else [
            shape.dbbox() for shape in top.shapes(pin_layer).each_overlapping(room["shape"].bbox())
            if _rectangle(shape)
        ]
        for shape in top.shapes(label_layer).each_touching(room["shape"].bbox()):
            if not shape.is_text() or shape.text.string not in directions:
                continue
            name = shape.text.string
            at = shape.dtext.position()
            matches = [rect for rect in rectangles if rect.contains(at)]
            if name in pins or len(matches) != 1:
                raise ValueError(f"pin {name} needs one unambiguous label and rectangle")
            layer = "li1" if table.name == "sky130A" and metal == "li" else metal
            pins[name] = Pin(name, layer, matches[0], directions[name])
    missing = directions.keys() - pins.keys()
    if missing:
        raise ValueError(f"room {path} has no labelled pin for {', '.join(sorted(missing))}")
    return box, [pins[name] for name in directions]


def _rectangle(shape):
    return shape.is_box() or (shape.is_polygon() and shape.polygon.is_box())


def initial_utilization(synthesis_state, floorplan_state):
    """Return the pre-placement area fraction from two LibreLane state_out.json files."""
    synth = json.loads(Path(synthesis_state).read_text(encoding="utf-8"))["metrics"]
    floorplan = json.loads(Path(floorplan_state).read_text(encoding="utf-8"))["metrics"]
    area = _number(synth["design__instance__area"])
    core = _number(floorplan["design__core__area"])
    if area < 0 or core <= 0:
        raise ValueError("invalid synthesis or core area")
    return area / core


def _number(value):
    try:
        value = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(f"expected a number, got {value!r}") from error
    if not value.is_finite():
        raise ValueError("expected a finite number")
    return value


def _coords(box, grid, name):
    if box.empty():
        raise ValueError(f"{name} must be a nonempty rectangle")
    coords = []
    for value in (box.left, box.bottom, box.right, box.top):
        scaled = value * UNITS
        nearest = round(scaled)
        if abs(scaled - nearest) > 1e-6 or nearest % grid:
            raise ValueError(f"{name} coordinate {value:g} µm is off the manufacturing grid")
        coords.append(nearest)
    if coords[0] == coords[2] or coords[1] == coords[3]:
        raise ValueError(f"{name} must be a nonempty rectangle")
    return coords


def _template(module, die, pins, grid, vdd, gnd):
    x0, y0, x1, y1 = die
    lines = [
        "VERSION 5.8 ;",
        'DIVIDERCHAR "/" ;',
        'BUSBITCHARS "[]" ;',
        f"DESIGN {module} ;",
        f"UNITS DISTANCE MICRONS {UNITS} ;",
        f"DIEAREA ( 0 0 ) ( {x1 - x0} {y1 - y0} ) ;",
        f"PINS {len(pins)} ;",
    ]
    by_name = {}
    by_layer = defaultdict(list)
    supply_uses = {vdd: "POWER", gnd: "GROUND"}
    for pin in pins:
        if not re.fullmatch(_PORT, pin.name) or pin.name in by_name:
            raise ValueError(f"invalid or duplicate pin name {pin.name!r}")
        if not re.fullmatch(_IDENT, pin.layer) or pin.direction not in _DIRECTIONS or pin.use not in _USES:
            raise ValueError(f"invalid layer, direction or use for pin {pin.name}")
        expected_use = supply_uses.get(pin.name)
        if expected_use != (pin.use if pin.use in {"POWER", "GROUND"} else None):
            raise ValueError(f"pin {pin.name} must agree with the configured supplies")
        a, b, c, d = _coords(pin.box, grid, f"pin {pin.name}")
        if not (x0 <= a < c <= x1 and y0 <= b < d <= y1):
            raise ValueError(f"pin {pin.name} is outside the box")
        if a != x0 and b != y0 and c != x1 and d != y1:
            raise ValueError(f"pin {pin.name} must touch the box edge")
        rect = db.Box(a - x0, b - y0, c - x0, d - y0)
        for other, bounds in by_layer[pin.layer]:
            if rect.touches(bounds):
                raise ValueError(f"pins {pin.name} and {other} touch on {pin.layer}")
        by_layer[pin.layer].append((pin.name, rect))
        by_name[pin.name] = pin
        lines.extend([
            f"- {pin.name} + NET {pin.name} + DIRECTION {pin.direction} + USE {pin.use}",
            "  + PORT",
            f"    + LAYER {pin.layer} ( 0 0 ) ( {c - a} {d - b} )",
            f"    + FIXED ( {a - x0} {b - y0} ) N ;",
        ])
    return "\n".join(lines + ["END PINS", "END DESIGN", ""]), by_name


def _constraints(pins, clock, period, input_delay, output_delay):
    if clock not in pins or pins[clock].direction != "INPUT" or pins[clock].use not in {"SIGNAL", "CLOCK"}:
        raise ValueError("clock must name a signal input pin")
    if period <= 0:
        raise ValueError("clock period must be positive")
    sdc = [f"create_clock -name block_clock -period {period:f} [get_ports {{{clock}}}]"]
    for direction, command, delay in [("INPUT", "input", input_delay), ("OUTPUT", "output", output_delay)]:
        delay = _number(delay)
        for pin in pins.values():
            if (pin.direction in {direction, "INOUT"} and pin.name != clock
                    and pin.use == "SIGNAL"):
                sdc.append(f"set_{command}_delay -clock [get_clocks block_clock] {delay:f} "
                           f"[get_ports {{{pin.name}}}]")
    return "\n".join(sdc) + "\n"


def write_inputs(directory, module, box, pins, verilog_files, *, grid, clock, period,
                 input_delay, output_delay, vdd, gnd, extra=None):
    """Write a DEF, SDC and LibreLane config for a rectangular, single-clock block.

    The layout box and pins use top-cell coordinates in µm. The exported die
    starts at (0, 0), so the hardened cell can be placed at the room's lower
    left. Timing values are in ns. Return the path to config.json.
    """
    if not all(re.fullmatch(_IDENT, name) for name in (module, vdd, gnd)) or vdd == gnd:
        raise ValueError("invalid module or supply names")
    grid = _number(grid) * UNITS
    if grid <= 0 or grid != int(grid):
        raise ValueError("manufacturing grid must be a positive multiple of 1 nm")
    grid = int(grid)
    die = _coords(box, grid, "box")
    template, by_name = _template(module, die, list(pins), grid, vdd, gnd)
    period = _number(period)
    sdc = _constraints(by_name, clock, period, input_delay, output_delay)
    sources = [Path(path).resolve(strict=True) for path in verilog_files]
    if not sources or any(not source.is_file() for source in sources):
        raise ValueError("provide one or more Verilog files")
    power_pins = {vdd, gnd} & by_name.keys()
    if power_pins and power_pins != {vdd, gnd}:
        raise ValueError("draw both supply pins or leave both to LibreLane")
    config = {
        "DESIGN_NAME": module,
        "VERILOG_FILES": [str(source) for source in sources],
        "CLOCK_PORT": clock,
        "CLOCK_PERIOD": float(period),
        "PNR_SDC_FILE": "dir::constraints.sdc",
        "SIGNOFF_SDC_FILE": "dir::constraints.sdc",
        "FP_SIZING": "absolute",
        "DIE_AREA": [0, 0, (die[2] - die[0]) / UNITS, (die[3] - die[1]) / UNITS],
        "FP_DEF_TEMPLATE": f"dir::{module}.def",
        "FP_TEMPLATE_MATCH_MODE": "strict",
        "FP_TEMPLATE_COPY_POWER_PINS": bool(power_pins),
        "VDD_NETS": [vdd],
        "GND_NETS": [gnd],
    }
    extra = dict(extra or {})
    conflicting = config.keys() & extra.keys()
    if conflicting:
        raise ValueError(f"extra settings cannot override {', '.join(sorted(conflicting))}")
    config["PDN_MULTILAYER"] = False
    config.update(extra)
    encoded = json.dumps(config, indent=2, allow_nan=False) + "\n"

    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{module}.def").write_text(template, encoding="utf-8")
    (directory / "constraints.sdc").write_text(sdc, encoding="utf-8")
    config_path = directory / "config.json"
    config_path.write_text(encoded, encoding="utf-8")
    return config_path
