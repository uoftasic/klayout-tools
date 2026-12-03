"""Write the GDS that leaves the project: the layout without our overlay layers (roadmap PLT-4, overlays B1).

The working layout keeps its rooms, pin plans and labels; this writes a copy of one top cell and the cells it
calls, never touching the open layout:

    report = tapeout.write(layout, top, "ota5t_tapeout.gds", pdk="sky130A")
    report.removed     # {"Rooms": 2, "RTL pin plans": 20, "CC_ARRAY labels (81/79 text)": 48}

It refuses (``FailedPCells``) while any PCell under the top failed to draw, since its devices are missing.

``build`` is the whole way to the foundry GDS (roadmap PLT-6's target): that copy, the seal ring
(``verify.sealring``), fill up to it (``verify.fill``, keeping out of the keepouts drawn in the layout), then the
checks on the result:
density, the antenna check, the PDK's KLayout DRC deck (sky130A with its seal ring checks) and, on sky130A, Magic
DRC, the only one that sees fill, on the layout before the ring (Magic's tech misreads the ring's layers). From the shell (exits 1 when a check fails):

    python3 -m klayout_tools.verify.tapeout chip.gds -o chip_final.gds [--top CELL] [--pdk sky130A]
        [--no-fill] [--no-seal-ring] [--no-drc] [--report report.json]
"""

import klayout.db as db
from klayout_tools.core import overlays

# CC_ARRAY wrote its unit labels as text on a real sky130 layer (areaid.analog) before they move to layer 255
# (overlays A3). Texts only: polygons on 81/79 may be real.
LEGACY_LABELS = {"sky130A": (81, 79)}


class FailedPCells(ValueError):
    """Some PCells under the top cell failed to draw: ``errors`` as from ``core.overlays.pcell_errors``."""

    def __init__(self, errors):
        self.errors = errors
        lines = ["%s (%s): %s" % (path or "top", title, msg) for path, title, msg in errors[:5]]
        more = "" if len(errors) <= 5 else "\n... and %d more" % (len(errors) - 5)
        super().__init__("%d PCell(s) failed to draw; fix them before a tapeout:\n%s%s"
                         % (len(errors), "\n".join(lines), more))


class Report:
    def __init__(self, path, removed):
        self.path = path
        self.removed = removed

    def text(self):
        if not self.removed:
            return "wrote %s (no overlays to remove)" % self.path
        return "wrote %s without %s" % (self.path, ", ".join("%d %s" % (n, what) for what, n in self.removed.items()))


def default_path(layout_path, top_name):
    """``<folder>/<top>_tapeout.gds`` next to the layout file."""
    import os
    folder = os.path.dirname(os.path.abspath(layout_path)) if layout_path else os.getcwd()
    return os.path.join(folder, top_name + "_tapeout.gds")


def write(layout, top, path, pdk=None):
    """Write ``top`` and its subtree to ``path`` without overlays. Returns a ``Report``; raises ``FailedPCells``."""
    errors = overlays.pcell_errors(layout, top)
    if errors:
        raise FailedPCells(errors)
    copy = db.Layout()          # not layout.dup(): that keeps the view's undo manager, and editing the copy
    copy.assign(layout)         # outside a transaction would wipe the undo history
    top_copy = copy.cell(top.cell_index())
    tree = set(top_copy.called_cells()) | {top_copy.cell_index()}
    removed = {}
    for li in list(copy.layer_indexes()):
        info = copy.get_info(li)
        o = overlays.find(info.layer, info.datatype)
        if o is None:
            continue
        n = sum(copy.cell(ci).shapes(li).size() for ci in tree)
        if n:
            removed[o.name] = n
        copy.delete_layer(li)
    label = LEGACY_LABELS.get(pdk)
    li = copy.find_layer(*label) if label else None
    if li is not None:
        n = 0
        for ci in tree:
            shapes = copy.cell(ci).shapes(li)
            texts = [s for s in shapes.each(db.Shapes.STexts)]
            for s in texts:
                shapes.erase(s)
            n += len(texts)
        if n:
            removed["CC_ARRAY labels (%d/%d text)" % label] = n
    opts = db.SaveLayoutOptions()
    opts.format = "GDS2"
    opts.write_context_info = False          # plain GDS: no PCell parameters for KLayout to re-create cells from
    opts.select_cell(top_copy.cell_index())  # the top and what it calls
    copy.write(path, opts)
    return Report(path, removed)


