"""Testbench configs: each cell of a testbench simulated from its schematic or from an extracted netlist (SIM-1).

A **config** binds views to cells and to instance paths:

* ``schematic``: the cell's subcircuit as the testbench includes it (its own instances are bound in turn);
* ``rc``, ``c``, ``cc``: the cell's kpex netlist in that mode (``verify.pex``: resistance and coupling
  capacitance, capacitance to ground only, coupling capacitance only), used as a leaf;
* ``devices``: the extracted devices alone (the C netlist without its capacitors). Against ``schematic`` it shows
  what the layout's device parameters change (fingers split into devices, junction areas and perimeters); against
  ``rc`` what the parasitics change.

An instance path ("X1", "X1.XOTA") binding beats its cell's binding, which beats the config's default. A cell
bound differently at some of its instances is copied for the parents that need it (``<cell>__cfg<n>``), so the
other instances keep their view. As JSON (``Config.load``; paths relative to the file)::

    {"default": "schematic",
     "cells": {"ota5t": "rc"},
     "instances": {"X1.XOTA": "c"},
     "layouts": {"ota5t": "ota5t.gds"},          # where the extracted views come from (default: <cell>.gds next
                                                 #   to the testbench)
     "substrate": {"ota5t": "VSS"},              # the net kpex's substrate port connects to (default: "0")
     "views": {"ota5t": {"rc": "my_rc.spice"}}}  # an extracted netlist from elsewhere

``assemble`` writes a new deck next to the work files: the testbench with its includes made absolute, its
instances retargeted, and one more include with the copies, the extracted subcircuits (renamed
``<cell>__<view>_x``) and a wrapper per extracted cell (``<cell>__<view>``) with the schematic's ports. Ports are
matched by name, not position; kpex's substrate port (``sky130_gnd``) goes to the cell's substrate net. A
schematic port the layout lacks is the substrate when it is the only one missing (an nfet's bulk pin on the
substrate), otherwise it is left open with a note. A layout port the schematic lacks is an error.

The extracted views live where the GUI's extraction puts them, ``<layout>.kt/pex/<cell>_<MODE>.spice``. One that
is missing or older than its layout is extracted again with ``extract=True`` (against the cell's schematic
subcircuit); otherwise it is an error, or a note for a stale one.
"""

import hashlib
import json
import os
import re
import subprocess

from klayout_tools.core import sidecar
from klayout_tools.verify import pex

VIEWS = ("schematic", "devices", "rc", "c", "cc")
MODE = {"rc": "RC", "c": "C", "cc": "CC", "devices": "C"}      # devices: the C netlist without its capacitors
SUBSTRATE_PORT = re.compile(r"^\w+_gnd$")


class ConfigError(ValueError):
    pass


class Config:
    def __init__(self, default="schematic", cells=None, instances=None, layouts=None, substrate=None, views=None,
                 base=None):
        self.default = default
        self.cells = dict(cells or {})
        self.instances = dict(instances or {})
        self.layouts = dict(layouts or {})
        self.substrate = dict(substrate or {})
        self.views = {c: dict(v) for c, v in (views or {}).items()}
        self.base = base
        for where, value in [("default", default)] + list(self.cells.items()) + list(self.instances.items()):
            if value not in VIEWS:
                raise ConfigError("%s: unknown view %r (have %s)" % (where, value, ", ".join(VIEWS)))

    # the xschem contract's keys (docs/contracts/xschem/sim-config.md, SIM-8): ``version`` is checked, ``models``
    # kept for reference; ``analyses``, ``output`` and ``control`` are already in xschem's netlist (SIMCMD and
    # SIMMODELS), so they are read and left alone
    CONTRACT_KEYS = ("version", "models", "analyses", "output", "control")

    @classmethod
    def load(cls, path):
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ConfigError("%s: not a JSON object" % path)
        unknown = set(data) - {"default", "cells", "instances", "layouts", "substrate", "views", *cls.CONTRACT_KEYS}
        if unknown:
            raise ConfigError("%s: unknown keys %s" % (path, ", ".join(sorted(unknown))))
        version = data.get("version")
        if version is not None:
            from klayout_tools.schematic.listener import CONTRACT_VERSION
            if not isinstance(version, str) or version.split(".")[0] != CONTRACT_VERSION.split(".")[0]:
                raise ConfigError("%s: version %r; this klayout-tools reads contract %s.x" % (
                    path, version, CONTRACT_VERSION.split(".")[0]))
        contract = {k: data.pop(k) for k in cls.CONTRACT_KEYS if k in data}
        cfg = cls(base=os.path.dirname(os.path.abspath(path)), **data)
        cfg.contract = contract
        return cfg

    def path(self, p):
        return p if os.path.isabs(p) or self.base is None else os.path.join(self.base, p)

    def view(self, cell, path):
        """The view of the instance at ``path`` (of ``cell``), and whether it was bound explicitly."""
        if path in self.instances:
            return self.instances[path], True
        if cell in self.cells:
            return self.cells[cell], True
        return self.default, False


