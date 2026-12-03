#!/usr/bin/env python3
"""A gate-level SPICE netlist of a Verilog module, to simulate an RTL block in ngspice (roadmap SIM-2).

    python3 tools/sim/verilog_gates.py designs/rtl_box/sky130A/thermometer.v thermometer \
        --ports 'clk,thermometer_in[14:0],code[3:0],VPWR,VGND' -o designs/rtl_box/sky130A/thermometer_gl.spice

Yosys synthesises the module to sky130_fd_sc_hd cells (the library LibreLane hardens with, but without its
timing-driven sizing, buffering or clock tree, so this is the same logic and not the hardened netlist); the
cells' transistor-level SPICE comes from the PDK. The output is a ``.subckt`` with the ports in the order
given, ending in the supply pins, so it replaces the empty block in the LVS netlist for simulation. Include the
cell library (``libs.ref/sky130_fd_sc_hd/spice/sky130_fd_sc_hd.spice``) next to it.
"""

import argparse
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
LIB = "sky130_fd_sc_hd__tt_025C_1v80.lib"


def expand(ports):
    """``clk,d[2:0],VPWR`` as the list of bit names: ``clk``, ``d[2]``, ``d[1]``, ``d[0]``, ``VPWR``."""
    out = []
    for p in ports.split(","):
        m = re.fullmatch(r"(\w+)\[(\d+):(\d+)\]", p.strip())
        if m:
            a, b = int(m.group(2)), int(m.group(3))
            step = -1 if a >= b else 1
            out += ["%s[%d]" % (m.group(1), i) for i in range(a, b + step, step)]
        else:
            out.append(p.strip())
    return out


def synthesize(verilog, top, work, pdk="sky130A"):
    """Run yosys on ``verilog``; returns the gate-level Verilog text."""
    gz = os.path.join(PDK_ROOT, pdk, "libs.ref", "sky130_fd_sc_hd", "lib", LIB + ".gz")
    lib = os.path.join(work, LIB)
    with gzip.open(gz, "rb") as f, open(lib, "wb") as g:
        shutil.copyfileobj(f, g)
    out = os.path.join(work, top + "_gl.v")
    script = "\n".join([
        "read_verilog -sv %s" % os.path.abspath(verilog),
        "synth -top %s -flatten" % top,
        "dfflegalize -cell $_DFF_P_ x",
        "dfflibmap -liberty %s" % lib,
        "abc -liberty %s" % lib,
        "hilomap -singleton -hicell sky130_fd_sc_hd__conb_1 HI -locell sky130_fd_sc_hd__conb_1 LO",
        "opt_clean -purge",
        "write_verilog -noattr -noexpr -nohex -nodec %s" % out,
    ])
    ys = os.path.join(work, "synth.ys")
    with open(ys, "w") as f:
        f.write(script + "\n")
    p = subprocess.run(["yosys", "-q", "-l", os.path.join(work, "yosys.log"), ys], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError("yosys failed: " + (p.stdout + p.stderr)[-1500:])
    with open(out) as f:
        return f.read()


def cell_pins(spice_text):
    """``{cell: [pins]}`` from the standard-cell SPICE library's ``.subckt`` lines."""
    pins = {}
    for m in re.finditer(r"^\.subckt\s+(\S+)\s+(.*)$", spice_text, re.M | re.I):
        pins[m.group(1)] = m.group(2).split()
    return pins


def _net(name):
    return name.strip().lstrip("\\").strip()


def parse(netlist):
    """(cells, aliases) of a yosys structural netlist: cells are (cell, name, {pin: net}), aliases the
    ``assign a = b;`` pairs."""
    text = re.sub(r"/\*.*?\*/", "", netlist, flags=re.S)
    text = re.sub(r"//.*", "", text)
    aliases = dict(re.findall(r"assign\s+(.+?)\s*=\s*(.+?)\s*;", text))
    cells = []
    for m in re.finditer(r"^\s*(sky130_fd_sc_hd__\w+)\s+(\S+)\s*\((.*?)\);", text, re.M | re.S):
        conns = {pin: _net(net) for pin, net in re.findall(r"\.(\w+)\(\s*(.*?)\s*\)", m.group(3), re.S)}
        cells.append((m.group(1), _net(m.group(2)), conns))
    return cells, {_net(k): _net(v) for k, v in aliases.items()}


def to_spice(top, ports, cells, aliases, pins, supply=("VPWR", "VGND")):
    """The ``.subckt``: one ``X`` line per cell, supplies and wells tied to ``supply``."""
    def canon(n):
        seen = set()
        while n in aliases and n not in seen:
            seen.add(n)
            n = aliases[n]
        return n
    # ``assign port = net;``: the cells drive the net under the port's name, or, where the net is another port
    # (or already named after one), a 0 V source joins the two
    rename, ties = {}, []
    for lhs in aliases:
        if lhs in ports:
            r = canon(lhs)
            if r not in ports and r not in rename:
                rename[r] = lhs
            else:
                ties.append((lhs, r))
    lines = [".subckt %s %s" % (top, " ".join(ports))]
    for k, (a, b) in enumerate(ties):
        b = rename.get(b, b)
        if a != b:
            lines.append("Vtie%d %s %s 0" % (k, a, b))
    for cell, name, conns in cells:
        if cell not in pins:
            raise ValueError("%s is not in the cell library's SPICE" % cell)
        nets = []
        for pin in pins[cell]:
            if pin in ("VPWR", "VPB"):
                nets.append(supply[0])
            elif pin in ("VGND", "VNB"):
                nets.append(supply[1])
            elif pin in conns:
                n = canon(conns[pin])
                nets.append(rename.get(n, n))
            else:
                nets.append("nc_%s_%s" % (re.sub(r"\W", "_", name), pin))     # an unused output
        lines.append("X%s %s %s" % (re.sub(r"\W", "_", name), " ".join(nets), cell))
    lines.append(".ends")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("verilog")
    ap.add_argument("top")
    ap.add_argument("--ports", required=True, help="port bits in order, ending with the supply pins (VPWR,VGND)")
    ap.add_argument("--pdk", default="sky130A")
    ap.add_argument("--subckt", help="name of the .subckt (default: the module name)")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args(argv)
    ports = expand(a.ports)
    with tempfile.TemporaryDirectory(prefix="gates_") as work:
        netlist = synthesize(a.verilog, a.top, work, a.pdk)
    lib = os.path.join(PDK_ROOT, a.pdk, "libs.ref", "sky130_fd_sc_hd", "spice", "sky130_fd_sc_hd.spice")
    with open(lib) as f:
        pins = cell_pins(f.read())
    cells, aliases = parse(netlist)
    body = to_spice(a.subckt or a.top, ports, cells, aliases, pins, supply=(ports[-2], ports[-1]))
    header = ("* Gate-level netlist of %s (yosys, sky130_fd_sc_hd), for simulation (roadmap SIM-2).\n"
              "* tools/sim/verilog_gates.py %s %s; include %s\n"
              % (a.top, os.path.basename(a.verilog), a.top, "sky130_fd_sc_hd.spice"))
    with open(a.output, "w") as f:
        f.write(header + body)
    print("%s: %d cells" % (a.output, len(cells)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