def build(gds, out, top=None, pdk="sky130A", work=None, fill=True, seal_ring=True, drc=True, log=print):
    """Write the foundry GDS ``out`` from the working layout ``gds`` and check it. Returns a report dict:
    {"out", "steps": {...}, "checks": {name: {"ok", ...}}, "ok"}."""
    import os
    import tempfile
    from . import antenna, signoff
    from . import fill as fill_mod
    from . import sealring
    if work is None:
        with tempfile.TemporaryDirectory(prefix="tapeout_") as tmp:
            return build(gds, out, top, pdk, tmp, fill, seal_ring, drc, log)
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    layout = db.Layout()
    layout.read(gds)
    cell = layout.cell(top) if top else layout.top_cell()
    if cell is None:
        raise ValueError("no cell %r in %s" % (top, gds))
    top = cell.name
    report = {"out": os.path.abspath(out), "pdk": pdk, "top": top, "steps": {}, "checks": {}}
    current = os.path.join(work, top + "_tapeout.gds")
    r = write(layout, cell, current, pdk)
    report["steps"]["overlays_removed"] = r.removed
    log("tapeout copy: %s" % r.text())
    stripped = current
    if seal_ring:
        # the ring first, as the PDKs' own flows do: fill then covers the die up to the ring (gf180mcuD's DCF.1a
        # wants dummy COMP in every gap of 20 um or more, the band inside the ring included)
        ring = sealring.generate(stripped, top, os.path.join(work, "sealring"), pdk)
        current = fill_mod.merge(stripped, top, ring.path, os.path.join(work, top + "_sealed.gds"))
        report["steps"]["seal_ring"] = {"outer": [ring.outer.left, ring.outer.bottom, ring.outer.right, ring.outer.top]}
        log("seal ring: outer edge %s um" % ring.outer)
    unsealed = stripped
    if fill:
        f = fill_mod.generate(current, top, os.path.join(work, "fill"), pdk,
                              keepouts=fill_mod.drawn_keepouts(layout, cell))
        filled = fill_mod.merge(current, top, f.path, os.path.join(work, top + "_filled.gds"))
        if seal_ring:       # the same fill without the ring, for Magic DRC
            unsealed = fill_mod.merge(stripped, top, f.path, os.path.join(work, top + "_filled_unsealed.gds"))
        else:
            unsealed = filled
        current = filled
        report["steps"]["fill"] = {"shapes": sum(f.shapes.values()), "dropped": f.dropped, "trimmed": f.trimmed}
        log("fill: %d shapes (%d left out for keepouts, %d trimmed)" % (sum(f.shapes.values()), f.dropped, f.trimmed))
    import shutil
    shutil.copyfile(current, out)

    d = fill_mod.density(out, top, pdk)
    report["checks"]["density"] = {"ok": d.ok, "windows": d.checked_windows, "errors": len(d.errors),
                                   "global": {k: round(v, 2) for k, v in d.global_pct.items()}}
    log(d.summary())
    a = antenna.check(out, top, os.path.join(work, "antenna"), pdk)
    report["checks"]["antenna"] = {"ok": a.ok, "violations": len(a.violations)}
    log(a.summary())
    if drc:
        k = signoff.klayout_drc(out, top, _dir(work, "drc_klayout"), pdk,
                                flags={"seal": "true"} if seal_ring and pdk == "sky130A" else None)
        report["checks"]["klayout_drc"] = {"ok": not k, "rules": k}
        log("KLayout DRC: %s" % (k or "clean"))
        if pdk == "sky130A":
            # the KLayout deck reads drawing datatypes only, so fill (xx/28) is Magic's to check; the seal ring is
            # the deck's (seal checks on): Magic's tech reads its special layers as plain diffusion and flags
            # thousands of errors, so Magic checks the layout before the ring is added
            m = signoff.magic_drc(unsealed, top, _dir(work, "drc_magic"), pdk)
            report["checks"]["magic_drc"] = {"ok": not m, "rules": m}
            log("Magic DRC: %s" % (m or "clean"))
    report["ok"] = all(c["ok"] for c in report["checks"].values())
    return report


def _dir(work, name):
    import os
    path = os.path.join(work, name)
    os.makedirs(path, exist_ok=True)
    return path


def main(argv=None):
    import argparse
    import json
    import os
    ap = argparse.ArgumentParser(description="The foundry GDS: overlays out, fill, seal ring, checks (roadmap PLT-6)")
    ap.add_argument("gds")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--top")
    ap.add_argument("--pdk", default=os.environ.get("PDK", "sky130A"))
    ap.add_argument("--work", help="keep the intermediate files here")
    ap.add_argument("--no-fill", action="store_true")
    ap.add_argument("--no-seal-ring", action="store_true")
    ap.add_argument("--no-drc", action="store_true", help="skip the DRC runs (slow on a filled chip)")
    ap.add_argument("--report", metavar="REPORT.json")
    a = ap.parse_args(argv)
    r = build(a.gds, a.out, a.top, a.pdk, a.work, not a.no_fill, not a.no_seal_ring, not a.no_drc)
    if a.report:
        with open(a.report, "w") as f:
            json.dump(r, f, indent=1, sort_keys=True)
    print("%s: %s" % (a.out, "all checks pass" if r["ok"] else "failed: " + ", ".join(
        n for n, c in r["checks"].items() if not c["ok"])))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
