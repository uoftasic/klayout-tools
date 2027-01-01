"""sdl on an open layout: the steps behind klayout-tools > Schematic,
free of any GUI so they run (and are tested) headless.

A layout's link to its schematic is the sidecar next to the layout file
(``<layout>.kt.json``). ``Session`` keeps it per layout object while the
layout is open, so an unsaved layout can be imported into and checked; the
sidecar is written when the layout has a file name.

    s = Session()
    rep = s.import_netlist(layout, cell, "ota5t.spice", path="ota5t.gds", technology="sky130A")
    res = s.check(layout, cell)                 # sdl.check.Result
    rep = s.update(layout, cell, "ota5t.spice") # ECO: placement kept, the report says what changed

The schematic may be xschem's ``.sch`` itself: it is netlisted by xschem
(``sdl.xschem``) into ``<layout>.kt/`` (a temporary folder while the layout
has no file), on import and on every update. ``stale`` says whether the
linked schematic changed since.
"""

import os
import stat

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import limits, overlay_store
from klayout_tools.core import pdk as core_pdk
from klayout_tools.core import sidecar

from . import check as chk
from . import constraints
from . import importer


class Session:
    """The links of the open layouts, per cell: a top and the block cells it places each have their own
    schematic, import, check and update (``importer.read_link``)."""

    def __init__(self, write_on_change=True):
        # id(layout) -> {"cells": {cell name: sidecar}, "path": sidecar path or None, "layout": layout path or None,
        #                "pdk": str}
        self.links = {}
        # Headless, an import or update writes the sidecar at once. The GUI passes False and writes it with
        # ``save`` when the design is saved, so the sidecar and the GDS on disk stay a pair (PLT-5).
        self.write_on_change = write_on_change
        self._source_digest = None

    # -- the link ---------------------------------------------------------------------------------------
    def _load(self, layout, layout_path):
        got = self.links.get(id(layout))
        if got is None and layout_path:
            sc = sidecar.path(layout_path)
            if os.path.isfile(sc):
                cells = importer.read_link(sc)
                pdk = next(iter(cells.values())).get("pdk") if cells else None
                got = self.links[id(layout)] = {"cells": cells, "path": sc, "layout": layout_path, "pdk": pdk}
                if not limits.get(layout):
                    limits.put(layout, importer.read_limits(sc))
                # hardened RTL blocks kept as their own files: their libraries, so the layout binds to them
                try:
                    from . import extensions
                    extensions.get("rtl").register_blocks(cells, layout_path, layout)
                except (ImportError, LookupError, OSError, RuntimeError):
                    pass
                # the rooms and pin plans: from the sidecar, or moved out of an older layout's 255/20 and 255/21
                # (which then win over the sidecar)
                stored = [data.pop("overlay") for data in cells.values() if data.get("overlay")]
                overlay_store.get(layout)
                if stored and overlay_store.was_migrated(layout) is None:
                    overlay_store.load(layout, stored[0])
        return got

    def _write(self, layout, got):
        cells = dict(got["cells"])
        top = importer.default_cell(cells)
        overlay = overlay_store.dump(layout)
        if top is not None and overlay:
            cells[top] = dict(cells[top], overlay=overlay)
        importer.write_link(cells, got["path"], limits.get(layout))

    def file_link(self, layout, layout_path=None):
        """What the layout's sidecar holds ({"cells", "path", "layout", "pdk"}), also when it has limits only and
        no cell is linked to a schematic; None without a sidecar."""
        return self._load(layout, layout_path)

    def set_limits(self, layout, table, top_metal=None, forbid=(), path=None):
        """Set the layout's layer and device limits (``core.limits``), kept in its sidecar whether or not it has a
        schematic link."""
        got = self._load(layout, path) or {"cells": {}, "path": sidecar.path(path) if path else None, "layout": path,
                                           "pdk": table.name}
        limits.set(layout, table, top_metal, forbid)
        self.links[id(layout)] = got
        if got["path"] and self.write_on_change:
            self._write(layout, got)

    def link(self, layout, layout_path=None, cell=None):
        """The link of ``cell`` (a Cell or a name; default: the link's top): {"sidecar", "pdk", "path", "layout",
        "cells"}, loading ``<layout_path>.kt.json`` the first time; None when that cell has no link."""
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
        got["path"] = sidecar.path(got["layout"]) if got["layout"] else None
        self.links[id(layout)] = got
        if got["path"] and self.write_on_change:
            self._write(layout, got)

    def save(self, layout, layout_path):
        """Write the link next to ``layout_path`` (after a Save As); returns the sidecar path."""
        got = self.links.get(id(layout))
        if got is None:
            return None
        sc = sidecar.path(layout_path)
        got["path"], got["layout"] = sc, layout_path
        self._write(layout, got)
        return sc

    def blocks(self, layout, cell, layout_path=None):
        """{cell name: sidecar} of the layout's other linked cells: the blocks ``cell`` can place."""
        got = self._load(layout, layout_path)
        name = cell if isinstance(cell, str) else cell.name
        return {n: sc for n, sc in (got or {}).get("cells", {}).items() if n != name and layout.has_cell(n)}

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
    def import_netlist(self, layout, cell, netlist_path, path=None, technology=None, pdk=None, flatten=(), *,
                       placement="park", grouped_taps=False):
        """Place a schematic's devices into ``cell`` (instances already linked are updated) and link
        ``cell`` to it. Instances of the layout's other linked cells (blocks) are placed as those cells unless
        their path is in ``flatten``. Use ``placement="schematic"`` for the xschem sheet's arrangement and
        ``grouped_taps=True`` to try shared well groups for new MOS devices. Returns the import report."""
        got = self._load(layout, path)
        pdk = pdk or (got or {}).get("pdk") or core_pdk.current(technology)
        if pdk is None:
            raise ValueError("no PDK for technology %r: open a sky130A or gf180mcuD layout, or set $PDK" % technology)
        before = ((got or {}).get("cells", {}).get(cell.name) or {}).get("instances")
        report, data = importer.import_file(layout, cell, netlist_path, pdk, work=sidecar.work_dir(path),
                                            blocks=self.blocks(layout, cell, path), flatten=flatten,
                                            previous=before, placement=placement, grouped_taps=grouped_taps)
        self._store(layout, cell.name, data, path, pdk)
        report["outside_limits"] = self._outside_limits(layout, data, pdk)
        return report

    @staticmethod
    def _outside_limits(layout, data, pdk):
        """{device: why} of the link's devices the layout's limits do not allow."""
        table = pdk_rules.get(pdk)
        found = {n: limits.device_reason(layout, table, spec.get("cell") or "", spec.get("params"))
                 for n, spec in data["instances"].items()}
        return {n: why for n, why in found.items() if why}

    def check(self, layout, cell, path=None, _seen=None):
        """Opens, shorts and floating terminals of ``cell`` against its schematic (sdl.check.Result), and the
        constraint file's findings when the schematic has one (``schematic.constraints``; a file that does not
        load is a finding itself), and the placed blocks whose own check is not clean (``Result.blocks``)."""
        _seen = set() if _seen is None else _seen
        ln = self._need(layout, path, cell)
        cons = None
        file = constraints.for_layout(ln["sidecar"], ln.get("layout") or path)
        problems = []
        if file:
            try:
                cons = constraints.load(file)
            except constraints.ConstraintError as e:
                problems = [("constraint file", p, None) for p in e.problems]
        res = chk.check(layout, cell, ln["sidecar"], pdk_rules.get(ln["pdk"]), cons)
        res.constraints = problems + res.constraints
        res.blocks = self._block_findings(layout, cell, path, ln["sidecar"], _seen)
        return res

    def _block_findings(self, layout, cell, path, sc, seen):
        """[(block cell, Result)] of the linked blocks placed in ``cell`` whose own check is not clean, each block
        checked once (its own blocks too)."""
        linked = self.blocks(layout, cell, path)
        out = []
        for name in sorted({spec.get("cell") for spec in sc["instances"].values()
                            if (spec or {}).get("kind") == "block"}):
            if name not in linked or name in seen:
                continue
            seen.add(name)
            res = self.check(layout, layout.cell(name), path, _seen=seen)
            if not res.clean:
                out.append((name, res))
        return out

    def update(self, layout, cell, netlist_path=None, path=None, flatten=()):
        """ECO: re-import the schematic (by default the one the link names) onto the placed layout."""
        ln = self._need(layout, path, cell)
        netlist_path = netlist_path or self.schematic(layout, path, cell)
        report, data = importer.eco(layout, cell, ln["sidecar"], netlist_path, ln["pdk"],
                                    work=sidecar.work_dir(ln.get("layout") or path),
                                    blocks=self.blocks(layout, cell, path), flatten=flatten)
        self._store(layout, cell.name, data, ln.get("layout") or path, ln["pdk"])
        report["outside_limits"] = self._outside_limits(layout, data, ln["pdk"])
        return report

    def circuit(self, layout, cell, path=None):
        """The linked schematic's circuit (an xschem sheet netlisted into the work folder)."""
        ln = self._need(layout, path, cell)
        source = self.schematic(layout, path, cell)
        if not source or not os.path.isfile(source):
            raise LookupError("the linked schematic %s is not available" % (source or "(none)"))
        return importer._read(source, ln["pdk"], None, sidecar.work_dir(ln.get("layout") or path))[0]

    def overrides(self, layout, cell, path=None):
        """{device: override entry} of ``cell``'s link (another cell for one device)."""
        return dict(self._need(layout, path, cell)["sidecar"].get("overrides") or {})

    def set_overrides(self, layout, cell, overrides, path=None):
        """Store ``overrides`` in the link and update the layout from the schematic (an ECO): a device whose cell
        changes is replaced where it was (``importer.apply``). Returns the update's report."""
        ln = self._need(layout, path, cell)
        if overrides:
            ln["sidecar"]["overrides"] = dict(overrides)
        else:
            ln["sidecar"].pop("overrides", None)
        return self.update(layout, cell, path=path)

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
        circuit, spice = importer._read(source, pdk, block, sidecar.work_dir(ln.get("layout") or path))
        want, unmapped = importer.plan(circuit, pdk, source=source)
        if unmapped:
            raise ValueError("block %s: devices not mapped: %s" % (block, ", ".join(unmapped)))
        block_sc = importer.sidecar(circuit, want, pdk, source, None, spice)
        block_sc["top"] = block
        table = pdk_rules.get(pdk)
        rep = rooms.make_block(layout, cell, sc, table, room, block_sc)
        try:                                  # the block's pins, for the parent's check and router
            from . import extensions
            extensions.get("label_ports")(layout, layout.cell(block), block_sc, table)
        except ImportError:
            pass
        self._store(layout, block, block_sc, ln.get("layout") or path, pdk)
        self._store(layout, cell.name, sc, ln.get("layout") or path, pdk)
        return rep

    def place_again(self, layout, cell, names=None, room=None, mode="connectivity", path=None):
        """Place the linked instances ``names`` of ``cell`` (or the members of room ``room``) again by ``mode``
        (``placement.place_again``). The schematic mode, and the connectivity mode's starting arrangement, read
        the symbol positions of the linked xschem sheet. Returns the report."""
        from . import importer, placement, rooms, xschem
        ln = self._need(layout, path, cell)
        sc, pdk = ln["sidecar"], ln["pdk"]
        if not names:
            if room is None:
                raise ValueError("Select linked instances, or a room, to place again")
            names = rooms.members(sc, room)
        source = self.schematic(layout, path, cell)
        symbols = None
        if mode != "park" and source and xschem.is_schematic(source) and os.path.isfile(source):
            symbols = xschem.schematic_positions(source, pdk)
        groups = importer.match_groups(source, sc.get("hierarchy")) if mode != "park" else ()
        return placement.place_again(layout, cell, sc, pdk_rules.get(pdk), names, mode, room=room, symbols=symbols,
                                     groups=groups)

    def make_array(self, layout, cell, devices, path=None, params=None):
        """Replace the placed devices ``devices`` of ``cell`` by one matched CC_ARRAY (``matching.arrays.make``;
        ``params``: CC_ARRAY parameters to change from its proposal). Returns (array name, instance)."""
        from . import extensions
        arrays = extensions.get("arrays")
        ln = self._need(layout, path, cell)
        out = arrays.make(layout, cell, ln["sidecar"], devices, params)
        self._store(layout, cell.name, ln["sidecar"], ln.get("layout") or path, ln["pdk"])
        return out

    def split_array(self, layout, cell, name, path=None):
        """Put the devices of matched array ``name`` back as their own PCells. Returns their names."""
        from . import extensions
        arrays = extensions.get("arrays")
        ln = self._need(layout, path, cell)
        out = arrays.split(layout, cell, ln["sidecar"], name)
        self._store(layout, cell.name, ln["sidecar"], ln.get("layout") or path, ln["pdk"])
        return out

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
                              % (sidecar.path(path) if path else "sidecar"))
        return ln


