"""Device setup (PLC-1, SCH-2): which devices go together, and which cell draws a device, edited in one place.

The "Device setup…" dialog (``ui.SdlUI.device_setup``) is a thin view of ``Setup``:

* **groups** are the constraint file's match groups and symmetry pairs (``constraints``, written next to the
  schematic). Placement (import, Place again) puts each group's devices side by side in one row; the constraint
  checker and Make matched arrays read the same file. Each is a row
  ``{"type": "match" | "symmetry", "name", "style" (match) | "axis" (symmetry), "devices": text}``: a match
  group's devices as ``XM1, XM2``, a symmetry entry's pairs as ``XM1=XM2, XM3=XM4``.
* **device kinds** are the per-device overrides of the link (SCH-2): a power FET drawn as the device map's own
  cell ("standard"), a multi-finger power cell or a waffle, a decoupling capacitor as one block ("decap")
  (``power.choice``, through ``extensions`` "device_kinds"). Changing one replaces the device where it was.

    s = Setup(session, layout, cell, path)
    s.detect()                                  # add the obvious pairs and mirrors
    s.add(["XM3", "XM4"])                       # or a group of your own
    s.kinds["XMPH"] = "waffle"
    s.kinds["XMNL"] = "finger"; s.suggest("XMNL")       # or s.shapes["XMNL"] = {"w_finger": 20, "rows": 5}
    s.kinds["XCD"] = "decap"                            # s.shapes["XCD"] = {"rows": 2} or {"aspect": 4}
    report = s.apply()                          # writes the file, updates the layout when a kind changed
"""

import os
import re

from . import constraints as cons
from . import extensions

TYPES = ("match", "symmetry")


def _split(text):
    return [t for t in re.split(r"[,\s]+", text.strip()) if t]


def parse_pairs(text):
    """``XM1=XM2, XM3=XM4`` → [[XM1, XM2], [XM3, XM4]]. ValueError for a piece that is not two devices."""
    out = []
    for piece in [p for p in re.split(r"[,;]", text) if p.strip()]:
        pair = [t for t in re.split(r"[=\s]+", piece.strip()) if t]
        if len(pair) != 2:
            raise ValueError("%r: a symmetric pair is two devices, as XM1=XM2" % piece.strip())
        out.append(pair)
    return out


def format_pairs(pairs):
    return ", ".join("%s=%s" % tuple(p) for p in pairs)


