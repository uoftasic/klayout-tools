"""sdl on an open layout: the steps behind Tools > Schematic-driven layout,
free of any GUI so they run (and are tested) headless.

A layout's link to its schematic is the sidecar next to the layout file
(``<layout>.sdl.json``). ``Session`` keeps it per layout object while the
layout is open, so an unsaved layout can be imported into and checked; the
sidecar is written when the layout has a file name.

    s = Session()
    rep = s.import_netlist(layout, cell, "ota5t.spice", path="ota5t.gds", technology="sky130A")
    res = s.check(layout, cell)                 # sdl.check.Result
    rep = s.update(layout, cell, "ota5t.spice") # ECO: placement kept, the report says what changed
"""

import os

import pdk_rules

from . import check as chk
from . import importer

# KLayout technology names of the PDKs (the .lyt <name>) -> pdk_rules names
TECH_ALIASES = {"sky130A": "sky130A", "sky130": "sky130A", "gf180mcuD": "gf180mcuD", "gf180mcu": "gf180mcuD"}


def pdk_for(technology=None):
    """The pdk_rules PDK of a KLayout technology name, else $PDK; None if neither is one sdl knows."""
    for name in (technology, os.environ.get("PDK")):
        p = TECH_ALIASES.get(name or "")
        if p in pdk_rules.NAMES:
            return p
    return None


class Session:
    def __init__(self):
        # id(layout) -> {"sidecar": dict, "path": sidecar path or None, "layout": layout path or None, "pdk": str}
        self.links = {}

    # -- the link ---------------------------------------------------------------------------------------
    def link(self, layout, layout_path=None):
        """The layout's link, loading ``<layout_path>.sdl.json`` the first time; None when there is none."""
        got = self.links.get(id(layout))
        if got is None and layout_path:
            sc = importer.sidecar_path(layout_path)
            if os.path.isfile(sc):
                data = importer.read_sidecar(sc)
                got = self.links[id(layout)] = {"sidecar": data, "path": sc, "layout": layout_path,
                                                "pdk": data.get("pdk")}
        return got

    def _store(self, layout, data, layout_path, pdk):
        sc = importer.sidecar_path(layout_path) if layout_path else None
        if sc:
            importer.write_sidecar(data, sc)
        self.links[id(layout)] = {"sidecar": data, "path": sc, "layout": layout_path, "pdk": pdk}

    def save(self, layout, layout_path):
        """Write the link next to ``layout_path`` (after a Save As); returns the sidecar path."""
        ln = self.links.get(id(layout))
        if ln is None:
            return None
        sc = importer.sidecar_path(layout_path)
        importer.write_sidecar(ln["sidecar"], sc)
        ln["path"], ln["layout"] = sc, layout_path
        return sc

    # -- the steps --------------------------------------------------------------------------------------
    def import_netlist(self, layout, cell, netlist_path, path=None, technology=None, pdk=None):
        """Place a schematic's devices into ``cell`` (parked; instances already linked are updated) and
        link the layout to it. Returns the import report."""
        pdk = pdk or pdk_for(technology)
        if pdk is None:
            raise ValueError("no PDK for technology %r: open a sky130A or gf180mcuD layout, or set $PDK" % technology)
        report, data = importer.import_file(layout, cell, netlist_path, pdk)
        self._store(layout, data, path, pdk)
        return report

    def check(self, layout, cell, path=None):
        """Opens, shorts and floating terminals of ``cell`` against its schematic (sdl.check.Result)."""
        ln = self._need(layout, path)
        return chk.check(layout, cell, ln["sidecar"], pdk_rules.get(ln["pdk"]))

    def update(self, layout, cell, netlist_path=None, path=None):
        """ECO: re-import the schematic (by default the one the link names) onto the placed layout."""
        ln = self._need(layout, path)
        netlist_path = netlist_path or self.schematic(layout, path)
        report, data = importer.eco(layout, cell, ln["sidecar"], netlist_path, ln["pdk"])
        self._store(layout, data, ln.get("layout") or path, ln["pdk"])
        return report

    def schematic(self, layout, path=None):
        """The absolute path of the linked schematic netlist, or None."""
        ln = self.link(layout, path)
        src = (ln or {}).get("sidecar", {}).get("source") or {}
        p = src.get("path")
        if not p:
            return None
        if not os.path.isabs(p) and ln.get("path"):
            p = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(ln["path"])), p))
        return p

    def _need(self, layout, path):
        ln = self.link(layout, path)
        if ln is None:
            raise LookupError("this layout has no schematic link: import a netlist first (no %s)"
                              % (importer.sidecar_path(path) if path else "sidecar"))
        return ln


def report_text(rep):
    """One line per kind of change of an import or ECO report."""
    lines = []
    for key in ("added", "updated", "removed", "unchanged"):
        if rep.get(key):
            lines.append("%s: %s" % (key, ", ".join(rep[key])))
    if rep.get("renamed"):
        lines.append("renamed nets: " + ", ".join("%s -> %s" % kv for kv in sorted(rep["renamed"].items())))
    if rep.get("rewired"):
        lines.append("rewired: " + ", ".join("%s.%s %s -> %s" % r for r in rep["rewired"]))
    if rep.get("changed_params"):
        lines.append("parameters: " + "; ".join(
            "%s %s" % (n, ", ".join("%s %g -> %g" % (k, a, b) for k, (a, b) in sorted(ch.items())))
            for n, ch in sorted(rep["changed_params"].items())))
    if rep.get("unmapped"):
        lines.append("not placed (no device map entry): " + ", ".join(rep["unmapped"]))
    return "\n".join(lines) or "nothing changed"