def _value(v):
    """A parameter value for the report: a number as %g, a missing one as "none", anything else as written."""
    if v is None:
        return "none"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return "%g" % v
    return str(v)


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
            "%s %s" % (n, ", ".join("%s %s -> %s" % (k, _value(a), _value(b)) for k, (a, b) in sorted(ch.items())))
            for n, ch in sorted(rep["changed_params"].items())))
    if rep.get("kept"):
        lines.append("blocks placed as cells: " + ", ".join("%s (%s)" % kv for kv in sorted(rep["kept"].items())))
    if rep.get("flattened_blocks"):
        lines.append("blocks flattened: " + "; ".join("%s: %s" % kv for kv in sorted(rep["flattened_blocks"].items())))
    if rep.get("unlabelled"):
        lines.append("block ports without a label (Label ports in the block's cell): " + "; ".join(
            "%s: %s" % (c, ", ".join(p)) for c, p in sorted(rep["unlabelled"].items())))
    if rep.get("rtl_supply_shared"):
        lines.append("RTL supply shared with analog devices (give the digital supply its own net): " + "; ".join(
            "%s with %s" % (n, ", ".join(d[:4]) + ("..." if len(d) > 4 else "")) for n, d in
            sorted(rep["rtl_supply_shared"].items())))
    if rep.get("block_ports_changed"):
        lines.append("blocks whose ports changed: " + ", ".join(rep["block_ports_changed"]))
    for path, (added, removed, redirected) in rep.get("rtl_ports_changed", {}).items():
        lines.append("RTL ports changed for %s (added: %s, removed: %s, direction changed: %s)" %
                     (path, ", ".join(added) or "none", ", ".join(removed) or "none",
                      ", ".join(redirected) or "none"))
    if rep.get("arrays_broken"):
        lines.append("matched arrays to make again (Split matched array, then Make matched array): " + "; ".join(
            "%s: %s" % kv for kv in sorted(rep["arrays_broken"].items())))
    if rep.get("unmapped"):
        lines.append("not placed (no device map entry, or the reason given): " + ", ".join(rep["unmapped"]))
    if rep.get("overrides_unused"):
        lines.append("device choices not used (no device of that name in the schematic): " + ", ".join(
            n + (" (did you mean %s?)" % other if other else "")
            for n, other in sorted(rep["overrides_unused"].items())))
    if rep.get("many_copies"):
        lines.append("drawn as many separate copies (Schematic > Device setup > Device types can draw each as one "
                     "cell): " + ", ".join("%s x %d" % kv for kv in sorted(rep["many_copies"].items())))
    if rep.get("outside_limits"):
        lines.append("outside the layout's limits (placed; Live DRC marks them): " + "; ".join(
            "%s: %s" % kv for kv in sorted(rep["outside_limits"].items())))
    if rep.get("cautions"):
        lines.append("placed, but the PDK's cell has a problem: " + "; ".join(
            "%s: %s" % kv for kv in sorted(rep["cautions"].items())))
    if rep.get("unfolded"):
        lines.append("no longer folded (the new width can't be drawn exactly with that many fingers): " +
                     ", ".join(rep["unfolded"]))
    if rep.get("replaced"):
        lines.append("replaced (another cell, placed where it was): " + ", ".join(rep["replaced"]))
    if rep.get("replaced_parked"):
        lines.append("replaced but parked (no room where it was): " + ", ".join(rep["replaced_parked"]))
    if rep.get("placement_parked"):
        lines.append("Parked without a usable symbol position: " + ", ".join(rep["placement_parked"]))
    for names in rep.get("well_groups", ()):
        lines.append("Shared body tap generated for " + ", ".join(names))
    for names, error in rep.get("well_groups_refused", ()):
        lines.append("Individual body contacts kept for " + ", ".join(names) + ". " + error)
    return "\n".join(lines) or "nothing changed"
