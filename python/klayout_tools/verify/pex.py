"""Parasitic extraction with kpex (KLayout-PEX), roadmap VER-5.

kpex runs its own KLayout LVS for the connectivity, then its 2.5D engine: resistance networks (li to met5, vias,
contacts) and ground and coupling capacitance, written as a SPICE subcircuit with the cell's ports. ``job`` gives
the command (run it in a background process, as the GUI does), ``read`` the result kpex wrote, ``run`` does both.

``Netlist`` reads the extracted SPICE: its devices, resistors and capacitors, and answers the questions the power
and matching tools ask of it:

* ``net_capacitance``: each net's total capacitance, to ground and to every other net (fF);
* ``port_resistance``: the resistance from a port to the devices on that net, with equal current into each device
  terminal on it (the power-equivalent resistance, ``sum I_k V_k / I^2``). That is how ``power.analysis.ron`` and
  ``power.finger.ron_metal`` define a FET's metal and contact resistance, so the two can be compared.

    from klayout_tools.verify import pex
    res = pex.run(gds, "FINGER", work, "sky130A", schematic=spice, mode="RC")
    net = pex.Netlist(res["netlist"])
    net.port_resistance("S")                     # ohm
    net.net_capacitance()["G"]["total"]          # fF

Modes: "RC" (resistance and coupling capacitance), "CC" (coupling capacitance, one node per net), "C" (capacitance
to ground only, one node per net). The results go to ``work``; the netlist is also copied to
``<work>/<cell>_<mode>.spice``.
"""

import json
import os
import re
import shutil
import subprocess

MODES = ("RC", "CC", "C", "R")
PDKS = ("sky130A", "gf180mcuD", "ihp-sg13g2")
SUBSTRATE = {"sky130A": "sky130_gnd", "gf180mcuD": "gf180mcu_gnd", "ihp-sg13g2": "sg13g2_gnd"}
RESULT = "kpex_result.json"


def available():
    """Whether the kpex command is installed."""
    return shutil.which("kpex") is not None


def netlist_path(work, cell, mode):
    return os.path.join(work, "%s_%s.spice" % (cell, mode))


def _deck_threads():
    from klayout_tools.verify.signoff import deck_threads
    return deck_threads(min(8, os.cpu_count() or 1))


def job(gds, cell, work, pdk="sky130A", schematic=None, mode="RC", threads=None, reduce=None, extra=()):
    """{"cmd": [argv], "cwd", "env", "result", "netlist"} for a kpex 2.5D run of ``cell`` in ``gds``.

    ``schematic`` (SPICE): kpex then follows its port order and device names and checks device totals and pins.
    ``reduce``: None, "floating" or "ticer" (RC and R modes): a smaller netlist for simulation."""
    if mode not in MODES:
        raise ValueError("kpex mode must be one of %s, not %r" % (", ".join(MODES), mode))
    if pdk not in PDKS:
        raise ValueError("kpex has no technology for %s" % pdk)
    work = os.path.abspath(work)            # kpex runs in it: every path given to it must be absolute
    os.makedirs(work, exist_ok=True)
    result = os.path.join(work, RESULT)
    out = netlist_path(work, cell, mode)
    for stale in (result, out):
        if os.path.exists(stale):
            os.remove(stale)
    cmd = ["kpex", "extract", "--pdk", pdk, "--gds", os.path.abspath(gds), "--cell", cell, "--2.5D",
           "--mode", mode, "--out-dir", os.path.join(work, "run"), "--out-result", result,
           "--out-netlist", out, "--threads", str(threads or _deck_threads())]
    if schematic:
        cmd += ["--schematic", os.path.abspath(schematic)]
    if reduce:
        cmd += ["--reduce", reduce]
    cmd += list(extra)
    env = dict(os.environ)
    env.setdefault("PDK_ROOT", "/foss/pdks")
    env["PDK"] = pdk
    return {"cmd": cmd, "cwd": work, "env": env, "result": result, "netlist": out, "cell": cell, "mode": mode,
            "pdk": pdk}