# -- SPICE -----------------------------------------------------------------------------------------------------
def logical_lines(text):
    """The deck's lines with ``+`` continuations joined (comments and blank lines kept as they are)."""
    out = []
    for raw in text.splitlines():
        if raw.startswith("+") and out:
            out[-1] += " " + raw[1:].strip()
        else:
            out.append(raw)
    return out


def _include_path(path):
    return f'"{path}"' if any(c.isspace() for c in path) else path


_INCLUDE_LINE = re.compile(r"""^(\s*\.(?:include|inc|lib)\s+)(?:"([^"]+)"|'([^']+)'|(\S+))(.*)$""", re.I)


def _words(line):
    return line.split()


def _is_instance(line):
    return line[:1] in ("X", "x")


def instance_cell(line):
    """The subcircuit an X line instantiates: the last word that is not a parameter."""
    words = [w for w in _words(line)[1:] if "=" not in w]
    return words[-1] if words else None


def _retarget(line, name):
    words = line.split()
    for i in range(len(words) - 1, 0, -1):
        if "=" not in words[i]:
            words[i] = name
            break
    return " ".join(words)


def read_subckts(path, seen=None, *, headers=None):
    """{name: (ports, [body lines], file)} of every subcircuit in ``path`` and the files it ``.include``s."""
    seen = set() if seen is None else seen
    path = os.path.abspath(path)
    if path in seen:
        return {}
    seen.add(path)
    out = {}
    with open(path) as f:
        lines = logical_lines(f.read())
    current = None
    for line in lines:
        words = _words(line)
        head = words[0].lower() if words else ""
        if head in (".include", ".inc") and current is None and (match := _INCLUDE_LINE.match(line)):
            inc = match[2] or match[3] or match[4]
            inc = inc if os.path.isabs(inc) else os.path.join(os.path.dirname(path), inc)
            if os.path.isfile(inc):
                for k, v in read_subckts(inc, seen, headers=headers).items():
                    out.setdefault(k, v)
        elif head == ".subckt" and len(words) > 1:
            if headers is not None:
                headers.setdefault(words[1], line.split(None, 2)[2] if len(words) > 2 else "")
            pins = re.split(r"(?i)(?:^|\s)(?:params:|[^\s=]+\s*=)", " ".join(words[2:]), maxsplit=1)[0]
            current = (words[1], pins.split(), [])
        elif head.startswith(".ends") and current is not None:
            out.setdefault(current[0], (current[1], current[2], path))
            current = None
        elif current is not None:
            current[2].append(line)
    return out


def _absolute_includes(lines, folder):
    out = []
    for line in lines:
        match = _INCLUDE_LINE.match(line)
        if match:
            target = match[2] or match[3] or match[4]
            if not os.path.isabs(target):
                line = match[1] + _include_path(os.path.join(folder, target)) + match[5]
        out.append(line)
    return out


# -- extracted views -------------------------------------------------------------------------------------------
def layout_of(cfg, cell, folder):
    if cell in cfg.layouts:
        return cfg.path(cfg.layouts[cell])
    guess = os.path.join(folder, cell + ".gds")
    return guess if os.path.isfile(guess) else None


def extracted_path(cfg, cell, view, folder):
    """(netlist path, layout path or None) of ``cell``'s extracted ``view``."""
    given = cfg.views.get(cell, {}).get(view)
    if given:
        return cfg.path(given), None
    layout = layout_of(cfg, cell, folder)
    if layout is None:
        return None, None
    return pex.netlist_path(os.path.join(sidecar.work_dir(layout), "pex"), cell, MODE[view]), layout


def _schematic_file(cell, subckts, work, headers=None):
    """A SPICE file with ``cell``'s schematic subcircuit and every subcircuit it uses, for kpex's checks."""
    keep, todo = [], [cell]
    while todo:
        name = todo.pop()
        if name in keep or name not in subckts:
            continue
        keep.append(name)
        todo += [instance_cell(l) for l in subckts[name][1] if _is_instance(l)]
    path = os.path.join(work, "%s_schematic.spice" % cell)
    with open(path, "w") as f:
        for name in reversed(keep):
            ports, body, _ = subckts[name]
            header = headers[name] if headers is not None else " ".join(ports)
            f.write(".subckt %s %s\n%s\n.ends %s\n" % (name, header, "\n".join(body), name))
    return path


