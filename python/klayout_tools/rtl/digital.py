"""Export the fixed outline and pins of an RTL block for LibreLane."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

import klayout.db as db

from klayout_tools.schematic import rooms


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
        # Supply pins go into the template as USE SIGNAL: LibreLane's strict matching leaves POWER/GROUND pins
        # out of the template's pin set but keeps them in the design's when FP_TEMPLATE_COPY_POWER_PINS is on, so
        # it would fail (upstream finding 36). As signals they match, are placed from the template, and come out
        # of the run as the design's POWER/GROUND special pins (the supply-pin investigation for RTL-1).
        use = "SIGNAL" if pin.use in {"POWER", "GROUND"} else pin.use
        lines.extend([
            f"- {pin.name} + NET {pin.name} + DIRECTION {pin.direction} + USE {use}",
            "  + PORT",
            f"    + LAYER {pin.layer} ( 0 0 ) ( {c - a} {d - b} )",
            f"    + FIXED ( {a - x0} {b - y0} ) N ;",
        ])
    return "\n".join(lines + ["END PINS", "END DESIGN", ""]), by_name


# per-port timing keys (RTL-3): which directions each applies to, and whether it may be negative
PORT_TIMING = {
    "input_delay": ({"INPUT", "INOUT"}, True),
    "output_delay": ({"OUTPUT", "INOUT"}, True),
    "load": ({"OUTPUT", "INOUT"}, False),       # pF, set_load
    "slew": ({"INPUT", "INOUT"}, False),        # ns, set_input_transition
}


def delay_range(value, what="delay"):
    """(min, max) Decimals from a number, "min:max", [min, max] or {"min", "max"}; equal for a single value."""
    if isinstance(value, dict):
        value = [value.get("min"), value.get("max")]
    if isinstance(value, str) and ":" in value:
        value = value.split(":")
    if isinstance(value, (list, tuple)):
        if len(value) != 2:
            raise ValueError(f"{what}: give one value or min:max")
        low, high = _number(value[0]), _number(value[1])
        if low > high:
            raise ValueError(f"{what}: min {low} exceeds max {high}")
        return low, high
    v = _number(value)
    return v, v


def parse_port_timing(text):
    """[(pattern, {key: value})] from lines such as ``code[3:0] output_delay=1:3 load=0.02``; ``#`` starts a
    comment. A pattern is a port bit (``a[1]``), a bus (``a`` or ``a[3:0]``) or a scalar port."""
    out = []
    for number, line in enumerate((text or "").splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        pattern, *fields = line.split()
        values = {}
        for item in fields:
            key, sep, value = item.partition("=")
            if not sep or key not in PORT_TIMING or not value:
                raise ValueError(f"port timing line {number}: use key=value with keys {', '.join(PORT_TIMING)}")
            values[key] = value
        if not values:
            raise ValueError(f"port timing line {number}: no values for {pattern}")
        out.append((pattern, values))
    return out


def _match(pattern, names):
    m = re.fullmatch(r"(.+)\[(\d+):(\d+)\]", pattern)
    if m:
        base, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        wanted = {f"{base}[{i}]" for i in range(min(a, b), max(a, b) + 1)}
        found = [n for n in names if n in wanted]
        return found if len(found) == len(wanted) else []
    if pattern in names:
        return [pattern]
    return [n for n in names if n.startswith(pattern + "[")]


def _constraints(pins, clock, period, input_delay, output_delay, load=None, slew=None, port_timing=""):
    if clock not in pins or pins[clock].direction != "INPUT" or pins[clock].use not in {"SIGNAL", "CLOCK"}:
        raise ValueError("clock must name a signal input pin")
    if period <= 0:
        raise ValueError("clock period must be positive")
    data = [name for name, pin in pins.items() if pin.use == "SIGNAL"]
    defaults = {"input_delay": input_delay, "output_delay": output_delay, "load": load, "slew": slew}
    effective = {name: {} for name in data}
    for key, value in defaults.items():
        if value is None or value == "":
            continue
        directions = PORT_TIMING[key][0]
        for name in data:
            if pins[name].direction in directions and not (key.endswith("_delay") and name == clock):
                effective[name][key] = value
    for pattern, values in parse_port_timing(port_timing):
        names = _match(pattern, data)
        if not names:
            raise ValueError(f"port timing: no port matches {pattern}")
        for name in names:
            for key, value in values.items():
                if pins[name].direction not in PORT_TIMING[key][0]:
                    raise ValueError(f"port timing: {key} does not apply to {pins[name].direction.lower()} {name}")
                if key.endswith("_delay") and name == clock:
                    raise ValueError(f"port timing: the clock {name} takes no {key}")
                effective[name][key] = value
    sdc = [f"create_clock -name block_clock -period {period:f} [get_ports {{{clock}}}]"]
    for key, command in (("input_delay", "set_input_delay"), ("output_delay", "set_output_delay")):
        for name in data:
            if key in effective[name]:
                low, high = delay_range(effective[name][key], f"{key} of {name}")
                bounds = [("", high)] if low == high else [(" -min", low), (" -max", high)]
                for flag, value in bounds:
                    sdc.append(f"{command} -clock [get_clocks block_clock]{flag} {value:f} [get_ports {{{name}}}]")
    for key, command in (("load", "set_load"), ("slew", "set_input_transition")):
        for name in data:
            if key in effective[name]:
                value = _number(effective[name][key])
                if value < 0:
                    raise ValueError(f"{key} of {name} must not be negative")
                sdc.append(f"{command} {value:f} [get_ports {{{name}}}]")
    return "\n".join(sdc) + "\n"


def sdc_files(directory, generated, clock, pnr_sdc=None, signoff_sdc=None):
    """Write the generated SDC and any expert P&R or signoff SDC into ``directory``; return the config entries.
    An expert file replaces the generated one for its stage and must define the clock on ``clock``."""
    directory = Path(directory)
    (directory / "constraints.sdc").write_text(generated, encoding="utf-8")
    entries = {}
    for key, source, name in (("PNR_SDC_FILE", pnr_sdc, "pnr.sdc"), ("SIGNOFF_SDC_FILE", signoff_sdc, "signoff.sdc")):
        if not source:
            entries[key] = "dir::constraints.sdc"
            continue
        text = Path(source).read_text(encoding="utf-8")
        if not re.search(r"^\s*create_clock\b.*\b" + re.escape(clock) + r"\b", text, re.M):
            raise ValueError(f"{source}: an expert SDC must create the clock on {clock}")
        (directory / name).write_text(text, encoding="utf-8")       # a copy, so the run keeps what it used
        entries[key] = f"dir::{name}"
    return entries


def write_inputs(directory, module, box, pins, verilog_files, *, grid, clock, period,
                 input_delay, output_delay, vdd, gnd, extra=None, load=None, slew=None, port_timing="",
                 pnr_sdc=None, signoff_sdc=None):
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
    sdc = _constraints(by_name, clock, period, input_delay, output_delay, load, slew, port_timing)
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
        "PNR_SDC_FILE": "dir::constraints.sdc",          # or an expert file, set below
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
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    config.update(sdc_files(directory, sdc, clock, pnr_sdc, signoff_sdc))
    encoded = json.dumps(config, indent=2, allow_nan=False) + "\n"
    (directory / f"{module}.def").write_text(template, encoding="utf-8")
    config_path = directory / "config.json"
    config_path.write_text(encoded, encoding="utf-8")
    return config_path
