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

The schematic may be xschem's ``.sch`` itself: it is netlisted by xschem
(``sdl.xschem``) into ``<layout>.sdl/`` (a temporary folder while the layout
has no file), on import and on every update. ``stale`` says whether the
linked schematic changed since.
"""

import os
import stat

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
    """The links of the open layouts, per cell: a top and the block cells it places each have their own
    schematic, import, check and update (``importer.read_link``)."""

    def __init__(self):
        # id(layout) -> {"cells": {cell name: sidecar}, "path": sidecar path or None, "layout": layout path or None,
        #                "pdk": str}
        self.links = {}
        self._source_digest = None

    # -- the link ---------------------------------------------------------------------------------------
    def _load(self, layout, layout_path):
        got = self.links.get(id(layout))
        if got is None and layout_path:
            sc = importer.sidecar_path(layout_path)
            if os.path.isfile(sc):
                cells = importer.read_link(sc)
                pdk = next(iter(cells.values())).get("pdk") if cells else None
                got = self.links[id(layout)] = {"cells": cells, "path": sc, "layout": layout_path, "pdk": pdk}
        return got

    def link(self, layout, layout_path=None, cell=None):
        """The link of ``cell`` (a Cell or a name; default: the link's top): {"sidecar", "pdk", "path", "layout",
        "cells"}, loading ``<layout_path>.sdl.json`` the first time; None when that cell has no link."""
        got = self._load(layout, layout_path)
        if got is None:
            return None
        name = cell if isinstance(cell, str) else (cell.name if cell is not None else
                                                   importer.default_cell(got["cells"]))
        data = got["cells"].get(name)
        if data is None:
            return None
        return dict(got, sidecar=data, pdk=data.get("pdk") or got["pdk"], cell=name)

    def _store(self, layout, cell_name, data, layout_path, pdk):
        got = self._load(layout, layout_path) or {"cells": {}, "path": None, "layout": layout_path, "pdk": pdk}
        got["cells"][cell_name] = data
        got["pdk"] = got["pdk"] or pdk
        got["layout"] = got["layout"] or layout_path
        got["path"] = importer.sidecar_path(got["layout"]) if got["layout"] else None
        self.links[id(layout)] = got
        if got["path"]:
            importer.write_link(got["cells"], got["path"])

    def save(self, layout, layout_path):
        """Write the link next to ``layout_path`` (after a Save As); returns the sidecar path."""
        got = self.links.get(id(layout))
        if got is None:
            return None
        sc = importer.sidecar_path(layout_path)
        importer.write_link(got["cells"], sc)
        got["path"], got["layout"] = sc, layout_path
        return sc

    def blocks(self, layout, cell, layout_path=None):
        """{cell name: sidecar} of the layout's other linked cells: the blocks ``cell`` can place."""
        got = self._load(layout, layout_path)
        name = cell if isinstance(cell, str) else cell.name
        return {n: sc for n, sc in (got or {}).get("cells", {}).items() if n != name and layout.has_cell(n)}

    @staticmethod
    def work_dir(path):
        """Where xschem's netlists go: ``<layout>.sdl/``, or None (a temporary folder) for an unsaved layout."""
        return path + ".sdl" if path else None

    def stale(self, layout, path=None, cell=None):
        """True when the source differs from the imported file, or None when freshness is unavailable."""
        p = self.schematic(layout, path, cell)
        ln = self.link(layout, path, cell)
        want = ((ln or {}).get("sidecar", {}).get("source") or {}).get("sha256")
        if not p or not want:
            return None
        try:
            info = os.stat(p)
            if not stat.S_ISREG(info.st_mode):
                return None
            signature = (p, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            # The sidebar polls this while visible. Reuse the digest until the source changes.
            if self._source_digest is None or self._source_digest[0] != signature:
                self._source_digest = (signature, importer.file_hash(p))
        except OSError:
            return None
        return self._source_digest[1] != want

    # -- the steps --------------------------------------------------------------------------------------
    def import_netlist(self, layout, cell, netlist_path, path=None, technology=None, pdk=None, flatten=()):
        """Place a schematic's devices into ``cell`` (parked; instances already linked are updated) and link
        ``cell`` to it. Instances of the layout's other linked cells (blocks) are placed as those cells unless
        their path is in ``flatten``. Returns the import report."""
        got = self._load(layout, path)
        pdk = pdk or (got or {}).get("pdk") or pdk_for(technology)
        if pdk is None:
            raise ValueError("no PDK for technology %r: open a sky130A or gf180mcuD layout, or set $PDK" % technology)
        report, data = importer.import_file(layout, cell, netlist_path, pdk, work=self.work_dir(path),
                                            blocks=self.blocks(layout, cell, path), flatten=flatten)
        self._store(layout, cell.name, data, path, pdk)
        return report

    def check(self, layout, cell, path=None):
        """Opens, shorts and floating terminals of ``cell`` against its schematic (sdl.check.Result)."""
        ln = self._need(layout, path, cell)
        return chk.check(layout, cell, ln["sidecar"], pdk_rules.get(ln["pdk"]))

    def update(self, layout, cell, netlist_path=None, path=None, flatten=()):
        """ECO: re-import the schematic (by default the one the link names) onto the placed layout."""
        ln = self._need(layout, path, cell)
        netlist_path = netlist_path or self.schematic(layout, path, cell)
        report, data = importer.eco(layout, cell, ln["sidecar"], netlist_path, ln["pdk"],
                                    work=self.work_dir(ln.get("layout") or path),
                                    blocks=self.blocks(layout, cell, path), flatten=flatten)
        self._store(layout, cell.name, data, ln.get("layout") or path, ln["pdk"])
        return report

    def make_block(self, layout, cell, room, path=None):
        """Room ``room`` of ``cell`` made into a block cell (``rooms.make_block``): the block imported on its own
        from the cell's schematic, its devices and wires moved into the new cell, its ports labelled there, every
        room of the block with the same parameters replaced by an instance of it. Both links are stored. Returns
        the report of ``rooms.make_block``."""
        from . import rooms
        ln = self._need(layout, path, cell)
        sc, pdk = ln["sidecar"], ln["pdk"]
        if "rtl" in sc["instances"].get(room, {}):
            raise ValueError("Use Harden RTL Block for this room")
        block = rooms.read(layout, cell)[room]["block"]
        source = self.schematic(layout, path, cell)
        circuit, spice = importer._read(source, pdk, block, self.work_dir(ln.get("layout") or path))
        want, unmapped = importer.plan(circuit, pdk, source=source)
        if unmapped:
            raise ValueError("block %s: devices not mapped: %s" % (block, ", ".join(unmapped)))
        block_sc = importer.sidecar(circuit, want, pdk, source, None, spice)
        block_sc["top"] = block
        table = pdk_rules.get(pdk)
        rep = rooms.make_block(layout, cell, sc, table, room, block_sc)
        try:                                  # the block's pins, for the parent's check and router
            import route
            route.label_ports(route.Router(layout, layout.cell(block), table),
                              route.net_terminals(layout, layout.cell(block), block_sc, table), block_sc["ports"])
        except ImportError:
            pass
        self._store(layout, block, block_sc, ln.get("layout") or path, pdk)
        self._store(layout, cell.name, sc, ln.get("layout") or path, pdk)
        return rep

    def schematic(self, layout, path=None, cell=None):
        """The absolute path of the linked schematic (netlist or xschem .sch), or None."""
        ln = self.link(layout, path, cell)
        src = (ln or {}).get("sidecar", {}).get("source") or {}
        p = src.get("path")
        if not p:
            return None
        if not os.path.isabs(p) and ln.get("path"):
            p = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(ln["path"])), p))
        return p

    def _need(self, layout, path, cell=None):
        ln = self.link(layout, path, cell)
        if ln is None:
            raise LookupError("this cell has no schematic link: import a schematic into it first (no %s)"
                              % (importer.sidecar_path(path) if path else "sidecar"))
        return ln