def read(result):
    """What kpex reported: {"ok", "stage", "netlist", "ports", "warnings", "errors", "problems", "report",
    "log", "run_dir"}. ``ok`` is false when kpex stopped or wrote no netlist."""
    if not os.path.isfile(result):
        return {"ok": False, "stage": None, "netlist": None, "ports": [], "warnings": [],
                "errors": ["kpex wrote no result file (%s)" % result], "problems": [], "report": None,
                "log": None, "run_dir": None}
    with open(result) as f:
        data = json.load(f)
    files = data.get("files") or []
    netlists = [f for f in files if f.get("kind") == "netlist"]
    pick = next((f for f in netlists if f.get("reduced")), netlists[0] if netlists else None)
    first = lambda kind: next((f["path"] for f in files if f.get("kind") == kind), None)  # noqa: E731
    return {"ok": data.get("exit_code") == 0 and pick is not None, "stage": data.get("stage"),
            "netlist": pick["path"] if pick else None, "ports": list(pick.get("ports") or []) if pick else [],
            "warnings": list(data.get("warnings") or []), "errors": list(data.get("errors") or []),
            "problems": list(data.get("check_problems") or []), "report": first("report"), "log": first("log"),
            "run_dir": data.get("run_dir")}


def run(gds, cell, work, pdk="sky130A", schematic=None, mode="RC", timeout=3600, **kw):
    """Run kpex and return ``read``'s dict, plus "output" (the tail of kpex's console output). Raises
    RuntimeError when kpex is not installed or did not finish."""
    if not available():
        raise RuntimeError("kpex is not installed (pip install klayout-pex)")
    j = job(gds, cell, work, pdk, schematic, mode, **kw)
    p = subprocess.run(j["cmd"], cwd=j["cwd"], env=j["env"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       timeout=timeout)
    res = read(j["result"])
    res["output"] = p.stdout.decode(errors="replace")[-3000:]
    if not res["ok"]:
        raise RuntimeError("kpex failed at %s: %s" % (res["stage"], "; ".join(res["errors"]) or res["output"][-800:]))
    if os.path.isfile(j["netlist"]):
        res["netlist"] = j["netlist"]
    return res


# -- the extracted netlist ---------------------------------------------------------------------------------
_UNITS = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15,
          "a": 1e-18}
