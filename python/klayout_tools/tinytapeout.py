"""Put a cell on a Tiny Tapeout analog tile (roadmap TPO-4), sky130A.

    python3 -m klayout_tools.tinytapeout my_cell.tt.yaml               # writes the project's files; exits 1 on trouble

    format: 1
    top_module: tt_um_me_my_cell
    tiles: 1x2
    layout: my_cell.gds
    cell: my_cell
    pins:                                  # the cell's ports, each on a pin of the tile
      VINP: ua[0]
      VOUT: ua[1]
      EN: ui_in[0]
      VDD: VDPWR
      VSS: VGND
    project: {title: "...", author: "...", description: "..."}

The tile is the official template's: its outline, its 51 pins and the power stripes on met4. The cell is placed on it
without the tools' overlays, each mapped port is wired to its pin by the maze router (met2 to met4, and
the port's own metal), and every output
the cell does not drive is tied to VGND. The wiring is checked for
opens and shorts before anything is written. The file's keys and what is written are described in
docs/guide/tinytapeout.md. The numbers below are those of tt-support-tools ``18d8371`` (tech/sky130A/def/analog/*.def,
magic_init_project.tcl); its precheck is the judge of the result and is not run here.
"""

import argparse
import os
import re
import subprocess
import sys

import klayout.db as db
from klayout_tools import pdk as pdk_rules
from klayout_tools.route import maze
from klayout_tools.schematic import check as connectivity
from klayout_tools.schematic.terminals import Terminal

PDK = "sky130A"
FORMAT = 1
METAL = "met4"                               # of the pins and the stripes; met5 is the chip's
HEIGHT, FIRST, STEP = 225.76, 161.0, 173.88     # um: a tile's height, the width of 1x2 and what each one more adds
WIDTHS = {"1x2": 0, "2x2": 1, "3x2": 2, "4x2": 3, "6x2": 5}
SHIFT_3V3 = 15.64                            # the _3v3 templates: this much narrower, their pins as far to the left
RIGHTMOST, PITCH = 146.74, 2.76              # the top edge's pins, from the right
TOP_PINS = (["ena", "clk", "rst_n"] + ["%s[%d]" % (bus, k) for bus in ("ui_in", "uio_in", "uo_out", "uio_out", "uio_oe")
                                       for k in range(8)])
ANALOG_X, ANALOG_PITCH, ANALOG = 152.26, 19.32, 8
MAX_ANALOG = 6                               # ua[6] and ua[7] are on the tile but cannot be used
OUTPUTS = ("uo_out", "uio_out", "uio_oe")
STRIPE_W, STRIPE_Y = 2.0, (5.0, 220.76)
STRIPES = {"VDPWR": 1.0, "VGND": 4.0, "VAPWR": 7.0}      # left edges
TIES = {"VGND": 219.0, "VDPWR": 217.6}       # y of the met3 bars that tie outputs low and high
SUPPLY_W = 2.0                               # um: wires to the stripes, unless ``supply_width`` says otherwise
LAYERS = ["li", "met1", "met2", "met3", "met4"]    # wires use met2 up, or from the port's own metal when it is lower
FRAME = 1.0                                  # um: metal round the tile while routing, so that no wire leaves it

_KEYS = {"format", "top_module", "tiles", "layout", "cell", "at", "pins", "tie_high", "supply_width", "project", "out"}
_PROJECT = {"title", "author", "description", "discord", "clock_hz", "language"}
_NEEDED = ("title", "author", "description")
_NAME = re.compile(r"tt_um_[A-Za-z0-9_]+")


class ExportError(ValueError):
    def __init__(self, path, problems):
        self.problems = list(problems)
        super().__init__("%s: %s" % (path, "; ".join(self.problems)))