def report_text(rep):
    """One line per kind of change of an import or ECO report."""
    lines = []
    for key in ("added", "updated", "removed", "unchanged"):
        if rep.get(key):
            lines.append("%s: %s" % (key, ", ".join(rep[key])))
    if rep.get("renamed_instances"):
        lines.append("renamed instances (placement kept): " + ", ".join(
            "%s -> %s" % kv for kv in sorted(rep["renamed_instances"].items())))
    if rep.get("renamed"):
        lines.append("renamed nets: " + ", ".join("%s -> %s" % kv for kv in sorted(rep["renamed"].items())))
    if rep.get("rewired"):
        lines.append("rewired: " + ", ".join("%s.%s %s -> %s" % r for r in rep["rewired"]))
    if rep.get("changed_params"):
        lines.append("parameters: " + "; ".join(
            "%s %s" % (n, ", ".join("%s %g -> %g" % (k, a, b) for k, (a, b) in sorted(ch.items())))
            for n, ch in sorted(rep["changed_params"].items())))
    if rep.get("kept"):
        lines.append("blocks placed as cells: " + ", ".join("%s (%s)" % kv for kv in sorted(rep["kept"].items())))
    if rep.get("flattened_blocks"):
        lines.append("blocks flattened: " + "; ".join("%s: %s" % kv for kv in sorted(rep["flattened_blocks"].items())))
    if rep.get("unlabelled"):
        lines.append("block ports without a label (Label ports in the block's cell): " + "; ".join(
            "%s: %s" % (c, ", ".join(p)) for c, p in sorted(rep["unlabelled"].items())))
    if rep.get("block_ports_changed"):
        lines.append("blocks whose ports changed: " + ", ".join(rep["block_ports_changed"]))
    for path, (added, removed, redirected) in rep.get("rtl_ports_changed", {}).items():
        lines.append("RTL ports changed for %s (added: %s, removed: %s, direction changed: %s)" %
                     (path, ", ".join(added) or "none", ", ".join(removed) or "none",
                      ", ".join(redirected) or "none"))
    if rep.get("unmapped"):
        lines.append("not placed (no device map entry): " + ", ".join(rep["unmapped"]))
    return "\n".join(lines) or "nothing changed"