class Setup:
    def __init__(self, session, layout, cell, path=None):
        self.session, self.layout, self.cell, self.path = session, layout, cell, path
        self.circuit = session.circuit(layout, cell, path)
        self.source = session.schematic(layout, path, cell)
        self.file = cons.path_for(self.source)
        self.existed = os.path.isfile(self.file)
        self.constraints = cons.load(self.file) if self.existed else cons.Constraints()
        self.groups = [{"type": "match", "name": m.get("name", ""), "style": m.get("style", "adjacent"),
                        "devices": ", ".join(m["devices"]), "_entry": m} for m in self.constraints.match]
        self.groups += [{"type": "symmetry", "name": s.get("name", ""), "axis": s.get("axis", "vertical"),
                         "devices": format_pairs(s.get("pairs", ())), "_entry": s}
                        for s in self.constraints.symmetry]
        link = session.link(layout, path, cell)
        self.pdk = link["pdk"]
        self.overrides = session.overrides(layout, cell, path)
        try:
            self._kinds = extensions.get("device_kinds")
            self.rows = self._kinds.device_rows(self.circuit, self.pdk, self.overrides)
        except LookupError:
            self._kinds, self.rows = None, []
        # a cell the device can no longer be (a decap the schematic rewired) changes back to the standard one
        self.kinds = {r["name"]: r["kind"] if r["kind"] in r["allowed"] else "standard" for r in self.rows}
        self.shapes = {r["name"]: dict(r["shape"]) for r in self.rows if r.get("shape")}   # finger cells and decaps

    # -- groups ------------------------------------------------------------------------------------------
    def _sets(self):
        out = []
        for g in self.groups:
            if g["type"] == "match":
                out.append(frozenset(d.upper() for d in _split(g["devices"])))
            else:
                try:
                    out += [frozenset(d.upper() for d in p) for p in parse_pairs(g["devices"])]
                except ValueError:
                    pass
        return out

    def add(self, devices, kind="match", name=None, style="adjacent"):
        """A group of ``devices`` (schematic names); returns the new row. ``kind`` "symmetry" makes pairs of
        consecutive devices."""
        devices = list(dict.fromkeys(devices))
        if len(devices) < 2:
            raise ValueError("A group needs at least two devices")
        name = name or "group_%d" % (len(self.groups) + 1)
        if kind == "match":
            row = {"type": "match", "name": name, "style": style, "devices": ", ".join(devices)}
        elif kind == "symmetry":
            if len(devices) % 2:
                raise ValueError("Symmetric pairs need an even number of devices")
            row = {"type": "symmetry", "name": name, "axis": "vertical",
                   "devices": format_pairs([devices[i:i + 2] for i in range(0, len(devices), 2)])}
        else:
            raise ValueError("A group is one of %s" % ", ".join(TYPES))
        self.groups.append(row)
        return row

    def detect(self):
        """Add the groups ``constraints.detect`` finds that are not here yet. Returns how many were added."""
        found = cons.detect(self.circuit)
        have = self._sets()
        added = 0
        for m in found.match:
            if frozenset(d.upper() for d in m["devices"]) not in have:
                self.groups.append({"type": "match", "name": m.get("name", ""), "style": m.get("style", "adjacent"),
                                    "devices": ", ".join(m["devices"]), "_entry": m})
                added += 1
        for s in found.symmetry:
            pairs = [p for p in s.get("pairs", ()) if frozenset(d.upper() for d in p) not in have]
            if pairs:
                entry = dict(s, pairs=pairs)
                self.groups.append({"type": "symmetry", "name": s.get("name", ""), "axis": s.get("axis", "vertical"),
                                    "devices": format_pairs(pairs), "_entry": entry})
                added += 1
        return added

    def constraints_out(self):
        """The constraint file's contents from the rows (its net classes and shields as they were). ValueError
        with every problem (unknown devices, too few, bad pairs)."""
        match, symmetry, problems = [], [], []
        for i, g in enumerate(self.groups):
            where = "row %d (%s)" % (i + 1, g.get("name") or g["type"])
            base = {k: v for k, v in (g.get("_entry") or {}).items()}
            if g["type"] == "match":
                devices = _split(g["devices"])
                entry = {k: v for k, v in base.items() if k in ("note", "dummies")}
                if "ratio" in base and len(base["ratio"]) == len(devices):
                    entry["ratio"] = base["ratio"]
                entry.update({"name": g.get("name") or "group_%d" % (i + 1), "devices": devices})
                if g.get("style", "adjacent") != "adjacent":
                    entry["style"] = g["style"]
                match.append(entry)
            else:
                try:
                    pairs = parse_pairs(g["devices"])
                except ValueError as e:
                    problems.append("%s: %s" % (where, e))
                    continue
                entry = {k: v for k, v in base.items() if k in ("note", "self")}
                entry.update({"name": g.get("name") or "symmetry_%d" % (i + 1), "axis": g.get("axis", "vertical"),
                              "pairs": pairs})
                symmetry.append(entry)
        c = cons.Constraints(match, symmetry, dict(self.constraints.net_classes), list(self.constraints.shield))
        try:
            cons.from_dict(c.as_dict(), self.circuit, self.file)
        except cons.ConstraintError as e:
            problems += e.problems
        if problems:
            raise ValueError("\n".join(problems))
        return c

    # -- device kinds -------------------------------------------------------------------------------------
    def preview(self, name, kind):
        """What ``kind`` draws for device ``name`` (``power.choice.preview``), a finger cell or a decap in the shape
        set for it in ``shapes``; ValueError when it cannot."""
        return self._kinds.preview(self._row(name), kind, self.shape(name, kind))

    def shape(self, name, kind):
        """The shape set for ``name`` as a ``kind``, None when there is none or it was set for another kind."""
        return self._kinds.shape_for(self.shapes.get(name), kind)

    def suggested_kind(self, name):
        """The one cell to draw all of ``name``'s copies as: "decap", "finger" or None."""
        return self._kinds.suggested_kind(self._row(name))

    def suggest(self, name, kind="finger"):
        """Set the shape of ``name`` as a ``kind`` to the suggested one (``power.choice.suggest_shape``) and return
        it."""
        self.shapes[name] = self._kinds.suggest_shape(self._row(name), kind)
        return self.shapes[name]

    def copies(self, name):
        """How many separate cells the device map draws for ``name`` when that is many (``power.choice.MANY``),
        else 0."""
        m = self._row(name)["m"]
        return m if m >= self._kinds.MANY else 0

    def _row(self, name):
        return next(r for r in self.rows if r["name"] == name)

    def width_warnings(self, kinds=None):
        """[(device, schematic W, drawn W, relative error)] for the devices of ``kinds`` (default: the chosen
        ones) whose cell draws another width than the schematic's W·m: a waffle draws whole squares. KLayout's
        LVS deck compares MOS W exactly, so such a device fails it until the schematic says the drawn W (netgen's
        sky130 setup accepts a small difference)."""
        out = []
        for name, kind in sorted((kinds if kinds is not None else self.kinds).items()):
            row = next((r for r in self.rows if r["name"] == name), None)
            if row is None or kind == "standard":
                continue
            try:
                p = self.preview(name, kind)
            except ValueError:
                continue
            if abs(p["W"] - row["W"]) > 1e-6 * max(1.0, row["W"]):
                out.append((name, row["W"], p["W"], (p["W"] - row["W"]) / row["W"]))
        return out

    def changed_kinds(self):
        """{device: kind} of the devices to draw again: another kind, or a finger cell or decap in another shape."""
        out = {}
        for n, k in self.kinds.items():
            row = self._row(n)
            if k != row["kind"] or (k in self._kinds.SHAPES and self._kinds.full_shape(self.shape(n, k), k) !=
                                    row["shape"]):
                out[n] = k
        return out

    # -- writing ------------------------------------------------------------------------------------------
    def apply(self):
        """Write the constraint file (when the groups changed or it exists) and, when a device kind changed,
        the overrides (an update from the schematic). Returns {"file": path or None, "groups": count,
        "update": the update's report or None}."""
        c = self.constraints_out()
        out = {"file": None, "groups": len(c.match) + sum(len(s["pairs"]) for s in c.symmetry), "update": None}
        if self.existed or c.match or c.symmetry:
            if c.as_dict() != self.constraints.as_dict() or not self.existed:
                cons.save(c, self.file)
            out["file"] = self.file
        changed = self.changed_kinds()
        if changed:
            shapes = {n: self.shape(n, k) for n, k in changed.items()}
            overrides = self._kinds.overrides_for(self.rows, changed, self.overrides, shapes)
            out["update"] = self.session.set_overrides(self.layout, self.cell, overrides, path=self.path)
        return out