def ensure_view(cfg, cell, view, folder, subckts, work, extract=False, notes=None, headers=None):
    """The path of ``cell``'s extracted ``view``: extracted now when it is missing or stale and ``extract``."""
    notes = notes if notes is not None else []
    path, layout = extracted_path(cfg, cell, view, folder)
    if path is None:
        raise ConfigError("%s: no layout for its %s view (put %s.gds next to the testbench or name it under "
                          "\"layouts\")" % (cell, view, cell))
    stale = layout is not None and os.path.isfile(path) and os.path.getmtime(path) < os.path.getmtime(layout)
    if layout is not None and (not os.path.isfile(path) or stale) and extract:
        os.makedirs(work, exist_ok=True)
        pex.run(layout, cell, os.path.dirname(path), schematic=_schematic_file(cell, subckts, work, headers),
                mode=MODE[view])
        notes.append("%s: extracted %s from %s" % (cell, view, layout))
    elif not os.path.isfile(path):
        raise ConfigError("%s: no %s netlist (%s); extract it (Verify > Extract parasitics, or extract=True)"
                          % (cell, view, path))
    elif stale:
        notes.append("%s: the %s netlist is older than %s" % (cell, view, layout))
    return path


def wrapper(cell, view, schematic_ports, extracted, substrate=None, notes=None):
    """SPICE text: ``extracted`` (a ``pex.Netlist``) renamed ``<cell>__<view>_x``, and ``<cell>__<view>`` with
    the schematic's ports around it, ports matched by name."""
    notes = notes if notes is not None else []
    inner, outer = "%s__%s_x" % (cell, view), "%s__%s" % (cell, view)
    have = {p.lower(): p for p in schematic_ports}
    layout_ports = {p.lower() for p in extracted.ports}
    subs = [p for p in extracted.ports if SUBSTRATE_PORT.match(p.lower()) and p.lower() not in have]
    extra = [p for p in extracted.ports if p.lower() not in have and p not in subs]
    if extra:
        raise ConfigError("%s %s: layout ports not in the schematic: %s" % (cell, view, ", ".join(extra)))
    missing = [p for p in schematic_ports if p.lower() not in layout_ports]
    if substrate is None:
        if len(missing) == 1 and subs:
            substrate = missing[0]
            notes.append("%s %s: the substrate is %s (the only schematic port the layout lacks)"
                         % (cell, view, substrate))
            missing = []
        else:
            substrate = "0"
    else:
        missing = [p for p in missing if p.lower() != substrate.lower()]
    if missing:
        notes.append("%s %s: schematic ports not in the layout, left open: %s" % (cell, view, ", ".join(missing)))
    conn = [substrate if p in subs else have[p.lower()] for p in extracted.ports]
    with open(extracted.path) as f:
        text = f.read()
    if view == "devices":
        text = "\n".join(l for l in logical_lines(text) if l[:1] not in ("C", "c", "R", "r"))
    text = re.sub(r"(?im)^(\s*\.subckt\s+)%s(\s)" % re.escape(extracted.name), r"\g<1>%s\2" % inner, text, count=1)
    text = re.sub(r"(?im)^(\s*\.ends)(\s+%s)?\s*$" % re.escape(extracted.name), r"\1 %s" % inner, text)
    return "%s\n.subckt %s %s\nXpex %s %s\n.ends %s\n" % (text.strip(), outer, " ".join(schematic_ports),
                                                          " ".join(conn), inner, outer)


class _Extracted(pex.Netlist):
    def __init__(self, path):
        super().__init__(path)
        self.path = path