class Tile:
    """The template of ``tiles`` ("1x2"), with the 3.3 V supply's pin positions when ``vapwr``."""

    def __init__(self, tiles, vapwr=False):
        self.name, self.vapwr = tiles, vapwr
        shift = SHIFT_3V3 if vapwr else 0.0
        self.width = round(FIRST + STEP * WIDTHS[tiles] - shift, 3)
        self.height = HEIGHT
        self.pins = {}                       # name -> DBox on met4
        for k in range(ANALOG):
            x = ANALOG_X - ANALOG_PITCH * k - shift
            self.pins["ua[%d]" % k] = self._box(x - 0.45, 0, x + 0.45, 1)
        for k, name in enumerate(TOP_PINS):
            x = RIGHTMOST - PITCH * k - shift
            if name in ("clk", "ena"):       # ena is the rightmost, then clk, then rst_n
                x = RIGHTMOST - PITCH * (0 if name == "ena" else 1) - shift
            self.pins[name] = self._box(x - 0.15, HEIGHT - 1, x + 0.15, HEIGHT)
        self.stripes = {n: self._box(x, STRIPE_Y[0], x + STRIPE_W, STRIPE_Y[1])
                        for n, x in STRIPES.items() if vapwr or n != "VAPWR"}

    @staticmethod
    def _box(*v):
        return db.DBox(*(round(x, 3) for x in v))

    def outputs(self):
        return [n for n in self.pins if n.split("[")[0] in OUTPUTS]


class Project:
    def __init__(self, data, path):
        self.path = os.path.abspath(path)
        folder = os.path.dirname(self.path)
        file = lambda name: os.path.normpath(os.path.join(folder, os.path.expanduser(name)))  # noqa: E731
        self.top, self.cell, self.layout = data["top_module"], data["cell"], file(data["layout"])
        self.out = file(data.get("out", "."))
        self.pins = {port: ([to] if isinstance(to, str) else list(to or ())) for port, to in data["pins"].items()}
        self.at = data.get("at")
        self.tie_high = data.get("tie_high") or []
        self.supply_width = float(data.get("supply_width", SUPPLY_W))
        self.project = data["project"]
        self.tile = Tile(data["tiles"], "VAPWR" in self.used())

    def used(self):
        return [t for targets in self.pins.values() for t in targets]

    @property
    def analog_pins(self):
        return sum(t.startswith("ua[") for t in self.used())


def _numbers(v, n):
    return isinstance(v, (list, tuple)) and len(v) == n and all(
        isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)


def from_dict(data, path):
    """The Project in ``data``. ExportError with every problem found."""
    if not isinstance(data, dict):
        raise ExportError(path, ["not a Tiny Tapeout export (a YAML mapping)"])
    bad = ["unknown key %r (have: %s)" % (k, ", ".join(sorted(_KEYS))) for k in data if k not in _KEYS]
    if data.get("format") != FORMAT:
        bad.append("format: %r is not supported (this version reads format: %d)" % (data.get("format"), FORMAT))
    if not isinstance(data.get("top_module"), str) or not _NAME.fullmatch(data["top_module"]):
        bad.append("top_module: a name that starts with tt_um_ (letters, digits and _)")
    if data.get("tiles") not in WIDTHS:
        bad.append("tiles: %r is not one of %s" % (data.get("tiles"), ", ".join(WIDTHS)))
    for key in ("layout", "cell") + (("out",) if "out" in data else ()):
        if not isinstance(data.get(key), str) or not data[key]:
            bad.append("%s: missing or not text" % key)
    if data.get("at") is not None and not _numbers(data["at"], 2):
        bad.append("at: [x, y] of the cell's lower left corner on the tile, in um")
    width = data.get("supply_width", SUPPLY_W)
    if not _numbers([width], 1) or not 0.3 <= width <= 10:
        bad.append("supply_width: 0.3 to 10 um")
    project = data.get("project")
    if not isinstance(project, dict):
        bad.append("project: title, author and description, for info.yaml")
    else:
        bad += ["project: unknown key %r (have: %s)" % (k, ", ".join(sorted(_PROJECT)))
                for k in project if k not in _PROJECT]
        bad += ["project: %s is missing" % k for k in _NEEDED if not isinstance(project.get(k), str) or not project[k]]
        if not isinstance(project.get("clock_hz", 0), int):
            bad.append("project: clock_hz is a whole number")
    pins = data.get("pins")
    if not isinstance(pins, dict) or not pins:
        bad.append("pins: the cell's ports and the tile pin of each")
    elif data.get("tiles") in WIDTHS:
        bad += _pin_problems(pins, data.get("tie_high") or [], Tile(data["tiles"], True))
    if bad:
        raise ExportError(path, bad)
    p = Project(data, path)
    if not os.path.isfile(p.layout):
        raise ExportError(path, ["no file %s" % p.layout])
    return p


