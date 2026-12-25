"""Antenna check for tapeout (roadmap PLT-6): Magic's ``antennacheck``, and every gate measured here.

Magic extracts the layout (``extract do local``, ``extract all``) and checks each gate against the PDK's
antenna rules in its tech file, as the PDK's own ``libs.tech/magic/check_antenna.py`` does, but in debug mode:
otherwise Magic prints nothing about a violation and only leaves feedback markers (several per violation). The
markers a plain run adds are counted first (extraction leaves markers of its own): markers with no violation read
from the log, or the reverse, is an error. Each violation is read from the log: the plane (the routing layer whose area is too large for the gate it reaches), the effective
ratio and its limit, the gate and the offending antenna, converted from Magic's internal units to um with
``cif scale out``.

Magic checks a net once, from one of its gates, so a second gate that only a higher metal joins to the first is left
out. ``schematic.antennas`` measures every gate with the same limits, and a violation either of them finds counts;
``Violation.by`` says which ("magic", "gates" or "both"). Magic alone also reports some that are none: it counts the
metal above a stacked via (sky130A li, gf180mcuD metal3) and above every gf180mcuD metal4, and on sky130A it reports
each gate that reaches met5 through a via4 (docs/reference/upstream-findings.md, entry 41).

    from klayout_tools.verify import antenna
    a = antenna.check("chip.gds", "chip", work, pdk="sky130A")
    a.ok, a.violations          # [Violation(plane, ratio, limit, gate DBox, antenna DBox)]
    a.write_rdb("antenna.lyrdb")    # the gates and antennas as markers for KLayout's marker browser

From the shell (exits 1 on any violation):

    python3 -m klayout_tools.verify.antenna chip.gds [--top CELL] [--pdk sky130A] [--rdb antenna.lyrdb]

Needs magic on PATH and the PDK under PDK_ROOT (the pinned image has both).
"""

import argparse
from dataclasses import dataclass, field
import os
import re
import subprocess
import sys
import tempfile

import klayout.db as db

from .signoff import _rc, magic_failure, tcl_word

MAGIC_ANTENNA = r'''
catch {crashbackups stop}
drc off
gds read {gds}
load {top}
select top cell
expand
cd {dir}
extract do local
extract no all
extract all
puts stdout "ANT_SCALE [cif scale out]"
set before [feedback count]
antennacheck
puts stdout "ANT_FEEDBACK [expr {[feedback count] - $before}]"
feedback clear
antennacheck debug
antennacheck
puts stdout "ANT_DONE"
quit -noprompt
'''

_START = re.compile(r"Antenna violation detected at plane (\S+(?: contact)?)")
_RATIO = re.compile(r"Effective antenna ratio ([\d.eE+-]+) > limit ([\d.eE+-]+)")
_RECT = re.compile(r"(Gate|Antenna) rect \((-?\d+) (-?\d+)\) to \((-?\d+) (-?\d+)\)")
_CELL = re.compile(r"^Cell: (\S+)")


@dataclass
class Violation:
    plane: str            # Magic's plane name, e.g. metal1
    ratio: float          # effective antenna ratio
    limit: float
    gate: db.DBox         # um, top coordinates
    antenna: db.DBox
    cell: str = ""
    by: str = "magic"     # who found it: "magic", "gates" (schematic.antennas) or "both"

    def describe(self):
        g = self.gate.center()
        note = {"magic": " (only Magic reports it)", "gates": " (Magic skips this gate)"}.get(self.by, "")
        return "%s: ratio %.0f > %.0f at the gate at (%.2f, %.2f) um%s" % (self.plane, self.ratio, self.limit, g.x, g.y,
                                                                          note)


@dataclass
class Antenna:
    top: str
    pdk: str
    violations: list = field(default_factory=list)
    log: str = ""

    @property
    def ok(self):
        return not self.violations

    def summary(self):
        if self.ok:
            return "%s on %s: no antenna violations" % (self.top, self.pdk)
        lines = ["%s on %s: %d antenna violations" % (self.top, self.pdk, len(self.violations))]
        lines.extend("  " + v.describe() for v in self.violations[:20])
        if len(self.violations) > 20:
            lines.append("  ... and %d more" % (len(self.violations) - 20))
        return "\n".join(lines)

    def write_rdb(self, path):
        """Each violation's gate and antenna as markers, one category per plane."""
        import klayout.rdb as rdb
        report = rdb.ReportDatabase("Antenna")
        report.description = "Antenna"            # how the marker browser lists it
        cell = report.create_cell(self.top)
        categories = {}
        for v in self.violations:
            name = "antenna on %s (limit %g)" % (v.plane, v.limit)
            if name not in categories:
                categories[name] = report.create_category(name)
            item = report.create_item(cell.rdb_id(), categories[name].rdb_id())
            item.add_value(v.gate)
            item.add_value(v.antenna)
            item.add_value(v.describe())
        report.save(path)
        return path