# -- assembly --------------------------------------------------------------------------------------------------
def assemble(testbench, cfg=None, work=None, label=None, extract=False):
    """Write the testbench with ``cfg``'s views: (deck path, notes). ``label`` names the deck (default: the
    config's default view)."""
    cfg = cfg or Config()
    testbench = os.path.abspath(testbench)
    folder = os.path.dirname(testbench)
    label = label or cfg.default
    work = os.path.abspath(work or os.path.join(folder, os.path.basename(testbench) + ".kt"))
    os.makedirs(work, exist_ok=True)
    headers = {}
    subckts = read_subckts(testbench, headers=headers)
    with open(testbench) as f:
        top_lines = logical_lines(f.read())
    notes, defs, made, used = [], [], {}, set()
    used_cells = set()
    seen_views = {}                         # instance path -> view, for the run record (sim.record)

    def bind(lines, prefix):
        """``lines`` with each X line retargeted for its path's view."""
        out = []
        for line in lines:
            if not _is_instance(line):
                out.append(line)
                continue
            name, cell = _words(line)[0], instance_cell(line)
            if cell not in subckts:
                out.append(line)            # a device model or a PDK subcircuit
                continue
            path = prefix + name
            view, explicit = cfg.view(cell, path)
            used.add(path)
            used_cells.add(cell)
            seen_views[path] = view
            if view != "schematic":
                try:
                    target = extracted_cell(cell, view)
                except ConfigError:
                    if explicit:
                        raise
                    notes.append("%s: no %s view, simulated from the schematic" % (path, view))
                    seen_views[path] = "schematic"
                    target = schematic_cell(cell, path + ".")
            else:
                target = schematic_cell(cell, path + ".")
            out.append(line if target == cell else _retarget(line, target))
        return out

    def schematic_cell(cell, prefix):
        _, body, _ = subckts[cell]
        new = bind(body, prefix)
        if new == body:
            return cell
        key = hashlib.sha1("\n".join(new).encode()).hexdigest()
        if (cell, key) not in made:
            name = "%s__cfg%d" % (cell, sum(1 for c, _ in made if c == cell) + 1)
            made[(cell, key)] = name
            defs.append(".subckt %s %s\n%s\n.ends %s" % (name, headers[cell], "\n".join(new), name))
        return made[(cell, key)]

    def extracted_cell(cell, view):
        if (cell, view) not in made:
            path = ensure_view(cfg, cell, view, folder, subckts, work, extract, notes, headers)
            defs.append(wrapper(cell, view, subckts[cell][0], _Extracted(path), cfg.substrate.get(cell), notes))
            made[(cell, view)] = "%s__%s" % (cell, view)
        return made[(cell, view)]

    top = top_lines
    body, inside = [], False
    for line in top[1:]:                   # instances inside the testbench's own subcircuits are left alone
        head = line.split()[0].lower() if line.split() else ""
        if head == ".subckt":
            inside = True
        body.append(line if inside else bind([line], "")[0])
        if head.startswith(".ends"):
            inside = False
    # a cell bound in the config but reached only inside an extracted parent is still in the testbench
    in_testbench, todo, inside = set(), [], False
    for line in top[1:]:
        head = line.split()[0].lower() if line.split() else ""
        inside = (inside or head == ".subckt") and not head.startswith(".ends")
        if not inside and _is_instance(line):
            todo.append(instance_cell(line))
    while todo:
        cell = todo.pop()
        if cell in subckts and cell not in in_testbench:
            in_testbench.add(cell)
            todo += [instance_cell(line) for line in subckts[cell][1] if _is_instance(line)]
    unmatched = sorted(set(cfg.cells) - used_cells - in_testbench)
    if unmatched:
        raise ConfigError("cell bindings not used in the testbench: %s" % ", ".join(unmatched))
    unknown = sorted(set(cfg.instances) - used)
    if unknown:
        raise ConfigError("instance paths not in the testbench: %s" % ", ".join(unknown))
    stem = os.path.splitext(os.path.basename(testbench))[0]
    cells_file = os.path.join(work, "%s.%s.cells.spice" % (stem, label))
    with open(cells_file, "w") as f:
        f.write("* cells of %s, config %s (klayout-tools sim.config)\n%s\n" % (stem, label, "\n\n".join(defs)))
    deck = os.path.join(work, "%s.%s.spice" % (stem, label))
    from .record import VIEWS_PREFIX
    lines = [top[0] if top else "* " + stem] + ["* config %s: %s" % (label, json.dumps(
        {"default": cfg.default, "cells": cfg.cells, "instances": cfg.instances})), ".include " + _include_path(cells_file),
        VIEWS_PREFIX + json.dumps(dict(sorted(seen_views.items())))]
    lines += _absolute_includes(body, folder)
    with open(deck, "w") as f:
        f.write("\n".join(lines) + "\n")
    return deck, notes


# -- running ---------------------------------------------------------------------------------------------------
_MEAS = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")


# ngspice's report of a failed meas: "Error: measure  a0  find(AT) : out of interval" and " meas ac a0 ... failed!"
_MEASURE_ERROR = re.compile(r"(?im)^\s*(?:error:\s*measure(?:ment)?\b.*|\.?meas(?:ure)?\s+.*\bfailed!)$")