_NUMBER = re.compile(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(meg|[tgkmunpfa])?", re.I)
_NODE = re.compile(r"^(.*?)\.(?:\$\d+|P\d+)\.[A-Za-z0-9_]+$")


def value(text):
    """A SPICE number ("0.0043f", "1.2k", "25.6") as a float."""
    m = _NUMBER.match(text.strip())
    if not m:
        raise ValueError("not a SPICE number: %r" % text)
    return float(m.group(1)) * _UNITS.get((m.group(2) or "").lower(), 1.0)


def net_of(node):
    """The net a node of the extracted network belongs to: "S.$12.met1" -> "S", "S" -> "S"."""
    node = node.replace("\\", "")
    m = _NODE.match(node)
    return m.group(1) if m else node


class Netlist:
    """The top subcircuit of an extracted SPICE netlist: ``ports``, ``devices`` [(name, [nodes], model,
    {param: value})], ``resistors`` [(a, b, ohm)] and ``capacitors`` [(a, b, F)]."""

    def __init__(self, path=None, text=None):
        if text is None:
            with open(path) as f:
                text = f.read()
        self.name, self.ports = None, []
        self.devices, self.resistors, self.capacitors = [], [], []
        lines = []
        for raw in text.splitlines():
            if raw.startswith("+") and lines:
                lines[-1] += " " + raw[1:]
            elif raw.strip() and not raw.startswith("*"):
                lines.append(raw)
        for line in lines:
            words = line.split()
            head = words[0].lower()
            if head == ".subckt" and self.name is None:
                self.name, self.ports = words[1], [w.replace("\\", "") for w in words[2:]]
            elif head.startswith(".ends"):
                break
            elif head.startswith("r") and len(words) >= 4:
                self.resistors.append((words[1].replace("\\", ""), words[2].replace("\\", ""), value(words[3])))
            elif head.startswith("c") and len(words) >= 4:
                self.capacitors.append((words[1].replace("\\", ""), words[2].replace("\\", ""), value(words[3])))
            elif head.startswith("x") or head.startswith("m"):
                params = {}
                nodes = []
                for w in words[1:]:
                    if "=" in w:
                        k, _, v = w.partition("=")
                        try:
                            params[k.lower()] = value(v)
                        except ValueError:
                            params[k.lower()] = v
                    else:
                        nodes.append(w.replace("\\", ""))
                self.devices.append((words[0], nodes[:-1], nodes[-1] if nodes else None, params))

    def nets(self):
        """The nets, each with its nodes."""
        out = {}
        for a, b, _ in self.resistors:
            out.setdefault(net_of(a), set()).add(a)
            out.setdefault(net_of(b), set()).add(b)
        for _, nodes, _, _ in self.devices:
            for n in nodes:
                out.setdefault(net_of(n), set()).add(n)
        for a, b, _ in self.capacitors:
            out.setdefault(net_of(a), set()).add(a)
            out.setdefault(net_of(b), set()).add(b)
        return out

    def net_capacitance(self, substrate=None):
        """{net: {"ground": fF, "coupling": {other net: fF}, "total": fF}}. Capacitance to the substrate node
        (``substrate``, by default any port named like ``*_gnd``) counts as ground; a capacitor within a net
        is left out."""
        subs = ({substrate} if substrate else {p for p in self.ports if p.endswith("_gnd")}) | {"0"}
        out = {}

        def entry(net):
            return out.setdefault(net, {"ground": 0.0, "coupling": {}, "total": 0.0})
        for a, b, c in self.capacitors:
            na, nb = net_of(a), net_of(b)
            if na == nb:
                continue
            ff = c * 1e15
            for x, y in ((na, nb), (nb, na)):
                if x in subs:
                    continue
                e = entry(x)
                if y in subs:
                    e["ground"] += ff
                else:
                    e["coupling"][y] = e["coupling"].get(y, 0.0) + ff
                e["total"] += ff
        return out

    def terminals(self, net, bulk=False):
        """The device-terminal nodes on ``net``, one entry per device terminal (so a node two devices share is
        listed twice). A MOS bulk (the fourth node) counts only with ``bulk``: it carries no channel current.
        (kpex writes a symmetric MOS's diffusions in either order, so drain and source are not told apart.)"""
        out = []
        for _, nodes, model, _ in self.devices:
            mos = len(nodes) == 4 and "fet" in (model or "").lower()
            for i, n in enumerate(nodes):
                if net_of(n) == net and (bulk or not (mos and i == 3)):
                    out.append(n)
        return out

    def port_resistance(self, port, weights=None):
        """Resistance (ohm) from ``port`` to the device terminals on its net: the port node is held at 0 V, each
        terminal node takes an equal share of 1 A (or ``weights``: {node: share}), and the result is the
        power-equivalent ``sum I_k V_k / I^2``. Bulk terminals do not count (``terminals``). Needs numpy and
        scipy."""
        import numpy as np
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import spsolve
        net = net_of(port)
        nodes = sorted(self.nets().get(net, ()))
        if port not in nodes:
            raise ValueError("port %s is not a node of the netlist" % port)
        if weights is None:
            taps = self.terminals(net)
            if not taps:
                raise ValueError("no device terminal on %s" % net)
            weights = {}
            for n in taps:
                weights[n] = weights.get(n, 0.0) + 1.0 / len(taps)
        index = {n: i for i, n in enumerate(n for n in nodes if n != port)}
        rows, cols, vals = [], [], []
        for a, b, r in self.resistors:
            if net_of(a) != net or r <= 0:
                continue
            g = 1.0 / r
            ia, ib = index.get(a), index.get(b)
            for i, j, v in ((ia, ia, g), (ib, ib, g), (ia, ib, -g), (ib, ia, -g)):
                if i is not None and j is not None:
                    rows.append(i)
                    cols.append(j)
                    vals.append(v)
        n = len(index)
        if n == 0:
            return 0.0
        G = coo_matrix((vals, (rows, cols)), shape=(n, n)).tocsr()
        I = np.zeros(n)
        for node, share in weights.items():
            if node != port:
                I[index[node]] += share
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")         # a terminal cut off from the port: singular, found below
            V = spsolve(G, I)
        if not np.all(np.isfinite(V)):
            raise ValueError("a terminal on %s is not connected to port %s through resistors" % (net, port))
        return float(np.dot(I, V)) / sum(weights.values()) ** 2

    def summary(self):
        """{"ports", "devices", "resistors", "capacitors", "nets": {net: {"C_fF", "R_count"}}}."""
        caps = self.net_capacitance()
        rcount = {}
        for a, _, _ in self.resistors:
            rcount[net_of(a)] = rcount.get(net_of(a), 0) + 1
        nets = {n: {"C_fF": caps.get(n, {}).get("total", 0.0), "R_count": rcount.get(n, 0)}
                for n in set(caps) | set(rcount)}
        return {"ports": self.ports, "devices": len(self.devices), "resistors": len(self.resistors),
                "capacitors": len(self.capacitors), "nets": nets}


def mismatch(netlist, a, b):
    """How two nets that should match differ: {"C": (C_a, C_b, relative), "R": (R_a, R_b, relative)} (fF, ohm;
    relative = (b - a) / mean), "R" only when the netlist has resistors and both nets are ports."""
    net = netlist if isinstance(netlist, Netlist) else Netlist(netlist)
    caps = net.net_capacitance()

    def rel(x, y):
        return (y - x) / ((x + y) / 2) if x + y else 0.0
    ca, cb = caps.get(a, {}).get("total", 0.0), caps.get(b, {}).get("total", 0.0)
    out = {"C": (ca, cb, rel(ca, cb))}
    if net.resistors and a in net.ports and b in net.ports:
        ra, rb = net.port_resistance(a), net.port_resistance(b)
        out["R"] = (ra, rb, rel(ra, rb))
    return out


def report(netlist, ports=None, pairs=()):
    """Text: per net, total C (ground and the three largest couplings); for each port the resistance to the
    device terminals on its net; for each pair of nets in ``pairs`` that should match, how they differ."""
    net = netlist if isinstance(netlist, Netlist) else Netlist(netlist)
    caps = net.net_capacitance()
    lines = ["%s: %d devices, %d resistors, %d capacitors" % (net.name, len(net.devices), len(net.resistors),
                                                              len(net.capacitors))]
    for name in sorted(caps, key=lambda n: (n not in net.ports, n)):
        c = caps[name]
        big = sorted(c["coupling"].items(), key=lambda kv: -kv[1])[:3]
        lines.append("  %-16s C %9.3f fF  (ground %.3f%s)" % (
            name, c["total"], c["ground"], "".join(", %s %.3f" % kv for kv in big)))
    if net.resistors:
        for port in ports or [p for p in net.ports if not p.endswith("_gnd")]:
            try:
                r = net.port_resistance(port)
            except (ValueError, ImportError) as e:
                lines.append("  R %-14s —  (%s)" % (port, e))
                continue
            lines.append("  R %-14s %9.4f ohm to its %d device terminals" % (port, r, len(net.terminals(port))))
    for a, b in pairs:
        m = mismatch(net, a, b)
        text = "  %s / %s: C %.3f / %.3f fF (%+.1f%%)" % (a, b, m["C"][0], m["C"][1], 100 * m["C"][2])
        if "R" in m:
            text += ", R %.3f / %.3f ohm (%+.1f%%)" % (m["R"][0], m["R"][1], 100 * m["R"][2])
        lines.append(text)
    return "\n".join(lines)