def _pin_problems(pins, high, tile):
    bad, users = [], {}
    names = set(tile.pins) | set(tile.stripes)
    for port, to in pins.items():
        targets = [to] if isinstance(to, str) else to
        if targets is None:
            continue                                     # left open on purpose
        if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
            bad.append("pins: %s: a tile pin, a list of them, or nothing" % port)
            continue
        for t in targets:
            if t not in names:
                bad.append("pins: %s: the tile has no pin %s" % (port, t))
            elif t in ("ua[%d]" % k for k in range(MAX_ANALOG, ANALOG)):
                bad.append("pins: %s: %s cannot be used (ua[0] to ua[%d])" % (port, t, MAX_ANALOG - 1))
            else:
                users.setdefault(t, []).append(port)
    bad += ["pins: %s is taken by %s" % (t, " and ".join(map(str, ports))) for t, ports in users.items() if len(ports) > 1]
    if "VGND" not in users:
        bad.append("pins: no port is on VGND")
    if "VDPWR" not in users and "VAPWR" not in users:
        bad.append("pins: no port is on VDPWR (1.8 V) or VAPWR (3.3 V)")
    analog = sorted(int(t[3]) for t in users if t.startswith("ua["))
    if analog != list(range(len(analog))):
        bad.append("pins: the analog pins used have to be ua[0] and up, without a gap (used: %s)"
                   % ", ".join("ua[%d]" % k for k in analog))
    if not analog:
        bad.append("pins: an analog project uses ua[0] at least")
    if not isinstance(high, list) or not all(isinstance(t, str) for t in high):
        return bad + ["tie_high: a list of outputs"]
    for t in high:
        if t not in tile.outputs():
            bad.append("tie_high: %s is not an output" % t)
        elif t in users:
            bad.append("tie_high: %s is driven by %s" % (t, users[t][0]))
    for k in range(8):                                   # a driven bidirectional pin needs its enable decided
        if "uio_out[%d]" % k in users and "uio_oe[%d]" % k not in users and "uio_oe[%d]" % k not in high:
            bad.append("pins: uio_out[%d] is driven, but its enable is not: put uio_oe[%d] under tie_high, or on a port"
                       % (k, k))
    return bad