def parse(log):
    """[Violation] from Magic's antennacheck output (coordinates converted with the logged ANT_SCALE)."""
    m = re.search(r"ANT_SCALE ([\d.eE+-]+)", log)
    if not m:
        raise RuntimeError("Magic antenna check: no scale in the log")
    scale = float(m.group(1))
    out, cur, cell = [], None, ""
    for line in log.splitlines():
        line = line.strip()
        if (c := _CELL.match(line)):
            cell = c.group(1)
        elif (s := _START.match(line)):
            cur = {"plane": s.group(1), "cell": cell}
        elif cur is not None and (r := _RATIO.match(line)):
            cur["ratio"], cur["limit"] = float(r.group(1)), float(r.group(2))
        elif cur is not None and (r := _RECT.match(line)):
            x0, y0, x1, y1 = (int(v) * scale for v in r.groups()[1:])
            cur[r.group(1).lower()] = db.DBox(x0, y0, x1, y1)
            if r.group(1) == "Antenna":
                if {"ratio", "gate", "antenna"} <= cur.keys():
                    out.append(Violation(cur["plane"], cur["ratio"], cur["limit"], cur["gate"], cur["antenna"],
                                         cur["cell"]))
                cur = None
    return out


def layer_of(table, plane):
    """The rule table's layer for Magic's plane name (``locali``, ``metal1``, ``metal1 contact``: the cut above), or
    None."""
    name, _, contact = plane.partition(" ")
    name = "li" if name == "locali" else name
    for metal, cut, _, _ in table.stack:
        if name in (metal, metal.replace("met", "metal")):
            return cut if contact else metal
    return None


def plane_of(table, layer):
    """Magic's plane name for a layer of the rule table: the reverse of ``layer_of``."""
    for metal, cut, _, _ in table.stack:
        plane = "locali" if metal == "li" else metal if metal.startswith("metal") else metal.replace("met", "metal")
        if layer in (metal, cut):
            return plane if layer == metal else plane + " contact"
    return "poly" if layer == table.gate[1] else "poly contact"


def add_gates(found, gds, top, pdk):
    """``found`` (Magic's violations) with those of ``schematic.antennas``: one entry for what both report."""
    from klayout_tools import pdk as rules
    from klayout_tools.schematic import antennas
    table = rules.get(pdk)
    ly = db.Layout()
    ly.read(gds)
    out = list(found)
    for a in antennas.violations(ly, ly.cell(top), table):
        same = [v for v in found if layer_of(table, v.plane) == a.layer and any(g.touches(v.gate) for g in a.gates)]
        for v in same:
            v.by, v.antenna = "both", a.box          # Magic's rectangle is only the last tile it visited
        if not same:
            out.append(Violation(plane_of(table, a.layer), a.ratio, a.limit, a.gates[0], a.box, top, "gates"))
    return out


def job(gds, top, work, pdk="sky130A"):
    """{"cmd", "cwd"}: the Magic run for ``top`` in ``gds`` (for a QProcess; ``check`` runs it here)."""
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    tcl = os.path.join(work, "antenna.tcl")
    with open(tcl, "w") as f:
        f.write(MAGIC_ANTENNA.replace("{gds}", tcl_word(os.path.abspath(gds))).replace("{top}", tcl_word(top))
                .replace("{dir}", tcl_word(work)))
    return {"cmd": ["magic", "-dnull", "-noconsole", "-rcfile", _rc(pdk), tcl], "cwd": work}


def read(log, top, pdk="sky130A", gds=""):
    """The Antenna from a run's output (stdout and stderr: Magic prints the violations on stderr) and, when ``gds``
    is given, from the measurement of every gate in it."""
    line = magic_failure(log)
    if line:
        raise RuntimeError("Magic antenna check did not read %s (%s): Magic reported %r" % (top, gds, line))
    if "ANT_DONE" not in log:
        raise RuntimeError("Magic antenna check did not finish: %s" % log[-500:])
    found = parse(log)
    # Without "antennacheck debug" Magic only leaves feedback markers and prints nothing: a failing layout read
    # as clean. Markers (several per violation) and violations read must agree.
    m = re.search(r"ANT_FEEDBACK (\d+)", log)
    if m is None or (int(m.group(1)) > 0) != bool(found):
        raise RuntimeError("Magic antenna check: %s feedback markers but %d violations read from the log"
                           % (m.group(1) if m else "no count of", len(found)))
    return Antenna(top, pdk, add_gates(found, gds, top, pdk) if gds else found, log)


def check(gds, top, work=None, pdk="sky130A", timeout=3600):
    """An Antenna for ``top`` in ``gds``. ``work``: where Magic writes its .ext files (a temporary directory if
    None)."""
    if work is None:
        with tempfile.TemporaryDirectory(prefix="antenna_") as tmp:
            return check(gds, top, tmp, pdk, timeout)
    j = job(gds, top, work, pdk)
    p = subprocess.run(j["cmd"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                       cwd=j["cwd"])
    return read(p.stdout + "\n" + p.stderr, top, pdk, gds)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Antenna check with Magic (roadmap PLT-6)")
    ap.add_argument("gds")
    ap.add_argument("--top", help="top cell (default: the GDS's only top cell)")
    ap.add_argument("--pdk", default=os.environ.get("PDK", "sky130A"))
    ap.add_argument("--rdb", metavar="FILE.lyrdb", help="write the violations as markers")
    a = ap.parse_args(argv)
    top = a.top
    if top is None:
        ly = db.Layout()
        ly.read(a.gds)
        top = ly.top_cell().name
    res = check(a.gds, top, pdk=a.pdk)
    print(res.summary())
    if a.rdb:
        res.write_rdb(a.rdb)
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(main())