def simulate(deck, timeout=3600, threads=None, record=True, memory_gb=None, require_results=True,
             failed_measures="error"):
    """Run ngspice in batch mode on ``deck`` (from its folder): {measurement: value}. ``threads``: ngspice's
    OpenMP threads, set in the deck's control block (the installed ``spinit`` sets ``num_threads``, which
    overrides ``OMP_NUM_THREADS``); several runs side by side should take one each. ``memory_gb`` caps the
    run's address space (``RLIMIT_AS``), so a runaway deck fails alone instead of taking the machine down.
    Writes ``<deck>.run.json`` (``sim.record``) unless ``record`` is False, whether the run succeeds or not.
    Raises RuntimeError when ngspice fails, or measures nothing and ``require_results``. A ``meas`` that ngspice
    reports as failed fails the run too, unless ``failed_measures`` is "drop": the measurement is then left out
    of the results and named in the record's ``measure_errors`` (a PVT batch, contract pvt-results.md)."""
    import time
    from klayout_tools.core.threads import tool_threads
    threads = threads or tool_threads()            # KT_DECK_THREADS, while tests run side by side
    if threads:
        with open(deck) as f:
            text = f.read()
        if "\nset num_threads=" not in text:
            text = re.sub(r"(?im)^\.control[ \t]*$", ".control\nset num_threads=%d" % threads, text, count=1)
            with open(deck, "w") as f:
                f.write(text)
    t0 = time.monotonic()
    try:
        p = subprocess.run(["ngspice", "-b", deck], cwd=os.path.dirname(deck), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, preexec_fn=_limit(memory_gb))
    except subprocess.TimeoutExpired as e:
        if record:
            _record(deck, {}, None, time.monotonic() - t0, "timed out after %g s" % timeout)
        raise RuntimeError("ngspice timed out on %s after %g s" % (deck, timeout)) from e
    out = p.stdout.decode(errors="replace")
    with open(deck + ".log", "w") as f:
        f.write(out)
    found = {}
    for line in out.splitlines():
        m = _MEAS.match(line)
        if m and not line.lstrip().startswith(("Warning", "Note", "Error")):
            found[m.group(1).lower()] = float(m.group(2))
    measure_errors = [m.group().strip() for m in _MEASURE_ERROR.finditer(out)]
    if failed_measures == "drop":
        measure_error = None
    else:
        measure_error = measure_errors[0] if measure_errors else None
    failed = p.returncode != 0 or bool(measure_error) or (require_results and not found)
    tail = ("\n".join(l for l in out.splitlines() if "rror" in l)[-800:] or out[-800:]) if failed else None
    if measure_error:
        tail = measure_error
    if record:
        _record(deck, found, p.returncode, time.monotonic() - t0, tail, measure_errors)
    if failed:
        raise RuntimeError("ngspice failed on %s: %s" % (deck, tail))
    return found


def _limit(memory_gb):
    if not memory_gb:
        return None

    def cap():
        import resource
        b = int(memory_gb * (1 << 30))
        resource.setrlimit(resource.RLIMIT_AS, (b, b))
    return cap


def _record(deck, results, exit_code, seconds, error, measure_errors=()):
    from . import record
    record.write(deck, record.build(deck, results, exit_code, seconds, error, measure_errors=measure_errors))


def compare(testbench, views=("schematic", "rc", "c"), cfg=None, work=None, extract=False):
    """{view: {measurement: value}} with the whole testbench in each view (``cfg``'s cell and instance bindings
    kept, its default replaced), and the notes."""
    cfg = cfg or Config()
    results, notes = {}, []
    for view in views:
        c = Config(view, cfg.cells, cfg.instances, cfg.layouts, cfg.substrate, cfg.views, cfg.base)
        deck, n = assemble(testbench, c, work, label=view, extract=extract)
        notes += n
        results[view] = simulate(deck)
    return results, notes


def table(results):
    """Text: one row per measurement, one column per view, with the change from the first view."""
    views = list(results)
    names = sorted(set().union(*[set(r) for r in results.values()]))
    lines = ["%-16s" % "" + "".join("%22s" % v for v in views)]
    for name in names:
        base = results[views[0]].get(name)
        cells = []
        for v in views:
            x = results[v].get(name)
            text = "—" if x is None else "%.5g" % x
            if v != views[0] and x is not None and base:
                text += " (%+.1f%%)" % (100 * (x - base) / abs(base))
            cells.append("%22s" % text)
        lines.append("%-16s" % name + "".join(cells))
    return "\n".join(lines)