def load(path):
    import yaml
    with open(path, encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ExportError(path, ["not valid YAML: %s" % e]) from None
    return from_dict(data, path)


# -- the layout -----------------------------------------------------------------------------------------------
class _Draw:
    def __init__(self, layout, top, table):
        self.ly, self.top, self.T = layout, top, table

    def box(self, layer, box):
        ld = self.T.layer(layer) if isinstance(layer, str) else layer
        return self.top.shapes(self.ly.layer(*ld)).insert(box)

    def pin(self, name, box):
        self.box(METAL, box)
        self.box(self.T.pin[METAL], box)
        self.top.shapes(self.ly.layer(*self.T.label[METAL])).insert(db.DText(name, box.center().x, box.center().y))

    def via3(self, x, y):
        h = self.T.um("via3") / 2
        for name, enc in (("via3", 0), ("met3", self.T.um("via3_enc_lo")), ("met4", self.T.um("via3_enc_hi"))):
            half = h + enc
            self.box(name, db.DBox(x - half, y - half, x + half, y + half))


def _load_cell(p, layout):
    """The project's cell in ``layout``, without overlays. ExportError when it cannot go on a tile."""
    import tempfile

    from klayout_tools.verify import tapeout
    source = db.Layout()
    source.read(p.layout)
    cell = source.cell(p.cell)
    if cell is None:
        raise ExportError(p.path, ["no cell %s in %s" % (p.cell, p.layout)])
    if p.top in {c.name for c in source.each_cell()}:
        raise ExportError(p.path, ["the layout already has a cell %s" % p.top])
    with tempfile.TemporaryDirectory(prefix="kt_tt_") as work:
        gds = os.path.join(work, "cell.gds")
        try:
            tapeout.write(source, cell, gds, PDK)
        except tapeout.FailedPCells as e:
            raise ExportError(p.path, [str(e)]) from None
        copy = db.Layout()
        copy.read(gds)
    if abs(copy.dbu - layout.dbu) > 1e-12:
        raise ExportError(p.path, ["the layout's database unit is %g um, not %g" % (copy.dbu, layout.dbu)])
    table = pdk_rules.get(PDK)
    for name in ("met5", "via4"):
        li = copy.find_layer(*table.layer(name))
        if li is not None and not copy.cell(p.cell).bbox(li).empty():
            raise ExportError(p.path, ["%s has %s, which belongs to the chip" % (p.cell, name)])
    bad = sorted(c.name for c in copy.each_cell() if re.search(r"[^A-Za-z0-9_$-]", c.name))
    if bad:
        raise ExportError(p.path, ["cell names may have letters, digits, _, $ and - only: %s" % ", ".join(bad[:5])])
    out = layout.create_cell(p.cell)
    out.copy_tree(copy.cell(p.cell))
    return out


def _place(p, cell, table):
    """The cell's displacement on the tile: its box at ``at``, or in the middle of what the stripes leave."""
    box = cell.dbbox()
    left = max(b.right for b in p.tile.stripes.values()) + 1.0
    bottom, top = STRIPE_Y[0], min(TIES.values()) - 2.0
    if p.at is not None:
        x, y = p.at
    else:
        x = (left + p.tile.width - box.width()) / 2
        y = (bottom + top - box.height()) / 2
        if x < left or y < bottom:
            raise ExportError(p.path, ["%s is %.2f x %.2f um; a %s tile has room for %.2f x %.2f" % (
                p.cell, box.width(), box.height(), p.tile.name, p.tile.width - left, top - bottom)])
    grid = lambda v: round(v / table.grid) * table.grid  # noqa: E731
    move = db.DVector(grid(x - box.left), grid(y - box.bottom))
    put = box.moved(move)
    if put.left < left - 1.0 or put.right > p.tile.width or put.bottom < 0 or put.top > min(TIES.values()) - 0.5:
        raise ExportError(p.path, ["at: %s would be at (%.2f, %.2f) to (%.2f, %.2f), over the stripes, the ties or the edge"
                                   % (p.cell, put.left, put.bottom, put.right, put.top)])
    return move


def _ties(p, draw):
    """Unused outputs to VGND, those in ``tie_high`` to VDPWR: a met3 bar from the stripe under the top edge's pins,
    and a met4 stub from each pin down to it."""
    used = set(p.used())
    groups = {"VDPWR": list(p.tie_high)}
    groups["VGND"] = [n for n in p.tile.outputs() if n not in used and n not in p.tie_high]
    half = 0.2
    for net, names in groups.items():
        if not names:
            continue
        y, x0 = TIES[net], p.tile.stripes[net].center().x
        xs = [p.tile.pins[n].center().x for n in names]
        draw.box("met3", db.DBox(x0 - half, y - half, max(xs) + half, y + half))
        draw.via3(x0, y)
        for x in xs:
            draw.box(METAL, db.DBox(x - 0.15, y - 0.15, x + 0.15, p.tile.pins[names[0]].bottom + 0.2))
            draw.via3(x, y)
    return groups


def _terminal(name, metal, box):
    return Terminal(None, name, metal, box.center(), box, pin=True)


def build(p, log=print):
    """(layout, top cell, notes) of the project's tile. ExportError when a pin cannot be wired."""
    table = pdk_rules.get(PDK)
    layout = db.Layout()
    layout.dbu = 0.001
    top = layout.create_cell(p.top)
    cell = _load_cell(p, layout)
    draw = _Draw(layout, top, table)
    outline = db.DBox(0, 0, p.tile.width, p.tile.height)
    draw.box(table.outline, outline)
    for name, box in list(p.tile.pins.items()) + list(p.tile.stripes.items()):
        draw.pin(name, box)
    move = _place(p, cell, table)
    top.insert(db.DCellInstArray(cell.cell_index(), db.DTrans(move)))
    log("%s at (%.3f, %.3f) on %s, %g x %g um" % (p.cell, cell.dbbox().left + move.x, cell.dbbox().bottom + move.y,
                                                  p.tile.name, p.tile.width, p.tile.height))
    ties = _ties(p, draw)

    ports = {}                                           # port -> its labels in the cell, moved to the tile
    for t in connectivity.port_terminals(layout, cell, set(p.pins), table):
        ports.setdefault(t.name, []).append(_terminal(t.name, t.layer, db.DBox(t.at, t.at).moved(move)))
    lost = [n for n, to in p.pins.items() if to and n not in ports]
    if lost:
        raise ExportError(p.path, ["%s has no label %s on a metal (Label ports makes them)" % (p.cell, ", ".join(lost))])
    _route(p, layout, top, table, ports, outline, log)
    problems = verify(p, layout, top, table, ports, ties)
    if problems:
        raise ExportError(p.path, problems)
    return layout, top, ties


def _route(p, layout, top, table, ports, outline, log):
    """A wire from each port to each of its pins, the signals first and the shortest of them first."""
    space = table.width_space(METAL)[1]
    ring = db.Region(outline.enlarged(space + FRAME, space + FRAME).to_itype(layout.dbu)) \
        - db.Region(outline.enlarged(space, space).to_itype(layout.dbu))
    frame = []
    for name in LAYERS:
        shapes = top.shapes(layout.layer(*table.layer(name)))
        frame += [(shapes, shapes.insert(poly)) for poly in ring.each()]
    jobs = []
    for port, targets in p.pins.items():
        for t in targets:
            supply = t in p.tile.stripes
            end = p.tile.stripes[t] if supply else p.tile.pins[t]
            start = min(ports[port], key=lambda q: _near(end, q.at).distance(q.at))
            at = _near(end, start.at) if supply else end.center()
            jobs.append((supply, start.at.distance(at), port, t, start, Terminal(None, t, METAL, at, end, pin=True)))
    failed = []
    try:
        for supply, _, port, t, start, end in sorted(jobs, key=lambda j: j[:4]):
            lowest = min(LAYERS.index(start.layer) if start.layer in LAYERS else 0, LAYERS.index("met2"))
            for width in _widths(p.supply_width) if supply else (None,):
                router = maze.Router(layout, top, table, layers=LAYERS[lowest:], pitch=0.1, width=width)
                try:
                    r = router.route(start, end, t, insert=True, focus=(start.at, end.at), max_cells=60_000_000,
                                     limit=4_000_000)
                    break
                except maze.NoRoute as e:
                    r, reason = None, e
            if r is None:
                failed.append("%s to %s: %s" % (port, t, reason))
                continue
            failed += ["%s to %s: %s" % (port, t, v[0]) for v in r.violations]
            narrow = supply and width < p.supply_width
            log("%s to %s: %.1f um, %d vias%s" % (port, t, r.length, r.vias, ", %g um wide: %g um does not fit" % (
                width, p.supply_width) if narrow else ""))
    finally:
        for shapes, shape in frame:
            shapes.erase(shape)
    if failed:
        raise ExportError(p.path, failed)


def _widths(width):
    """The widths to try for a supply wire, in um: the one asked for, then half of it, down to 0.5."""
    out = [width]
    while out[-1] / 2 >= 0.5:
        out.append(out[-1] / 2)
    return out


def _near(box, at):
    """The point of ``box``'s vertical centre line nearest ``at``, a little inside its ends."""
    c, inside = box.center(), min(1.0, box.height() / 2)
    return db.DPoint(c.x, min(max(at.y, box.bottom + inside), box.top - inside))


def verify(p, layout, top, table, ports, ties):
    """What is wrong with the finished tile: a port not on its pin, two pins on one net, metal outside the outline."""
    l2n, regions = connectivity.extract(layout, top, table)
    problems, nets = [], {}

    def net_of(layer, at):
        net = l2n.probe_net(regions[layer], at)
        return net.cluster_id if net is not None else None

    boxes = dict(p.tile.pins, **p.tile.stripes)
    at = {n: net_of(METAL, b.center()) for n, b in boxes.items()}
    same = {}                                            # tile pin -> a pin it is meant to be joined to

    def group(n):                                        # one name for the pins meant to be joined, in any order
        while same.get(n, n) != n:
            n = same[n]
        return n

    def join(a, b):
        a, b = group(a), group(b)
        if a != b:
            same[b] = a

    for net, names in ties.items():
        for n in names:
            join(net, n)
    for port, targets in p.pins.items():
        for t in targets:
            join(targets[0], t)
            for label in ports[port]:
                if net_of(label.layer, label.at) != at[t]:
                    problems.append("%s is not connected to %s" % (port, t))
    for n in boxes:
        nets.setdefault(at[n], set()).add(group(n))
    problems += ["%s are connected to each other" % " and ".join(sorted(g)) for g in nets.values() if len(g) > 1]
    outline = db.DBox(0, 0, p.tile.width, p.tile.height).to_itype(layout.dbu)
    for li in layout.layer_indexes():
        if not top.bbox(li).inside(outline):
            problems.append("%s outside the tile" % (table.layer_name((layout.get_info(li).layer,
                                                                       layout.get_info(li).datatype))
                                                     or layout.get_info(li).to_s()))
    return list(dict.fromkeys(problems))


# -- the project's files --------------------------------------------------------------------------------------
LEF = r'''
catch {{crashbackups stop}}
drc off
gds read {gds}
load {top}
select top cell
{ports}
lef write {lef} -hide -pinonly
quit -noprompt
'''


def write_lef(p, gds, lef):
    """The pins-only LEF, by Magic, with the supplies' use set as the precheck wants it."""
    from klayout_tools.verify import signoff as so
    ports = "\n".join("port %s use %s; port %s class bidirectional" % (n, "ground" if n == "VGND" else "power", n)
                      for n in p.tile.stripes)
    if os.path.exists(lef):
        os.remove(lef)
    r = subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", so._rc(PDK)], capture_output=True, text=True,
                       input=LEF.format(gds=so.tcl_word(gds), top=p.top, lef=so.tcl_word(lef), ports=ports),
                       cwd=os.path.dirname(lef), env=dict(os.environ, PDK=PDK, PDK_ROOT=so.PDK_ROOT), timeout=600)
    line = so.magic_failure(r.stdout + "\n" + r.stderr)
    if line or not os.path.isfile(lef):
        raise RuntimeError("Magic wrote no LEF: %s" % (line or (r.stdout + r.stderr)[-400:]))
    return lef


def verilog(p):
    """The black box for the chip's netlist: the template's ports, no contents."""
    supplies = ["VGND", "VDPWR"] + (["VAPWR"] if p.tile.vapwr else [])
    ports = ["input  wire       %s" % n for n in supplies]
    ports += ["input  wire [7:0] ui_in", "output wire [7:0] uo_out", "input  wire [7:0] uio_in",
              "output wire [7:0] uio_out", "output wire [7:0] uio_oe", "inout  wire [7:0] ua", "input  wire       ena",
              "input  wire       clk", "input  wire       rst_n"]
    return ("/* The ports of %s: its contents are in the GDS. */\n\n`default_nettype none\n\nmodule %s (\n    %s\n);\n\n"
            "endmodule\n" % (p.top, p.top, ",\n    ".join(ports)))


def info(p):
    """The text of info.yaml (yaml_version 6). A pin's description is the port on it."""
    import yaml
    on = {t: port for port, targets in p.pins.items() for t in targets}
    q = p.project
    project = {"title": q["title"], "author": q["author"], "discord": q.get("discord", ""),
               "description": q["description"], "language": q.get("language", "Analog"),
               "clock_hz": q.get("clock_hz", 0), "tiles": p.tile.name, "analog_pins": p.analog_pins,
               "uses_vapwr": p.tile.vapwr, "top_module": p.top, "source_files": ["project.v"]}
    pinout = {}
    for short, bus, n in (("ui", "ui_in", 8), ("uo", "uo_out", 8), ("uio", None, 8), ("ua", "ua", MAX_ANALOG)):
        for k in range(n):
            names = [on.get("%s[%d]" % (b, k)) for b in ([bus] if bus else ["uio_in", "uio_out"])]
            pinout["%s[%d]" % (short, k)] = " / ".join(dict.fromkeys(str(x) for x in names if x))
    return "# Tiny Tapeout project information\n" + yaml.safe_dump(
        {"project": project, "pinout": pinout, "yaml_version": 6}, sort_keys=False, allow_unicode=True)


DOCS = "## How it works\n\n%s\n\n## How to test\n\nDescribe how to test the project.\n"


def _differs(p, path):
    """What an info.yaml that is already there says otherwise than the export, for the keys that must agree."""
    import yaml
    with open(path, encoding="utf-8") as f:
        try:
            have = (yaml.safe_load(f) or {}).get("project") or {}
        except (yaml.YAMLError, AttributeError):
            return ["it is not valid"]
    want = yaml.safe_load(info(p))["project"]
    return ["%s is %r, not %r" % (k, have.get(k), want[k]) for k in ("top_module", "tiles", "analog_pins", "uses_vapwr")
            if have.get(k, False if k == "uses_vapwr" else None) != want[k]]


def export(p, log=print):
    """Write the project's files under ``p.out``: {kind: path}. ``info.yaml`` and ``docs/info.md`` are the author's
    once they exist: they are kept, and what does not agree with the export is reported."""
    layout, top, _ = build(p, log)
    paths = {"gds": os.path.join(p.out, "gds", p.top + ".gds"), "lef": os.path.join(p.out, "lef", p.top + ".lef"),
             "verilog": os.path.join(p.out, "src", "project.v"), "info": os.path.join(p.out, "info.yaml"),
             "docs": os.path.join(p.out, "docs", "info.md")}
    for path in paths.values():
        os.makedirs(os.path.dirname(path), exist_ok=True)
    opts = db.SaveLayoutOptions()
    opts.format = "GDS2"
    opts.write_context_info = False
    layout.write(paths["gds"], opts)
    write_lef(p, paths["gds"], paths["lef"])
    with open(paths["verilog"], "w", encoding="utf-8") as f:
        f.write(verilog(p))
    for kind, text in (("info", info(p)), ("docs", DOCS % p.project["description"])):
        if not os.path.exists(paths[kind]):
            with open(paths[kind], "w", encoding="utf-8") as f:
                f.write(text)
        elif kind == "info":
            wrong = _differs(p, paths[kind])
            if wrong:
                raise ExportError(p.path, ["%s was kept, but %s" % (paths[kind], "; ".join(wrong))])
    return paths


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools.tinytapeout",
                                 description="Put a cell on a Tiny Tapeout analog tile")
    ap.add_argument("project", help="the export file (YAML)")
    ap.add_argument("--check", action="store_true", help="read the file and write nothing")
    a = ap.parse_args(argv)
    try:
        p = load(a.project)
        if a.check:
            print("%s: %s on %s, %d analog pins" % (a.project, p.top, p.tile.name, p.analog_pins))
            return 0
        paths = export(p, lambda text: print(text, flush=True))
    except ExportError as e:
        print("%s:" % a.project, *e.problems, sep="\n  ", file=sys.stderr)
        return 1
    except (OSError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 1
    print(*("%-8s %s" % kv for kv in paths.items()), sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
